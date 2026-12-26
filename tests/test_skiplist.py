"""Sessions that stay at home (src/relic5/skiplist.py): real pushes with bin/relic5-push to a made-up hub, after which every
file on that hub is read and searched. Each text of a listed session holds the word HOMEBODY."""
import glob, json, os, shutil, subprocess, sys

import duckdb
import pytest

from relic5 import fts, pushpaths, sealday, skiplist
from relic5.parts import Parts
from relic5.query import Relic5
from relic5.status import status

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH = os.path.join(REPO, "bin/relic5-push")
FAKE_SSH = '#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done\nshift\nexport HOME="$FAKE_HUB_HOME"\ncd "$HOME" && exec sh -c "$*"\n'
MAIN, OTHER = "4c1d0e5f-1111-4222-8333-444455556666", "77cc88dd-1111-4222-8333-444455556666"
CHILD, GRANDCHILD, FORK = "0a0a0a0a-1111-4222-8333-444455556666", "0b0b0b0b-1111-4222-8333-444455556666", "0f0f0f0f-1111-4222-8333-444455556666"
WORD = "HOMEBODY"
COLS = "key, msgkey, chunk BIGINT, month, sid, ts, ts_th, engine, role, type, kind, name, cat, text, src_path, src_line BIGINT"
TABLE = "sid, base, parent_sid, tier, engine, proj, cat, title, cwd, branch, version, first_ts, last_ts, copies BIGINT, n_rows BIGINT, text_rows BIGINT, text_msgs BIGINT"


def pq(path, cols, rows, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE t(" + ", ".join(c if " " in c else c + " VARCHAR" for c in cols.split(", ")) + ")")
    names = [c.split()[0] for c in cols.split(", ")]
    if rows:
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(names))})", [[r.get(c) for c in names] for r in rows])
    con.execute("COPY t TO '" + str(path).replace("'", "''") + "' (FORMAT parquet)")
    if mtime:
        os.utime(path, (mtime, mtime))


def row(text, sid, ts, path=None, n=0, key=None):
    th = f"{ts[:8]}{int(ts[8:10]) + (int(ts[11:13]) + 7) // 24:02d}T{(int(ts[11:13]) + 7) % 24:02d}{ts[13:23]}+07:00"
    return {"key": key or f"k-{text}", "msgkey": f"m-{sid}-{ts}-{text}", "chunk": n, "month": th[:7], "sid": sid, "ts": ts, "ts_th": th, "engine": "claude",
            "role": "user", "text": text, "src_path": path or f"/home/x/.claude/projects/-p/{sid}.jsonl", "src_line": n}


def parts(src, month="2026-10", more=()):
    """One month as relic-extract cuts it: MAIN with a subagent, two sessions under it, a fork of it, and one of somebody else."""
    d = month + "-15T"
    text = [row(f"{WORD} one", MAIN, d + "10:00:00.000Z"),
            row(f"{WORD} by its subagent", MAIN, d + "10:01:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-a1.jsonl"),
            row(f"{WORD} in a file of its folder, under another id", "a1b2c3d4e5f6a7b8c", d + "10:02:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/workflows/w/agent-a2.jsonl"),
            row(f"{WORD} by a session under it", CHILD, d + "10:03:00.000Z"),
            row(f"{WORD} one level deeper", GRANDCHILD, d + "10:04:00.000Z"),
            row(f"{WORD} one", FORK, d + "10:00:00.000Z"),     # the fork took this message along: same text, same time
            row("the fork went on alone", FORK, d + "12:00:00.000Z"),
            row("hello", OTHER, d + "10:00:30.000Z"),
            {**row("nobody knows whose", OTHER, d + "10:05:00.000Z"), "sid": None, "src_path": None}, *more]
    pq(f"{src}/text/{month}.parquet", COLS, text)
    pq(f"{src}/thinking/{month}.parquet", COLS, [row(f"{WORD} thought", MAIN, d + "10:00:10.000Z"), row("a thought", OTHER, d + "10:00:40.000Z")])
    pq(f"{src}/tools/{month}.parquet", COLS, [row(f"{WORD} result", MAIN, d + "10:00:20.000Z"), row("a result", OTHER, d + "10:00:50.000Z")])


