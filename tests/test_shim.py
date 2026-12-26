import io, json

import pytest

from relic5 import shim


@pytest.fixture(autouse=True)
def no_store_and_no_hub(tmp_path, monkeypatch):
    """Not the store, the hub and the token of the machine that runs the tests."""
    for k in ("RELIC5_URL", "RELIC5_LOCAL", "RELIC5_HUB"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RELIC5_ROOT", str(tmp_path / "no-store"))
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(tmp_path / "hub-url"))
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tmp_path / "token"))


def fake_encode(texts, model):
    return [[0.6, 0.8] for _ in texts]


def test_semantic_search_gets_a_vector():
    m = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "x", "semantic": True, "model": "m"}}}
    a = shim.add_vector(m, fake_encode)["params"]["arguments"]
    assert a["vector"] == [0.6, 0.8] and "model" not in a and a["semantic"]


def test_everything_else_passes_through():
    for m in ({"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
              {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "x"}}},
              {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "x", "semantic": True, "vector": [1]}}}):
        assert shim.add_vector(m, fake_encode) == m


def test_serve_forwards_and_reports_an_unreachable_hub(monkeypatch):
    sent = []
    monkeypatch.setattr(shim, "forward", lambda url, msg: sent.append(msg) or {"jsonrpc": "2.0", "id": msg.get("id"), "result": {}})
    out = io.StringIO()
    shim.serve("http://hub", io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\nnot json\n'), out, fake_encode)
    lines = [json.loads(l) for l in out.getvalue().splitlines()]
    assert lines[0]["result"] == {} and lines[1]["error"]["code"] == -32700 and sent[0]["method"] == "ping"
    def boom(url, msg):
        raise OSError("down")
    monkeypatch.setattr(shim, "forward", boom)
    out = io.StringIO()
    shim.serve("http://hub", io.StringIO('{"jsonrpc":"2.0","id":5,"method":"tools/list"}\n'), out, fake_encode)
    assert "hub unreachable" in json.loads(out.getvalue())["error"]["message"]


def test_policy_chooses_by_backlog(tmp_path, monkeypatch):
    from relic5 import worker
    monkeypatch.setattr(worker, "CONFIG", str(tmp_path / "none.toml"))   # the defaults, not this machine's config
    assert worker.choose(810_000)[0] == "gb300" and worker.choose(1_200)[0] == "ane"
    cfg = tmp_path / "config.toml"
    cfg.write_text('[embed]\nbacklog_gb300 = 1000\nsmall = "mps"\n')
    monkeypatch.setattr(worker, "CONFIG", str(cfg))
    assert worker.choose(1_200) == ("gb300", "backlog 1,200 > 1,000: gb300") and worker.choose(10)[0] == "mps"


def test_a_failed_query_embedding_is_said_in_the_reply(monkeypatch):
    """The fallback to keyword hits is never silent: the reason comes back in `note`, before the hub's own note."""
    import relic5.encode as E, relic5.worker as W
    monkeypatch.setattr(W, "policy", lambda: {"query": ["ane"]})
    def down(texts, model, engine):
        raise ConnectionError("ANE engine busy")
    monkeypatch.setattr(E, "encode", down)
    seen = []
    def hub(url, msg):
        seen.append(msg)
        body = {"hits": [], "note": "semantic needs the query embedded by the client: these are keyword hits"}
        return {"jsonrpc": "2.0", "id": msg["id"], "result": {"content": [{"type": "text", "text": json.dumps(body)}]}}
    monkeypatch.setattr(shim, "forward", hub)
    out = io.StringIO()
    req = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "x", "semantic": True}}}
    shim.serve("http://hub", io.StringIO(json.dumps(req) + "\n"), out, None)
    note = json.loads(json.loads(out.getvalue())["result"]["content"][0]["text"])["note"]
    assert note.startswith("query embedding failed on this Mac (ane: ConnectionError: ANE engine busy)")
    assert "keyword hits" in note.split(" · ", 1)[1] and "_embed_failed" not in seen[0]   # never sent to the hub


def test_hub_keeps_both_notes(root):
    from relic5 import mcp
    from relic5.query import Relic5
    import duckdb
    from relic5 import fts
    from relic5.parts import Parts
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    ok, r = mcp.call_tool(Relic5(root, con), "relic_search", {"query": "hub", "semantic": True, "limit": 1}, "loopback")
    assert ok and r["note"].startswith("semantic needs the query embedded")


