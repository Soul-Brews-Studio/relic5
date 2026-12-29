"""swr.py: how old a kept answer is, and how old it may be (#529). The clock here is a number, no test waits for the real one."""
import threading, types

import pytest
from fastapi.testclient import TestClient

from relic5 import selfknow, swr
from relic5.api import make_app
from relic5.doors import Doors

H = {"Authorization": "Bearer t"}


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(swr, "time", types.SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setenv("RELIC5_SWR", "1")
    monkeypatch.delenv("RELIC5_SWR_MAX_AGE", raising=False)
    swr.clear()
    yield now
    refreshed()
    swr.clear()


@pytest.fixture
def client(root):
    return TestClient(make_app(root, {"m5": "t"}, Doors({"m5": "t"}, enabled=False)))


def refreshed():
    for t in threading.enumerate():
        if t.name == "relic5-swr":
            t.join(10)


def counter():
    calls = []

    def fn():
        calls.append(1)
        return len(calls)
    return fn


def test_the_age_is_told_beside_the_plain_value(clock):
    fn, ages = counter(), []
    token = swr.AGES.set(ages)
    try:
        assert swr.get("k", 60, fn) == 1            # computed
        clock[0] += 59
        assert swr.get("k", 60, fn) == 1            # fresh
        clock[0] += 41
        assert swr.get("k", 60, fn) == 1            # stale, and refreshed behind it
        refreshed()
        assert swr.get("k", 60, fn) == 2
        clock[0] -= 5                               # the clock was set back: no age below 0
        assert swr.get("k", 60, fn) == 2
    finally:
        swr.AGES.reset(token)
    assert ages == [0, 59, 100, 0, 0]
    assert swr.get("k", 60, fn) == 2 and len(ages) == 5     # nobody wants to know: the value alone


@pytest.mark.parametrize("env, limit", [(None, 3600), ("500", 500), ("not a number", 3600), ("30", 30)])
def test_older_than_the_limit_is_computed_first(clock, monkeypatch, env, limit):
    if env:
        monkeypatch.setenv("RELIC5_SWR_MAX_AGE", env)
    fn = counter()
    assert swr.get("k", 60, fn) == 1
    clock[0] += limit - 1
    assert swr.get("k", 60, fn) == 1
    refreshed()
    n = swr.get("k", 60, fn)
    clock[0] += limit
    assert swr.get("k", 60, fn) == n + 1            # the new one, not the old one with a refresh behind it


def test_too_old_and_not_to_be_computed_is_an_error_not_the_old_answer(clock):
    assert swr.get("k", 60, lambda: "old") == "old"
    clock[0] += 9 * 86400

    def broken():
        raise OSError("the disk is away")
    with pytest.raises(OSError):
        swr.get("k", 60, broken)
    assert swr.get("k", 60, lambda: "new") == "new"


def test_two_that_find_it_too_old_compute_it_once(clock):
    assert swr.get("k", 60, lambda: "old") == "old"
    clock[0] += 9 * 86400
    begun, go, calls, got = threading.Event(), threading.Event(), [], []

    def slow():
        calls.append(1)
        begun.set()
        go.wait(10)
        return "new"
    ask = lambda: got.append(swr.get("k", 60, slow))
    a = threading.Thread(target=ask)
    a.start()
    assert begun.wait(10)
    b = threading.Thread(target=ask)
    misses = swr.STATS["miss"]
    b.start()
    while swr.STATS["miss"] == misses and b.is_alive():     # b has looked, and found that a is at it
        pass
    go.set()
    a.join(10), b.join(10)
    assert got == ["new", "new"] and len(calls) == 1


def test_a_route_says_how_old_its_answer_is(clock, client, monkeypatch):
    n = counter()
    monkeypatch.setattr(selfknow, "clients", lambda root: {"clients": n()})

    def ask():
        r = client.get("/api/clients", headers=H)
        refreshed()
        return r.json()["clients"], r.headers["age"]
    assert ask() == (1, "0")
    clock[0] += 59.9
    assert ask() == (1, "59")
    clock[0] += 100
    assert ask() == (1, "159")
    assert ask() == (2, "0")
    clock[0] += 9 * 86400                           # what #529 met: nobody asked for nine days
    assert ask() == (3, "0")


def test_every_route_through_swr_has_the_header_and_no_other(clock, client):
    kept = ["/api/clients", "/api/homes", "/api/artifacts", "/api/lineage", "/api/oracles", "/api/map", "/api/memory", "/api/tail", "/api/queries", "/api/hours",
            "/api/hours?date=nonsense", "/api/activity", "/api/usage", "/api/hours/months", "/api/hours/days", "/api/status", "/api/sessions", "/arra/api/stats"]
    for p in kept:
        first = client.get(p, headers=H)
        clock[0] += 2
        again = client.get(p, headers=H)
        assert (first.headers.get("age"), again.headers.get("age")) == ("0", "2"), p
        assert again.status_code == first.status_code and (p == "/api/status" or again.content == first.content), p
    for p in ("/health", "/api/search?q=hub", "/api/log", "/api/nothing"):
        assert "age" not in client.get(p, headers=H).headers, p


def test_without_swr_every_answer_is_new(clock, client, monkeypatch):
    monkeypatch.setenv("RELIC5_SWR", "0")
    for _ in range(2):
        assert client.get("/api/clients", headers=H).headers["age"] == "0"
        clock[0] += 100


def test_an_error_is_kept_for_seconds_only(clock):
    from starlette.responses import JSONResponse
    said = [JSONResponse({"error": "no vectors yet"}, status_code=400), {"points": 3}]
    first = swr.get("map", 120, lambda: said[0])
    assert first.status_code == 400
    clock[0] += 6
    assert swr.get("map", 120, lambda: said[1]) == {"points": 3}      # not the error again, for two minutes
    clock[0] += 121
    assert swr.get("map", 120, lambda: said[0]) == {"points": 3}      # the good one is given while a new one is asked for
    refreshed()
    assert swr.get("map", 120, lambda: said[0]) == {"points": 3}      # and an error does not take its place
    assert swr.get("tool", 60, lambda: (False, {"error": "x"})) == (False, {"error": "x"})
    clock[0] += 6
    assert swr.get("tool", 60, lambda: (True, {})) == (True, {})
