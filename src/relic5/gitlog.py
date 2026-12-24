"""gitlog.py: git commits as their own search layer, the record of the work from before any transcript survived.

Claude Code co-wrote commits from 2025-03-25 (laris-co/esphome-fw, "Fix template paths for ESPHome builds"), but the
oldest transcript left on any machine is from 2025-09-19: Claude Code deletes transcripts after 30 days by default.
About 900 commits of March to September 2025 are the only trace of those months (session 6f5563d6, 2026-10-22).
relic5-push sends one raw `git log --all --no-merges` per repo of `ghq list`:

  <root>/parts/<machine>/git/<host>/<org>/<repo>.log     %H %aI %cI %an %ae %s %b, fields split by 0x1f, commits by 0x1e

and `relic5 index` turns every commit into one row of index/_git/commits.parquet, which fts.py indexes as the "git"
layer (relic_search with: "git"). The fold: one row per commit hash, whichever machines and clones hold it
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
import fnmatch, functools, hashlib, os, re
from collections import Counter
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from itertools import batched
from typing import TypedDict
from . import store as rfs

CLAUDE = re.compile(r"co-authored-by:\s*claude|generated with \[?claude code|noreply@anthropic\.com", re.I)
CODEX = re.compile(r"co-authored-by:\s*codex|generated with \[?codex|noreply@openai\.com", re.I)
OWN_SHARE = 0.10
PIECE = 4 * 2**20   # bytes of a log read at a time
ROWS = 5_000        # rows made at a time: 4.5 KB each before Arrow has them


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


def rows(root: str) -> Iterator[CommitRow]:
    """One row per commit, in the order of the logs: the first log that has it names it, `machines` and `repos` name all."""
    own = own_patterns()
    logs = files(root)
    orgs = ["/".join(repo.split("/")[:2]) for _, repo, _ in logs]

    @functools.cache
    def ours(email: bytes) -> bool:
        return any(fnmatch.fnmatchcase(email.decode("utf-8", "replace").lower(), p) for p in own)

    # {commit: the numbers of its logs}. Commits of the same logs share one tuple: 130 bytes a commit, not 4.5 KB
    where: dict[bytes, tuple[int, ...]] = {}
    tuples: dict[tuple[int, ...], tuple[int, ...]] = {}
    total, mine = Counter[str](), Counter[str]()
    for n, (_, _, path) in enumerate(logs):
        for c in commits(path):
            total[orgs[n]] += 1
            mine[orgs[n]] += ours(c[4])
            key = bytes.fromhex(c[0].decode())
            if n not in (at := where.get(key, ())):
                where[key] = tuples.setdefault((*at, n), (*at, n))
    our_orgs = {o for o in total if not own or mine[o] >= OWN_SHARE * total[o] > 0}

    @functools.cache
    def kept(at: tuple[int, ...], by_us: bool) -> tuple[int, list[str], list[str]]:
        """(the first log that counts, its machines, its repos); (-1, [], []) when none does."""
        ls = [n for n in at if by_us or orgs[n] in our_orgs]
        return ls[0] if ls else -1, sorted({logs[n][0] for n in ls}), sorted({logs[n][1] for n in ls})

    for n, (machine, repo, path) in enumerate(logs):
        short = repo.split("/", 1)[-1]
        for c in commits(path):
            key = bytes.fromhex(c[0].decode())
            at = where.get(key, ())   # empty: written already, or new since the first reading (the next run has it)
            first, machines, repos = kept(at, ours(c[4]))
            if first != n:
                continue
            del where[key]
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
                   "path": os.path.relpath(path, root), "hash": h, "repo": repo, "repos": repos,
                   "author": name, "email": email, "committed": committed, "ours": ours(c[4])}


def table(root: str) -> str:
    return os.path.join(root, "index", "_git", "commits.parquet")


def sig(root: str) -> list[list[str | int]]:
    """The pushed logs, plus the git-own patterns: a new identity rebuilds the table."""
    logs: list[list[str | int]] = [[os.path.relpath(p, root), rfs.getsize(p), int(rfs.getmtime(p))] for _, _, p in files(root)]
    return logs + [["git-own", *own_patterns()]] if logs else []


def build(root: str) -> str | None:
    """Write index/_git/commits.parquet, by time, when the pushed logs changed; returns its path (None: no logs)."""
    import duckdb, pyarrow as pa, pyarrow.parquet as pq
    from .fts import BATCH, spans
    p = table(root)
    sp = os.path.join(os.path.dirname(p), "sig.json")
    s = sig(root)
    if not s:
        return None
    if rfs.exists(p) and rfs.exists(sp) and rfs.read_json(sp) == s:
        return p
    kinds = {int: pa.int64(), bool: pa.bool_(), str: pa.string(), list[str]: pa.list_(pa.string())}
    schema = pa.schema([(k, kinds[t]) for k, t in CommitRow.__annotations__.items()])
    tmp = os.path.join(rfs.cache_dir(root, "index", "_git"), ".tmp")   # one name, so that the next run clears what a killed one left
    rfs.rmtree(tmp)
    os.makedirs(tmp)
    try:
        folded, done = os.path.join(tmp, "folded.parquet"), os.path.join(tmp, "commits.parquet")
        with pq.ParquetWriter(folded, schema) as w:
            for some in batched(rows(root), ROWS):
                w.write_batch(pa.RecordBatch.from_pylist(list(some), schema=schema))
        # sorted whole they need 2 GB, in memory or on the disk
        with duckdb.connect(config={"memory_limit": "1GB", "temp_directory": os.path.join(tmp, "sort")}) as con, pq.ParquetWriter(done, schema) as w:
            for when in spans(con, [folded]):
                for b in con.execute(f"SELECT * FROM read_parquet(?) WHERE {when} ORDER BY ts, msgkey", [folded]).to_arrow_reader(BATCH):
                    w.write_batch(b)
        rfs.replace(done, p)
    finally:
        rfs.rmtree(tmp)
    rfs.write_json(sp, s)
    return p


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
    p = table(root)
    if not rfs.exists(p):
        return None
    import duckdb
    with rfs.duck(duckdb.connect(), root) as con:   # counted there: as Python rows they took 0.9 GB of the server (#429)
        months = con.execute(f"""SELECT month, count(*), count(*) FILTER (role = 'commit-claude'), count(*) FILTER (role = 'commit-codex')
                                 FROM read_parquet('{p}') GROUP BY 1 ORDER BY 1""").fetchall()
        ours, repos, first = con.execute(f"""SELECT count(*) FILTER (ours), count(DISTINCT repo), min(ts_th) FILTER (role = 'commit-claude')
                                             FROM read_parquet('{p}')""").fetchall()[0]
    return {"commits": sum(m[1] for m in months), "ours": ours, "claude": sum(m[2] for m in months), "codex": sum(m[3] for m in months),
            "repos": repos, "first_claude": first, "months": {m: {"commits": n, "claude": a, "codex": x} for m, n, a, x in months}}
