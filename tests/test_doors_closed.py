"""RELIC5_DOORS (doors.py mode): `open` is loopback and the owner's tailnet without a token, `token` is nobody without one."""
import http.server, json, os, subprocess, sys, threading

import pytest
from fastapi.testclient import TestClient

from relic5 import doors as doors_mod
from relic5.doors import Doors, mode

ME = {"node": "laptop.example.ts.net", "login": "nat@x"}
HUB = "hub.example.ts.net"


def test_mode(monkeypatch):
    monkeypatch.delenv("RELIC5_DOORS", raising=False)
    assert mode() == "open"
    monkeypatch.setenv("RELIC5_DOORS", "")
    assert mode() == "open"
    monkeypatch.setenv("RELIC5_DOORS", "token")
    assert mode() == "token"
    monkeypatch.setenv("RELIC5_DOORS", "tokens")   # a typing mistake never leaves the hub open
    with pytest.raises(SystemExit, match="RELIC5_DOORS='tokens' is not one of: open, token"):
        mode()


def test_closed_doors_refuse_the_own_machine_and_the_owners_tailnet():
    for enabled, near, far in ((True, "loopback", "tailnet:laptop"), (False, None, None)):
        d = Doors({"m5": "tok"}, owner="nat@x", names={HUB}, whois=lambda ip: ME, enabled=enabled)
        assert d.door("127.0.0.1", "127.0.0.1", "127.0.0.1", "") == near
        assert d.door("100.64.0.1", "100.64.0.9", HUB, "") == far
        assert d.served("100.64.0.9", "nat@x", HUB) == far
        assert d.door("127.0.0.1", "127.0.0.1", "127.0.0.1", "tok") == "token:m5"
        assert d.door("127.0.0.1", "127.0.0.1", "127.0.0.1", "nope") is None


def test_closed_doors_still_learn_the_hubs_name(monkeypatch):
    """A passkey belongs to the hub's tailnet name. Closed doors never asked tailscale for it, so no passkey could be added there."""
    up, now = [], [1000.0]
    monkeypatch.setattr(doors_mod, "tailscale_self", lambda: ("nat@x", {HUB}) if up else (None, set()))
    monkeypatch.setattr(doors_mod.time, "monotonic", lambda: now[0])
    d = Doors({}, enabled=False)
    assert HUB not in d.hub_names()   # tailscale is not up yet, as after a boot
    up.append(1)
    assert HUB not in d.hub_names()   # not asked again at once
    now[0] += doors_mod.AGAIN + 1
    assert HUB in d.hub_names()
    assert d.door("127.0.0.1", "127.0.0.1", "127.0.0.1", "") is None   # knowing its name opens nothing


def test_serve_reads_the_setting(tmp_path, monkeypatch, capsys):
    import uvicorn
    from relic5 import api, cli, mirror, tokens
    got = []
    monkeypatch.setattr(api, "make_app", lambda root, T, d, duck_mem=None: got.append(d))
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: [s.close() for s in sockets])
    monkeypatch.setattr(uvicorn, "Config", lambda *a, **k: None)
    monkeypatch.setattr(uvicorn.Server, "__init__", lambda self, c: None)
    monkeypatch.setattr(mirror, "config", lambda: {})
    monkeypatch.setattr(tokens.Tokens, "list", lambda self: [])
    monkeypatch.delenv("RELIC5_SERVE_PORT", raising=False)
    for value, enabled, says in (("open", True, "except from this machine"), ("token", False, "a token or a passkey on every request")):
        monkeypatch.setenv("RELIC5_DOORS", value)
        cli.serve(["--root", str(tmp_path), "--port", "0"])
        out = capsys.readouterr().out
        assert got[-1].enabled is enabled and says in out
        assert ("nobody can come in until" in out) is (value == "token")   # no token exists here
    monkeypatch.setenv("RELIC5_DOORS", "closed")
    with pytest.raises(SystemExit):
        cli.serve(["--root", str(tmp_path), "--port", "0"])


def test_the_page_behind_closed_doors(root, monkeypatch):
    from relic5.api import make_app
    monkeypatch.setattr(doors_mod, "tailscale_self", lambda: ("nat@x", {HUB}))
    c = TestClient(make_app(root, {"m5": "tok"}, Doors({"m5": "tok"}, enabled=False)), base_url=f"https://{HUB}", client=("127.0.0.1", 5))
    assert c.get("/api/status").status_code == 401
    assert c.get("/api/status", headers={"Authorization": "Bearer tok"}).status_code == 200
    r = c.post("/passkey/register/options", json={"name": "mac"}, headers={"Authorization": "Bearer tok", "Origin": f"https://{HUB}"})
    assert r.status_code == 200 and r.json()["publicKey"]["rp"]["id"] == HUB


