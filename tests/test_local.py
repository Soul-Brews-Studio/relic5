"""Embedded mode (local.py, issue #311): the same answers as the hub, with no hub, never writing, beside a writer."""
import io, json, os, stat, subprocess, sys, threading

import duckdb
import pytest
from fastapi.testclient import TestClient

from conftest import COLS, row, write_parquet
from relic5 import fts, hubssh, local, shim
from relic5.api import make_app
from relic5.doors import Doors
from relic5.parts import Parts

H = {"Authorization": "Bearer tok-m5"}
DEAD = "http://127.0.0.1:9"   # nothing listens on the discard port
HUB = "http://hub-box.example.ts.net:8795"   # on another machine: a name that none of ours has (the tests run on m6 too)


@pytest.fixture
def built(root, monkeypatch):
    """The conftest store with its manifests and BM25 index published, as `relic5 index` leaves it."""
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    return root


@pytest.fixture
def hub(built):
    tokens = {"m5": "tok-m5"}
    return TestClient(make_app(built, tokens, Doors(tokens, enabled=False)))


def strip(v):
    """What only the hub adds: its trace record, and who called (the door)."""
    if isinstance(v, dict):
        return {k: strip(x) for k, x in v.items() if k not in ("trace", "you")}
    if isinstance(v, list):
        return [strip(x) for x in v]
    return v


QUERIES = [
    ("/api/search", [("q", "hub")]),
    ("/api/search", [("q", "hub"), ("limit", "2")]),
    ("/api/search", [("q", "ภาษาไทย")]),
    ("/api/search", [("q", "rg"), ("with", "tools")]),
    ("/api/search", [("q", "hub"), ("sort", "newest"), ("since", "2026-10-01")]),
    ("/api/search", [("q", "x"), ("typo", "1")]),                       # a usage error: 400 both ways
    ("/api/search", [("q", "")]),
    ("/api/show", [("id", "f" * 32), ("before", "1"), ("after", "1")]),
    ("/api/show", [("id", "0" * 32)]),                                  # not found: 404 both ways
    ("/api/sessions", [("limit", "10")]),
    ("/api/sessions", [("by_repo", "1")]),
    ("/api/session", [("id", "s1-a")]),
    ("/api/session", [("id", "zzzz")]),
    ("/api/conversation", [("id", "s1-aaaa")]),
    ("/api/conversation", [("id", "s1-aaaa"), ("tools", "1"), ("limit", "2")]),
    ("/api/recap", [("id", "s1-aaaa")]),
    ("/api/handoff", [("id", "s1-aaaa")]),
    ("/api/export", [("id", "s1-aaaa")]),
    ("/api/conversation", [("id", "s1-aaaa"), ("tools", "1"), ("thinking", "1")]),
    ("/api/tail", [("n", "3")]),
    ("/api/readings", []),
    ("/api/searched", [("q", "hub")]),
    ("/api/chain", [("id", "s1-aaaa")]),
    ("/api/arc", [("words", "hub")]),
]


@pytest.mark.parametrize("path,params", QUERIES)
def test_same_answer_as_the_hub(hub, built, path, params):
    want = hub.get(path, params=params, headers=H)
    status, body = local.Reader(built).get(path, params)
    assert status == want.status_code, (path, params, body)
    assert strip(body) == strip(want.json())


def test_status_same_as_the_hub_but_the_door(hub, built):
    want = hub.get("/api/status", headers=H).json()
    status, body = local.Reader(built).get("/api/status", [])
    assert status == 200 and body["you"] == "local"
    drop = lambda d: {k: v for k, v in d.items() if k not in ("you", "now", "generated_at", "uptime_s")}
    assert drop(body).keys() == drop(want).keys()
    assert body["months"] == want["months"] and body.get("machines") == want.get("machines")