def scanned(scan, rows, month="2026-10"):
    """relic-scan's month: a row for each session that has the message, and every file that it stands in."""
    pq(f"{scan}/{month}.parquet", "s, h BIGINT, idx BIGINT, engine, type, kind, call_id, sid, ts, text, body, sources VARCHAR[]",
       [{"s": "text", "h": i, "idx": 0, **{k: r.get(k) for k in ("engine", "type", "kind", "call_id", "sid", "ts", "text")}, "sources": r.get("sources") or [f"t@x:{r['src_path']}:{r['src_line']}"] if r.get("src_path") else []}
        for i, r in enumerate(rows)])


def scanned_as_cut(src, scan, *more):
    """relic-scan's months with the very rows of the parts (and `more` in 2026-10)."""
    months = {"2026-10": list(more)}
    for d in ("text", "thinking", "tools"):
        for f in sorted(os.listdir(f"{src}/{d}")) if os.path.isdir(f"{src}/{d}") else []:
            months.setdefault(f[:-8], []).extend(dict(zip(("engine", "sid", "ts", "text", "src_path", "src_line"), r)) for r in duckdb.sql(f"SELECT engine, sid, ts, text, src_path, src_line FROM '{src}/{d}/{f}'").fetchall())
    for m, rows in months.items():
        scanned(scan, rows, m)


def table(scan):
    def s(sid, parent=None, title="t"):
        return {"sid": sid, "base": f"{sid}.jsonl", "parent_sid": parent, "tier": "subagent" if parent else "main", "engine": "claude", "proj": "-p",
                "title": title, "cwd": "/p", "copies": 1, "n_rows": 3, "text_rows": 3, "text_msgs": 3,
                "first_ts": "2026-10-15T10:00:00.000Z", "last_ts": "2026-10-15T10:04:00.000Z"}
    pq(f"{scan}/meta/sessions.parquet", TABLE, [s(MAIN, None, f"{WORD} title"), s("a9c4830000000001", MAIN, f"{WORD} subagent"), s(CHILD, MAIN, f"{WORD} child"),
                                               s(GRANDCHILD, CHILD, f"{WORD} grandchild"), s(FORK), s(OTHER)])


def reading(unit, focus):
    return json.dumps({"at": "x", "unit": unit, "model": "zai:glm-5.3", "answer": {"focus": focus}}) + "\n"


