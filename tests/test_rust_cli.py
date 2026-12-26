"""The Rust CLI (cli/, binary relic5) prints what the Python CLI prints: the same stdout, stderr and exit code for every
command it owns, against one test hub. Hub-side commands are handed to the Python core and must match too.
Skipped when the Rust binary is not built (cargo build --release in cli/)."""
import json, os, re, socket, subprocess, sys, threading, time

import pytest

from conftest import COLS, row, write_parquet

# RELIC5_RUST_BIN: another build to compare (a debug build, a shared CARGO_TARGET_DIR)
RUST = os.environ.get("RELIC5_RUST_BIN") or os.path.join(os.path.dirname(__file__), "..", "cli", "target", "release", "relic5")
pytestmark = pytest.mark.skipif(not os.path.exists(RUST), reason="Rust CLI not built (cd cli && cargo build --release)")


@pytest.fixture
def hub(root, tmp_path):
    import uvicorn
    from relic5.api import make_app
    from relic5.doors import Doors
    tokens = {"m5": "tok-m5"}
    app = make_app(root, tokens, Doors(tokens, enabled=False))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    tok = tmp_path / "token"
    tok.write_text(f"http://127.0.0.1:{port} tok-m5\n")   # a token is sent only to its own origin (#324)
    # RELIC5_CORE: the Rust CLI hands hub-side commands to this same Python CLI
    core = tmp_path / "relic5-core"
    core.write_text(f"#!/bin/sh\nexec {sys.executable} -m relic5.cli \"$@\"\n")
    core.chmod(0o755)
    env = os.environ | {"RELIC5_URL": f"http://127.0.0.1:{port}", "RELIC5_TOKEN_FILE": str(tok), "RELIC5_CORE": str(core),
                        "RELIC5_ROOT": root}
    yield env
    srv.should_exit = True


TRACE = re.compile(r'("(?:id|root|parent)": )"[0-9a-f]{10}"')


def both(env, *args):
    py = subprocess.run([sys.executable, "-m", "relic5.cli", *args], env=env, capture_output=True, text=True, timeout=60)
    rs = subprocess.run([RUST, *args], env=env, capture_output=True, text=True, timeout=60)
    # each request gets its own trace id from the hub; everything else must be the same bytes
    norm = lambda s: TRACE.sub(r'\1"<trace>"', s)
    return (py.returncode, norm(py.stdout), py.stderr), (rs.returncode, norm(rs.stdout), rs.stderr)


CASES = [
    ["search", "hub"],
    ["search", "hub", "--limit", "1", "--json"],
    ["search", "ภาษาไทย"],
    ["search", "hub", "--with", "tools", "--since", "30d"],
    ["search", "hub", "--limit", "1", "--semantic", "--with", "raw"],      # by meaning: the core answers for both (#541)
    ["search", "hub", "--limit", "1", "--", "--semantic"],                 # a word
    ["search", "x", "--with", "raw"],          # 400 from the hub: exit 2, the same message
    ["recap", "s1-aaaa"],
    ["recap", "s1-aaaa", "--limit", "2", "--json"],
    ["conversation", "s1-aaaa"],
    ["conversation", "s1-aaaa", "--limit", "2", "--json"],
    ["conversation", "s1-aaaa", "--role", "user"],
    ["handoff", "s1-aaaa"],
    ["tail", "--n", "5"],
    ["tail", "--n", "3", "--full"],
    ["show", "0" * 32],                         # 404: exit 2
    ["show", "relic5://session/s1-aaaa#1"],     # a message by its place in the session (#353)
    ["show", "relic5://session/s1-aaaa#1", "--json"],
    ["show", "relic5://session/s1-aaaa#x"],     # a bad seq: 400, exit 2, the same message
    ["recap"],                                  # no id: unknown command, from the core
    ["nosuch"],
    ["log", "-n", "2"],                         # a hub-side command, through the core
    ["context", "--project", "/opt/Code/github.com/laris-co/neo-oracle/wt/x", "--days", "0"],   # #352
    ["context", "--project", "/opt/Code/github.com/laris-co/neo-oracle", "--days", "0", "--limit", "1", "--json"],
    ["context", "--project", "/nowhere", "--days", "0"],   # no sessions: nothing printed, exit 0
    ["context", "--days", "two"],               # usage: exit 2
]


