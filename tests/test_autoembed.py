"""The hub gives texts their vectors by itself (#445): when it does (due), and that it does, with small HTTP servers."""
import json, os, signal, subprocess, sys, time

import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import autoembed as M
from relic5 import autoindex as A
from relic5 import embedders as E
from relic5 import jobs, vec
from relic5 import queuestate as Q
from relic5.parts import Parts
from test_embedders import dead, reg, serve, vector   # noqa: F401  (reg and serve are fixtures)

T = 1_790_000_000.0


def texts(root, month, n, word="message"):
    rows = [row(f"{word} {i} " + "about the hub and what it keeps " * 3, f"{month}-02T10:00:{i:02d}.000Z") for i in range(n)]
    write_parquet(os.path.join(root, f"parts/m5/text/{month}.parquet"), COLS, rows)


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """A small hub with 10 texts, indexed, and none has a vector."""
    root = str(tmp_path / "hub")
    texts(root, "2026-10", 10)
    monkeypatch.setattr(M, "BATCH", 4)
    monkeypatch.setattr(M, "BACK_S", 0.05)
    index(root)
    return root


def index(root):
    subprocess.run(A.command(root), check=True, capture_output=True)


def missing(root):
    with duckdb.connect() as con:
        return vec.missing(root, con, E.MODEL)["pending"]


def add(root, server, name="m6-ane"):
    return E.add(name, server.url, "m", root)


def lines(root, verb, state="start"):
    return [e for e in map(json.loads, open(jobs.log_path(root))) if e["verb"] == verb and e["state"] == state]


def table(root):
    """{name: rows} of the vector tables that a search would read."""
    import lancedb
    d = os.path.join(root, "index/_search")
    cur = json.load(open(os.path.join(d, "current.json")))
    return {k: lancedb.connect(os.path.join(d, p.split("/")[0])).open_table(k).count_rows() for k, p in cur.items() if k.startswith("vec_")}


# ---- when ----
def ev(state, at):
    return [{"job": "embed-a", "verb": "embed", "state": state, "at": Q.utc(at)}]


def test_when():
    assert M.due(0, True, [], T, 0.0) is None
    assert M.due(7, True, [], T, 0.0) == A.NOW              # after an index of the hub's own
    assert M.due(7, True, [], T, T - 5) == T + 10           # after one by hand: an older client embeds by itself, and says so
    assert M.due(7, True, ev("start", T - 3), T, 0.0) is None and M.due(7, True, ev("progress", T - 500), T, 0.0) is None
    assert M.due(7, True, ev("start", T - 700), T, 0.0) == A.NOW and M.due(7, True, ev("done", T - 1), T, 0.0) == A.NOW
    assert M.due(7, False, [], T, 0.0) is None              # the last run found nothing in this very count
    assert M.due(7, False, [], T, 0.0, 1, T - 10) == T + 50 and M.due(7, True, [], T, 0.0, 9, T - 10) == T + 590
    assert M.due(7, True, [], T, 0.0, 3, T - 600) == A.NOW and M.due(7, True, [], T, 0.0, 1, T + 9000) == A.NOW   # the clock was set back


# ---- the work ----
def test_many_batches_are_one_build_of_the_tables(hub, serve, reg):
    s = serve()
    add(hub, s)
    s.seen.clear()
    assert M.run(hub) == {"texts": 10, "embedder": "m6-ane"}
    assert missing(hub) == 0 and len(vec.shards(hub, E.MODEL)) == 3 and len(lines(hub, "index-vectors")) == 1
    assert table(hub) == {"vec_unsloth_embeddinggemma_300m_806f5f90_history": 10}
    got = duckdb.sql(f"SELECT key, vector FROM read_parquet({vec.shards(hub, E.MODEL)})").fetchall()
    want = {r[0]: vector(r[1]) for r in duckdb.sql(f"SELECT key, text FROM read_parquet('{hub}/parts/m5/text/*.parquet')").fetchall()}
    assert all(sum(a * b for a, b in zip(v, want[k])) > 0.999 for k, v in got) and len(got) == 10
    assert [e["done"] for e in lines(hub, "embed", "progress")] == [4, 8, 10]
    n = len(s.seen)
    assert M.run(hub) == {"texts": 0, "embedder": None} and len(s.seen) == n and len(lines(hub, "embed")) == 1   # nothing to do: no job