@pytest.fixture
def world(tmp_path):
    home, hub, fb, src, scan = (tmp_path / n for n in ("home", "hubhome", "bin", "extract", "scan"))
    for d in (home, hub, fb):
        d.mkdir()
    parts(src)
    pq(f"{src}/text/2026-09.parquet", COLS, [row("september", OTHER, "2026-09-10T10:00:00.000Z")])
    pq(f"{src}/vault/notes.parquet", COLS.replace("src_path, src_line BIGINT", "path, section, title"), [row("a note", "vault:1", "2026-10-01T10:00:00.000Z")])
    scanned_as_cut(src, scan)
    table(scan)                                          # the last thing that a run writes
    (scan / "meta/months.json").write_text(json.dumps({"months": [{"month": "2026-10", "rows": 9, "sealed": True, "sealed_keys": "s1", "sealed_rows": 9}]}))
    (scan / "meta/vaults.json").write_text("{}")
    (src / "report").mkdir()
    # in Bangkok the session wrote at 17:00 to 17:04 on the 15th
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 16:45-17:00 15m", "before") + reading("2026-10-15 17:00-17:15 15m", f"{WORD} quarter")
                                               + reading("2026-10-15 15:00-18:00 3h", f"{WORD} three hours") + reading("2026-10-15 day", f"{WORD} day")
                                               + reading("2026-10-14 day", "the day before") + reading("no such unit", f"{WORD} when?") + f"{WORD} not json\n")
    (src / "report/session-readings.jsonl").write_text("".join(json.dumps({"sid": s, "model": "m", "at": "x", "answer": {"focus": f}}) + "\n"
                                                               for s, f in ((MAIN, f"{WORD} reading"), (CHILD, f"{WORD} reading"), (OTHER, "fine"))))
    note = home / ".claude/projects/-p/memory"
    note.mkdir(parents=True)
    (note / "home[1].md").write_text(f"---\nname: a\nmetadata:\n  originSessionId: {MAIN}\n---\n{WORD} note\n")
    (note / "other.md").write_text(f"---\nname: b\nmetadata:\n  originSessionId: {OTHER}\n---\nfine\n")
    (note / "MEMORY.md").write_text(f"- [a](home[1].md) — {WORD} line\n- [b](other.md) — fine\n")
    q = home / ".claude/projects/-q/memory"
    q.mkdir(parents=True)
    (q / "MEMORY.md").write_text("- nothing of it\n")
    (fb / "ssh").write_text(FAKE_SSH)
    (fb / "ssh").chmod(0o755)
    e = dict(os.environ, HOME=str(home), PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub), RELIC5_SRC=str(src), RELIC5_SCAN=str(scan),
             RELIC5_HUB="hub", RELIC5_MACHINE="m5", RELIC5_NEW_MACHINE="1", RELIC5_GIT="0", RELIC5_CONFIG="0", RELIC5_DISCORD="0",
             RELIC5_PUSH_SECRETS="off", RELIC5_MACHINE_FILE=str(tmp_path / "none"), RELIC5_HUB_SSH_FILE=str(tmp_path / "none"),
             RELIC5_CHAIN_LOG="", RELIC5_PYTHON=sys.executable, RELIC5_HUB_PYTHON=sys.executable)
    for k in ("RELIC5_HUB_SSH", "RELIC5_LOCKED", "RELIC5_SKIP_FILE", "RELIC5_READINGS", "RELIC5_MEMORY_ROOTS", "RELIC5_STREAMS"):
        e.pop(k, None)
    return e, src, scan, hub


@pytest.mark.parametrize("text,ids", [("\ufeff4c1d0e5f\r\n\r\n9E8D7C6B # x\r\n", ["4c1d0e5f", "9e8d7c6b"]), ("20261015-ab12cd34\n", ["20261015-ab12cd34"])])
def test_a_list_from_any_editor_is_read(tmp_path, text, ids):
    (tmp_path / "l").write_bytes(text.encode())
    assert skiplist.read_list(str(tmp_path / "l")) == ids


def listed(e, text="4c1d0e5f\n"):
    p = os.path.join(e["HOME"], ".config/relic5/skip-sessions")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return p


def push(e, *a, died=False):
    """After a run of relic-scan, which writes its tables last. Or after one that died before that."""
    table, months = f"{e['RELIC5_SCAN']}/meta/sessions.parquet", glob.glob(f"{e['RELIC5_SCAN']}/*.parquet")
    if os.path.isfile(table) and months and not died and (t := max(os.stat(p).st_mtime_ns for p in months)) > os.stat(table).st_mtime_ns:
        os.utime(table, ns=(t, t))
    return subprocess.run([PUSH, *a], env=e, capture_output=True, text=True)


def everything(root):
    """{path: all that is written in it} of every file under a folder, parquet files as text."""
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = os.readlink(p) if os.path.islink(p) else str(duckdb.sql(f"SELECT * FROM '{p}'").fetchall()) if f.endswith(".parquet") else open(p, errors="replace").read()
    return out


def texts(p):
    return sorted(r[0] for r in duckdb.sql(f"SELECT text FROM '{p}'").fetchall())


