"""The shape that the parts of #442 agree on, and the file behind it."""
import os, subprocess, sys, threading

import pytest

from relic5 import queuestate as Q

KEYS = {"index": {"months", "also", "since", "running", "next_at", "last", "error", "held"},
        "embed": {"pending", "failed", "embedder", "running", "next_at", "last", "error", "held"}}


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    return p.pid


def test_every_key_is_there_before_anything_ran(tmp_path):
    v = Q.view(str(tmp_path), [], 0)
    assert v["auto"] is False and {k: set(v[k]) for k in KEYS} == KEYS
    assert v["index"]["months"] == [] and v["embed"]["pending"] == 0
    assert not os.path.exists(Q.path(str(tmp_path)))   # reading writes nothing


def test_auto_is_said_only_while_a_server_looks_after_it(tmp_path, monkeypatch):
    monkeypatch.delenv("RELIC5_AUTO_INDEX", raising=False)
    root = str(tmp_path)
    Q.note(root, "index", loop=dead_pid())
    assert Q.view(root, [], 0)["auto"] is False
    Q.note(root, "index", loop=os.getpid())
    assert Q.view(root, [], 0)["auto"] is True
    monkeypatch.setenv("RELIC5_AUTO_INDEX", "0")
    assert Q.view(root, [], 0)["auto"] is False


def test_a_note_keeps_the_other_fields_and_the_other_lane(tmp_path):
    root = str(tmp_path)
    Q.note(root, "index", since="2026-12-24T09:25:16Z", next_at="2026-12-24T10:25:51Z", worker=os.getpid(),
           loop=os.getpid())
    Q.note(root, "embed", embedder="m6-ane", error="m6-ane does not answer")
    Q.note(root, "index", last={"at": Q.utc(0), "seconds": 18.4, "rc": 0}, worker=None)
    v = Q.view(root, ["2026-12"], 31)
    assert v["index"] == {"months": ["2026-12"], "also": [], "since": "2026-12-24T09:25:16Z", "running": False, "next_at": "2026-12-24T10:25:51Z",
                          "last": {"at": "1970-01-01T00:00:00Z", "seconds": 18.4, "rc": 0}, "error": None, "held": None}
    assert v["embed"]["embedder"] == "m6-ane" and v["embed"]["pending"] == 31 and v["embed"]["error"] == "m6-ane does not answer"
    Q.note(root, "index", loop=None, error="an old one")   # the loop is off: its last error is nobody's any more
    assert Q.view(root, ["2026-12"], 31)["index"]["error"] is None and Q.view(root, [], 31)["embed"]["error"] is None
    done = Q.view(root, [], 0)   # nothing waits: no time since when, none when it goes on
    assert done["index"]["since"] is None and done["index"]["next_at"] is None


def test_an_index_that_went_down_with_its_server_is_an_error_until_the_next_one(tmp_path):
    """The manifests may be new and the search tables not: no month waits, the counts agree, and a search is old."""
    root = str(tmp_path)
    Q.note(root, "index", loop=os.getpid(), fails=1, worker=os.getpid(), error=None)
    assert Q.view(root, [], 0)["index"]["error"] is None   # it runs
    Q.note(root, "index", worker=dead_pid())
    assert "stopped before its end" in Q.view(root, [], 0)["index"]["error"]
    Q.note(root, "index", worker=None, fails=0)
    assert Q.view(root, [], 0)["index"]["error"] is None


def test_a_run_whose_process_died_is_not_running(tmp_path):
    Q.note(str(tmp_path), "embed", worker=dead_pid())
    assert Q.view(str(tmp_path), [], 5)["embed"]["running"] is False


def test_a_broken_file_is_an_empty_one(tmp_path):
    root = str(tmp_path)
    os.makedirs(os.path.dirname(Q.path(root)))
    for bad in ("{half", "[1]", ""):
        open(Q.path(root), "w").write(bad)
        assert Q.read(root) == {} and Q.view(root, [], 0)["auto"] is False
    Q.note(root, "index", error="x")
    assert Q.read(root) == {"index": {"error": "x"}}


def test_notes_at_the_same_time_lose_nothing(tmp_path):
    root = str(tmp_path)
    ts = [threading.Thread(target=lambda n=n: Q.note(root, Q.LANES[n % 2], **{f"f{n}": n})) for n in range(24)]
    [t.start() for t in ts]
    code = "import sys; from relic5 import queuestate as Q; [Q.note(sys.argv[1], 'embed', **{sys.argv[2] + str(n): n}) for n in range(10)]"
    ps = [subprocess.Popen([sys.executable, "-c", code, root, x]) for x in "ab"]
    [t.join() for t in ts]
    assert [p.wait() for p in ps] == [0, 0]
    d = Q.read(root)
    assert len(d["index"]) == 12 and len(d["embed"]) == 12 + 20


def test_only_the_two_lanes(tmp_path):
    with pytest.raises(ValueError):
        Q.note(str(tmp_path), "backup", error="x")


def test_how_often_for_lazy_pushes(monkeypatch):
    monkeypatch.delenv("RELIC5_AUTO_INDEX_EVERY", raising=False)
    assert Q.every() == 3600
    for v, want in (("900", 900), ("", 3600), ("often", 3600), ("-5", 0)):
        monkeypatch.setenv("RELIC5_AUTO_INDEX_EVERY", v)
        assert Q.every() == want
