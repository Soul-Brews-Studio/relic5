"""doctor.py: `relic5 doctor [--fix] [--json]`, the hub's "N things need you" list in a terminal (Nat, 2026-12-22:
"can we fix use relic5 cli?").

The checks are the Home page's (web/src/views/GlancePage.tsx `checks`) plus the hub's own warnings that no check already
says, read from one GET /api/status. What a machine's last push and sync check mean today is the hub's verdict
(machines.py, #405): an occasional machine that is away, or an old MISMATCH, is named under "fine", never a problem.
Not on that page: a machine that sends only text, and the homes this machine's history came from (#467).
Each problem names the command that fixes it and WHERE that command runs:

  here   this machine can run it itself: its own import, an index or embed, a backup of the hub
  hub    on the hub over ssh (~/.config/relic5/hub-ssh): an index
  <m>    another machine (mba, white): printed only, never run from here (that machine's agent runs it)
  agent  a step that starts an AI run (a month recap) or a person's call: printed only

`--fix` runs the `here` and `hub` fixes in order (import first: it pushes, indexes and embeds), then asks the hub
again and prints what is left. Nothing on another machine is touched.
"""
import json, os, re, shlex, shutil, subprocess, sys, time
from typing import Callable

from . import machines as MC
from .types_ import Json

HOUR = 3600
LEVELS = {"failed": 0, "warning": 1, "unknown": 2, "ok": 3}
# one manual pass per machine (the Home page's IMPORT; docs/IMPORT.md); any other machine: `relic5 import` there
IMPORT = {
    "white": "ssh white systemctl --user start relic-chain.service",
    "mba": "ssh mba 'RELIC5_MACHINE=mba ~/.local/bin/relic-chain'",
}


# the hub's warning that a bad check already says; "last backup failed at ..." is another thing than an old backup
SAID = {"backup": r"last backup \d+ h ago|no backup yet", "disk": r"disk: ", "seals": r"seal: ", "index": r"no BM25 index published"}


def _first(path: str) -> str:
    try:
        with open(os.path.expanduser(path)) as f:
            return f.readline().strip()
    except OSError:
        return ""


def this_machine() -> str:
    return _first(os.environ.get("RELIC5_MACHINE_FILE", "~/.config/relic5/machine")) or \
        os.uname().nodename.split(".")[0].lower()


def hub_ssh() -> str:
    return os.environ.get("RELIC5_HUB_SSH") or _first(os.environ.get("RELIC5_HUB_SSH_FILE", "~/.config/relic5/hub-ssh"))


def repo_dir() -> str | None:
    """A relic5 checkout for the bin/ scripts (backup): RELIC5_REPO, else the folder this module runs from, else ghq."""
    for c in (os.environ.get("RELIC5_REPO"), os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))):
        if c and os.path.exists(os.path.join(c, "bin", "relic5-backup")):
            return c
    try:
        out = subprocess.run(["ghq", "list", "-p", "--exact", "Soul-Brews-Studio/relic5"], capture_output=True, text=True,
                             timeout=10).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return next((p for p in out if os.path.exists(os.path.join(p, "bin", "relic5-backup"))), None)


def _age(s: float | None) -> str:
    """The page's rule (web/src/format.ts `secs`): never rounded up, and in days only from two days on."""
    if s is None:
        return "unknown"
    s = int(s)
    return f"{s // 86400} d" if s >= 2 * 86400 else f"{s // 3600} h" if s >= 2 * 3600 else f"{s // 60} min" if s >= 120 else f"{s} s"


def check(key: str, title: str, level: str, text: str, fix: str | None = None, where: str | None = None) -> Json:
    return {"key": key, "title": title, "level": level, "text": text, "fix": fix, "where": where if fix else None}


DAY = 24 * 3600


