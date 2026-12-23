"""skiplist.py: sessions that stay on the machine they were written on. docs/IMPORT.md, "Keep a session at home".

~/.config/relic5/skip-sessions names them, one a line: the session's id, or its first 8 or more characters. The push is
the one door through which a machine's history reaches a hub (pushpaths.py), so that is where the list holds, whatever
relic-scan and relic-extract the machine runs, and also for what they cut before the session was listed.

`view` (on the machine, before anything is sent) builds a second folder of what may go, and bin/relic5-push reads only
that one from then on: the secrets check, the receipts and every rsync. A part without a listed row is a hard link (the
push holds relic-extract's lock), one with some is written again without them, and whatever another program may write to
meanwhile is a copy. Left out, for a listed session and every session under it:

  text, thinking, tools   rows with its id, or read from a file under its folder (<session>/subagents/...), or an exact
                          copy of such a row in another session: a fork takes its parent's messages along
  meta/sessions.parquet   its row and those of its subagents, at any depth
  readings                its session readings, and the readings of each stretch of time in which it wrote something: a
                          model read all sessions of that stretch together
  memory notes            the ones it wrote (originSessionId), and a MEMORY.md that has a line about one

`keep` (on the hub, sent there over ssh as text, so it needs nothing newer on the hub) runs before a file is replaced:
the hub's copy may have rows of a listed session from before it was listed. They go into a folder of their own,
parts/<machine>-kept-import/, and stay searchable: the push takes nothing off a hub. Whether they stay is a decision for
a person, and then it is about that one folder.

Whatever cannot be read or decided stops the push before anything is sent. Standard library and DuckDB only, because
`keep` runs as plain text on another machine.
"""
import json, os, re, shutil, sys
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

VERSION = 1            # of the rule below: another number builds the filtered files again
MANY = 20              # an id names one session, or two that begin alike; one that names more is no session id
ID = re.compile(r"[0-9a-z][0-9a-z_-]{7,}")
DATE = re.compile(r"(19|20)\d\d-?[01]\d-?[0-3]\d[t_-]?[0-9-]*")   # it would name every file with that date in its name
ORIGIN = re.compile(r"^\s*originSessionId:\s*[\"']?([^\s\"']+)", re.M)
KEPT = "-kept-import"  # "-import": to the hub, rows that came once, not a machine that should push again
COUNTED = ("text", "thinking", "tools", "vault")


class Stop(Exception):
    """Nothing may be sent."""


def read_list(path: str) -> list[str]:
    """The ids of a skip list, in lower case. `#` begins a remark. No file: no list. Anything unclear: Stop."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except FileNotFoundError as e:
        if os.path.lexists(path):
            raise Stop(f"cannot read {path} (a link to nothing)") from e
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"cannot read {path} ({type(e).__name__})") from e
    ids: list[str] = []
    for n, line in enumerate(lines, 1):
        words = line.split("#", 1)[0].lower().split()
        if not words:
            continue
        if len(words) > 1:
            raise Stop(f"{path} line {n}: one id a line (a remark goes behind a #)")
        w = words[0]
        if not ID.fullmatch(w) or not any(c.isdigit() for c in w) or DATE.fullmatch(w):
            raise Stop(f"{path} line {n}: '{w}' is no session id. Write the id, or at least its first 8 characters")
        if w not in ids:
            ids.append(w)
    return ids


# ---- which rows: one rule, in Python and in SQL ----

def _rx(ids: Iterable[str]) -> str:
    """An id at the start of a word: a sid that begins with it, <id>.jsonl, <id>/subagents/..., rollout-<date>-<id>.jsonl."""
    return "(^|[^0-9a-z])(" + "|".join(re.escape(i) for i in ids) + ")"


def named(value: object, ids: list[str]) -> bool:
    return bool(re.search(_rx(ids), str(value or "").lower()))


def _lit(p: str) -> str:
    return "'" + p.replace("'", "''") + "'"


def rows_of(con: Any, path: str, ids: list[str]) -> tuple[str, str, list[str]]:
    """(own, copied, columns) of a parquet file: SQL conditions, never NULL. own: a row of a listed session or of one
    under it (temp table `kids`). copied: another session's row with the text and the time of an own one."""
    src = f"read_parquet({_lit(path)})"
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]
    if "sid" not in cols:
        raise Stop(f"{path} has no column sid")
    rx = _rx(ids)
    own = "(" + " OR ".join(f"regexp_matches(lower(coalesce({c}, '')), '{rx}')" for c in ("sid", "parent_sid", "src_path", "path") if c in cols) + \
        " OR coalesce(sid IN (SELECT sid FROM kids), false))"
    copied = "false"
    if {"key", "ts"} <= set(cols):
        copied = f"(NOT {own} AND coalesce((key, ts) IN (SELECT (key, ts) FROM {src} WHERE {own} AND key IS NOT NULL AND ts IS NOT NULL), false))"
    return own, copied, cols


