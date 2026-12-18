"""bin/relic5-mirror: the parts that need no second machine (arguments, the store check, the status comparison)."""
import json, os, subprocess
from pathlib import Path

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
