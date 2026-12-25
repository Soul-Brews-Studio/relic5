from relic5 import tui


def test_line_builders_on_real_shapes(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    from relic5.status import status
    from relic5.query import Relic5
    from relic5 import selfknow
    import duckdb
    from relic5.parts import Parts
    Parts(root).index(duckdb.connect(), log=lambda s: None)
    lines = tui.status_lines(status(root) | {"you": "loopback"})
    assert any(l.startswith("m5 ") for l in lines) and lines[0].endswith("you: loopback")
    r = Relic5(root, duckdb.connect())
    assert tui.live_lines(r.tail(n=5))[0][:5] == "10-23"
    assert tui.job_lines([{"at": "2026-10-23T14:00:00Z", "verb": "push", "state": "done", "rc": 0, "host": "m5", "done": 5, "unit": "bytes"}])[0].startswith("10-23 14:00:00  push")
    assert "running now: 0" in tui.query_lines(selfknow.queries(root))[0]


def test_the_tui_asks_with_this_hubs_token(tmp_path, monkeypatch):
    """#465: a hub with closed doors answered it 401, unless --token was given. The token stays with that hub."""
    import io
    from relic5 import cli
    for name, setting, text in (("hub-url", "RELIC5_HUB_URL_FILE", "http://hub.example:8795\n"), ("token", "RELIC5_TOKEN_FILE", "sesame\n")):
        (tmp_path / name).write_text(text)
        monkeypatch.setenv(setting, str(tmp_path / name))
    monkeypatch.setattr(cli, "URL", "http://hub.example:8795")
    asked = []
    monkeypatch.setattr(tui.urllib.request, "urlopen", lambda req, timeout: asked.append(req) or io.BytesIO(b"{}"))
    monkeypatch.setattr(tui, "main", lambda url, token=None: tui.Hub(url, token).get("/api/status"))
    cli.main(["tui"]), cli.main(["tui", "--token"])   # the old way to ask for it still works
    assert [(r.full_url, r.headers, r.unredirected_hdrs) for r in asked] == [("http://hub.example:8795/api/status", {}, {"Authorization": "Bearer sesame"})] * 2
