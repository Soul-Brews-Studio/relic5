"""A machine keeps one request open at the hub, and the hub answers it with "import" when somebody asks for a sync (#473)."""
import asyncio, json, os, signal, socket, stat, subprocess, sys, threading, time

import httpx
import pytest
from fastapi.testclient import TestClient

from relic5 import jobs, perf
from relic5 import machinelinks as ML
from relic5.api import make_app
from relic5.doors import Doors
from relic5.status import status
from relic5.tokens import Tokens

TOKENS = {"m5": "tok-m5", "mba-link": "tok-mba", "m6-cli": "tok-m6", "reader": "tok-reader"}
OF = {"m5": "tok-m5", "mba": "tok-mba"}
FORM = {"X-Relic5-Request": "1"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def clock(monkeypatch):
    t = [float(int(time.time()))]
    monkeypatch.setattr(ML, "now", lambda: t[0])
    monkeypatch.setattr(ML, "tick", lambda: t[0] - 1e9)
    return t


@pytest.fixture
def app(root, tmp_path, monkeypatch, clock):
    """A hub on m6 with closed doors."""
    monkeypatch.setenv("RELIC5_LINKS_JSON", str(tmp_path / "conf/links.json"))
    monkeypatch.setattr("relic5.status.hub_machine", lambda: "m6")
    return make_app(root, TOKENS, Doors(TOKENS, enabled=False))


class Hub:
    """What a machine and a caller do, on the one event loop that a server has."""
    def __init__(self, app):
        self.links = app.state.links
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://hub")

    async def ask(self, m, wait=0, token=None, **body):
        r = await self.http.post("/api/link", json={"machine": m, "wait": wait, **body}, headers=bearer(token or OF[m]))
        return r.json()

    async def holds(self, m, **body):
        q = asyncio.create_task(self.ask(m, 55, **body))
        for _ in range(200):
            await asyncio.sleep(0.005)
            if m in self.links.held:
                return q
        raise AssertionError("the question is not held")

    async def sync(self, **body):
        r = await self.http.post("/api/sync", json=body, headers=bearer("tok-m6") | FORM)
        assert r.status_code == 202, r.text
        return r.json()

    async def of(self, m):
        got = (await self.http.get("/api/links", headers=bearer("tok-reader"))).json()
        return next(x for x in got["links"] if x["machine"] == m)


def on(app, scenario):
    async def go():
        hub = Hub(app)
        async with hub.http:
            await asyncio.wait_for(scenario(hub), 20)
    asyncio.run(go())


def lines(root):
    p = os.path.join(root, "logs/jobs.jsonl")
    return [e for e in map(json.loads, open(p)) if e["verb"] == "sync"] if os.path.exists(p) else []


@pytest.mark.parametrize("door, is_m5, may_call", [
    ("token:m5", True, False), ("token:m5-cli", True, False), ("token:m5-link", True, False), ("tailnet:m5", True, True),
    ("token:mba", False, False), ("token:m55", False, False), ("token:m5-cli-2", False, False), ("token:m6-cli", False, True),
    ("loopback", False, True), ("passkey:m5", False, True), ("oauth:m5", False, False)])
def test_who_is_m5_and_who_may_call_it(door, is_m5, may_call):
    assert (ML.speaks(door, "m5", "m6"), ML.may_call(door, "m6")) == (is_m5, may_call)
    assert ML.speaks(door, "m6", "m6") is (door in ("loopback", "token:m6-cli"))


def test_a_machine_registers_and_every_reader_sees_it(app, clock):
    async def scenario(hub):
        said = {"app": "26.12.25-alpha.1", "os": "macOS 27.3\n arm64\x1b[31m" + "x" * 90, "sends": "own", "unknown": 1}
        assert await hub.ask("m5", **said) == {"call": None, "wait": 25}
        t = ML.iso(clock[0])
        assert (await hub.http.get("/api/links", headers=bearer("tok-reader"))).json() == {"hub": "m6", "links": [
            {"machine": "m5", "online": True, "since": t, "last_seen": t, "app": "26.12.25-alpha.1", "os": ("macOS 27.3 arm64 [31m" + "x" * 90)[:60],
             "sends": "own", "token": "m5", "call": None}]}
        path = hub.links.path
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and "tok-" not in open(path).read()
        os.remove(path)
        await hub.ask("m5", **said)
        assert not os.path.exists(path)      # a question alone writes nothing
        await hub.ask("m5", **said | {"app": "26.12.26"})
        assert json.load(open(path))["m5"]["app"] == "26.12.26"
        clock[0] += 39
        assert (await hub.of("m5"))["online"]
        clock[0] += 1
        gone = await hub.of("m5")
        assert (gone["online"], gone["since"], gone["last_seen"]) == (False, t, t)
        await hub.ask("m5", **said)
        assert (await hub.of("m5"))["since"] == ML.iso(clock[0])   # since when it is here, not since when it is known
    on(app, scenario)


def test_a_call_ends_the_held_question_and_is_followed_to_its_end(app, root, clock):
    async def scenario(hub):
        q = await hub.holds("m5")
        got = await hub.sync(machine="m5")
        i = got["called"][0]["id"]
        assert got == {"called": [{"machine": "m5", "id": i}], "not": []}
        said = {"call": {"id": i, "do": "import", "by": "m6", "at": ML.iso(clock[0])}}
        assert await q == said
        # that answer may have gone to a laptop that sleeps: the call is taken by the first word about it, and until then it is given again
        assert (await hub.of("m5"))["call"]["state"] == "waiting" and await hub.ask("m5") == said
        clock[0] += 2
        assert await hub.ask("m5", now={"call": i, "state": "running", "step": "scan"}) == {"call": None, "wait": 25}
        assert (await hub.sync(machines=["m5"]))["called"] == [{"machine": "m5", "id": i}]   # never a second import beside it
        clock[0] += 100   # it asks nothing while it works, and is here
        assert (await hub.of("m5"))["online"]
        await hub.ask("m5", now={"call": i, "state": "running", "step": "push"})
        await hub.ask("m5", now={"call": "sync-m5-another", "state": "failed", "line": "of a call from before"})
        end = {"call": i, "state": "done", "step": "push", "rc": 0, "line": "imported in 102 s"}
        await hub.ask("m5", now=end), await hub.ask("m5", now=end)   # said until it was heard, so maybe twice
        await hub.ask("m5", now={"call": i, "state": "running", "step": "scan"})   # and nothing after it counts
        t = clock[0]
        assert (await hub.of("m5"))["call"] == {"id": i, "state": "done", "by": "m6", "at": ML.iso(t - 102), "taken_at": ML.iso(t - 100),
                                                "ended_at": ML.iso(t), "step": "push", "rc": 0, "line": "imported in 102 s"}
        assert (await hub.sync(all=True))["called"][0]["id"] != i   # it is over: this is a new one
    on(app, scenario)
    first = [e for e in lines(root) if e["job"] == lines(root)[0]["job"]]
    assert [(e["state"], e.get("step"), e.get("rc")) for e in first] == [("start", None, None), ("progress", "scan", None), ("progress", "push", None), ("done", "push", 0)]
    assert all(e["host"] == "m5" and e["message"] == "machine m5" and "pid" not in e for e in lines(root))


def test_a_call_that_nobody_takes_or_that_goes_silent(app, root, clock):
    async def scenario(hub):
        await hub.ask("m5")
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        clock[0] += 61
        c = (await hub.of("m5"))["call"]
        assert (c["state"], c["line"], c["ended_at"]) == ("missed", "nobody took it within 60 s", ML.iso(clock[0]))
        assert await hub.ask("m5") == {"call": None, "wait": 25}   # not kept for later
        await hub.ask("m5", now={"call": i, "state": "running", "step": "scan"})   # but one that did begin is believed
        for _ in range(4):
            clock[0] += 200
            await hub.ask("m5", now={"call": i, "state": "running", "step": "scan"})
        assert [e["state"] for e in lines(root)][-2:] == ["progress", "progress"]   # so that jobs.read believes it too
        assert [e["job"] for e in jobs.read(root, clock[0])[1]] == [i]
        clock[0] += 901
        c = (await hub.of("m5"))["call"]
        assert (c["state"], c["line"]) == ("failed", "no word for 15 minutes") and jobs.read(root, clock[0])[1] == []
        await hub.ask("m5", now={"call": i, "state": "done", "rc": 0, "line": "imported in 30 min"})   # it slept, and did end
        assert (await hub.of("m5"))["call"]["state"] == "done"
    on(app, scenario)
    assert jobs.read(root)[0][0]["state"] == "done"


def test_a_machine_cannot_fill_the_job_log(app, root):
    """jobs.read sees the end of the log only: one that says something else all the time would hide a backup that failed."""
    async def scenario(hub):
        await hub.ask("m5")
        for calls in (1, 2):
            i = (await hub.sync(machine="m5"))["called"][0]["id"]
            for n in range(80):
                await hub.ask("m5", now={"call": i, "state": ("running", "done")[n == 79], "step": f"s{n}"})
            assert len(lines(root)) == calls * (1 + ML.WORDS + 1) and lines(root)[-1]["state"] == "done"   # its end is always there
            assert (await hub.of("m5"))["call"]["step"] == "s79"   # the list knows it all the same
    on(app, scenario)


@pytest.mark.parametrize("end", ["failed", "done"])
def test_after_its_end_no_late_word_opens_a_call_again(app, end):
    """A hub that stood still reads what a machine said in any order, also after the machine has given that word up."""
    async def scenario(hub):
        await hub.ask("m5")
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        for state in ("running", end, "running", "failed", "done"):
            await hub.ask("m5", now={"call": i, "state": state, "step": "scan", "line": f"it says {state}"})
        c = (await hub.of("m5"))["call"]
        assert (c["state"], c["line"]) == (end, f"it says {end}") and c["ended_at"]
        again = (await hub.sync(machine="m5"))["called"][0]["id"]
        assert again != i and (await hub.ask("m5"))["call"]["id"] == again
    on(app, scenario)


def test_the_hub_ends_a_missed_call_by_itself(app, root, clock, monkeypatch):
    monkeypatch.setattr(ML, "TAKE", 0.1)

    async def scenario(hub):
        await hub.ask("m5")
        await hub.sync(machine="m5")
        assert [e["state"] for e in lines(root)] == ["start"]
        clock[0] += 1
        await asyncio.sleep(0.4)
        assert [e["state"] for e in lines(root)] == ["start", "missed"]   # and nobody asked how it goes
        assert lines(root)[1]["line"].startswith("nobody took it within") and "rc" not in lines(root)[1]
    on(app, scenario)


def test_who_is_not_here_is_not_called(app, clock):
    async def scenario(hub):
        assert await hub.sync(all=True) == {"called": [], "not": []}
        await hub.ask("m5"), await hub.ask("mba")
        clock[0] += 50
        q = await hub.holds("mba")
        got = await hub.sync(machines=["m5", "mba", "white", "mba", "\x1b[31m"])
        assert [c["machine"] for c in got["called"]] == ["mba"] and (await q)["call"]["id"] == got["called"][0]["id"]
        assert got["not"] == [{"machine": "m5", "why": f"not here, last seen {ML.iso(clock[0] - 50)}"},
                              {"machine": "white", "why": "not registered here: `relic5 link` never ran there"},
                              {"machine": "[31m", "why": "not registered here: `relic5 link` never ran there"}]
        assert (await hub.of("m5"))["call"] is None
        assert [c["machine"] for c in (await hub.sync(all=True))["called"]] == ["mba"]
    on(app, scenario)


def test_a_newer_question_ends_the_older_one(app):
    async def scenario(hub):
        older = await hub.holds("m5")
        await hub.ask("m5")   # one that is not held says something, and leaves it
        assert not older.done()
        newer = asyncio.create_task(hub.ask("m5", 55))
        assert await older == {"call": None, "again": False}
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        assert (await newer)["call"]["id"] == i
        assert await hub.ask("mba", 0.05) == {"call": None, "wait": 25}
        assert hub.links.held == {}
    on(app, scenario)


def test_the_hub_stops_and_comes_back(app, root, clock):
    async def scenario(hub):
        q, r = await hub.holds("m5"), await hub.holds("mba")
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        await q
        await hub.ask("m5", now={"call": i, "state": "running", "step": "extract"})
        clock[0] += 7
        hub.links.close()
        assert await r == {"call": None, "wait": 25} == await hub.ask("mba", 55)   # nobody is held any more
    on(app, scenario)

    stopped = clock[0]
    clock[0] += 500   # this hub was down for longer than anybody thought

    async def after(hub):
        assert (await hub.of("mba"))["last_seen"] == ML.iso(stopped)
        clock[0] += 800
        assert await hub.ask("m5") == {"call": None, "wait": 25}   # a link that was started anew knows nothing of the import that still runs
        c = (await hub.of("m5"))["call"]
        assert (c["state"], c["step"]) == ("running", "extract")   # its 15 minutes began when this hub did
        clock[0] += 101
        assert (await hub.of("m5"))["call"]["state"] == "failed"
    on(make_app(root, TOKENS, Doors(TOKENS, enabled=False)), after)


@pytest.mark.parametrize("away, state", [(70, "waiting"), (130, "missed")])
def test_a_call_that_was_out_when_the_hub_stopped(app, root, clock, away, state):
    async def scenario(hub):
        await hub.ask("m5")
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        clock[0] += away                     # killed, and here again
        later = hub.links.__class__(root)
        later.sweep()
        c = later.machines["m5"]["call"]
        assert (c["id"], c["state"]) == (i, state)
        clock[0] += 51
        later.sweep()
        assert c["state"] == "missed"        # two minutes after the call it is over in any case
        later.timer and later.timer.cancel()
    on(app, scenario)


def test_a_file_that_says_running_for_days(app, root, clock):
    """It could not be written when that import ended. The call of today is a new one, and the machine gets it."""
    async def scenario(hub):
        await hub.ask("m5")
        old = (await hub.sync(machine="m5"))["called"][0]["id"]
        await hub.ask("m5", now={"call": old, "state": "running", "step": "push"})
        clock[0] += 3 * 86400
        later = make_app(root, TOKENS, Doors(TOKENS, enabled=False))
        async with Hub(later).http as http:
            hub.http, hub.links = http, later.state.links
            await hub.ask("m5")
            new = (await hub.sync(machine="m5"))["called"][0]["id"]
            assert new != old and (await hub.ask("m5"))["call"]["id"] == new
            await hub.ask("m5", now={"call": new, "state": "done"})
    on(app, scenario)


@pytest.mark.parametrize("state, after", [("waiting", 61), ("running", 901)])
def test_a_clock_that_is_set_back(app, clock, monkeypatch, state, after):
    ticks = [5.0]
    monkeypatch.setattr(ML, "tick", lambda: ticks[0])

    async def scenario(hub):
        await hub.ask("m5")
        i = (await hub.sync(machine="m5"))["called"][0]["id"]
        if state == "running":
            await hub.ask("m5", now={"call": i, "state": "running", "step": "scan"})
        clock[0] -= 3600
        ticks[0] += after - 2
        assert (await hub.of("m5"))["call"]["state"] == state
        ticks[0] += 2
        assert (await hub.of("m5"))["call"]["state"] == {"waiting": "missed", "running": "failed"}[state]
    on(app, scenario)


def test_what_a_killed_hub_remembers(app, clock):
    async def scenario(hub):
        for _ in range(30):
            await hub.ask("m5")
            clock[0] += 25
        kept = json.load(open(hub.links.path))["m5"]
        assert kept["since"] == ML.iso(clock[0] - 750) and ML.epoch(kept["last_seen"]) - ML.epoch(kept["since"]) == ML.KEEP + 25   # and not each time
    on(app, scenario)


def test_a_list_that_cannot_be_kept_is_said_once(app, tmp_path, capsys):
    async def scenario(hub):
        folder = os.path.dirname(hub.links.path)
        os.makedirs(folder)
        for mode, said in [(0o500, 1), (0o700, 0), (0o500, 1)]:
            os.chmod(folder, mode)
            for n in range(3):
                await hub.ask("m5", app=f"26.12.{n}")
            assert (await hub.of("m5"))["app"] == "26.12.2" and capsys.readouterr().err.count("links.json cannot be written (Permission denied)") == said
        os.chmod(folder, 0o700)
    on(app, scenario)


@pytest.mark.parametrize("text", ["", "[]", "{\"m5\": 7, \"M 5\": {}, \"mba\": {\"call\": {\"id\": 7}}}"])
def test_a_broken_file_is_begun_anew(app, root, text):
    path = app.state.links.path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)

    async def scenario(hub):
        assert (await hub.ask("m5"))["wait"] == 25 and (await hub.of("m5"))["online"] and set(hub.links.machines) <= {"m5", "mba"}
    on(make_app(root, TOKENS, Doors(TOKENS, enabled=False)), scenario)


