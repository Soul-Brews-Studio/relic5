"""gitlog.py: git commits as their own search layer, the record of the work from before any transcript survived.

Claude Code co-wrote commits from 2025-03-25 (laris-co/esphome-fw, "Fix template paths for ESPHome builds"), but the
oldest transcript left on any machine is from 2025-09-19: Claude Code deletes transcripts after 30 days by default.
About 900 commits of March to September 2025 are the only trace of those months (session 6f5563d6, 2026-10-22).
relic5-push sends one raw `git log --all --no-merges` per repo of `ghq list`:

  <root>/parts/<machine>/git/<host>/<org>/<repo>.log     %H %aI %cI %an %ae %s %b, fields split by 0x1f, commits by 0x1e

and `relic5 index` turns every commit into one row, which fts.py indexes as the "git" layer (relic_search with: "git"). The
rows are in two files (#456): index/_git/open.parquet has the commits of this month, and in its first two weeks of the last
one too; commits.parquet has the older ones, and is made again only when one of its rows would change. Of 6,700 new commits
in eleven days 3 were older, and with one file each of them cost 45 s and 1.4 GB. A machine without git or ghq pushes no
logs, and a hub needs neither: it reads what was pushed. The fold: one row per commit hash, whichever machines and clones hold it
(`machines`, `repos`). A hub that keeps every commit has 1.3 million of them, so the logs are read twice and never held
(#429): first which logs have a commit, then the rows, sorted by time one span after the other.

Whose commits: a ghq tree also holds open-source clones (m5, 2026-10-24: 625k commits in 1,087 repos, litellm alone 58k,
and other people's Claude commits from 2025-03-06 on). Our identities are the lines of the hub's git-own file
(`RELIC5_GIT_OWN`, default /config/git-own or ~/.config/relic5/git-own: an email or a glob per line, matched without
case against the author email). An org is ours when our identities wrote at least OWN_SHARE of its commits (laris-co
94%, Soul-Brews-Studio 62%, a client's 11%; open-source orgs under 1%): every commit of it is kept, the team's too.
Elsewhere only the commits we wrote are kept. No git-own file: every commit is kept, and `ours` is false everywhere.

role = commit-claude when Claude co-wrote it (a Co-Authored-By: Claude line, or "Generated with
Claude Code"), commit-codex for Codex, else commit; sid = "git:<host>/<org>/<repo>", ts = the author date.
"""
import fnmatch, functools, hashlib, os, re, time
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from itertools import batched
from typing import TypedDict
from . import store as rfs
from .parts import sql_list, this_month

CLAUDE = re.compile(r"co-authored-by:\s*claude|generated with \[?claude code|noreply@anthropic\.com", re.I)
CODEX = re.compile(r"co-authored-by:\s*codex|generated with \[?codex|noreply@openai\.com", re.I)
OWN_SHARE = 0.10
PIECE = 4 * 2**20   # bytes of a log read at a time
ROWS = 5_000        # rows made at a time: 4.5 KB each before Arrow has them
LATE = timedelta(days=14)   # commits of last month still come in so long after its end: branches that are merged or pushed late
FORM = 1            # raise it when a row is made in another way: the older commits are not made again for weeks
OLD, OURS = 2, 1    # what is known of a commit beside its logs (rows)


class CommitRow(TypedDict):
    """One commit as gitlog.py indexes it (the columns fts.py reads, plus the commit's own)."""
    machine: str
    machines: list[str]
    msgkey: str
    chunk: int
    key: str
    month: str
    sid: str
    ts: str
    ts_th: str
    role: str
    engine: str
    cat: str
    title: str
    text: str
    path: str
    hash: str
    repo: str
    repos: list[str]
    author: str
    email: str
    committed: str
    ours: bool


def own_file() -> str:
    return os.environ.get("RELIC5_GIT_OWN") or next(
        (p for p in ("/config/git-own", os.path.expanduser("~/.config/relic5/git-own")) if rfs.exists(p)), "")


