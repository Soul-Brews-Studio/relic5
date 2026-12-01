"""client.py: the hub URL and the token that goes with it (#322, #323, #324, #326)."""
from relic5 import client


def test_default_url_is_m5_and_the_hub_url_file_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("RELIC5_URL", raising=False)
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    assert client.url() == "http://m5.follow-rankine.ts.net:8795"
    (tmp_path / "hub-url").write_text("http://hub.example:8795\n")
    assert client.url() == "http://hub.example:8795"
    monkeypatch.setenv("RELIC5_URL", "http://other:1")
    assert client.url() == "http://other:1"


def test_origin():
    assert client.origin("http://M5.Follow-Rankine.ts.net:8795/api/x?q=1") == "http://m5.follow-rankine.ts.net:8795"
    assert client.origin("https://relic5.example/mcp") == "https://relic5.example:443"
    assert client.origin("http://127.0.0.1") == "http://127.0.0.1:80"


def test_a_token_goes_only_to_its_own_hub(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "none"))
    tok = tmp_path / "token"
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tok))
    assert client.token_for(client.DEFAULT_URL) is None   # no file: nothing is sent
    tok.write_text("bare-1\n")
    assert client.token_for(client.DEFAULT_URL) == "bare-1"   # a bare token: the default hub's
    assert client.token_for("http://white.follow-rankine.ts.net:8795") is None
    assert client.token_for("http://127.0.0.1:8799") is None
    tok.write_text("# comment\n\nbare-1\nhttp://127.0.0.1:8799 local-2\nhttps://relic5.example tunnel-3\n")
    assert client.token_for("http://127.0.0.1:8799/api") == "local-2"
    assert client.token_for("https://relic5.example:443/mcp") == "tunnel-3"
    assert client.token_for(client.DEFAULT_URL) == "bare-1"
    monkeypatch.setenv("RELIC5_TOKEN_FILE", "/dev/null")
    assert client.token_for(client.DEFAULT_URL) is None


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