def test_what_is_refused(app, monkeypatch):
    c = TestClient(app)
    ask = lambda token="tok-m5", **kw: c.post("/api/link", headers=bearer(token), **kw)
    assert ask(json={"machine": "m5", "wait": 0}).status_code == 200
    r = ask("tok-reader", json={"machine": "m5"})
    assert r.status_code == 403 and r.json()["error"].startswith("only m5 itself registers as m5: with its own token (m5, m5-cli or m5-link)")
    assert ask("tok-m5", json={"machine": "mba"}).status_code == 403
    for body in ({}, {"machine": 5}, {"machine": "M5"}, {"machine": "-m5"}, {"machine": "../m5"}, {"machine": "m" * 41}, {"machine": "m5\n"}):
        assert ask(json=body).status_code == 400, body
    assert c.post("/api/link", json={"machine": "m5"}).status_code == c.post("/api/sync", json={"all": True}).status_code == 401
    for raw in (b"", b"{", b"[]", b"[" * 5000, b"\xff"):
        assert c.post("/api/link", content=raw, headers=bearer("tok-m5") | {"Content-Type": "application/json"}).status_code == 400, raw
    assert c.post("/api/link", content=b'{"machine": "m5"}', headers=bearer("tok-m5") | {"Content-Type": "text/plain"}).status_code == 400
    assert ask(json={"machine": "m5", "app": "x" * 9000}).status_code == 413
    monkeypatch.setattr(ML, "MACHINES", 1)
    assert ask("tok-mba", json={"machine": "mba", "wait": 0}).status_code == 409 and ask(json={"machine": "m5", "wait": 0}).status_code == 200

    call = lambda token="tok-m6", headers=FORM, **kw: c.post("/api/sync", headers=bearer(token) | headers, **kw)
    assert call(json={"machine": "m5"}).status_code == 202
    for token in ("tok-m5", "tok-reader"):
        r = call(token, json={"machine": "m5"})
        assert (r.status_code, r.json()["error"]) == (403, "a call comes from the hub's own machine or from somebody signed in with a passkey")
    assert call(headers={}, json={"machine": "m5"}).status_code == 400   # no X-Relic5-Request
    assert call(headers=FORM | {"Content-Type": "text/plain"}, content=b'{"all": true}').status_code == 400
    for body in ({}, {"machines": "m5"}, {"machines": [5]}, {"machine": None}, {"all": 1}, {"all": "yes"}):
        assert call(json=body).status_code == 400, body
    for more in ({"command": "ls"}, {"do": "import"}, {"path": "/etc"}, {"args": ["--all"]}, {"all": True}, {"machines": ["mba"]}):   # one word, and nothing beside it
        r = call(json={"machine": "m5"} | more)
        assert r.status_code == 400 and r.json()["error"].startswith("a call says which machines, and nothing else"), more


