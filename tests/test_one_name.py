"""Names that are one to a Mac's disk (#469): what a push says of them, what the hub's status says, and the copy of a store to another disk.
Linux tells case apart, a Mac's own disk does not: the tests ask the disk they are on, or stand in for the hub's answer."""
import json, os, shutil, subprocess, sys

import pytest

from relic5 import storecopy as SC
from relic5.fetch import folding

from conftest import row, write_parquet, COLS
from test_push import env, push  # noqa: F401  (a fixture)


def tells_apart(d):
    (d / "Probe").mkdir()
    return not (d / "probe").exists()


# the hub's shell with a disk that ignores case, or a Mac's that tells it apart: only the one question is answered here
HUB = """#!/bin/sh
while [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done
shift
export HOME="$FAKE_HUB_HOME"
case "$*" in *"-ef"*) echo asked >> "$HOME/asked"; [ -z "${HUB_SAYS:-}" ] || exit "$HUB_SAYS";; esac
cd "$HOME" && exec sh -c "$*"
"""


@pytest.fixture
def notes(env, tmp_path):
    """A machine with two pairs of notes, one of them the same inside, one pair of accents, and one name alone."""
    src, hub, e = env
    (tmp_path / "fakebin/ssh").write_text(HUB)
    p = tmp_path / "home/.claude/projects/-w/memory"
    p.mkdir(parents=True)
    (p / "Alone.md").write_text("x")
    apart = tells_apart(tmp_path)
    if apart:
        for n, t in (("Dust.md", "1"), ("dust.md", "2"), ("Same.md", "s"), ("same.md", "s"), ("caf\u00e9.md", "a"), ("cafe\u0301.md", "b")):
            (p / n).write_text(t)
    return hub, dict(e, RELIC5_CONFIG="0"), apart, p


@pytest.mark.parametrize("says, files, differ", [("0", 3, 2), ("4", 1, 1), ("1", 0, 0)])
def test_a_push_counts_the_names_that_become_one(notes, says, files, differ):
    hub, e, apart, p = notes
    if not apart:
        pytest.skip("this disk cannot hold a pair")
    if len(list(p.iterdir())) == 6:      # a Mac's volume that tells case apart, and still not the two ways to write an accent
        files, differ = {"0": (2, 1)}.get(says, (0, 0))
    r = push(dict(e, HUB_SAYS=says))
    assert r.returncode == 0, r.stderr
    v = json.load(open(hub / "relic5/parts/m5/_versions.json"))
    if files:
        assert f"one name       {files} of these files" in r.stdout and f"; {differ} say something" in r.stdout
        assert v["one-name"] == {"files": files, "differ": differ}
    else:
        assert "one name" not in r.stdout and "one-name" not in v
    dry = push(dict(e, HUB_SAYS=says), "-n")
    assert ("one name " in dry.stdout) == bool(files)


def test_the_hub_is_asked_only_when_there_is_a_pair(notes):
    hub, e, apart, p = notes
    if apart:
        for f in p.iterdir():
            if f.name != "Alone.md":
                f.unlink()
    r = push(e)
    assert r.returncode == 0 and not (hub / "asked").exists() and "one name" not in r.stdout and not r.stderr


def test_what_the_hub_is_asked_is_true_of_this_disk(tmp_path):
    """The question as it stands in the script, to a shell here: 0 when case is ignored, 4 when only accents are one, else 1."""
    text = open(os.path.join(os.path.dirname(SC.__file__), "../../bin/relic5-push")).read()
    line = next(x for x in text.splitlines() if "-ef" in x and "on_hub" in x)
    hub = tmp_path / "parts/m5"
    hub.mkdir(parents=True)
    rc = subprocess.run(["sh", "-c", f'on_hub() {{ sh -c "$1"; }}; target={hub}; MACHINE=m5\n{line}\nexit $?']).returncode
    fold = folding(str(tmp_path))
    assert rc == (1 if fold is None else 0 if fold("A") == fold("a") else 4)
    assert [p.name for p in (tmp_path / "parts").iterdir()] == ["m5"] and not list(hub.iterdir())   # nothing left behind
    assert (fold is None or fold("A") != fold("a")) == tells_apart(tmp_path)


