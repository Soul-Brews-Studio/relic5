"""relic5 doctor: the Home page's checks in a terminal, and which fixes --fix may run from this machine."""
import time

from relic5 import doctor

DAY = 86400


def stamp(days_ago):
    """A moment as a machine's own clock writes it (Bangkok), the way its sync line and its last push carry it."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - days_ago * DAY + 7 * 3600))


def status(**over):
    s = {
        "machines": {"m5": {}, "mba": {}, "white": {}, "jsonl-truth-import": {}},
        "versions": {},
        "freshness": {"machines": {
            "m5": {"push_age_s": 3 * DAY, "sync": "2026-12-18 10:20:38 SYNC OK  text|1"},
            "mba": {"push_age_s": 2 * DAY, "sync": f"{stamp(1)} SYNC MISMATCH  mba: text|1"},
            "white": {"push_age_s": 2 * 3600, "sync": "2026-12-21 10:00:00 SYNC OK  text|1"},
        }, "fts": {"age_s": 3 * DAY}},
        "watermarks": {"vectors": {"pending": 0}},
        "backup": {"at": None},
        "store": {"disk": {"free": 50e9, "free_pct": 23.2}},
        "seals": {"verify": {"checked": 44, "problems": []}},
        "hub_machine": "m6",
        "warnings": ["machine mba: SYNC MISMATCH ...", "no backup yet (bin/relic5-backup ...)",
                     "month recap missing for 2026-11 (bin/relic5-month-recap 2026-11)"],
    }
    s.update(over)
    return s


def by_key(cs):
    return {c["key"] + (":" + c["text"][:20] if c["key"] == "warn" else ""): c for c in cs}


def test_checks_name_the_fix_and_where_it_runs():
    cs = doctor.checks(status(), "m5")
    k = by_key(cs)
    assert k["m-mba"]["level"] == "failed" and k["m-mba"]["where"] == "mba"
    assert k["m-white"]["level"] == "ok" and k["m-white"]["fix"] is None
    assert k["m-m5"]["level"] == "ok"
    assert k["index"]["fix"] == "relic5 import" and k["index"]["where"] == "here"   # m5 pushes: its import indexes
    assert k["backup"]["level"] == "failed" and k["backup"]["where"] == "here"
    assert "jsonl-truth-import" not in {c["title"] for c in cs}
    warns = [c for c in cs if c["key"] == "warn"]
    assert len(warns) == 1 and warns[0]["where"] == "agent"   # the machine and backup lines are already checks
    assert [c["level"] for c in cs] == sorted((c["level"] for c in cs), key=doctor.LEVELS.__getitem__)


def test_an_away_machine_and_an_old_mismatch_are_no_problem():
    """#405: mba and white, back in weeks, with the MISMATCH of their last import."""
    s = status(backup={"at": "x", "age_s": 60})
    f = s["freshness"]["machines"]
    f["mba"] = {"push_age_s": 13 * DAY, "sync": "2026-12-10 02:26:28 SYNC MISMATCH  mba: text|1", "state": "away",
                "sync_stale": True, "occasional": True}
    f["white"] = {"push_age_s": 2 * DAY, "sync": "2026-11-28 16:48:31 SYNC MISMATCH  white: text|1", "state": "stale", "sync_stale": True}
    cs = doctor.checks(s, "m5")
    k = by_key(cs)
    assert [(k[m]["level"], k[m]["state"], k[m]["fix"]) for m in ("m-mba", "m-white")] == [("ok", "away", None), ("ok", "stale", None)]
    assert not {"mba", "white"} & {c["title"] for c in doctor.problems(cs)}
    out = doctor.render(cs, "m5")
    assert "mba (away 13 d)" in out and "white (pushed 2 d ago; its MISMATCH of 2026-11-28 is stale, the next import compares again)" in out
    # the machine that asks is here: its newest history is not on the hub, and --fix may import it
    me = by_key(doctor.checks(s, "mba"))["m-mba"]
    assert (me["level"], me["fix"], me["where"]) == ("warning", "relic5 import", "here")