def test_writes_refused_and_semantic_is_keyword(built):
    rd = local.Reader(built)
    for name, args in (("relic_tag", {"target": "x", "add": ["a"]}), ("relic_found", {"parent": "p", "goal": "g", "found": "f"}),
                       ("relic_saved", {"action": "add", "query": "hub"}), ("relic_hub_memory", {"set": "8GB"}),
                       ("relic_artifact_put", {"title": "t", "text": "x"}), ("relic_rule_event", {"rule": "net/x", "text": "t"})):
        ok, r = rd.tool(name, args)
        assert not ok and r[0] == "unavailable" and "relic5 serve --root" in r[1], name
    ok, r = rd.tool("relic_search", {"query": "hub", "semantic": True, "vector": [0.6, 0.8]})
    assert ok and r["hits"] and "keyword hits" in r["note"]
    assert rd.tool("relic_saved", {})[0]   # listing is a read


def test_unknown_route_says_it_needs_the_hub(built):
    status, body = local.Reader(built).get("/api/map", [])
    assert status == 501 and "relic5 serve" in body["error"]


def test_reader_closes_when_idle(built):
    rd = local.Reader(built)
    rd.tool("relic_search", {"query": "hub"})
    assert rd.open and not rd.close_idle(3600)
    assert rd.close_idle(0) and not rd.open
    assert rd.tool("relic_search", {"query": "hub"})[0] and rd.open   # opens again on the next call
    import time
    rd._last = time.monotonic() - 999
    rd.tool("relic_search", {"query": "hub"})   # a call longer than the idle window is not idle: closes only after IDLE_S more
    assert not rd.close_idle(60)


def cli(*a, env):
    return subprocess.run([sys.executable, "-m", "relic5.cli", *a], capture_output=True, text=True,
                          env=dict(os.environ, RELIC5_URL=DEAD, RELIC5_TOKEN_FILE="/nonexistent/token", **env))


def test_cli_with_no_hub_running(hub, built):
    """No server listens: search falls back to the store (hits identical to the hub's), status says why, errors keep
    the hub's text and exit code."""
    want = strip(hub.get("/api/search", params={"q": "hub"}, headers=H).json())
    r = cli("search", "hub", "--json", env={"RELIC5_ROOT": built})
    assert r.returncode == 0, r.stderr
    assert strip(json.loads(r.stdout)) == want
    r = cli("search", "hub", "--json", "--local", "--root", built, env={})
    assert r.returncode == 0 and strip(json.loads(r.stdout)) == want
    st = json.loads(cli("status", "--root", built, env={}).stdout)
    assert st["mode"]["used"] == "local" and "hub unreachable" in st["mode"]["why"] and st["mode"]["root"] == built
    st = json.loads(cli("status", env={"RELIC5_ROOT": built, "RELIC5_LOCAL": "1"}).stdout)
    assert st["mode"] == {"used": "local", "why": "RELIC5_LOCAL=1", "root": built, "engine": "py"}
    bad = cli("show", "0" * 32, env={"RELIC5_ROOT": built})
    note, err = bad.stderr.split("\n", 1)   # #386: first the line that says the store answered, then the error
    assert note.startswith(f"relic5: answered from this machine's store {built}, newest row ") and "hub unreachable" in note
    assert bad.returncode == 2 and err.startswith('relic5: 404 {"error":')


def test_core_local_call(built):
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "local-call", "/api/search", json.dumps([["q", "hub"], ["limit", "2"]])],
                       capture_output=True, text=True, env=dict(os.environ, RELIC5_ROOT=built))
    assert r.returncode == 0 and len(json.loads(r.stdout)["hits"]) == 2
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "local-call", "/api/search", json.dumps([["q", ""]])],
                       capture_output=True, text=True, env=dict(os.environ, RELIC5_ROOT=built))
    assert r.returncode == 2 and r.stderr.startswith('relic5: 400 {"error":')


