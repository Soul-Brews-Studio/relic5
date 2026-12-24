"""archive.py: sealed months of ~/.claude/projects move to ~/.relic5-archive, verified first, never rm (#367).
Everything runs on a temp HOME with a fake ~/.claude/projects."""
import json, os, tarfile, time
from datetime import datetime

import pytest
import zstandard

from relic5 import archive
from relic5.parts import BKK


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=BKK).timestamp()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("RELIC5_ROOT", str(tmp_path / "relic5"))
    monkeypatch.delenv("RELIC5_ARCHIVE_CONFIG", raising=False)
    monkeypatch.setenv("RELIC5_MACHINE", "testbox")
    h = tmp_path
    proj = h / ".claude" / "projects" / "-opt-x"
    proj.mkdir(parents=True)
    state = ["path\tdev\tino\tsize\toffset\ttail_hash"]
    files = {"old-1": ("2026-09-10T12:00:00", b'{"a":1}\n' * 50), "old-2": ("2026-09-20T12:00:00", b'{"b":2}\n' * 30),
             "aug": ("2026-08-10T12:00:00", b'{"c":3}\n'), "open": (datetime.now(BKK).strftime("%Y-%m-%dT00:00:01"), b'{"d":4}\n')}
    for n, (t, data) in files.items():
        p = proj / f"{n}.jsonl"
        p.write_bytes(data)
        os.utime(p, (ts(t), ts(t)))
        state.append(f"{p}\t1\t1\t{len(data)}\t{len(data)}\t7")
    scan = h / ".relic-scan"
    (scan / "meta").mkdir(parents=True)
    (scan / "_state.tsv").write_text("\n".join(state) + "\n")
    seal = lambda m: {"month": m, "sealed": True, "sealed_at": "2026-10-24T02:41:47Z", "sealed_keys": "k"}
    (scan / "meta" / "months.json").write_text(json.dumps({"months": [seal("2026-09"), seal("2026-08")]}))
    days = h / "relic5" / "index" / "_seals" / "days"
    days.mkdir(parents=True)
    (days / "2026-09.json").write_text(json.dumps({"machines": {"testbox": {"sealed_keys": "k"}}}))          # Sept is reconciled on the hub, August is only sealed
    cfg = h / ".config" / "relic5"
    cfg.mkdir(parents=True)
    (cfg / "archive.json").write_text('{"apply": true}')
    return h


def test_dry_run_names_what_would_move_and_changes_nothing(home, capsys):
    before = sorted(os.listdir(home / ".claude/projects/-opt-x"))
    assert archive.cli("archive", []) == 0
    out = capsys.readouterr().out
    assert "2026-09" in out and "2 files" in out and "dry run: 2 files" in out
    assert "2026-08  stays: sealed, but no seal-day record" in out
    assert sorted(os.listdir(home / ".claude/projects/-opt-x")) == before and not (home / ".relic5-archive").exists()


def test_an_index_that_forgets_gone_sessions_is_not_archived(home, capsys):
    s = home / ".relic-scan/_state.tsv"
    s.write_text(s.read_text().replace("\ttail_hash", "").replace("\t7\n", "\n"))   # as an older relic-scan writes it
    before = sorted(os.listdir(home / ".claude/projects/-opt-x"))
    assert archive.cli("archive", ["--apply"]) == 2
    err = capsys.readouterr().err
    assert "forgets title, folder and branch" in err and "Nothing was changed" in err
    assert sorted(os.listdir(home / ".claude/projects/-opt-x")) == before and not (home / ".relic5-archive").exists()
    assert archive.cli("archive", []) == 0   # the dry run still counts, and says what is missing
    out = capsys.readouterr().out
    assert "dry run: 2 files" in out and "not yet: the index in" in out


def test_apply_needs_the_machines_opt_in(home, capsys):
    (home / ".config/relic5/archive.json").write_text("{}")
    assert archive.cli("archive", ["--apply"]) == 2
    assert "has not opted in" in capsys.readouterr().err
    assert (home / ".claude/projects/-opt-x/old-1.jsonl").exists() and not (home / ".relic5-archive").exists()


