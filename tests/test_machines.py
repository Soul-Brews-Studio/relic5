"""machines.py (#405): what a machine's last push and last sync check say today, and the machines that come and go."""
import json, os, subprocess, sys, time
from datetime import datetime, timezone

import pytest

from relic5 import cli, config, doctor, hubmem, jobs, local, machines, sealday
from relic5.status import status

DAY = 86400
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)   # 17:00 in Bangkok
OK, BAD = "SYNC OK  text|1", "SYNC MISMATCH  m: text|2  hub: text|1"


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    monkeypatch.setattr(hubmem, "CONFIG", str(tmp_path / "conf" / "hub.json"))
    return tmp_path / "conf" / "hub.json"


def judge(sync, pushed, marked=False, zone="+0700"):
    """A sync line's stamp and a push, both in the machine's own clock."""
    f = {"sync": sync}
    if pushed:
        at = datetime.fromisoformat(f"{pushed}{zone}")
        f |= {"pushed_at": f"{pushed}{zone}", "push_age_s": round((NOW - at).total_seconds())}
    return machines.judge(f, NOW.timestamp(), marked)


@pytest.mark.parametrize("sync,pushed,plain,marked", [
    # the check came after the push, within a week: red, also for a machine that comes and goes
    (f"2026-12-23 11:24:08 {BAD}", "2026-12-23T11:20:00", ("mismatch", False), ("mismatch", False)),
    (f"2026-12-17 17:00:01 {BAD}", "2026-12-17T16:00:00", ("mismatch", False), ("mismatch", False)),
    # a week later it says nothing about today: late for a machine that should be here, away for one that need not be
    (f"2026-12-16 16:59:59 {BAD}", "2026-12-16T16:00:00", ("late", True), ("away", True)),
    (f"2026-12-10 02:26:28 {BAD}", "2026-12-10T02:39:25", ("late", True), ("away", True)),
    # a push after the check: what it compared is no longer what the hub holds
    (f"2026-12-23 11:24:08 {BAD}", "2026-12-23T15:38:27", ("stale", True), ("stale", True)),
    (f"2026-11-28 16:48:31 {BAD}", "2026-12-22T21:17:52", ("stale", True), ("stale", True)),
    # an import whose push failed: the check is fresh, the push is old
    (f"2026-12-23 11:24:08 {BAD}", "2026-12-01T11:20:00", ("mismatch", False), ("mismatch", False)),
    (f"2026-12-23 11:24:08 {OK}", "2026-12-23T15:38:27", ("ok", False), ("ok", False)),
    # it checks and no push arrives whole: it is there, so it is not away
    (f"2026-12-23 11:24:08 {OK}", "2026-12-01T11:20:00", ("late", False), ("late", False)),
    (f"2026-12-23 11:24:08 {OK}", None, ("unknown", False), ("unknown", False)),
    (f"2026-12-16 16:59:59 {OK}", None, ("unknown", False), ("away", False)),
    (f"2026-12-10 02:26:28 {OK}", "2026-12-10T02:39:25", ("late", False), ("away", False)),
    ("", "2026-12-22T21:17:52", ("ok", False), ("ok", False)),
    ("", None, ("unknown", False), ("away", False)),
    # a line that names no time, or one that no calendar has, cannot be called old
    (f"no clock {BAD}", "2026-12-01T00:00:00", ("mismatch", False), ("mismatch", False)),
    (f"2026-02-30 25:61:00 {BAD}", "2026-12-01T00:00:00", ("mismatch", False), ("mismatch", False)),
])
def test_the_verdict(sync, pushed, plain, marked):
    assert (judge(sync, pushed), judge(sync, pushed, marked=True)) == (plain, marked)


def test_the_line_is_read_in_the_machines_own_clock():
    """The line names no zone, the machine's push does: 09:30 in UTC is after a push at 09:00 UTC, not seven hours before."""
    assert judge(f"2026-12-23 09:30:00 {BAD}", "2026-12-23T09:00:00", zone="+0000") == ("mismatch", False)
    assert judge(f"2026-12-23 08:30:00 {BAD}", "2026-12-23T09:00:00", zone="+0000") == ("stale", True)


def test_a_line_in_words():
    assert machines.said("2026-12-10 02:26:28 SYNC MISMATCH  mba: text|2  hub: text|1") == ("12-10 02:26", "mba: text|2  hub: text|1")
    assert machines.said("2026-12-10 02:26:28 SYNC OK  text|1") == ("12-10 02:26", "text|1")
    assert machines.said("") == ("", "")