def test_never_writes(built, tmp_path):
    """Every read answered from a store nobody may write to (and no file appears in it)."""
    def files():
        return sorted(os.path.join(d, f) for d, _, fs in os.walk(built) for f in fs)
    before = files()
    modes = {}
    for d, ds, fs in os.walk(built):
        for x in ds + fs:
            p = os.path.join(d, x)
            modes[p] = os.stat(p).st_mode
    for p in sorted(modes, key=len, reverse=True):
        os.chmod(p, modes[p] & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    os.chmod(built, os.stat(built).st_mode & ~stat.S_IWUSR)
    try:
        rd = local.Reader(built)
        for path, params in QUERIES + [("/api/status", [])]:
            status, body = rd.get(path, params)
            assert status != 500, (path, body)
        assert files() == before
    finally:
        os.chmod(built, os.stat(built).st_mode | stat.S_IWUSR)
        for p, m in modes.items():
            os.chmod(p, m)


def test_reader_beside_a_writer(built):
    """An index rebuilding (new parts, a new generation, current.json swapped) while a reader searches: every read
    answers, and the reader sees the new line once it is published."""
    stop, errors, done = threading.Event(), [], []

    def read():
        rd = local.Reader(built)
        while not stop.is_set():
            st, body = rd.get("/api/search", [("q", "hub")])
            if st != 200 or not body["hits"]:
                errors.append((st, body))
            rd.close()   # every call opens the store again: sees whichever generation is current
            done.append(1)

    t = threading.Thread(target=read)
    t.start()
    try:
        con = duckdb.connect()
        for i in range(3):
            write_parquet(os.path.join(built, "parts/m5/text/2026-10.parquet"), COLS,
                          [row("hub shared by two machines", "2026-10-23T09:00:00.000Z")] +
                          [row(f"writer line {j} zebra{j}", f"2026-10-23T13:0{j}:00.000Z") for j in range(i + 1)])
            Parts(built).index(con, log=lambda s: None)
            fts.build(built, con, log=lambda s: None)
    finally:
        stop.set()
        t.join(60)
    assert not errors and done
    st, body = local.Reader(built).get("/api/search", [("q", "zebra2")])
    assert st == 200 and body["hits"]


def test_mcp_shim_answers_embedded_when_the_hub_is_down(hub, built, monkeypatch):
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "hub"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "relic_tag", "arguments": {"target": "x", "add": ["a"]}}}]
    want = hub.post("/mcp", json=msgs[0], headers=H).json()
    out = io.StringIO()
    shim.serve(DEAD, io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)), out, reader=local.Reader(built))
    got = [json.loads(x) for x in out.getvalue().splitlines()]
    says = f"answered from this machine's store {built}, newest row {local.newest(built)} ({local.age(local.newest(built))}): "
    hits, asked = strip(json.loads(got[0]["result"]["content"][0]["text"])), strip(json.loads(want["result"]["content"][0]["text"]))
    assert next(iter(hits)) == "note" and hits.pop("note") == says + f"hub unreachable ({DEAD})"
    assert asked.pop("note") is None and hits == asked
    assert len(got[1]["result"]["tools"]) == len(hub.post("/mcp", json=msgs[1], headers=H).json()["result"]["tools"])
    first, second = got[2]["result"]["content"]
    assert got[2]["result"]["isError"] and first["text"] == says + f"hub unreachable ({DEAD})" and "relic5 serve" in second["text"]
    monkeypatch.setenv("RELIC5_LOCAL", "1")   # forced: the hub is never tried
    monkeypatch.setattr(shim, "forward", lambda *a: pytest.fail("forwarded in forced embedded mode"))
    out = io.StringIO()
    shim.serve("http://hub", io.StringIO(json.dumps(msgs[0]) + "\n"), out, reader=local.Reader(built))
    forced = json.loads(json.loads(out.getvalue())["result"]["content"][0]["text"])
    assert forced["hits"] and forced["note"] == says + "RELIC5_LOCAL=1"


def test_worker_child_matches_and_ends_when_idle(hub, built, monkeypatch):
    """relic5 mcp's default: the reader in a child process, the same answers, the child gone after the idle close."""
    monkeypatch.setenv("RELIC5_ROOT", built)
    w = local.Worker(built)
    try:
        ok, r = w.tool("relic_search", {"query": "hub"})
        want = hub.get("/api/search", params={"q": "hub"}, headers=H).json()
        assert ok and strip(r) == strip(want)
        ok, r = w.tool("relic_tag", {"target": "x", "add": ["a"]})
        assert not ok and r[0] == "unavailable"
        pid = w._p.pid
        assert w.open and w.close_idle(0) and not w.open
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        assert w.tool("relic_show", {"id": "f" * 32})[0]   # started again on the next call
    finally:
        w.close()