def test_an_older_hub_gets_the_same_rule():
    """A hub that does not send a machine's state (before #405): the doctor judges the line itself."""
    s = status()
    f = s["freshness"]["machines"]
    f["mba"] = {"push_age_s": 13 * DAY, "sync": f"{stamp(13)} SYNC MISMATCH  mba: text|1"}
    f["white"] = {"push_age_s": DAY, "pushed_at": stamp(1).replace(" ", "T") + "+0700", "sync": f"{stamp(2)} SYNC MISMATCH  white: text|1"}
    k = by_key(doctor.checks(s, "m5"))
    assert (k["m-mba"]["level"], k["m-mba"]["state"]) == ("warning", "late") and "no push for 13 d" in k["m-mba"]["text"]
    assert (k["m-white"]["level"], k["m-white"]["state"]) == ("ok", "stale")


def test_one_thing_is_said_once():
    """The hub's warning about the backup or the disk is not a second problem beside the check that already says it."""
    late, full = "last backup 37 h ago, at 2026-12-21T20:52:50Z (made by hand: bin/relic5-backup on m5)", "disk: only 11.9% (29 GB) free on m6 (...)"
    lost = "machine mba: no meta/sessions.parquet (sessions and repo filters miss it)"
    s = status(backup={"at": "x", "age_s": 37 * 3600, "host": "m5"}, store={"disk": {"free": 29e9, "free_pct": 11.9}}, warnings=[late, full, lost])
    cs = doctor.checks(s, "m5")
    assert [c["text"] for c in cs if c["key"] == "warn"] == [lost]   # no check says that one
    k = by_key(cs)
    assert k["backup"]["level"] == k["disk"]["level"] == "warning" and "(29 GB)" in k["disk"]["text"]
    s = status(backup={"at": "x", "age_s": 60}, store={"disk": {"free": 900e9, "free_pct": 50}}, warnings=[late, full])
    assert len([c for c in doctor.checks(s, "m5") if c["key"] == "warn"]) == 2   # no check is bad: the warning stands
    # an old backup and a backup that failed are two things
    failed = "last backup failed at 2026-12-23T01:00:00Z: no space left on device"
    s = status(backup={"at": "x", "age_s": 37 * 3600, "host": "m5"}, warnings=[late, failed])
    assert [c["text"] for c in doctor.checks(s, "m5") if c["key"] == "warn"] == [failed]
    # a sealed month and a missing index are checks too
    probs = [f"mba 2026-0{n}: text.parquet is gone" for n in range(1, 6)]
    s = status(backup={"at": "x", "age_s": 60}, seals={"verify": {"checked": 44, "problems": probs}},
               warnings=[f"seal: {p}" for p in probs[:3]] + ["no BM25 index published: search answers by substring (run relic5 index)"])
    s["freshness"]["fts"]["age_s"] = None
    cs = doctor.checks(s, "m5")
    assert not [c for c in cs if c["key"] == "warn"]
    assert by_key(cs)["seals"]["text"] == f"5 sealed month(s) changed on the hub: {'; '.join(probs[:3])} …"


def test_a_check_that_cannot_tell_is_named_but_not_counted():
    """As on Home: a machine with no push seen is grey there."""
    s = status(backup={"at": "x", "age_s": 60}, warnings=[], freshness={"machines": {"mba": {"state": "unknown"}}, "fts": {"age_s": 60}}, machines={"mba": {}})
    cs = doctor.checks(s, "m5")
    assert by_key(cs)["m-mba"]["level"] == "unknown" and doctor.problems(cs) == []
    out = doctor.render(cs, "m5")
    assert "nothing needs you" in out and "cannot tell: mba (no push seen)" in out
    me = by_key(doctor.checks(s, "mba"))["m-mba"]   # the machine that asks can do something about it
    assert (me["level"], me["fix"], me["where"]) == ("warning", "relic5 import", "here")