def test_nothing_of_a_listed_session_or_of_one_under_it_reaches_the_hub(world):
    e, src, _, hub = world
    listed(e)
    r = push(e)
    assert r.returncode == 0, r.stderr
    there = everything(hub)
    assert [p for p, t in there.items() if WORD in t or "4c1d0e5f" in t.lower() or CHILD in t or GRANDCHILD in t] == []
    # and all the rest is there
    base = hub / "relic5/parts/m5"
    assert texts(base / "text/2026-10.parquet") == ["hello", "nobody knows whose", "the fork went on alone"]
    assert texts(base / "thinking/2026-10.parquet") == ["a thought"] and texts(base / "tools/2026-10.parquet") == ["a result"]
    assert texts(base / "text/2026-09.parquet") == ["september"] and texts(base / "vault/notes.parquet") == ["a note"]
    assert sorted(x[0] for x in duckdb.sql(f"SELECT sid FROM '{base}/meta/sessions.parquet'").fetchall()) == [FORK, OTHER]
    assert [json.loads(x)["answer"]["focus"] for x in open(hub / "relic5/readings/m5.jsonl")] == ["before", "the day before"]
    assert [json.loads(x)["sid"] for x in open(hub / "relic5/readings/sessions/m5.jsonl")] == [OTHER]
    assert sorted(p for p in there if "/memory/" in p) == ["relic5/parts/m5/memory/claude/-p/memory/other.md", "relic5/parts/m5/memory/claude/-q/memory/MEMORY.md"]
    assert not (hub / "relic5/parts/m5-kept-import").exists()      # the hub had nothing of it
    assert [p for p in there if not pushpaths.allowed(p.removeprefix("relic5/"), "m5")] == []


def test_the_push_says_how_much_stays_and_tells_the_hub_only_how_much(world):
    e, _, _, hub = world
    listed(e, "# mine\n\n4C1D0E5F   # and why\n9e8d7c6b\n")
    r = push(e)
    assert r.returncode == 0, r.stderr
    line = next(x for x in r.stdout.splitlines() if x.startswith("skip list"))
    # 6 text rows: five of its own and those under it, one copy in the fork; sessions: it, 3 in the table, 1 only in a part
    assert line == "skip list      ids=2 unmatched=1 sessions=5 forks=1 text=6 thinking=1 tools=1 notes=2 readings=7"
    assert "9e8d7c6b names no session on this machine" in r.stderr and "session 0f0f0f0f has messages of a listed one (a fork?). They stay here too (1 rows)" in r.stderr
    v = json.load(open(hub / "relic5/parts/m5/_versions.json"))
    assert v["skipped"] == {"ids": 2, "sessions": 5, "rows": 8, "readings": 7} and v["push-format"] >= 13


def test_without_a_list_a_push_is_as_it_always_was(world):
    e, src, _, hub = world
    for text in (None, "", "# nobody yet\n\n"):
        if text is not None:
            listed(e, text)
        r = push(e)
        assert r.returncode == 0, r.stderr
        assert "skip list      none" in r.stdout and not (src / ".push").exists()
    assert os.path.samestat(os.stat(src / "text/2026-10.parquet"), os.stat(src / "text/2026-10.parquet"))
    assert (hub / "relic5/parts/m5/text/2026-10.parquet").read_bytes() == (src / "text/2026-10.parquet").read_bytes()
    assert "skipped" not in json.load(open(hub / "relic5/parts/m5/_versions.json"))
    assert len([p for p, t in everything(hub).items() if WORD in t]) == 8   # 3 streams, table, 2 readings, note and its line