def test_store_first_by_default(built, tmp_path, monkeypatch):
    """The CLI's default (#311): a store is here, so it is read and the hub is never asked; --hub / RELIC5_HUB=1 / an
    explicit RELIC5_URL / no store send it to the hub; status asks the hub first."""
    from relic5 import cli as rcli
    for k in ("RELIC5_URL", "RELIC5_LOCAL", "RELIC5_HUB"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RELIC5_ROOT", built)
    monkeypatch.setattr(rcli.urllib.request, "urlopen", lambda *a, **k: pytest.fail("asked the hub"))
    r = rcli.call("/api/search", {"q": "hub"})
    assert r["hits"] and rcli.MODE == {"used": "local", "why": local.DEFAULT_WHY, "root": built}
    assert local.local_first("/api/search") and not local.local_first("/api/status")
    monkeypatch.setenv("RELIC5_HUB", "1")
    assert not local.local_first("/api/search")
    monkeypatch.delenv("RELIC5_HUB")
    monkeypatch.setenv("RELIC5_URL", DEAD)
    assert not local.local_first("/api/search")
    monkeypatch.delenv("RELIC5_URL")
    monkeypatch.setenv("RELIC5_ROOT", str(tmp_path / "empty"))   # no store here
    assert not local.local_first("/api/search")


def test_forced_local_with_no_store_is_an_error(tmp_path):
    """#318: --local with a root that is not a store says so (exit 1), never `0 hits`; the MCP reader the same."""
    r = cli("search", "hub", "--local", "--root", str(tmp_path / "nope"), env={})
    assert r.returncode == 1 and r.stderr.startswith("relic5: no store at ") and not r.stdout
    ok, err = local.Reader(str(tmp_path / "nope")).tool("relic_search", {"query": "hub"})
    assert not ok and err[0] == "failed" and "no store at" in err[1]


def test_readings_kind_sessions_over_http(hub, built):
    """#315: GET /api/readings?kind=sessions lists one reading per session, as relic_readings does; a bad kind is a 400."""
    os.makedirs(os.path.join(built, "readings", "sessions"), exist_ok=True)
    with open(os.path.join(built, "readings", "sessions", "m5.jsonl"), "w") as f:
        f.write(json.dumps({"sid": "s1-aaaa", "model": "zai:glm-5.3", "at": "2026-10-23T05:00:00Z", "events": 4,
                            "answer": {"type": "ops", "focus": "SESSION reading", "work": ["recap"]}}) + "\n")
    r = hub.get("/api/readings", params={"kind": "sessions"}, headers=H).json()
    assert r["kind"] == "sessions" and r["rows"][0]["focus"] == "SESSION reading"
    st, body = local.Reader(built).get("/api/readings", [("kind", "sessions")])
    assert st == 200 and strip(body) == strip(r)
    assert hub.get("/api/readings", params={"kind": "bogus"}, headers=H).status_code == 400


def test_hub_elsewhere_rule(tmp_path, monkeypatch):
    """#386: the hub-url file names another machine. Not without the file, not loopback, not this machine's own name,
    not when RELIC5_URL overrules the file."""
    f = tmp_path / "hub-url"
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(f))
    monkeypatch.setenv("RELIC5_MACHINE", "m5")
    monkeypatch.delenv("RELIC5_URL", raising=False)
    assert not local.hub_elsewhere()   # no file
    for line, want in [(HUB, True), ("https://Hub-Box.example.ts.net:8796/", True), ("hub-box:8795", True),
                       ("http://127.0.0.1:8795", False), ("http://localhost:8795", False), ("http://[::1]:8795", False),
                       ("http://m5.example.ts.net:8795", False), ("http://M5:8795", False), ("", False),
                       (f"http://{os.uname().nodename}:8795", False)]:
        f.write_text(line + "\n")
        assert local.hub_elsewhere() is want, line
    # a hub on this machine, in an account of its own (#500): the address is this machine's, only hub-ssh says whose store it is
    for line in ("http://127.0.0.1:8795", "https://m5.example.ts.net:8796"):
        f.write_text(line + "\n")
        for target, want in [("local", False), (f"{hubssh.account()}@m5.example.ts.net", False), ("m5", False), ("", False),
                             (f"not-{hubssh.account()}@m5.example.ts.net", True), ("me@hub-box.example.ts.net", True), ("a-name-in-ssh-config", True)]:
            monkeypatch.setenv("RELIC5_HUB_SSH", target)
            assert local.hub_elsewhere() is want, (line, target)
            assert local.sent_away() == (target if want else "")
    f.write_text("\n")
    assert not local.hub_elsewhere()   # no hub at all: a store here answers
    f.write_text(HUB + "\n")
    monkeypatch.setenv("RELIC5_URL", HUB)
    assert not local.hub_elsewhere()