def hub(root, **machine):
    """Give the test hub's machines a push and a check: {name: (pushed_at, sync line, relic-scan)}."""
    for m, (at, line, scan) in machine.items():
        json.dump({"machine": m, "at": at, "relic-scan": scan, "relic-extract": "1", "relic5-push": "a", "push-format": 1},
                  open(os.path.join(root, f"parts/{m}/_versions.json"), "w"))
        json.dump({"line": line, "log": "x"}, open(os.path.join(root, f"parts/{m}/_sync.json"), "w"))


def about(s, m):
    return [w for w in s["warnings"] if m in w]


def test_an_away_machine_is_in_no_warning(root, cfg):
    hub(root, m5=("2026-12-23T15:38:27+0700", f"2026-12-23 11:24:08 {OK}", "2.0"), mba=("2026-12-10T02:39:25+0700", f"2026-12-10 02:26:28 {BAD}", "1.0"))
    s = status(root, now=NOW)
    f = s["freshness"]["machines"]["mba"]
    assert (f["state"], f["sync_stale"], "occasional" in f) == ("late", True, False)   # not marked: late, and its old MISMATCH is no failure
    assert not [w for w in s["warnings"] if "MISMATCH" in w]
    assert [w for w in s["warnings"] if w.startswith("relic-scan differs between machines: m5 2.0, mba 1.0")]
    assert [w for w in s["warnings"] if w.startswith("machine mba: no meta/sessions.parquet")]   # its next push brings it

    machines.mark(["mba"])
    s = status(root, now=NOW)
    f = s["freshness"]["machines"]
    assert (f["mba"]["state"], f["mba"]["occasional"], f["mba"]["push_age_s"] // DAY) == ("away", True, 13)
    assert f["m5"]["state"] == "ok" and "sync_stale" not in f["m5"]
    assert about(s, "mba") == []

    # it is back and pushed: its older tools can be updated now, and a fresh MISMATCH is red like any other machine's
    hub(root, mba=("2026-12-23T16:00:00+0700", f"2026-12-23 16:05:00 {BAD}", "1.0"))
    s = status(root, now=NOW)
    assert s["freshness"]["machines"]["mba"]["state"] == "mismatch"
    assert [w[:16] for w in about(s, "mba")] == ["machine mba: no ", "relic-scan diffe", "machine mba: 202"]


def test_damage_on_the_hub_is_said_also_for_an_away_machine(root, cfg):
    machines.mark(["mba"])
    with open(os.path.join(root, "parts/mba/_versions.json"), "w") as f:
        f.write('{"machine": ')
    s = status(root, now=NOW)
    assert s["freshness"]["machines"]["mba"]["state"] == "away" and about(s, "mba") == ["machine mba: unreadable _versions.json"]


def test_a_push_that_fails_is_said_until_that_machine_pushes(root, cfg):
    """mba loses a stream each time: its push time stays, its check comes. m5's good push after it is no news of mba (#405)."""
    hub(root, m5=("2026-12-23T15:38:27+0700", f"2026-12-23 15:40:00 {OK}", "1.0"), mba=("2026-12-10T02:39:25+0700", f"2026-12-23 14:05:00 {OK}", "1.0"))
    def push(m, state, at):
        jobs.emit(root, {"job": f"push-{m}-{at}", "verb": "push", "state": state, "at": f"2026-12-23T{at}:00+0700", "host": m, "message": f"machine {m}"})
    push("mba", "error", "14:00")
    push("m5", "error", "15:00")
    push("m5", "done", "15:38")
    machines.mark(["mba"])
    s = status(root, now=NOW)
    f = s["freshness"]["machines"]
    assert (f["mba"]["state"], f["mba"]["partial"]) == ("late", True) and "partial" not in f["m5"]
    assert [w for w in s["warnings"] if "failed at" in w] == ["last push failed at 2026-12-23T14:00:00+0700: machine mba"]
    late = {c["key"]: c for c in doctor.checks(s, "m5")}["m-mba"]
    assert late["level"] == "warning" and late["text"] == "it is there, and no push arrived whole for 13 d: its import says what fails"
    # the index failed after it: both are said
    jobs.emit(root, {"job": "i", "verb": "index", "state": "error", "at": "2026-12-23T16:00:00+0700", "message": "disk full"})
    assert len([w for w in status(root, now=NOW)["warnings"] if "failed at" in w]) == 2
    push("mba", "done", "16:30")
    assert [w for w in status(root, now=NOW)["warnings"] if "failed at" in w] == ["last index failed at 2026-12-23T16:00:00+0700: disk full"]
    # it left before it could push again: only an import there could help, so that is no warning
    hub(root, mba=("2026-12-10T02:39:25+0700", f"2026-12-10 14:05:00 {OK}", "1.0"))
    push("mba", "error", "16:40")
    assert not [w for w in status(root, now=NOW)["warnings"] if "machine mba" in w]


def test_a_refused_file_of_an_away_machine_waits(root, cfg):
    p = os.path.join(root, "index", config.TABLE[0], "refused.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump([{"machine": m, "user": "u", "rel": "home/x.md", "why": "api-key line 12"} for m in ("m5", "mba")], open(p, "w"))
    hub(root, mba=("2026-12-10T02:39:25+0700", "", "1.0"))
    of = lambda: [w for w in status(root, now=NOW)["warnings"] if w.startswith("config:")]
    assert of() == ["config: 2 file(s) refused as key-shaped, not indexed: u@m5:home/x.md (api-key line 12), u@mba:home/x.md (api-key line 12)"]
    machines.mark(["mba"])
    assert of() == ["config: 1 file(s) refused as key-shaped, not indexed: u@m5:home/x.md (api-key line 12)"]
    assert len(status(root, now=NOW)["config_refused"]) == 2


def test_a_one_time_import_is_not_judged(root, cfg):
    os.rename(os.path.join(root, "parts/mba"), os.path.join(root, "parts/old-import"))
    assert "state" not in status(root, now=NOW)["freshness"]["machines"]["old-import"]


def test_seal_day_does_not_nag_about_a_machine_that_is_away():
    now = datetime(2027, 1, 20, tzinfo=timezone.utc)
    def month(state, waiting=(), problems=()):
        return {"month": "2026-12", "state": state, "waiting": list(waiting), "problems": list(problems), "fingerprint": None,
                "reconciled_at": None, "amendments": 0, "recap": False}
    both = ["m5: has not sealed 2026-12", "mba: has not sealed 2026-12"]
    assert sealday.overdue([month("sealing", both[1:])], now, {"mba"}) == []
    assert sealday.overdue([month("sealing", both)], now, {"mba"}) == ["seal day 2026-12: still sealing 3+ days after it ended: m5: has not sealed the month"]
    assert "mba: has not sealed" in sealday.overdue([month("sealing", both)], now)[0]
    # a copy that differs is the hub's own trouble, whoever sent it
    assert "still blocked" in sealday.overdue([month("blocked", problems=["mba 2026-12 text: the hub's copy differs"])], now, {"mba"})[0]


def run(capsys, *args):
    try:
        cli.main(list(args))
        code = 0
    except SystemExit as ex:
        code = ex.code or 0
    out = capsys.readouterr()
    return code, out.out.strip(), out.err.strip()


def test_the_command_marks_and_unmarks(root, cfg, capsys, monkeypatch):
    monkeypatch.setenv("RELIC5_ROOT", root)
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"duck_mem": "8GB"}))
    assert run(capsys, "occasional") == (0, f"occasional: none  ({cfg})", "")
    assert run(capsys, "occasional", "mba")[:2] == (0, f"occasional: mba  ({cfg})")
    assert json.loads(run(capsys, "occasional", "m5", "--json")[1])["occasional"] == ["m5", "mba"]
    assert json.loads(cfg.read_text()) == {"duck_mem": "8GB", "occasional": ["m5", "mba"]}   # the other setting stays
    assert run(capsys, "occasional", "--not", "m5")[1].startswith("occasional: mba ")
    code, out, err = run(capsys, "occasional", "mbaa")
    assert code == 2 and "no machine mbaa; it has m5, mba" in err and machines.occasional() == ["mba"]
    assert run(capsys, "occasional", "--not")[0] == run(capsys, "occasional", "--nope", "m5")[0] == 2
    code, out, err = run(capsys, "occasional", "--not", "mbaa")   # a slip of the finger is not silent
    assert (code, err) == (0, "mbaa: not marked before either") and out.startswith("occasional: mba ")
    os.rename(os.path.join(root, "parts/mba"), os.path.join(root, "gone"))
    code, out, err = run(capsys, "occasional")
    assert code == 0 and out.startswith("occasional: mba ") and "no machine mba (any more): relic5 occasional --not mba" in err