def _t(iso: str | None) -> float | None:
    from datetime import datetime
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def store_check(s: Json, me: str, store: Json) -> Json:
    """#386: this machine's own store against the hub (which lives elsewhere). The store's newest row for this machine
    (else of any machine) more than a day behind the hub's: a warning, because the store answers when the hub is down."""
    fr = (s.get("freshness") or {}).get("machines") or {}
    mine, hub = store.get("newest_ts"), (fr.get(me) or {}).get("newest_ts")
    if not (mine and hub):
        mine, hub = store.get("newest_all"), max((v.get("newest_ts") or "" for v in fr.values()), default="") or None
    a, b = _t(mine), _t(hub)
    if a is None or b is None:
        return check("store", "Local store", "unknown", f"{store.get('root')}: cannot compare its newest row with the hub's")
    if b - a <= DAY:
        return check("store", "Local store", "ok", f"{store.get('root')}: newest row {mine}, as new as the hub's")
    return check("store", "Local store", "warning",
                 f"{store.get('root')} stops at {mine}; the hub has rows to {hub} ({_age(b - a)} later). Reads ask the hub, "
                 "and this old store answers when the hub is down",
                 f"move it away if it is a former hub's (mv {store.get('root')} {store.get('root')}.old), or keep it as the "
                 "answer for when the hub is down", "agent")


def sending() -> Json | None:
    """#467: {"config": path, "off": [streams]} as relic-extract on this machine is set, or None when it cannot say (it is
    not here, its settings do not parse). Without a settings file it cuts the text alone, and the sync check then agrees."""
    path = os.pathsep.join([os.path.expanduser("~/.local/bin"), os.path.expanduser("~/.cargo/bin"), os.environ.get("PATH", "")])   # as the import looks
    exe = shutil.which("relic-extract", path=path)
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "config"], capture_output=True, text=True, timeout=10).stdout
        streams = json.loads(out[out.index("{"):])["streams"]   # after a line "# <path>  (missing: ...)"
        off = [x for x in MC.STREAMS if streams.get(x, {}).get("enabled") is False]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, AttributeError):
        return None
    named = re.match(r"# (.+?)(?:  \(|\n)", out)
    return {"config": named[1] if named else "~/.arra/relic.toml", "off": off}


def stream_check(m: str, f: Json, rows: Json, mine: bool, sends: Json | None) -> Json | None:
    """#467: a machine that leaves streams at home. This machine's own settings say it exactly. Of another one the hub has only
    the rows: text and nothing else is a new machine's defaults, but no thinking alone is only a machine that has none. A push
    sends the text first, so before one arrived whole the rows say nothing."""
    config = "~/.arra/relic.toml"
    if mine:
        off = sends["off"] if sends else []
        config = sends["config"] if sends else config
    else:
        n = {x: (rows.get(x) or {}).get("rows") or 0 for x in MC.STREAMS}
        off = ["thinking", "tools"] if n["text"] and not (n["thinking"] or n["tools"]) else []
    off = [x for x in off if x not in (f.get("streams_off") or [])]
    if not off or (not mine and (f.get("push_age_s") is None or f.get("state") == "away")):   # away: nobody is there to change it
        return None
    names = " and ".join(off)
    text = ("sends only text: " if off == ["thinking", "tools"] else "") + \
        (f"{names} {'is' if len(off) == 1 else 'are'} off in {config}" if mine else f"the hub has no rows of {names} from it")
    return check("s-" + m, f"{m}'s streams", "warning", text,
                 f"enabled = true under {' and '.join(f'[extract.streams.{x}]' for x in off)} in {config}, then relic5 import; "
                 f"if it is on purpose, on the hub: relic5 streams-off {' '.join(f'{m}:{x}' for x in off)}", "agent" if mine else m)


# an agent's own home below ~: ~/.claude1, ~/.codex-team/1, ~/.omp/agent, ~/.config/claude. ~/.from-m5/.claude is none
OWN = re.compile(r"\.(?:claude|codex|omp|thclaws|config/claude)")


