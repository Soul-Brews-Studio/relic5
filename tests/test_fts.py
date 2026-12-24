import json, os

import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import fts
from relic5.parts import Parts
from relic5.query import Relic5, UsageError


@pytest.fixture
def built(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    # the same message resumed into another session: another msgkey, same (ts, role, text) -> folds
    write_parquet(os.path.join(root, "parts/m5/text/2026-08.parquet"), COLS, [
        row("an old hub note from august", "2026-08-01T00:00:00.000Z", sid="s4-dddd"),
        row("resumed twice: watermark embed", "2026-08-02T00:00:00.000Z", sid="s5-a"),
        row("resumed twice: watermark embed", "2026-08-02T00:00:00.000Z", sid="s5-b"),
    ])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    done = fts.build(root, con, log=lambda s: None)
    return root, done


def test_build_publishes_history_and_open(built):
    root, done = built
    assert {"prose_history", "prose_open", "tools_open"} <= set(done)
    cur = fts.current(root)
    assert all(os.path.isdir(os.path.join(root, "index/_search", v)) for v in cur.values())


def test_rebuild_only_what_changed(built):
    root, _ = built
    con = duckdb.connect()
    assert fts.build(root, con, log=lambda s: None) == []
    write_parquet(os.path.join(root, "parts/m5/text/2026-10.parquet"), COLS, [row("brand new hub line", "2026-10-23T13:00:00.000Z")])
    Parts(root).index(con, log=lambda s: None)
    assert fts.build(root, con, log=lambda s: None) == ["prose_open"]   # the sealed months are not touched


@pytest.mark.parametrize("span", [1, 20_000, 10**9])
def test_a_text_table_in_spans_is_the_whole_in_its_order(root, monkeypatch, span):
    """One span after the other gives what one query over everything gives (#426): copies are folded, notes stand between the
    messages by their time, and what has no time comes last."""
    def at(ts, **more):
        return {**row(ts=ts or "", **more), "ts": ts, "ts_th": ts}
    times = [f"2026-{m:02d}-{d:02d}T{h:02d}:{s:02d}:00.000Z" for m in (8, 9, 10) for d in (1, 2) for h in (0, 16, 17, 23) for s in (0, 59)]
    for month in ("2026-08", "2026-09", "2026-10", "undated"):   # a message has two parts, and every third row is on two machines
        rows = [at(t, text=f"message {i} " + "x" * (i % 90), sid=f"s-{i % 5}", chunk=c, msgkey=f"{99 - i:032d}")
                for i, t in enumerate([*times, None, None]) for c in (0, 1) if (t or "undated")[:7] == month]
        write_parquet(os.path.join(root, f"parts/m5/text/{month}.parquet"), COLS, rows)
        write_parquet(os.path.join(root, f"parts/mba/text/{month}.parquet"), COLS, rows[::3])
    notes = [{**at(t, text=f"note {i}", msgkey=f"n{i}"), "title": "a note"} for i, t in enumerate(["", "2020-01-01", *times[::2], "it's late", None])]
    write_parquet(os.path.join(root, "parts/m5/vault/notes.parquet"), [*COLS, "title"], [*notes, {**notes[4], "msgkey": "empty on one", "text": ""}])
    # the same notes on another machine, where every file has another time; one is longer there, and one is only there
    write_parquet(os.path.join(root, "parts/mba/vault/notes.parquet"), [*COLS, "title"],
                  [{**n, "ts": o["ts"], "ts_th": o["ts"], "text": "older " + n["text"]} for n, o in zip(notes, reversed(notes))]
                  + [{**notes[3], "chunk": 1, "text": "more"}, {**notes[4], "msgkey": "only here"}, {**notes[20], "msgkey": "empty on one"}])
    monkeypatch.setattr(fts, "SPAN", span)
    con, parts = duckdb.connect(), Parts(root)
    months = [*parts.months(), "history"]
    want = con.execute(fts._select(parts, "prose", months, con)).fetchall()
    assert [tuple(r.values()) for b in fts._rows(con, parts, "prose", months) for r in b.to_pylist()] == want and len(want) == 2 * 50 + 28 + 3
    n = len(fts.spans(con, [p for fs in fts._files(parts, "prose", months).values() for p in fs]))
    assert {1: n == 3 * 2 * 4 + 3 + 1, 20_000: 3 < n < 12, 10**9: n == 2}[span]   # an hour is never cut, and the last span is for the rows without a time
    assert fts.spans(con, []) == [] and list(fts._rows(con, parts, "discord", months)) == []


def test_commits_and_notes_in_spans_stand_once(root, monkeypatch):
    """They are folded before (gitlog.py, memory.py …): one file, read by its spans too."""
    con, parts = duckdb.connect(), Parts(root)
    os.makedirs(os.path.join(root, "index/_git"))
    con.execute(f"""COPY (SELECT 'k' || (99 - i) AS msgkey, 0::BIGINT AS chunk, 'key' AS key, '2026-10' AS month, 's' AS sid,
        CASE WHEN i < 48 THEN '2026-10-' || lpad((1 + i // 24)::VARCHAR, 2, '0') || 'T' || lpad((i % 24)::VARCHAR, 2, '0') || ':00:00Z' END AS ts, '' AS ts_th, 'assistant' AS role,
        'git' AS engine, 'neo' AS cat, 'git' AS layer, ['m5', 'mba'] AS machines, 'commit ' || i AS text, 'a title' AS title FROM range(50) t(i)) TO '{root}/index/_git/commits.parquet' (FORMAT parquet)""")
    monkeypatch.setattr(fts, "SPAN", 1500)
    got = [r for b in fts._rows(con, parts, "git", ["2026-10", "history"]) for r in b.to_pylist()]
    assert [r["text"] for r in got] == [f"commit {i}" for i in (*range(48), 49, 48)] and got[0]["machines"] == ["m5", "mba"]
    assert len(fts.spans(con, [f"{root}/index/_git/commits.parquet"])) > 20
    assert fts._files(parts, "git", ["2026-10"]) == {}, "they belong to the history table"


def test_tables_nobody_reads_go_before_new_ones_come(root, monkeypatch):
    """A generation stays while one of its tables is published. What else is in it goes, and before the next tables come: a
    small hub may have no room for both (#426)."""
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    con = duckdb.connect()

    def push(n):
        part = os.path.join(root, "parts/m5/text/2026-10.parquet")
        write_parquet(part, COLS, [row(f"push {n}", "2026-10-23T10:00:00.000Z")])
        os.utime(part, (n, n))   # another part: they all have one size
        monkeypatch.setattr(os, "getpid", lambda: n)   # a generation is named by the second and the process
        Parts(root).index(con, log=lambda s: None)
        return fts.build(root, con, log=lambda s: None)
    push(0)
    first = os.path.join(fts.search_dir(root), fts.current(root)["prose_history"].split("/")[0])
    os.utime(first, (1, 1))
    whole = sorted(os.listdir(first))
    left = [t for t in whole if t != "prose_open.lance"]
    for n in (1, 2):
        assert push(n) == ["prose_open"] and sorted(os.listdir(first)) == whole   # it is one of the newest three
    assert push(3) == ["prose_open"] and sorted(os.listdir(first)) == left != whole
    assert os.path.getmtime(first) == 1, "or it would count as one of the newest"
    os.makedirs(os.path.join(first, "prose_open.lance"))   # as relic5 left it until now
    os.utime(first, (1, 1))
    seen = []
    real = fts._write
    monkeypatch.setattr(fts, "_write", lambda *a: (seen.append(sorted(os.listdir(first))), real(*a))[1])
    assert push(4) == ["prose_open"] and seen == [left]
    assert Relic5(root, duckdb.connect()).search("mba")["hits"]


@pytest.mark.parametrize("apart", [False, True])
def test_an_index_that_may_be_coming_down_from_a_bucket_is_not_tidied_first(root, monkeypatch, apart):
    """seed_local copies the generations first and current.json last: until then nobody knows which tables are read."""
    con, sd = duckdb.connect(), root + "-cache" if apart else fts.search_dir(root)
    Parts(root).index(con, log=lambda s: None)
    monkeypatch.setattr(fts, "search_dir", lambda root: sd)
    coming = [f"2026010{i}-000000-1" for i in range(1, 7)]
    for g in coming:
        os.makedirs(os.path.join(sd, g, "tools_history.lance"))
    if apart:   # an older index is published there, and a newer one comes
        with open(os.path.join(sd, "current.json"), "w") as f:
            json.dump({"tools_history": f"{coming[0]}/tools_history.lance"}, f)
    seen, real = [], fts._write
    monkeypatch.setattr(fts, "_write", lambda *a: (seen.append([g for g in coming if os.path.isdir(os.path.join(sd, g))]), real(*a))[1])
    assert fts.build(root, con, log=lambda s: None) and seen and all(s == coming for s in seen)


def test_a_tables_duckdb_is_closed_before_its_text_index_is_made(root, monkeypatch):
    """It gives a finished query's memory back only then (#426)."""
    from lancedb.table import LanceTable
    con, own, seen, indexed = duckdb.connect(config={"memory_limit": "512MiB", "threads": 3, "temp_directory": f"{root}/spill"}), fts._own, [], []
    Parts(root).index(con, log=lambda s: None)
    monkeypatch.setattr(fts, "_own", lambda c, r: seen.append(own(c, r)) or seen[-1])
    asked = lambda c: c.execute("SELECT current_setting('memory_limit'), current_setting('threads'), current_setting('temp_directory')").fetchone()
    rows, make = fts._rows, LanceTable.create_index
    monkeypatch.setattr(fts, "_rows", lambda c, *a: indexed.append(asked(c)) or rows(c, *a))

    def create_index(self, *a, **k):
        with pytest.raises(duckdb.ConnectionException):
            seen[-1].execute("SELECT 1")
        indexed.append(self.name)
        return make(self, *a, **k)
    monkeypatch.setattr(LanceTable, "create_index", create_index)
    done = fts.build(root, con, log=lambda s: None)
    was = asked(con)   # the same limits, and a folder of its own
    assert done and [x for x in indexed if x in done] == done and {x for x in indexed if x not in done} == {(was[0], was[1], f"{root}/spill-table")}
    assert was[2] == f"{root}/spill"


def test_a_table_with_a_wrong_column_is_not_made(built, monkeypatch):
    root, _ = built
    before, rows = fts.current(root), fts._rows
    monkeypatch.setattr(fts, "_rows", lambda *a: (b.set_column(b.schema.get_field_index("role"), "role", [1] * b.num_rows) for b in rows(*a)))
    with pytest.raises(ValueError, match="does not match its schema.*role"):
        fts.build(root, duckdb.connect(), log=lambda s: None, force=True)
    assert fts.current(root) == before


def test_bm25_thai_and_fold(built):
    root, _ = built
    r = Relic5(root, duckdb.connect())
    hits = r.search("ภาษาไทย")["hits"]
    assert len(hits) == 1 and hits[0]["score"] > 0 and "fallback" not in r.search("ภาษาไทย")
    shared = r.search("shared")["hits"]
    assert len(shared) == 1 and shared[0]["machines"] == ["m5", "mba"]
    assert len(r.search("resumed watermark")["hits"]) == 1               # (ts, role, text) fold across sessions


def test_widening_narrowest_window(built):
    root, _ = built
    r = Relic5(root, duckdb.connect())
    res = r.search("hub")
    assert res["widened"] and res["horizon"] == "archive" and res["horizons_tried"] == ["7d", "15d", "1m", "3m", "archive"]
    one = r.search("deploy")
    assert one["horizons_tried"][-1] == "archive"                       # 1 hit < target: widens to the end
    assert r.search("hub", horizon="7d")["horizons_tried"] == ["7d"]
    assert r.search("hub", since="2026-08-01")["horizon"] == "window"


def test_widening_never_hides_older_hits(built):
    """Issue #19: widening stops in a window with enough hits, but the best older hits still follow them."""
    root, _ = built
    r = Relic5(root, duckdb.connect())
    res = r.search("hub", limit=2)                                       # 2 hits in the last 7 days: widening stops there
    assert res["horizons_tried"] == ["7d"] and res["older_hits"] > 0 and "older ones" in res["note"]
    months = [h["partition"] for h in r.search("hub", limit=50)["hits"]]
    assert "2026-08" in months and "2026-09" in months                   # august and september reached on the first call
    recent = r.search("hub", limit=2)["hits"]
    assert all(h["ts"] >= "2026-10-16" for h in recent[:2])              # the window's hits still come first
    assert r.search("hub", horizon="7d", limit=2)["older_hits"] == 0      # an explicit window means only that window


def test_prose_before_tools(built):
    root, _ = built
    hits = Relic5(root, duckdb.connect()).search("hub", with_="tools", limit=50)["hits"]
    layers = [h["layer"] for h in hits]
    assert "tools" in layers and layers.index("tools") > max(i for i, l in enumerate(layers) if l == "prose")


def test_cursor_pins_horizon(built):
    root, _ = built
    r = Relic5(root, duckdb.connect())
    a = r.search("hub", limit=1)
    b = r.search("hub", limit=1, cursor=a["next_cursor"])
    assert b["horizons_tried"] == [a["horizon"]] and not {h["uid"] for h in a["hits"]} & {h["uid"] for h in b["hits"]}
    with pytest.raises(UsageError):
        r.search("white", cursor=a["next_cursor"])


def test_unparseable_query_falls_back(built):
    root, _ = built
    r = Relic5(root, duckdb.connect()).search('"unbalanced')
    assert "hits" in r


def test_sort_newest_and_ephemeral(built):
    root, _ = built
    from conftest import row, write_parquet, COLS
    write_parquet(os.path.join(root, "parts/m5/text/2026-10.parquet"), COLS, [
        row("hub log at /tmp/claude-501/scratchpad/out.txt", "2026-10-23T12:00:00.000Z"),
        row("hub hub hub hub very relevant hub", "2026-10-20T12:00:00.000Z")])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    r = Relic5(root, duckdb.connect())
    rel = r.search("hub", horizon="archive")["hits"]
    new = r.search("hub", horizon="archive", sort="newest")["hits"]
    assert [h["ts"] for h in new] == sorted((h["ts"] for h in new), reverse=True) and rel[0]["ts"] != new[0]["ts"]
    assert new[0]["ephemeral"] == ["/tmp/claude-501/scratchpad/out.txt"] and rel[0]["ephemeral"] is None


def test_exact_phrase_ranks_first(built):
    root, _ = built
    from conftest import row, write_parquet, COLS
    write_parquet(os.path.join(root, "parts/m5/text/2026-10.parquet"), COLS, [
        row("I want to use ego browser to test it", "2026-10-21T12:00:00.000Z", sid="p1"),
        row("use the browser to want ego things to to to to to", "2026-10-22T12:00:00.000Z", sid="p2")])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    hits = Relic5(root, duckdb.connect()).search("to use ego browser to", horizon="archive")["hits"]
    assert hits[0]["session_uuid"] == "p1" and {h["session_uuid"] for h in hits} >= {"p1", "p2"}


def test_explain_shows_tokens_weights_and_what_each_hit_matched(root):
    from fastapi.testclient import TestClient
    from relic5.api import make_app
    from relic5.doors import Doors
    from relic5.cli import main
    main(["index", "--root", root])
    import os
    os.environ["RELIC5_WARM"] = "0"
    c = TestClient(make_app(root, {"m5": "t"}, Doors({"m5": "t"}, enabled=False)))
    H = {"Authorization": "Bearer t"}
    e = c.get("/api/explain", params={"q": "Deploy the HUB ค้นหาได้ไหม"}, headers=H).json()
    assert e["tokens"][:3] == ["deploy", "the", "hub"] and "ค้นหา" in e["tokens"]
    t = {x["token"]: x for x in e["terms"]}
    assert t["deploy"]["rows"] == 1 and t["hub"]["rows"] >= 2 and t["deploy"]["idf"] > t["hub"]["idf"]
    assert e["rows"] > 0 and e["phrase_rows"] is not None
    hits = c.get("/api/search", params={"q": "deploy hub"}, headers=H).json()["hits"]
    assert hits and all(set(h["matched"]) <= {"deploy", "hub"} for h in hits) and any(h["matched"] == ["deploy", "hub"] for h in hits)
    assert c.get("/api/explain", params={"q": " "}, headers=H).status_code == 400
