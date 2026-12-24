"""bin/relic5-release-cli (#425): the Rust `relic5` of a release is built once, from the tag, tried, packed and attached, and nothing on a
release is ever replaced. Made-up `cargo`, `gh`, `otool`, `uv` …; a repo in a folder stands for GitHub's, a folder for the release's files."""
import hashlib
import json
import os
import re
import signal
import subprocess
import tarfile
import time
import zipfile
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

from test_install_cli import git, script

REPO = Path(__file__).resolve().parent.parent
VER = "26.12.24-alpha.1112"
TAG, FILE, SUMS = f"v{VER}", f"relic5_{VER}_macos-arm64.tar.gz", "SHA256SUMS"
WORK = "work/relic5-release-cli"   # its own folder in the one RELIC5_RELEASE_DIR names

STUBS = {
    "uname": 'echo "${MACHINE:-Darwin arm64}"',
    # the binary says the version of the source it was built from. The real one takes files that are older than its last build for built
    "cargo": """echo "cargo $*" >> "$HOME/log"; env | grep -E '^(CARGO|RUST|MACOSX|PROTOC|[A-Z_]*CFLAGS)' | tr '\\037' ' ' | sort > "$HOME/env"
[ -z "${CARGO_FAILS:-}" ] && [ -n "$(find src/main.rs -mmin -9)" ] || exit 101
[ -z "${HANGS:-}" ] || { mkdir -p "$CARGO_TARGET_DIR"; echo $$ > "$HOME/pid"; exec sleep 60; }
v=$(sed -nE 's/^version = "([0-9.]+)a([0-9]+)"$/\\1-alpha.\\2/p' ../pyproject.toml); at=$CARGO_TARGET_DIR/aarch64-apple-darwin/native; mkdir -p "$at"
printf '#!/bin/sh\\n# %s %s\\necho "relic5 %s (engine rs)"\\n' "$(cat src/main.rs)" "${INSIDE:-}" "${SAYS:-$v}" > "$at/relic5"; chmod +x "$at/relic5" """,
    "otool": """[ "$1" = -l ] && printf 'Load command 9\\n    platform 1\\n       minos %s\\n         sdk 27.2\\n' "${MINOS:-11.0}" && exit
printf 'relic5:\\n\\t%s (compatibility version 1.0.0, current version 1356.0.0)\\n\\t/System/Library/Frameworks/Security.framework/Security (compatibility version 1.0.0)\\n' "${LIB:-/usr/lib/libSystem.B.dylib}" """,
    "lipo": 'echo "${ARCH:-arm64}"',
    "codesign": 'exit "${UNSIGNED:-0}"',
    "scutil": 'echo "Desk of Somebody"',
    "protoc": "exit 0",
    # what it installs prints what pytest -rA does. The tests look for the rs engine there, and must not see the home of this machine
    "uv": """echo "uv $*" >> "$HOME/log"; mkdir -p .venv/bin; cat > .venv/bin/python <<END
#!/bin/sh
echo "pytest \\$*" >> "$HOME/log"; [ -x cli/target/native/relic5 ] && [ "\\$RELIC5_RUST_BIN" = "\\$PWD/cli/target/native/relic5" ] || exit 4
[ -z "\\${RELIC5_URL:-}\\${PYTEST_ADDOPTS:-}" ] && [ "\\$HOME" = "\\$PWD/home" ] && [ -d "\\$HOME" ] && [ "\\$RELIC5_ROOT" = "\\$HOME/relic5" ] || exit 5
echo "${TESTED:-PASSED} tests/test_rust_cli.py::test_native_engine_matches_the_core"; echo "18 passed"; exit "${TEST_RC:-0}"
END
chmod +x .venv/bin/python""",
}
GH = """#!/usr/bin/env python3
import hashlib, json, os, shutil, sys
from pathlib import Path
home, args = Path(os.environ["HOME"]), sys.argv[1:]
with open(home / "log", "a") as fh: fh.write("gh " + " ".join(args[:3]) + " " + os.path.basename(args[-1]) + "\\n")
at = home / "github" / (args[2] if args[0] == "release" else args[1].rsplit("/", 1)[1])
if not at.is_dir(): sys.exit("gh: Not Found (HTTP 404)")
if args[0] == "api":
    assert args[1].startswith("repos/{owner}/{repo}/releases/tags/")
    print(json.dumps({"assets": [{"name": p.name, "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest() if p.stat().st_size else None} for p in at.iterdir()]}))
else:
    assert args[:2] == ["release", "upload"] and len(args) == 4
    f = Path(args[3])
    if (at / f.name).exists(): sys.exit("asset under the same name already exists")
    if f.name == os.environ.get("UPLOAD_FAILS"): sys.exit("connection reset")
    shutil.copy(f, at)
    if os.environ.get("CUTS"): os.truncate(at / f.name, 20)
"""


