"""selfknow.py: the query log read by time, not by a fixed number of bytes."""
import json, os, subprocess, time

from relic5 import selfknow


def test_searched_most_survives_big_eval_lines(root):
    """2026-10-26: eval runs logged large lines (their top hits); a fixed 2 MB read held only minutes of the log and
    "Searched most" showed one query. The reader goes back by time (7 days), however many bytes that takes."""
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    at = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - s))
    with open(os.path.join(root, "logs", "queries.jsonl"), "w") as f:
        for s in (2 * 86400, 2 * 86400 - 60):      # two days ago, twice
            f.write(json.dumps({"at": at(s), "tool": "relic_search", "query": "move relic data to s3", "ms": 50, "hits": 3}) + "\n")
        f.write(json.dumps({"at": at(9 * 86400), "tool": "relic_search", "query": "too old", "ms": 5, "hits": 1}) + "\n")
        big = "x" * 3000
        for i in range(1200):                        # about 3.6 MB of eval lines after them
            f.write(json.dumps({"at": at(3600 - i), "tool": "relic_search", "query": f"eval {i}", "client": "eval (http)",
                                "ms": 9, "hits": 1, "top": big}) + "\n")
    q = selfknow.queries(root)
    assert {"query": "move relic data to s3", "n": 2} in q["top"]
    assert q["eval_logged"] == 1200 and all(t["query"] != "too old" for t in q["top"])


def test_finish_takes_a_hits_count_as_well_as_rows(root):
    """2026-11-23, issue #296: relic_arc returns "hits": len(rows), a count. finish() called len() on it and every arc
    call answered HTTP 500 after its work was done. A list is counted, an int is kept, anything else logs None."""
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    for tool, result, want in (("relic_arc", {"words": "proof book", "hits": 3, "months": []}, 3),
                               ("relic_search", {"hits": [{"link": "a"}, {"link": "b"}]}, 2),
                               ("relic_x", {"hits": True}, None),
                               ("relic_y", {"hits": "many"}, None)):
        qid, t0 = selfknow.start(tool, "token:test", "q")
        selfknow.finish(root, qid, t0, result, {"words": "proof book"})
        with open(os.path.join(root, "logs", "queries.jsonl")) as f:
            line = json.loads(f.read().splitlines()[-1])
        assert line["tool"] == tool and line["hits"] == want


def test_the_note_about_the_load_says_when_the_hub_goes_last(monkeypatch, tmp_path):
    """#482: launchd starts a job without `ProcessType` as a "daemon", which waits behind every other program of the Mac."""
    fake, asked = tmp_path / "launchctl", tmp_path / "asked"
    st, busy, idle = {"disk": {"free_pct": 50, "free": 1e12}}, {"load": [60, 60, 60], "cpus": 12}, {"load": [1, 1, 1], "cpus": 12}

    def note(kind, job="laris.hub", platform="darwin", where="user/*"):
        fake.write_text(f"""#!/bin/sh
echo "$2" >> {asked}
case "$2" in {where}/laris.hub) printf 'x = {{\\n\\tspawn type = {kind} (3)\\n}}\\n';; *) exit 113;; esac
""")
        fake.chmod(0o755)
        monkeypatch.setattr(selfknow.sys, "platform", platform)
        monkeypatch.setenv("XPC_SERVICE_NAME", job)
        selfknow.spawn_type.cache_clear()
        return selfknow.warnings(st, busy)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    plain = "load: 60.0 over 15 min on 12 cpus"
    [late] = note("daemon")
    assert late.startswith(plain + "; every other program goes before this hub") and "ProcessType Interactive" in late
    assert selfknow.warnings(st, busy) == [late] and len(asked.read_text().splitlines()) == 2   # gui/, then user/: asked once and kept
    assert selfknow.warnings(st, idle) == []
    assert note("daemon", where="system") == [late] and note("interactive", where="system") == [plain]   # a LaunchDaemon in its own account (#500)
    asked.write_text("")
    assert note("interactive") == [plain] and asked.read_text()
    asked.write_text("")
    assert note("daemon", job="0") == note("daemon", platform="linux") == [plain] and not asked.read_text()   # a terminal; no launchd
    monkeypatch.setattr(selfknow.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("launchctl", 10)))
    assert note("daemon") == [plain]
    monkeypatch.undo()
    selfknow.spawn_type.cache_clear()