@pytest.mark.parametrize("args", CASES, ids=lambda a: " ".join(a))
def test_same_as_python(hub, args):
    py, rs = both(hub, *args)
    assert rs == py


def test_pending_names_the_months_that_wait(hub, root):
    """#447: also while the hub does not warn of them, for its own loop takes them up. The other lines hold ages."""
    from relic5 import queuestate as Q
    Q.note(root, "index", loop=os.getpid(), since=Q.utc())
    py, rs = both(hub, "pending")
    assert py[0] == rs[0] == 0 and rs[1].splitlines()[0] == py[1].splitlines()[0]
    assert rs[1].splitlines()[0].endswith("; stale months: 2026-09, 2026-10")


def test_context_with_the_hub_down(hub):
    """#352: the hub down and no store: both print nothing on stdout and exit 0 (the reason, on stderr, is each client's own)."""
    env = hub | {"RELIC5_URL": "http://127.0.0.1:9", "RELIC5_ROOT": "/nonexistent", "RELIC5_CONTEXT_TIMEOUT": "2"}
    py, rs = both(env, "context", "--project", "/opt/Code/github.com/laris-co/neo-oracle")
    assert py[:2] == rs[:2] == (0, "") and "hub unreachable" in py[2] and "hub unreachable" in rs[2]


def test_what_to_do_without_the_hub(hub, tmp_path):
    """#519: word for word the same advice, and none to start a second hub when this one runs elsewhere."""
    f = tmp_path / "hub-url"
    dead = hub | {"RELIC5_URL": "http://127.0.0.1:9", "RELIC5_ROOT": str(tmp_path / "no-store"), "RELIC5_HUB_URL_FILE": str(f), "RELIC5_HUB_SSH": ""}
    f.write_text("https://new-hub.example:8796\n")
    for env, here in ((dead, True), (dead | {"RELIC5_HUB_SSH": "another-account@localhost"}, False),
                      (dead | {"RELIC5_HUB_SSH": "another-account@localhost", "RELIC5_HUB_URL_FILE": str(tmp_path / "none")}, False)):
        py, rs = both(env, "status")
        assert py[0] == rs[0] == 1 and py[2].splitlines()[1:] == rs[2].splitlines()[1:], env["RELIC5_HUB_SSH"]
        assert ("start the hub here" in rs[2]) == here and ("Do not start another one" in rs[2]) != here


def test_context_project_is_the_folders_repo(hub, tmp_path):
    """#352: --project '.', a subfolder or a worktree reaches the hub as the repo it is in, from both clients."""
    repo = tmp_path / "repo"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)
    g("init", "-q")
    g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    g("worktree", "add", "-q", str(repo / "wt" / "a"), "-b", "a")
    (repo / "src").mkdir()
    real = os.path.realpath(repo)
    for args, cwd in (([".", ], repo / "src"), ([str(repo / "src")], None), ([str(repo / "wt" / "a")], None),
                      (["github.com/laris-co/neo-oracle"], None)):
        run = lambda exe: subprocess.run([*exe, "context", "--project", *args, "--days", "0", "--json"], env=hub, cwd=cwd,
                                         capture_output=True, text=True, timeout=60)
        py, rs = run([sys.executable, "-m", "relic5.cli"]), run([RUST])
        want = "github.com/laris-co/neo-oracle" if args[0].startswith("github.com") else real
        assert json.loads(py.stdout)["project"] == json.loads(rs.stdout)["project"] == want, (args, py.stderr, rs.stderr)


def test_show_a_hit(hub):
    uid = json.loads(both(hub, "search", "hub", "--limit", "1", "--json")[0][1])["hits"][0]["uid"]
    for extra in ([], ["--json"], ["--before", "1", "--after", "0"]):
        py, rs = both(hub, "show", uid, *extra)
        assert rs == py


def test_version_is_pyprojects(hub):
    from relic5 import __version__
    out = subprocess.run([RUST, "--version"], capture_output=True, text=True).stdout
    assert out == f"relic5 {__version__}\n"