def test_a_machine_that_only_has_a_folder_is_not_left_out():
    """A new machine whose first push lost a stream: no indexed rows and no push time yet, and its check says MISMATCH."""
    line = f"{stamp(0.1)} SYNC MISMATCH  mini: text|2  hub: text|1"
    s = status(warnings=[f"machine mini: {line}"])
    s["freshness"]["machines"]["mini"] = {"sync": line, "state": "mismatch"}
    cs = doctor.checks(s, "m5")
    assert by_key(cs)["m-mini"]["level"] == "failed" and not [c for c in cs if c["key"] == "warn"]
    del s["freshness"]["machines"]["mini"]   # no check says it: then the hub's warning stands
    assert [c["text"] for c in doctor.checks(s, "m5") if c["key"] == "warn"] == [f"machine mini: {line}"]
    s["freshness"]["machines"]["mini"] = {"sync": line.replace("MISMATCH", "OK"), "state": "unknown", "partial": True}
    assert by_key(doctor.checks(s, "m5"))["m-mini"]["text"] == "no push arrived whole yet: its import says what fails"


def test_a_word_of_a_later_hub_is_no_all_clear():
    s = status(backup={"at": "x", "age_s": 60}, warnings=[], freshness={"machines": {"mba": {"state": "paused", "push_age_s": 60}}, "fts": {"age_s": 60}}, machines={"mba": {}})
    mba = by_key(doctor.checks(s, "m5"))["m-mba"]
    assert mba["level"] == "unknown" and mba["text"] == "the hub calls it paused, and this relic5 does not know that word"


def test_the_index_of_a_copy_is_as_old_as_the_copy():
    s = status(copy={"of": "m5", "at": "x", "snapshot": "x"}, warnings=[])
    assert by_key(doctor.checks(s, "m5"))["index"]["level"] == "ok" and doctor.problems(doctor.checks(s, "m5")) == []
    s["freshness"]["fts"]["age_s"] = None
    assert by_key(doctor.checks(s, "m5"))["index"]["level"] == "failed"


def test_an_old_index_does_not_hide_that_there_is_none_here():
    """A hub on a bucket: the age is the bucket's, the index it searches is its own copy."""
    none = "no BM25 index published: search answers by substring (run relic5 index)"
    s = status(warnings=[none])   # the index is three days old
    assert [c["text"] for c in doctor.checks(s, "m5") if c["key"] == "warn"] == [none]


def test_a_red_machine_says_the_day_and_what_differs():
    s = status()
    line = f"{stamp(4)} SYNC MISMATCH  mba: text|12  hub: text|11"
    s["freshness"]["machines"]["mba"] = {"push_age_s": 4 * DAY, "sync": line, "state": "mismatch"}
    mba = by_key(doctor.checks(s, "m5"))["m-mba"]
    assert mba["text"] == f"its last check ({line[5:16]}) found other counts on the hub than on the machine: mba: text|12  hub: text|11"
    # relic-chain would only make it stale: its own check reaches the hub with the push after
    assert mba["fix"] == "ssh mba 'RELIC5_MACHINE=mba ~/.local/bin/relic5 import'"
    s["freshness"]["machines"]["mba"] = {"push_age_s": 9 * DAY, "state": "late"}
    assert "relic-chain" in by_key(doctor.checks(s, "m5"))["m-mba"]["fix"]


def test_an_age_is_said_as_on_the_page():
    """web/src/format.ts `secs`, tested with the same figures in web/test/machines.test.tsx."""
    assert [doctor._age(x) for x in (45, 3599, 7199, 7200, 36.9 * 3600, 47.9 * 3600, 2 * DAY, 13.9 * DAY)] == \
        ["45 s", "59 min", "119 min", "2 h", "36 h", "47 h", "2 d", "13 d"]


def test_a_machine_that_does_not_push_indexes_on_the_hub():
    k = by_key(doctor.checks(status(), "studio-box"))
    assert k["index"]["fix"] == "relic5 index --wait" and k["index"]["where"] == "hub"


def test_fix_runs_only_this_machines_steps(monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "relic5-backup").write_text("")
    monkeypatch.setenv("RELIC5_REPO", str(tmp_path))
    ran = []
    done = doctor.fix(doctor.checks(status(), "m5"), "m5", run=lambda argv, label: ran.append(argv) or 0)
    assert [s for s, _ in done] == ["import", "backup", "restore-test"]
    assert ran[0] == ["relic5", "import"]
    assert not any("mba" in " ".join(a) or "white" in " ".join(a) for a in ran)   # never another machine
    assert not any("month-recap" in " ".join(a) for a in ran)                     # never an AI run


