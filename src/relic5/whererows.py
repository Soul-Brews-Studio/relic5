"""Which stores have rows of a session? For whoever keeps a session at home (skiplist.py) and wants to know which copies of the
hub's data hold what was sent before: the live store, each snapshot of a backup, a mirror, an old one.

Reads only. Prints counts and days: no id, no text, no title. Whose row it is, skiplist.py says, as it does for a push.
bin/relic5-where-rows runs this. docs/IMPORT.md, "Keep a session at home"."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import skiplist

NOTHING, UNKNOWN, FOUND = 0, 2, 3


def ids_from(words: str) -> list[str]:
    """The ids of --ids a,b under the same rule as a line of the list."""
    ids = [w.strip().lower() for w in words.split(",") if w.strip()]
    for w in ids:
        if not skiplist.is_id(w):
            raise skiplist.Stop(f"'{w}' is no session id. Give the id, or at least its first 8 characters")
    return list(dict.fromkeys(ids))


def stores(top: str, unread: list[str]) -> list[str]:
    """Every folder with a parts/, at `top` or below. What lies inside one is not looked at for another."""
    found = []

    def closed(e: OSError) -> None:
        unread.append(str(e.filename))
    for d, below, _ in os.walk(top, onerror=closed):
        if "parts" in below:
            found.append(d)
            below.clear()
    return sorted(found)


def look(root: str, ids: list[str], unread: list[str]) -> list[str]:
    """What one store has of these sessions and of those under them."""
    import duckdb
    con, out, failed = skiplist.connect("1GB"), [], (OSError, skiplist.Stop, duckdb.Error)
    machines = sorted(m for m in os.listdir(os.path.join(root, "parts")) if os.path.isdir(os.path.join(root, "parts", m)))
    tables = {m: os.path.join(root, "parts", m, "meta", "sessions.parquet") for m in machines}
    for t in tables.values():      # all of them first: one machine may know that a session of another runs under a listed one
        if os.path.isfile(t):
            try:
                skiplist.know(con, t, ids)
            except failed:
                unread.append(t)
    names = skiplist.Names(ids, skiplist.all_kids(con))

    def count(p: str) -> tuple[int, str, str]:
        con.execute("DELETE FROM notes")
        skiplist.fill(con, "notes", sorted({path for path, text in names.notes(con, p) if names.within(text)}))      # (only a vault has a column path)
        own, _, cols = skiplist.rows_of(con, p, ids)
        ts = "min(nullif(ts, '')), max(nullif(ts, ''))" if "ts" in cols else "NULL, NULL"
        n, a, b = con.execute(f"SELECT count(*), {ts} FROM {skiplist._pq(p)} WHERE {own}").fetchone()
        return n, str(a or "")[:10], str(b or "")[:10]
    for m in machines:
        folder = os.path.join(root, "parts", m)
        for s in skiplist.COUNTED:
            total = 0
            days: set[str] = set()
            for name in skiplist.parts_in(os.path.join(folder, s)):
                try:
                    n, a, b = count(os.path.join(folder, s, name))
                except failed:
                    unread.append(os.path.join(folder, s, name))
                    continue
                total += n
                days |= {a, b} if n else set()
            if total:
                known = sorted(days - {""})
                out.append(f"{m} {s} {total:,} rows" + (f" {known[0]}..{known[-1]}" if known else ""))
        if os.path.isfile(tables[m]) and tables[m] not in unread:
            n = count(tables[m])[0]
            out += [f"{m} session table {n:,} sessions"] if n else []
        out += _files(f"{m} memory notes", glob.glob(os.path.join(glob.escape(folder), "memory", "*", "*", "memory", "*.md")), names, unread)
    for p in sorted(glob.glob(os.path.join(glob.escape(root), "readings", "sessions", "*.jsonl"))):
        n = 0
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                n = sum(1 for line in f if names.within(_sid(line)))
        except OSError:
            unread.append(p)
        out += [f"{os.path.basename(p)[:-len('.jsonl')]} session readings {n:,}"] if n else []
    return out


def _sid(line: str) -> str:
    try:
        return str(json.loads(line)["sid"])
    except (ValueError, KeyError, TypeError):
        return line            # half a line: whatever it still says


def _files(what: str, paths: list[str], names: skiplist.Names, unread: list[str]) -> list[str]:
    n = 0
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                n += names.within(os.path.basename(p) + "\n" + f.read())
        except OSError:
            unread.append(p)
    return [f"{what} {n:,}"] if n else []


def main(argv: list[str]) -> int:
    a = argparse.ArgumentParser(prog="relic5-where-rows", description="Which stores have rows of a session? Reads only, prints counts only.",
                                epilog="Exit: 0 nothing of them, 3 something of them, 2 something could not be read. An index is built from the parts: where these have "
                                       "rows, it has them, and an older generation of it (index/) may still have what the parts have no more. A fork has an "
                                       "id of its own: name it too.")
    a.add_argument("--ids", help="a,b: these sessions (or the first 8 or more characters of an id). Without it: this machine's skip list")
    a.add_argument("folder", nargs="+", help="a store (it has a parts/), or a folder with stores below it: a backup's snapshots")
    o = a.parse_args(argv)
    listed = os.environ.get("RELIC5_SKIP_FILE") or os.path.expanduser("~/.config/relic5/skip-sessions")
    try:
        ids = ids_from(o.ids) if o.ids is not None else skiplist.read_list(listed)
        if not ids:
            raise skiplist.Stop(f"no session is named: --ids has none, and {listed} neither" if o.ids is None else "--ids names no session")
    except skiplist.Stop as e:
        print(f"relic5-where-rows: {e}", file=sys.stderr)
        return UNKNOWN
    unread: list[str] = []
    seen: set[str] = set()
    found = False
    for top in (os.path.abspath(os.path.expanduser(t)) for t in o.folder):
        roots = stores(top, unread) if os.path.isdir(top) else []
        print(f"{top}: " + (f"{len(roots)} store{'s' * (len(roots) != 1)}" if roots else "no store in it" if os.path.isdir(top) else "no such folder"))
        if not os.path.isdir(top):
            unread.append(top)
        for r in roots:
            if os.path.realpath(r) in seen:       # named twice, or a link to one
                continue
            seen.add(os.path.realpath(r))
            got = look(r, ids, unread)
            found |= bool(got)
            print(f"  {os.path.relpath(r, top)}: " + ("; ".join(got) or "nothing of them"))
    if unread:
        print(f"relic5-where-rows: {len(unread)} could not be read, so nobody knows about them: {', '.join(unread[:5])}{', ...' if len(unread) > 5 else ''}", file=sys.stderr)
    return FOUND if found else UNKNOWN if unread else NOTHING


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