def homes_check(me: str, homes: list[Json]) -> Json | None:
    """#467: relic-scan reads every agent home below ~, also one in a folder copied from another computer, and files its
    sessions under this machine. Whether it is a copy or a project's own .claude only a person knows: named, not counted."""
    top = os.path.expanduser("~").rstrip("/") + "/"
    far: dict[str, int] = {}
    for h in homes:
        p = h.get("home") or ""
        own = p.startswith(top) and OWN.match(p[len(top):]) and h.get("kind") not in ("mirror", "backup")   # ~/.claude/from-m5
        if h.get("machine") == me and p and not own:
            far["~/" + p[len(top):] if p.startswith(top) else p] = h.get("sessions") or 0
    if not far:
        return None
    most = sorted(far, key=lambda p: -far[p])
    return check("homes", "Homes", "unknown", "history of this machine also comes from " + ", ".join(f"{p} ({far[p]:,} sessions)" for p in most[:3]) +
                 (f" and {len(most) - 3} more" if len(most) > 3 else "") +
                 "; a folder copied from another computer belongs in relic-scan's exclude list, docs/MACHINES.md")


def checks(s: Json, me: str, store: Json | None = None, sends: Json | None = None, homes: list[Json] | None = None) -> list[Json]:
    """The Home page's checks, from one /api/status, with where each fix runs as seen from machine `me`; and what only this
    machine knows: its own store, what relic-extract sends (`sending`), the homes its history came from."""
    out: list[Json] = []
    if store:
        out.append(store_check(s, me, store))
    copy = bool(s.get("copy"))
    fr = (s.get("freshness") or {}).get("machines") or {}
    # `fr` has every folder of the hub; the others only those with indexed rows, or with a push that arrived whole
    names = sorted(m for m in {**(s.get("machines") or {}), **(s.get("versions") or {}), **fr} if not m.endswith("-import"))
    for m in [] if copy else names:
        f, mine = fr.get(m) or {}, m == me
        sync, age = f.get("sync") or "", f.get("push_age_s")
        state = f.get("state") or MC.judge(f, time.time())[0]   # an older hub does not say: the same rule here
        if state == "away" and mine:   # this machine asks: it is here, and its newest history is not on the hub
            state = "unknown" if age is None else "late"
        level = {"mismatch": "failed", "late": "warning", "unknown": "warning" if mine else "unknown",
                 "away": "ok", "stale": "ok", "ok": "ok"}.get(state, "unknown")   # a word of a later hub is no all-clear
        when, counts = MC.said(sync)
        # relic-chain sends its check with the next push, so a run of it could only make the red one stale
        run = IMPORT.get(m) if state != "mismatch" else None
        text = {"mismatch": f"its last check{f' ({when})' if when else ''} found other counts on the hub than on the machine: {counts}",
                "late": f"no push for {_age(age)}: imports are manual, run one" if not f.get("partial") else
                        f"it is there, and no push arrived whole for {_age(age)}: its import says what fails",
                "away": f"away {_age(age)}" if age is not None else "away",
                "stale": f"pushed {_age(age)} ago; its MISMATCH of {sync[:10]} is stale, the next import compares again",
                "unknown": "no push arrived whole yet: its import says what fails" if f.get("partial") else "no push seen",
                "ok": f"pushed {_age(age)} ago"}.get(state, f"the hub calls it {state}, and this relic5 does not know that word")
        out.append(check("m-" + m, m, level, text, None if level == "ok" else "relic5 import" if mine else
                         run or f"ssh {m} 'RELIC5_MACHINE={m} ~/.local/bin/relic5 import'", "here" if mine else m) | {"state": state})
        if c := stream_check(m, f | {"state": state}, (s.get("machines") or {}).get(m) or {}, mine, sends):
            out.append(c)
    if not copy and me in names and (c := homes_check(me, homes or [])):
        out.append(c)
    fts = ((s.get("freshness") or {}).get("fts") or {}).get("age_s")
    pusher = me in names   # this machine pushes: its import pushes its newest history first, then indexes
    # the hub indexes and embeds by itself (#442): what waits its turn there needs nobody (GlancePage.tsx `selfDone`)
    q = s.get("queue") or {}
    qi, qe = q.get("index") or {}, q.get("embed") or {}
    indexes = bool(q.get("auto")) and not qi.get("error") and \
        not any(re.match(r"month \S+: parts newer", w) for w in s.get("warnings") or [])
    embeds = bool(q.get("auto")) and bool(qe.get("embedder")) and not qe.get("error")
    late = fts is not None and fts > HOUR and not copy and not indexes   # a copy's index is as old as the copy
    out.append(check("index", "Search index", "failed" if fts is None else "warning" if late else "ok",
                     "no BM25 index is published" if fts is None else f"rebuilt {_age(fts)} ago; every push before that is searchable",
                     None if fts is not None and not late else "relic5 import" if pusher else "relic5 index --wait",
                     "here" if pusher else "hub"))
    pend = ((s.get("watermarks") or {}).get("vectors") or {}).get("pending")
    out.append(check("vectors", "Vectors", "unknown" if pend is None else "warning" if pend and not embeds else "ok",
                     f"{pend:,} messages wait to be embedded" + (", the hub does it by itself" if embeds else "") if pend else
                     "every message long enough to embed has a vector", "relic5 embed" if pend and not embeds else None, "here"))
    if not copy:
        b = s.get("backup") or {}
        stale = not b.get("at") or (b.get("age_s") or 0) > 36 * HOUR
        out.append(check("backup", "Backup", "failed" if not b.get("at") else "warning" if stale else "ok",
                         f"newest snapshot {_age(b.get('age_s'))} old, on {b.get('host')}" if b.get("at") else "no snapshot of the hub exists yet",
                         "bin/relic5-backup && bin/relic5-restore-test" if stale else None, "here"))
    d = (s.get("store") or {}).get("disk") or {}
    pct, few = d.get("free_pct"), (d.get("free") or 0) < 100e9
    if pct is not None:
        out.append(check("disk", f"Disk on {s.get('hub_machine') or 'the hub'}",
                         "failed" if few and pct < 10 else "warning" if few and pct < 20 else "ok",
                         f"{pct}% ({(d.get('free') or 0) / 1e9:.0f} GB) free", "relic5 gc" if few and pct < 20 else None, "hub"))
    sv = (s.get("seals") or {}).get("verify")
    if sv:
        probs = sv.get("problems") or []
        out.append(check("seals", "Sealed months", "failed" if probs else "ok",
                         f"{len(probs)} sealed month(s) changed on the hub: {'; '.join(probs[:3])}{' …' if len(probs) > 3 else ''}"
                         if probs else f"{sv.get('checked')} machine-months checked",
                         "relic5 seals --verify" if probs else None, "hub"))
    # the hub's own warnings that no check above already says: a check that is bad says its own (GlancePage.tsx `untold`). An
    # index that is only old says nothing of one that is missing here (a hub on a bucket has its own copy of it)
    bad = {c["key"] for c in problems(out) if c["key"] != "index" or fts is None}
    said = {c["key"] for c in out}
    for w in s.get("warnings") or []:
        of = re.match(r"machine (\S+): .*SYNC MISMATCH", w)
        if of and f"m-{of[1]}" in said or any(k in bad and re.match(r, w) for k, r in SAID.items()):
            continue
        fix, where = None, None
        if w.startswith("month recap missing for "):
            mo = w.split("for ", 1)[1].split()[0]
            fix, where = f"bin/relic5-month-recap {mo}", "agent"
        elif w.startswith("readings:"):
            fix, where = "relic-extract report/readings.py, then relic5-push (on the machine that makes readings)", "agent"
        elif "differs between machines" in w:
            fix, where = "update it on the older machines (each machine's own agent)", "agent"
        out.append(check("warn", "The hub warns", "warning", w, fix, where))
    return sorted(out, key=lambda c: LEVELS[c["level"]])