def test_index_over_ssh_when_this_machine_does_not_push(monkeypatch):
    monkeypatch.setenv("RELIC5_HUB_SSH", "me@hub")
    ran = []
    s = status(backup={"at": "2026-12-22T00:00:00Z", "age_s": 60})
    done = doctor.fix(doctor.checks(s, "studio-box"), "studio-box", run=lambda argv, label: ran.append(argv) or 0)
    assert [x for x, _ in done] == ["index"] and ran[0][:4] == ["ssh", "-o", "BatchMode=yes", "me@hub"]


def test_a_failed_backup_skips_the_restore_test(monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "relic5-backup").write_text("")
    monkeypatch.setenv("RELIC5_REPO", str(tmp_path))
    s = status(freshness={"machines": {"m5": {"push_age_s": 60, "sync": "2026-12-22 00:00:00 SYNC OK"}}, "fts": {"age_s": 60}})
    done = doctor.fix(doctor.checks(s, "m5"), "m5", run=lambda argv, label: 1)
    assert done == [("backup", 1)]


def test_render_says_nothing_needs_you_when_all_is_fine():
    s = status(freshness={"machines": {}, "fts": {"age_s": 60}}, backup={"at": "x", "age_s": 60}, warnings=[], machines={}, versions={})
    out = doctor.render(doctor.checks(s, "m5"), "m5")
    assert "nothing needs you" in out and "--fix" not in out


def test_local_store_behind_the_hub():
    """#386: a store on this machine while the hub is elsewhere. More than a day behind the hub for this machine: a
    warning with both times; the fix is printed only."""
    s = status()
    s["freshness"]["machines"]["m5"]["newest_ts"] = "2026-12-22T04:03:37Z"
    old = {"root": "/home/x/relic5", "newest_ts": "2026-12-18T01:28:00Z", "newest_all": "2026-12-18T01:28:00Z"}
    c = next(c for c in doctor.checks(s, "m5", old) if c["key"] == "store")
    assert c["level"] == "warning" and c["where"] == "agent" and "mv /home/x/relic5 /home/x/relic5.old" in c["fix"]
    assert "stops at 2026-12-18T01:28:00Z" in c["text"] and "rows to 2026-12-22T04:03:37Z (4 d later)" in c["text"]
    assert doctor.fix([c], "m5", run=lambda argv, label: 1 / 0) == []   # never run
    ok = dict(old, newest_ts="2026-12-21T20:00:00Z")
    assert next(c for c in doctor.checks(s, "m5", ok) if c["key"] == "store")["level"] == "ok"
    # this machine pushes nothing of its own: the newest row of any machine is compared
    other = {"root": "/r", "newest_ts": None, "newest_all": "2026-12-01T00:00:00Z"}
    assert next(c for c in doctor.checks(s, "mba", other) if c["key"] == "store")["level"] == "warning"
    assert next(c for c in doctor.checks(s, "m5", {"root": "/r", "newest_ts": None, "newest_all": None})
                if c["key"] == "store")["level"] == "unknown"
    assert not [c for c in doctor.checks(s, "m5") if c["key"] == "store"]   # no store here, or the hub is this machine


def streams(**machine):
    """A status in which nothing else is wrong: {machine: rows of text, thinking, tools}."""
    return status(machines={m: {s: {"rows": n} for s, n in zip(("text", "thinking", "tools"), r) if n} for m, r in machine.items()},
                  freshness={"machines": {m: {"push_age_s": 60} for m in machine}, "fts": {"age_s": 60}}, backup={"at": "x", "age_s": 60}, warnings=[])


ON, TEXT_ONLY = {"config": "/c/relic.toml", "off": []}, {"config": "/c/relic.toml", "off": ["thinking", "tools"]}


