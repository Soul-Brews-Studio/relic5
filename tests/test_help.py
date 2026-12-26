"""#497: `relic5 <command> --help` and `-h` print the lines of that command and do nothing else, for every command that `relic5 --help`
names, in the Python core and in the Rust binary (that part is skipped when it is not built, like tests/test_rust_cli.py)."""
import os, re, socket, subprocess, sys

import pytest

from relic5 import cli
from test_rust_cli import RUST

HERE = os.path.dirname(__file__)
COMMANDS = list(dict.fromkeys(re.findall(r"^  relic5 (\w[\w-]*)", cli.__doc__ or "", re.M)))
PARTS = [[sys.executable, "-m", "relic5.cli"],
         pytest.param([RUST], marks=pytest.mark.skipif(not os.path.exists(RUST), reason="Rust CLI not built (cd cli && cargo build --release)"))]


@pytest.fixture
def run(tmp_path):
    """Run it in an empty home, beside a hub that must not be asked. After each run the home must still be empty."""
    home, core = tmp_path / "home", tmp_path / "relic5-core"
    home.mkdir()
    core.write_text(f'#!/bin/sh\nexec {sys.executable} -m relic5.cli "$@"\n')
    core.chmod(0o755)
    with socket.create_server(("127.0.0.1", 0)) as hub:
        hub.setblocking(False)
        url = f"http://127.0.0.1:{hub.getsockname()[1]}"
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "PYTHONPATH": os.path.join(HERE, "..", "src"), "RELIC5_CORE": str(core),
               "RELIC5_URL": url, "HINDSIGHT_URL": url}

        def go(*argv):
            r = subprocess.run(argv, env=env, cwd=home, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            assert list(home.iterdir()) == [], argv
            with pytest.raises(BlockingIOError):   # nobody has called
                hub.accept()
            return r.returncode, r.stdout, r.stderr
        yield go


@pytest.mark.parametrize("part", PARTS, ids=["core", "rust"])
@pytest.mark.parametrize("cmd", COMMANDS)
def test_every_command_has_its_help(run, part, cmd):
    rc, out, err = run(*part, cmd, "--help")
    assert (rc, err) == (0, "") and f"relic5 {cmd}" in out and len(out) < 2500, (rc, out, err)
    assert run(*part, cmd, "-h") == (0, out, "")
    if part == [RUST] and cmd in ("import", "link"):   # a longer help of their own
        assert out.startswith({"import": "relic5 import: one manual import", "link": "usage: relic5 link"}[cmd])
    else:
        assert out == cli.help_of(cmd) + "\n"


@pytest.mark.parametrize("part", PARTS, ids=["core", "rust"])
def test_help_wins_over_what_stands_beside_it(run, part):
    for line in ("search some words --semantic --help", "index --force --help", "token new box --help", "import relic3 --all -h",
                 "import repair-meta box --help", "sync --all --json --help", "tail -f -h", "hindsight retain a fact --help"):
        cmd = line.split()[0]
        assert run(*part, *line.split()) == (0, cli.help_of(cmd) + "\n", ""), line


@pytest.mark.parametrize("part", PARTS, ids=["core", "rust"])
def test_an_unknown_command_is_still_unknown(run, part):
    for cmd in ("nosuch", "sear", "searc.", "--json"):
        assert run(*part, cmd, "--help") == (2, "", f"unknown command '{cmd}'\n  relic5 --help\n")


def test_import_help_beside_an_unknown_word(run):
    if not os.path.exists(RUST):
        pytest.skip("Rust CLI not built")
    rc, out, err = run(RUST, "import", "--dry-run", "--help")
    assert rc == 0 and out.startswith("relic5 import: one manual import") and err == ""


@pytest.mark.parametrize("part", PARTS, ids=["core", "rust"])
def test_after_two_dashes_it_is_a_word(part, tmp_path):
    """The search runs: with no store at the root it ends in that error, and prints no help."""
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "PYTHONPATH": os.path.join(HERE, "..", "src"), "RELIC5_LOCAL": "1",
           "RELIC5_ROOT": str(tmp_path / "none"), "RELIC5_CORE": str(tmp_path / "no-core")}
    for word in ("--help", "-h"):
        r = subprocess.run([*part, "search", "--", word], env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 1 and r.stdout == "" and "no store" in r.stderr, r


def test_the_help_belongs_to_one_command():
    assert cli.help_of("tail").count("\n") == 1 and "-f: keep following" in cli.help_of("tail")   # with the line below it
    assert len(re.findall(r"^  relic5 skills", cli.help_of("skills"), re.M)) == 5
    assert "relic5 links" not in cli.help_of("link") and "relic5 --version" not in cli.help_of("open")
    assert "Client settings" not in cli.help_of(COMMANDS[-1])


def test_no_command_is_missing_in_the_help():
    """One that the help does not name would have none of its own, and its code would run."""
    py = open(os.path.join(HERE, "../src/relic5/cli.py")).read()
    rs = open(os.path.join(HERE, "../cli/src/main.rs")).read()
    there = set(re.findall(r'^    (?:el)?if cmd == "([\w-]+)"', py, re.M)) | set(re.findall(r'^        "(\w+)"[^=\n]*=>', rs, re.M))
    for group in re.findall(r"^    elif cmd in \(([^)]*)\)", py, re.M):
        there |= set(re.findall(r'"([\w-]+)"', group))
    assert there - set(COMMANDS) == {"local-worker", "local-call"}   # the two that relic5 calls itself