def own_patterns() -> list[str]:
    p = own_file()
    if not p or not rfs.exists(p):
        return []
    return [l.strip().lower() for l in open(p) if l.strip() and not l.startswith("#")]


def files(root: str) -> list[tuple[str, str, str]]:
    """[(machine, repo, path)] of every pushed log; repo = '<host>/<org>/<repo>'."""
    out: list[tuple[str, str, str]] = []
    pdir = os.path.join(root, "parts")
    for machine in sorted(rfs.listdir(pdir)) if rfs.isdir(pdir) else []:
        base = os.path.join(pdir, machine, "git")
        for d, _, fs in sorted(rfs.walk(base)):
            for f in sorted(fs):
                if f.endswith(".log") and not f.startswith("."):
                    p = os.path.join(d, f)
                    out.append((machine, os.path.relpath(p, base)[:-4], p))
    return out


def role(subject: str, body: str) -> str:
    t = subject + "\n" + body
    return "commit-claude" if CLAUDE.search(t) else "commit-codex" if CODEX.search(t) else "commit"


def _when(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def commits(path: str) -> Iterator[list[bytes]]:
    """[hash, author date, commit date, name, email, subject, body] of every commit in one log; a broken record is
    skipped. Read in pieces: the log of a large project has 120 MB."""
    def records() -> Iterator[bytes]:
        rest = b""
        with rfs.open_input(path) as f:
            while piece := f.read(PIECE):
                *whole, rest = (rest + piece).split(b"\x1e")
                yield from whole
        yield rest

    for rec in records():
        fields = rec.lstrip(b"\n").split(b"\x1f")
        if len(fields) == 7 and re.fullmatch(rb"[0-9a-f]{40}", fields[0]):
            yield fields


class Fold:
    """The commits of all logs, each once. The logs are read here, and the rows are made in a second reading (rows)."""

    def __init__(self, root: str, cut: str) -> None:
        self.root, self.cut, self.logs = root, cut, files(root)
        own, orgs = own_patterns(), ["/".join(repo.split("/")[:2]) for _, repo, _ in self.logs]

        @functools.cache
        def ours(email: bytes) -> bool:
            return any(fnmatch.fnmatchcase(email.decode("utf-8", "replace").lower(), p) for p in own)

        # {commit: (OLD | OURS, the numbers of its logs)}. Commits of the same logs share one tuple: 130 bytes a commit, not 4.5 KB
        self.where: dict[bytes, tuple[int, ...]] = {}
        tuples: dict[tuple[int, ...], tuple[int, ...]] = {}
        total, mine = Counter[str](), Counter[str]()
        early = (datetime.fromisoformat(cut + "-01") - timedelta(days=2)).strftime("%Y-%m-%d").encode()   # old in any time zone
        for n, (_, _, path) in enumerate(self.logs):
            for c in commits(path):
                by_us = ours(c[4])
                total[orgs[n]] += 1
                mine[orgs[n]] += by_us
                key = bytes.fromhex(c[0].decode())
                at = self.where.get(key) or (OURS * by_us + OLD * (self._month(c, early) < cut),)
                if n not in at[1:]:
                    self.where[key] = tuples.setdefault((*at, n), (*at, n))
        our_orgs = {o for o in total if not own or mine[o] >= OWN_SHARE * total[o] > 0}
        # {what stands in `where`: (the first log that counts, its machines, its repos)}, without the commits that are not kept
        self.kept: dict[tuple[int, ...], tuple[int, list[str], list[str]]] = {}
        for at in set(self.where.values()):
            if ls := [n for n in at[1:] if at[0] & OURS or orgs[n] in our_orgs]:
                self.kept[at] = ls[0], sorted({self.logs[n][0] for n in ls}), sorted({self.logs[n][1] for n in ls})

    @staticmethod
    def _month(c: list[bytes], early: bytes) -> str:
        """Its month in Bangkok; "" for one that is long before the cut (told without reading the date, for there are
        millions), or has no time."""
        if re.match(rb"\d{4}-\d\d-\d\dT", c[1]) and c[1][:10] < early:
            return ""
        ts = _when(c[1].decode("utf-8", "replace")) or _when(c[2].decode("utf-8", "replace"))
        return (ts + timedelta(hours=7)).strftime("%Y-%m") if ts else ""

    def old(self) -> str:
        """What the rows of the older commits are made of, in a few letters: which commits, and for each its logs."""
        xor: dict[tuple[int, ...], int] = {}
        for key, at in self.where.items():
            if at[0] & OLD and at in self.kept:
                xor[at] = xor.get(at, 0) ^ int.from_bytes(key)
        parts: dict[str, int] = {}
        for at, x in xor.items():
            first, machines, repos = self.kept[at]
            name = repr((self.logs[first][2][len(self.root):], machines, repos, at[0] & OURS))
            parts[name] = parts.get(name, 0) ^ x
        return hashlib.md5(repr((FORM, self.cut, sorted(parts.items()))).encode()).hexdigest()

    def rows(self, old: bool) -> Iterator[CommitRow]:
        """One row per commit, older ones or those of the open months, in the order of the logs: the first log that has it
        names it, `machines` and `repos` name all."""
        mine = {at: k for at, k in self.kept.items() if bool(at[0] & OLD) == old}
        needed, done = {first for first, _, _ in mine.values()}, set[bytes]()
        for n, (machine, repo, path) in enumerate(self.logs):
            if n not in needed:
                continue
            short = repo.split("/", 1)[-1]
            for c in commits(path):
                key = bytes.fromhex(c[0].decode())
                at = self.where.get(key, ())   # empty: new since the first reading (the next run has it)
                if at not in mine or key in done:
                    continue
                first, machines, repos = mine[at]
                if first != n:
                    continue
                done.add(key)
                h, authored, committed, name, email, subject, body = (x.decode("utf-8", "replace") for x in c)
                body = body.strip()
                ts = _when(authored) or _when(committed)
                if ts is None:
                    continue
                msgkey = hashlib.md5(f"git\n{h}".encode()).hexdigest()
                th = (ts + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%S.000+07:00")
                yield {"machine": machine, "machines": machines, "msgkey": msgkey, "chunk": 0, "key": msgkey,
                       "month": th[:7], "sid": f"git:{repo}", "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "ts_th": th,
                       "role": role(subject, body), "engine": "git", "cat": short, "title": subject,
                       "text": "\n\n".join(x for x in (subject, body, f"{short} {h[:12]} by {name}") if x),
                       "path": os.path.relpath(path, self.root), "hash": h, "repo": repo, "repos": repos,
                       "author": name, "email": email, "committed": committed, "ours": bool(at[0] & OURS)}


def table(root: str) -> str:
    """The older commits, or all of them on a hub that has not indexed since #456."""
    return os.path.join(root, "index", "_git", "commits.parquet")


def open_table(root: str) -> str:
    return os.path.join(root, "index", "_git", "open.parquet")


def source(root: str) -> str | None:
    """All commits, as SQL; None when there are none."""
    ps = [p for p in (table(root), open_table(root)) if rfs.exists(p)]
    return f"read_parquet({sql_list(ps)}, union_by_name = true)" if ps else None


def sig(root: str) -> list[list[str | int]]:
    """The pushed logs, plus the git-own patterns: a new identity rebuilds the table."""
    logs: list[list[str | int]] = [[os.path.relpath(p, root), rfs.getsize(p), int(rfs.getmtime(p))] for _, _, p in files(root)]
    return logs + [["git-own", *own_patterns()]] if logs else []


def _built(root: str) -> dict[str, object]:
    """What the two files were made from; {} when they were not made, or before #456."""
    p = os.path.join(os.path.dirname(table(root)), "sig.json")
    d = rfs.read_json(p) if rfs.exists(p) else {}
    return d if isinstance(d, dict) and d.get("form") == FORM and rfs.exists(table(root)) and rfs.exists(open_table(root)) else {}


def part_sig(root: str, part: str) -> dict[str, object]:
    """What the search table of one part ("history", "open") is made from, once build() is done."""
    d = _built(root)
    return {"old": d.get("old")} if part == "history" else {k: d.get(k) for k in ("logs", "cut", "form")}


def build(root: str, now: datetime | None = None, log: Callable[[str], object] = lambda s: None) -> str | None:
    """Write the files whose commits changed, by time, when the pushed logs did or a month became old; -> the path of the
    older ones (None: no logs)."""
    import duckdb, pyarrow as pa, pyarrow.parquet as pq
    from .fts import BATCH, spans
    from .window import utcnow
    s = sig(root)
    if not s:
        return None
    t, was, cut = time.time(), _built(root), this_month((now or utcnow()) - LATE)
    if was.get("logs") == s and was.get("cut") == cut:
        return table(root)
    fold = Fold(root, cut)
    old = fold.old()
    kinds = {int: pa.int64(), bool: pa.bool_(), str: pa.string(), list[str]: pa.list_(pa.string())}
    schema = pa.schema([(k, kinds[t]) for k, t in CommitRow.__annotations__.items()])
    tmp = os.path.join(rfs.cache_dir(root, "index", "_git"), ".tmp")   # one name, so that the next run clears what a killed one left
    sp, new, n = os.path.join(os.path.dirname(table(root)), "sig.json"), [], 0
    rfs.rmtree(tmp)
    os.makedirs(tmp)
    try:
        for p, is_old in ((table(root), True), (open_table(root), False)):
            if is_old and was.get("old") == old:
                continue
            folded, done = os.path.join(tmp, "folded.parquet"), os.path.join(tmp, os.path.basename(p))
            with pq.ParquetWriter(folded, schema) as w:
                for some in batched(fold.rows(is_old), ROWS):
                    w.write_batch(pa.RecordBatch.from_pylist(list(some), schema=schema))
                    n += len(some)
            # sorted whole they need 2 GB, in memory or on the disk
            with duckdb.connect(config={"memory_limit": "1GB", "temp_directory": os.path.join(tmp, "sort")}) as con, pq.ParquetWriter(done, schema) as w:
                for when in spans(con, [folded]):
                    for b in con.execute(f"SELECT * FROM read_parquet(?) WHERE {when} ORDER BY ts, msgkey", [folded]).to_arrow_reader(BATCH):
                        w.write_batch(b)
            new.append((done, p))
        if len(new) > 1 and rfs.exists(sp):   # stopped between the two, a commit would stand in both or in none: then all is made again
            rfs.remove(sp)
        for done, p in new:
            rfs.replace(done, p)
    finally:
        rfs.rmtree(tmp)
    rfs.write_json(sp, {"form": FORM, "cut": cut, "old": old, "logs": s})
    log(f"git: {n:,} commits read anew{'' if len(new) > 1 else f', those before {cut} stay'} ({time.time() - t:.1f}s)")
    return table(root)


class Counts(TypedDict):
    commits: int
    ours: int
    claude: int
    codex: int
    repos: int
    first_claude: str | None
    months: dict[str, dict[str, int]]


def counts(root: str) -> Counts | None:
    """For relic_status: commits, how many Claude or Codex co-wrote, the first Claude commit, and per Bangkok month."""
    src = source(root)
    if not src:
        return None
    import duckdb
    with rfs.duck(duckdb.connect(), root) as con:   # counted there: as Python rows they took 0.9 GB of the server (#429)
        months = con.execute(f"""SELECT month, count(*), count(*) FILTER (role = 'commit-claude'), count(*) FILTER (role = 'commit-codex')
                                 FROM {src} GROUP BY 1 ORDER BY 1""").fetchall()
        ours, repos, first = con.execute(f"""SELECT count(*) FILTER (ours), count(DISTINCT repo), min(ts_th) FILTER (role = 'commit-claude')
                                             FROM {src}""").fetchall()[0]
    return {"commits": sum(m[1] for m in months), "ours": ours, "claude": sum(m[2] for m in months), "codex": sum(m[3] for m in months),
            "repos": repos, "first_claude": first, "months": {m: {"commits": n, "claude": a, "codex": x} for m, n, a, x in months}}