@pytest.fixture
def elsewhere(built, tmp_path, monkeypatch):
    """A store here, and a hub-url file that names a hub on another machine (m5 after the hub moved to m6)."""
    from relic5 import cli as rcli
    for k in ("RELIC5_URL", "RELIC5_LOCAL", "RELIC5_HUB"):
        monkeypatch.delenv(k, raising=False)
    f = tmp_path / "hub-url"
    f.write_text(HUB + "\n")
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(f))
    monkeypatch.setenv("RELIC5_MACHINE", "m5")
    monkeypatch.setenv("RELIC5_ROOT", built)
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setattr(rcli, "URL", HUB)
    return rcli


class _Answer:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, *a): return json.dumps(self.body).encode()


def test_hub_first_when_the_hub_is_elsewhere(elsewhere, built, monkeypatch, capsys):
    """#386: the read goes to the hub and the store is not opened; --local still reads the store."""
    rcli = elsewhere
    asked = []
    monkeypatch.setattr(local, "hub_connects", lambda url, timeout=None: None)
    monkeypatch.setattr(rcli.urllib.request, "urlopen", lambda req, **k: asked.append(req.full_url) or _Answer({"hits": ["hub"]}))
    monkeypatch.setattr(local.Reader, "get", lambda *a, **k: pytest.fail("read the store"))
    assert not local.local_first("/api/search")
    assert rcli.call("/api/search", {"q": "hub"}) == {"hits": ["hub"]}
    assert asked == [HUB + "/api/search?q=hub"]
    assert rcli.MODE == {"used": "hub", "why": "the default hub answered", "url": HUB}
    assert capsys.readouterr().err == ""
    monkeypatch.undo()


def test_the_store_answers_and_says_so_when_that_hub_is_down(elsewhere, built, monkeypatch, capsys):
    """No connection in CONNECT_S: the store answers at once (no request is sent), and stderr names the store, its
    newest row and the reason."""
    rcli = elsewhere
    monkeypatch.setattr(local, "hub_connects", lambda url, timeout=None: "timed out")
    monkeypatch.setattr(rcli.urllib.request, "urlopen", lambda *a, **k: pytest.fail("asked the hub"))
    r = rcli.call("/api/search", {"q": "hub"})
    assert r["hits"] and rcli.MODE["used"] == "local"
    err = capsys.readouterr().err
    assert err.startswith(f"relic5: answered from this machine's store {built}, newest row 2026-")
    assert err.rstrip().endswith(f": hub unreachable ({HUB})") and err.count("\n") == 1