def test_another_sites_page_calls_nobody(root, app):
    """Behind an open door a browser on the hub's machine brings no token, only the name of the page's site."""
    c = TestClient(make_app(root, TOKENS, Doors(TOKENS)), base_url="http://127.0.0.1:8795", client=("127.0.0.1", 5))
    codes = [c.post("/api/sync", json={"all": True}, headers=FORM | ({"Origin": o} if o else {})).status_code
             for o in ("http://127.0.0.1:8795", None, "https://evil.example", "http://127.0.0.1:1")]
    assert codes == [202, 403, 403, 403]


@pytest.mark.parametrize("v, s", [(0, 0), (25, 25), (55, 55), (900, 55), (-1, 0), (10**400, 55), (float("nan"), 0), (float("inf"), 55), (None, 25), ("9", 25), (True, 25)])
def test_how_long_a_question_is_held(v, s):
    assert ML.seconds(v) == s


def test_a_question_is_no_slow_request(app):
    perf.RING.clear()
    c = TestClient(app)
    c.post("/api/link", json={"machine": "m5", "wait": 0}, headers=bearer("tok-m5"))
    c.get("/api/links", headers=bearer("tok-m5"))
    assert [r["path"] for r in perf.RING] == ["/api/links"]
    assert c.post("/api/link", json={"machine": "m5", "wait": 0}, headers=bearer("tok-reader")).status_code == 403
    assert [(r["path"], r["status"]) for r in perf.RING][1:] == [("/api/link", 403)]   # somebody tried to be m5