def test_streams_off_on_purpose(root, cfg, capsys, monkeypatch):
    """#467: said once on the hub, and /api/status hands it to every doctor."""
    monkeypatch.setenv("RELIC5_ROOT", root)
    machines.mark(["mba"])
    assert "streams_off" not in status(root, now=NOW)["freshness"]["machines"]["mba"]
    assert run(capsys, "streams-off", "mba:tools", "mba:thinking")[:2] == (0, f"streams-off: mba:thinking, mba:tools  ({cfg})")
    assert json.loads(cfg.read_text()) == {"occasional": ["mba"], "streams-off": ["mba:thinking", "mba:tools"]}   # the other setting stays
    f = status(root, now=NOW)["freshness"]["machines"]
    assert f["mba"]["streams_off"] == ["thinking", "tools"] and "streams_off" not in f["m5"]
    for wrong in ("mba", "mba:tool", "tools"):
        assert run(capsys, "streams-off", wrong)[0] == 2
    code, _, err = run(capsys, "streams-off", "mbaa:tools")
    assert code == 2 and "no machine mbaa; it has m5, mba" in err
    assert run(capsys, "streams-off", "--not", "mba:tools")[1].startswith("streams-off: mba:thinking ")
    assert run(capsys, "streams-off", "--not", "mba")[0] == 2 and machines.streams_off() == ["mba:thinking"]
    machines.mark(["gone:tool"], key="streams-off")   # as written by hand, with a slip: the command it advises works
    assert "relic5 streams-off --not gone:tool" in run(capsys, "streams-off")[2]
    assert run(capsys, "streams-off", "--not", "gone:tool")[:2] == (0, f"streams-off: mba:thinking  ({cfg})")
    os.makedirs(os.path.join(root, "index/_seals"), exist_ok=True)   # and a retired machine takes its marks along
    json.dump({"mba": {"2026-09": {"sealed_keys": "k", "sealed_rows": 1, "sealed_at": None, "resealed": 0, "held": {}, "recorded_at": "x"}}},
              open(os.path.join(root, "index/_seals/seals.json"), "w"))
    machines.mark(["m5:tools"], key="streams-off")
    assert run(capsys, "seals", "--root", root, "--retire", "mba", "--succeeded-by", "m5")[0] == 0
    assert (machines.streams_off(), machines.occasional()) == (["m5:tools"], [])


