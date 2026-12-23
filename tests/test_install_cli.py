"""bin/relic5-install-cli (#408): the Rust `relic5` is built first and then put in place in one step. A made-up `cargo` and `uv` say what
~/.local/bin/relic5 is while they work: a new Claude session or a hook may start it at any time."""
import os
import subprocess
from pathlib import Path

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAY = 'say() { echo "$1: $("$HOME/.local/bin/relic5" --version 2>&1 || echo MISSING)" >> "$HOME/log"; }\n'
CARGO = "#!/bin/sh\n" + SAY + """
echo "cargo $*" >> "$HOME/log"
say "while cargo builds"
[ -z "${CARGO_FAILS:-}" ] || exit 101
while [ $# -gt 0 ]; do [ "$1" != --root ] || root=$2; shift; done
mkdir -p "$root/bin"; printf '#!/bin/sh\\necho "relic5 v2 (rust)"\\n' > "$root/bin/relic5"; chmod +x "$root/bin/relic5"
"""
# as uv 0.13.7 does it: with --force the names of an installed tool are deleted at the start; without it a file that is not uv's is not
# written over when the tool is new; the names are made at the end
UV = "#!/bin/sh\n" + SAY + """
tools=$HOME/tools; b=$HOME/.local/bin; receipt=$tools/relic5/uv-receipt.toml
[ "$2" != dir ] || { echo "$tools"; exit 0; }
echo "uv $*" >> "$HOME/log"
case " $* " in *" --force "*) [ ! -e "$receipt" ] || rm -f "$b/relic5" "$b/relic5-core" ;; *) [ -e "$receipt" ] || { echo "Executable already exists: relic5" >&2; exit 2; } ;; esac
say "while uv installs"
[ "${UV_FAILS:-}" != 1 ] || exit 1
mkdir -p "$tools/relic5"; touch "$receipt"
for n in relic5 relic5-core; do printf '#!/bin/sh\\necho "%s v2 (python)"\\n' $n > "$tools/relic5/$n"; chmod +x "$tools/relic5/$n"; ln -sf "$tools/relic5/$n" "$b/$n"; done
[ "${UV_FAILS:-}" != late ] || exit 1
"""


def script(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


@pytest.fixture
def home(tmp_path):
    script(tmp_path / "stubs/cargo", CARGO)
    script(tmp_path / "stubs/uv", UV)
    script(tmp_path / ".local/bin/relic5", '#!/bin/sh\necho "relic5 v1 (rust)"\n')
    return tmp_path


def install(home: Path, *args: str, path: str | None = None, **env: str):
    e = {"HOME": str(home), "PATH": path or f"{home}/stubs:/usr/bin:/bin", **env}
    r = subprocess.run([os.path.join(REPO, "bin/relic5-install-cli"), *args], env=e, capture_output=True, text=True)
    log = (home / "log").read_text().splitlines() if (home / "log").exists() else []
    return r, log


def is_now(home: Path, name: str = "relic5") -> str:
    return subprocess.run([str(home / ".local/bin" / name), "--version"], capture_output=True, text=True).stdout.strip()


def names(home: Path) -> list[str]:
    return sorted(p.name for p in (home / ".local/bin").iterdir())


def test_the_old_one_works_until_the_new_one_is_built(home):
    r, log = install(home)
    assert r.returncode == 0, r.stderr
    assert log[1] == "while cargo builds: relic5 v1 (rust)"
    assert "--features" not in log[0] and " --path cli " in log[0]
    assert (r.stdout, is_now(home)) == ("relic5 v2 (rust)\n", "relic5 v2 (rust)")
    assert names(home) == ["relic5", "relic5.bak-v1"], "the replaced one is kept, and nothing else"
    assert is_now(home, "relic5.bak-v1") == "relic5 v1 (rust)"


@pytest.mark.parametrize("args", [[], ["--core", "--engine", "rs"]])
def test_a_failed_build_changes_nothing(home, args):
    r, log = install(home, *args, CARGO_FAILS="1")
    assert r.returncode == 101 and not any(x.startswith("uv ") for x in log)
    assert (is_now(home), names(home)) == ("relic5 v1 (rust)", ["relic5"])


@pytest.mark.parametrize("installed", [False, True])
def test_the_rust_one_is_there_while_uv_works(home, installed):
    if installed:
        (home / "tools/relic5").mkdir(parents=True)
        (home / "tools/relic5/uv-receipt.toml").touch()
    r, log = install(home, "--core", "--engine", "rs")
    assert r.returncode == 0, r.stderr
    assert "--profile native --features native" in log[0]
    assert ("--force" in log[2]) is not installed, log[2]
    assert log[3] == "while uv installs: relic5 v1 (rust)"
    assert r.stdout == "relic5 v2 (rust)\nrelic5-core v2 (python)\n"
    assert not (home / ".local/bin/relic5").is_symlink() and is_now(home, "relic5.bak-v1") == "relic5 v1 (rust)"
    assert names(home) == ["relic5", "relic5-core", "relic5.bak-v1"]


@pytest.mark.parametrize("how", ["1", "late"])
def test_when_uv_fails_the_old_one_is_as_it_was(home, how):
    r, _ = install(home, "--core", UV_FAILS=how)
    assert (r.returncode, is_now(home)) == (1, "relic5 v1 (rust)")
    assert not [n for n in names(home) if n.startswith(".")]


def test_a_machine_without_one(home):
    (home / ".local/bin/relic5").unlink()
    r, _ = install(home, "--core")
    assert (r.returncode, names(home)) == (0, ["relic5", "relic5-core"]), r.stderr


def test_what_is_missing_is_said_first(home):
    (home / "stubs/uv").unlink()
    r, log = install(home, "--core")
    assert r.returncode == 1 and "uv not found" in r.stderr and not log
    for args in (["--engine", "x"], ["--engine"], ["what"]):
        assert install(home, *args)[0].returncode == 2
    assert (is_now(home), names(home)) == ("relic5 v1 (rust)", ["relic5"])
