"""`relic5 link`, `links` and `sync` (cli/src/link.rs, #473): a hub on m6, and machines that each have a home of their own.
Skipped when the Rust binary is not built, like tests/test_rust_cli.py."""
import json, os, signal, stat, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_rust_cli import RUST, pytestmark   # noqa: F401  (the mark is for this file too)

TOOLS = {   # what an import runs, made up; every step is long enough to be seen
    "relic-scan": 'echo "$@" >> $HOME/scans; sleep 0.4',
    "relic-extract": '[ "$1" = status ] && echo \'{"streams": {}}\' && exit; sleep 0.5; echo "1 part(s) cut in 0.1s · 1 chunks"',
    "relic5-push": 'sleep 0.5; [ -e $HOME/no-ssh ] && echo "cannot reach x@m6: ssh: connect to host m6 port 22: timed out" && exit 1; echo "stream text files=1 sent=1"',
    "relic5-fetch": 'echo "$1 $2" >> $HOME/fetched; [ "$1" = /gone ] && echo "relic5-fetch: $2: /gone holds no parts/$2" >&2 && exit 2; exit 0'}


def until(true, what, most=20.0):
    t0 = time.time()
    while not true():
        assert time.time() - t0 < most, what
        time.sleep(0.02)


class Machine:
    running = []

    def __init__(self, home, name, url, token):
        self.home, self.conf, tools = home, home / ".config/relic5", home / ".local/bin"
        self.conf.mkdir(parents=True), tools.mkdir(parents=True)
        for f, text in (("machine", name), ("hub-url", url), ("hub-ssh", "local"), ("token", f"{url} {token}" if token else "")):
            (self.conf / f).write_text(text + "\n")
        for f, text in TOOLS.items():
            (tools / f).write_text("#!/bin/sh\n" + text + "\n")
            (tools / f).chmod(0o755)
        self.env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "RELIC5_PUSH_BIN": str(tools / "relic5-push")}

    def run(self, *args):
        return subprocess.run([RUST, *args], env=self.env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)

    def rows(self, *args):
        """A sync as an app reads it -> (its exit code, its lines without the last one, that one)."""
        r = self.run("sync", *args, "--json")
        *rows, end = [json.loads(x) for x in r.stdout.splitlines()]
        assert end["machine"] is None and end["state"] == "end", r.stderr
        return r.returncode, rows, (end["ok"], end["failed"], end["away"])

    def link(self):
        out = open(self.home / "events", "a")
        p = subprocess.Popen([RUST, "link", "--json", "--stdin-alive"], env=self.env, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        Machine.running.append(p)
        return p

    def events(self):
        p = self.home / "events"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def scans(self):
        p = self.home / "scans"
        return len(p.read_text().splitlines()) if p.exists() else 0


@pytest.fixture
def fleet(root, tmp_path, monkeypatch):
    """-> machine(name, token): the homes of a fleet, and its hub. That one says that it indexes by itself, so an import ends after the push."""
    import uvicorn
    from relic5 import queuestate as Q
    from relic5.api import make_app
    from relic5.doors import Doors
    monkeypatch.setenv("RELIC5_LINKS_JSON", str(tmp_path / "links.json"))
    monkeypatch.setattr("relic5.status.hub_machine", lambda: "m6")
    Q.note(root, "index", loop=os.getpid())
    tokens, servers = {"m5": "tok-m5", "white": "tok-white", "m6-cli": "tok-m6"}, {}

    def hub(is_open):
        if is_open not in servers:
            servers[is_open] = s = uvicorn.Server(uvicorn.Config(make_app(root, tokens, Doors(tokens, enabled=is_open)), host="127.0.0.1", port=0, log_level="warning"))
            threading.Thread(target=s.run, daemon=True).start()
            until(lambda: s.started, "no hub")
        return servers[is_open].servers[0].sockets[0].getsockname()[1]
    yield lambda name, token, url="http://127.0.0.1:{}", is_open=False: Machine(tmp_path / f"{name}-{len(token)}", name, url.format(hub(is_open)), token)
    for p in Machine.running:
        p.kill(), p.wait()
    Machine.running.clear()
    for s in servers.values():
        s.should_exit = True


def test_a_machine_imports_when_the_hub_calls(fleet):
    m5, m6 = fleet("m5", "tok-m5"), fleet("m6", "tok-m6")
    link = m5.link()
    until(m5.events, "it says nothing")
    assert [e["event"] for e in m5.events()] == ["online"]
    second = m5.run("link")
    assert (second.returncode, second.stdout, second.stderr) == (75, "", "relic5 link: another one of this account runs already\n")
    assert m6.run("links").stdout.startswith("m5  here  never called  ")
    rc, rows, end = m6.rows("m5")
    assert rc == 0 and end == (1, 0, 0) and rows[0] == {"machine": "m5", "state": "called"}
    assert rows[-1]["state"] == "done" and rows[-1]["line"].startswith("imported in ") and {r["state"] for r in rows} <= {"called", "importing", "done"}
    until(lambda: m5.events()[-1]["event"] == "done", "no end")
    said = m5.events()
    assert [(e["event"], e.get("step")) for e in said] == [("online", None), ("call", None), ("step", "scan"), ("step", "extract"), ("step", "push"), ("done", "push")]
    assert len({e["call"] for e in said[1:]}) == 1 and all(e["hub"].startswith("http://127.0.0.1:") and e["at"].endswith("Z") for e in said)
    state = m5.home / ".local/state/relic5"
    assert "RELIC5·IMPORT" in (state / "link-import.log").read_text()
    assert [stat.S_IMODE(p.stat().st_mode) for p in (state, state / "link-import.log", state / "link.lock")] == [0o700, 0o600, 0o600]
    assert json.loads(m6.run("links", "--json").stdout)["links"][0]["call"]["state"] == "done" and " done 0 min ago: imported in " in m6.run("links").stdout

    (m5.home / "no-ssh").write_text("")
    rc, rows, end = m6.rows("m5")
    assert rc == 1 and end == (0, 1, 0) and rows[-1]["state"] == "failed"
    assert rows[-1]["line"] == "push failed (exit code 1): no ssh connection to the hub"   # in our words; those of ssh are on m5
    assert "ssh: connect to host m6 port 22: timed out" in (state / "link-import.log").read_text() and m5.events()[-1]["line"].endswith("ssh: connect to host m6 port 22: timed out")
    white = fleet("white", "tok-white")
    white.link()
    until(white.events, "it says nothing")
    r = m5.run("sync", "white")   # a machine's own token calls nobody
    assert r.returncode == 1 and "from the hub's own machine or from somebody signed in" in r.stderr and white.scans() == 0
    link.stdin.close()   # the app that started it is gone
    assert link.wait(3) == 0


def test_an_import_does_not_go_where_macos_would_ask(fleet):
    """#490: relic-scan stood still for 16 minutes, before a question on a screen that nobody looked at."""
    m5 = fleet("m5", "tok-m5")
    m5.env["RELIC_CHAIN_LOG"] = str(m5.home / "chain.log")
    for f in ("Documents", "Documents (old)", "Downloads", "code"):
        (m5.home / f).mkdir()
    for asks, scan, said in (("Desktop,Documents", f"run --exclude {m5.home}/Documents", "not read: ~/Documents, ~/Documents (old). macOS would first ask on the screen (docs/IMPORT.md)"),
                             ("", "run", None)):   # there is no Desktop; and a person said yes to all of them
        m5.env["RELIC5_GUARDED"] = asks
        r = m5.run("import")
        assert r.returncode == 0 and (m5.home / "scans").read_text().splitlines()[-1] == scan, r.stdout + r.stderr
        assert said in r.stdout if said else "not read" not in r.stdout
    assert (m5.home / "chain.log").read_text().count("not read: ~/Documents, ~/Documents (old)") == 1


def test_sync_brings_in_every_machine(fleet):
    m6, white = fleet("m6", "tok-m6"), fleet("white", "tok-white", url="http://2130706433:{}")   # for white the hub is another machine, and it pushes to itself
    white.link()
    until(white.events, "it says nothing")
    rc, rows, end = m6.rows("--all")   # the hub's own machine needs no call
    last = {r["machine"]: r for r in rows}
    assert (rc, end, m6.scans(), white.scans()) == (0, (2, 0, 0), 1, 1)
    assert last["m6"]["state"] == last["white"]["state"] == "done"
    assert last["white"]["line"].startswith("its import went to a store of its own. A line `white <that store>` in ~/.config/relic5/fetch-from")
    (m6.conf / "fetch-from").write_text("# from where\nwhite you@white\nold /srv/old/relic5\ngone /gone\n")
    rc, rows, end = m6.rows("white", "old")
    assert rc == 0 and end == (2, 0, 0) and ("old", "fetching") in {(r["machine"], r["state"]) for r in rows}
    assert sorted((m6.home / "fetched").read_text().splitlines()) == ["/srv/old/relic5 old", "you@white white"]
    rc, rows, end = m6.rows("gone", "nobody")
    assert rc == 1 and end == (0, 1, 1) and [(r["machine"], r["state"]) for r in rows] == [("nobody", "away"), ("gone", "fetching"), ("gone", "failed")]
    assert rows[-1]["line"] == "relic5-fetch: gone: /gone holds no parts/gone"
    assert m6.rows("nobody")[0] == 1   # away is a failure when it was named
    n = m6.scans()
    rc, rows, end = m6.rows("--all", "--no-wait")
    assert rc == 0 and end == (2, 0, 2) and {r["machine"]: r["state"] for r in rows} == {"m6": "called", "white": "called", "old": "away", "gone": "away"}
    until(lambda: m6.scans() == n + 1, "its own import did not begin")
    for bad in ([], ["--all", "m5"], ["m5", "--now"], ["../m5"]):
        r = m6.run("sync", *bad)
        assert r.returncode == 2 and r.stderr.startswith("usage: relic5 sync ")
    r = m6.run("sync", "m6")   # drawn on this terminal, as by hand
    assert r.returncode == 0 and "RELIC5·IMPORT" in r.stdout
    (m6.conf / "machine").unlink()   # a hub without a name of its own has no history to bring in
    assert {r["machine"] for r in m6.rows("--all", "--no-wait")[1]} == {"white", "old", "gone"}


def test_a_caller_without_a_token(fleet):
    """Behind an open door the hub asks whose page a call comes from; this one says that it is the hub's own."""
    m5 = fleet("m5", "tok-m5", is_open=True)
    m5.link()
    until(m5.events, "it says nothing")
    assert fleet("m6", "", is_open=True).rows("m5")[0] == 0 and m5.scans() == 1


@pytest.mark.parametrize("sig, rc", [(signal.SIGTERM, 0), (signal.SIGINT, 130)])
def test_link_ends_and_its_import_does_not(fleet, sig, rc):
    m5 = fleet("m5", "tok-m5")
    link = m5.link()
    until(m5.events, "it says nothing")
    fleet("m6", "tok-m6").run("sync", "m5", "--no-wait")
    until(lambda: m5.events()[-1].get("step") == "extract", "no import")
    os.killpg(link.pid, sig)   # as Ctrl-C does in a terminal: to all that was started there
    assert link.wait(3) == rc
    until(lambda: "RELIC5·IMPORT" in (m5.home / ".local/state/relic5/link-import.log").read_text(), "its import ended with it")


def ask(tmp_path, *answers, enough):
    """A hub that says what it likes, the last answer again and again, until `enough` of what it was asked -> (the machine, that)."""
    asked, left = [], list(answers)

    class H(BaseHTTPRequestHandler):
        def do_GET(self):   # its status: it indexes by itself, so an import ends after the push
            self.answer(200, {"queue": {"auto": True}})

        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))) | {"path": self.path, "t": time.monotonic()})
            self.answer(*(left.pop(0) if len(left) > 1 else left[0]))

        def answer(self, code, body):
            b = json.dumps(body).encode()
            self.send_response(code)
            if code == 302:
                self.send_header("Location", body)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    m = Machine(tmp_path / f"m{len(os.listdir(tmp_path))}", "m5", f"http://127.0.0.1:{srv.server_address[1]}", "tok")
    link = m.link()
    until(lambda: enough(asked), "it asks too little")
    if len(asked) == 1:
        time.sleep(1.3)   # and it does not ask again at once
    link.terminate()
    assert link.wait(3) == 0
    srv.shutdown()
    return m, asked


