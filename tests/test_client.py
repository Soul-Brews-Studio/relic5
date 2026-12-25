"""client.py: the hub URL and the token that goes with it (#322, #323, #324, #326)."""
import os, re, subprocess, sys
from pathlib import Path

import pytest

from relic5 import client

REPO = Path(__file__).parent.parent


def test_no_hub_is_built_in_and_relic5_url_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("RELIC5_URL", raising=False)
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    assert client.url() == ""   # #466: not the machine that was the hub once
    with pytest.raises(client.NoHub, match="hub-url"):
        client.need()
    (tmp_path / "hub-url").write_text("http://hub.example:8795\n")
    assert client.url() == "http://hub.example:8795"
    monkeypatch.setenv("RELIC5_URL", "http://other:1")
    assert client.url() == "http://other:1"


def test_origin():
    assert client.origin("http://M5.Follow-Rankine.ts.net:8795/api/x?q=1") == "http://m5.follow-rankine.ts.net:8795"
    assert client.origin("https://relic5.example/mcp") == "https://relic5.example:443"
    assert client.origin("http://127.0.0.1") == "http://127.0.0.1:80"


def test_a_token_goes_only_to_its_own_hub(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    home = "http://hub.example:8795"
    (tmp_path / "hub-url").write_text(home + "\n")
    tok = tmp_path / "token"
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tok))
    assert client.token_for(home) is None   # no file: nothing is sent
    tok.write_text("bare-1\n")
    assert client.token_for(home) == "bare-1"   # a bare token: the default hub's
    assert client.token_for("http://white.follow-rankine.ts.net:8795") is None
    assert client.token_for("http://127.0.0.1:8799") is None
    tok.write_text("# comment\n\nbare-1\nhttp://127.0.0.1:8799 local-2\nhttps://relic5.example tunnel-3\n")
    assert client.token_for("http://127.0.0.1:8799/api") == "local-2"
    assert client.token_for("https://relic5.example:443/mcp") == "tunnel-3"
    assert client.token_for(home) == "bare-1"
    monkeypatch.setenv("RELIC5_TOKEN_FILE", "/dev/null")
    assert client.token_for(home) is None


def test_with_no_hub_set_a_bare_token_is_nobodys(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    (tmp_path / "token").write_text("bare-1\nhttp://hub.example:8795 its-own\n")
    for u in ("http://m5.follow-rankine.ts.net:8795", "http://127.0.0.1:8795", "", "http://"):
        assert client.token_for(u) is None, u
    assert client.token_for("http://hub.example:8795") == "its-own"


def test_no_code_names_a_machine_of_ours_as_the_hub():
    """#466: a built-in address outlives the hub that had it, and the old store there still answers."""
    files = [REPO / "justfile", REPO / "web/vite.config.ts", *(REPO / "bin").iterdir(),
             *(f for d, end in (("src/relic5", "py"), ("embed", "*"), ("cli/src", "rs"), ("feeder/Sources", "swift"), ("tests/eval", "py")) for f in (REPO / d).rglob(f"*.{end}"))]
    assert len(files) > 100
    ours = re.compile(r"follow-rankine\.ts\.net:879\d|nat@white\.follow")
    assert [f"{f.relative_to(REPO)}: {m[0]}" for f in files if f.is_file() and (m := ours.search(f.read_text(errors="replace")))] == []


def empty_home(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")}
    return env | {"HOME": str(tmp_path / "home")}


@pytest.mark.parametrize("args", [["search", "hello"], ["search", "hello", "--hub"], ["status"], ["arc", "x"], ["duck-mem"], ["tui"], ["doctor"],
                                  ["embed"], ["eval", str(REPO / "tests/eval/semantic.json")]])
def test_an_empty_home_is_told_what_to_write(tmp_path, args):
    (tmp_path / "home").mkdir()
    env = empty_home(tmp_path)
    r = subprocess.run([sys.executable, "-m", "relic5.cli", *args], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    f = tmp_path / "home/.config/relic5/hub-url"
    assert r.returncode == 1 and r.stdout == "" and r.stderr.startswith(f"relic5: no hub is set: RELIC5_URL is empty and {f} names none\n"), r
    # the shell scripts say the same, and the command they print works
    sh = subprocess.run([str(REPO / "bin/relic5-hub-get"), "/api/status"], env=env, capture_output=True, text=True)
    assert sh.returncode == 2 and sh.stderr == r.stderr.replace("relic5: ", "relic5-hub-get: ", 1)
    subprocess.run(["sh", "-c", r.stderr.split("for example:  ")[1]], check=True)
    assert f.read_text() == "http://hub.example:8795\n"


def test_context_with_no_hub_stays_one_line_and_exit_0(tmp_path):
    (tmp_path / "home").mkdir()
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "context"], env=empty_home(tmp_path), cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == "" and r.stderr.startswith("relic5 context: no hub is set") and r.stderr.count("\n") == 1


def test_a_store_answers_when_no_hub_is_set(root, tmp_path):
    (tmp_path / "home").mkdir()
    env = empty_home(tmp_path) | {"RELIC5_ROOT": root}
    for args, why in ((["search", "hub"], "the default"), (["search", "hub", "--hub"], "no hub is set"), (["status"], "no hub is set")):
        r = subprocess.run([sys.executable, "-m", "relic5.cli", *args], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and r.stdout and f"answered from this machine's store {root}" in r.stderr and why in r.stderr, (args, r)


def test_mcp_with_no_hub(root, tmp_path, monkeypatch):
    import io, json
    from relic5 import local, shim
    monkeypatch.delenv("RELIC5_LOCAL", raising=False)
    ask = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "hub"}}}) + "\n"

    def answer(where):
        out = io.StringIO()
        shim.serve("", io.StringIO(ask), out, reader=local.Reader(str(where)))
        return json.loads(out.getvalue())
    assert "hits" in answer(root)["result"]["content"][0]["text"]
    assert answer(tmp_path / "nothing")["error"]["message"].startswith("no hub is set: ")


def test_error_hints(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))
    moved = client.error_hint(403, "relic5 (switched to m5): not allowed", "http://white.follow-rankine.ts.net:8795")
    assert "export RELIC5_URL=http://m5.follow-rankine.ts.net:8795" in moved
    assert "not relic5's" in client.error_hint(502, "<html>bad gateway</html>", "http://x:1")
    assert "`http://x:1 <token>`" in client.error_hint(401, '{"error": "token"}', "http://x:1/")
    assert client.error_hint(404, '{"error": "no such hit"}', "http://x:1") == ""
    assert client.hub_json('{"detail": "Not Found"}') and not client.hub_json("forbidden") and not client.hub_json("[1]")


def test_text_times_are_bangkok():
    """#325: text output shows the fleet's clock; a bare day bound is a Bangkok day."""
    from relic5.cli import _th
    from relic5.window import bound
    assert _th("2026-11-30T17:30:00.000Z") == "2026-12-01T00:30"
    assert _th("2026-12-01T00:30:00+07:00") == "2026-12-01T00:30" and _th("") == "" and _th("not a time") == "not a time"
    assert bound("2026-12-01") == "2026-11-30T17:00:00.000Z"