def problems(cs: list[Json]) -> list[Json]:
    """What needs you. As on Home, a check that cannot tell ("unknown") is named but not counted."""
    return [c for c in cs if c["level"] in ("failed", "warning")]


def render(cs: list[Json], me: str) -> str:
    bad = problems(cs)
    head = f"relic5 doctor ({me}): " + (f"{len(bad)} thing(s) need you" if bad else "nothing needs you")
    lines = [head, ""]
    for c in bad:
        lines.append(f"  {c['level'].upper():<8} {c['title']}: {c['text']}")
        if c["fix"]:
            who = {"here": "run here", "hub": "on the hub", "agent": "by hand / an agent"}.get(c["where"], f"on {c['where']}")
            lines.append(f"           fix ({who}): {c['fix']}")
    ok = [c["title"] + (f" ({c['text']})" if c.get("state") in ("away", "stale") else "") for c in cs if c["level"] == "ok"]
    if unknown := [f"{c['title']} ({c['text']})" for c in cs if c["level"] == "unknown"]:
        lines += ["", "  cannot tell: " + ", ".join(unknown)]
    if ok:
        lines += ["", "  fine: " + ", ".join(ok)]
    if any(c["where"] in ("here", "hub") for c in bad):
        lines += ["", "  `relic5 doctor --fix` runs the fixes marked \"run here\" and \"on the hub\"; nothing else is touched."]
    return "\n".join(lines)