def test_what_a_machine_does_not_do_for_a_hub(tmp_path):
    nothing = (200, {"call": None, "wait": 25})
    m, asked = ask(tmp_path, (200, {"call": {"id": "x1", "do": "import; rm -rf /", "by": "m6"}}), nothing, enough=lambda q: len(q) > 2)
    assert asked[1]["now"] == {"call": "x1", "state": "failed", "line": "this app does not know what to do with that call"} and "now" not in asked[2]
    assert [e["event"] for e in m.events()] == ["online", "failed"] and m.scans() == 0
    assert asked[0]["wait"] == 0 and asked[1]["wait"] == 25 and asked[0]["sends"] == "hub" and asked[0]["app"] and asked[0]["os"]
    assert asked[2]["t"] - asked[1]["t"] > 0.9   # answered at once, and still a second apart

    m, asked = ask(tmp_path, (200, {"call": {"id": "x1", "do": "import", "by": "m6", "at": "2026-12-25T15:00:00Z", "path": "/etc"}}), nothing, enough=lambda q: len(q) > 2)
    assert asked[1]["now"]["state"] == "failed" and [e["event"] for e in m.events()] == ["online", "failed"] and m.scans() == 0   # one word, and nothing beside it

    call = (200, {"call": {"id": "x2", "do": "import", "by": "m6", "at": "2026-12-25T15:00:00Z"}})   # the same one for ever
    m, asked = ask(tmp_path, call, enough=lambda q: [x["now"]["state"] for x in q if "now" in x].count("done") > 1)
    assert m.scans() == 1   # done once, and its end is said again

    m, asked = ask(tmp_path, (502, "x"), nothing, enough=lambda q: len(q) > 1)
    assert [e["event"] for e in m.events()] == ["offline", "online"] and asked[1]["t"] - asked[0]["t"] > 1.5

    for code, body, event, line in ((404, {"detail": "Not Found"}, "old-hub", "this hub does not know `link` yet"), (403, {"error": "only m5 itself"}, "refused", "only m5 itself"),
                                    (302, "http://127.0.0.1:9/api/link", "refused", "the hub answers 302"), (502, "x", "offline", "the hub answers 502")):
        m, asked = ask(tmp_path, (code, body), enough=len)
        assert [(e["event"], e["line"]) for e in m.events()] == [(event, line)] and len(asked) == 1 and asked[0]["path"] == "/api/link"


def test_the_list_draws_nothing_that_a_hub_says(tmp_path):
    bad = "\x1b[2Jdone\x07\r\nand more"
    said = json.dumps({"links": [{"machine": bad, "online": False, "last_seen": bad, "app": bad, "os": bad, "sends": bad,
                                  "call": dict.fromkeys(("state", "at", "ended_at", "step", "line"), bad)}]}).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    out = Machine(tmp_path / "m", "m6", f"http://127.0.0.1:{srv.server_address[1]}", "tok").run("links")
    srv.shutdown()
    assert out.returncode == 0 and out.stdout.count("\n") == 1 and "done and more" in out.stdout and not set(out.stdout) & set("\x1b\x07\r"), out
