"""bin/relic5-calver: the /calver scheme for relic5's own three files (check prints, apply writes and stops)."""
import os, re, shutil, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def copy(tmp_path):
    for rel in ("bin/relic5-calver", "pyproject.toml", "uv.lock", "site/public/index.html"):
        os.makedirs(tmp_path / os.path.dirname(rel), exist_ok=True)
        shutil.copy(os.path.join(REPO, rel), tmp_path / rel)
    return tmp_path


def run(d, now, *args):
    return subprocess.run([sys.executable, str(d / "bin/relic5-calver"), *args], capture_output=True, text=True, env=os.environ | {"RELIC5_NOW": now})


def test_check_writes_nothing_and_apply_writes_three_files(tmp_path):
    d = copy(tmp_path)
    before = {f: (d / f).read_text() for f in ("pyproject.toml", "uv.lock", "site/public/index.html")}
    r = run(d, "2031-01-05T02:07:00Z")                                  # 09:07 in Bangkok
    assert r.returncode == 0 and "target   v31.1.5-alpha.907" in r.stdout and "nothing written" in r.stdout
    assert {f: (d / f).read_text() for f in before} == before
    r = run(d, "2031-01-05T17:30:00Z", "--apply")                       # 00:30 the next day in Bangkok: no leading zero
    assert r.returncode == 0 and "bumped to v31.1.6-alpha.30" in r.stdout and "Not committed" in r.stdout
    assert 'version = "31.1.6a30"' in (d / "pyproject.toml").read_text()
    assert 'name = "relic5"\nversion = "31.1.6a30"' in (d / "uv.lock").read_text()
    site = (d / "site/public/index.html").read_text()
    assert "31.1.6-alpha.30" in site and not re.search(r"2\d\.\d+\.\d+-alpha\.\d+", site)
    r = run(d, "2031-01-05T17:30:00Z", "--apply")                       # the same minute again: refused, nothing moves
    assert r.returncode == 1 and "not after the current version" in r.stderr