def test_embedded_mode_matches_python(hub):
    """RELIC5_LOCAL=1 (#311): the Rust CLI goes through the core's local-call, the Python CLI reads in-process; both print
    the same bytes and exit codes, the hub never asked."""
    env = hub | {"RELIC5_LOCAL": "1", "RELIC5_URL": "http://127.0.0.1:9"}
    for args in (["search", "hub"], ["search", "hub", "--json"], ["search", "hub", "--limit", "2"], ["show", "f" * 32],
                 ["show", "0" * 32], ["recap", "s1-aaaa"], ["conversation", "s1-aaaa"], ["search", ""]):
        py, rs = both(env, *args)
        assert py == rs, args
    py, rs = both(env, "status")   # its ages move between two runs: the same keys and the same mode
    p_, r_ = json.loads(py[1]), json.loads(rs[1])
    assert list(p_) == list(r_) and p_["mode"] == r_["mode"] == {"used": "local", "why": "RELIC5_LOCAL=1", "root": hub["RELIC5_ROOT"], "engine": "py"}
    # no token, no hub, but a store: both fall back on their own
    py, rs = both(hub | {"RELIC5_URL": "http://127.0.0.1:9", "RELIC5_TOKEN_FILE": "/nonexistent"}, "search", "hub")
    assert py == rs and py[0] == 0


RS = os.path.join(os.path.dirname(__file__), "..", "cli", "target", "native", "relic5")


@pytest.mark.skipif(not os.path.exists(RS), reason="the rs engine is not built (cargo build --profile native --features native)")
def test_native_engine_matches_the_core(hub, monkeypatch):
    """The rs build (just cli --engine rs) answers search in Rust (native.rs, #311); RELIC5_LOCAL_ENGINE=py asks the Python core. Same bytes, same
    exit codes, for plain queries, phrases, Thai, layers, windows, sort, paging and the filters it hands back to the core."""
    import duckdb
    from conftest import META_COLS, meta, write_parquet
    from relic5 import fts
    from relic5.parts import Parts
    root = hub["RELIC5_ROOT"]
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    # copies of the sessions, each with a repo of its own: both engines name the one that goes furthest (#470, query.py _meta)
    early = "2026-10-20T12:00:00.000Z"
    for m, x in {"aaa": meta("s1-aaaa", last=early, proj="-left-behind"), "mba": meta("s2-bbbb", proj="-went-on"),
                 "aaa-import": meta("s3-cccc", proj="-an-import"), "m5-kept-import": meta("s3-cccc", last=early, proj="-its-own")}.items():
        write_parquet(f"{root}/parts/{m}/meta/sessions.parquet", META_COLS, [x], types={"n_rows": "BIGINT", "months": "VARCHAR[]", **{k: "BIGINT" for k in META_COLS[11:]}})
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    env = hub | {"RELIC5_LOCAL": "1", "RELIC5_URL": "http://127.0.0.1:9", "RELIC5_NOW": "2026-10-23T14:00:00Z"}
    cases = [["hub"], ["hub", "--limit", "2"], ["hub", "shared"], ['"hub shared"'], ["ภาษาไทย"], ["rg", "--with", "tools"], ["rg", "--with", "self"],
             ["hub", "--with", "all"], ["hub", "--since", "2026-10-01"], ["hub", "--since", "30d"], ["hub", "--until", "2026-10-22"],
             ["hub", "--horizon", "7d"], ["hub", "--role", "user"], ["hub", "--session", "s1-"], ["chunk", "long"],
             ["nothingmatchesthis"], ["hub", "--repo", "relic5"], ["hub", "--since", "bogus"], ["hub", "--limit", "0"], ["done_now"]]
    assert subprocess.run([RS, "--version"], capture_output=True, text=True).stdout.endswith(" (engine rs)\n")
    native_answered, repo = 0, {}
    for c in cases:
        rs = subprocess.run([RS, "search", *c, "--json"], env=env, capture_output=True, text=True, timeout=120)
        py = subprocess.run([RS, "search", *c, "--json"], env=env | {"RELIC5_LOCAL_ENGINE": "py"}, capture_output=True, text=True, timeout=120)
        if (rs.returncode, rs.stdout, rs.stderr) != (py.returncode, py.stdout, py.stderr) and os.environ.get("RELIC5_DEBUG_DIR"):
            for n_, r_ in (("rs", rs), ("py", py)):
                open(os.path.join(os.environ["RELIC5_DEBUG_DIR"], n_ + ".out"), "w").write(f"{r_.returncode}\n{r_.stdout}\n{r_.stderr}")
        assert (rs.returncode, rs.stdout, rs.stderr) == (py.returncode, py.stdout, py.stderr), c
        pyc = subprocess.run([sys.executable, "-m", "relic5.cli", "search", *c, "--json"], env=env, capture_output=True, text=True, timeout=120)
        assert (rs.returncode, rs.stdout) == (pyc.returncode, pyc.stdout), c
        native_answered += rs.returncode == 0 and "--repo" not in c
        repo |= {h["session_uuid"]: h["repo_key"] for h in (json.loads(rs.stdout)["hits"] if rs.returncode == 0 else [])}
    assert native_answered >= 14
    assert repo == {"s1-aaaa": meta("s1-aaaa")["proj"], "s2-bbbb": "-went-on", "s3-cccc": "-its-own"}
    # the text view too
    rs = subprocess.run([RS, "search", "hub"], env=env, capture_output=True, text=True)
    py = subprocess.run([sys.executable, "-m", "relic5.cli", "search", "hub"], env=env, capture_output=True, text=True)
    assert rs.stdout == py.stdout and rs.returncode == 0


