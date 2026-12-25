"""bin/relic5-mirror: the parts that need no second machine (arguments, the store check, the status comparison)."""
import json, os, plistlib, re, shutil, subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).parent.parent / "bin" / "relic5-mirror"


def run(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(BIN), *args], capture_output=True, text=True, env={**os.environ, **env})


def test_usage_and_host_check() -> None:
    assert run().returncode == 2
    assert run("sync").returncode == 2
    r = run("sync", "-oProxyCommand=x")
    assert r.returncode == 2 and "plain ssh name" in r.stderr
    assert run("sync", "a;b").returncode == 2
    assert "plain ssh name" in run("sync", "host=-x").stderr
    assert "unknown command" in run("nope", "box").stderr


def test_sync_refuses_a_folder_that_is_no_store(tmp_path: Path) -> None:
    r = run("sync", "box", RELIC5_ROOT=str(tmp_path))
    assert r.returncode == 2 and "not a hub store" in r.stderr


def test_the_mirrors_job_is_not_a_background_one() -> None:
    """#482: a LaunchAgent without `ProcessType` gets the CPU after every other program of a busy Mac."""
    text = BIN.read_text().split("<<PLIST\n")[1].split("\nPLIST\n")[0].replace('\\"', '"')
    job = plistlib.loads(text.encode())
    assert job["ProcessType"] == "Interactive" and job["KeepAlive"] is True


def test_status_comparison(tmp_path: Path) -> None:
    """The comparison is the python block after `status)`: run it on two status documents."""
    src = BIN.read_text()
    body = src.split("<<'PY'")[2].split("\nPY\n")[0]
    month = {"month": "2026-11", "sealed": True, "rows": {"text": 5, "tools": 7}}
    hub = {"code": {"version": "1"}, "rows": {"text": 5}, "months": {"total": 1, "sealed": 1, "open": None, "list": [month]}}
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(hub))
    b.write_text(json.dumps(hub))
    same = subprocess.run(["python3", "-c", body, str(a), str(b), "box"], capture_output=True, text=True)
    assert same.returncode == 0 and "matches the hub" in same.stdout
    b.write_text(json.dumps({**hub, "rows": {"text": 4}}))
    diff = subprocess.run(["python3", "-c", body, str(a), str(b), "box"], capture_output=True, text=True)
    assert diff.returncode == 1 and "differs" in diff.stdout


@pytest.mark.skipif(not shutil.which("rsync"), reason="no rsync")
def test_a_vector_file_stays_with_its_own_server(tmp_path: Path) -> None:
    """#415: the hub's .f32 is not sent, not even a half-written one. The mirror keeps its own in a live generation, and
    `prune` still removes a whole generation that has one (a plain --exclude left it: "cannot delete non-empty directory")."""
    rule = re.findall(r"--filter='([^']+)'", BIN.read_text())
    assert len(rule) == 1
    src, dst = tmp_path / "src", tmp_path / "dst"

    def put(f: Path, text: str) -> None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    for name in ("vec_x_history.lance/data", "vec_x_history.f32", "vec_x_history.71.tmp.f32"):
        put(src / "index/_search/gen2" / name, "hub")
    for f in ("gen1/vec_x_history.lance/data", "gen1/vec_x_history.f32", "gen2/vec_x_history.f32"):
        put(dst / "index/_search" / f, "mirror")
    for prune in ([], ["--delete"]):
        r = subprocess.run(["rsync", "-a", *prune, f"--filter={rule[0]}", f"{src}/", f"{dst}/"], capture_output=True, text=True)
        assert r.returncode == 0 and not r.stderr, r.stderr
        have = {str(f.relative_to(dst / "index/_search")): f.read_text() for f in dst.rglob("*") if f.is_file()}
        assert have == {"gen2/vec_x_history.lance/data": "hub", "gen2/vec_x_history.f32": "mirror",
                        **({} if prune else {"gen1/vec_x_history.lance/data": "mirror", "gen1/vec_x_history.f32": "mirror"})}
    assert not (dst / "index/_search/gen1").exists()


def _no_curl(tmp_path: Path) -> str:
    """A PATH whose curl only records the URL it was asked for and fails: no hub is touched."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "curl").write_text(f'#!/bin/sh\nfor a; do case "$a" in http*) echo "$a" >> "{tmp_path}/asked";; esac; done\nexit 7\n')
    (b / "curl").chmod(0o755)
    return f"{b}:/usr/bin:/bin"


def test_relic5_hub_as_the_clis_switch_is_not_a_url(tmp_path: Path) -> None:
    """RELIC5_HUB=1 is the CLI's "ask the hub" switch (m5 sets it in ~/.zshenv since 2026-12-22). The scripts that take
    a hub URL from RELIC5_HUB must not read the switch as one: they fall back to their default, as bin/relic5-push does."""
    path = _no_curl(tmp_path)
    for flag in ("1", "true", "yes", "on", ""):
        r = run("status", "box", RELIC5_HUB=flag, PATH=path)
        assert r.returncode != 0 and "the hub at http://127.0.0.1:8795 did not answer" in r.stderr, (flag, r.stderr)
    r = run("status", "box", RELIC5_HUB="http://hub.example:8795", PATH=path)
    assert "the hub at http://hub.example:8795 did not answer" in r.stderr
    asked = (tmp_path / "asked").read_text().split()
    assert asked == ["http://127.0.0.1:8795/api/status"] * 5 + ["http://hub.example:8795/api/status"]


def test_rule_check_takes_relic5_hub_only_as_a_url(tmp_path: Path) -> None:
    rule = BIN.parent / "relic5-rule-check"
    path = _no_curl(tmp_path)
    f = tmp_path / "hub-url"
    f.write_text("http://from-file.example:8795\n")

    def check(**env: str) -> subprocess.CompletedProcess[str]:
        e = {k: v for k, v in os.environ.items() if k not in ("RELIC5_HUB", "RELIC5_URL")}
        return subprocess.run([str(rule)], capture_output=True, text=True,
                              env={**e, "PATH": path, "TMPDIR": str(tmp_path), "RELIC5_HUB_URL_FILE": str(f), **env})
    for flag in ("1", "true", "yes", "on", ""):
        assert check(RELIC5_HUB=flag).returncode == 7
    assert check(RELIC5_HUB="1", RELIC5_URL="http://from-url.example:8795").returncode == 7
    assert check(RELIC5_HUB="http://named.example:8795").returncode == 7
    asked = (tmp_path / "asked").read_text().split()
    assert asked == ["http://from-file.example:8795/api/rule"] * 5 + ["http://from-url.example:8795/api/rule",
                                                                       "http://named.example:8795/api/rule"]
    r = check(RELIC5_HUB="1", RELIC5_HUB_URL_FILE=str(tmp_path / "none"))   # no hub anywhere: the message, not a curl of "1"
    assert r.returncode == 2 and "no hub" in r.stderr