def test_the_log_says_where_a_call_is_and_why_it_failed(root, capsys):
    from relic5.cli import main
    for job, state, more in [("a", "progress", {"step": "push"}), ("b", "error", {"step": "push", "line": "push failed (exit code 255): no ssh connection to the hub"})]:
        jobs.emit(root, {"job": job, "verb": "sync", "state": state, "at": ML.iso(time.time()), "host": "m5", "message": "machine m5", **more})
    main(["log", "--root", root])
    said = capsys.readouterr().out
    assert "machine m5: push\n" in said and "machine m5: push failed (exit code 255): no ssh connection to the hub" in said


def test_a_missed_call_is_no_warning_and_hides_none(root):
    then, later = ML.iso(time.time() - 90), ML.iso(time.time() - 9)
    jobs.emit(root, {"job": "i", "verb": "index", "state": "error", "at": then, "host": "m6", "message": "the index failed"})
    jobs.emit(root, {"job": "s", "verb": "sync", "state": "error", "at": later, "host": "m5", "message": "machine m5"})
    assert [w for w in status(root)["warnings"] if "failed at" in w] == [f"last index failed at {then}: the index failed"]


@pytest.mark.parametrize("cmd", ["link", "links", "sync"])
def test_the_core_says_who_has_these_commands(cmd, capsys):
    from relic5 import cli
    with pytest.raises(SystemExit) as end:
        cli.main([cmd])
    assert end.value.code == 2 and cmd in cli.USAGE
    assert capsys.readouterr().err.startswith(f"relic5 {cmd}: only the Rust relic5 has it")


