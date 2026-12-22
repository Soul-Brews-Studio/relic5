"""relic5 context --repo and `context install-hook` (#370): --repo names the repo like --project, and the SessionStart hook
(startup|clear, 30 s) is merged into a settings file only when one is named; always a temp HOME, never the real one."""
import json, os, subprocess, sys

import pytest

from relic5 import context_hook as H
from test_context import REPO, build, cli, env_for, hub  # noqa: F401  (hub is a fixture)

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "bin", "relic5-session-start")


def run(args, home):
    env = env_for(str(home), HOME=str(home))
    return subprocess.run([sys.executable, "-m", "relic5.cli", "context", "install-hook", *args], env=env, capture_output=True, text=True, timeout=60)


def test_repo_is_project(hub):
    env = env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1")
    a = cli(["--repo", REPO, "--limit", "2"], env)
    b = cli(["--project", REPO, "--limit", "2"], env)
    assert a.returncode == 0 and a.stdout and a.stdout == b.stdout


def test_install_prints_json_and_touches_nothing(tmp_path):
    r = run(["--script", SCRIPT], tmp_path)
    g = json.loads(r.stdout)["hooks"]["SessionStart"][0]
    assert r.returncode == 0 and g["matcher"] == "startup|clear" and g["hooks"][0]["timeout"] == 30
    assert g["hooks"][0]["command"] == os.path.abspath(SCRIPT) and list(tmp_path.iterdir()) == []


def test_install_merges_once_and_keeps_the_rest(tmp_path):
    s = tmp_path / "settings.json"
    other = {"matcher": "resume", "hooks": [{"type": "command", "command": "/x/other"}]}
    s.write_text(json.dumps({"model": "m", "hooks": {"SessionStart": [other], "Stop": [{"hooks": []}]}}))
    assert run(["--settings", str(s), "--script", SCRIPT], tmp_path).returncode == 0
    d = json.loads(s.read_text())
    assert d["model"] == "m" and d["hooks"]["Stop"] == [{"hooks": []}] and d["hooks"]["SessionStart"][0] == other
    assert len(d["hooks"]["SessionStart"]) == 2
    again = run(["--settings", str(s), "--script", SCRIPT], tmp_path)
    assert "already installed" in again.stdout and json.loads(s.read_text()) == d


def test_install_creates_the_file_and_refuses_bad_ones(tmp_path):
    s = tmp_path / "new" / "settings.json"
    assert run(["--settings", str(s), "--script", SCRIPT], tmp_path).returncode == 0 and s.exists()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    r = run(["--settings", str(bad), "--script", SCRIPT], tmp_path)
    assert r.returncode == 1 and bad.read_text() == "{not json"
    assert run(["--script", "/no/such"], tmp_path).returncode == 1
    assert run(["--bogus"], tmp_path).returncode == 2


def test_documented_hook_timeout_is_30():
    for f in ("docs/CLI.md", "bin/relic5-session-start"):
        t = open(os.path.join(os.path.dirname(__file__), "..", f)).read()
        assert '"timeout": 30' in t and '"timeout": 15' not in t
    assert H.TIMEOUT == 30


def test_symlinked_settings_is_followed_and_mode_kept(tmp_path):
    (tmp_path / "dot").mkdir()
    real = tmp_path / "dot" / "settings.json"
    real.write_text('{"model": "x"}')
    real.chmod(0o600)
    link = tmp_path / "link.json"
    link.symlink_to(real)
    assert run(["--settings", str(link), "--script", SCRIPT], tmp_path).returncode == 0
    assert link.is_symlink() and "SessionStart" in json.loads(real.read_text())["hooks"]
    assert oct(real.stat().st_mode & 0o777) == "0o600"