def test_rows_the_hub_already_has_stay_there_and_are_not_sent_again(world):
    e, src, scan, hub = world
    assert push(e).returncode == 0                       # before anyone listed it
    base, kept = hub / "relic5/parts/m5", hub / "relic5/parts/m5-kept-import"
    before = {s: texts(base / f"{s}/2026-10.parquet") for s in ("text", "thinking", "tools")}

    def folded():
        return set(duckdb.sql(f"SELECT msgkey, chunk, text FROM read_parquet('{hub}/relic5/parts/*/text/*.parquet')").fetchall())
    was = folded()
    listed(e)
    parts(src, more=[row(f"{WORD} since then", MAIN, "2026-10-16T10:00:00.000Z"), row("news", OTHER, "2026-10-16T10:00:00.000Z")])   # the month is cut again
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert "hub keeps      text=6 thinking=1 tools=1 sessions=5 readings=7 (from before they were listed, in m5-kept-import)" in r.stdout     # 4, and the fork with its title
    assert texts(base / "text/2026-10.parquet") == ["hello", "news", "nobody knows whose", "the fork went on alone"]
    assert texts(kept / "text/2026-10.parquet") == [t for t in before["text"] if WORD in t]
    assert texts(kept / "thinking/2026-10.parquet") == [f"{WORD} thought"] and texts(kept / "tools/2026-10.parquet") == [f"{WORD} result"]
    assert was <= folded() and [t for _, _, t in folded() - was] == ["news"]        # nothing went off the hub, and only the news came
    assert not [p for p, t in everything(hub).items() if "since then" in t]
    assert {x[0] for x in duckdb.sql(f"SELECT sid FROM '{kept}/meta/sessions.parquet'").fetchall()} == {MAIN, "a9c4830000000001", CHILD, GRANDCHILD, FORK}
    assert [json.loads(x)["answer"]["focus"] for x in open(hub / "relic5/readings/sessions/m5-kept-import.jsonl")] == [f"{WORD} reading"] * 2
    assert len(open(hub / "relic5/readings/m5-kept-import.jsonl").readlines()) == 5               # also the line that is no JSON
    assert (base / "memory/claude/-p/memory/home[1].md").exists()                                 # a push removes no note
    assert [p for p in everything(hub) if not pushpaths.allowed(p.removeprefix("relic5/"), "m5")] == []
    # the next push moves nothing and keeps nothing new
    stat = {p: os.stat(os.path.join(d, p)).st_mtime_ns for d, _, fs in os.walk(kept) for p in fs}
    r = push(e)
    assert r.returncode == 0 and "stream text     files=0" in r.stdout and "hub keeps" not in r.stdout
    assert stat == {p: os.stat(os.path.join(d, p)).st_mtime_ns for d, _, fs in os.walk(kept) for p in fs}


def test_a_second_session_listed_later_joins_what_the_hub_keeps(world):
    e, src, _, hub = world
    push(e)
    listed(e)
    assert push(e).returncode == 0
    kept = hub / "relic5/parts/m5-kept-import"
    first = texts(kept / "text/2026-10.parquet")
    listed(e, f"4c1d0e5f\n{OTHER}\n")
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert texts(kept / "text/2026-10.parquet") == sorted(first + ["hello"]) and texts(kept / "text/2026-09.parquet") == ["september"]
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["nobody knows whose", "the fork went on alone"]
    assert texts(hub / "relic5/parts/m5/text/2026-09.parquet") == []            # a part may lose all its rows, and the hub copes
    root = str(hub / "relic5")
    Parts(root).index(duckdb.connect(), log=lambda *_: None)
    st = status(root)
    assert {m: v["text"]["rows"] for m, v in st["machines"].items()} == {"m5": 2, "m5-kept-import": 8}
    assert st["versions"]["m5"]["skipped"]["sessions"] == 6 and not [w for w in st["warnings"] if "kept-import" in w]


