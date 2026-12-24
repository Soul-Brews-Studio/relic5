"""archive.py: move sealed months of ~/.claude/projects out of the way (issue #367). Opt in per machine, never rm.

relic-scan walks every .jsonl under ~/.claude/projects on each run, and Claude Code never deletes (cleanupPeriodDays
is huge), so the walk only grows. Once a month is sealed (relic-scan, meta/months.json) and reconciled on the hub
(seal-day: index/_seals/days/<YYYY-MM>.json), its transcripts are in the parts and the hub; the raw files are a second
copy. This module packs them:

  ~/.relic5-archive/<YYYY-MM>.tar.zst        the month's files, paths relative to ~/.claude/projects
  ~/.relic5-archive/<YYYY-MM>.json           manifest: archive sha256, seal, per member size / mtime_ns / sha256
  ~/.relic5-archive/.held/<YYYY-MM>/<rel>    the originals, MOVED here after the archive verified (never deleted)

A file is eligible when all hold: its Bangkok mtime month is the month; the month is sealed and reconciled; relic-scan
read all of it (_state.tsv: size == offset == the size now); its mtime is before the seal time. Order of work, per
month: pack (sha256 of every member as it is read) -> verify (list, archive checksum, test extract of every member
against its sha256) -> only then, per file, re-check (size, mtime) and rename into .held/. A file written to since
stays where it is. `unarchive <session>` puts one back (from .held/ when still there, else out of the archive).

Opt in: ~/.config/relic5/archive.json {"apply": true}. Without it only --dry-run runs. Optional keys: projects,
scan (relic-scan's out dir), archive (the archive dir), reconciled (a dir of <YYYY-MM>.json seal-day records, default
<store root>/index/_seals/days). Everything is under $HOME, so a test on a temp HOME never touches the real one.
What stops seeing archived sessions: docs/ARCHIVE.md.
"""
import fcntl, hashlib, io, json, os, socket, tarfile, time
from typing import Any
from dataclasses import dataclass, field
from datetime import datetime

import zstandard

from .parts import BKK


class ArchiveError(Exception):
    pass


# relic-scan (relic4-scan scan.rs agent_kind) treats any folder under ~ whose name starts with one of these as an agent
# home and walks it. An archive dir named like that would keep every held file in the walk, as new paths.
AGENT_HOME_PREFIXES = (".claude", ".codex", ".omp", ".omx", ".thclaws", ".gemini", ".grokbot", ".pi")


# Where the moved originals sit, inside the archive dir. Hidden on purpose: relic-scan skips a hidden folder below a
# root's own children unless it is named like an agent home. A visible one is walked, and the <uuid>.jsonl files in it
# make relic-scan take .../<month> for a new claude home (found by their shape): nothing would leave the walk.
HELD = ".held"


def walked_by_relic_scan(path: str) -> bool:
    n = os.path.basename(path.rstrip("/")).lower()
    return n.startswith(AGENT_HOME_PREFIXES) or n.startswith(("claude", "codex"))


def machine_name() -> str:
    """The name relic5-push uses: RELIC5_MACHINE, else ~/.config/relic5/machine, else the short hostname."""
    n = os.environ.get("RELIC5_MACHINE", "").strip()
    if n:
        return n
    try:
        with open(_home(os.environ.get("RELIC5_MACHINE_FILE", "~/.config/relic5/machine"))) as f:
            n = f.readline().replace(" ", "").strip()
    except OSError:
        pass
    return n or socket.gethostname().split(".")[0].lower()


def _home(p: str) -> str:
    return os.path.abspath(os.path.expanduser(p))


def config_path() -> str:
    return _home(os.environ.get("RELIC5_ARCHIVE_CONFIG", "~/.config/relic5/archive.json"))


@dataclass
class Cfg:
    apply: bool
    projects: str
    scan: str
    archive: str
    reconciled: str
    machine: str = ""