def test_a_new_machine_that_sends_only_text_is_told():
    """#467: the sync check says OK, because what was never cut is not missed."""
    s = streams(mini=(11473, 0, 0), m5=(5, 5, 5))
    here = by_key(doctor.checks(s, "mini", sends=TEXT_ONLY))["s-mini"]
    assert (here["level"], here["where"]) == ("warning", "agent")
    assert here["text"] == "sends only text: thinking and tools are off in /c/relic.toml"
    assert "[extract.streams.thinking] and [extract.streams.tools] in /c/relic.toml" in here["fix"]
    assert "relic5 streams-off mini:thinking mini:tools" in here["fix"]
    assert doctor.fix([here], "mini", run=lambda argv, label: 1 / 0) == []   # a person's settings: never run
    there = by_key(doctor.checks(s, "m5", sends=ON))   # from another machine, by its rows; the settings are m5's own
    assert there["s-mini"]["where"] == "mini" and "the hub has no rows of thinking and tools from it" in there["s-mini"]["text"]
    assert "s-m5" not in there
    assert by_key(doctor.checks(s, "mini", sends=TEXT_ONLY | {"off": ["tools"]}))["s-mini"]["text"] == "tools is off in /c/relic.toml"


def test_no_false_alarm_about_streams():
    s = streams(**{"m5": (5, 5, 5), "calm": (5, 0, 5), "mute": (5, 5, 0), "empty": (0, 0, 0), "old-import": (5, 0, 0)})
    assert doctor.problems(doctor.checks(s, "m5", sends=ON)) == []
    s = streams(mini=(5, 0, 0))
    assert doctor.problems(doctor.checks(s, "mini", sends=ON)) == []   # on, and no session here had any
    assert doctor.problems(doctor.checks(s, "mini")) == []             # no relic-extract here: nothing to say
    assert doctor.problems(doctor.checks(s | {"copy": {"of": "m5"}}, "m5")) == []
    assert doctor.problems(doctor.checks(s, "laptop", sends=TEXT_ONLY))[0]["key"] == "s-mini"   # this one pushes nothing itself
    s["freshness"]["machines"]["mini"] = {"push_age_s": 13 * DAY, "state": "away"}
    assert doctor.problems(doctor.checks(s, "m5")) == []   # nobody is there to change it
    s["freshness"]["machines"]["mini"] = {"push_age_s": None, "state": "unknown"}
    assert doctor.problems(doctor.checks(s, "m5")) == []   # its first push broke off, and the text goes first


def test_a_stream_off_on_purpose_is_not_asked_for():
    s = streams(mini=(5, 0, 0))
    s["freshness"]["machines"]["mini"]["streams_off"] = ["thinking", "tools"]
    assert doctor.problems(doctor.checks(s, "m5")) == doctor.problems(doctor.checks(s, "mini", sends=TEXT_ONLY)) == []
    s["freshness"]["machines"]["mini"]["streams_off"] = ["thinking"]   # the other one still is
    assert by_key(doctor.checks(s, "mini", sends=TEXT_ONLY))["s-mini"]["text"] == "tools is off in /c/relic.toml"
    assert by_key(doctor.checks(s, "m5"))["s-mini"]["text"] == "the hub has no rows of tools from it"


def extract(monkeypatch, tmp_path, body):
    """A relic-extract of this test in a home of this test, and none beside it."""
    exe = tmp_path / ".local/bin/relic-extract"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text("#!/bin/sh\n" + body)
    exe.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")