def test_apply_archives_verifies_then_moves_never_deletes(home):
    proj, arch = home / ".claude/projects/-opt-x", home / ".relic5-archive"
    data = (proj / "old-1.jsonl").read_bytes()
    assert archive.cli("archive", ["--apply"]) == 0
    assert not (proj / "old-1.jsonl").exists() and not (proj / "old-2.jsonl").exists()
    assert (proj / "aug.jsonl").exists() and (proj / "open.jsonl").exists()          # unreconciled and open months stay
    assert (arch / ".held/2026-09/-opt-x/old-1.jsonl").read_bytes() == data       # moved, not removed
    man = json.loads((arch / "2026-09.json").read_text())
    assert man["sha256"] == archive.sha256_file(str(arch / "2026-09.tar.zst")) and len(man["moved"]) == 2
    with open(arch / "2026-09.tar.zst", "rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as z, tarfile.open(fileobj=z, mode="r|") as t:
        assert sorted(ti.name for ti in t) == ["-opt-x/old-1.jsonl", "-opt-x/old-2.jsonl"]


def test_only_files_matching_what_relic_scan_read_are_eligible(home, capsys):
    proj = home / ".claude/projects/-opt-x"
    with open(proj / "old-1.jsonl", "ab") as f:                       # grew after relic-scan read it (mtime put back)
        f.write(b"more\n")
    os.utime(proj / "old-1.jsonl", (ts("2026-09-10T12:00:00"),) * 2)
    late = proj / "old-3.jsonl"                                       # never read by relic-scan
    late.write_bytes(b"x\n")
    os.utime(late, (ts("2026-09-11T12:00:00"),) * 2)
    assert archive.cli("archive", []) == 0
    out = capsys.readouterr().out
    assert "1 files" in out and "size differs from what relic-scan read" in out and "not read by relic-scan" in out


def test_a_file_written_after_the_seal_stays(home, capsys):
    p = home / ".claude/projects/-opt-x/old-2.jsonl"
    months = home / ".relic-scan/meta/months.json"                    # the seal was cut on Sep 15, old-2 (Sep 20) is later
    months.write_text(months.read_text().replace("2026-10-24T02:41:47Z", "2026-09-15T00:00:00Z"))
    assert archive.cli("archive", []) == 0
    assert "written after the seal" in capsys.readouterr().out


def test_mtime_rechecked_just_before_moving(home, monkeypatch):
    cfg = archive.load_cfg()
    pls, _ = archive.plan(cfg)
    p = home / ".claude/projects/-opt-x/old-1.jsonl"
    real = archive.verify

    def verify_then_write(c, man):                                   # a session writes between verify and move
        r = real(c, man)
        with open(p, "ab") as f:
            f.write(b"{}\n")
        return r
    monkeypatch.setattr(archive, "verify", verify_then_write)
    r = archive.apply_month(cfg, pls[0])
    assert r["moved"] == 1 and list(r["kept"].values()) == ["written to since the seal: stays"]
    assert p.exists() and not (home / ".claude/projects/-opt-x/old-2.jsonl").exists()


def test_a_bad_archive_moves_nothing(home, monkeypatch, capsys):
    monkeypatch.setattr(archive.zstandard.ZstdDecompressor, "stream_reader", lambda *a, **k: (_ for _ in ()).throw(zstandard.ZstdError("boom")))
    assert archive.cli("archive", ["--apply"]) == 1
    assert (home / ".claude/projects/-opt-x/old-1.jsonl").exists()
    assert not (home / ".relic5-archive/.held").exists() and "did not verify" in capsys.readouterr().err


def test_unarchive_from_held_and_from_the_archive(home):
    proj, arch = home / ".claude/projects/-opt-x", home / ".relic5-archive"
    data = (proj / "old-1.jsonl").read_bytes()
    mt = (proj / "old-1.jsonl").stat().st_mtime_ns
    assert archive.cli("archive", ["--apply"]) == 0
    assert archive.cli("unarchive", ["old-1"]) == 0                   # the held copy goes back
    assert (proj / "old-1.jsonl").read_bytes() == data and (proj / "old-1.jsonl").stat().st_mtime_ns == mt
    assert not (arch / ".held/2026-09/-opt-x/old-1.jsonl").exists()
    os.rename(arch / ".held/2026-09/-opt-x/old-2.jsonl", home / "elsewhere")   # held copy lost: extract from the archive
    assert archive.cli("unarchive", ["old-2"]) == 0
    assert (proj / "old-2.jsonl").read_bytes() == b'{"b":2}\n' * 30
    assert abs((proj / "old-2.jsonl").stat().st_mtime - ts("2026-09-20T12:00:00")) < 1
    assert archive.cli("unarchive", ["old-2"]) == 1                   # nothing archived by that name any more
    assert archive.cli("unarchive", ["nope"]) == 1 and archive.cli("unarchive", []) == 2


def test_unarchive_never_overwrites(home):
    assert archive.cli("archive", ["--apply"]) == 0
    p = home / ".claude/projects/-opt-x/old-1.jsonl"
    p.write_bytes(b"new session\n")
    assert archive.cli("unarchive", ["old-1"]) == 1 and p.read_bytes() == b"new session\n"


def _day(home, rec):
    (home / "relic5/index/_seals/days/2026-09.json").write_text(json.dumps(rec))


def test_default_archive_dir_is_not_an_agent_home_for_relic_scan(home):
    base = os.path.basename(archive.load_cfg().archive)
    assert not base.lower().startswith(archive.AGENT_HOME_PREFIXES) and not archive.walked_by_relic_scan(base)
    (home / ".config/relic5/archive.json").write_text('{"apply": true, "archive": "~/.claude-archive"}')
    with pytest.raises(archive.ArchiveError, match="walked by relic-scan"):
        archive.load_cfg()
    assert archive.cli("archive", ["--apply"]) == 1 and (home / ".claude/projects/-opt-x/old-1.jsonl").exists()


@pytest.mark.parametrize("rec, why", [
    ({"machines": {"other": {"sealed_keys": "zzz"}}}, "no entry for machine 'testbox'"),
    ({"machines": {"testbox": {"sealed_keys": "zzz"}}}, "different seal for this machine"),
    ({"machines": {"testbox": {"sealed_keys": "k"}}, "amendments": [{"machine": "testbox", "sealed_to": "k2"}]}, "different seal"),
])
def test_month_stays_unless_the_record_holds_this_machines_seal(home, capsys, rec, why):
    _day(home, rec)
    assert archive.cli("archive", []) == 0
    out = capsys.readouterr().out
    assert "2026-09  stays: " in out and why in out and "dry run: 0 files" in out


def test_an_amendment_that_ends_at_the_local_seal_counts(home, capsys):
    _day(home, {"machines": {"testbox": {"sealed_keys": "old"}}, "amendments": [{"machine": "testbox", "sealed_to": "k"}]})
    assert archive.cli("archive", []) == 0 and "dry run: 2 files" in capsys.readouterr().out


def test_unarchive_finds_files_moved_by_a_run_that_died(home, monkeypatch):
    real, calls = os.rename, []

    def dying(a, b):
        calls.append(a)
        if len(calls) == 2:
            raise KeyboardInterrupt
        real(a, b)
    monkeypatch.setattr(archive.os, "rename", dying)
    with pytest.raises(KeyboardInterrupt):
        archive.apply_month(archive.load_cfg(), archive.plan(archive.load_cfg())[0][0])
    monkeypatch.setattr(archive.os, "rename", real)
    proj = home / ".claude/projects/-opt-x"
    assert not (proj / "old-1.jsonl").exists()               # renamed into .held/, and "moved" never written
    assert archive.cli("unarchive", ["old-1"]) == 0 and (proj / "old-1.jsonl").exists()


def test_a_restored_session_is_not_archived_again(home, capsys):
    assert archive.cli("archive", ["--apply"]) == 0
    assert archive.cli("unarchive", ["old-1"]) == 0
    capsys.readouterr()
    assert archive.cli("archive", []) == 0
    out = capsys.readouterr().out
    assert "restored by unarchive" in out and "dry run: 0 files" in out


@pytest.mark.parametrize("args", [["--apply", "2026-9"], ["--apply", "--aply"], ["--apply", "sept"], ["--dry-run", "2026-13"]])
def test_a_bad_month_or_flag_exits_2_and_moves_nothing(home, capsys, args):
    assert archive.cli("archive", args) == 2
    assert (home / ".claude/projects/-opt-x/old-1.jsonl").exists() and not (home / ".relic5-archive").exists()
    assert capsys.readouterr().err


def test_unarchive_brings_back_the_subagent_files_too(home):
    proj = home / ".claude/projects/-opt-x"
    sub = proj / "old-1" / "subagents"
    sub.mkdir(parents=True)
    f = sub / "agent-a1.jsonl"
    f.write_bytes(b'{"s":1}\n')
    os.utime(f, (ts("2026-09-11T12:00:00"),) * 2)
    with open(home / ".relic-scan/_state.tsv", "a") as s:
        s.write(f"{f}\t1\t9\t8\t8\n")
    assert archive.cli("archive", ["--apply"]) == 0 and not f.exists()
    assert archive.cli("unarchive", ["old-1"]) == 0
    assert f.read_bytes() == b'{"s":1}\n' and (proj / "old-1.jsonl").exists()


def test_a_failed_verify_with_part_in_the_archive_path_is_a_clean_error(home, monkeypatch, capsys):
    (home / ".config/relic5/archive.json").write_text(json.dumps({"apply": True, "archive": str(home / "x.parts-archive")}))
    monkeypatch.setattr(archive.zstandard.ZstdDecompressor, "stream_reader", lambda *a, **k: (_ for _ in ()).throw(zstandard.ZstdError("boom")))
    assert archive.cli("archive", ["--apply"]) == 1
    assert "did not verify" in capsys.readouterr().err and (home / "x.parts-archive/2026-09.tar.zst.failed").exists()


def test_a_second_apply_while_one_runs_is_refused(home, capsys):
    import fcntl
    os.makedirs(home / ".relic5-archive")
    with open(home / ".relic5-archive/_lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert archive.cli("archive", ["--apply"]) == 1
    assert "already running" in capsys.readouterr().err and (home / ".claude/projects/-opt-x/old-1.jsonl").exists()


def test_held_copies_are_out_of_relic_scans_walk(home):
    """relic-scan (scan.rs find_homes) does not enter a hidden folder below a root's own children unless it is named
    like an agent home. Every held original must sit under one, or its <uuid>.jsonl name makes a new home of it."""
    assert archive.cli("archive", ["--apply"]) == 0
    held = [p.relative_to(home).parts for p in (home / ".relic5-archive").rglob("*.jsonl")]
    assert len(held) == 2
    for parts in held:
        assert any(d.startswith(".") and not archive.walked_by_relic_scan(d) for d in parts[1:-1]), parts