def load_cfg() -> Cfg:
    c: dict[str, Any] = {}
    try:
        with open(config_path()) as f:
            c = json.load(f)
    except FileNotFoundError:
        pass
    except ValueError as e:
        raise ArchiveError(f"{config_path()} is not valid JSON: {e}")
    from . import local
    root = os.environ.get("RELIC5_ROOT") or "~/relic5"
    try:
        root = local.root()
    except Exception:
        pass
    cfg = Cfg(apply=c.get("apply") is True, projects=_home(c.get("projects", "~/.claude/projects")),
              scan=_home(c.get("scan", "~/.relic-scan")), archive=_home(c.get("archive", "~/.relic5-archive")),
              reconciled=_home(c.get("reconciled", os.path.join(root, "index", "_seals", "days"))),
              machine=str(c.get("machine") or machine_name()))
    if walked_by_relic_scan(cfg.archive):
        raise ArchiveError(f"archive dir {cfg.archive} would be walked by relic-scan as an agent home (a name starting "
                           f"with {', '.join(AGENT_HOME_PREFIXES[:3])} ...); pick another name, e.g. ~/.relic5-archive")
    return cfg


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def month_of(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, BKK).strftime("%Y-%m")


def sealed_months(scan: str) -> dict[str, tuple[str, str]]:
    """{month: (sealed_at, sealed_keys)} from relic-scan's meta/months.json."""
    try:
        with open(os.path.join(scan, "meta", "months.json")) as f:
            ms = json.load(f).get("months", [])
    except (OSError, ValueError):
        return {}
    return {m["month"]: (m["sealed_at"], m["sealed_keys"]) for m in ms if m.get("sealed") and m.get("sealed_at") and m.get("sealed_keys")}


def keeps_gone_sessions(scan: str) -> bool:
    """Whether the relic-scan that wrote this index keeps a session whose file is gone, with its title, folder and branch.
    From v26.12.24-alpha.922 on it does, and its _state.tsv has the column tail_hash; before, the session's row went with its file."""
    try:
        with open(os.path.join(scan, "_state.tsv")) as f:
            return "tail_hash" in f.readline().rstrip("\n").split("\t")
    except OSError:
        return False


def scan_state(scan: str) -> dict[str, tuple[int, int]]:
    """{path: (size, offset)} from relic-scan's _state.tsv (path, dev, ino, size, offset, ...)."""
    out: dict[str, tuple[int, int]] = {}
    try:
        with open(os.path.join(scan, "_state.tsv")) as f:
            next(f, None)
            for line in f:
                c = line.rstrip("\n").split("\t")
                if len(c) >= 5 and c[3].isdigit() and c[4].isdigit():
                    out[c[0]] = (int(c[3]), int(c[4]))
    except OSError:
        pass
    return out


def reconciled_why_not(cfg: Cfg, month: str, keys: str) -> str:
    """'' when the hub's seal-day record for the month holds THIS machine's seal (sealed_keys equal to the local one,
    or the latest amendment of this machine ends at it); else why the month stays."""
    try:
        with open(os.path.join(cfg.reconciled, month + ".json")) as f:
            day = json.load(f)
    except FileNotFoundError:
        return "sealed, but no seal-day record (not reconciled on the hub)"
    except (OSError, ValueError):
        return "seal-day record unreadable"
    mine = (day.get("machines") or {}).get(cfg.machine) if isinstance(day, dict) else None
    if not isinstance(mine, dict):
        return f"seal-day record has no entry for machine '{cfg.machine}'"
    ams = [a for a in day.get("amendments") or [] if isinstance(a, dict) and a.get("machine") == cfg.machine]
    latest = ams[-1].get("sealed_to") if ams else mine.get("sealed_keys")
    if latest != keys:
        return "seal-day record holds a different seal for this machine (resealed since; not reconciled)"
    return ""


def restored_paths(cfg: Cfg) -> set[str]:
    return {r for man in manifests(cfg) for r in man.get("restored", [])}


@dataclass
class Plan:
    month: str
    sealed_at: str
    files: list[tuple[str, int, int]] = field(default_factory=list)   # (relpath, size, mtime_ns)
    skipped: dict[str, int] = field(default_factory=dict)

    @property
    def bytes(self) -> int:
        return sum(f[1] for f in self.files)

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1