def test_the_hub_reads_both_folders_as_one_and_reconciles_the_month(world, monkeypatch):
    e, src, _, hub = world
    monkeypatch.setenv("RELIC5_NOW", "2026-11-02T00:00:00Z")
    root = str(hub / "relic5")

    def found():
        """What a search for the word finds, after the hub took the push in."""
        con = duckdb.connect()
        Parts(root).index(con, log=lambda *_: None)
        fts.build(root, con, log=lambda *_: None)
        r = Relic5(root, duckdb.connect())
        titles = {x["sid"]: x["title"] for x in r._rows(f"SELECT sid, title FROM {r._meta()} WHERE sid IS NOT NULL")} | {FORK: "whatever"}    # its row comes without one
        return sorted((h["uid"], h["text_snippet"], str(titles.get(h["session_uuid"]))) for h in r.search(WORD, horizon="archive", limit=50)["hits"]), \
            r.search("alone", horizon="archive")["hits"]
    push(e)
    was, _ = found()
    assert len(was) == 5 and {t for _, _, t in was} >= {f"{WORD} title", f"{WORD} child", f"{WORD} grandchild"}
    rows = Parts(root).manifests()["2026-10"]["streams"]["text"]["rows"]
    listed(e)
    os.utime(hub / "relic5/parts/m5/meta/receipts.json", (1, 1))     # two pushes in one second: rsync goes by size and time
    push(e)
    now, others = found()
    assert now == was and [h["machines"] for h in others] == [["m5"]]       # nothing looks different to a reader
    p = Parts(root)
    man = p.manifests()["2026-10"]["streams"]["text"]
    assert man["rows"] == rows and {m: v["rows"] for m, v in man["machines"].items()} == {"m5": 3, "m5-kept-import": 6}
    st, got = sealday.check(root, "2026-10")             # the receipts are of the files that were sent
    assert st["state"] == "reconciled" and st["problems"] == [] and got["m5"]["rows"]["text"] == 3
    assert "m5-kept-import" not in sealday.live_machines(p)
    shutil.move(hub / "relic5/parts/m5-kept-import", hub / "aside")         # should a person decide that they go: this folder
    left, others = found()
    assert left == [] and [h["machines"] for h in others] == [["m5"]]


@pytest.mark.parametrize("text,why", [("531a0b2\n", "is no session id"), ("projects\n", "is no session id"), ("2026-10-15T10\n", "is no session id"),
                                      ("4c1d0e5f 9e8d7c6b\n", "one id a line"), ("/home/x/4c1d0e5f.jsonl\n", "is no session id"), ("\xff4c1d0e5f", "cannot read"),
                                      ("# mine\r531a0b\r", "is no session id")])
def test_a_list_that_is_not_clear_stops_the_push(world, text, why):
    e, _, _, hub = world
    p = listed(e)
    with open(p, "wb") as f:
        f.write(text.encode("latin-1"))
    r = push(e)
    assert r.returncode == 2 and why in r.stderr and "nothing was sent" in r.stderr
    assert not (hub / "relic5").exists()


def test_a_list_that_somebody_names_must_be_there(world, tmp_path):
    e, _, _, hub = world
    r = push(dict(e, RELIC5_SKIP_FILE=str(tmp_path / "skip-sesions")))
    assert r.returncode == 2 and "there is no such file" in r.stderr and not (hub / "relic5/parts/m5/text").exists()
    (tmp_path / "mine").write_text("4c1d0e5f\n")
    r = push(dict(e, RELIC5_SKIP_FILE=str(tmp_path / "mine")))
    assert r.returncode == 0 and "skip list      ids=1" in r.stdout and not [p for p, t in everything(hub).items() if WORD in t]


def test_what_cannot_be_done_stops_the_push_before_anything_is_sent(world, tmp_path):
    e, src, scan, hub = world
    p = listed(e)

    def refused(why, **env):
        r = push(dict(e, **env))
        assert r.returncode in (1, 2, 75) and why in r.stderr, (r.returncode, r.stderr)
        assert not [q for q in everything(hub) if q.endswith((".parquet", ".jsonl", ".md"))]
    nopy = tmp_path / "nopy"
    nopy.mkdir()
    for t in ("sh", "ssh", "dirname", "head", "tr", "hostname", "cat", "grep", "date", "perl", "mkdir", "realpath", "sed", "chmod", "rsync", "basename"):
        w = shutil.which(t, path=e["PATH"])
        if w:
            os.symlink(w, nopy / t)
    refused("the hub has no python with duckdb", RELIC5_HUB_PYTHON="", FAKE_HUB_HOME=str(hub), PATH=str(nopy))
    refused("an s3:// hub cannot keep", RELIC5_HUB="s3://b/p", RELIC5_S3_KEY=str(listed(e)), PATH=f"{fake_aws(tmp_path)}:{e['PATH']}")
    os.rename(scan / "meta/sessions.parquet", scan / "meta/away")
    refused("without it nobody knows which sessions run under a listed one")
    os.rename(scan / "meta/away", scan / "meta/sessions.parquet")
    whole = (src / "text/2026-10.parquet").read_bytes()
    (src / "text/2026-10.parquet").write_bytes(b"half a file")
    refused("nothing was sent")
    (src / "text/2026-10.parquet").write_bytes(whole)
    os.remove(p)
    os.symlink(tmp_path / "gone", p)
    refused("a link to nothing")


