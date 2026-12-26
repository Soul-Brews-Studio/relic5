"""POST /mcp answers in a thread (#529): one long question does not hold up the others, and what the calls write stays whole."""
import asyncio, json, os, threading, time

import httpx
import pytest

from relic5 import discord, mcp, perf, pulse, ruleevents
from relic5.api import make_app
from relic5.doors import Doors


@pytest.fixture
def hub(root):
    app = make_app(root, {"m5": "t"}, Doors({"m5": "t"}, enabled=False))

    def run(steps):
        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://hub", headers={"Authorization": "Bearer t"}) as c:
                return await steps(c)
        return asyncio.run(go())
    return run


@pytest.fixture
def held(monkeypatch):
    """relic_search stands still until `go`; every tool says when it begins and ends. (Ten seconds at most: with the hub's
    loop held by the tool nobody could set it, and the test should fail, not hang.)"""
    real, said, go = mcp.call_tool, [], threading.Event()

    def call(relic, name, args, door=None):
        said.append(f"{name} begins")
        if name == "relic_search":
            go.wait(10)
        out = real(relic, name, args, door)
        said.append(f"{name} ends")
        return out
    monkeypatch.setattr(mcp, "call_tool", call)
    yield said, go
    go.set()


def tool(name, i=1, **a):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": a}}


async def until(said, what):
    while what not in said:
        await asyncio.sleep(0.005)


@pytest.mark.parametrize("batch", [False, True])
def test_others_are_answered_while_a_question_runs(hub, held, batch):
    said, go = held

    async def steps(c):
        msg = tool("relic_search", query="hub")
        long = asyncio.create_task(c.post("/mcp", json=[msg] if batch else msg))
        await until(said, "relic_search begins")
        assert (await c.get("/api/nothing")).status_code == 404
        assert (await c.get("/health")).json() == {"ok": True}
        assert (await c.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping"})).json()["result"] == {}
        assert "result" in (await c.post("/mcp", json=tool("relic_homes"))).json()
        assert (await c.get("/api/pulse")).json()["running"] == 1       # Ammi's sign is there while it runs, not after
        assert "relic_search ends" not in said and not long.done()
        go.set()
        r = (await long).json()
        assert "hits" in json.loads((r[0] if batch else r)["result"]["content"][0]["text"])
    hub(steps)
    assert pulse.now()["running"] == 0


def test_a_batch_keeps_its_order(hub, held):
    said, go = held

    async def steps(c):
        long = asyncio.create_task(c.post("/mcp", json=[tool("relic_search", 7, query="hub"), {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                                        tool("relic_homes", 8)]))
        await until(said, "relic_search begins")
        await c.get("/health")
        assert said == ["relic_search begins"]
        go.set()
        assert [r["id"] for r in (await long).json()] == [7, 8]
    hub(steps)
    assert said == ["relic_search begins", "relic_search ends", "relic_homes begins", "relic_homes ends"]


def test_the_thread_knows_the_request(hub, monkeypatch):
    """Whether the caller is outside (no Discord layer) and the route a query is filed under go into the thread with it."""
    seen = []
    monkeypatch.setattr(mcp, "call_tool", lambda *a: (seen.append((discord.PUBLIC.get(), perf.ROUTE.get(), threading.current_thread() is threading.main_thread())), (True, {}))[1])

    async def steps(c):
        await c.post("/mcp", json=tool("relic_homes"))
    hub(steps)
    assert seen == [(False, "/mcp", False)]


def test_many_at_once_each_have_their_line(hub, root):
    before = pulse.now()["n"]

    async def steps(c):
        return await asyncio.gather(*(c.post("/mcp", json=tool("relic_search", i, query=f"hub {i}")) for i in range(24)))
    got = [r.json() for r in hub(steps)]
    assert [r["id"] for r in got] == list(range(24))
    with open(os.path.join(root, "logs", "queries.jsonl")) as f:
        lines = [json.loads(x) for x in f]
    assert sorted(r["query"] for r in lines) == sorted(f"hub {i}" for i in range(24))
    ids = {r["query"]: r["id"] for r in lines}      # each answer names the line of its own question
    assert len(set(ids.values())) == 24
    assert all(json.loads(r["result"]["content"][0]["text"])["trace"]["id"] == ids[f"hub {r['id']}"] for r in got)
    assert pulse.now()["n"] == before + 24 and pulse.now()["running"] == 0


def test_rule_events_at_once_make_one_chain(hub, root, monkeypatch):
    """An event follows the newest one it read: read and append are one step, or two events follow the same one."""
    real = ruleevents.chain

    def chain(*a):
        out = real(*a)
        time.sleep(0.02)        # time enough for another thread to read the same chain
        return out
    monkeypatch.setattr(ruleevents, "chain", chain)

    async def steps(c):
        await asyncio.gather(*(c.post("/mcp", json=tool("relic_rule_event", i, rule="net/one-door", text=f"wording {i}")) for i in range(6)))
    hub(steps)
    evs = real(root, "net/one-door")["events"]
    assert len(evs) == 6 and [e["supersedes"] for e in evs] == [None] + [e["id"] for e in evs[:-1]]
