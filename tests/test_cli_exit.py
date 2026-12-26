import subprocess, sys


def run(*a, env=None):
    import os
    return subprocess.run([sys.executable, "-m", "relic5.cli", *a], capture_output=True, text=True, env=dict(os.environ, **(env or {})))


def test_usage_and_unreachable_exit_codes(tmp_path):
    assert run("nope").returncode == 2
    # no hub and no store at the root: today's error, with the commands that fix it (#311)
    r = run("status", env={"RELIC5_URL": "http://127.0.0.1:9", "RELIC5_ROOT": str(tmp_path)})
    assert r.returncode == 1 and "hub unreachable" in r.stderr
    assert "relic5 serve --root" in r.stderr and "RELIC5_LOCAL=1" in r.stderr


def test_a_hub_that_runs_elsewhere_is_not_started_here(tmp_path):
    """#519: a second hub answers other things than the first. In another account of this machine is elsewhere too (#500)."""
    (tmp_path / "hub-url").write_text("https://new-hub.example:8796\n")
    env = {"RELIC5_URL": "http://127.0.0.1:9", "RELIC5_ROOT": str(tmp_path), "RELIC5_HUB_SSH": "another-account@localhost",
           "RELIC5_HUB_URL_FILE": str(tmp_path / "hub-url")}
    r = run("status", env=env)
    assert r.returncode == 1 and "hub unreachable" in r.stderr and "relic5 serve" not in r.stderr
    assert "Do not start another one" in r.stderr and "RELIC5_LOCAL=1" in r.stderr
    assert f"{tmp_path}/hub-url names another hub now:\n    https://new-hub.example:8796 " in r.stderr   # the session is older than the move
    (tmp_path / "hub-url").write_text("http://127.0.0.1:9\n")
    r = run("status", env=env)
    assert "the address comes from RELIC5_URL\n" in r.stderr and "another hub now" not in r.stderr
    r = run("status", env=env | {"RELIC5_URL": ""})
    assert f"the address comes from {tmp_path}/hub-url\n" in r.stderr
