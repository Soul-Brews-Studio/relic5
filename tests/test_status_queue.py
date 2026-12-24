"""/api/status says what the hub still has to index and embed by itself, and warns only when that does not go well (#447)."""
import json, os, subprocess, sys, time

import duckdb
import pytest

from relic5 import cli, doctor
from relic5 import queuestate as Q
from relic5.fts import search_dir
from relic5.parts import Parts
from relic5.status import status


def waits(root, **over):
    """The month warnings of a hub whose loop runs (this process), saw new parts a minute ago, and ran well before."""
    Q.note(root, "index", **{"loop": os.getpid(), "since": Q.utc(time.time() - 60), "error": None, "worker": None} | over)
    return [w for w in status(root)["warnings"] if w.startswith("month ") and "recap" not in w]


@pytest.fixture(autouse=True)
def seven_texts_wait(root, monkeypatch):
    p = os.path.join(search_dir(root), "vectors.json")
    os.makedirs(os.path.dirname(p))
    with open(p, "w") as f:
        json.dump({"at": "x", "models": {"made-up": {"2026-10": {"pending": 7, "at": "x"}}}}, f)
    monkeypatch.delenv("RELIC5_AUTO_INDEX", raising=False)
    monkeypatch.delenv("RELIC5_AUTO_INDEX_EVERY", raising=False)


def test_a_month_that_only_waits_its_turn_is_no_warning(root):
    assert waits(root) == []
    assert waits(root, since=Q.utc(time.time() - 7100)) == []
    assert waits(root, since=None) == []   # pushed a second ago: the loop has not looked yet
    q = status(root)["queue"]
    assert q["auto"] is True and q["index"]["months"] == ["2026-09", "2026-10"] and q["embed"]["pending"] == 7


def test_a_run_that_goes_on_is_said_and_is_no_warning(root):
    assert waits(root, worker=os.getpid()) == []
    assert status(root)["queue"]["index"]["running"] is True


def test_nothing_waits_after_an_index(root):
    last = {"at": Q.utc(), "seconds": 18.4, "rc": 0}
    Parts(root).index(duckdb.connect(), log=lambda s: None)
    # a `since` that was not taken away is no wait: no month needs an index
    assert waits(root, since="2026-12-01T00:00:00Z", last=last) == []
    q = status(root)["queue"]
    assert q["index"]["months"] == [] and q["index"]["since"] is None and q["index"]["last"] == last


def test_a_loop_that_is_off_or_gone_keeps_the_warning_and_says_so(root, monkeypatch):
    dead = subprocess.Popen([sys.executable, "-c", ""])
    dead.wait()
    for w in (waits(root, loop=None), waits(root, loop=dead.pid)):
        assert w == [f"month {m}: parts newer than its manifest; the hub's index loop is not running (run relic5 index)"
                     for m in ("2026-09", "2026-10")]
    monkeypatch.setenv("RELIC5_AUTO_INDEX", "0")
    assert waits(root)[1] == "month 2026-10: parts newer than its manifest; the hub's index loop is off (RELIC5_AUTO_INDEX=0) (run relic5 index)"


def test_a_failed_run_keeps_the_warning_with_its_error(root):
    w = waits(root, error="no space left on the disk " + "x" * 5000, last={"at": Q.utc(), "seconds": 2.0, "rc": 1})
    assert len(w) == 2 and "its manifest; the hub's last index failed: no space left on the disk xx" in w[0] and len(w[0]) < 400


def test_a_run_that_failed_after_its_manifests_is_a_warning_too(root):
    """Nothing is stale then, and a process that was killed wrote no line in the job log."""
    Parts(root).index(duckdb.connect(), log=lambda s: None)
    waits(root, error="the index was stopped by signal 9")
    said = [w for w in status(root)["warnings"] if "index failed" in w]
    assert said == ["the hub's last index failed: the index was stopped by signal 9 (run relic5 index)"]
    from relic5 import jobs
    jobs.emit(root, {"job": "index-1", "verb": "index", "state": "error", "at": Q.utc(), "message": "OSError: disk full"})
    said = [w for w in status(root)["warnings"] if "index failed" in w]   # once is enough
    assert len(said) == 1 and said[0].startswith("last index failed at")


def test_a_month_that_waits_twice_the_loops_time_is_a_warning(root, monkeypatch):
    since = Q.utc(time.time() - 7300)
    assert waits(root, since=since)[0] == \
        f"month 2026-09: parts newer than its manifest; it waits since {since}, longer than the hub's index loop should take (run relic5 index)"
    monkeypatch.setenv("RELIC5_AUTO_INDEX_EVERY", "0")   # at once: a run still needs its time
    assert waits(root) == [] and len(waits(root, since=Q.utc(time.time() - 700))) == 2


def test_a_broken_state_file_breaks_no_status(root):
    assert len(waits(root, since="yesterday")) == 2 and len(waits(root, since=5)) == 2
    with open(Q.path(root), "w") as f:
        f.write("{half")
    s = status(root)
    assert s["queue"]["auto"] is False and any("loop is not running" in w for w in s["warnings"])


def test_the_whole_answer_is_json_and_the_queue_costs_no_second_look(root, monkeypatch):
    looks = []
    real = Parts.stale
    monkeypatch.setattr(Parts, "stale", lambda self: looks.append(1) or real(self))
    waits(root)
    assert looks == [1] and json.loads(json.dumps(status(root)["queue"])) == status(root)["queue"]


def hub(root, **over):
    """A hub whose index is three hours old, as its status says it."""
    waits(root, **over)
    s = status(root)
    s["freshness"]["fts"]["age_s"] = 3 * 3600
    return {c["key"]: (c["level"], c["fix"]) for c in doctor.checks(s, "studio-box") if c["key"] in ("index", "vectors")}


def test_the_doctor_leaves_to_the_hub_what_the_hub_does_by_itself(root):
    old, by_hand = ("warning", "relic5 index --wait"), ("warning", "relic5 embed")
    assert hub(root) == {"index": ("ok", None), "vectors": by_hand}   # it indexes, and has no embedder
    Q.note(root, "embed", embedder="m6-ane")
    assert hub(root) == {"index": ("ok", None), "vectors": ("ok", None)}
    Q.note(root, "embed", error="m6-ane does not answer")
    assert hub(root, error="no space left") == {"index": old, "vectors": by_hand}
    for gone in ({"loop": None}, {"since": Q.utc(time.time() - 7300)}):
        assert hub(root, **gone)["index"] == old
    assert hub(root, since=None)["index"] == ("ok", None)   # pushed a moment ago: the loop has not looked yet


def test_pending_still_names_the_months_without_a_warning(root, monkeypatch, capsys):
    def said(s):
        monkeypatch.setattr(cli, "call", lambda path, args: s)
        cli._main(["pending"])
        return capsys.readouterr().out.splitlines()[0].split("; ")[1]
    waits(root)
    s = status(root)
    assert said(s) == "stale months: 2026-09, 2026-10"
    del s["queue"]   # an older hub
    assert said(s | {"warnings": ["month 2026-10: parts newer than its manifest (run relic5 index)"]}) == "stale months: 2026-10"
    Parts(root).index(duckdb.connect(), log=lambda s: None)
    assert said(status(root)) == "stale months: none"
