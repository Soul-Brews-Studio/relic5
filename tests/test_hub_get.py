"""bin/relic5-hub-get (#465): the shell scripts ask the hub with this machine's token, by the rule of client.token_for, and
no token is ever on a command line. Each script that uses it is run here against a hub with closed doors and with open ones."""
import http.server, json, os, shutil, subprocess, sys, threading

import pytest

from relic5 import cli, client, evaluate, shim, worker

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
GET = os.path.join(BIN, "relic5-hub-get")
RUST = os.environ.get("RELIC5_RUST_BIN") or os.path.join(os.path.dirname(BIN), "cli/target/release/relic5")
RULE = {"phrase": "p", "key": "p", "line": "l", "triple": {"contradicted": 0, "flagged": 0}, "retired": {}, "retired_by": {}, "restatements": [],
        "reachability": {"carried_now": [], "global": [], "note": "the end"}, "contradictions": [], "digs": []}
STATUS = {"code": {"version": "1"}, "rows": {"text": 5}, "months": {"total": 1, "sealed": 0, "open": 1}, "jobs": {"running": []},
          "seal_days": [{"month": "2026-09", "state": "reconciled", "fingerprint": "f1", "reconciled_at": "2026-10-02"}]}


class Hub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append(self.headers.get("Authorization"))
        ok = not self.server.closed or self.headers.get("Authorization") == "Bearer sesame"
        hits = {"result": {"content": [{"text": json.dumps({"hits": [{"session_uuid": "s1"}]})}]}, "hits": [{"session_uuid": "s1"}]}
        what = RULE if "/api/rule" in self.path else hits if "/mcp" in self.path or "/api/search" in self.path else STATUS
        body = json.dumps(what if ok else {"error": "x"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.do_GET()

    def log_message(self, *a):
        pass


@pytest.fixture(params=["closed", "open"])
def hub(request):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    srv.closed, srv.seen, srv.url = request.param == "closed", [], f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


@pytest.fixture
def machine(tmp_path):
    """A home of its own, and a PATH where every curl, ssh and awk writes down its command line, as `ps` would show it."""
    home, b = tmp_path / "home", tmp_path / "bin"
    conf = home / ".config/relic5"
    conf.mkdir(parents=True), b.mkdir()
    for tool in ("curl", "awk"):
        (b / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> "{tmp_path}/ps"\nexec {shutil.which(tool)} "$@"\n')
    # the other machine: this one, with a home of its own
    (b / "ssh").write_text(f'#!/bin/sh\necho "ssh $*" >> "{tmp_path}/ps"\nfor a; do last=$a; done\nHOME="{tmp_path}/there" exec sh -c "$last"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")} | {"HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)}

    def run(cmd, *args, **more):
        r = subprocess.run([os.path.join(BIN, cmd), *args], capture_output=True, text=True, env=env | more)
        said = r.stdout + r.stderr + ((tmp_path / "ps").read_text() if (tmp_path / "ps").exists() else "")
        assert "sesame" not in said, said
        return r
    return run, conf, tmp_path


# ---- the rule ----
TOKENS = ["", "bare-1\n", "  bare-1  \nbare-2", "# c\n\n  # d\nbare-1\nhttp://127.0.0.1:8799 local-2\nhttp://127.0.0.1:8799 later\n",
          "https://Relic5.example/ tunnel-3 a note\n\thttp://HUB.example:8795\ttab-4\r\nbare-5\r\n", "http://[::1]:8795 six\nhttp://u:p@hub.example:8795/x user-7\n",
          "https://hub.example 443-8\nhttp://hub.example 80-9\n", "hub.example:8795 no-scheme\n", "http:// nobody\nbare-1\n"]
URLS = ["http://hub.example:8795", "http://Hub.Example:8795/api/x?q=1", "https://hub.example:8795", "http://hub.example", "https://hub.example:443/",
        "http://127.0.0.1:8799/api", "https://relic5.example/mcp", "http://[::1]:8795/", "http://hub.example:8795@evil.example:1/", "http://hub.example.evil:8795",
        "http://evil.example?http://hub.example:8795", "http://hub.example:08795", "http://hub.example:"]


@pytest.mark.parametrize("default", ["http://hub.example:8795\nhttp://second.example\n", "  https://HUB.example/ \r\n", "http://127.0.0.1:8799", "\nhttp://hub.example:8795\n"])
def test_the_header_is_client_token_fors(tmp_path, monkeypatch, default):
    (tmp_path / "hub-url").write_text(default)
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    sent = 0
    for tokens in TOKENS:
        (tmp_path / "token").write_text(tokens)
        for url in URLS:
            want = client.token_for(url)
            r = subprocess.run([GET, "--header", url], capture_output=True, text=True)
            assert (r.returncode, r.stdout, r.stderr) == (0, f"Authorization: Bearer {want}\n" if want else "", ""), (tokens, url)
            sent += bool(want)
    assert sent > 5


def test_no_hub_url_file_makes_a_bare_token_nobodys(machine):
    run, conf, _ = machine
    (conf / "token").write_text("sesame\n")
    for url in ("http://hub.example:8795", "http:///", "http://", "x"):
        assert run("relic5-hub-get", "--header", url).stdout == ""


def test_a_path_is_asked_of_the_hub_this_machine_reads(hub, machine):
    run, conf, _ = machine
    r = run("relic5-hub-get", "-fsS", "/api/status")
    assert r.returncode == 2 and "no hub is set" in r.stderr and f"> {conf}/hub-url" in r.stderr and not hub.seen
    (conf / "hub-url").write_text(hub.url + "/\n"), (conf / "token").write_text("sesame\n")
    assert run("relic5-hub-get", "--hub").stdout == hub.url + "\n"
    r = run("relic5-hub-get", "-fsS", "-m", "5", "/api/status")
    assert r.returncode == 0 and json.loads(r.stdout) == STATUS, r.stderr
    assert run("relic5-hub-get", "/api/status", RELIC5_URL="http://127.0.0.1:9").returncode == 7   # and no token was needed to fail
    assert hub.seen == ["Bearer sesame"]


def test_a_refusal_is_said_with_the_line_that_is_missing(hub, machine):
    run, conf, _ = machine
    (conf / "token").write_text("sesame\n")   # a bare one, and no hub-url: it is not this hub's
    r = run("relic5-hub-get", "-fsS", hub.url + "/api/status")
    if hub.closed:
        assert r.returncode == 22 and "401" in r.stderr and f"{conf}/token" in r.stderr
    else:
        assert r.returncode == 0 and r.stderr == ""
    assert hub.seen == [None]


@pytest.mark.parametrize("broken", ["sesame\x01x", "sesame\xe9", "sesame\u0e01", "sesame\nsesame", "Bearer sesame", "{url} sesame more", "{url} sesame\x01x", "sesame\r{url} sesame"])
def test_no_client_shows_the_token_file_in_an_error(hub, machine, broken):
    """Python's http.client puts a header that it does not take into the error it raises. No client may pass that on."""
    run, conf, tmp = machine   # run() itself looks for the token in what was said
    (conf / "hub-url").write_text(hub.url + "\n"), (conf / "token").write_text(broken.format(url=hub.url) + "\n")
    run("relic5-hub-get", "-sS", "-m", "5", "/api/status")
    run(sys.executable, "-m", "relic5.cli", "status", RELIC5_ROOT=str(tmp / "none"), PYTHONPATH=os.path.join(os.path.dirname(BIN), "src"))
    if os.path.exists(RUST):
        run(RUST, "status", RELIC5_ROOT=str(tmp / "none"))
    assert hub.seen


# ---- the scripts ----
def test_rule_check(hub, machine):
    run, conf, _ = machine
    (conf / "hub-url").write_text(hub.url + "\n"), (conf / "token").write_text("sesame\n")
    r = run("relic5-rule-check", "tailscale only")
    assert "the end" in r.stdout or "no rule state yet" in r.stderr, r.stderr
    assert hub.seen == ["Bearer sesame"]


def test_mirror_status_asks_each_hub_with_its_own_machines_token(hub, machine):
    run, conf, tmp = machine
    there = tmp / "there/.config/relic5"
    there.mkdir(parents=True)
    port = hub.url.rsplit(":", 1)[1]
    (conf / "token").write_text(f"{hub.url} sesame\n"), (there / "token").write_text(f"{hub.url} sesame\n")
    r = run("relic5-mirror", "status", "box", RELIC5_HUB=hub.url, RELIC5_MIRROR_PORT=port)
    assert r.returncode == 0 and "the mirror matches the hub" in r.stdout, r.stderr
    assert hub.seen == ["Bearer sesame"] * 2
    (there / "token").write_text("other\n")
    r = run("relic5-mirror", "status", "box", RELIC5_HUB=hub.url, RELIC5_MIRROR_PORT=port)
    assert hub.seen[-1] is None and (r.returncode == 2 and f"{there}/token" in r.stderr if hub.closed else r.returncode == 0)


def test_mirror_serve_takes_a_401_for_a_running_mirror(hub, machine):
    """`serve` waits for the new mirror without a token: one with closed doors answers 401, and that is up."""
    run, conf, tmp = machine
    (conf / "token").write_text(f"{hub.url} sesame\n")
    (tmp / "bin/ssh").write_text(f'#!/bin/sh\nfor a; do last=$a; done\nprintf "%s\\n" "$last" > "{tmp}/sent.sh"\n')
    r = run("relic5-mirror", "serve", "box", RELIC5_HUB=hub.url, RELIC5_MIRROR_PORT=hub.url.rsplit(":", 1)[1], RELIC5_MIRROR_REPO="repo")
    script = (tmp / "sent.sh").read_text()
    assert r.returncode == 0 and subprocess.run(["sh", "-n", str(tmp / "sent.sh")]).returncode == 0, r.stderr
    wait = script[script.index("    c=$(curl"):script.index("    tailscale serve --bg")]
    assert subprocess.run(["sh", "-ec", wait]).returncode == 0
    r = subprocess.run(["sh", "-ec", wait.replace("--retry 30 --retry-delay 2 --retry-connrefused", "").replace(hub.url, "http://127.0.0.1:9")], capture_output=True, text=True)
    assert r.returncode == 1 and "does not answer" in r.stderr


def test_offsite_sends_the_counts_or_says_that_it_did_not(hub, machine):
    run, conf, tmp = machine
    (tmp / "root/logs").mkdir(parents=True), (tmp / "key").write_text("a\nb\n")
    (tmp / "bin/aws").write_text(f'#!/bin/sh\nfor a; do case "$a" in */relic5-hub-status.*) cp "$a" "{tmp}/sent";; esac; done\n')
    (tmp / "bin/aws").chmod(0o755)
    env = {"RELIC5_ROOT": str(tmp / "root"), "RELIC5_S3_KEY": str(tmp / "key"), "RELIC5_HUB_URL": hub.url}
    r = run("relic5-offsite", **env)
    last = lambda: json.loads((tmp / "root/logs/jobs.jsonl").read_text().splitlines()[-1])
    if hub.closed:
        assert r.returncode == 0 and "401" in r.stderr and "NOT renewed" in last()["message"] and not (tmp / "sent").exists()
    (conf / "token").write_text(f"{hub.url} sesame\n")
    r = run("relic5-offsite", **env)
    assert r.returncode == 0 and r.stderr == "" and json.loads((tmp / "sent").read_text()) == STATUS and "NOT" not in last()["message"]


def test_offsite_copied_out_alone_takes_the_helper_on_path(hub, machine):
    """It does not stop without the helper, as the others do: the data is what counts, and the job says what it lacks."""
    run, conf, tmp = machine
    (tmp / "root/logs").mkdir(parents=True), (tmp / "key").write_text("a\nb\n"), (tmp / "alone").mkdir()
    (tmp / "bin/aws").write_text("#!/bin/sh\n"), (tmp / "bin/aws").chmod(0o755)
    (conf / "token").write_text(f"{hub.url} sesame\n")
    alone = shutil.copy(os.path.join(BIN, "relic5-offsite"), tmp / "alone")
    env = {"RELIC5_ROOT": str(tmp / "root"), "RELIC5_S3_KEY": str(tmp / "key"), "RELIC5_HUB_URL": hub.url, "PATH": f"{tmp}/bin:/usr/bin:/bin"}
    r = run(alone, **env)
    assert r.returncode == 0 and "NOT renewed" in (tmp / "root/logs/jobs.jsonl").read_text() and not hub.seen
    shutil.copy(GET, tmp / "bin")
    r = run(alone, **env)
    assert r.returncode == 0 and r.stderr == "" and hub.seen == ["Bearer sesame"]


def test_month_recap_asks_with_this_hubs_token_only(hub, machine):
    run, conf, _ = machine
    (conf / "hub-url").write_text("http://hub.example:8795\n"), (conf / "token").write_text("sesame\n"), (conf / "hub-ssh").write_text("me@hub.invalid\n")
    r = run("relic5-month-recap", "-n", "2026-09", RELIC5_HUB_URL=hub.url)
    assert hub.seen == [None]   # the bare one is hub.example's
    assert (r.returncode, "401" in r.stderr) == ((1, True) if hub.closed else (0, False)), r.stderr
    (conf / "hub-url").write_text(hub.url + "\n")
    r = run("relic5-month-recap", "-n", "2026-09")
    assert r.returncode == 0 and "fingerprint f1" in r.stdout and hub.seen[-1] == "Bearer sesame", r.stderr


def test_month_recap_takes_only_months(hub, machine, monkeypatch):
    """A month's name goes into a remote command: another name in the hub's answer is no month to ask for."""
    run, conf, tmp = machine
    monkeypatch.setitem(STATUS, "seal_days", [{"month": m, "state": "reconciled", "fingerprint": "f1", "reconciled_at": "2026-10-02"} for m in ("2026-09", "2026-09 x", "../2026-09")])
    (conf / "token").write_text(f"{hub.url} sesame\n"), (conf / "hub-ssh").write_text("me@hub.invalid\n")
    r = run("relic5-month-recap", "-n", "--pending", RELIC5_HUB_URL=hub.url)
    asked = [line for line in (tmp / "ps").read_text().splitlines() if line.startswith("ssh")]
    assert r.returncode == 0 and "month recap for 2026-09." in r.stdout and len(asked) == 1 and asked[0].endswith("recaps/2026-09.md"), r.stderr


def test_backup_keeps_the_token_off_the_command_line(hub, machine):
    run, conf, tmp = machine
    (tmp / "there/relic5/parts").mkdir(parents=True), (tmp / "there/.config/relic5").mkdir(parents=True)
    (tmp / "bin/rsync").write_text("#!/bin/sh\nexit 0\n"), (tmp / "bin/rsync").chmod(0o755)
    (conf / "hub-url").write_text(hub.url + "\n"), (conf / "token").write_text("http://old.example wrong\nsesame\n")
    # the script takes homebrew's rsync before the one on PATH: it finds no host and copies nothing, which is not what is asked here
    run("relic5-backup", RELIC5_HUB_SSH="me@hub.invalid", RELIC5_BACKUP_DIR=str(tmp / "backup"), RELIC5_BACKUP_PARTS="none")
    got = [json.loads(p.read_text()) for p in (tmp / "backup").glob("2*/hub-status.json")]
    assert got == [STATUS] and hub.seen == ["Bearer sesame"]


@pytest.mark.parametrize("script", ["relic5-rule-check", "relic5-backup", "relic5-mirror", "relic5-hub-to"])
def test_a_script_copied_out_alone_says_what_it_misses(machine, script):
    _, _, tmp = machine
    alone, home = tmp / "alone", tmp / "home"
    alone.mkdir()
    shutil.copy(os.path.join(BIN, script), alone)
    env = {"HOME": str(home), "PATH": f"{tmp}/bin:/usr/bin:/bin", "RELIC5_HUB_SSH": "me@x", "RELIC5_BACKUP_DIR": str(tmp / "b"), "RELIC5_BACKUP_PARTS": "none", "RELIC5_URL": "http://127.0.0.1:9"}
    args = {"relic5-mirror": ["status", "box"], "relic5-hub-to": ["me@new", "http://127.0.0.1:9"]}.get(script, [])
    r = subprocess.run([str(alone / script), *args], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "relic5-hub-get is missing" in r.stderr, r.stderr
    link = tmp / "link"
    link.symlink_to(os.path.join(BIN, script))   # a link still finds it beside the real one
    assert "is missing" not in subprocess.run([str(link), *args], capture_output=True, text=True, env=env).stderr
    shutil.copy(GET, tmp / "bin")                # and so does a copy with the helper on PATH
    assert "is missing" not in subprocess.run([str(alone / script), *args], capture_output=True, text=True, env=env).stderr


# ---- relic5 eval ----
def test_eval_asks_with_this_hubs_token(hub, tmp_path, monkeypatch):
    spec = tmp_path / "q.json"
    spec.write_text(json.dumps({"sessions": {"a": "s1"}, "queries": [{"q": "x", "want": ["a"]}]}))
    (tmp_path / "token").write_text(f"{hub.url} sesame\nbare\n")
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    assert evaluate.run(str(spec), url=hub.url + "/")["passed"] == 1
    assert evaluate._post(hub.url, "x", [0.0], 1) == [{"session_uuid": "s1"}]
    assert hub.seen == ["Bearer sesame"] * 2


@pytest.mark.parametrize("ask", ["eval", "cli", "duck-mem", "mcp", "worker"])
def test_the_token_stays_behind_when_a_hub_sends_us_on(ask, hub, tmp_path, monkeypatch, capsys):
    class Moved(Hub):
        def do_GET(self):
            self.server.seen.append(self.headers.get("Authorization"))
            self.send_response(302)
            self.send_header("location", hub.url + self.path)
            self.send_header("content-length", "0")
            self.end_headers()
    old = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Moved)
    old.seen, hub.closed, url = [], False, f"http://127.0.0.1:{old.server_address[1]}"
    threading.Thread(target=old.serve_forever, daemon=True).start()
    (tmp_path / "token").write_text(f"{url} sesame\n")
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setattr(cli, "URL", url)
    monkeypatch.setenv("RELIC5_URL", url)
    if ask == "eval":
        assert evaluate.ask(url + "/api/status") == STATUS
    elif ask == "cli":
        assert cli.call("/api/status", {}) == STATUS
    elif ask == "duck-mem":
        cli.main(["duck-mem", "--json"])
        assert json.loads(capsys.readouterr().out) == STATUS
    elif ask == "mcp":
        assert "result" in shim.forward(url, {"method": "tools/list"})
    else:
        assert worker._get(url, "/api/status", n=1) == STATUS
    old.shutdown()
    assert old.seen == ["Bearer sesame"] and hub.seen == [None]


def test_compare_asks_relic5_with_its_token_and_relic4_without(hub, tmp_path, monkeypatch):
    import runpy
    (tmp_path / "token").write_text(f"{hub.url} sesame\nbare\n")
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setenv("RELIC5_URL", hub.url)
    m = runpy.run_path(os.path.join(os.path.dirname(__file__), "eval/compare.py"), run_name="compare")
    assert m["r5"]("x", "keyword") == m["r5"]("x", "hybrid", [0.0]) == ["s1"]
    assert hub.seen == ["Bearer sesame"] * 2
    # another server on this machine: the same loopback, another port
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    other.closed, other.seen = False, []
    threading.Thread(target=other.serve_forever, daemon=True).start()
    m["r4"].__globals__["R4"] = f"http://127.0.0.1:{other.server_address[1]}"
    m["r4"]("x", "icu")
    other.shutdown()
    assert other.seen == [None]
