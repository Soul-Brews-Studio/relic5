"""relic5 search --semantic (#541): this Mac's running embedder makes the vector, the hub gets it, and no model is loaded for one question."""
import http.server, json, os, subprocess, sys, threading

import pytest

from relic5 import encode, shim

MODEL = shim.MODEL
SPACE = encode.ANE_SPACE[MODEL]


@pytest.fixture
def web():
    """Little servers on loopback: answers {path: body or function}, and what was asked."""
    up = []

    def start(answers):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                seen.append((self.path.split("?")[0], body))
                a = answers.get(self.path.split("?")[0])
                out = json.dumps(a(body) if callable(a) else a).encode()
                self.send_response(200 if a is not None else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_POST = do_GET

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        up.append(s)
        return f"http://127.0.0.1:{s.server_port}", seen
    yield start
    for s in up:
        s.shutdown()


def embedder(web, space=SPACE, vectors=None):
    return web({"/health": {"vector_space_identity": space}, "/api/embed": lambda b: {"embeddings": vectors or [[3.0, 4.0] for _ in b["input"]]}})


def hub(web, reply=None):
    hit = {"ts": "2026-12-01T10:00:00Z", "role": "user", "session_uuid": "s1-aaaa", "machines": ["m5"], "text": "a warm hub"}
    r = reply or {"content": [{"type": "text", "text": json.dumps({"hits": [hit], "next_cursor": "c2"})}]}
    return web({"/mcp": lambda b: {"jsonrpc": "2.0", "id": b["id"], "result": r}})


def run(tmp_path, url, ane, *args):
    """No other embedder: the usual ports of the machine that runs the tests are taken out of the code."""
    code = ("import sys, relic5.encode as E, inspect; s = inspect.getsource(E.encode_running).replace('11435', '9').replace('11445', '9'); exec(s, E.__dict__); "
            "from relic5.cli import main; main(sys.argv[1:]); assert not {'torch', 'sentence_transformers', 'coremltools'} & set(sys.modules)")
    env = {k: v for k, v in os.environ.items() if k not in ("RELIC5_LOCAL", "RELIC5_HUB")} | {
        "RELIC5_URL": url, "RELIC5_ANE_URL": ane, "RELIC5_ROOT": str(tmp_path / "no-store"), "RELIC5_TOKEN_FILE": str(tmp_path / "token"), "RELIC5_CONFIG": str(tmp_path / "none")}
    return subprocess.run([sys.executable, "-c", code, *args], env=env, capture_output=True, text=True, timeout=60)


def test_the_hub_gets_the_vector(web, tmp_path):
    (ane, asked), (url, got) = embedder(web), hub(web)
    r = run(tmp_path, url, ane, "search", "keep it", "at home", "--semantic", "--limit", "3", "--since", "7d")
    assert r.returncode == 0, r.stderr
    a = got[0][1]["params"]["arguments"]
    assert a == {"query": "keep it at home", "semantic": True, "limit": 3, "since": "7d", "vector": [0.6, 0.8]}
    assert asked[1][1]["input"] == ["task: search result | query: keep it at home"]
    assert "a warm hub" in r.stdout and "note:" not in r.stdout
    assert "1 hits (more: relic5 search 'keep it' 'at home' --semantic --limit 3 --since 7d --cursor c2)" in r.stdout      # the next page is by meaning too


@pytest.mark.parametrize("how", ["another space", "nobody", "no vector", "zeros"])
def test_without_an_embedder_by_words_and_it_says_so(web, tmp_path, how):
    ane = "http://127.0.0.1:9" if how == "nobody" else embedder(web, space="other:v2" if how == "another space" else SPACE, vectors={"no vector": [[]], "zeros": [[0.0, 0.0]]}.get(how))[0]
    url, got = hub(web)
    r = run(tmp_path, url, ane, "search", "home", "--semantic")
    a = got[0][1]["params"]["arguments"]
    assert r.returncode == 0 and "vector" not in a and "a warm hub" in r.stdout, r.stderr
    assert "note: searched by words, not by meaning: no embedder on this Mac answers" in r.stdout and "relic5 mcp" not in r.stderr


def test_what_the_hub_refuses_is_an_error(web, tmp_path):
    url, _ = hub(web, {"isError": True, "content": [{"type": "text", "text": "with is not a layer"}]})
    r = run(tmp_path, url, embedder(web)[0], "search", "x", "--semantic", "--with", "raw")
    assert r.returncode == 2 and "with is not a layer" in r.stderr and not r.stdout


def test_no_hub(web, tmp_path):
    r = run(tmp_path, "http://127.0.0.1:9", embedder(web)[0], "search", "x", "--semantic")
    assert r.returncode == 1 and "hub unreachable" in r.stderr


def test_as_a_word(web, tmp_path):
    """After a bare -- it is searched, not obeyed."""
    url, got = web({"/api/search": {"hits": []}})
    r = run(tmp_path, url, "http://127.0.0.1:9", "search", "--", "--semantic")
    assert r.returncode == 0 and [p for p, _ in got] == ["/api/search"], r.stderr


def test_only_queries(web):
    with pytest.raises(ValueError, match="for queries"):
        encode.encode(["x"], MODEL, kind="document", engine="running")