@pytest.fixture
def m6(tmp_path):
    for name, text in STUBS.items():
        script(tmp_path / "stubs" / name, "#!/bin/sh\n" + text + "\n")
    script(tmp_path / "stubs/gh", GH)
    repo = tmp_path / "repo"
    for name in ("relic5-release-cli", "relic5-release", "relic5-install-cli"):
        script(repo / "bin" / name, (REPO / "bin" / name).read_text())
    (repo / "pyproject.toml").write_text('[project]\nname = "relic5"\nversion = "26.12.24a1112"\n')
    (repo / "LICENSE").write_text("free\n")
    (repo / "cli/src").mkdir(parents=True)
    (repo / "cli/src/main.rs").write_text("as released\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "bump", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
    git(repo, "tag", TAG)
    git(tmp_path, "clone", "-q", "--bare", str(repo), str(tmp_path / "origin.git"))
    git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
    # the checkout went on since: what is built is the tag all the same
    (repo / "cli/src/main.rs").write_text("newer\n")
    git(repo, "commit", "-qam", "newer")
    (tmp_path / "github" / TAG).mkdir(parents=True)
    return tmp_path


def make(home, *args, **env):
    e = {"HOME": str(home), "PATH": f"{home}/stubs:/usr/bin:/bin", "RELIC5_RELEASE_DIR": str(home / "work"), **env}
    r = subprocess.run([str(home / "repo/bin/relic5-release-cli"), *args], env=e, capture_output=True, text=True)
    log = (home / "log").read_text().splitlines() if (home / "log").exists() else []
    (home / "log").unlink(missing_ok=True)
    return r, log


def attached(home):
    return sorted(p.name for p in (home / "github" / TAG).iterdir())


def left(home):
    return sorted(str(p.relative_to(home / WORK)) for p in (home / WORK).rglob("*") if p.is_file() and p.name != "lock")


def test_built_from_the_tag_tried_and_attached(m6):
    r, log = make(m6, RELIC5_URL="http://127.0.0.1:8795")
    assert r.returncode == 0, r.stderr
    assert [x.split()[0] + " " + x.split()[1] for x in log] == ["gh api", "cargo build", "uv sync", "pytest -m", "gh release", "gh release", "gh api"]
    assert [x.split()[-1] for x in log if x.startswith("gh release")] == [FILE, SUMS], "the sums come last: until then an install builds"
    assert attached(m6) == [SUMS, FILE]
    at = m6 / "github" / TAG
    assert (at / SUMS).read_text() == f"{hashlib.sha256((at / FILE).read_bytes()).hexdigest()}  {FILE}\n"
    assert (at / FILE).read_bytes()[4:8] == bytes(4)   # gzip keeps a time of its own: none
    with tarfile.open(at / FILE) as t:
        assert [(i.name, i.mode, i.uid, i.gid, i.uname, i.gname, i.mtime) for i in t] == [("relic5", 0o755, 0, 0, "", "", 0), ("LICENSE", 0o644, 0, 0, "", "", 0)]
        assert b"as released" in t.extractfile("relic5").read()
    assert left(m6) == [], "no source, no build folder, no second copy"


def test_an_install_takes_what_was_attached(m6):
    assert make(m6)[0].returncode == 0
    git(m6 / "repo", "checkout", "-q", TAG)
    (m6 / "stubs/cargo").unlink()
    r = subprocess.run([str(m6 / "repo/bin/relic5-install-cli"), "--engine", "rs"], capture_output=True, text=True,
                       env={"HOME": str(m6), "PATH": f"{m6}/stubs:/usr/bin:/bin", "RELIC5_RELEASES": f"file://{m6}/github"})
    assert (r.returncode, r.stdout) == (0, f"relic5 {VER} (engine rs)\n"), r.stderr


def test_a_build_for_every_mac_whatever_this_one_is_set_to(m6):
    r, log = make(m6, RUSTFLAGS="-C target-cpu=native", CARGO_BUILD_RUSTFLAGS="-C target-cpu=native", CARGO_BUILD_TARGET="x86_64-apple-darwin", CARGO_BUILD_JOBS="4",
                  CARGO_PROFILE_NATIVE_LTO="off", MACOSX_DEPLOYMENT_TARGET="27.0", CFLAGS="-mcpu=native", TARGET_CFLAGS="-mcpu=native", CFLAGS_aarch64_apple_darwin="-mcpu=native")
    assert r.returncode == 0, r.stderr
    env = (m6 / "env").read_text()
    assert "native" not in env and "x86_64" not in env and "LTO" not in env and "27.0" not in env
    folders = [m6, m6 / ".cargo", m6.resolve() / WORK]
    assert "CARGO_ENCODED_RUSTFLAGS=-C target-cpu=apple-m1 " + " ".join(f"--remap-path-prefix={p}=/build" for p in folders) + "\n" in env
    assert "MACOSX_DEPLOYMENT_TARGET=11.0\n" in env and "CARGO_BUILD_JOBS=4\n" in env and "\nCFLAGS=" + " ".join(f"-ffile-prefix-map={p}=/build" for p in folders) + "\n" in env
    assert "--locked --profile native --features native --target aarch64-apple-darwin" in log[1]


@pytest.mark.parametrize("there", [FILE, SUMS])
def test_nothing_is_replaced_and_nothing_built_for_it(m6, there):
    (m6 / "github" / TAG / there).write_text("of somebody")
    r, log = make(m6)
    assert r.returncode == 1 and "not touching it" in r.stderr and len(log) == 1
    assert attached(m6) == [there] and (m6 / "github" / TAG / there).read_text() == "of somebody"


def test_without_a_release_there_is_nothing_to_do(m6):
    (m6 / "github" / TAG).rmdir()
    r, log = make(m6)
    assert r.returncode == 1 and "404" in r.stderr and len(log) == 1


def test_an_upload_that_broke_off_goes_on_without_a_build(m6):
    r, _ = make(m6, UPLOAD_FAILS=SUMS)
    assert r.returncode == 1 and "connection reset" in r.stderr and attached(m6) == [FILE]
    r, log = make(m6)
    assert r.returncode == 0, r.stderr
    assert [x.split()[1] for x in log] == ["api", "release", "api"] and attached(m6) == [SUMS, FILE] and left(m6) == []


def test_a_file_that_arrives_damaged_is_said(m6):
    r, _ = make(m6, CUTS="1")
    assert r.returncode == 1 and "does not have the files that were sent" in r.stderr and "attached to" not in r.stdout


def test_after_a_broken_upload_another_file_stays_too(m6):
    make(m6, UPLOAD_FAILS=FILE)
    (m6 / "github" / TAG / FILE).write_text("of somebody")
    r, log = make(m6)
    assert r.returncode == 1 and f"another {FILE}" in r.stderr and len(log) == 1
    assert attached(m6) == [FILE] and (m6 / "github" / TAG / FILE).read_text() == "of somebody"


@pytest.mark.parametrize("name", [FILE, SUMS])
@pytest.mark.parametrize("built", [True, False])
def test_what_is_left_of_an_upload(m6, name, built):
    """GitHub may keep an empty file with the name when an upload breaks off. Nobody deletes it here: the message says how."""
    if built:
        make(m6, "--dry-run")
    (m6 / "github" / TAG / name).touch()
    r, log = make(m6)
    assert r.returncode == 1 and len(log) == 1 and r.stderr.endswith(f"broke off. Delete what is left of it and run this again: gh release delete-asset {TAG} {name}\n")
    (m6 / "github" / TAG / name).unlink()
    r, log = make(m6)
    assert r.returncode == 0 and attached(m6) == [SUMS, FILE] and any(x.startswith("cargo") for x in log) is not built, r.stderr


def test_a_dry_run_asks_github_nothing_and_its_files_are_the_ones_attached_later(m6):
    r, log = make(m6, "--dry-run")
    assert r.returncode == 0 and "not attached" in r.stdout and not any(x.startswith("gh") for x in log), r.stderr
    assert attached(m6) == [] and left(m6) == [f"out/{TAG}/{SUMS}", f"out/{TAG}/by", f"out/{TAG}/{FILE}"]
    was = (m6 / WORK / "out" / TAG / FILE).read_bytes()
    (m6 / WORK / "out" / TAG).rename(m6 / "first")
    assert make(m6, "--dry-run")[0].returncode == 0 and (m6 / WORK / "out" / TAG / FILE).read_bytes() == was, "the same binary gives the same file"
    r, log = make(m6)
    assert r.returncode == 0 and not any(x.startswith("cargo") for x in log) and re.search(r"^built and tested 20\d\d-.*: not again$", r.stdout, re.M), r.stderr
    assert (m6 / "github" / TAG / FILE).read_bytes() == was


def damaged(m6):
    at = m6 / WORK / "out" / TAG / FILE
    at.write_bytes(at.read_bytes()[:-30])


def without(name):
    return lambda m6: (m6 / WORK / "out" / TAG / name).unlink()


def corrected_script(m6):
    with open(m6 / "repo/bin/relic5-release-cli", "a") as fh:
        fh.write("# better\n")


@pytest.mark.parametrize("since", [damaged, without(FILE), without(SUMS), without("by"), corrected_script])
def test_what_a_dry_run_left_is_taken_only_when_it_is_whole(m6, since):
    make(m6, "--dry-run")
    since(m6)
    r, log = make(m6)
    assert r.returncode == 0 and any(x.startswith("cargo") for x in log) and "not again" not in r.stdout, r.stderr
    at = m6 / "github" / TAG
    assert (at / SUMS).read_text() == f"{hashlib.sha256((at / FILE).read_bytes()).hexdigest()}  {FILE}\n" and left(m6) == []


@pytest.mark.parametrize("env, why", [({"SAYS": "1.0"}, "--version"), ({"ARCH": "x86_64 arm64"}, "not an arm64"), ({"LIB": "/opt/homebrew/lib/liblzma.5.dylib"}, "liblzma"),
                                      ({"MINOS": "27.0"}, "needs macOS"), ({"UNSIGNED": "1"}, "signature"), ({"INSIDE": "at HOME/x.rs"}, "the folder HOME"),
                                      ({"INSIDE": "/disk/crates/x.rs", "CARGO_HOME": "/disk/crates"}, "the folder /disk/crates"), ({"INSIDE": "/disk/nat/x.rs", "LOGNAME": "nat"}, "the user"),
                                      ({"INSIDE": "Desk of Somebody"}, "the computer"), ({"TESTED": "SKIPPED"}, "does not answer"), ({"TEST_RC": "1"}, "does not answer"),
                                      ({"CARGO_FAILS": "1"}, "the build failed")])
def test_a_binary_that_is_not_for_others_is_not_attached(m6, env, why):
    r, log = make(m6, **{k: v.replace("HOME", str(m6)) for k, v in env.items()})
    assert r.returncode == 1 and why.replace("HOME", str(m6)) in r.stderr, r.stderr
    assert attached(m6) == [] and not (m6 / WORK / "out" / TAG).exists() and not any(x.startswith("gh release") for x in log)


def test_a_tag_that_is_another_one_on_github(m6):
    git(m6 / "repo", "tag", "-f", TAG)
    r, log = make(m6)
    assert r.returncode == 1 and "git fetch" in r.stderr and len(log) == 1 and attached(m6) == []


def test_a_tag_whose_version_is_another(m6):
    git(m6 / "repo", "tag", "v26.12.25-alpha.1", TAG)
    git(m6 / "repo", "push", "-q", "origin", "v26.12.25-alpha.1")
    r, log = make(m6, "v26.12.25-alpha.1", "--dry-run")
    assert r.returncode == 1 and "another version" in r.stderr and log == []


def test_a_short_name_may_be_a_part_of_a_word(m6):
    r, _ = make(m6, LOGNAME="nat", INSIDE="alternative")
    assert r.returncode == 0, r.stderr


def test_the_build_folder_stays_only_on_request(m6):
    r, _ = make(m6, "--dry-run", "--keep")
    assert r.returncode == 0 and left(m6)[-1] == "target/aarch64-apple-darwin/native/relic5"
    assert r.stderr == f"relic5-release-cli: the build folder is still there: {m6.resolve() / WORK / 'target'}\n"
    r, _ = make(m6)
    assert (r.returncode, r.stderr, left(m6)) == (0, "", [])


def test_a_build_that_fails_names_its_folder(m6):
    r, _ = make(m6, TEST_RC="1")
    assert r.returncode == 1 and r.stderr.endswith(f"the build folder is still there: {m6.resolve() / WORK / 'target'}\n")


def test_stopped_in_the_middle(m6):
    e = {"HOME": str(m6), "PATH": f"{m6}/stubs:/usr/bin:/bin", "RELIC5_RELEASE_DIR": str(m6 / "work"), "HANGS": "1"}
    p = subprocess.Popen([str(m6 / "repo/bin/relic5-release-cli")], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(200):
        if (m6 / "pid").exists() and (m6 / "pid").read_text().strip():
            break
        time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    _, err = p.communicate(timeout=20)
    assert p.returncode == 1 and err.startswith("relic5-release-cli: stopped\n") and "the build folder is still there" in err
    with pytest.raises(ProcessLookupError):   # cargo ended with it
        os.kill(int((m6 / "pid").read_text()), 0)


def test_what_else_lies_in_the_folder_given_stays(m6):
    mine = [m6 / "work" / name for name in ("src/thesis.txt", "target/other.bin", "out/new/letter.txt")]
    for p in mine:
        p.parent.mkdir(parents=True)
        p.write_text("the only copy")
    r, _ = make(m6)
    assert r.returncode == 0 and all(p.read_text() == "the only copy" for p in mine), r.stderr


def test_a_folder_given_from_here(m6):
    (m6 / "here").mkdir()
    e = {"HOME": str(m6), "PATH": f"{m6}/stubs:/usr/bin:/bin", "RELIC5_RELEASE_DIR": "build"}
    r = subprocess.run([str(m6 / "repo/bin/relic5-release-cli")], env=e, cwd=m6 / "here", capture_output=True, text=True)
    assert r.returncode == 0 and attached(m6) == [SUMS, FILE] and (m6 / "here/build/relic5-release-cli/lock").exists(), r.stderr


def test_a_space_in_a_folder_is_said_first(m6):
    r, log = make(m6, RELIC5_RELEASE_DIR=str(m6 / "Big Disk"))
    assert r.returncode == 1 and "a space in the name of a folder" in r.stderr and log == [] and not (m6 / "Big Disk").exists()


def test_the_tests_left_out_are_there(m6):
    """They ask what the small build says of itself. One that is renamed would fail at the end of half an hour of building."""
    r, log = make(m6, PYTEST_ADDOPTS="--color=yes")
    assert r.returncode == 0, r.stderr
    ran = next(x for x in log if x.startswith("pytest"))
    names = re.findall(r"not (\w+)", ran)
    assert len(names) == 4 and "--color=no" in ran
    tests = (REPO / "tests/test_rust_cli.py").read_text()
    assert all(f"def {name}(" in tests for name in names) and "test_native_engine_matches_the_core" not in names


def test_where_and_how_it_runs(m6):
    r, log = make(m6, MACHINE="Linux x86_64")
    assert r.returncode == 1 and "Apple-silicon" in r.stderr and log == []
    for args in (["--clobber"], [TAG, TAG]):
        assert make(m6, *args)[0].returncode == 2
    assert make(m6, "../x")[0].returncode == 1


def test_two_at_a_time(m6):
    import fcntl
    (m6 / WORK).mkdir(parents=True)
    with open(m6 / WORK / "lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        r, log = make(m6)
    assert r.returncode == 1 and "another one is at work" in r.stderr and log == []


def test_a_machine_without_protoc(m6, monkeypatch):
    loader = SourceFileLoader("release_cli", str(REPO / "bin/relic5-release-cli"))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    mod = module_from_spec(spec_from_loader("release_cli", loader))
    loader.exec_module(mod)
    with zipfile.ZipFile(m6 / "protoc.zip", "w") as z:
        z.writestr("bin/protoc", "#!/bin/sh\necho it runs\n")
        z.writestr("include/google/protobuf/any.proto", "x")
    (m6 / WORK).mkdir(parents=True)
    monkeypatch.setattr(mod, "WORK", m6 / WORK)
    monkeypatch.setattr(mod, "PROTOC", f"file://{m6}/protoc.zip")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("PROTOC", raising=False)
    monkeypatch.setattr(mod.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="not the file it was"):
        mod.protoc()
    assert not (m6 / WORK / "protoc-37.1").exists()
    monkeypatch.setattr(mod, "PROTOC_SHA", hashlib.sha256((m6 / "protoc.zip").read_bytes()).hexdigest())
    at = mod.protoc()
    assert subprocess.run([at], capture_output=True, text=True).stdout == "it runs\n"
    (m6 / "protoc.zip").unlink()
    assert mod.protoc() == at, "and it is kept"
    monkeypatch.setenv("PROTOC", "/mine")
    assert mod.protoc() == "/mine"
    assert json.dumps(left(m6)) == json.dumps(["protoc-37.1/bin/protoc", "protoc-37.1/include/google/protobuf/any.proto"])