# ---- bin/relic5-hub-to against a hub with closed doors ----
class Hub(http.server.BaseHTTPRequestHandler):
    closed = True

    def do_GET(self):
        ok = not self.closed or self.headers.get("Authorization") == "Bearer right"
        body = json.dumps({"rows": {"text": 1234}, "code": {"version": "1"}, "months": {"sealed": 2}, "hub_machine": "hub"} if ok else {"error": "x"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def hubto(tmp_path):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port, conf, b = srv.server_address[1], tmp_path / "conf", tmp_path / "bin"
    conf.mkdir(), b.mkdir(), (tmp_path / "relic5/parts/m9").mkdir(parents=True)
    (conf / "machine").write_text("m9\n"), (conf / "hub-url").write_text("https://old.example:8796\n"), (conf / "hub-ssh").write_text("me@old\n")
    (b / "ssh").write_text('#!/bin/sh\nfor a; do last=$a; done\nexec sh -c "$last"\n')   # the "hub" is this machine
    (b / "tailscale").write_text("#!/bin/sh\nexit 1\n")
    for f in b.iterdir():
        f.chmod(0o755)
    url = f"http://127.0.0.1:{port}"

    def run(*args):
        env = os.environ | {"HOME": str(tmp_path), "RELIC5_CONF_DIR": str(conf), "RELIC5_PORT": str(port), "PATH": f"{b}:{os.environ['PATH']}"}
        return subprocess.run(["bash", os.path.join(os.path.dirname(__file__), "../bin/relic5-hub-to"), "me@new", url, *args], capture_output=True, text=True, env=env)
    yield run, conf, url
    srv.shutdown()


@pytest.mark.parametrize("closed", [True, False])
def test_hub_to_takes_the_token_line_of_that_hub(hubto, monkeypatch, closed):
    run, conf, url = hubto
    monkeypatch.setattr(Hub, "closed", closed)
    (conf / "token").write_text(f"# hubs\nhttps://old.example:8796 wrong\n{url} right\n")
    r = run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1,234 text rows" in r.stdout and ("wants a token or a passkey from everyone" in r.stdout) is closed
    assert (conf / "hub-url").read_text() == url + "\n" and (conf / "hub-url.prev").read_text() == "https://old.example:8796\n"
    assert "right" not in r.stdout + r.stderr


def test_hub_to_an_account_of_its_own_on_this_machine(hubto, tmp_path):
    """#500: `local` would send every push into the store of whoever runs this, and none to the hub."""
    run, conf, _ = hubto
    (conf / "token").write_text("right\n")
    r = run("apply")
    assert r.returncode == 0 and (conf / "hub-ssh").read_text() == "local\n", r.stderr   # this machine and this account
    there = tmp_path / ".local/bin/id"   # first in the PATH of what runs over ssh, and only there
    there.parent.mkdir(parents=True)
    there.write_text("#!/bin/sh\necho relic5\n")
    there.chmod(0o755)
    r = run("apply")
    assert r.returncode == 0 and (conf / "hub-ssh").read_text() == "me@new\n", r.stderr


def test_hub_to_refuses_without_the_right_token(hubto, monkeypatch):
    run, conf, url = hubto
    monkeypatch.setattr(Hub, "closed", True)
    for tokens in ("", "https://old.example:8796 right\n", "stale\n"):
        (conf / "token").write_text(tokens)
        r = run("apply")
        assert r.returncode == 2 and "http 401" in r.stdout and (conf / "hub-url").read_text() == "https://old.example:8796\n", tokens
    (conf / "token").write_text("right\n")   # a bare line belongs to whichever hub is in use
    assert run("apply").returncode == 0


def test_hub_to_leaves_the_old_hub_its_token(hubto, monkeypatch):
    """#465: sessions that are open keep asking the old address, and a bare token goes to the hub in hub-url only."""
    run, conf, url = hubto
    monkeypatch.setattr(Hub, "closed", True)
    (conf / "token").write_text("# mine\nright")   # no newline at the end
    r = run()
    assert "a line for https://old.example:8796" in r.stdout and (conf / "token").read_text() == "# mine\nright"   # dry
    r = run("apply")
    assert r.returncode == 0 and (conf / "token").read_text() == "# mine\nright\nhttps://old.example:8796 right\n", r.stderr
    assert "right" not in r.stdout + r.stderr
    before = (conf / "token").read_text()
    (conf / "hub-url").write_text("https://OLD.example:8796/\n")   # once: the old address has its line now
    assert run("apply").returncode == 0 and run("apply").returncode == 0 and (conf / "token").read_text() == before
    (conf / "hub-url").unlink()   # no hub before this one: nobody to leave it to
    assert run("apply").returncode == 0 and (conf / "token").read_text() == before


def test_hub_to_adds_no_line_when_the_old_hub_has_one(hubto, monkeypatch):
    run, conf, url = hubto
    monkeypatch.setattr(Hub, "closed", True)
    for tokens in ("https://old.example:8796/ its-own\nright\n", f"{url} right\n"):   # its own line; no bare token at all
        (conf / "token").write_text(tokens), (conf / "hub-url").write_text("https://old.example:8796\n")
        r = run("apply")
        assert r.returncode == 0 and "a line for" not in r.stdout and (conf / "token").read_text() == tokens
