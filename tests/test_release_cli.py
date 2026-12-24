"""bin/relic5-release-cli (#425): the Rust `relic5` of a release is built once, from the tag, tried, packed and attached, and nothing on a
release is ever replaced. Made-up `cargo`, `gh`, `otool`, `uv` …; a repo in a folder stands for GitHub's, a folder for the release's files."""
import hashlib
import json
import os
import subprocess
import tarfile
import zipfile
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

from test_install_cli import git, script

REPO = Path(__file__).resolve().parent.parent
VER = "26.12.24-alpha.1112"
TAG, FILE, SUMS = f"v{VER}", f"relic5_{VER}_macos-arm64.tar.gz", "SHA256SUMS"

STUBS = {
    "uname": 'echo "${MACHINE:-Darwin arm64}"',
    # the binary says the version of the source it was built from. The real one takes files that are older than its last build for built
    "cargo": """echo "cargo $*" >> "$HOME/log"; env | grep -E '^(CARGO|RUST|MACOSX|PROTOC|[A-Z_]*CFLAGS)' | tr '\\037' ' ' | sort > "$HOME/env"
[ -z "${CARGO_FAILS:-}" ] && [ -n "$(find src/main.rs -mmin -9)" ] || exit 101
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
[ -z "\\${RELIC5_URL:-}" ] && [ "\\$HOME" = "\\$PWD/home" ] && [ -d "\\$HOME" ] && [ "\\$RELIC5_ROOT" = "\\$HOME/relic5" ] || exit 5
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
    return sorted(str(p.relative_to(home / "work")) for p in (home / "work").rglob("*") if p.is_file() and p.name != "lock")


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
    assert f"CARGO_ENCODED_RUSTFLAGS=-C target-cpu=apple-m1 --remap-path-prefix={m6}=/build" in env
    assert "MACOSX_DEPLOYMENT_TARGET=11.0\n" in env and "CARGO_BUILD_JOBS=4\n" in env and f"CFLAGS=-ffile-prefix-map={m6}=/build" in env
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


@pytest.mark.parametrize("of_somebody", ["another file", ""])   # empty: GitHub knows the name, and the file never came
def test_after_a_broken_upload_another_file_stays_too(m6, of_somebody):
    make(m6, UPLOAD_FAILS=FILE)
    (m6 / "github" / TAG / FILE).write_text(of_somebody)
    r, log = make(m6)
    assert r.returncode == 1 and f"another {FILE}" in r.stderr and len(log) == 1
    assert attached(m6) == [FILE] and (m6 / "github" / TAG / FILE).read_text() == of_somebody


def test_a_dry_run_asks_github_nothing_and_its_files_are_the_ones_attached_later(m6):
    r, log = make(m6, "--dry-run")
    assert r.returncode == 0 and "not attached" in r.stdout and not any(x.startswith("gh") for x in log), r.stderr
    assert attached(m6) == [] and left(m6) == [f"out/{TAG}/{SUMS}", f"out/{TAG}/{FILE}"]
    was = (m6 / "work/out" / TAG / FILE).read_bytes()
    (m6 / "work/out" / TAG).rename(m6 / "first")
    assert make(m6, "--dry-run")[0].returncode == 0 and (m6 / "work/out" / TAG / FILE).read_bytes() == was, "the same binary gives the same file"
    r, log = make(m6)
    assert r.returncode == 0 and not any(x.startswith("cargo") for x in log), r.stderr
    assert (m6 / "github" / TAG / FILE).read_bytes() == was


@pytest.mark.parametrize("env, why", [({"SAYS": "1.0"}, "--version"), ({"ARCH": "x86_64 arm64"}, "not an arm64"), ({"LIB": "/opt/homebrew/lib/liblzma.5.dylib"}, "liblzma"),
                                      ({"MINOS": "27.0"}, "needs macOS"), ({"UNSIGNED": "1"}, "signature"), ({"INSIDE": "at HOME/x.rs"}, "the home folder"),
                                      ({"INSIDE": "Desk of Somebody"}, "the computer"), ({"TESTED": "SKIPPED"}, "does not answer"), ({"TEST_RC": "1"}, "does not answer"),
                                      ({"CARGO_FAILS": "1"}, "the build failed")])
def test_a_binary_that_is_not_for_others_is_not_attached(m6, env, why):
    r, log = make(m6, **{k: v.replace("HOME", str(m6)) for k, v in env.items()})
    assert r.returncode == 1 and why in r.stderr, r.stderr
    assert attached(m6) == [] and not (m6 / "work/out" / TAG).exists() and not any(x.startswith("gh release") for x in log)


def test_a_tag_that_is_another_one_on_github(m6):
    git(m6 / "repo", "tag", "-f", TAG)
    r, log = make(m6)
    assert r.returncode == 1 and "git fetch" in r.stderr and len(log) == 1 and attached(m6) == []


def test_a_tag_whose_version_is_another(m6):
    git(m6 / "repo", "tag", "v26.12.25-alpha.1", TAG)
    git(m6 / "repo", "push", "-q", "origin", "v26.12.25-alpha.1")
    r, log = make(m6, "v26.12.25-alpha.1", "--dry-run")
    assert r.returncode == 1 and "another version" in r.stderr and log == []


def test_the_build_folder_stays_only_on_request(m6):
    assert make(m6, "--keep")[0].returncode == 0
    assert left(m6) == ["target/aarch64-apple-darwin/native/relic5"]


def test_where_and_how_it_runs(m6):
    r, log = make(m6, MACHINE="Linux x86_64")
    assert r.returncode == 1 and "Apple-silicon" in r.stderr and log == []
    for args in (["--clobber"], [TAG, TAG]):
        assert make(m6, *args)[0].returncode == 2
    assert make(m6, "../x")[0].returncode == 1


def test_two_at_a_time(m6):
    import fcntl
    (m6 / "work").mkdir()
    with open(m6 / "work/lock", "w") as fh:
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
    (m6 / "work").mkdir()
    monkeypatch.setattr(mod, "WORK", m6 / "work")
    monkeypatch.setattr(mod, "PROTOC", f"file://{m6}/protoc.zip")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("PROTOC", raising=False)
    monkeypatch.setattr(mod.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="not the file it was"):
        mod.protoc()
    assert not (m6 / "work/protoc-37.1").exists()
    monkeypatch.setattr(mod, "PROTOC_SHA", hashlib.sha256((m6 / "protoc.zip").read_bytes()).hexdigest())
    at = mod.protoc()
    assert subprocess.run([at], capture_output=True, text=True).stdout == "it runs\n"
    (m6 / "protoc.zip").unlink()
    assert mod.protoc() == at, "and it is kept"
    monkeypatch.setenv("PROTOC", "/mine")
    assert mod.protoc() == "/mine"
    assert json.dumps(left(m6)) == json.dumps(["protoc-37.1/bin/protoc", "protoc-37.1/include/google/protobuf/any.proto"])