def test_the_status_says_what_is_missing(tmp_path):
    from relic5.status import status
    for m, one in (("m5", {"files": 9, "differ": 2}), ("m6", {"files": 9, "differ": 0}), ("mba", None)):
        write_parquet(str(tmp_path / f"parts/{m}/text/2026-10.parquet"), COLS, [row("hello", "2026-10-23T09:00:00.000Z")])
        (tmp_path / f"parts/{m}/_versions.json").write_text(json.dumps({"machine": m, "at": "2026-12-26T10:00:00+0700"} | ({"one-name": one} if one else {})))
    s = status(str(tmp_path))
    told = [w for w in s["warnings"] if "take" in w]
    assert len(told) == 1 and told[0].startswith("machine m5: 2 file(s) are not here") and "9 such names" in told[0]
    assert s["versions"]["m6"]["one-name"]["files"] == 9    # no loss, so no warning: still to be read
    for odd in ("nine", ["files", 9], {"differ": "many"}, {"differ": None}):    # a machine wrote it: what is no count is no warning, and no error
        (tmp_path / "parts/m6/_versions.json").write_text(json.dumps({"machine": "m6", "at": "2026-12-26T10:00:00+0700", "one-name": odd}))
        assert not [w for w in status(str(tmp_path))["warnings"] if "take" in w and "m6" in w]


@pytest.fixture
def store(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    write_parquet(str(old / "parts/m5/text/2026-10.parquet"), COLS, [row("hello", "2026-10-23T09:00:00.000Z"), row("you", "2026-10-23T09:01:00.000Z")])
    (old / "parts/m5/git").mkdir()
    (old / "parts/m5/git/a.log").write_text("log")
    (old / "fetch/before").mkdir(parents=True)
    (old / "fetch/before/x").write_text("x")
    os.symlink("parts", old / "link")
    new.mkdir()
    return old, new


def test_the_comparison_of_two_stores(store, capsys):
    old, new = store
    shutil.copytree(old / "parts", new / "parts")
    os.symlink("parts", new / "link")
    assert SC.compare(str(old), str(new))                                    # fetch/ is not asked for
    out = capsys.readouterr().out
    assert [x.split()[1:4] for x in out.splitlines() if x.endswith(" text")] == [["2", "->", "2"]]
    (new / "parts/m5/git/a.log").write_text("lag")                             # as long as before
    assert not SC.compare(str(old), str(new)) and "not the same: 1 files" in capsys.readouterr().out
    (new / "parts/m5/git/a.log").unlink()
    (new / "more").write_text("")
    assert not SC.compare(str(old), str(new))
    out = capsys.readouterr().out
    assert "not there: 1 files, as parts/m5/git/a.log" in out and "only there: 1 files" in out


def test_what_the_copy_refuses(store, monkeypatch, capsys):
    old, new = store
    assert SC.main([str(old)]) == 2 and SC.main([str(new), str(old)]) == 2    # no store there
    assert SC.main([str(old), str(old / "parts")]) == 2
    assert SC.main([str(old), str(new)]) == 2 and "same volume" in capsys.readouterr().err
    monkeypatch.setenv("RELIC5_ROOT", str(new))
    assert SC.main([str(old), str(new)]) == 2 and "in use here" in capsys.readouterr().err
    assert not list(new.iterdir())


def test_the_copy(store, capsys):
    """The part below the refusals: on a disk that ignores case it stops and leaves nothing, on one that does not it copies all."""
    old, new = store
    fold = folding(str(old))
    if fold and fold("A") == fold("a"):
        with pytest.raises(SC.Stop, match="Case-sensitive APFS"):
            SC.copy(str(old), str(new))
        assert not list(new.iterdir())
    else:
        SC.copy(str(old), str(new))
        assert SC.compare(str(old), str(new)) and not (new / "fetch").exists()
