import duckdb
import pytest

from conftest import META_COLS, meta, write_parquet
from relic5 import fts, names
from relic5.parts import Parts
from relic5.query import Relic5, UsageError

T = {"n_rows": "BIGINT", "months": "VARCHAR[]", **{k: "BIGINT" for k in META_COLS[11:]}}


def test_without_cwd_the_filter_says_so(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    with pytest.raises(UsageError, match="not in the index yet"):
        Relic5(root, duckdb.connect()).search("hub", cwd="/opt/Code")


def test_a_deleted_session_has_no_resume_command(root):
    """relic-scan keeps the folder of a session whose transcript is gone (copies = 0, relic4-scan #146): `claude --resume`
    would fail there. Its last title gives way to the title of a machine where the session went on."""
    cols = META_COLS + ["cwd", "title", "copies"]
    types = {k: "BIGINT" for k in ("n_rows", "copies", *META_COLS[11:])} | {"months": "VARCHAR[]"}
    here = lambda sid, copies, title, last="2026-10-20T09:00:00.000Z": {**meta(sid, last=last), "cwd": "/x/shop", "copies": copies, "title": title}
    write_parquet(f"{root}/parts/aaa/meta/sessions.parquet", cols, [here("gone-1", 0, "Shop"), here("moved-1", 0, "Half of it"), here("live-1", 1, None)], types=types)
    write_parquet(f"{root}/parts/bbb/meta/sessions.parquet", cols, [here("moved-1", 1, "All of it", last="2026-10-22T09:00:00.000Z")], types=types)
    r = Relic5(root, duckdb.connect())
    gone, live, moved = (r.session(s) for s in ("gone-1", "live-1", "moved-1"))
    assert gone["resume"] is None and "relic5 unarchive gone-1" in gone["note"] and gone["cwd"] == "/x/shop"
    assert live["resume"] == "cd /x/shop && claude --resume live-1" and "note" not in live
    assert moved["home"] == "bbb" and moved["resume"] == "cd /x/shop && claude --resume moved-1"
    assert names.titles(duckdb.connect(), Parts(root))["moved-1"] == "All of it"


def test_title_cwd_and_resume(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    cols = META_COLS + ["cwd", "title", "branch", "version", "via", "chat", "from_user"]
    rows = [meta("s1-aaaa") | {"cwd": "/opt/Code/github.com/x/relic5", "title": "Relic5 hub on white", "branch": "m1", "version": "2.1",
                               "via": "plugin:discord:discord", "chat": "1549083680352370748", "from_user": "nazt_"},
            meta("s2-bbbb") | {"cwd": "/tmp/elsewhere"}, meta("agent-1", tier="subagent", parent="s1-aaaa")]
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", cols, rows, types=T)   # mba keeps the old meta: like an import
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    names.build(root, con, Parts(root))
    r = Relic5(root, duckdb.connect())
    s = r.session("s1")
    assert s["name"] == "Relic5 hub on white" and s["resume"] == "cd /opt/Code/github.com/x/relic5 && claude --resume s1-aaaa"
    hits = r.search("hub", cwd="/opt/Code", horizon="archive")["hits"]
    assert hits and {h["session_uuid"] for h in hits} == {"s1-aaaa"}
    assert r.search("done", cwd="/opt/Code", horizon="archive")["hits"] == []     # s2 ran in /tmp

    assert {h["session_uuid"] for h in r.search("hub", branch="m1", horizon="archive")["hits"]} == {"s1-aaaa"}
    assert {h["session_uuid"] for h in r.search("hub", title="HUB ON", horizon="archive")["hits"]} == {"s1-aaaa"}

    assert {h["session_uuid"] for h in r.search("hub", via="DISCORD", horizon="archive")["hits"]} == {"s1-aaaa"}
    assert {h["session_uuid"] for h in r.search("hub", from_user="nazt", horizon="archive")["hits"]} == {"s1-aaaa"}
    assert r.search("hub", chat="000", horizon="archive")["hits"] == []
    assert [x["uuid"] for x in r.sessions(via="discord")["sessions"]] == ["s1-aaaa"]


def test_session_without_the_counter_columns(root, monkeypatch):
    """#327: a meta with none of the counters (an older relic-scan, an import before repair-meta): counts are null."""
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    base = META_COLS[:11]
    for m in ("m5", "mba"):
        p = f"{root}/parts/{m}/meta/sessions.parquet"
        import os
        if os.path.exists(p):
            write_parquet(p, base, [{k: v for k, v in meta("s1-aaaa").items() if k in base}],
                          types={"n_rows": "BIGINT", "months": "VARCHAR[]"})
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    s = Relic5(root, duckdb.connect()).session("s1")
    assert s["counts"] == {k: None for k in META_COLS[11:]}