def connect(memory: str) -> Any:
    import duckdb
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 2")
    con.execute("SET temp_directory = ''")   # these rows are written nowhere else, not even for a moment
    con.execute("CREATE TEMP TABLE kids(sid VARCHAR)")
    return con


def find_kids(con: Any, table: str, ids: list[str]) -> None:
    """Fill `kids`: every session that a sessions.parquet puts under a listed one, at any depth, and the listed ones."""
    rx = _rx(ids)
    con.execute(f"""INSERT INTO kids WITH RECURSIVE t AS (SELECT sid, parent_sid FROM read_parquet({_lit(table)}) WHERE sid IS NOT NULL),
        k(sid) AS (SELECT sid FROM t WHERE regexp_matches(lower(sid), '{rx}') OR regexp_matches(lower(coalesce(parent_sid, '')), '{rx}')
                   UNION SELECT t.sid FROM t JOIN k ON t.parent_sid = k.sid) SELECT sid FROM k""")


def write_parquet(con: Any, sql: str, dst: str) -> None:
    """By way of a dot name beside it: nobody sees half a file, and no reader and no rsync takes a dot name."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dst), f".{os.path.basename(dst)}.{os.getpid()}")
    try:
        con.execute(f"COPY ({sql}) TO {_lit(tmp)} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 50000)")
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ---- on the machine ----

def bring(src: str, dst: str, copy: bool) -> None:
    """The file as it is into the view: the same file (a hard link), or one of its own that nobody else writes to."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dst), f".{os.path.basename(dst)}.{os.getpid()}")
    try:
        if copy:
            raise OSError
        os.link(src, tmp)
    except OSError:   # also: another disk, or a file system without hard links
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def same_time(src: str, dst: str) -> None:
    st = os.stat(src)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def notes(projects: str, mine: Callable[[str], bool]) -> list[str]:
    """The memory notes under a home's projects/ that a listed session wrote, and each MEMORY.md with a line about one of
    them, as paths in there. A note that cannot be read counts as one of them."""
    out: list[str] = []
    for proj in sorted(os.listdir(projects)):
        d = os.path.join(projects, proj, "memory")
        hit: list[str] = []
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if not f.endswith(".md"):
                continue
            try:
                with open(os.path.join(d, f), "rb") as fh:
                    m = ORIGIN.search(fh.read(8192).decode("utf-8", "replace"))
            except OSError:
                hit.append(f)
                continue
            if m and mine(m[1]):
                hit.append(f)
        index = os.path.join(d, "MEMORY.md")
        if hit and "MEMORY.md" not in hit and os.path.isfile(index):
            with open(index, encoding="utf-8", errors="replace") as fi:
                text = fi.read()
            if any(f in text for f in hit):
                hit.append("MEMORY.md")
        out += [f"{proj}/memory/{f}" for f in hit]
    return out


def rsync_pattern(rel: str) -> str:
    """An exclude pattern for exactly this path from the top of the transfer (rsync reads a backslash only beside a wildcard)."""
    if "\n" in rel:
        raise Stop("a memory note has a line break in its name")
    return "/" + (re.sub(r"([\\*?\[\]])", r"\\\1", rel) if any(c in rel for c in "*?[") else rel)


def without_lines(src: str, dst: str, stays: Callable[[Any], bool]) -> int:
    """The .jsonl at dst without the records `stays` names, and how many those are. One that cannot be read stays too."""
    n = 0
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    with open(src, encoding="utf-8", errors="surrogateescape") as f, open(tmp, "w", encoding="utf-8", errors="surrogateescape") as g:
        for line in f:
            if line.strip():
                try:
                    out = stays(json.loads(line))
                except (ValueError, KeyError, TypeError):
                    out = True
                if out:
                    n += 1
                    continue
            g.write(line)
    same_time(src, tmp)
    os.replace(tmp, dst)   # never a link, even when nothing was left out: these files grow in place, also right now
    return n


