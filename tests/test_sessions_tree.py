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