def test_newest_first_and_memory_notes_too(hub, serve, reg):
    p = os.path.join(hub, "parts/m5/memory/claude/p/memory/feedback_a.md")
    os.makedirs(os.path.dirname(p))
    with open(p, "w") as f:
        f.write("---\nname: a\ndescription: the hub\n---\nwhat we said about it")
    s = serve()
    add(hub, s)
    M.run(hub)
    texts(hub, "2026-11", 3, "newer")
    index(hub)
    assert M.marks(hub)["notes"] == 1 and sum(v["pending"] for w in M.marks(hub)["models"].values() for v in w.values()) == 3
    s.seen.clear()
    assert M.run(hub)["texts"] == 4
    assert M.marks(hub)["notes"] == 0 and any("what we said" in t for t in s.texts())


def test_one_bad_text_holds_up_nobody_and_is_passed_over_after_three_runs(hub, serve, reg):
    s = serve()
    add(hub, s)

    def picky(ts):
        if any(t.startswith("message 3 ") for t in ts):
            raise ValueError("no vector for this one")   # the server gives no answer at all
        return [vector(t) for t in ts]
    s.answer = picky
    assert M.run(hub)["texts"] == 9 and missing(hub) == 1 and list(M.failed(hub).values()) == [1]
    assert M.run(hub)["texts"] == 0 and M.run(hub)["texts"] == 0 and list(M.failed(hub).values()) == [3]
    s.seen.clear()
    assert M.run(hub)["texts"] == 0 and s.seen == []   # it is not asked for any more
    texts(hub, "2026-11", 3, "newer")
    assert M.run(hub)["texts"] == 3 and missing(hub) == 1
    os.remove(M.failed_path(hub))   # another embedder may do it
    s.answer = lambda ts: [vector(t) for t in ts]
    assert M.run(hub)["texts"] == 1 and missing(hub) == 0 and M.failed(hub) == {}


def test_an_embedder_that_fails_on_all_texts_blames_none_of_them(hub, serve, reg, monkeypatch):
    s = serve()
    add(hub, s)

    def only_a_word(ts):
        if any("about the hub" in t for t in ts):
            raise ValueError
        return [vector(t) for t in ts]
    s.answer = only_a_word
    with pytest.raises(E.EmbedderError, match="m6-ane answers, and could do none of the texts"):
        M.run(hub)
    monkeypatch.setattr(M, "BAD", 3)
    with pytest.raises(E.EmbedderError, match="could do none of 4 texts"):
        M.run(hub)
    assert M.failed(hub) == {} and missing(hub) == 10
    s.answer = lambda ts: [vector(t) for t in ts]
    M.run(hub)
    texts(hub, "2026-11", 2, "newer")                # now the store has texts to ask with: two are enough to tell
    s.answer = only_a_word
    with pytest.raises(E.EmbedderError, match="m6-ane does not answer"):
        M.run(hub)
    assert M.failed(hub) == {} and missing(hub) == 2


def test_many_bad_texts_hold_up_nobody(hub, serve, reg, monkeypatch):
    monkeypatch.setattr(M, "BAD", 2)
    s = serve()
    add(hub, s)
    M.run(hub)
    texts(hub, "2026-11", 9, "newer")
    s.answer = lambda ts: (_ for _ in ()).throw(ValueError) if any(t.startswith("newer") and int(t.split()[1]) < 7 for t in ts) else [vector(t) for t in ts]
    assert M.run(hub)["texts"] == 2 and missing(hub) == 7 and sorted(M.failed(hub).values()) == [1] * 7


def test_a_text_that_brings_the_embedder_down_for_a_moment_is_found(hub, serve, reg, monkeypatch):
    s = serve()
    add(hub, s)
    M.run(hub)
    texts(hub, "2026-11", 4, "newer")
    monkeypatch.setattr(M, "BACK_S", 0.3)
    down = [0.0]

    def fragile(ts):
        if any(t.startswith("newer 2 ") for t in ts):
            down[0] = time.time() + 0.2
        if time.time() < down[0]:
            raise ConnectionError
        return [vector(t) for t in ts]
    s.answer = fragile
    assert M.run(hub)["texts"] == 3 and missing(hub) == 1 and list(M.failed(hub).values()) == [1]


def test_what_is_not_done_in_time_is_left_for_the_next_run(hub, serve, reg, monkeypatch):
    s = serve()
    add(hub, s)
    e = E.embedders()[0]
    w = M.Work(hub, e, time.monotonic() - 1)
    n = len(s.seen)
    assert w.vectors([{"key": "k", "text": "t"}]) == [] and w.bad == set() and len(s.seen) == n


