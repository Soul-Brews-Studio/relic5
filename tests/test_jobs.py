import calendar, json, os, time

from relic5 import jobs
from relic5.status import status


def test_job_events_and_running(tmp_path):
    root = str(tmp_path)
    with jobs.job(root, "index") as j:
        j.progress(done=3, unit="months")
        _, running = jobs.read(root)
        assert [e["verb"] for e in running] == ["index"]           # our own pid is alive
    evs, running = jobs.read(root)
    assert running == [] and evs[0]["state"] == "done" and evs[0]["rc"] == 0
    lines = [json.loads(l) for l in open(jobs.log_path(root))]
    assert [l["state"] for l in lines] == ["start", "progress", "done"] and lines[0]["who"]["argv"] is not None


def test_a_job_says_when_it_began(tmp_path):
    """The menu bar shows how long a job runs. It gets the last line of each only, and that one is seconds old."""
    root = str(tmp_path)
    for job, state, at in (("index-1", "start", "10:00:00"), ("push-1", "start", "10:00:05"), ("index-1", "progress", "10:01:00"), ("push-1", "done", "10:01:10"), ("index-1", "progress", "10:03:00")):
        jobs.emit(root, {"job": job, "verb": job[:-2], "state": state, "at": f"2026-12-25T{at}Z", "host": "elsewhere"})
    evs, running = jobs.read(root, now=calendar.timegm((2026, 12, 25, 10, 3, 30)))
    assert [(e["job"], e["at"][11:19], e["since"][11:19]) for e in evs] == [("index-1", "10:03:00", "10:00:00"), ("push-1", "10:01:10", "10:00:05")]
    assert [e["since"] for e in running] == ["2026-12-25T10:00:00Z"]


def test_error_is_reported_until_a_later_success(root):
    try:
        with jobs.job(root, "index"):
            raise RuntimeError("disk full")
    except RuntimeError:
        pass
    s = status(root)
    assert s["jobs"]["last_error"]["message"].startswith("RuntimeError: disk full")
    assert any("last index failed" in w for w in s["warnings"])
    time.sleep(1.1)
    with jobs.job(root, "index"):
        pass
    assert not any("last index failed" in w for w in status(root)["warnings"])


def test_dead_pid_is_not_running(tmp_path):
    root = str(tmp_path)
    jobs.emit(root, {"job": "x", "verb": "embed", "state": "start", "at": jobs._now(), "pid": 999999, "host": __import__("socket").gethostname()})
    assert jobs.read(root)[1] == []