def plan(cfg: Cfg, only: list[str] | None = None) -> tuple[list[Plan], dict[str, str]]:
    """What would move. Returns (plans of months that are sealed and reconciled, {month: why not} for the rest)."""
    sealed, state = sealed_months(cfg.scan), scan_state(cfg.scan)
    back = restored_paths(cfg)
    now = month_of(time.time())
    plans: dict[str, Plan] = {}
    not_ready: dict[str, str] = {}
    for m, (at, keys) in sealed.items():
        if only and m not in only:
            continue
        if m >= now:
            not_ready[m] = "not over yet"
        elif reconciled_why_not(cfg, m, keys):
            not_ready[m] = reconciled_why_not(cfg, m, keys)
        else:
            plans[m] = Plan(m, at)
    for d, _, names in os.walk(cfg.projects):
        for n in names:
            if not n.endswith(".jsonl"):
                continue
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            pl = plans.get(month_of(st.st_mtime))
            if pl is None:
                continue
            seen = state.get(p) or state.get(os.path.realpath(p))
            if os.path.relpath(p, cfg.projects) in back:
                pl.skip("restored by unarchive")
            elif seen is None:
                pl.skip("not read by relic-scan")
            elif seen[0] != st.st_size or seen[1] != st.st_size:
                pl.skip("size differs from what relic-scan read")
            elif datetime.fromtimestamp(st.st_mtime, BKK).strftime("%Y-%m-%dT%H:%M:%S") >= _bkk(pl.sealed_at):
                pl.skip("written after the seal")
            else:
                pl.files.append((os.path.relpath(p, cfg.projects), st.st_size, st.st_mtime_ns))
    out = sorted(plans.values(), key=lambda x: x.month)
    for pl in out:
        pl.files.sort()
    return out, not_ready


def _bkk(iso_utc: str) -> str:
    """A seal time ('2026-10-24T02:41:47Z') as Bangkok wall clock, to compare with an mtime."""
    t = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
    return t.astimezone(BKK).strftime("%Y-%m-%dT%H:%M:%S")


def _next_name(archive: str, month: str) -> str:
    n = 1
    while True:
        base = month if n == 1 else f"{month}-{n}"
        if not os.path.exists(os.path.join(archive, base + ".tar.zst")) and not os.path.exists(os.path.join(archive, base + ".json")):
            return base
        n += 1


def _write_json(path: str, obj: dict[str, Any]) -> None:
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def pack(cfg: Cfg, pl: Plan) -> dict[str, Any]:
    """Write <name>.tar.zst.part and return the manifest (members hashed as read). A member that changed while it
    was read (size or mtime) is left out and counted in skipped."""
    os.makedirs(cfg.archive, exist_ok=True)
    name = _next_name(cfg.archive, pl.month)
    dest = os.path.join(cfg.archive, name + ".tar.zst")
    members: dict[str, dict[str, Any]] = {}
    with open(dest + ".part", "wb") as raw, zstandard.ZstdCompressor(level=10).stream_writer(raw) as z:
        with tarfile.open(fileobj=z, mode="w|") as tar:
            for rel, size, mtime_ns in pl.files:
                src = os.path.join(cfg.projects, rel)
                st = os.stat(src)
                if (st.st_size, st.st_mtime_ns) != (size, mtime_ns):
                    pl.skip("changed while packing")
                    continue
                with open(src, "rb") as f:
                    data = f.read()
                if len(data) != size or os.stat(src).st_mtime_ns != mtime_ns:
                    pl.skip("changed while packing")
                    continue
                ti = tarfile.TarInfo(rel)
                ti.size, ti.mtime = size, mtime_ns // 10**9
                tar.addfile(ti, io.BytesIO(data))
                members[rel] = {"size": size, "mtime_ns": mtime_ns, "sha256": hashlib.sha256(data).hexdigest()}
    return {"month": pl.month, "name": name, "archived_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sealed_at": pl.sealed_at, "projects": cfg.projects, "members": members, "moved": [], "restored": []}