def test_one_that_is_taken_off_the_list_in_the_middle_stops(hub, serve, reg):
    s = serve()
    add(hub, s)

    def last(ts):
        if any("message" in t for t in ts) and E.embedders():
            E.remove("m6-ane")
        return [vector(t) for t in ts]
    s.answer = last
    with pytest.raises(E.EmbedderError, match="m6-ane was taken off the list"):
        M.run(hub)
    assert missing(hub) == 6


def test_the_second_of_the_list_is_compared_before_it_is_used(hub, serve, reg):
    a, b = serve(), serve()
    add(hub, a, "a")
    M.run(hub)
    E.check(E.embedders()[0], hub)
    add(hub, b, "b")
    d = json.loads(reg.read_text())
    d["embed"][0]["url"] = d["embed"][0]["parity"]["url"] = dead()
    d["embed"][1]["parity"]["at"] = Q.utc(time.time() - 30 * 86400)
    reg.write_text(json.dumps(d))
    b.answer = lambda ts: [vector(t, "another model") for t in ts]
    texts(hub, "2026-11", 2, "newer")
    with pytest.raises(E.EmbedderError, match="a does not answer.*; b makes other vectors"):
        M.run(hub)
    assert missing(hub) == 2


def test_bad_texts_are_written_down_also_when_the_run_ends_with_an_error(hub, serve, reg):
    s = serve()
    add(hub, s)

    def bad_and_gone(ts):
        if any(t.startswith("message 9 ") for t in ts) or any(t.startswith(f"message {i} ") for i in range(3) for t in ts):
            raise ConnectionError
        if s.gone:
            raise ConnectionError
        return [vector(t) for t in ts]
    s.gone, s.answer = False, bad_and_gone
    assert M.run(hub)["texts"] == 6 and sorted(M.failed(hub).values()) == [1] * 4
    d = M.failed(hub)
    texts(hub, "2026-11", 2, "newer")
    s.gone = True
    with pytest.raises(E.EmbedderError):
        M.run(hub)
    assert M.failed(hub) == d


def test_one_that_goes_away_in_the_middle_loses_nothing(hub, serve, reg):
    s = serve()
    add(hub, s)
    s.seen.clear()

    def twice(ts):
        if len(s.seen) > 3:   # a word for the comparison, and two batches
            raise ConnectionError
        return [vector(t) for t in ts]
    s.answer = twice
    with pytest.raises(E.EmbedderError, match="m6-ane does not answer"):
        M.run(hub)
    assert missing(hub) == 2 and sum(table(hub).values()) == 8   # what was done can be found
    s.answer = lambda ts: [vector(t) for t in ts]
    assert M.run(hub)["texts"] == 2 and missing(hub) == 0 and sum(table(hub).values()) == 10


