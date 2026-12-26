"""The hub indexes by itself what a push brought (#443): when it does (decide), and that it does, against real stores."""
import json, os, signal, subprocess, sys, time, types

import pytest

from conftest import COLS, row, write_parquet
from relic5 import autoindex as A
from relic5 import jobs
from relic5 import queuestate as Q
from relic5.parts import Parts

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = 1_790_000_000.0
HOUR = 3600.0


def ev(verb, state, at, job="a", **kw):
    return {"job": f"{verb}-{job}", "verb": verb, "state": state, "at": Q.utc(at), **kw}


def push(at, job="a", lazy=False, state="done"):
    mark = {"lazy": True} if lazy else {}
    return [ev("push", "start", at - 5, job, **mark)] + ([ev("push", state, at, job, **mark)] if state != "start" else [])


def index(at, job="i", state="done"):
    begun = [ev("index", "start", at - 20, job), ev("index", "progress", at - 10, job)]
    return begun + ([ev("index", state, at, job)] if state != "start" else [])


def plan(events, now=T, waits=True, every=HOUR, **kw):
    return A.decide(waits, events, now, every, **kw)


# ---- when ----
def test_nothing_waits_nothing_to_do():
    assert plan(index(T - 9000) + push(T - 10), waits=False) is None


def test_at_once_after_a_normal_push():
    assert plan(index(T - 60) + push(T - 10)) == A.NOW


def test_not_while_a_push_runs_and_not_for_ever_when_it_died():
    log = index(T - 9000) + push(T - 60, "whole") + push(T, "going on", state="start")
    assert plan(log) is None
    assert plan(log, now=T + 590) is None
    assert plan(log, now=T + 600) == A.NOW
    ahead = index(T - 9000) + push(T + 9000, state="start")   # from a machine whose clock is hours off: not believed
    assert plan(ahead) == A.NOW


def test_a_push_of_this_machine_whose_process_is_gone_is_not_waited_for():
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    host = os.uname().nodename.split(".")[0]   # as `hostname -s` gives it
    log = index(T - 9000) + [e | {"host": host, "pid": p.pid} for e in push(T, state="start")]
    assert plan(log) == A.NOW
    assert plan(index(T - 9000) + [e | {"host": host, "pid": os.getpid()} for e in push(T, state="start")]) is None


def test_a_lazy_push_waits_for_its_hour():
    log = index(T - 600) + push(T - 300, "b", lazy=True) + push(T - 10, "c", lazy=True)
    assert plan(log) == T - 600 + HOUR
    assert plan(log, now=T - 600 + HOUR) == A.NOW
    assert plan(log, every=300.0) == A.NOW and plan(log, every=0.0) == A.NOW
    assert plan(push(T - 10, lazy=True)) == A.NOW   # no index that anybody knows of


def test_one_normal_push_among_lazy_ones_is_enough():
    lazy = push(T - 300, "b", lazy=True), push(T - 10, "d", lazy=True)
    assert plan(index(T - 600) + lazy[0] + push(T - 100, "c") + lazy[1]) == A.NOW
    assert plan(index(T - 9000, "h") + push(T - 700, "c") + index(T - 600) + lazy[0] + lazy[1]) == T - 600 + HOUR   # that one is in


def test_a_lazy_push_that_failed_or_died_is_still_a_lazy_one():
    assert plan(index(T - 600) + push(T - 10, lazy=True, state="error")) == T - 600 + HOUR
    assert plan(index(T - 1200) + push(T - 700, lazy=True, state="start")) == T - 1200 + HOUR
    assert plan(index(T - 1200) + push(T - 700, state="start")) == A.NOW
    assert plan(push(T - 9000, "x", state="start") + index(T - 1200) + push(T - 10, lazy=True)) == T - 1200 + HOUR   # died before it


def test_a_push_that_landed_while_an_index_ran_counts_as_new():
    start, *rest = index(T - 600)
    assert plan([start] + push(T - 610, "b") + rest + push(T - 10, "c", lazy=True)) == A.NOW


def test_the_order_of_the_lines_counts_and_not_the_clock_of_the_machine_that_pushed():
    assert plan(index(T - 600) + push(T - 4000, lazy=True)) == T - 600 + HOUR   # an hour behind; after the index all the same
    assert plan(push(T - 5) + index(T - 600) + push(T - 10, "b", lazy=True)) == T - 600 + HOUR


