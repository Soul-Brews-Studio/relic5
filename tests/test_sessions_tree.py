"""#355: the Sessions page asks for engine, machine and the sub-agents nested under each session."""


def test_with_children_nests_subagents(relic):
    plain = relic.sessions()["sessions"][0]
    assert "subagents" not in plain and plain["children"] == 1
    r = relic.sessions(with_children=True)["sessions"]
    assert [k["uuid"] for k in r[0]["subagents"]] == ["agent-1"] and r[0]["subagents"][0]["parent"] == "s1-aaaa"
    assert r[1]["subagents"] == []


def test_engine_and_machine_filters(relic):
    assert relic.sessions(engine="claude")["total"] == 2 and relic.sessions(engine="codex")["total"] == 0
    assert relic.sessions(machine="m5")["total"] == 2 and relic.sessions(machine="mba")["total"] == 0
    assert [s["home"] for s in relic.sessions(machine="m5")["sessions"]] == ["m5", "m5"]


def test_the_route_takes_them(root):
    from fastapi.testclient import TestClient
    from relic5.api import make_app
    from relic5.doors import Doors
    tokens = {"m5": "tok-m5"}
    client, H = TestClient(make_app(root, tokens, Doors(tokens, enabled=False))), {"Authorization": "Bearer tok-m5"}
    j = client.get("/api/sessions", params={"with_children": "1", "engine": "claude", "machine": "m5"}, headers=H).json()
    assert j["total"] == 2 and j["sessions"][0]["subagents"][0]["uuid"] == "agent-1"
    assert client.get("/api/sessions", params={"machine": "nope"}, headers=H).json()["total"] == 0


def test_automatic_checks_stay_out_until_asked_for(root):
    """#559: by the tenant alone. A real session with the same name and as few events stays, and every count says what is left out."""
    import duckdb
    from relic5.query import AUTOMATIC, Relic5
    meta = f"{root}/parts/m5/meta/sessions.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT * FROM read_parquet('{meta}')")
    for sid, cat, day in (("probe-1", AUTOMATIC, 28), ("probe-2", AUTOMATIC, 29), ("short-1", "neo", 27)):
        con.execute("""INSERT INTO t SELECT * REPLACE (? AS sid, ? AS cat, NULL AS parent_sid, 'main' AS tier, 4 AS n_rows, '-x-check' AS proj,
                       ? AS first_ts, ? AS last_ts) FROM (SELECT * FROM t LIMIT 1)""", [sid, cat] + [f"2026-10-{day}T10:00:00.000Z"] * 2)
    con.execute(f"COPY t TO '{meta}' (FORMAT parquet)")
    relic = Relic5(root, duckdb.connect())
    r, every = relic.sessions(by_repo=True), relic.sessions(by_repo=True, automatic=True)
    ids = [s["uuid"] for s in r["sessions"]]
    assert "short-1" in ids and not [i for i in ids if i.startswith("probe-")]
    assert r["hidden"] == {"sessions": 2, "events": 8} and every["hidden"] == {"sessions": 0, "events": 0}
    assert [s["uuid"] for s in every["sessions"]][:2] == ["probe-2", "probe-1"]
    assert every["total"] - r["total"] == 2 and every["events"] - r["events"] == 8
    assert every["all"]["sessions"] - r["all"]["sessions"] == 2 and every["all"]["events"] - r["all"]["events"] == 8
    assert sum(x["sessions"] for x in r["repos"]) == r["total"] and sum(x["sessions"] for x in every["repos"]) == every["total"]
    assert relic.sessions(since="2026-10-29")["hidden"]["sessions"] == 1      # over the same window
    assert relic.session("probe-1")["uuid"] == "probe-1"      # and it still opens