def test_a_query_asks_the_embedder_that_runs_first(tmp_path, monkeypatch):
    """Default order (#538): the embedder that is up already, then ane2-ane (packages in this process), then the GPU; the first that answers wins."""
    import relic5.encode as E, relic5.worker as W
    monkeypatch.setattr(W, "CONFIG", str(tmp_path / "none.toml"))   # the defaults, not this machine's config
    assert W.policy()["query"] == ["running", "ane2-ane", "mps"]
    tried = []
    def enc(texts, model, engine):
        tried.append(engine)
        if engine != "mps":
            raise FileNotFoundError("no ANEEmbed packages on this machine")
        return [[0.6, 0.8]]
    monkeypatch.setattr(E, "encode", enc)
    m = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "x", "semantic": True}}}
    assert shim.add_vector(m)["params"]["arguments"]["vector"] == [0.6, 0.8]
    assert tried == ["running", "ane2-ane", "mps"]
    tried.clear()
    monkeypatch.setattr(E, "encode", lambda texts, model, engine: tried.append(engine) or [[1.0, 0.0]])
    assert shim.add_vector(m)["params"]["arguments"]["vector"] == [1.0, 0.0] and tried == ["running"]


def test_forward_sends_this_hubs_token_only(monkeypatch, tmp_path):
    """The stdio MCP sends the token the token file holds for this hub's origin, and nothing to another hub (#324)."""
    import urllib.request
    tok = tmp_path / "token"
    tok.write_text("https://hub.example:8796 tok-hub\n")
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tok))
    monkeypatch.delenv("RELIC5_USE_TOKEN", raising=False)
    seen = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"jsonrpc": "2.0", "id": 1, "result": {}}'

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: seen.append(req.get_header("Authorization")) or R())
    shim.forward("https://hub.example:8796", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    shim.forward("https://other.example:8796", {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert seen == ["Bearer tok-hub", None]


def test_a_note_comes_first_and_an_error_gets_one_too():
    """A long reply is cut at its end, and "not found" in an old store is no proof either (#484)."""
    def reply(text, **more):
        return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]} | more}
    out = shim.with_note(reply('{"hits": [], "note": "older hits"}'), "from the store")
    assert out["result"]["content"] == [{"type": "text", "text": '{"note": "from the store · older hits", "hits": []}'}]
    for text in ("no session x", "[1, 2]"):
        out = shim.with_note(reply(text, isError=True), "from the store")
        assert [c["text"] for c in out["result"]["content"]] == ["from the store", text] and out["result"]["isError"]
    for other in ({"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}, {"jsonrpc": "2.0", "id": 1, "error": {"code": 1}}, reply("")["result"]):
        assert shim.with_note(dict(other), "x") == other


def test_a_hub_that_says_no_is_told_with_the_line_that_fixes_it(monkeypatch, tmp_path):
    """It is reachable, and no hub has to be started here: that was the advice of every error."""
    import urllib.error
    def refuses(url, msg):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", None, io.BytesIO(b'{"error":"unauthorized"}'))
    monkeypatch.setattr(shim, "forward", refuses)
    ask = json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
    out = io.StringIO()
    shim.serve("https://hub-box.example:8796", [ask], out, fake_encode)
    said = json.loads(out.getvalue())["error"]["message"]
    assert said.startswith("the hub at https://hub-box.example:8796 answers 401 Unauthorized\n") and "relic5 serve" not in said
    assert "`https://hub-box.example:8796 <token>`" in said and str(tmp_path / "token") in said
    def gone(url, msg):
        raise trouble
    monkeypatch.setattr(shim, "forward", gone)
    trouble, out = TimeoutError("timed out"), io.StringIO()   # it took the call and never answered: not switched off
    shim.serve("https://hub-box.example:8796", [ask], out, fake_encode)
    assert json.loads(out.getvalue())["error"]["message"] == "hub unreachable (https://hub-box.example:8796): timed out"
    trouble = urllib.error.URLError("timed out")
    for url, words in (("https://hub-box.example:8796", "Its machine is off, asleep, or nobody has signed in there yet"), ("http://127.0.0.1:9", "relic5 serve")):
        out = io.StringIO()
        shim.serve(url, [ask], out, fake_encode)
        said = json.loads(out.getvalue())["error"]["message"]
        assert said.startswith("hub unreachable") and words in said and ("relic5 serve" in said) == ("127" in url)
    monkeypatch.setenv("RELIC5_HUB_SSH", "another-account@localhost")   # on this machine, in an account of its own (#500): nothing to start here
    out = io.StringIO()
    shim.serve("http://127.0.0.1:9", [ask], out, fake_encode)
    said = json.loads(out.getvalue())["error"]["message"]
    assert said.startswith("hub unreachable (http://127.0.0.1:9): ") and "another-account@localhost" in said and "relic5 serve" not in said