def test_parts_that_came_without_a_push_count_as_normal():
    assert plan(index(T - 60)) == A.NOW and plan([]) == A.NOW


def test_a_failure_is_tried_again_later_and_later():
    for fails, wait in ((1, 60), (2, 300), (3, 900), (4, 3600), (50, 3600)):
        log = index(T, state="error") + push(T + 5)
        assert plan(log, now=T + 1, fails=fails, tried=T) == T + wait
        assert plan(log, now=T + wait, fails=fails, tried=T) == A.NOW
    assert plan([], fails=2, tried=T + 90_000) == A.NOW   # the clock was set back a day: do not wait for it


def test_an_index_that_did_not_end_is_done_again_though_only_lazy_pushes_came():
    for state in ("start", "error"):
        log = index(T - 900, "h") + push(T - 300, lazy=True) + index(T - 200, state=state)
        assert plan(log) == A.NOW and A.open_index(log)
        assert A.open_index(log + index(T - 100, "j")) is None


def test_lines_without_a_time_stop_nothing():
    odd = [{"job": "push-x", "verb": "push"}, {"job": "push-y", "verb": "push", "state": "start", "at": "yesterday"},
           {"job": "push-z", "verb": "push", "state": "start", "at": None}]
    assert plan(index(T - 60) + odd) == A.NOW


def test_the_error_is_the_exception_and_not_its_traceback():
    out = ('index 2026-12: text 3\nTraceback (most recent call last):\n  File "x.py", line 1, in f\n    g()\n    ~^^\n'
           'OSError: No space left on device\n')
    assert A.why(1, out) == "the index failed (exit 1): OSError: No space left on device"
    assert A.why(2, "one\nthe last line\n\n") == "the index failed (exit 2): the last line"
    assert A.why(-9, "") == "the index was stopped by signal 9"


# ---- that it does ----
def emit(root, *events):
    for e in events:
        jobs.emit(root, e)


def runs(root):
    return [e for e in map(json.loads, open(jobs.log_path(root))) if e["verb"] == "index" and e["state"] == "start"]


def lane(root):
    return Q.view(root, Parts(root).stale(), 0)["index"]


def fake(monkeypatch, body):
    """An index that does `body` in its place: a process that writes its job as the real one does, without the tables."""
    code = ("import os, sys, time\nfrom relic5 import cli, jobs\nfrom relic5.parts import Parts\nimport duckdb\nroot = sys.argv[1]\n"
            "with jobs.job(root, 'index'):\n" + "".join(f"    {ln}\n" for ln in body.splitlines()))
    monkeypatch.setattr(A, "command", lambda root: [sys.executable, "-c", code, root])


GOOD = "Parts(root).index(duckdb.connect())"


def test_a_push_of_three_files_is_one_index_and_then_there_is_rest(root):
    now = time.time()
    a = A.AutoIndex(root)
    emit(root, *push(now, state="start"))
    assert a.look() is False and not os.path.exists(os.path.join(root, "index/_search/current.json"))   # it is still coming
    assert lane(root)["since"] and lane(root)["next_at"] is None
    emit(root, *push(now)[1:])
    assert a.look() is True and a.look() is False
    assert len(runs(root)) == 1 and Parts(root).stale() == []
    assert "prose_history" in json.load(open(os.path.join(root, "index/_search/current.json")))
    q = Q.read(root)["index"]
    assert q["last"]["rc"] == 0 and q["last"]["seconds"] > 0 and q["loop"] == os.getpid()
    assert (q["worker"], q["error"], q["since"], q["next_at"], q["fails"]) == (None, None, None, None, 0)


def test_a_lazy_push_waits_and_a_normal_one_after_it_does_not(root, monkeypatch):
    fake(monkeypatch, GOOD)
    now = time.time()
    a = A.AutoIndex(root)
    assert a.look()
    write_parquet(os.path.join(root, "parts/m5/text/2026-11.parquet"), COLS, [row("new", "2026-11-02T09:00:00.000Z")])
    emit(root, *push(now, "b", lazy=True))
    assert not a.look() and lane(root)["months"] == ["2026-11"]
    assert now + HOUR - 5 < A._at({"at": lane(root)["next_at"]}) < now + HOUR + 60
    seen = os.stat(Q.path(root)).st_mtime_ns
    assert not a.look() and os.stat(Q.path(root)).st_mtime_ns == seen   # nothing new to say, nothing written
    emit(root, *push(now, "c"))
    assert a.look() and Parts(root).stale() == [] and len(runs(root)) == 2