# ---- through a real server ----
def post(port, path, token, body, wait=5.0):
    """A connection that has asked, for the caller to read or to hang up."""
    s = socket.create_connection(("127.0.0.1", port), timeout=wait)
    b = json.dumps(body).encode()
    s.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\nContent-Type: application/json\r\n"
              f"X-Relic5-Request: 1\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b)
    return s


def soon(true, what, most=10.0):
    t0 = time.time()
    while not true():
        assert time.time() - t0 < most, what
        time.sleep(0.02)


def test_a_machine_that_hangs_up_waits_no_longer(app):
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="critical", lifespan="off"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    soon(lambda: server.started, "no server")
    s = post(server.servers[0].sockets[0].getsockname()[1], "/api/link", "tok-m5", {"machine": "m5", "wait": 55})
    soon(lambda: "m5" in app.state.links.held, "not held")
    s.close()
    soon(lambda: not app.state.links.held, "held for nobody", 3)
    server.should_exit = True
    t.join(5)
    assert not t.is_alive()


@pytest.mark.parametrize("stuck", [False, True])
def test_serve_stops_at_once_while_machines_wait(root, tmp_path, stuck):
    conf, fake = tmp_path / "conf", tmp_path / "bin"
    fake.mkdir()
    (fake / "tailscale").write_text("#!/bin/sh\nexit 1\n")
    (fake / "tailscale").chmod(0o755)
    tokens = Tokens(str(conf / "tokens.json"), str(conf / "tokens"))
    tok, me = tokens.new("m5"), tokens.new("m6")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")} | {
        "HOME": str(tmp_path), "PATH": f"{fake}:{os.environ['PATH']}", "RELIC5_TOKENS_JSON": str(conf / "tokens.json"), "RELIC5_TOKENS": str(conf / "tokens"),
        "RELIC5_DOORS": "token", "RELIC5_HUB_MACHINE": "m6", "RELIC5_WARM": "0", "RELIC5_AUTO_INDEX": "0"}
    p = subprocess.Popen([sys.executable, "-m", "relic5.cli", "serve", "--root", root, "--host", "127.0.0.1", "--port", str(port)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        def up():
            assert p.poll() is None, p.stdout.read()
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", port)) == 0
        soon(up, "no hub", 40)
        s = post(port, "/api/link", tok, {"machine": "m5", "wait": 55}, 10)
        here = lambda: httpx.get(f"http://127.0.0.1:{port}/api/links", headers=bearer(me)).json()["links"]
        soon(lambda: [x["online"] for x in here()] == [True], "not registered")
        if stuck:
            half = socket.create_connection(("127.0.0.1", port))   # its body never comes
            half.sendall(f"POST /api/link HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {tok}\r\nContent-Type: application/json\r\nContent-Length: 99\r\n\r\n{{".encode())
            time.sleep(0.5)
        t0 = time.time()
        p.send_signal(signal.SIGTERM)
        rc = p.wait(20)
        assert time.time() - t0 < (12 if stuck else 3) and rc in (0, -signal.SIGTERM)
        assert s.recv(65536).endswith(b'{"call":null,"wait":25}')   # an answer, and no broken line
        kept = json.load(open(conf / "links.json"))["m5"]
        assert kept["token"] == "m5" and kept["last_seen"] >= ML.iso(t0 - 1)
    finally:
        p.kill()
        p.wait()
