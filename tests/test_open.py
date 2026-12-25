"""`relic5 open` (#475, cli/src/open.rs): the Rust CLI against a real hub, with an opener that only writes down what it is given.
No browser is opened. Skipped when the Rust binary is not built, as test_rust_cli.py."""
import contextlib, html, http.server, json, os, re, socket, stat, subprocess, sys, threading, time
from types import SimpleNamespace
from urllib.parse import unquote

import httpx
import pytest

from test_rust_cli import RUST, hub, pytestmark   # noqa: F401  (hub is a fixture)

OPENER = """#!/bin/sh
printf '%s\\n' "$@" > "$SEEN/argv"
[ -f "$1" ] && cat "$1" > "$SEEN/page"
exit ${OPENER_RC:-0}
"""


@pytest.fixture
def desk(hub, tmp_path):   # noqa: F811
    """A person's desk: a home of its own, `open` and `xdg-open` that take notes, a tailscale that serves nothing, no ssh."""
    bin, seen, home = tmp_path / "bin", tmp_path / "seen", tmp_path / "home"
    for d in (bin, seen, home):
        d.mkdir()
    for name, text in (("open", OPENER), ("xdg-open", OPENER), ("tailscale", '#!/bin/sh\ncat "$SEEN/serve.json"\n')):
        (bin / name).write_text(text)
        (bin / name).chmod(0o755)
    env = {k: v for k, v in hub.items() if k != "SSH_CONNECTION"} | {"HOME": str(home), "SEEN": str(seen), "PATH": f"{bin}:{os.environ['PATH']}"}

    def serve(conf):
        (seen / "serve.json").write_text(json.dumps(conf))
    serve({})

    def run(*args, **more):
        for f in ("argv", "page"):
            (seen / f).unlink(missing_ok=True)
        return subprocess.run([RUST, "open", *args], env=env | more, capture_output=True, text=True, timeout=30)

    def got(what):
        return (seen / what).read_text() if (seen / what).exists() else None
    return SimpleNamespace(run=run, got=got, serve=serve, env=env, bin=bin, url=hub["RELIC5_URL"], file=home / ".local/state/relic5/open.html")


def start(app):
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    srv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    threading.Thread(target=srv.run, kwargs={"sockets": [s]}, daemon=True).start()
    while not srv.started:
        time.sleep(0.02)
    return srv, f"http://127.0.0.1:{s.getsockname()[1]}"


@contextlib.contextmanager
def elsewhere(to=None, ports=(0,)):
    """Another program on one of these ports: it sends everybody on to `to`, or knows no page. -> (its address, what it was asked)"""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            self.send_response(301 if to else 404)
            if to:
                self.send_header("Location", to + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_POST = do_GET

        def log_message(self, *a):
            pass
    for p in ports:
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", p), H)
            break
        except OSError:
            continue
    else:
        pytest.skip("no free port near the hub's")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}", seen
    finally:
        srv.shutdown()


def test_the_browser_gets_a_link_that_works_once(desk):
    r = desk.run("coral", "budget")
    assert (r.returncode, r.stderr) == (0, "") and r.stdout.startswith(f"opened {desk.url}/#tab=search&q=coral%20budget in the browser")
    argv, page = desk.got("argv"), desk.got("page")
    assert argv == f"{desk.file}\n" and os.listdir(desk.file.parent) == ["open.html"]   # the opener is told the file, not the link
    assert [stat.S_IMODE(os.stat(p).st_mode) for p in (desk.file.parent, desk.file)] == [0o700, 0o600]
    link = html.unescape(re.search(r'content="0;url=([^"]+)"', page)[1])
    base, code, nxt = re.fullmatch(r"(.+)/login#c=(r5c_[\w-]{43})&next=([^&]+)", link).groups()
    assert (base, unquote(nxt)) == (desk.url, "/#tab=search&q=coral%20budget") and f'<a href="{html.escape(link)}">' in page
    assert "tok-m5" not in r.stdout + argv + page and code not in r.stdout + argv

    def enter():   # as the sign-in page does it with a link (test_signin.py)
        return httpx.post(base + "/login", data={"t": code, "next": unquote(nxt)}, headers={"Origin": base, "Accept": "text/html"})
    r = enter()
    assert r.status_code == 303 and r.headers["location"] == "/#tab=search&q=coral%20budget" and "relic5_t=tok-m5;" in r.headers["set-cookie"]
    assert httpx.get(base + "/api/status", headers={"Cookie": "relic5_t=" + r.cookies["relic5_t"]}).json()["you"] == "token:m5"
    assert enter().status_code == 401
    # the next one writes the file anew, also in a folder that others could look into before
    desk.file.parent.chmod(0o755)
    assert desk.run().returncode == 0 and code not in desk.file.read_text() and '&amp;next=%2F"' in desk.file.read_text()
    assert stat.S_IMODE(os.stat(desk.file.parent).st_mode) == 0o700


@pytest.mark.parametrize("args, env", [(["--print"], {}), ([], {"SSH_CONNECTION": "192.0.2.1 50000 192.0.2.2 22"}), ([], {"PATH": "/nonexistent"}),
                                       ([], {"OPENER_RC": "3"})], ids=["--print", "ssh", "no opener", "an opener that fails"])
def test_the_link_is_printed_where_no_browser_can_be_opened(desk, args, env):
    r = desk.run("/r/2026-12/abc", *args, **env)
    assert r.returncode == 0 and re.fullmatch(re.escape(desk.url) + r"/login#c=r5c_[\w-]{43}&next=%2Fr%2F2026-12%2Fabc\n", r.stdout), r.stdout
    assert r.stderr == "works once, for 2 minutes\n" and not desk.file.exists()   # no file with a code is left for nobody
    assert (desk.got("argv") is None) == ("OPENER_RC" not in env)