def test_a_failing_index_is_not_repeated_in_a_tight_loop_nor_by_a_restart(root, monkeypatch):
    fake(monkeypatch, GOOD + "\nraise OSError('No space left on device')")   # as it does: manifests first, then the tables
    a = A.AutoIndex(root)
    assert a.look() and Parts(root).stale() == []   # nothing is stale any more, and the search is old
    for again in (a, A.AutoIndex(root)):
        assert [again.look() for _ in range(5)] == [False] * 5
    assert len(runs(root)) == 1
    q = Q.read(root)["index"]
    assert q["error"] == "the index failed (exit 1): OSError: No space left on device" and q["last"]["rc"] == 1 and q["next_at"]
    assert a.look(time.time() + 61) and not a.look(time.time() + 61) and Q.read(root)["index"]["fails"] == 2
    fake(monkeypatch, GOOD)
    assert a.look(time.time() + 301) and not a.look()
    assert Q.read(root)["index"]["error"] is None and Q.read(root)["index"]["fails"] == 0


def test_an_index_that_changes_nothing_counts_as_a_failure(root, monkeypatch):
    fake(monkeypatch, "pass")
    a = A.AutoIndex(root)
    assert a.look() and not a.look() and len(runs(root)) == 1
    assert "2026-09, 2026-10 still differs" in lane(root)["error"] and lane(root)["next_at"]


def test_no_process_to_be_had_is_a_failure_too(root, monkeypatch):
    monkeypatch.setattr(A, "command", lambda root: [os.path.join(root, "no-such-program")])
    a = A.AutoIndex(root)
    assert a.look() and not a.look() and "FileNotFoundError" in lane(root)["error"]


def test_it_runs_with_a_lower_priority(root, monkeypatch):
    fake(monkeypatch, GOOD)
    asked = []
    monkeypatch.setattr(A.os, "setpriority", lambda *a: asked.append(a))   # the tests may run with a low one themselves
    assert A.AutoIndex(root).look() and asked == [(os.PRIO_PROCESS, runs(root)[0]["pid"], 10)]


def wait_for(what, secs=20):
    end = time.time() + secs
    while not what():
        assert time.time() < end, "it did not come"
        time.sleep(0.05)


def test_a_server_that_was_stopped_in_the_middle_takes_the_work_up_again(root):
    """The server dies at once while its index has the manifests written and the tables not: that index lives on and holds
    the lock. The next server waits for it, and when it dies as well, does the work itself."""
    server = f"""
import sys
from relic5 import autoindex as A
code = '''import fcntl, os, sys, time
import duckdb
from relic5 import jobs
from relic5.parts import Parts
root = sys.argv[1]
os.makedirs(root + "/index/_search", exist_ok=True)
f = open(root + "/index/_search/.lock", "w")
fcntl.flock(f, fcntl.LOCK_EX)
with jobs.job(root, "index") as j:
    Parts(root).index(duckdb.connect())
    j.progress(message="manifests")
    time.sleep(60)'''
A.command = lambda root: [sys.executable, "-c", code, root]
A.AutoIndex({root!r}).look()
"""
    p = subprocess.Popen([sys.executable, "-c", server])
    left = None
    try:
        log = jobs.log_path(root)
        wait_for(lambda: os.path.exists(log) and '"message": "manifests"' in open(log).read())
        left = runs(root)[0]["pid"]
        wait_for(lambda: lane(root)["running"])
        p.kill()
        p.wait()
        a, later = A.AutoIndex(root), time.time() + 61
        assert a.look() is False and a.look(later) is False   # the lock is held
        assert lane(root)["running"] is True and len(runs(root)) == 1
    finally:
        p.kill()
        if left:
            os.kill(left, signal.SIGKILL)
    wait_for(lambda: not a.locked())
    assert Parts(root).stale() == [] and not os.path.exists(os.path.join(root, "index/_search/current.json"))
    assert a.look() is False                 # it may have been the index that took the server down: a minute first
    assert a.look(later) is True             # and now the real one
    assert "prose_history" in json.load(open(os.path.join(root, "index/_search/current.json"))) and a.look() is False


