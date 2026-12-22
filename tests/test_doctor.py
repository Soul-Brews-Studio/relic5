"""relic5 doctor: the Home page's checks in a terminal, and which fixes --fix may run from this machine."""
from relic5 import doctor

DAY = 86400


def status(**over):
    s = {
        "machines": {"m5": {}, "mba": {}, "white": {}, "jsonl-truth-import": {}},
        "versions": {},
        "freshness": {"machines": {
            "m5": {"push_age_s": 3 * DAY, "sync": "2026-12-18 10:20:38 SYNC OK  text|1"},
            "mba": {"push_age_s": 12 * DAY, "sync": "2026-12-10 02:26:28 SYNC MISMATCH  mba: text|1"},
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