def fake_aws(tmp_path):
    d = tmp_path / "awsbin"
    d.mkdir(exist_ok=True)
    (d / "aws").write_text("#!/bin/sh\nexit 0\n")
    (d / "aws").chmod(0o755)
    return d


def test_a_machine_without_python_and_duckdb_sends_nothing_with_a_list(world, tmp_path):
    e, _, _, hub = world
    listed(e)
    alone = tmp_path / "local/bin"      # the script alone, as bin/relic5-install puts it on a machine
    alone.mkdir(parents=True)
    shutil.copy(PUSH, alone / "relic5-push")
    fb = tmp_path / "poor"
    fb.mkdir()
    (fb / "python3").write_text("#!/bin/sh\nexit 1\n")
    (fb / "python3").chmod(0o755)
    env = dict(e, PATH=f"{fb}:{e['PATH']}")
    env.pop("RELIC5_PYTHON")
    r = subprocess.run([str(alone / "relic5-push")], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and "no python here can keep it back" in r.stderr and not (hub / "relic5").exists()
    os.remove(os.path.join(e["HOME"], ".config/relic5/skip-sessions"))
    assert subprocess.run([str(alone / "relic5-push")], env=env, capture_output=True, text=True).returncode == 0   # without a list it needs none


def test_a_file_that_grows_while_the_push_runs_is_a_copy_in_the_view(world):
    """relic-extract appends to its readings, and relic-scan may run at any time: neither waits for a push."""
    e, src, scan, _ = world
    listed(e, "9e8d7c6b\n")          # nothing to leave out: every file goes as it is
    assert push(e).returncode == 0
    v = src / ".push"
    for a, b in ((src / "report/readings.jsonl", v / "report/readings.jsonl"), (src / "report/session-readings.jsonl", v / "report/session-readings.jsonl"),
                 (scan / "meta/sessions.parquet", v / "meta/sessions.parquet"), (scan / "meta/months.json", v / "meta/months.json")):
        assert not os.path.samefile(a, b)
        assert int(os.stat(a).st_mtime) == int(os.stat(b).st_mtime), b      # or rsync would send it every time
    assert os.path.samefile(src / "tools/2026-10.parquet", v / "tools/2026-10.parquet")


def test_the_times_of_a_session_count_also_for_a_push_of_one_stream(world):
    e, src, _, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [row("hello", OTHER, "2026-10-15T10:00:30.000Z")])
    pq(f"{src}/thinking/2026-10.parquet", COLS, [row("a thought", OTHER, "2026-10-15T10:00:40.000Z")])     # only its tool rows say when it was at work
    listed(e)
    assert push(dict(e, RELIC5_STREAMS="text")).returncode == 0
    assert not [p for p, t in everything(hub).items() if WORD in t]


