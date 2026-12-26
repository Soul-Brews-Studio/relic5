"""GET /api/pulse (#543): that somebody asks the hub something, whose question it was, and never what it was."""
import asyncio, time

import httpx
import pytest

from relic5 import perf, pulse
from relic5.api import make_app
from relic5.doors import Doors

TOKENS = {"m5-cli": "tok-m5", "m6": "tok-m6"}


@pytest.fixture
def ask(root):
    app = make_app(root, TOKENS, Doors(TOKENS, enabled=False))

    def run(*steps):
        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://hub", headers={"Authorization": "Bearer tok-m5"}) as c:
                return [await s(c) for s in steps]
        return asyncio.run(go())
    return run


async def beat(c, **q):
    r = await c.get("/api/pulse", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def tool(name, **a):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": a}}


def test_a_question_counts_and_a_poll_does_not(ask):
    async def polls(c):
        for p in ("/api/status", "/api/log", "/api/links", "/api/tail", "/api/sessions", "/api/pulse"):
            assert (await c.get(p)).status_code == 200, p
        for m in ({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, tool("relic_status")):
            assert (await c.post("/mcp", json=m)).status_code == 200

    async def questions(c):
        await c.get("/api/search", params={"q": "a very private word"})
        await c.post("/mcp", json=tool("relic_search", query="a very private word"), headers={"Authorization": "Bearer tok-m6"})
        await c.post("/mcp", json=[tool("relic_search", query="x"), tool("relic_status")])
        await c.get("/api/show", params={"id": "nothing"})      # a 404 was a question too
    a, _, b, _, d = ask(beat, polls, beat, questions, beat)
    assert b["n"] == a["n"] and d["n"] == a["n"] + 4 and d["running"] == 0 and d["from"] == "m5" and d["minute"] >= 4
    assert set(d) == {"n", "running", "from", "minute"}


def test_it_waits_until_there_is_one(ask):
    async def both(c):
        n, t = (await beat(c))["n"], time.monotonic()

        async def later():
            await asyncio.sleep(0.5)
            await c.get("/api/search", params={"q": "hub"}, headers={"Authorization": "Bearer tok-m6"})
        got, _ = await asyncio.gather(beat(c, after=n, wait=20), later())
        assert got["n"] == n + 1 and got["from"] == "m6" and 0.4 < time.monotonic() - t < 8
        t = time.monotonic()
        assert (await beat(c, after=got["n"], wait=0.5))["n"] == got["n"] and 0.4 < time.monotonic() - t < 4      # nobody asked
        t = time.monotonic()
        await beat(c, after=10**9, wait=20)      # a number from before a restart
        assert time.monotonic() - t < 2
    ask(both)


def test_it_wants_a_token_and_stands_in_no_log(ask):
    async def go(c):
        assert (await c.get("/api/pulse", headers={"Authorization": ""})).status_code == 401
        perf.RING.clear()
        await beat(c)
        assert not list(perf.RING)
    ask(go)


def test_one_that_fails_is_over_too():
    with pytest.raises(KeyError):
        with pulse.question("token:m5"):
            assert pulse.now()["running"] == 1
            raise KeyError
    assert pulse.now()["running"] == 0