def test_the_command_is_the_hubs(root, cfg, capsys, monkeypatch, tmp_path):
    """On a machine that asks another one's hub the setting would go into a file no hub reads."""
    url, there = tmp_path / "hub-url", "http://hub-box.example.ts.net:8795"   # a name that none of our machines has
    url.write_text(there + "\n")
    monkeypatch.setenv("RELIC5_HUB_URL_FILE", str(url))
    monkeypatch.setenv("RELIC5_ROOT", root)
    code, _, err = run(capsys, "occasional", "mba")
    assert code == 2 and "run it there" in err and not cfg.exists()
    url.unlink()
    monkeypatch.setenv("RELIC5_URL", there)   # the same, named for this shell only
    code, _, err = run(capsys, "occasional", "mba")
    assert code == 2 and "run it there" in err and not cfg.exists()
    monkeypatch.setenv("RELIC5_URL", "http://127.0.0.1:8795")
    assert run(capsys, "occasional", "mba")[0] == 0 and machines.occasional() == ["mba"]


def test_a_broken_settings_file_is_not_written_over(root, cfg, capsys, monkeypatch):
    monkeypatch.setenv("RELIC5_ROOT", root)
    cfg.parent.mkdir()
    cfg.write_text('{"duck_mem": "8GB",}')
    assert machines.occasional() == []
    with pytest.raises(ValueError, match="put it right first"):
        machines.mark(["mba"])
    assert cfg.read_text() == '{"duck_mem": "8GB",}' and os.listdir(cfg.parent) == ["hub.json"]
    code, out, err = run(capsys, "occasional")   # not "none"
    assert code == 1 and out == "" and "put it right first" in err
    cfg.write_text('{"occasional": "mba"}')   # one name written by hand without the list
    assert machines.occasional() == ["mba"]