def test_engine_switch(hub, tmp_path):
    """`relic5 engine` (#311): a py build refuses rs with the install command; an rs build switches, kept in the file,
    RELIC5_LOCAL_ENGINE wins for one command, `default` goes back to the build's own."""
    env = dict(os.environ, RELIC5_ENGINE_FILE=str(tmp_path / "engine"))
    env.pop("RELIC5_LOCAL_ENGINE", None)
    r = subprocess.run([RUST, "engine"], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("engine py ") and "this build has: py\n" in r.stdout
    r = subprocess.run([RUST, "engine", "rs"], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and "just cli --engine rs" in r.stderr and not (tmp_path / "engine").exists()
    if not os.path.exists(RS):
        return
    run = lambda *a, **e: subprocess.run([RS, "engine", *a], env=env | e, capture_output=True, text=True).stdout
    assert run().startswith("engine rs   (this build's default)") and "this build has: rs, py" in run()
    assert run("py").startswith("engine py ") and (tmp_path / "engine").read_text() == "py\n"
    assert run().startswith("engine py ") and run(RELIC5_LOCAL_ENGINE="rs").startswith("engine rs   (RELIC5_LOCAL_ENGINE)")
    assert run("default").startswith("engine rs ") and not (tmp_path / "engine").exists()
    assert subprocess.run([RS, "engine", "go"], env=env, capture_output=True, text=True).returncode == 2
    status = lambda: json.loads(subprocess.run([RS, "status"], env=hub | {"RELIC5_ENGINE_FILE": env["RELIC5_ENGINE_FILE"]},
                                               capture_output=True, text=True).stdout)["mode"]
    assert status()["engine"] == "rs"
    run("py")
    assert status()["engine"] == "py"
    run("default")


def stub(code, body, ctype="text/plain"):
    """A server that answers every GET like white's Caddy stub after the move (or any proxy): not relic5."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", seen


def test_moved_hub_stub_and_tokens(hub, tmp_path):
    """#322/#326: a stub that is not relic5 falls back to the store when there is one, else says where the hub went.
    #323/#324: a bare token is not sent to another hub; with no token line the request goes out with none, and a 401
    says which line to add. Both CLIs, the same bytes."""
    srv, url, seen = stub(403, "relic5 (switched to m5): not allowed")
    try:
        bare = tmp_path / "bare"
        bare.write_text("tok-m5\n")
        env = hub | {"RELIC5_URL": url, "RELIC5_TOKEN_FILE": str(bare), "RELIC5_HUB_URL_FILE": str(tmp_path / "none")}
        py, rs = both(env, "search", "hub", "--hub")
        assert py == rs and py[0] == 0, py   # the store answered
        py, rs = both(env, "status")
        assert py[0] == rs[0] == 0 and json.loads(py[1])["mode"] == json.loads(rs[1])["mode"]   # its ages move: the mode
        assert json.loads(py[1])["mode"]["why"] == "hub answered 403 (not relic5): read the local store"
        py, rs = both(env | {"RELIC5_ROOT": str(tmp_path / "nostore")}, "search", "hub", "--hub")
        assert py == rs and py[0] == 1 and "the hub moved: export RELIC5_URL=http://m5:" in py[2], py
        assert set(seen) == {None}   # the bare token never left for the stub
    finally:
        srv.shutdown()
    # the real (test) hub wants a token, and the file has none for its origin: 401, with the line to add
    env = hub | {"RELIC5_TOKEN_FILE": str(bare), "RELIC5_HUB_URL_FILE": str(tmp_path / "none"), "RELIC5_ROOT": str(tmp_path / "nostore")}
    py, rs = both(env, "search", "hub")
    assert py == rs and py[0] == 1 and f"put the line `{hub['RELIC5_URL']}" in py[2], py


def test_no_hub_is_built_in(hub, tmp_path):
    """#466: with no RELIC5_URL and no hub-url file both CLIs say what to write, in the same words, exit 1; a store answers."""
    env = {k: v for k, v in hub.items() if k not in ("RELIC5_URL", "RELIC5_ROOT", "RELIC5_HUB_URL_FILE", "RELIC5_TOKEN_FILE")} | {"HOME": str(tmp_path / "home")}
    for args in (["search", "hub"], ["search", "hub", "--hub"], ["status"], ["show", "x"], ["tail"], ["arc", "x"]):
        py, rs = both(env, *args)
        assert py == rs and py[0] == 1 and py[1] == "" and py[2].startswith("relic5: no hub is set: ") and "/home/.config/relic5/hub-url" in py[2], (args, py, rs)
    py, rs = both(env, "context")
    assert py == rs and py[0] == 0 and py[1] == "" and py[2].startswith("relic5 context: no hub is set: "), py
    env["RELIC5_ROOT"] = hub["RELIC5_ROOT"]
    for args in (["search", "hub"], ["search", "hub", "--hub"], ["context", "--project", "github.com/x/y"]):
        py, rs = both(env, *args)
        assert py == rs and py[0] == 0 and "answered from this machine's store" in py[2], (args, py, rs)
    py, rs = both(env, "status")
    assert json.loads(py[1])["mode"]["why"] == json.loads(rs[1])["mode"]["why"] == "no hub is set"
    imp = subprocess.run([RUST, "import"], env=env | {"RELIC5_HUB_SSH": "local", "RELIC5_MACHINE": "box"}, capture_output=True, text=True)
    assert imp.returncode == 2 and imp.stdout == "" and imp.stderr.startswith("relic5 import: no hub is set: "), imp
    # a store, but no core that reads it: said once, and no hub is promised that is not there
    r = subprocess.run([RUST, "tail"], env=env | {"RELIC5_CORE": str(tmp_path / "none"), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert r.returncode == 1 and r.stderr.count("relic5-core is not installed here") == 1 and "asking the hub" not in r.stderr, r


def test_a_hub_in_an_account_of_its_own_on_this_machine(hub, tmp_path):
    """#500: its address is this machine's, and only hub-ssh says that the store is not ours. Then every read asks the hub, although an old
    store lies here; it answers, and says so, when the hub is away. Both CLIs, the same bytes."""
    old, url, me = tmp_path / "old", tmp_path / "hub-url", subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    write_parquet(str(old / "parts/box/text/2026-10.parquet"), COLS, [row("the hub as it was", "2026-10-01T09:00:00.000Z", sid="old-1111")])
    assert subprocess.run([sys.executable, "-m", "relic5.cli", "index", "--root", str(old)], env=hub, capture_output=True).returncode == 0
    url.write_text(hub["RELIC5_URL"] + "\n")
    env = {k: v for k, v in hub.items() if k != "RELIC5_URL"} | {"RELIC5_HUB_URL_FILE": str(url), "RELIC5_ROOT": str(old), "RELIC5_MACHINE": "box"}
    ids = lambda r: {h["session_uuid"] for h in json.loads(r[1])["hits"]}
    for target, ours in (("local", True), (f"{me}@box.example.ts.net", True), (f"not-{me}@box.example.ts.net", False)):
        py, rs = both(env | {"RELIC5_HUB_SSH": target}, "search", "hub", "--json")
        assert py == rs and py[0] == 0, (target, py, rs)
        assert (ids(py) == {"old-1111"}) is ours and ids(py), (target, py)
    url.write_text("http://127.0.0.1:9\n")
    py, rs = both(env | {"RELIC5_HUB_SSH": f"not-{me}@box.example.ts.net"}, "search", "hub", "--json")
    assert py == rs and ids(py) == {"old-1111"} and f"answered from this machine's store {old}, newest row 2026-10-01" in py[2], py


@pytest.mark.skipif(os.geteuid() == 0, reason="root may look into every account's store")
def test_an_import_stops_when_the_hub_here_has_left_this_account(hub, tmp_path):
    """#500: hub-ssh still says `local`, and the hub names a store of another account. A push would go into ours, which nobody reads."""
    closed = "/var/root" if sys.platform == "darwin" else "/root"   # nobody but root may look into it
    b, repo, said, target = tmp_path / "home/.local/bin", tmp_path / "repo/bin", tmp_path / "pushed", tmp_path / "hub-ssh"
    b.mkdir(parents=True), repo.mkdir(parents=True)
    for f, text in ((b / "relic-scan", ""), (b / "relic-extract", "echo '{}'"), (repo / "relic5-push", f"touch {said}"), (b / "relic5-push", f"touch {said}")):
        f.write_text(f"#!/bin/sh\n{text}\n")
        f.chmod(0o755)

    def imp(store, line):
        srv, url, _ = stub(200, json.dumps({"home": store, "hub_machine": "box", "rows": {}, "queue": {"auto": True}}), "application/json")
        target.write_text(line + "\n")
        said.unlink(missing_ok=True)
        env = {k: v for k, v in hub.items() if k != "RELIC5_ROOT"} | {
            "HOME": str(tmp_path / "home"), "RELIC5_URL": url, "RELIC5_MACHINE": "box", "RELIC5_PUSH_BIN": str(repo / "relic5-push"),
            "RELIC_CHAIN_LOG": str(tmp_path / "chain.log"), "RELIC5_HUB_SSH_FILE": str(target)}
        try:
            return subprocess.run([RUST, "import"], env=env, capture_output=True, text=True, timeout=100)
        finally:
            srv.shutdown()
    r = imp(closed, "local")
    assert r.returncode == 2 and f"runs in another account of this machine (its store is {closed}), and hub-ssh says local" in r.stderr and str(target) in r.stderr, r
    assert not said.exists() and "push FAILED" in (tmp_path / "chain.log").read_text()
    for store, line in ((closed, "relic5-of-its-own@box"), ("/", "local")):   # the account is named; a container's store, which is no store here
        imp(store, line)
        assert said.exists(), (store, line)


@pytest.fixture
def importer(hub, tmp_path):
    """A machine whose scan, cut and push write down that they were called, and a hub that writes down who asks. -> (start, called, asked)"""
    b, called = tmp_path / "home/.local/bin", tmp_path / "called"
    b.mkdir(parents=True)
    for name, text in (("relic-scan", 'shift; echo "scan${*:+ $*}" >> "$CALLED"; echo "$SCAN_SAYS" >&2; exit ${SCAN_RC:-0}'),
                       ("relic-extract", """[ "$1" = run ] && echo "1 part(s) cut in 0.1s · 3 chunks" || echo '{"streams": {"text": {"chunks": 3}}}'"""),
                       ("relic5-push", '# knows skip-sessions, skip-folders and only-folders\n[ "$1" != --folders ] || { printf "$FOLDERS"; exit ${FOLDERS_RC:-0}; }\n'
                                       'echo "push lazy=$RELIC5_PUSH_LAZY" >> "$CALLED"; while [ -n "$HOLD" ] && [ -e "$HOLD" ]; do sleep 0.05; done\n'
                                       'echo "stream text     files=1 sent=2000000"; [ -z "$PUSH_SAYS" ] || echo "$PUSH_SAYS" >&2; exit ${PUSH_RC:-0}')):
        (b / name).write_text(f"#!/bin/sh\n{text}\n")
        (b / name).chmod(0o755)
    srv, url, asked = stub(200, json.dumps({"home": "/x", "hub_machine": "far", "rows": {}, "queue": {"auto": True}}), "application/json")
    env = {k: v for k, v in hub.items() if k not in ("RELIC5_ROOT", "RELIC5_TOKEN_FILE", "RELIC5_HUB_URL_FILE")} | {
        "HOME": str(tmp_path / "home"), "RELIC5_URL": url, "RELIC5_MACHINE": "box", "RELIC5_PUSH_BIN": str(b / "relic5-push"), "RELIC5_GUARDED": "",
        "RELIC_CHAIN_LOG": str(tmp_path / "chain.log"), "RELIC5_HUB_SSH": "me@127.0.0.1", "CALLED": str(called), "PATH": "/usr/bin:/bin"}

    def start(*args, **more):
        return subprocess.Popen([RUST, "import", *args], env=env | more, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    yield start, lambda: called.read_text().split("\n")[:-1] if called.exists() else [], asked
    srv.shutdown()


def end(p):
    out, err = p.communicate(timeout=60)
    return p.returncode, out, err


def until(true, most=20.0):
    t = time.time()
    while not true():
        assert time.time() - t < most, "that did not happen"
        time.sleep(0.05)


def test_an_import_for_a_timer(importer, tmp_path):
    """#527: --lazy says so to the hub, asks it nothing, and has one line for a log. An import by hand is never lazy, whatever the environment says."""
    start, called, asked = importer
    rc, out, err = end(start("--lazy"))
    assert rc == 0 and err == "" and re.fullmatch(r"\S+ \S+ relic5 import --lazy: 1 part\(s\) cut in 0.1s · 3 chunks · pushed 1 month file, 2.0 MB · total [\d.]+s\n", out), (rc, out, err)
    assert called() == ["scan", "push lazy=1"] and asked == []
    log = (tmp_path / "chain.log").read_text()
    assert [w in log for w in ("chain start (box)", "part(s) cut", "chain end", "SYNC queued  text|3")] == [True] * 4, log
    rc, out, _ = end(start(RELIC5_PUSH_LAZY="1"))
    assert rc == 0 and "sync queued" in out and called()[2:] == ["scan", "push lazy="] and asked, out
    rc, out, err = end(start("--lazy", RELIC5_URL="", RELIC5_HUB_URL_FILE=str(tmp_path / "none")))
    assert rc == 0, (out, err)   # it asks no hub, so it needs no address of one
    rc, out, err = end(start("--lazy", RELIC5_HUB_SSH="", RELIC5_HUB_SSH_FILE=str(tmp_path / "none")))
    assert rc == 2 and "no hub ssh target" in err


def test_a_lazy_import_that_fails_says_why_in_its_line(importer):
    start, called, _ = importer
    rc, out, _ = end(start("--lazy", PUSH_RC="1", PUSH_SAYS="cannot reach me@hub: ssh: connect to host hub port 22: Operation timed out"))
    assert rc == 1 and "push FAILED rc=1: cannot reach me@hub: ssh: connect to host hub port 22: Operation timed out · total " in out and len(out.splitlines()) == 1, out
    rc, out, _ = end(start("--lazy", SCAN_RC="1", SCAN_SAYS="relic-scan: no space left on device"))
    assert rc == 1 and "scan FAILED rc=1: relic-scan: no space left on device" in out and called()[-1] == "push lazy=1", out   # what was cut before goes out


def test_only_the_folders_on_the_list_are_read(importer, tmp_path):
    """#528: with only-folders relic-scan is told what to read. When nobody can say what that is, it reads nothing, and never everything."""
    start, called, _ = importer
    only = tmp_path / "home/.config/relic5/only-folders"
    only.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = end(start("--lazy", FOLDERS="/not/asked\n"))
    assert rc == 0 and called()[0] == "scan", (out, err)
    only.write_text("/x/acme/widget\n")
    rc, out, err = end(start("--lazy", FOLDERS="/h/.claude/projects/-x-acme-widget\n/h/.codex/sessions\n"))
    assert rc == 0 and called()[2:] == ["scan --only /h/.claude/projects/-x-acme-widget --only /h/.codex/sessions", "push lazy=1"], (out, err, called())
    for says, code in (("folders: cannot read it; nothing was sent\n", "2"), ("", "0")):
        rc, out, err = end(start("--lazy", FOLDERS=says, FOLDERS_RC=code))
        assert rc == 2 and called()[4:] == [] and (says.strip() or "names nothing to read") in err, (out, err, called())
    only.write_text("")      # an empty one names nothing, so nothing may go
    assert end(start(FOLDERS=""))[0] == 2 and called()[4:] == []


@pytest.mark.parametrize("name", ["skip-sessions", "skip-folders", "only-folders"])
def test_a_push_that_does_not_know_a_list_is_not_run(importer, tmp_path, name):
    start, called, _ = importer
    f, push = tmp_path / "home/.config/relic5" / name, tmp_path / "home/.local/bin/relic5-push"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("/x/acme/widget\n")
    push.write_text(push.read_text().replace(name, "nothing of it"))
    rc, out, err = end(start("--lazy", FOLDERS="/h/x\n"))
    assert rc == 2 and f"{push} is too old to know the list {f}" in err and called() == [], (out, err)


def test_one_import_at_a_time(importer, tmp_path):
    """#527: a lazy one that meets another leaves it to the next one, and that is no failure. A person's waits for its turn."""
    start, called, _ = importer
    hold = tmp_path / "hold"
    hold.touch()
    first = start("--lazy", HOLD=str(hold))
    until(lambda: called() == ["scan", "push lazy=1"])
    rc, out, err = end(start("--lazy"))
    assert rc == 0 and out.endswith("another import runs on this machine, and the next one sends\n") and err == "" and len(called()) == 2, (out, err)
    mine = start()
    assert "this one begins when it is through" in mine.stdout.readline()
    assert len(called()) == 2 and first.poll() is None
    hold.unlink()
    assert end(first)[0] == 0 and end(mine)[0] == 0
    assert called() == ["scan", "push lazy=1", "scan", "push lazy="]
    for more in ({"SCAN_RC": "1", "SCAN_SAYS": "relic-scan: another relic-scan is writing /x (wait for it, or use another --out)"},   # somebody's own, beside any import
                 {"PUSH_RC": "75", "PUSH_SAYS": "relic-extract is running; push later"}):
        rc, out, _ = end(start("--lazy", **more))
        assert rc == 0 and "the next one sends" in out and len(out.splitlines()) == 1, out
    assert called()[4:] == ["scan", "scan", "push lazy=1"]   # it did not go on beside the other scan


def test_no_store_tui_and_tail_follow(hub, tmp_path):
    """#318 no store under --local; #328 tui with no terminal; #320 tail -f into a pipe shows rows at once."""
    py, rs = both(hub, "search", "hub", "--local", "--root", str(tmp_path / "nope"))
    assert py == rs and py[0] == 1 and py[2].startswith("relic5: no store at "), py
    t = subprocess.run([sys.executable, "-m", "relic5.cli", "tui"], env=hub, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert t.returncode == 2 and "needs a terminal" in t.stderr
    for cmd in ([sys.executable, "-m", "relic5.cli"], [RUST]):
        p = subprocess.Popen([*cmd, "tail", "-f", "--n", "2"], env=hub, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            got = []
            t0 = time.time()
            while len(got) < 2 and time.time() - t0 < 20:
                got.append(p.stdout.readline())
            assert len([g for g in got if g.strip()]) == 2, (cmd, got)
        finally:
            p.kill()


def test_search_options_usage_and_paging(hub):
    """#316 an unknown option is refused; #319 a command without its argument prints its usage line; #317 the text view
    prints the next page as a command, and running it gives page 2. Both CLIs, the same bytes."""
    for args in (["search", "hub", "--limt", "1"], ["search", "hub", "--sort"], ["search"], ["show"], ["recap"], ["conversation"],
                 ["handoff"], ["chain"], ["at"], ["arc"]):
        py, rs = both(hub, *args)
        assert py == rs and py[0] == 2, (args, py)
        assert "unknown command" not in py[2], (args, py)
    py, rs = both(hub, "search", "hub", "--limit", "1")
    assert py == rs and py[0] == 0, py
    more = re.search(r"\(more: relic5 (search .*)\)", py[1])
    assert more, py
    import shlex
    nxt = shlex.split(more.group(1))
    assert nxt[-2] == "--cursor"
    p2, r2 = both(hub, *nxt)
    assert p2 == r2 and p2[0] == 0 and p2[1].splitlines()[0] != py[1].splitlines()[0], (py, p2)
    py, rs = both(hub, "search", "hub", "--sort", "newest", "--json")
    assert py == rs and py[0] == 0
