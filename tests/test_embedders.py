"""The list of embedders that the hub may call: who is taken, who is refused, who is asked (#444)."""
import hashlib, json, math, os, random, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from conftest import COLS, row, write_parquet
from relic5 import cli, embedders as E, vec

DIM = E.DIMS[E.MODEL]
DOC = "title: none | text: "
EMPTY = "/no/store/here"   # for pick(): a store without vectors


def vector(text, seed=""):
    """A unit vector that belongs to the text; another seed is another model."""
    rng = random.Random(hashlib.md5((seed + text).encode()).hexdigest())
    v = [rng.gauss(0, 1) for _ in range(DIM)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


class Server(ThreadingHTTPServer):
    """An embedder for the tests. answer(texts) -> the vectors; `reply`: a whole answer instead (status, headers, bytes)."""
    daemon_threads = True

    def __init__(self, answer=None, reply=None):
        self.answer, self.reply, self.seen = answer or (lambda ts: [[3 * x for x in vector(t)] for t in ts]), reply, []
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def handle_error(self, *_):   # an answer() that raises is a server that breaks off: no traceback for it
        pass

    def texts(self):
        return [t for _, body in self.seen for t in body["input"]]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, body))
        status, headers, raw = self.server.reply or (
            200, {}, json.dumps({"embeddings": self.server.answer([t.removeprefix(DOC) for t in body["input"]])}).encode())
        self.send_response(status)
        for k, v in {"Content-Length": str(len(raw)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def serve():
    up = []

    def start(answer=None, reply=None):
        up.append(Server(answer, reply))
        return up[-1]
    yield start
    for s in up:
        s.shutdown()
        s.server_close()


@pytest.fixture(autouse=True)
def reg(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_EMBEDDERS", str(tmp_path / "conf" / "embedders.json"))
    return tmp_path / "conf" / "embedders.json"


def make_store(folder, n=30, have=None):
    rows = [row(f"message {i} " + "about the hub and what it keeps " * 4, "2026-10-23T10:00:00.000Z") for i in range(n)]
    write_parquet(str(folder / "parts/m5/text/2026-10.parquet"), COLS, rows)
    if have := rows[:n if have is None else have]:
        d = folder / "vectors" / E.MODEL
        d.mkdir(parents=True)
        pq.write_table(pa.table({"key": [r["key"] for r in have], "vector": pa.array([vector(r["text"]) for r in have], pa.list_(pa.float32()))}),
                       str(d / "seed.parquet"))
    return str(folder)


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    """One for all: it is only read."""
    return make_store(tmp_path_factory.mktemp("store"))


def dead():
    with socket.socket() as s:   # a port that was free a moment ago
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def run(*args):
    """-> the exit code of `relic5 embedders ...`"""
    with pytest.raises(SystemExit) as ex:
        cli.main(["embedders", *args])
    return ex.value.code


def test_a_good_one_is_taken_asked_and_removed(serve, store, reg, capsys):
    s = serve()
    assert run("add", "m6-ane", s.url + "/", "--model", "gemma:w8", "--batch", "7", "--note", "here", "--root", store) == 0
    said = capsys.readouterr()
    assert s.url in said.err and "texts of messages will be sent" in said.err and "this machine" in said.err
    assert "added m6-ane: p05 1.0 of 30 texts" in said.out
    [e] = json.loads(reg.read_text())["embed"]
    assert {k: e[k] for k in ("name", "url", "api", "model", "batch", "note")} == {
        "name": "m6-ane", "url": s.url, "api": "ollama", "model": "gemma:w8", "batch": 7, "note": "here"}
    assert {p for p, _ in s.seen} == {"/api/embed"} and {b["model"] for _, b in s.seen} == {"gemma:w8"}
    assert all(t.startswith(DOC) for t in s.texts()) and max(len(b["input"]) for _, b in s.seen) == 7
    got, why = E.pick(EMPTY)
    assert got["name"] == "m6-ane" and why == ""
    assert run("ls") == 0
    out = capsys.readouterr().out
    assert "m6-ane" in out and s.url in out and " up " in out and "last used never" in out and "p05 1.0" in out
    assert run("check", "m6-ane", "--root", store) == 0 and "m6-ane: OK" in capsys.readouterr().out
    assert run("rm", "m6-ane") == 0 and E.embedders() == []
    assert run("rm", "m6-ane") == 1


def test_one_with_other_vectors_is_refused_with_the_number(serve, store, reg, capsys):
    good, other = serve(), serve(lambda ts: [vector(t, "another model") for t in ts])
    assert run("add", "a", other.url, "--model", "m", "--root", store) == 3
    said = capsys.readouterr()
    assert "refused" in said.err and "5th percentile of the cosine is" in said.err and "0.99" in said.err and said.out == ""
    assert not reg.exists()
    E.add("a", good.url, "m", store)
    with pytest.raises(E.ParityRefused):   # nor does it take the place of a good one with its name
        E.add("a", other.url, "m", store)
    assert [e["url"] for e in E.embedders()] == [good.url]


def test_a_few_bad_vectors_are_enough_to_be_refused(serve, store):
    """The 5th percentile, not the mean: 3 of 30 texts are wrong, and the mean is still 0.9."""
    bad = {"message 1 ", "message 2 ", "message 3 "}
    s = serve(lambda ts: [vector(t, "x" if any(t.startswith(b) for b in bad) else "") for t in ts])
    with pytest.raises(E.ParityRefused):
        E.add("a", s.url, "m", store)


def test_a_dead_one_is_passed_over_with_its_reason(serve, store):
    first, second = serve(), serve()
    E.add("first", first.url, "m", store)
    E.add("second", second.url, "m", store)
    assert E.pick(EMPTY)[0]["name"] == "first"   # the order of the list
    first.shutdown()
    first.server_close()
    e, why = E.pick(EMPTY)
    assert e["name"] == "second" and "first does not answer at " + first.url in why and "efused" in why
    second.reply = (500, {}, b"no model")
    e, why = E.pick(EMPTY)
    assert e is None and "first does not answer" in why and "second answered 500: no model" in why


def test_a_silent_one_costs_seconds_and_not_minutes(serve, store, monkeypatch):
    s = serve()
    E.add("a", s.url, "m", store)
    monkeypatch.setattr(E, "ASK_S", 0.2)
    s.answer = lambda ts: time.sleep(3) or []
    t = time.monotonic()
    e, why = E.pick(EMPTY)
    assert e is None and "a does not answer" in why and ("timed out" in why or "not done after 0.2 s" in why) and time.monotonic() - t < 2


def test_no_embedder_is_said_so(capsys):
    assert E.pick(EMPTY)[0] is None and "no embedder is registered" in E.pick(EMPTY)[1]
    assert run("ls") == 0 and "no embedders" in capsys.readouterr().out


@pytest.mark.parametrize("url", [
    "http://8.8.8.8:11434", "http://172.16.0.1:11434", "http://172.31.255.254", "http://169.254.1.1", "http://0.0.0.0:1",
    "http://100.63.255.255", "http://100.128.0.0", "http://[2606:4700::1111]", "http://[fd7a:115c:a1e1::1]", "http://[fe80::1]",
    "http://[::ffff:8.8.8.8]:1"])
def test_a_public_or_lan_address_is_refused(url, store, reg, monkeypatch, capsys):
    monkeypatch.setattr(E.http.client.HTTPConnection, "connect", lambda self: pytest.fail("it was called"))
    assert run("add", "a", url, "--model", "m", "--root", store) == 1
    said = capsys.readouterr().err
    assert "is refused" in said and "neither this machine nor the tailnet" in said and "will be sent" not in said
    assert not reg.exists()


@pytest.mark.parametrize("url", [
    "ftp://127.0.0.1", "file:///etc/hosts", "127.0.0.1:11445", "http://", "http://127.0.0.1:99999", "http://127.0.0.1:x", "http://[::1",
    "http://me:word@127.0.0.1", "http://100.64.0.1@8.8.8.8", "http://127.0.0.1/?a=1", "http://127.0.0.1/#a", "http://127.0.0.1/a b",
    "http://127.0.0.1/\n", "http://127.0.0.1/é", "", "http://" + "a" * 70 + ".example"])
def test_what_is_no_address_is_an_error(url):
    with pytest.raises(E.EmbedderError):
        E.address(url)


def test_this_machine_and_the_tailnet_are_allowed(monkeypatch):
    assert E.address("http://127.0.0.1:11445/") == ("http://127.0.0.1:11445", "this machine")
    assert E.address("http://[::1]:1/a/") == ("http://[::1]:1/a", "this machine")
    for ip in ("100.64.0.0", "100.127.255.255", "[fd7a:115c:a1e0::5]"):
        assert E.address(f"https://{ip}:8443") == (f"https://{ip}:8443", "the tailnet")


def test_every_address_of_a_name_has_to_be_allowed(monkeypatch):
    names = {"both.example": ["100.64.0.9", "8.8.8.8"], "box.example": ["100.64.0.9", "127.0.0.1"], "here.example": ["127.0.0.1", "::1"],
             "x.evilts.net": ["8.8.8.8"], "a.ts.net.example": ["8.8.8.8"]}

    def look(host, port, *a, **kw):
        assert not host.endswith(".ts.net"), "a tailnet name is not looked up"
        if host not in names:
            raise socket.gaierror(8, "not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in names[host]]
    monkeypatch.setattr(E.socket, "getaddrinfo", look)
    for host in ("both.example", "x.evilts.net", "a.ts.net.example"):
        with pytest.raises(E.EmbedderError, match="8.8.8.8 is neither"):
            E.address(f"http://{host}:1")
    assert E.address("http://box.example")[1] == "the tailnet" and E.address("http://here.example")[1] == "this machine"
    assert E.address("http://m5.some-net.ts.net.:11445") == ("http://m5.some-net.ts.net:11445", "the tailnet")
    with pytest.raises(E.EmbedderError, match="cannot be looked up"):
        E.address("http://nowhere.example")


def test_a_name_that_leads_elsewhere_gets_no_text(serve, store, monkeypatch):
    """The address was fine when it was looked up, and the connection ends somewhere else."""
    s = serve()
    e = E.add("a", s.url, "m", store)
    s.seen.clear()
    monkeypatch.setattr(E, "address", lambda url: (url, "the tailnet"))
    monkeypatch.setattr(E, "_place", lambda ip: None)
    with pytest.raises(E.EmbedderError, match="leads to 127.0.0.1"):
        E.encode(e, ["a secret"])
    assert s.seen == [] and E.pick(EMPTY)[0] is None


def test_no_redirect_is_followed_and_no_proxy_is_used(serve, store, monkeypatch):
    other = serve()
    s = serve(reply=(307, {"Location": other.url + "/api/embed"}, b""))
    with pytest.raises(E.EmbedderError, match="does not follow"):
        E.add("a", s.url, "m", store)
    assert other.seen == []
    for k in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(k, other.url)
    monkeypatch.delenv("no_proxy", raising=False)
    E.add("a", serve().url, "m", store)
    assert other.seen == []


def test_a_changed_address_or_model_needs_a_new_check(serve, store, reg):
    s, other = serve(), serve()
    E.add("a", s.url, "m", store)
    kept = json.loads(reg.read_text())
    for change in ({"url": other.url}, {"model": "m2"}):
        d = json.loads(json.dumps(kept))
        d["embed"][0].update(change)
        reg.write_text(json.dumps(d))
        other.seen.clear()
        e, why = E.pick(EMPTY)
        assert e is None and "relic5 embedders check a" in why and other.seen == []
        assert run("check", "--root", store) == 0
        assert E.pick(EMPTY)[0]["name"] == "a"


def test_one_that_was_never_compared_is_not_used(serve, reg):
    s = serve()
    reg.parent.mkdir()
    reg.write_text(json.dumps({"embed": [{"name": "ane", "url": s.url, "api": "ollama", "model": None}]}))   # as the router has it
    e, why = E.pick(EMPTY)
    assert e is None and "ane was never compared" in why and s.seen == []


def test_a_check_that_fails_takes_it_out_and_no_answer_does_not(serve, store, capsys):
    s = serve()
    good = s.answer
    E.add("a", s.url, "m", store)
    s.reply = (503, {}, b"busy")
    assert run("check", "a", "--root", store) == 1 and "a answered 503" in capsys.readouterr().err
    s.reply = None
    assert E.pick(EMPTY)[0]["name"] == "a"
    s.answer = lambda ts: [vector(t, "new version") for t in ts]
    assert run("check", "a", "--root", store) == 3
    e, why = E.pick(EMPTY)
    assert e is None and "a makes other vectors than the store's" in why
    s.answer = good
    assert E.pick(EMPTY)[0] is None   # only a new check brings it back
    assert run("check", "a", "--root", store) == 0 and E.pick(EMPTY)[0]["name"] == "a"
    assert run("check", "b", "--root", store) == 1


def test_adds_at_the_same_time_lose_none(serve, store, monkeypatch):
    s = serve()
    write = E.rfs.write_json
    monkeypatch.setattr(E.rfs, "write_json", lambda *a, **kw: time.sleep(0.05) or write(*a, **kw))
    code = "import sys; from relic5 import cli; cli.main(['embedders', 'add', sys.argv[1], sys.argv[2], '--model', 'm', '--root', sys.argv[3]])"
    ps = [subprocess.Popen([sys.executable, "-c", code, n, s.url, store], stdout=subprocess.DEVNULL) for n in ("p1", "p2")]
    ts = [threading.Thread(target=E.add, args=(f"t{n}", s.url, "m", store)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [p.wait() for p in ps] == [0, 0]
    assert {e["name"] for e in E.embedders()} == {"p1", "p2", "t0", "t1", "t2", "t3"}


def test_the_same_name_again_keeps_its_place(serve, store):
    a, b = serve(), serve()
    for n in "xyz":
        E.add(n, a.url, "m", store)
    E.add("y", b.url, "m", store)
    assert [(e["name"], e["url"]) for e in E.embedders()] == [("x", a.url), ("y", b.url), ("z", a.url)]


def test_a_store_without_vectors_takes_it_and_says_so(serve, tmp_path, capsys):
    root = make_store(tmp_path / "new", have=0)
    s = serve()
    assert run("add", "a", s.url, "--model", "m", "--root", root) == 0
    assert "not compared: the store had no vectors yet" in capsys.readouterr().out
    assert E.pick(EMPTY)[0]["name"] == "a"
    short = serve(lambda ts: [[1.0, 0.0] for _ in ts])   # what can be known without vectors is still looked at
    assert run("add", "b", short.url, "--model", "m", "--root", root) == 1 and "a vector of 2 numbers" in capsys.readouterr().err


def test_a_wrong_root_is_not_a_store_without_vectors(serve, tmp_path, reg, capsys):
    assert run("add", "a", serve().url, "--model", "m", "--root", str(tmp_path / "nothing")) == 1
    assert "there is no store at" in capsys.readouterr().err and not reg.exists()


def test_a_store_where_few_texts_have_a_vector_is_compared_all_the_same(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(E, "COMPARE", 10)
    root = make_store(tmp_path / "few", n=100, have=3)
    asked, probe = [], vec.probe_rows
    monkeypatch.setattr(vec, "probe_rows", lambda r, c, m, n, few=False: asked.append(few) or probe(r, c, m, n, few))
    assert E.add("a", serve().url, "m", root)["parity"]["n"] == 3 and asked == [False, True]
    monkeypatch.setattr(vec, "probe_rows", lambda *a, **kw: [])   # none found, though there are vectors
    with pytest.raises(E.EmbedderError, match="nothing to compare with"):
        E.add("b", serve().url, "m", root)


def test_encode_gives_unit_vectors_and_notes_the_use(serve, store):
    s = serve()
    e = E.add("a", s.url, "m", store, batch=4)
    s.seen.clear()
    texts = [f"text {i}" for i in range(10)]
    got = E.encode(e, texts)
    assert [len(b["input"]) for _, b in s.seen] == [4, 4, 2] and s.texts() == [DOC + t for t in texts]
    assert len(got) == 10 and all(math.isclose(math.sumprod(v, v), 1) for v in got)
    assert all(math.isclose(math.sumprod(v, vector(t)), 1) for v, t in zip(got, texts))   # in their order
    [now] = E.embedders()
    assert now["last_used"].endswith("Z") and now["texts_per_s"] > 0 and now["parity"] == e["parity"]
    s.seen.clear()
    assert E.encode(e, []) == [] and s.seen == []
    with pytest.raises(E.EmbedderError, match="no embedder can work for"):
        E.encode(e, ["x"], "another--model@00000000")


@pytest.mark.parametrize("answer, said", [
    (lambda ts: [vector(t) for t in ts][:-1], "1 vectors for 2 texts"),
    (lambda ts: [vector(t)[:-1] for t in ts], "a vector of 767 numbers"),
    (lambda ts: [vector(t) + [0.0] for t in ts], "a vector of 769 numbers"),
    (lambda ts: [[0.0] * DIM for _ in ts], "all zero"),
    (lambda ts: [[math.nan] * DIM for _ in ts], "not a number"),
    (lambda ts: [["1"] * DIM for _ in ts], "not a number"),
    (lambda ts: [[None] * DIM for _ in ts], "not a number"),
    (lambda ts: [7 for _ in ts], "a vector of no numbers"),
    (lambda ts: "none", "no vectors for 2 texts")])
def test_a_bad_answer_is_an_error_and_never_a_vector(serve, answer, said):
    e = E.Embedder(name="a", url=serve(answer).url, api="ollama", model="m", batch=64, note="")
    with pytest.raises(E.EmbedderError, match="^a gave .*" + said):
        E.encode(e, ["x", "y"])


def test_an_answer_that_is_no_json_or_no_object(serve):
    for raw, said in ((b"<html>", "not JSON"), (b"[1]", "gave no vectors")):
        e = E.Embedder(name="a", url=serve(reply=(200, {}, raw)).url, api="ollama", model="m", batch=64, note="")
        with pytest.raises(E.EmbedderError, match=said):
            E.encode(e, ["x"])
    with pytest.raises(E.EmbedderError, match="only ollama"):
        E.encode({**e, "api": "openai"}, ["x"])
    with pytest.raises(E.EmbedderError, match="does not answer"):
        E.encode({**e, "url": dead()}, ["x"])


def test_a_note_that_cannot_be_written_does_not_cost_the_vectors(serve, reg):
    e = E.Embedder(name="a", url=serve().url, api="ollama", model="m", batch=64, note="")
    reg.parent.mkdir()
    reg.write_text("{half")
    assert len(E.encode(e, ["x"])) == 1 and reg.read_text() == "{half"


@pytest.mark.parametrize("bad", ["{half", "", "[1]", '{"embed": 5}', '{"embed": [{"name": "a"}]}', '{"embed": [{"name": "../a", "url": "u"}]}',
                                 '{"embed": [{"name": "a", "url": "http://127.0.0.1", "batch": -1}]}'])
def test_a_broken_file_is_said_and_never_written_over(serve, store, reg, bad, capsys):
    reg.parent.mkdir()
    reg.write_text(bad)
    e, why = E.pick(EMPTY)
    assert e is None and str(reg) in why
    s = serve()
    assert run("add", "b", s.url, "--model", "m", "--root", store) == 1 and run("ls") == 1 and run("rm", "a") == 1
    assert reg.read_text() == bad and s.seen == [] and str(reg) in capsys.readouterr().err


def test_what_else_stands_in_the_file_stays(serve, store, reg):
    reg.parent.mkdir()
    mine = {"embed": [{"name": "gb300", "url": "http://127.0.0.1:1", "api": "openai", "model": None, "slots": 3}], "llm": [{"name": "x"}]}
    reg.write_text(json.dumps(mine))
    E.add("a", serve().url, "m", store)
    d = json.loads(reg.read_text())
    assert d["llm"] == mine["llm"] and d["embed"][0] == mine["embed"][0] and d["embed"][1]["name"] == "a"
    E.remove("a")
    assert json.loads(reg.read_text()) == mine
    assert sorted(os.listdir(reg.parent)) == ["embedders.json", "embedders.json.lock"]   # no temporary file is left


def test_usage(serve, store, reg, tmp_path, monkeypatch, capsys):
    s = serve()
    for args in ([], ["list"], ["ls", "a"], ["rm"], ["rm", "a", "b"], ["add", "a", s.url], ["add", "a", "--model", "m"], ["rm", "a", "--force"],
                 ["add", "a", s.url, "--model", "m", "--batch", "many"], ["ls", "--model", "m"], ["check", "a", "b"]):
        assert run(*args) == 2, args
        assert "usage: relic5 embedders" in capsys.readouterr().err
    assert run("add", "A b", s.url, "--model", "m", "--root", store) == 1
    assert run("add", "a", s.url, "--model", "m", "--batch", "0", "--root", store) == 1
    hub = tmp_path / "hub-url"
    hub.write_text("http://100.64.0.9:8795\n")
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(hub))
    assert run("add", "a", s.url, "--model", "m") == 2 and "the hub is not this machine" in capsys.readouterr().err
    hub.write_text("http://127.0.0.1:8795\n")
    monkeypatch.setenv("RELIC5_HUB_SSH", "another-account@" + os.uname().nodename)   # on this machine, and its list is there (#500)
    assert run("add", "a", s.url, "--model", "m") == 2 and "in another account of it" in capsys.readouterr().err
    assert s.seen == [] and not reg.exists()


def test_ls_as_json(serve, store, capsys):
    s = serve()
    E.add("a", s.url, "m", store)
    s.reply = (500, {}, b"x")
    assert run("ls", "--json") == 0
    [e] = json.loads(capsys.readouterr().out)
    assert e["name"] == "a" and e["up"] is False and e["down"] == "a answered 500: x" and e["problem"] is None


def test_one_that_was_taken_without_a_comparison_needs_one_when_the_store_has_vectors(serve, tmp_path, reg):
    """Two on a new hub: the first makes the vectors, and the second may be of another model."""
    from relic5 import embedders
    root = make_store(tmp_path / "new", have=0)
    one, two = serve(), serve(lambda ts: [vector(t, "another model") for t in ts])
    assert run("add", "one", one.url, "--model", "m", "--root", root) == 0 and run("add", "two", two.url, "--model", "m", "--root", root) == 0
    assert embedders.pick(root)[0]["name"] == "one"
    rows = [row(f"message {i} " + "about the hub and what it keeps " * 4, "2026-10-23T10:00:00.000Z") for i in range(30)]
    d = tmp_path / "new" / "vectors" / E.MODEL
    d.mkdir(parents=True)
    pq.write_table(pa.table({"key": [r["key"] for r in rows], "vector": pa.array([vector(r["text"]) for r in rows], pa.list_(pa.float32()))}), str(d / "s.parquet"))
    got, why = embedders.pick(root)
    assert got is None and "one was taken when the store had no vectors" in why and "two was taken when" in why
    assert run("check", "one", "--root", root) == 0 and run("check", "two", "--root", root) == 3
    assert embedders.pick(root)[0]["name"] == "one"


def test_a_store_where_few_texts_have_a_vector_is_enough_to_compare(serve, tmp_path):
    root = make_store(tmp_path / "few", n=5000, have=12)
    assert run("add", "good", serve().url, "--model", "m", "--root", root) == 0
    assert E.embedders()[0]["parity"]["n"] == 12
    assert run("add", "bad", serve(lambda ts: [vector(t, "x") for t in ts]).url, "--model", "m", "--root", root) == 3


def test_a_store_with_short_texts_only_can_be_compared(serve, tmp_path):
    root = str(tmp_path / "short")
    rows = [row(f"short {i}", f"2026-10-02T10:00:{i:02d}.000Z") for i in range(3)]
    write_parquet(os.path.join(root, "parts/m5/text/2026-10.parquet"), COLS, rows)
    from relic5 import autoembed as M
    E.add("a", serve().url, "m", root)
    M._publish(root, E.embedders()[0], [(r["key"], vector(r["text"])) for r in M._missing(root, set())[0]])
    assert E.check(E.embedders()[0], root)["parity"]["n"] == 3


def test_a_store_that_cannot_be_read_is_said_in_a_sentence(serve, tmp_path, capsys, monkeypatch):
    root = make_store(tmp_path / "broken")
    (tmp_path / "broken" / "vectors" / E.MODEL / "z.parquet").write_bytes(b"no parquet")
    assert run("add", "a", serve().url, "--model", "m", "--root", root) == 1
    assert "cannot be read to compare with it" in capsys.readouterr().err
    (tmp_path / "broken" / "vectors" / E.MODEL / "z.parquet").unlink()
    monkeypatch.setenv("RELIC5_DUCK_MEM", "8 gigs")
    assert run("add", "a", serve().url, "--model", "m", "--root", root) == 1


def test_an_answer_in_drops_ends_when_the_time_is_up(monkeypatch):
    """Each drop starts the socket's own timeout anew: with that alone, one byte now and then holds the hub for ever."""
    srv = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def drip():
        c, _ = srv.accept()
        with c:
            c.recv(65536)
            for part in (b"HTTP/1.1 200 OK\r\nContent-Length: 99999\r\n\r\n", *[b" "] * 200):
                if stop.wait(0.05):
                    return
                try:
                    c.sendall(part)
                except OSError:
                    return
    threading.Thread(target=drip, daemon=True).start()
    monkeypatch.setattr(E, "ASK_S", 0.6)
    e = E.Embedder(name="slow", url=f"http://127.0.0.1:{srv.getsockname()[1]}", api="ollama", model="m", batch=64, note="")
    t = time.monotonic()
    with pytest.raises(E.EmbedderError, match="slow does not answer at .* .not done after 0.6 s"):
        E.ask(e)
    assert time.monotonic() - t < 3
    stop.set()
    srv.close()
