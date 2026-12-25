"""bin/relic5-install-cli (#408): the Rust `relic5` is built first and then put in place in one step. A made-up `cargo` and `uv` say what
~/.local/bin/relic5 is while they work: a new Claude session or a hook may start it at any time.
And it takes the binary of the release (#425) when that is the right one: a made-up checkout, a made-up release in a folder."""
import hashlib
import os
import shutil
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
# the machine's own curl, with the exit code that -f promises: with --retry, the 8.14.1 of macOS says 0 for a file that is not
# there (test_a_curl_that_hides_a_missing_file)
CURL = """#!/bin/sh
PATH=/usr/bin:/bin
for a; do [ "${last:-}" != -o ] || out=$a; last=$a; done
curl "$@" || exit
[ -e "$out" ] || exit 37
"""


def script(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


@pytest.fixture
def home(tmp_path):
    script(tmp_path / "stubs/cargo", CARGO)
    script(tmp_path / "stubs/uv", UV)
    script(tmp_path / "stubs/uname", '#!/bin/sh\n[ "$*" = -sm ] && echo "${MACHINE:-Linux x86_64}" || echo "${MACHINE:-Linux x86_64}" | cut -d" " -f1\n')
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


def test_it_says_that_the_python_part_stays_old(home):
    """m5, 2026-12-26: a machine was renewed without --core, and its MCP server kept the bug that the release had repaired."""
    says = "relic5-core: MCP, hooks and most commands) stays v1. Both: "
    assert "stays" not in install(home)[0].stderr   # no Python part of its own, as on the hub
    script(home / ".local/bin/relic5-core", '#!/bin/sh\necho "relic5 v1"\n')
    r, _ = install(home)
    assert r.returncode == 0 and says in r.stderr and r.stderr.rstrip().endswith("bin/relic5-install-cli --core --engine py"), r.stderr
    r, _ = install(home, "--core", "--engine", "rs")
    assert r.returncode == 0 and "stays" not in r.stderr, r.stderr
    assert "stays" not in install(home)[0].stderr   # both are v2 now


def test_what_is_missing_is_said_first(home):
    (home / "stubs/uv").unlink()
    r, log = install(home, "--core")
    assert r.returncode == 1 and "uv not found" in r.stderr and not log
    for args in (["--engine", "x"], ["--engine"], ["what"]):
        assert install(home, *args)[0].returncode == 2
    assert (is_now(home), names(home)) == ("relic5 v1 (rust)", ["relic5"])


# ── the binary of the release (#425) ──
VER, FILE = "26.12.24-alpha.1112", "relic5_26.12.24-alpha.1112_macos-arm64.tar.gz"
READY = f"relic5 {VER} (engine rs)"


def git(at: Path, *args: str, **more: str) -> None:
    env = {"HOME": str(at), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", **more}
    subprocess.run(["git", "-c", "init.defaultBranch=alpha", "-c", "commit.gpgsign=false", *args], cwd=at, env=env, check=True, capture_output=True)


def release(home: Path, says: str = READY, member: str = "relic5", sums: str | None = None) -> Path:
    """What bin/relic5-release-cli attaches, in a folder that stands for GitHub."""
    at = home / "releases" / f"v{VER}"
    script(home / "packed" / member, f'#!/bin/sh\necho "{says}"\n')
    at.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-czf", str(at / FILE), "-C", str(home / "packed"), member], check=True)
    (at / "SHA256SUMS").write_text(sums if sums is not None else f"{hashlib.sha256((at / FILE).read_bytes()).hexdigest()}  {FILE}\n")
    return at


@pytest.fixture
def mac(home):
    """An Apple-silicon Mac with a checkout at the tag, and the release with its files."""
    repo = home / "repo"
    script(repo / "bin/relic5-install-cli", Path(REPO, "bin/relic5-install-cli").read_text())
    (repo / "pyproject.toml").write_text('[project]\nname = "relic5"\nversion = "26.12.24a1112"\n')
    (repo / "cli/src").mkdir(parents=True)
    (repo / "cli/src/main.rs").write_text("fn main() {}\n")
    (repo / ".gitignore").write_text("target\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "bump")
    git(repo, "tag", f"v{VER}")
    release(home)
    script(home / "stubs/curl", CURL)
    return home


def get(home: Path, *args: str, at: str = "repo", **env: str):
    e = {"HOME": str(home), "PATH": f"{home}/stubs:/usr/bin:/bin", "RELIC5_RELEASES": f"file://{home}/releases", "MACHINE": "Darwin arm64", **env}
    r = subprocess.run([str(home / at / "bin/relic5-install-cli"), *(args or ("--engine", "rs"))], env=e, capture_output=True, text=True)
    return r, (home / "log").read_text().splitlines() if (home / "log").exists() else []


def test_the_binary_of_the_release_needs_no_cargo(mac):
    (mac / "stubs/cargo").unlink()
    r, log = get(mac)
    assert (r.returncode, r.stdout, log) == (0, READY + "\n", []), r.stderr
    assert "nothing to build" in r.stderr and is_now(mac) == READY
    assert names(mac) == ["relic5", "relic5.bak-v1"] and is_now(mac, "relic5.bak-v1") == "relic5 v1 (rust)"
    assert os.access(mac / ".local/bin/relic5", os.X_OK)


def test_with_the_core_it_goes_over_the_python_one(mac):
    r, log = get(mac, "--core", "--engine", "rs")
    assert r.returncode == 0, r.stderr
    assert [x.split()[0] for x in log] == ["uv", "while"] and log[1] == "while uv installs: relic5 v1 (rust)"
    assert r.stdout == READY + "\nrelic5-core v2 (python)\n" and is_now(mac) == READY


@pytest.mark.parametrize("args", [["--engine", "rs", "--build"], ["--build", "--engine", "rs"], ["--engine", "py"], []])
def test_when_it_is_built_as_before(mac, args):
    r, log = get(mac, *(args or ("--core",)))
    assert r.returncode == 0, r.stderr
    assert log[0].startswith("cargo install") and ("--features native" in log[0]) is ("rs" in args)
    assert "building" not in r.stderr and is_now(mac) == "relic5 v2 (rust)"


def newer_cli(mac):
    (mac / "repo/cli/src/main.rs").write_text("fn main() { }\n")


def newer_cli_committed(mac):
    newer_cli(mac)
    git(mac / "repo", "commit", "-qam", "a change after the release")


def a_new_file(mac):
    (mac / "repo/cli/src/new.rs").touch()


def no_release(mac):
    git(mac / "repo", "tag", "-d", f"v{VER}")


def not_attached(mac):
    (mac / "releases" / f"v{VER}" / FILE).unlink()


def no_sums(mac):
    (mac / "releases" / f"v{VER}" / "SHA256SUMS").unlink()


def nothing_attached(mac):
    not_attached(mac)
    no_sums(mac)


def sums_of_another(mac):
    release(mac, sums=f"{'0' * 64}  {FILE}\n")


def sums_without_it(mac):
    release(mac, sums=f"{'0' * 64}  relic5_{VER}_linux-x86_64.tar.gz\n")


def broken_file(mac):
    at = release(mac)
    (at / FILE).write_bytes((at / FILE).read_bytes()[:-30])


def another_version(mac):
    release(mac, says="relic5 26.12.24-alpha.1113 (engine rs)")


def the_small_engine(mac):
    release(mac, says=f"relic5 {VER}")


def another_member(mac):
    release(mac, member="relic6")


@pytest.mark.parametrize("what, why", [(newer_cli, "cli/ here is not"), (newer_cli_committed, "cli/ here is not"), (a_new_file, "cli/ here is not"),
                                       (no_release, "does not know the release"), (not_attached, f"/{FILE} (a release has none"), (no_sums, "/SHA256SUMS (a release has none"),
                                       (nothing_attached, "/SHA256SUMS (a release has none"),
                                       (sums_of_another, "sha256"), (sums_without_it, "sha256"), (broken_file, "sha256"),
                                       (another_version, "does not hold"), (the_small_engine, "does not hold"), (another_member, "does not hold")])
def test_what_does_not_fit_is_built(mac, what, why):
    what(mac)
    r, log = get(mac)
    assert r.returncode == 0, r.stderr
    assert r.stderr.startswith("building relic5 here: ") and why in r.stderr
    assert "--features native" in log[0] and is_now(mac) == "relic5 v2 (rust)"
    assert names(mac) == ["relic5", "relic5.bak-v1"]


SILENT = '#!/bin/sh\nPATH=/usr/bin:/bin\ncurl "$@" || :\n'


@pytest.mark.parametrize("what", [not_attached, no_sums, nothing_attached])
def test_a_curl_that_hides_a_missing_file(mac, what):
    """With --retry, the curl 8.14.1 of macOS ends with 0 for a file that is not there. Nothing comes in by that: it is built."""
    script(mac / "stubs/curl", SILENT)
    what(mac)
    r, _ = get(mac)
    assert (r.returncode, is_now(mac), names(mac)) == (0, "relic5 v2 (rust)", ["relic5", "relic5.bak-v1"]), r.stderr


@pytest.mark.parametrize("what", [not_attached, no_sums, nothing_attached])
def test_the_reason_when_curl_hides_a_missing_file(mac, what):
    script(mac / "stubs/curl", SILENT)
    what(mac)
    assert get(mac)[0].stderr.startswith("building relic5 here: could not get ")


@pytest.mark.parametrize("machine", ["Darwin x86_64", "Linux aarch64", "Linux x86_64"])
def test_only_for_apple_silicon(mac, machine):
    r, log = get(mac, MACHINE=machine)
    assert (r.returncode, is_now(mac)) == (0, "relic5 v2 (rust)") and "Apple-silicon" in r.stderr and "--features native" in log[0]


@pytest.mark.parametrize("arm", ["1", "0"])
def test_an_intel_terminal_on_apple_silicon(mac, arm):
    """uname says x86_64 there, and the binary runs all the same."""
    script(mac / "stubs/sysctl", f'#!/bin/sh\n[ "$*" = "-n hw.optional.arm64" ] && echo {arm}\n')
    r, log = get(mac, MACHINE="Darwin x86_64")
    assert (r.returncode, is_now(mac)) == (0, READY if arm == "1" else "relic5 v2 (rust)"), r.stderr


def test_a_copy_inside_another_checkout_is_built(mac):
    """A copy without .git in a folder that the checkout around it ignores: git would compare that checkout's cli/."""
    shutil.copytree(mac / "repo", mac / "repo/target/copy", ignore=shutil.ignore_patterns(".git", "target"))
    (mac / "repo/target/copy/cli/src/main.rs").write_text("fn main() { other }\n")
    r, log = get(mac, at="repo/target/copy")
    assert (r.returncode, is_now(mac)) == (0, "relic5 v2 (rust)") and "cli/ here is not" in r.stderr, r.stderr


@pytest.mark.parametrize("how, want", [("", "ssh -o"), ("env", "-p 2222"), ("config", "-i key")])
def test_a_fetch_over_ssh_asks_nothing(mac, how, want):
    """With an unknown host or a locked key ssh asks at the terminal and waits for ever (#425)."""
    script(mac / "stubs/ssh", '#!/bin/sh\necho "ssh $*" >> "$HOME/log"\nexit 255\n')
    git(mac / "repo", "remote", "add", "origin", "git@github.com:somebody/relic5.git")
    if how == "config":
        git(mac / "repo", "config", "core.sshCommand", "ssh -i key")
    no_release(mac)
    r, log = get(mac, **({"GIT_SSH_COMMAND": "ssh -p 2222"} if how == "env" else {}))
    asked = [x for x in log if x.startswith("ssh ")]
    assert asked and all("-o BatchMode=yes -o ConnectTimeout=10" in x and want in x for x in asked), log
    assert (r.returncode, is_now(mac)) == (0, "relic5 v2 (rust)") and "does not know the release" in r.stderr


def test_no_fit_and_no_cargo_changes_nothing(mac):
    (mac / "stubs/cargo").unlink()
    sums_of_another(mac)
    r, _ = get(mac)
    assert r.returncode == 1 and "sha256" in r.stderr and "cargo not found" in r.stderr
    assert (is_now(mac), names(mac)) == ("relic5 v1 (rust)", ["relic5"])


def test_what_is_built_later_does_not_matter(mac):
    """A build folder of its own, and changes outside cli/, are no reason to build."""
    (mac / "repo/cli/target").mkdir()
    (mac / "repo/cli/target/x").touch()
    (mac / "repo/README.md").write_text("new\n")
    r, log = get(mac)
    assert (r.returncode, log, is_now(mac)) == (0, [], READY), r.stderr


def test_a_tag_that_is_not_here_yet_is_fetched(mac):
    git(mac, "clone", "-q", str(mac / "repo"), str(mac / "origin"))
    git(mac / "repo", "remote", "add", "origin", str(mac / "origin"))
    no_release(mac)
    r, log = get(mac)
    assert (r.returncode, log, is_now(mac)) == (0, [], READY), r.stderr