def test_a_word_that_names_half_of_the_history_is_refused(world):
    e, src, _, hub = world
    many = [row(f"t{i}", f"abc12345-{i:04d}", "2026-10-15T10:00:00.000Z") for i in range(30)]
    pq(f"{src}/tools/2026-10.parquet", COLS, many)
    listed(e, "abc12345\n")
    r = push(e)
    assert r.returncode == 2 and "names 30 sessions" in r.stderr and not (hub / "relic5/parts/m5/text").exists()
    pq(f"{src}/tools/2026-10.parquet", COLS, [row(f"t{i}", f"s{i:07d}-x", "2026-10-15T10:00:00.000Z", f"/home/x/project42/{i}.jsonl") for i in range(30)])
    listed(e, "project42\n")
    r = push(e)
    assert r.returncode == 2 and "is in the path of 30 sessions, and it is the id of none" in r.stderr and not (hub / "relic5/parts/m5/text").exists()


def test_a_dry_run_changes_nothing_on_the_hub_and_says_what_would_happen(world):
    e, _, _, hub = world
    push(e)
    before = {p: os.stat(hub / p).st_mtime_ns for p in everything(hub)}
    listed(e)
    r = push(e, "-n")
    assert r.returncode == 0, r.stderr
    assert "sessions=5 forks=1 text=6" in r.stdout and "hub keeps      text=6" in r.stdout
    assert before == {p: os.stat(hub / p).st_mtime_ns for p in everything(hub)}


def test_the_parts_on_this_machine_stay_as_they_are(world):
    e, src, _, _ = world
    before = {p: (os.stat(src / p).st_mtime_ns, t) for p, t in everything(src).items()}
    listed(e)
    assert push(e).returncode == 0
    after = {p: (os.stat(src / p).st_mtime_ns, t) for p, t in everything(src).items() if not p.startswith(".")}
    assert after == before
    # a part without a listed row is the same file, not a second one
    assert os.path.samefile(src / "text/2026-09.parquet", src / ".push/text/2026-09.parquet")
    os.remove(src / "text/2026-09.parquet")
    push(e)
    assert not (src / ".push/text/2026-09.parquet").exists()   # a part that is gone keeps no space in use


def test_two_pushes_at_once_do_not_share_the_folder(world):
    e, src, _, _ = world
    listed(e)
    (src / ".lock").touch()
    held = subprocess.Popen(["perl", "-MFcntl=:flock", "-e", 'open(F,"<",$ARGV[0]); flock(F,LOCK_SH); print "held\\n"; $|=1; sleep 30', str(src / ".lock")],
                            stdout=subprocess.PIPE, text=True)
    try:
        assert held.stdout.readline() == "held\n"
        r = push(e)
        assert r.returncode == 75 and "or another push" in r.stderr
        assert push(dict(e, RELIC5_SKIP_FILE="/dev/null")).returncode == 0     # without a list pushes may run side by side, as ever
    finally:
        held.kill()


def test_ids_of_other_agents_are_found_too(world):
    e, src, scan, hub = world
    codex = "019ab111-2222-7333-8444-555566667777"
    pq(f"{src}/text/2026-10.parquet", COLS, [
        row(f"{WORD} a", codex, "2026-10-15T10:00:00.000Z", f"/home/x/.codex/sessions/2026/10/15/rollout-2026-10-15T10-00-00-{codex}.jsonl"),
        row(f"{WORD} b", "grokbot-x-" + MAIN, "2026-10-15T10:00:00.000Z", "/home/x/.grokbot/s.jsonl"),
        row("kept", "x4c1d0e5f-1111", "2026-10-15T10:00:00.000Z", "/home/x/a4c1d0e5f.jsonl")])     # in the middle of a word: another id
    scanned_as_cut(src, scan)
    listed(e, f"{codex}\n4c1d0e5f\n")
    assert push(e).returncode == 0
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["kept"]


def test_the_view_is_checked_again_before_it_is_used(world, monkeypatch):
    """The last look does not trust the filter: here the filter takes nothing out."""
    e, src, scan, _ = world
    real = skiplist.rows_of
    monkeypatch.setattr(skiplist, "rows_of", lambda con, path, ids: ("false", "false", real(con, path, ids)[2]))
    with pytest.raises(skiplist.Stop, match="rows of a session that stays are still in it"):
        skiplist.view(["4c1d0e5f"], str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [])