Runner = Callable[[list[str], str], int]


def _run(argv: list[str], label: str) -> int:
    print(f"\n== {label}: {' '.join(shlex.quote(a) for a in argv)}", flush=True)
    try:
        return subprocess.call(argv)
    except OSError as ex:
        print(f"relic5 doctor: {label}: {ex}", file=sys.stderr)
        return 127


def fix(cs: list[Json], me: str, run: Runner = _run) -> list[tuple[str, int]]:
    """Run the fixes this machine may run, in order: its import (push + index + embed), an index on the hub if the
    import did not cover it, an embed, a backup with its restore test. -> [(step, exit code)]."""
    want = {c["key"] for c in problems(cs) if c["where"] in ("here", "hub") and c["fix"]}
    done: list[tuple[str, int]] = []
    if f"m-{me}" in want or ("index" in want and any(c["key"] == "index" and c["fix"] == "relic5 import" for c in cs)):
        done.append(("import", run(["relic5", "import"], f"import from {me} (scan, push, index, embed)")))
    elif "index" in want:
        hub = hub_ssh()
        if hub and hub != "local":
            cmd = ("export PATH=$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH; "
                   "if [ -x ~/relic5/app/.venv/bin/relic5 ]; then ~/relic5/app/.venv/bin/relic5 index --wait; else relic5 index --wait; fi")
            done.append(("index", run(["ssh", "-o", "BatchMode=yes", hub, cmd], f"index on the hub ({hub})")))
        else:
            done.append(("index", run(["relic5", "index", "--wait"], "index here (this machine is the hub)")))
    if "vectors" in want and f"m-{me}" not in want:
        done.append(("embed", run(["relic5", "embed"], "embed the missing chunks")))
    if "backup" in want:
        repo = repo_dir()
        if not repo:
            print("relic5 doctor: backup needs a relic5 checkout (RELIC5_REPO, or ghq get Soul-Brews-Studio/relic5)", file=sys.stderr)
            done.append(("backup", 2))
        else:
            rc = run([os.path.join(repo, "bin", "relic5-backup")], "back up the hub")
            done.append(("backup", rc))
            if rc == 0:
                done.append(("restore-test", run([os.path.join(repo, "bin", "relic5-restore-test")], "restore-test the snapshot")))
    return done


def main(rest: list[str], status: Callable[[], Json], store: Callable[[], Json | None] = lambda: None,
         sends: Callable[[], Json | None] = lambda: None, homes: Callable[[], list[Json]] = lambda: []) -> int:
    me = this_machine()
    cs = checks(status(), me, store(), sends(), homes())
    if "--json" in rest and "--fix" not in rest:
        print(json.dumps({"machine": me, "checks": cs}, ensure_ascii=False, indent=1))
        return 1 if problems(cs) else 0
    print(render(cs, me))
    if "--fix" not in rest:
        return 1 if problems(cs) else 0
    t0 = time.time()
    done = fix(cs, me)
    if not done:
        print("\nnothing to fix from this machine.")
    else:
        print("\n" + "\n".join(f"  {'ok' if rc == 0 else f'FAILED (exit {rc})'}  {step}" for step, rc in done) +
              f"\n  ({int(time.time() - t0)} s)")
    print("\n" + render(checks(status(), me, store(), sends(), homes()), me))
    return 0 if all(rc == 0 for _, rc in done) else 1