class View:
    """What a push may send, as a folder of its own."""

    def __init__(self, ids: list[str], out: str) -> None:
        self.ids, self.out, self.con = ids, out, connect("2GB")
        self.files: dict[str, str] = {}        # path in the view -> the original
        self.kids: set[str] = set()
        self.sids: set[str] = set()            # every session left out
        self.rows: Counter[str] = Counter()    # rows left out, per stream
        self.copies: Counter[str] = Counter()  # of them, copies in another session
        self.hits: set[str] = set()            # the ids that name something here
        self.quarters: set[str] = set()        # "YYYY-MM-DD HH:MM" (Bangkok): the quarter hours in which one of them wrote
        self.units: list[str] = []             # the window readings left out
        self.cache: dict[str, Any] = {}

    def is_mine(self, sid: object) -> bool:
        self.hits |= {i for i in self.ids if named(sid, [i])}
        return named(sid, self.ids) or str(sid) in self.kids

    def table(self, path: str) -> None:
        if not os.path.isfile(path):
            raise Stop(f"no {path}: without it nobody knows which sessions run under a listed one")
        find_kids(self.con, path, self.ids)
        self.kids = {r[0] for r in self.con.execute("SELECT sid FROM kids").fetchall()}
        self.parquet("meta/sessions.parquet", path)

    def parquet(self, rel: str, p: str) -> None:
        """One parquet file into the view: the file itself when no row stays here, else a copy without them."""
        self.files[rel], dst, con = p, os.path.join(self.out, rel), self.con
        own, copied, cols = rows_of(con, p, self.ids)
        src = f"read_parquet({_lit(p)})"
        utc = "strftime(try_cast(replace(ts, 'Z', '') AS TIMESTAMP) + INTERVAL 7 HOUR, '%Y-%m-%d %H:%M')" if "ts" in cols else "NULL"
        th = f"coalesce(replace(ts_th[:16], 'T', ' '), {utc})" if "ts_th" in cols else utc
        where = "src_path" if "src_path" in cols else "parent_sid" if "parent_sid" in cols else "NULL"
        con.execute(f"CREATE OR REPLACE TEMP TABLE own AS SELECT sid, {where} AS src, {th} AS th FROM {src} WHERE {own}")
        n, = con.execute("SELECT count(*) FROM own").fetchone()
        if not n:
            self.cache["files"].pop(rel, None)
            bring(p, dst, copy=rel.startswith("meta/"))
            return
        for sid, at in con.execute("SELECT DISTINCT sid, src FROM own").fetchall():
            self.sids |= {str(sid)} if sid and not rel.startswith("vault/") else set()
            for i in self.ids:
                if named(sid, [i]) or named(at, [i]):
                    self.hits.add(i)
        self.quarters |= {f"{t[:14]}{int(t[14:16]) // 15 * 15:02d}" for t, in con.execute("SELECT DISTINCT th FROM own WHERE th IS NOT NULL").fetchall()}
        for sid, k in con.execute(f"SELECT sid, count(*) FROM {src} WHERE {copied} GROUP BY 1").fetchall() if copied != "false" else []:
            self.copies[str(sid)] += k
            n += k
        self.rows[rel.split("/")[0]] += n
        st = os.stat(p)
        sig = [st.st_size, st.st_mtime_ns]
        if self.cache["files"].get(rel) != sig or not os.path.isfile(dst) or os.path.samefile(dst, p):
            write_parquet(con, f"SELECT * FROM {src} WHERE NOT {own} AND NOT {copied}", dst)
            same_time(p, dst)
            self.cache["files"][rel] = sig

    def sane(self) -> None:
        """A word that is no session id but looks like one would keep the whole history here, without a sound."""
        for i in self.ids:
            k = sum(1 for s in self.sids if named(s, [i]))
            if k > MANY:
                raise Stop(f"'{i}' names {k:,} sessions: that is no session id")
        stray = self.sids - self.kids - {s for s in self.sids if named(s, self.ids)}
        if len(stray) > MANY:
            raise Stop(f"the ids name the files of {len(stray):,} other sessions: one of them is no session id")

    def readings(self, folder: str) -> int:
        from .readings import window
        by_day: dict[str, list[str]] = {}
        for t in self.quarters:
            by_day.setdefault(t[:10], []).append(t)

        def in_time(d: Any) -> bool:
            w = window(str(d["unit"]))
            if w and not any(w[1] <= t < w[2] for t in by_day.get(w[1][:10], ())):
                return False
            self.units.append(str(d["unit"]))   # a unit nobody can place in time stays here as well
            return True
        n = 0
        for name, stays in (("readings", in_time), ("session-readings", lambda d: self.is_mine(d["sid"]))):
            p, rel = os.path.join(folder, name + ".jsonl"), f"report/{name}.jsonl"
            if os.path.isfile(p):
                self.files[rel] = p
                n += without_lines(p, os.path.join(self.out, rel), stays)
        return n

    def memory(self, homes: list[str]) -> int:
        """An exclude file for rsync per home, named after the home: the push refuses a home that has none."""
        d, n = os.path.join(self.out, "notes"), 0
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        for h in homes:
            if os.path.isdir(os.path.join(h, "projects")):
                rels = notes(os.path.join(h, "projects"), self.is_mine)
                n += len(rels)
                with open(os.path.join(d, h.replace("/", "%")), "w", encoding="utf-8", errors="surrogateescape") as f:
                    f.writelines(rsync_pattern(r) + "\n" for r in rels)
        return n

    def tidy(self) -> None:
        """What is gone at the source goes here too (a hard link keeps a replaced part's space in use)."""
        for s in (*COUNTED, "meta", "report"):
            d = os.path.join(self.out, s)
            for f in os.listdir(d) if os.path.isdir(d) else []:
                if f"{s}/{f}" not in self.files:
                    os.remove(os.path.join(d, f))

    def check(self) -> None:
        """Read the finished view again, all of it, with a plainer question than the one that built it."""
        for rel in self.files:
            if rel.endswith(".parquet"):
                src = f"read_parquet({_lit(os.path.join(self.out, rel))})"
                have = {r[0] for r in self.con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
                q = [f"starts_with(lower({c}), '{i}')" for c in ("sid", "parent_sid") if c in have for i in self.ids]
                q += [f"contains(lower({c}), '/{i}')" for c in ("src_path", "path") if c in have for i in self.ids]
                n, = self.con.execute(f"SELECT count(*) FROM {src} WHERE {' OR '.join(q)} OR sid IN (SELECT sid FROM kids)").fetchone()
                if n:
                    raise Stop(f"{rel}: {n} rows of a listed session are still in it")

    def question(self) -> dict[str, Any]:
        """What `keep` needs to know on the hub: the ids, and size and time of each file it is about to get."""
        files = {}
        for rel in self.files:
            if rel.endswith((".parquet", ".jsonl")):
                st = os.stat(os.path.join(self.out, rel))
                files[rel] = [st.st_size, int(st.st_mtime)]
        return {"ids": self.ids, "kids": sorted(self.kids), "units": sorted(set(self.units)), "files": files}


def view(ids: list[str], src: str, scan: str, readings: str, out: str, homes: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the view at <out>. (What it leaves out, counted; the question for `keep`.)"""
    if not ids:
        raise Stop("no session is listed")   # the push saw a list, or it had not asked
    if os.path.realpath(out) in (os.path.realpath(src), os.path.realpath(scan)):
        raise Stop("the view needs a folder of its own")
    v, cache_p = View(ids, out), os.path.join(out, ".cache.json")
    try:
        with open(cache_p) as f:
            v.cache = json.load(f)
    except (OSError, ValueError):
        pass
    table = os.path.join(scan, "sessions.parquet")
    v.cache = v.cache if v.cache.get("version") == VERSION and v.cache.get("ids") == ids else {"version": VERSION, "ids": ids, "files": {}}
    v.table(table)
    if v.cache.get("kids") != sorted(v.kids):   # a new subagent: which rows are its own has changed
        v.cache["files"], v.cache["kids"] = {}, sorted(v.kids)
    for s in COUNTED:              # all of them, whatever RELIC5_STREAMS sends: the readings need every time one of them wrote
        d = os.path.join(src, s)
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if name.endswith(".parquet") and not name.startswith(".") and os.path.isfile(os.path.join(d, name)):
                v.parquet(f"{s}/{name}", os.path.join(d, name))
    v.sane()
    for name in ("months.json", "vaults.json"):
        if os.path.isfile(os.path.join(scan, name)):
            v.files[f"meta/{name}"] = os.path.join(scan, name)
            bring(os.path.join(scan, name), os.path.join(out, "meta", name), copy=True)
    n_readings, n_notes = v.readings(readings), v.memory(homes)
    v.tidy()
    v.check()
    put(cache_p, json.dumps(v.cache))
    return {"ids": len(ids), "sessions": len(v.sids | v.kids), "rows": {s: v.rows[s] for s in COUNTED if s != "vault" or v.rows[s]},
            "notes": n_notes, "readings": n_readings, "copies": dict(v.copies), "unmatched": [i for i in ids if i not in v.hits]}, v.question()


def put(path: str, text: str) -> None:
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


# ---- on the hub ----

def keep(ask: dict[str, Any], target: str, readings: str, dry: bool) -> dict[str, int]:
    """Before a push replaces files here: the rows of listed sessions in them go to <target>-kept-import. Counts them."""
    con, ids, machine = connect("1GB"), ask["ids"], os.path.basename(target)
    con.execute("INSERT INTO kids SELECT unnest(?::VARCHAR[])", [ask["kids"]])
    table = os.path.join(target, "meta", "sessions.parquet")
    if os.path.isfile(table):   # as the hub knows them: the machine may have forgotten one
        find_kids(con, table, ids)
    got: Counter[str] = Counter()

    def replaced(rel: str, p: str) -> bool:   # rsync leaves a file of the same size and time as it is
        if not os.path.isfile(p):
            return False
        st = os.stat(p)
        return bool([st.st_size, int(st.st_mtime)] != ask["files"][rel])
    for rel in ask["files"]:
        p, dst = os.path.join(target, rel), os.path.join(target + KEPT, rel)
        if not rel.endswith(".parquet") or not replaced(rel, p):
            continue
        own, copied, cols = rows_of(con, p, ids)
        src = f"read_parquet({_lit(p)})"
        n, = con.execute(f"SELECT count(*) FROM {src} WHERE {own} OR {copied}").fetchone()
        if not n:
            continue
        got["sessions" if rel.startswith("meta/") else rel.split("/")[0]] += n
        if dry:
            continue
        key = [c for c in (("msgkey", "chunk") if "msgkey" in cols else ("sid", "base")) if c in cols]
        sql, was = f"SELECT * FROM {src} WHERE {own} OR {copied}", 0
        if os.path.isfile(dst):   # from an earlier listing: what the hub has now, and of the older ones those it has not
            old = f"read_parquet({_lit(dst)})"
            was, = con.execute(f"SELECT count(*) FROM {old}").fetchone()
            on = " AND ".join(f"o.{c} IS NOT DISTINCT FROM n.{c}" for c in key)
            sql = f"WITH n AS ({sql}) SELECT * FROM n UNION ALL BY NAME SELECT o.* FROM {old} o WHERE NOT EXISTS (SELECT 1 FROM n WHERE {on})"
        write_parquet(con, sql, dst)
        now, = con.execute(f"SELECT count(*) FROM read_parquet({_lit(dst)})").fetchone()
        if now < max(n, was):
            raise Stop(f"{rel}: {now} rows in {machine}{KEPT}, and there should be {max(n, was)}")
    if got and not dry and os.path.isfile(table) and not os.path.isfile(dst := os.path.join(target + KEPT, "meta", "sessions.parquet")):
        write_parquet(con, f"SELECT * FROM read_parquet({_lit(table)}) WHERE false", dst)   # a folder without a session table is a warning
    kids, units = {r[0] for r in con.execute("SELECT sid FROM kids").fetchall()}, set(ask["units"])
    for rel, folder in (("report/readings.jsonl", readings), ("report/session-readings.jsonl", os.path.join(readings, "sessions"))):
        p, dst = os.path.join(folder, machine + ".jsonl"), os.path.join(folder, machine + KEPT + ".jsonl")
        if rel not in ask["files"] or not replaced(rel, p):
            continue
        mine: dict[str, None] = {}
        with open(p, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    goes = d["unit"] in units if "unit" in d else named(d["sid"], ids) or d["sid"] in kids
                except (ValueError, KeyError, TypeError):
                    goes = True             # the view leaves out what nobody can read, so it would be gone here
                if goes:
                    mine[line.rstrip("\n") + "\n"] = None
        if not mine:
            continue
        got["readings"] += len(mine)
        have: list[str] = []
        if os.path.isfile(dst):
            with open(dst, encoding="utf-8", errors="surrogateescape") as f:
                have = f.readlines()
        if not dry:
            with open(dst + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
                f.writelines(have + [x for x in mine if x not in set(have)])
            os.replace(dst + ".tmp", dst)
    return dict(got)


def command(target: str, readings: str, mode: str, python: str) -> str:
    """The line for the hub's shell. Its input is the question (one line) and behind it this file: see main and on_hub."""
    from shlex import quote as q
    run = 'import sys; ask = sys.stdin.readline(); m = {"__name__": "skiplist"}; exec(compile(sys.stdin.read(), "skiplist.py", "exec"), m); sys.exit(m["on_hub"](ask, *sys.argv[1:]))'
    return (f"for p in {q(python)} \"$HOME/relic5/app/.venv/bin/python\" \"$HOME/.local/share/uv/tools/relic5/bin/python\" python3 ''; do "
            "[ -n \"$p\" ] && \"$p\" -c 'import duckdb' </dev/null >/dev/null 2>&1 && break; done; "
            "[ -n \"$p\" ] || { echo 'the hub has no python with duckdb in ~/relic5/app/.venv (or name one: RELIC5_HUB_PYTHON)' >&2; exit 1; }; "
            f"exec \"$p\" -c {q(run)} {q(target)} {q(readings)} {q(mode)}")


def on_hub(question: str, target: str, readings: str, mode: str) -> int:
    """`keep`, as the program that came over ssh."""
    try:
        got = keep(json.loads(question), target, readings, mode == "dry")
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if got:
        print("hub keeps      " + " ".join(f"{k}={got[k]}" for k in (*COUNTED, "sessions", "readings") if k in got)
              + f" (from before they were listed, in {os.path.basename(target)}{KEPT})")
    return 0


def main(argv: list[str]) -> int:
    import argparse
    a = argparse.ArgumentParser(prog="relic5.skiplist", description="Used by bin/relic5-push. Without --out: how many ids are listed.")
    a.add_argument("--list", required=True)
    for name in ("--src", "--scan", "--readings", "--out"):
        a.add_argument(name)
    a.add_argument("--home", action="append", default=[], help="a ~/.claude whose memory notes the push sends")
    a.add_argument("--target", help="this machine's folder on the hub")
    a.add_argument("--hub-python", default="")
    a.add_argument("--dry", action="store_true")
    o = a.parse_args(argv)
    try:
        ids = read_list(o.list)
        if not o.out:
            print(len(ids))
            return 0
        r, ask = view(ids, o.src, o.scan, o.readings, o.out, o.home)
        put(os.path.join(o.out, ".skipped.json"), json.dumps({"ids": r["ids"], "sessions": r["sessions"], "rows": sum(r["rows"].values())}))   # for the hub: no ids
        with open(__file__, encoding="utf-8") as f:
            put(os.path.join(o.out, ".keep.in"), json.dumps(ask) + "\n" + f.read())
        readings = os.path.join(os.path.dirname(os.path.dirname(o.target)), "readings")
        put(os.path.join(o.out, ".keep.sh"), command(o.target, readings, "dry" if o.dry else "go", o.hub_python))
    except Exception as e:
        print(f"skip list: {e if isinstance(e, Stop) else f'{type(e).__name__}: {e}'}", file=sys.stderr)
        return 2
    for i in r["unmatched"]:
        print(f"skip list: {i} names no session on this machine (a typing error?)", file=sys.stderr)
    for sid, n in r["copies"].items():
        print(f"skip list: {n} rows of session {sid[:8]} are copies out of a listed one (a fork?), and stay here too. List it as well if "
              "nothing of it may leave", file=sys.stderr)
    print(f"skip list      ids={r['ids']} unmatched={len(r['unmatched'])} sessions={r['sessions']} "
          + " ".join(f"{s}={n}" for s, n in r["rows"].items()) + f" notes={r['notes']} readings={r['readings']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