def test_two_commands_at_once_lose_nothing(cfg):
    """Each write is made from the file as it is at that moment, one writer at a time."""
    code = ("import sys; from relic5 import hubmem, machines\n"
            "for i in range(15): hubmem.put('duck_mem', '8GB') if sys.argv[1] == 'mem' else machines.mark([f'{sys.argv[1]}{i}'])")
    ps = [subprocess.Popen([sys.executable, "-c", code, who], env=os.environ | {"RELIC5_HUB_CONFIG": str(cfg)}) for who in ("a", "b", "c", "mem")]
    assert [p.wait() for p in ps] == [0] * 4
    c = json.loads(cfg.read_text())
    assert c["duck_mem"] == "8GB" and len(c["occasional"]) == 45
    assert os.listdir(cfg.parent) == ["hub.json"] and cfg.stat().st_mode & 0o777 == 0o600   # nothing left behind


def test_a_retired_machine_is_no_longer_occasional(root, cfg, capsys, monkeypatch, tmp_path):
    os.makedirs(os.path.join(root, "index/_seals"), exist_ok=True)
    json.dump({"mba": {"2026-09": {"sealed_keys": "k", "sealed_rows": 1, "sealed_at": None, "resealed": 0, "held": {}, "recorded_at": "x"}}},
              open(os.path.join(root, "index/_seals/seals.json"), "w"))
    machines.mark(["mba", "m5"])
    monkeypatch.setenv("RELIC5_ROOT", str(tmp_path / "live"))   # another store than this hub's own: its marks are not that one's
    code, out, _ = run(capsys, "seals", "--root", root, "--retire", "mba", "--succeeded-by", "m5")
    assert code == 0 and "1 sealed months moved" in out and machines.occasional() == ["m5", "mba"]
    monkeypatch.setenv("RELIC5_ROOT", root)
    code, _, err = run(capsys, "seals", "--root", root, "--retire", "mba", "--succeeded-by", "m5")   # nothing retired, nothing changed
    assert code == 1 and "no seal records" in err and machines.occasional() == ["m5", "mba"]
    json.dump({"mba": {"2026-09": {"sealed_keys": "k", "sealed_rows": 1, "sealed_at": None, "resealed": 0, "held": {}, "recorded_at": "x"}}},
              open(os.path.join(root, "index/_seals/seals.json"), "w"))
    code, out, _ = run(capsys, "seals", "--root", root, "--retire", "mba", "--succeeded-by", "m5")
    assert code == 0 and "mba: no longer marked as occasional" in out and machines.occasional() == ["m5"]


def test_the_terminal_view_says_why(root, cfg):
    from relic5.tui import status_lines
    hub(root, m5=("2026-12-23T15:38:27+0700", f"2026-12-23 11:24:08 {BAD}", "1.0"), mba=("2026-12-10T02:39:25+0700", f"2026-12-10 02:26:28 {BAD}", "1.0"))
    machines.mark(["mba"])
    out = "\n".join(status_lines(status(root, now=NOW)))
    assert "hub: text|1  (away: an occasional machine)" in out and "hub: text|1  (stale: the next import compares again)" in out


def test_two_names_in_one_string(root, cfg, capsys, monkeypatch):
    """Written by hand, {"occasional": "mba, white"}: two machines, and the command it advises works."""
    cfg.parent.mkdir(parents=True)
    cfg.write_text('{"occasional": "mba, white"}')
    assert machines.occasional() == ["mba", "white"]
    assert machines.mark(["white"], on=False) == ["mba"] and json.loads(cfg.read_text()) == {"occasional": ["mba"]}


def test_the_hub_by_one_of_its_addresses():
    """RELIC5_URL or hub-url can name this machine by an address."""
    assert not local.elsewhere("http://0.0.0.0:8795") and not local.elsewhere("http://127.0.0.2:8795") and not local.elsewhere("http://[::1]:8795")
    assert local.elsewhere("http://192.0.2.7:8795") and local.elsewhere("https://hub.example.com") and local.elsewhere("http://[2001:db8::7]:8795")


def test_index_takes_months_only(root, capsys):
    """A comment pasted behind the command (zsh hands it over as words) built none of these "months" and ended well."""
    with pytest.raises(SystemExit) as ex:
        cli.main(["index", "--wait", "#", "the", "months", "2026-10"])
    assert ex.value.code == 2 and "not a month: # the months" in capsys.readouterr().err