def test_mode_kept_and_new_file_is_private(tmp_path):
    m = tmp_path / "m.json"
    m.write_text("{}")
    m.chmod(0o640)
    assert run(["--settings", str(m), "--script", SCRIPT], tmp_path).returncode == 0
    assert oct(m.stat().st_mode & 0o777) == "0o640"
    n = tmp_path / "n.json"
    assert run(["--settings", str(n), "--script", SCRIPT], tmp_path).returncode == 0
    assert oct(n.stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("body", ['{"hooks": null}', '{"hooks": []}', '{"hooks": {"SessionStart": "x"}}', '{"hooks": {"SessionStart": ["s"]}}'])
def test_wrong_shapes_are_refused_without_traceback(tmp_path, body):
    s = tmp_path / "s.json"
    s.write_text(body)
    r = run(["--settings", str(s), "--script", SCRIPT], tmp_path)
    assert r.returncode == 1 and "Traceback" not in r.stderr and "left as it was" in r.stderr and s.read_text() == body


def test_old_timeout_is_raised_and_symlinked_script_is_not_duplicated(tmp_path):
    script = os.path.abspath(SCRIPT)
    s = tmp_path / "o.json"
    s.write_text(json.dumps({"hooks": {"SessionStart": [{"matcher": "startup|clear", "hooks": [{"type": "command", "command": script, "timeout": 15}]}]}}))
    link = tmp_path / "script-link"
    link.symlink_to(script)
    r = run(["--settings", str(s), "--script", str(link)], tmp_path)
    d = json.loads(s.read_text())["hooks"]["SessionStart"]
    assert r.returncode == 0 and len(d) == 1 and d[0]["hooks"][0]["timeout"] == 30 and "raised" in r.stdout
    assert "already installed" in run(["--settings", str(s), "--script", str(link)], tmp_path).stdout


def test_rust_context_hands_install_hook_to_the_core():
    t = open(os.path.join(os.path.dirname(__file__), "..", "cli", "src", "cmds.rs")).read()
    assert '"install-hook"' in t and "core::exec" in t


def test_default_script_found_when_installed_outside_a_checkout(tmp_path, monkeypatch):
    """site-packages has no bin/ two levels up: the copy packaged beside the module must be found."""
    pkg = tmp_path / "lib" / "site-packages" / "relic5"
    (pkg / "hooks").mkdir(parents=True)
    (pkg / "hooks" / "relic5-session-start").write_text("#!/bin/sh\n")
    monkeypatch.setattr(H, "__file__", str(pkg / "context_hook.py"))
    assert H.default_script() == str(pkg / "hooks" / "relic5-session-start")


def test_wheel_ships_the_hook_script():
    import tomllib
    cfg = tomllib.load(open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml"), "rb"))
    inc = cfg["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert inc["bin/relic5-session-start"] == "relic5/hooks/relic5-session-start"


def test_unwritable_directory_is_one_line_not_a_traceback(tmp_path):
    d = tmp_path / "ro"
    d.mkdir()
    (d / "s.json").write_text("{}")
    d.chmod(0o500)
    try:
        r = run(["--settings", str(d / "s.json"), "--script", SCRIPT], tmp_path)
    finally:
        d.chmod(0o700)
    assert r.returncode == 1 and "Traceback" not in r.stderr and "left as it was" in r.stderr and (d / "s.json").read_text() == "{}"


def test_entry_under_another_matcher_does_not_count_as_installed(tmp_path):
    s = tmp_path / "s.json"
    s.write_text(json.dumps({"hooks": {"SessionStart": [{"matcher": "resume", "hooks": [{"type": "command", "command": os.path.abspath(SCRIPT), "timeout": 30}]}]}}))
    r = run(["--settings", str(s), "--script", SCRIPT], tmp_path)
    g = json.loads(s.read_text())["hooks"]["SessionStart"]
    assert r.returncode == 0 and "installed the" in r.stdout and [x["matcher"] for x in g] == ["resume", "startup|clear"]


def test_sh_wrapped_command_is_recognised(tmp_path):
    s = tmp_path / "s.json"
    s.write_text(json.dumps({"hooks": {"SessionStart": [{"matcher": "startup|clear", "hooks": [{"type": "command", "command": "sh " + os.path.abspath(SCRIPT), "timeout": 30}]}]}}))
    r = run(["--settings", str(s), "--script", SCRIPT], tmp_path)
    assert "already installed" in r.stdout and len(json.loads(s.read_text())["hooks"]["SessionStart"]) == 1