def verify(cfg: Cfg, man: dict[str, Any]) -> list[str]:
    """list + checksum + test extract of the .part file. Returns the problems (empty: safe to move originals)."""
    part = os.path.join(cfg.archive, man["name"] + ".tar.zst.part")
    probs: list[str] = []
    man["sha256"] = sha256_file(part)
    seen: dict[str, str] = {}
    try:
        with open(part, "rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as z, tarfile.open(fileobj=z, mode="r|") as tar:
            for ti in tar:
                f = tar.extractfile(ti)
                seen[ti.name] = hashlib.sha256(f.read() if f else b"").hexdigest()
    except (tarfile.TarError, zstandard.ZstdError, OSError) as e:
        return [f"archive unreadable: {e}"]
    for rel, m in man["members"].items():
        if rel not in seen:
            probs.append(f"{rel}: missing from the archive")
        elif seen[rel] != m["sha256"]:
            probs.append(f"{rel}: extracted bytes differ")
    probs += [f"{rel}: not in the manifest" for rel in seen if rel not in man["members"]]
    return probs


def move_originals(cfg: Cfg, man: dict[str, Any]) -> tuple[int, dict[str, str]]:
    """Per file: re-check (size, mtime) right now, then rename into .held/<month>/. Returns (moved, {rel: why kept})."""
    kept: dict[str, str] = {}
    for rel, m in man["members"].items():
        src = os.path.join(cfg.projects, rel)
        try:
            st = os.stat(src)
        except OSError:
            kept[rel] = "gone"
            continue
        if (st.st_size, st.st_mtime_ns) != (m["size"], m["mtime_ns"]):
            kept[rel] = "written to since the seal: stays"
            continue
        dst = os.path.join(cfg.archive, HELD, man["name"], rel)
        if os.path.exists(dst):
            kept[rel] = "a held copy is already there"
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.rename(src, dst)
        except OSError as e:
            kept[rel] = f"cannot move: {e.strerror}"
            continue
        man["moved"].append(rel)
    return len(man["moved"]), kept


def apply_month(cfg: Cfg, pl: Plan) -> dict[str, Any]:
    """Pack, verify, then move. Raises ArchiveError (nothing moved, the .part removed by rename to .failed) when the
    archive does not verify."""
    man = pack(cfg, pl)
    problems = verify(cfg, man)
    part = os.path.join(cfg.archive, man["name"] + ".tar.zst.part")
    if problems:
        os.replace(part, part[:-len(".part")] + ".failed")
        raise ArchiveError(f"{pl.month}: archive did not verify, nothing moved ({'; '.join(problems[:3])})")
    os.replace(part, os.path.join(cfg.archive, man["name"] + ".tar.zst"))
    _write_json(os.path.join(cfg.archive, man["name"] + ".json"), man)   # manifest first; unarchive also finds held copies a dead run did not list in "moved"
    n, kept = move_originals(cfg, man)
    _write_json(os.path.join(cfg.archive, man["name"] + ".json"), man)
    return {"month": pl.month, "name": man["name"], "archive_sha256": man["sha256"], "members": len(man["members"]),
            "moved": n, "kept": kept}


def manifests(cfg: Cfg) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(cfg.archive))
    except OSError:
        return out
    for n in names:
        if n.endswith(".json") and not n.startswith("_"):
            try:
                with open(os.path.join(cfg.archive, n)) as f:
                    out.append(json.load(f))
            except ValueError:
                pass
    return out


def unarchive(cfg: Cfg, session: str) -> list[str]:
    """Put a session's file(s) back under ~/.claude/projects (mtime kept, so relic-scan sees it unchanged). `session`
    is the file's stem (the session id) or its relative path. Returns the paths restored."""
    hits: list[tuple[dict[str, Any], str]] = []
    for man in manifests(cfg):
        moved, back = set(man["moved"]), set(man.get("restored", []))
        # moved, or renamed into .held/ by a run that died before it wrote "moved"
        hits += [(man, rel) for rel in man["members"] if rel not in back
                 and (rel in moved or os.path.isfile(os.path.join(cfg.archive, HELD, man["name"], rel)))
                 and (rel == session or os.path.basename(rel) == session + ".jsonl" or os.path.basename(rel) == session
                      or f"/{session}/" in "/" + rel)]      # the session's subagents/ files go back with it
    if not hits:
        raise ArchiveError(f"{session}: no archived session of that name in {cfg.archive}")
    done = []
    for man, rel in hits:
        m, dst = man["members"][rel], os.path.join(cfg.projects, rel)
        if os.path.exists(dst):
            raise ArchiveError(f"{dst} already exists; not overwriting it")
        held = os.path.join(cfg.archive, HELD, man["name"], rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(held) and sha256_file(held) == m["sha256"]:
            os.rename(held, dst)
        else:
            data = _extract(cfg, man, rel)
            if hashlib.sha256(data).hexdigest() != m["sha256"]:
                raise ArchiveError(f"{rel}: extracted bytes do not match the manifest; nothing written")
            with open(dst + ".part", "wb") as f:
                f.write(data)
            os.utime(dst + ".part", ns=(m["mtime_ns"], m["mtime_ns"]))
            os.replace(dst + ".part", dst)
        man.setdefault("restored", []).append(rel)
        _write_json(os.path.join(cfg.archive, man["name"] + ".json"), man)
        done.append(dst)
    return done


def _extract(cfg: Cfg, man: dict[str, Any], rel: str) -> bytes:
    with open(os.path.join(cfg.archive, man["name"] + ".tar.zst"), "rb") as raw, \
            zstandard.ZstdDecompressor().stream_reader(raw) as z, tarfile.open(fileobj=z, mode="r|") as tar:
        for ti in tar:
            if ti.name == rel:
                f = tar.extractfile(ti)
                return f.read() if f else b""
    raise ArchiveError(f"{rel}: not in {man['name']}.tar.zst")


def _is_month(a: str) -> bool:
    return len(a) == 7 and a[4] == "-" and a[:4].isdigit() and a[5:].isdigit() and 1 <= int(a[5:]) <= 12


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n} B"