def test_vectors_without_tables_get_them_though_nothing_is_missing(hub, serve, reg, monkeypatch):
    """A run that was stopped between its last batch and the tables."""
    add(hub, serve())
    with monkeypatch.context() as m:
        m.setattr(M.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            M.run(hub)
    assert missing(hub) == 0 and table(hub) == {}
    assert M.run(hub)["texts"] == 0 and sum(table(hub).values()) == 10


def test_it_is_compared_again_after_a_day_and_after_the_first_vectors(hub, serve, reg):
    s = serve()
    assert add(hub, s)["parity"]["n"] == 0   # a new hub: nothing to compare with
    M.run(hub)
    texts(hub, "2026-11", 2, "newer")
    assert M.run(hub)["texts"] == 2 and E.embedders()[0]["parity"]["n"] == 10   # it went on by itself, compared
    d = json.loads(reg.read_text())
    d["embed"][0]["parity"]["at"] = Q.utc(time.time() - 90000)
    reg.write_text(json.dumps(d))
    s.answer = lambda ts: [vector(t, "another model") for t in ts]
    texts(hub, "2026-12", 2, "newest")
    with pytest.raises(E.EmbedderError, match="m6-ane makes other vectors than the store's"):
        M.run(hub)
    assert missing(hub) == 2


def test_one_that_was_never_compared_and_is_off_now_is_said_to_be_off(hub, serve, reg):
    s = serve()
    add(hub, s)                                      # before the first vectors
    M.run(hub)
    d = json.loads(reg.read_text())
    d["embed"][0]["parity"] |= {"n": 0, "p05": None}
    d["embed"][0]["url"] = d["embed"][0]["parity"]["url"] = dead()
    reg.write_text(json.dumps(d))
    texts(hub, "2026-11", 2, "newer")
    with pytest.raises(E.EmbedderError, match="m6-ane does not answer"):
        M.run(hub)


# ---- the lane ----
def lane(root):
    return Q.view(root, [], 0 if not M.marks(root).get("models") else missing(root))["embed"]


def test_after_an_index_without_anyone_asking(tmp_path, serve, reg):
    root = str(tmp_path / "hub")
    texts(root, "2026-10", 6)
    jobs.emit(root, {"job": "push-a", "verb": "push", "state": "done", "at": Q.utc()})
    s = serve()
    ix, em = A.AutoIndex(root), M.AutoEmbed(root)
    em.wake = ix.ended
    assert em.look() is False                       # no embedder: nothing to say, and no error
    assert (lane(root)["embedder"], lane(root)["error"]) == (None, None)
    Parts(root).stale()
    os.makedirs(os.path.join(root, "index"), exist_ok=True)
    add(root, s)
    assert ix.look() is True and ix.ended.is_set() and em.nap() is True and not ix.ended.is_set()
    assert em.look(own=True) is True
    q = lane(root)
    assert missing(root) == 0 and sum(table(root).values()) == 6
    assert (q["embedder"], q["error"], q["running"], q["last"]["rc"], q["last"]["texts"]) == ("m6-ane", None, False, 0, 6)
    n = len(s.seen)
    assert em.look(own=True) is False and em.look() is False and len(s.seen) == n   # rest
    texts(root, "2026-11", 2, "newer")
    index(root)                                      # by hand: whoever did it may embed by himself
    assert em.look() is False and lane(root)["next_at"] and missing(root) == 2
    assert em.look(time.time() + M.BY_HAND + 1) is True and missing(root) == 0


def test_one_that_is_off_and_comes_back_is_used_without_a_restart(hub, serve, reg):
    add(hub, serve())
    d = json.loads(reg.read_text())
    good, off = d["embed"][0]["url"], dead()
    d["embed"][0]["url"] = d["embed"][0]["parity"]["url"] = off
    reg.write_text(json.dumps(d))
    em = M.AutoEmbed(hub)
    assert em.look(own=True) is True
    q = Q.read(hub)["embed"]
    assert q["error"].startswith(f"m6-ane does not answer at {off}") and q["last"]["rc"] == M.NO_EMBEDDER and q["fails"] == 1
    assert lines(hub, "embed") == []                 # one that is off for days does not fill the job log
    assert em.look() is False and Q.read(hub)["embed"]["next_at"]
    again = M.AutoEmbed(hub)                          # nor does a restart ask at once
    assert again.look() is False and again.error == q["error"]
    d["embed"][0]["url"] = d["embed"][0]["parity"]["url"] = good
    reg.write_text(json.dumps(d))
    assert again.look(time.time() + 61) is True and missing(hub) == 0
    assert (Q.read(hub)["embed"]["error"], Q.read(hub)["embed"]["fails"]) == (None, 0)


def test_a_run_that_is_killed_is_taken_up_again(hub, serve, reg):
    s = serve()
    add(hub, s)
    s.answer = lambda ts: time.sleep(0.4) or [vector(t) for t in ts]
    code = "import sys; from relic5 import autoembed as M; M.BATCH = 2; M.main(sys.argv[1])"
    p = subprocess.Popen([sys.executable, "-c", code, hub], stdout=subprocess.DEVNULL)
    until = time.time() + 20
    while not vec.shards(hub, E.MODEL) and time.time() < until:
        time.sleep(0.02)
    p.send_signal(signal.SIGKILL)
    p.wait()
    left = missing(hub)
    assert 0 < left < 10 and table(hub) == {}
    s.answer = lambda ts: [vector(t) for t in ts]
    [job] = lines(hub, "embed")
    assert jobs.died(job) and M.due(7, True, [job | {"host": "elsewhere"}], time.time(), 0.0) is None   # of another machine nobody knows
    assert M.AutoEmbed(hub).look(own=True) is True
    assert missing(hub) == 0 and sum(table(hub).values()) == 10


def test_tables_that_were_not_finished_are_built_though_an_index_counts_nothing_missing(hub, serve, reg, monkeypatch):
    add(hub, serve())
    with monkeypatch.context() as m:
        m.setattr(M.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            M.run(hub)
    index(hub)                                       # it counts texts without a vector: none
    em = M.AutoEmbed(hub)
    assert sum(v["pending"] for w in M.marks(hub)["models"].values() for v in w.values()) == 0 and table(hub) == {}
    assert em.look(own=True) is True and sum(table(hub).values()) == 10 and em.look(own=True) is False
    f = vec.shards(hub, E.MODEL)[0]
    os.utime(f, (time.time() + 9000,) * 2)           # from a machine whose clock is ahead: not a reason to build for ever
    assert em.look(own=True) is False


def test_it_leaves_the_texts_to_an_older_client_whose_index_runs_already(hub, serve, reg):
    add(hub, serve())
    jobs.emit(hub, {"job": "index-client", "verb": "index", "state": "start", "at": Q.utc()})
    em = M.AutoEmbed(hub)
    assert em.look(own=True) is False and Q.read(hub)["embed"]["next_at"]
    jobs.emit(hub, {"job": "index-client", "verb": "index", "state": "done", "at": Q.utc()})
    assert em.look(own=True) is True


def test_a_worker_of_an_earlier_server_that_is_gone_is_not_running(hub, serve, reg):
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    Q.note(hub, "embed", worker=p.pid)
    M.AutoEmbed(hub).look()
    assert Q.read(hub)["embed"]["worker"] is None


def test_texts_that_cannot_be_done_do_not_start_it_again_and_again(hub, serve, reg):
    s = serve()
    add(hub, s)
    s.answer = lambda ts: (_ for _ in ()).throw(ValueError) if any("message 3 " in t for t in ts) else [vector(t) for t in ts]
    em = M.AutoEmbed(hub)
    assert em.look(own=True) is True and em.look() is False
    q = Q.view(hub, [], 1)["embed"]
    assert (q["pending"], q["failed"], q["error"]) == (0, 1, None)


def test_new_texts_are_not_hidden_by_old_failures(hub, serve, reg):
    s = serve()
    add(hub, s)
    M.run(hub)
    rfs_failed = M.failed_path(hub)
    with open(rfs_failed, "w") as f:
        json.dump({f"gone-{i}": 1 for i in range(4)}, f)   # they got their vectors by hand since
    texts(hub, "2026-11", 3, "newer")
    index(hub)
    assert M.AutoEmbed(hub).look(own=True) is True and missing(hub) == 0 and M.failed(hub) == {}


def test_a_new_hub_whose_first_index_held_no_text_goes_on(hub, serve, reg):
    add(hub, serve())
    em = M.AutoEmbed(hub)
    em.none = M.waiting(hub)                         # it looked, and there was nothing
    assert em.look(own=True) is False
    texts(hub, "2026-11", 3, "newer")
    index(hub)
    assert em.look(own=True) is True and missing(hub) == 0


def test_tables_that_fail_are_tried_less_and_less_often(hub):
    assert M.due(7, True, [], T, 0.0, 9, T - 10, M.DEAR) == T + 3590


def test_tables_that_cannot_be_built_say_why(hub, serve, reg):
    add(hub, serve())
    os.makedirs(os.path.join(hub, "index/_search/shard_months.json"))   # a folder where it wants to write a file
    em = M.AutoEmbed(hub)
    assert em.look(own=True) is True
    q = Q.read(hub)["embed"]
    assert "IsADirectoryError" in q["error"] and "CalledProcessError" not in q["error"] and q["fails"] == 1
    assert missing(hub) == 0 and table(hub) == {}
    os.rmdir(os.path.join(hub, "index/_search/shard_months.json"))
    assert em.look() is False and em.look(time.time() + 61) is True and sum(table(hub).values()) == 10 and Q.read(hub)["embed"]["error"] is None


def test_a_broken_list_is_said_and_nothing_runs(hub, reg):
    os.makedirs(os.path.dirname(reg), exist_ok=True)
    reg.write_text("{half")
    em = M.AutoEmbed(hub)
    assert em.look(own=True) is False and "cannot be read" in Q.read(hub)["embed"]["error"]
    reg.write_text('{"embed": []}')
    assert em.look() is False and Q.read(hub)["embed"]["error"] is None


def test_both_lanes_start_beside_the_server(hub, monkeypatch):
    began = []
    monkeypatch.setenv("RELIC5_WARM", "1")
    monkeypatch.setattr(A.Lane, "loop", lambda self: began.append(self))
    A.keep_indexed(hub).join(5)
    until = time.time() + 5
    while len(began) < 2 and time.time() < until:
        time.sleep(0.01)
    by = {x.name: x for x in began}
    assert set(by) == {"index", "embed"} and by["embed"].wake is by["index"].ended