def test_the_settings_come_from_relic_extract(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert doctor.sending() is None
    streams_ = '{"text": {"enabled": true}, "thinking": {"enabled": false}, "tools": {"enabled": %s}}'
    # what relic-extract 26.10.23 prints: a line with the path, then the settings
    extract(monkeypatch, tmp_path, f"""[ "$1" = config ] || exit 9
echo '# /c/relic.toml  (missing: defaults; relic-extract init writes it)'\necho '{{"streams": {streams_ % 'false'}}}'\n""")
    assert doctor.sending() == TEXT_ONLY
    extract(monkeypatch, tmp_path, f"echo '# /c/relic.toml'\necho '{{\"streams\": {streams_ % 'true'}}}'\n")
    assert doctor.sending() == {"config": "/c/relic.toml", "off": ["thinking"]}
    for broken in ("echo 'TOML parse error' >&2; exit 1", "echo '{}'", "echo '{'", """echo '{"streams": []}'"""):
        extract(monkeypatch, tmp_path, broken)
        assert doctor.sending() is None


def test_homes_that_may_be_copies_are_named(monkeypatch):
    """#467: a folder copied from another computer, filed under this machine. Only named: a project may have its own .claude."""
    monkeypatch.setenv("HOME", "/home/x")
    s = streams(mini=(5, 5, 5))
    def home(p, kind, n=1, m="mini"):
        return {"machine": m, "home": p, "kind": kind, "sessions": n}
    own = [home("/home/x/.claude", "user"), home("/home/x/.codex-team/1", "extra"), home("/home/x/.omp/agent", "user"), home(None, "unknown"),
           home("/home/x/.config/claude", "project"), home("/home/x/from-m5/.claude", "project", m="m5")]
    assert "homes" not in by_key(doctor.checks(s, "mini", homes=own))
    cs = doctor.checks(s, "mini", homes=own + [home("/home/x/from-m5/.claude", "project", 1200), home("/home/x/.relic3-mirror/a/.claude", "mirror", 7)])
    c = by_key(cs)["homes"]
    assert c["level"] == "unknown" and "~/from-m5/.claude (1,200 sessions), ~/.relic3-mirror/a/.claude (7 sessions);" in c["text"]
    assert doctor.problems(cs) == [] and "from-m5" in doctor.render(cs, "mini")
    hidden = by_key(doctor.checks(s, "mini", homes=[home("/home/x/.from-m5/.claude", "project"), home("/home/x/.claude/from-m5", "mirror")]))["homes"]["text"]
    assert "~/.from-m5/.claude" in hidden and "~/.claude/from-m5" in hidden   # below a hidden folder too, relic-scan reads it
    many = by_key(doctor.checks(s, "mini", homes=[home(f"/opt/p{i}/.claude", "project", i) for i in range(1, 6)]))["homes"]["text"]
    assert "/opt/p5/.claude (5 sessions), /opt/p4/.claude (4 sessions), /opt/p3/.claude (3 sessions) and 2 more;" in many


def test_the_command_asks_the_hub_that_answered(monkeypatch, tmp_path, capsys):
    """`relic5 doctor` against a hub: its status, its homes, this machine's relic-extract. A hub without the homes route is no error."""
    import json, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import pytest
    from relic5 import cli
    routes = {"/api/status": streams(mini=(5, 0, 0)), "/api/homes": {"homes": [{"machine": "mini", "home": f"{tmp_path}/from-m5/.claude", "kind": "project", "sessions": 3}]}}

    class Hub(BaseHTTPRequestHandler):
        def do_GET(self):
            body = routes.get(self.path)
            self.send_response(200 if body else 404)
            if body == "cut":   # it goes away in the middle of its answer
                self.send_header("Content-Length", "999")
            self.end_headers()
            self.wfile.write(json.dumps(body or {"error": "no"}).encode())

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Hub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    extract(monkeypatch, tmp_path, """echo '{"streams": {"thinking": {"enabled": false}, "tools": {"enabled": false}}}'""")
    (tmp_path / "machine").write_text("mini\n")
    url = f"http://127.0.0.1:{srv.server_port}"
    for k, v in {"RELIC5_URL": url, "RELIC5_ROOT": str(tmp_path / "none"), "RELIC5_MACHINE_FILE": str(tmp_path / "machine"),
                 "RELIC5_TOKEN_FILE": str(tmp_path / "token")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(cli, "URL", url)
    def out():
        with pytest.raises(SystemExit) as ex:
            cli.main(["doctor"])
        assert ex.value.code == 1
        return capsys.readouterr().out
    try:
        first = out()
        assert "sends only text: thinking and tools are off in ~/.arra/relic.toml" in first and "~/from-m5/.claude (3 sessions)" in first
        routes["/api/homes"] = "cut"
        assert "sends only text" in (cut := out()) and "from-m5" not in cut
        del routes["/api/homes"]
        assert "sends only text" in (second := out()) and "from-m5" not in second
    finally:
        srv.shutdown()
        srv.server_close()