def test_it_waits_for_an_index_that_somebody_else_started(root, monkeypatch):
    import fcntl
    fake(monkeypatch, GOOD)
    a = A.AutoIndex(root)
    assert a.locked() is False   # no index yet, no lock file
    os.makedirs(os.path.join(root, "index/_search"))
    with open(os.path.join(root, "index/_search/.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert a.look() is False and not os.path.exists(jobs.log_path(root))
        import duckdb
        with jobs.job(root, "index"):
            Parts(root).index(duckdb.connect())
            assert a.look() is False and lane(root)["running"] is True
    assert a.look() is False and lane(root)["running"] is False and len(runs(root)) == 1   # that one did it all


def test_notes_that_came_without_a_month_file_are_indexed_too(root, monkeypatch):
    """No manifest tells them: a push of a memory note alone was found by nobody until the next month file came (#442)."""
    from relic5 import fts
    a, now = A.AutoIndex(root), time.time()
    assert a.look() and not a.look()
    p = os.path.join(root, "parts/m5/memory/claude/p/memory/feedback_a.md")
    os.makedirs(os.path.dirname(p))
    with open(p, "w") as f:
        f.write("---\nname: a\ndescription: the hub\n---\nwhat we said")
    looks, real = [], fts.unseen
    monkeypatch.setattr(fts, "unseen", lambda r: looks.append(1) or real(r))
    assert a.look() is False and looks == []   # the files are looked at after a push only
    emit(root, *push(now, "n", lazy=True))
    assert a.look() is False and a.look() is False and looks == [1]
    assert lane(root)["also"] == ["memory"] and lane(root)["months"] == [] and lane(root)["next_at"]
    emit(root, *push(now, "o"))
    assert a.look() is True and a.look() is False and lane(root)["also"] == [] and len(looks) == 2
    assert "memory_history" in json.load(open(os.path.join(root, "index/_search/current.json"))) and fts.unseen(root) == []
    emit(root, *push(now, "q"))   # one that brought nothing
    assert a.look() is False and len(runs(root)) == 2


def test_after_a_second_server_on_the_same_store_the_first_one_is_the_loop_again(root):
    a = A.AutoIndex(root)
    Parts(root).index(__import__("duckdb").connect())
    a.look()
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    Q.note(root, "index", loop=gone.pid)
    assert Q.view(root, [], 0)["auto"] is False
    a.look()
    assert Q.view(root, [], 0)["auto"] is True


def own_sleep(monkeypatch, nap):
    """autoindex alone sleeps by nap. A loop of the hub that an earlier test left in this process would take a nap that is
    counted here, and the loop under test never ended (#510)."""
    monkeypatch.setattr(A, "time", types.SimpleNamespace(**{**vars(time), "sleep": nap}))


def test_a_run_that_breaks_off_keeps_its_reason_until_the_next_try(root, monkeypatch):
    class Stop(BaseException):
        pass
    a, naps = A.AutoIndex(root), []

    def nap(s):
        naps.append(s)
        if len(naps) == 4:
            raise Stop
    own_sleep(monkeypatch, nap)
    monkeypatch.setattr(A.tempfile, "TemporaryFile", lambda: (_ for _ in ()).throw(OSError("no space for a temp file")))
    with pytest.raises(Stop):
        a.loop()
    q = Q.read(root)["index"]
    assert "no space for a temp file" in q["error"] and q["fails"] == 1 and q["next_at"]   # looked three times, tried once


def test_it_waits_for_memory_where_the_machine_has_other_work_but_not_for_ever(root, monkeypatch):
    from relic5 import hubmem
    fake(monkeypatch, GOOD)
    now, free = time.time(), [3 * 10**9]
    monkeypatch.setattr(hubmem, "available", lambda: free[0])
    monkeypatch.setenv("RELIC5_AUTO_INDEX_FREE", "6GB")
    a = A.AutoIndex(root)
    assert a.look(now) is False and a.look(now + 1800) is False and not os.path.exists(jobs.log_path(root))
    assert lane(root)["held"] == "it waits for memory: 3 GB are free, and it begins with 6 GB, or after an hour"
    free[0] = 7 * 10**9
    assert a.look(now + 1810) is True and lane(root)["held"] is None and Q.read(root)["index"]["held"] is None
    write_parquet(os.path.join(root, "parts/m5/text/2026-11.parquet"), COLS, [row("new", "2026-11-02T09:00:00.000Z")])
    free[0] = 3 * 10**9
    assert a.look(now + 1900) is False and a.look(now + 1900 + A.HELD) is True   # a small machine may never have so much
    write_parquet(os.path.join(root, "parts/m5/text/2026-11.parquet"), COLS, [row("newer", "2026-11-03T09:00:00.000Z")])
    monkeypatch.delenv("RELIC5_AUTO_INDEX_FREE")
    assert a.look() is True   # nobody asked for it


def test_an_error_in_one_look_does_not_end_the_loop(root, monkeypatch):
    class Stop(BaseException):
        pass
    a, naps, bad = A.AutoIndex(root), [], [OSError("the disk is away")]

    def nap(s):
        naps.append(s)
        if len(naps) == 2:
            assert "the disk is away" in Q.read(root)["index"]["error"]
        if len(naps) == 3:
            raise Stop
    own_sleep(monkeypatch, nap)
    real = a.parts.stale
    monkeypatch.setattr(a.parts, "stale", lambda: (_ for _ in ()).throw(bad.pop()) if bad else real())
    monkeypatch.setattr(a, "run", lambda stale: None)
    with pytest.raises(Stop):
        a.loop()
    assert naps == [10, 10, 10] and Q.read(root)["index"]["error"] is None


def test_a_broken_log_and_a_broken_queue_file_stop_nothing(root):
    os.makedirs(os.path.join(root, "logs"))
    open(Q.path(root), "w").write('{"index": [1]}')
    open(jobs.log_path(root), "w").write('{"job": "push-x", "verb"\n[1]\n7\n{"verb": "push"}\n{"job": 4, "verb": "index"}\n')
    a = A.AutoIndex(root)
    assert a.events() == [] and a.fails == 0


def test_where_it_starts_and_where_not(root, monkeypatch):
    started = []
    monkeypatch.setattr(A.AutoIndex, "loop", lambda self: started.append(self.root))
    monkeypatch.delenv("RELIC5_AUTO_INDEX", raising=False)
    assert A.keep_indexed(root) is None           # RELIC5_WARM=0: a test
    monkeypatch.setenv("RELIC5_WARM", "1")
    monkeypatch.setenv("RELIC5_AUTO_INDEX", "0")
    assert A.keep_indexed(root) is None
    monkeypatch.delenv("RELIC5_AUTO_INDEX")
    json.dump({"of": "white"}, open(os.path.join(root, "COPY.json"), "w"))
    assert A.keep_indexed(root) is None and started == [] and not os.path.exists(Q.path(root))
    os.remove(os.path.join(root, "COPY.json"))
    t = A.keep_indexed(root)
    t.join(5)
    assert t.daemon and started == [root]


def test_a_server_on_a_disk_starts_it(root, monkeypatch):
    from relic5.api import make_app
    asked = []
    monkeypatch.setattr(A, "keep_indexed", asked.append)
    make_app(root, {"m5": "x" * 40})
    assert asked == [root]


@pytest.mark.parametrize("lazy", ["1", "0", None])
def test_a_push_says_in_every_line_whether_it_is_a_lazy_one(tmp_path, lazy):
    src, home = tmp_path / "extract", tmp_path / "home"
    (src / "text").mkdir(parents=True)
    home.mkdir()
    (src / "text/2026-10.parquet").write_bytes(b"x")
    e = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")} | {
        "HOME": str(home), "PATH": "/usr/bin:/bin:/opt/homebrew/bin", "RELIC5_SRC": str(src), "RELIC5_HUB": "local",
        "RELIC5_MACHINE": "m5", "RELIC5_NEW_MACHINE": "1", "RELIC5_GIT": "0", "RELIC5_CONFIG": "0", "RELIC5_PUSH_SECRETS": "off"}
    if lazy:
        e["RELIC5_PUSH_LAZY"] = lazy
    for want in ("done", "error"):
        r = subprocess.run([os.path.join(REPO, "bin/relic5-push")], env=e, capture_output=True, text=True)
        evs = [json.loads(ln) for ln in open(home / "relic5/logs/jobs.jsonl")][-2:]
        assert [x["state"] for x in evs] == ["start", want], r.stderr
        assert [x.get("lazy") for x in evs] == [True if lazy == "1" else None] * 2 and evs[1]["rc"] == (want == "error")
        tools = home / "relic5/parts/m5/tools"   # the second time one stream cannot land
        tools.write_text("in the way")
        (src / "tools").mkdir(exist_ok=True)
        (src / "tools/2026-10.parquet").write_bytes(b"y")