def test_a_home_that_cannot_be_written_gets_the_link_printed(desk):
    desk.file.parents[3].joinpath(".local").write_text("a file, not a folder")
    r = desk.run()
    assert r.returncode == 0 and "/login#c=r5c_" in r.stdout and desk.got("argv") is None
    assert r.stderr.startswith("relic5: cannot write the page for the browser: ") and r.stderr.endswith("\nworks once, for 2 minutes\n")


def test_without_a_code_the_page_itself_is_opened(desk, root):
    """A hub from before #475, and one that lets this machine in without a token: no link, no error, the page as it always was."""
    from relic5.api import make_app
    from relic5.doors import Doors
    tokens = {"m5": "tok-m5"}
    old = make_app(root, tokens, Doors(tokens, enabled=False))
    old.router.routes = [r for r in old.router.routes if getattr(r, "path", "") != "/api/signin"]
    near = make_app(root, tokens, Doors(tokens, owner="nat@x", names={"hub.example.ts.net"}, whois=lambda ip: None))
    for app, line in ((old, "{} tok-m5\n"), (near, "")):
        srv, url = start(app)
        try:
            with open(desk.env["RELIC5_TOKEN_FILE"], "w") as f:
                f.write(line.format(url))
            r = desk.run("/#tab=perf", RELIC5_URL=url)
            assert (r.returncode, r.stderr) == (0, "") and r.stdout.startswith(f"opened {url}/#tab=perf in the browser"), r
            assert desk.got("argv") == f"{url}/#tab=perf\n" and not desk.file.exists()   # nothing secret in it: no file
            r = desk.run("--print", RELIC5_URL=url)
            assert (r.returncode, r.stdout, r.stderr) == (0, f"{url}/\n", "")
        finally:
            srv.should_exit = True


def test_errors_are_those_of_the_other_commands(desk, tmp_path):
    bad = tmp_path / "bad"
    bad.write_text(f"{desk.url} nope\n")
    with elsewhere() as (program, _):   # its 404 does not make it a hub from before #475
        for env in ({"RELIC5_TOKEN_FILE": "/nonexistent"}, {"RELIC5_TOKEN_FILE": str(bad)}, {"RELIC5_URL": "http://127.0.0.1:9"}, {"RELIC5_URL": program},
                    {"RELIC5_URL": "", "RELIC5_HUB_URL_FILE": "/nonexistent"}):
            env |= {"RELIC5_ROOT": "/nonexistent"}   # with a store here the others would answer from it
            r, other = desk.run(**env), subprocess.run([RUST, "tail", "--n", "1"], env=desk.env | env, capture_output=True, text=True, timeout=30)
            assert (r.returncode, r.stdout, r.stderr) == (other.returncode, other.stdout, other.stderr) and r.returncode and r.stderr, env
            assert desk.got("argv") is None
    with elsewhere(desk.url) as (leads, _):   # an address that only leads to the hub is not the hub
        r = desk.run(RELIC5_URL=leads)
        assert r.returncode == 1 and r.stderr.startswith("relic5: 301 ") and "not relic5's" in r.stderr and desk.got("argv") is None
    r = desk.run("--prnt")
    assert r.returncode == 2 and "unknown option --prnt for open" in r.stderr and "usage: relic5 open" in r.stderr and desk.got("argv") is None


def test_a_hub_on_this_machine_is_opened_by_its_https_name(desk):
    name, port = "m6.example.ts.net:8796", int(desk.url.rsplit(":", 1)[1])
    conf = lambda p, **more: {"TCP": {"8796": {"HTTPS": True}}, "Web": {name: {"Handlers": {"/": {"Proxy": f"http://127.0.0.1:{p}"}}}}} | more
    desk.serve(conf(port))
    assert desk.run("--print").stdout.startswith(f"https://{name}/login#c=r5c_")
    desk.serve(conf(port, AllowFunnel={name: True}))   # open to the internet: not that one
    assert desk.run("--print").stdout.startswith(f"{desk.url}/login#c=r5c_")

    # another program near the hub's port, with an https name too, must not get the code. This one even leads to the hub's page
    with elsewhere(desk.url, range(port + 1, port + 6)) as (program, seen):
        desk.serve(conf(program.rsplit(":", 1)[1]))
        assert desk.run("--print").stdout.startswith(f"{desk.url}/login#c=r5c_") and seen == [("GET", "/login", None)]


def test_an_opener_that_stays_is_not_waited_for(desk):
    """xdg-open may stay as long as the browser does. The command comes back, and does not take the browser down with it."""
    for name in ("open", "xdg-open"):
        (desk.bin / name).write_text('#!/bin/sh\nsleep 3\ntouch "$SEEN/argv"\n')
    r = desk.run()
    assert r.returncode == 0 and r.stdout.startswith("opened ") and desk.got("argv") is None   # back before it was done
    for _ in range(400):
        if desk.got("argv") is not None:
            break
        time.sleep(0.05)
    assert desk.got("argv") == ""


def test_the_help_knows_it(desk):
    r = subprocess.run([RUST, "--help"], env=desk.env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "\n  relic5 open [<path> | <words>] [--print]   " in r.stdout
    # the Python CLI has no such command, and says who has
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "open"], env=desk.env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "only the Rust relic5 has it" in r.stderr