def cli(cmd: str, args: list[str]) -> int:
    """`relic5 archive [--dry-run | --apply] [YYYY-MM ...]` and `relic5 unarchive <session>`. Exit 0 done, 1 a month
    did not verify or a file could not be restored, 2 usage / not opted in."""
    import sys
    try:
        cfg = load_cfg()
        if cmd == "unarchive":
            if not args:
                print("usage: relic5 unarchive <session>", file=sys.stderr)
                return 2
            for p in unarchive(cfg, args[0]):
                print(f"restored {p}")
            return 0
        if "--apply" in args and "--dry-run" in args:
            print("relic5 archive: --apply and --dry-run are opposites", file=sys.stderr)
            return 2
        bad = [a for a in args if a not in ("--apply", "--dry-run") and not _is_month(a)]
        if bad:
            print(f"relic5 archive: {bad[0]!r} is not --apply, --dry-run or a month (YYYY-MM). Nothing was changed.", file=sys.stderr)
            return 2
        apply = "--apply" in args
        if apply and not cfg.apply:
            print(f"relic5 archive --apply: this machine has not opted in. Put {{\"apply\": true}} in {config_path()} "
                  "(docs/ARCHIVE.md). Nothing was changed.", file=sys.stderr)
            return 2
        forgets = "" if keeps_gone_sessions(cfg.scan) else (
            f"the index in {cfg.scan} is from a relic-scan before v26.12.24-alpha.922, which forgets title, folder and branch of every "
            "session whose file moves away. Update relic-scan and let it run once.")
        if apply and forgets:
            print(f"relic5 archive --apply: {forgets} Nothing was changed.", file=sys.stderr)
            return 2
        plans, waiting = plan(cfg, [a for a in args if not a.startswith("--")] or None)
        total = sum(p.bytes for p in plans)
        for m, why in sorted(waiting.items()):
            print(f"{m}  stays: {why}")
        for pl in plans:
            sk = ("; skipped " + ", ".join(f"{n} {w}" for w, n in sorted(pl.skipped.items()))) if pl.skipped else ""
            print(f"{pl.month}  {len(pl.files):>6} files  {human(pl.bytes):>9}{sk}")
        if not apply:
            print(f"dry run: {sum(len(p.files) for p in plans)} files, {human(total)} would move to {cfg.archive}/{HELD} "
                  "(relic5 archive --apply, once this machine has opted in)" + (f"\nnot yet: {forgets}" if forgets else ""))
            return 0
        rc = 0
        os.makedirs(cfg.archive, exist_ok=True)
        lock = open(os.path.join(cfg.archive, "_lock"), "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"relic5 archive: another archive --apply is already running ({cfg.archive}/_lock). Nothing was changed.", file=sys.stderr)
            return 1
        for pl in plans:
            if not pl.files:
                continue
            try:
                r = apply_month(cfg, pl)
            except ArchiveError as e:
                print(f"{e}", file=sys.stderr)
                rc = 1
                continue
            print(f"{r['month']}  archived {r['members']} files to {r['name']}.tar.zst (sha256 {r['archive_sha256'][:16]}), "
                  f"moved {r['moved']}" + (f", kept {len(r['kept'])} in place" if r["kept"] else ""))
        return rc
    except ArchiveError as e:
        print(f"relic5 {cmd}: {e}", file=sys.stderr)
        return 1