def test_the_mcp_helper_follows_a_hub_that_moved(elsewhere, built, tmp_path, monkeypatch):
    """#484: the hub-url file is read for every call. While the hub is away an old store answers and says that it is old; the hub's new address,
    written while the session runs, is asked at once, also within the time in which the old one would not be."""
    import urllib.error
    ask = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "hub"}}})
    new, asked, knocked = "http://new-box.example.ts.net:8795", [], []

    def forward(url, msg):
        asked.append(url)
        if url == new:
            return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": '{"hits": ["new hub"]}'}]}}
        raise urllib.error.HTTPError(url, 502, "Bad Gateway", None, io.BytesIO(b""))   # tailscale's answer while the hub is down
    monkeypatch.setattr(shim, "forward", forward)
    monkeypatch.setattr(local, "hub_connects", lambda url, timeout=None: knocked.append(url) or ("timed out" if len(knocked) == 1 else None))
    monkeypatch.setattr(shim, "STICKY_S", 0.0)
    f, seen = tmp_path / "hub-url", []

    def session():
        yield ask                                  # switched off: nothing is sent, nobody waits a minute
        yield ask                                  # up again, but only the proxy answers
        monkeypatch.setattr(shim, "STICKY_S", 3600.0)
        yield ask
        yield ask                                  # not asked again for a while
        f.write_text(new + "\n")
        yield ask                                  # it moved
        f.write_text("")
        yield ask                                  # no hub is set any more
        f.write_text(new + "\n")
        yield ask
    out = io.StringIO()
    shim.serve(None, session(), out, reader=local.Reader(built))
    for line in out.getvalue().splitlines():
        seen.append(json.loads(json.loads(line)["result"]["content"][0]["text"]))
    says = f"answered from this machine's store {built}, newest row {local.newest(built)} ({local.age(local.newest(built))}): "
    away, proxy = says + f"hub unreachable ({HUB})", says + "hub answered 502 (not relic5)"
    assert [r.get("note") for r in seen] == [away, proxy, proxy, proxy, None, says + "no hub is set", None]
    assert all(r["hits"] for r in seen) and [r["hits"] == ["new hub"] for r in seen] == [False] * 4 + [True, False, True]
    assert asked == [HUB, HUB, new, new] and knocked == [HUB, HUB, HUB, new, new]


def test_a_refusal_is_per_request_and_names_the_token_line(elsewhere, built, monkeypatch, capsys):
    """The m6 hub answered 401 on /api/status and 200 on /api/search for m5 (2026-12-22): the status refusal must not
    send the search to the old store. The refused request is answered by the store, with the fix on stderr."""
    import io, urllib.error
    rcli = elsewhere

    def urlopen(req, **k):
        if "/api/status" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", None, io.BytesIO(b'{"detail":"bad token"}'))
        return _Answer({"hits": ["hub"]})
    monkeypatch.setattr(local, "hub_connects", lambda url, timeout=None: None)
    monkeypatch.setattr(rcli.urllib.request, "urlopen", urlopen)
    st = rcli.call("/api/status", {})
    assert rcli.MODE["used"] == "local" and "layout" in st
    err = capsys.readouterr().err
    assert "the hub refused this machine (401)" in err and f"`{HUB} <token>`" in err
    assert os.environ["RELIC5_TOKEN_FILE"] in err
    assert rcli.call("/api/search", {"q": "hub"}) == {"hits": ["hub"]} and rcli.MODE["used"] == "hub"
    assert capsys.readouterr().err == ""
    # a refused read falls back too, and says the same
    monkeypatch.setattr(rcli.urllib.request, "urlopen", lambda req, **k: (_ for _ in ()).throw(
        urllib.error.HTTPError(req.full_url, 403, "Forbidden", None, io.BytesIO(b'{"error":"not allowed"}'))))
    assert rcli.call("/api/search", {"q": "hub"})["hits"] and "refused this machine (403)" in capsys.readouterr().err
    # asked for by name (--hub): the refusal is the answer, the store stays shut
    monkeypatch.setenv("RELIC5_HUB", "1")
    with pytest.raises(urllib.error.HTTPError):
        rcli.call("/api/search", {"q": "hub"})


def test_every_local_answer_says_so_on_stderr(built, monkeypatch, capsys):
    """Also on the hub itself (the default, no hub-url file): one line, the store and its newest row; stdout untouched."""
    from relic5 import cli as rcli
    for k in ("RELIC5_URL", "RELIC5_LOCAL", "RELIC5_HUB"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RELIC5_ROOT", built)
    rcli.call("/api/search", {"q": "hub"})
    out = capsys.readouterr()
    assert out.out == "" and out.err == f"relic5: answered from this machine's store {built}, newest row " \
        f"{local.newest()} ({local.age(local.newest())}): {local.DEFAULT_WHY}\n"
    assert local.newest(machine="no-such-machine") is None and local.newest(str(built) + "-none") is None
    assert local.age("2026-12-18T00:00:00Z", 1797552000 + 4 * 86400 + 5) == "4 d old"
