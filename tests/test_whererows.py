"""bin/relic5-where-rows (src/relic5/whererows.py): which stores have rows of a session. Counts only, whatever it finds."""
import os
import shutil
import subprocess

import pytest

from relic5 import whererows
from test_skiplist import CHILD, COLS, MAIN, REPO, WORD, everything, listed, pq, push, row, world  # noqa: F401 (world is a fixture)

TOOL = os.path.join(REPO, "bin/relic5-where-rows")


def look(e, *args, tool=TOOL):
    return subprocess.run([tool, *map(str, args)], env=e, capture_output=True, text=True)


def test_before_and_after_a_session_is_listed(world):  # noqa: F811
    e, _, _, hub = world
    push(e)
    before = everything(hub)
    r = look(e, "--ids", MAIN[:8], hub / "relic5")
    assert r.returncode == 3 and r.stderr == ""
    first, there = r.stdout.splitlines()
    assert first.endswith("relic5: 1 store") and there.startswith("  .: ")
    assert "m5 text 5 rows 2026-10-15..2026-10-15; m5 thinking 1 rows 2026-10-15..2026-10-15; m5 tools 1 rows" in there
    assert "m5 session table 4 sessions" in there and "m5 memory notes " in there and "m5 session readings 2" in there
    for private in (WORD, MAIN[:8], CHILD, "/home/x"):
        assert private not in r.stdout
    assert everything(hub) == before                       # it only reads
    p = listed(e)
    push(e)
    r = look(e, hub / "relic5")                            # the ids are those on the list
    assert r.returncode == 3 and "m5-kept-import text 5 rows" in r.stdout and " m5 text" not in r.stdout and "m5 session" not in r.stdout
    os.remove(p)
    r = look(e, hub / "relic5")
    assert r.returncode == 2 and "no session is named" in r.stderr and r.stdout == ""


def test_notes_that_name_it(world):  # noqa: F811
    """The same rule as for a push: a vault note with its id in the text, a memory note that only its name ties to it."""
    e, src, _, hub = world
    vault = COLS.replace("src_path, src_line BIGINT", "path, section, title")
    pq(f"{src}/vault/notes.parquet", vault, [{**row(t, "vault:1", "2026-10-01T10:00:00.000Z"), "path": f"/w/{n}.md"} for n, t in enumerate((f"by {MAIN[:8]}", "by 12ab34cd", f"session: {MAIN}"))])
    with open(f"{e['HOME']}/.claude/projects/-q/memory/about-{MAIN[:8]}.md", "w") as f:
        f.write("no id in here\n")
    push(e)
    r = look(e, "--ids", MAIN, hub / "relic5")
    assert r.returncode == 3 and "m5 vault 2 rows 2026-10-01..2026-10-01" in r.stdout and "m5 memory notes 2" in r.stdout, r.stdout + r.stderr


def test_every_snapshot_of_a_backup(world, tmp_path):  # noqa: F811
    e, _, _, hub = world
    push(e)
    for day in ("2026-10-16", "2026-10-17"):
        shutil.copytree(hub / "relic5", tmp_path / "backup" / day)
    (tmp_path / "backup/latest").symlink_to(tmp_path / "backup/2026-10-17")
    shutil.rmtree(tmp_path / "backup/2026-10-17/parts/m5")
    shutil.rmtree(tmp_path / "backup/2026-10-17/readings")
    r = look(e, "--ids", MAIN, tmp_path / "backup", tmp_path / "backup/2026-10-16")
    lines = r.stdout.splitlines()
    assert r.returncode == 3 and lines[0].endswith("backup: 2 stores")
    assert lines[1].startswith("  2026-10-16: m5 text 5 rows") and lines[2] == "  2026-10-17: nothing of them"
    assert lines[3].endswith("2026-10-16: 1 store") and len(lines) == 4            # looked at already
    r = look(e, "--ids", "12ab34cd", tmp_path / "backup")
    assert r.returncode == 0 and r.stdout.count("nothing of them") == 2 and r.stderr == ""


def test_what_cannot_be_read_is_not_nothing(world, tmp_path):  # noqa: F811
    e, _, _, hub = world
    push(e)
    (hub / "relic5/parts/m5/text/2026-11.parquet").write_text("no parquet")
    r = look(e, "--ids", "12ab34cd", hub / "relic5")
    assert r.returncode == 2 and "1 could not be read" in r.stderr and "text/2026-11.parquet" in r.stderr
    r = look(e, "--ids", MAIN, hub / "relic5")
    assert r.returncode == 3 and "m5 text 5 rows" in r.stdout and "1 could not be read" in r.stderr
    r = look(e, "--ids", MAIN, tmp_path / "not-there")
    assert r.returncode == 2 and "no such folder" in r.stdout
    closed = tmp_path / "closed"
    closed.mkdir(mode=0)
    try:
        if not os.access(closed, os.R_OK):                 # root reads it all the same
            assert look(e, "--ids", MAIN, closed).returncode == 2
    finally:
        closed.chmod(0o700)


@pytest.mark.parametrize("ids", ["", ",", "1234567", "2026-10-15", "relic-scan", "1234abcd,x"])
def test_what_is_no_session_id(world, ids):  # noqa: F811
    e, _, _, hub = world
    r = look(e, "--ids", ids, hub)
    assert r.returncode == 2 and r.stdout == "" and "session" in r.stderr


def test_one_machine_knows_who_runs_under_whom(world):  # noqa: F811
    """The rows of a session under a listed one lie in another machine's folder, whose table does not say whose it is."""
    e, src, scan, hub = world
    push(e)
    other = hub / "relic5/parts/mba"
    shutil.copytree(hub / "relic5/parts/m5", other)
    (other / "meta/sessions.parquet").unlink()
    r = look(e, "--ids", MAIN, hub / "relic5")
    assert "mba text 5 rows" in r.stdout and "mba session table" not in r.stdout


def test_ids_are_put_in_order():
    assert whererows.ids_from(" 77CC88DD ,4c1d0e5f,77cc88dd") == ["77cc88dd", "4c1d0e5f"]
