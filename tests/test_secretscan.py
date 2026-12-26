"""Secret-shaped text in transcript parts, checked before push (#356). Temp dirs only; no hub is contacted."""
import json, os, re, subprocess, sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from relic5 import config, secretscan

PUSH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin/relic5-push")
FAKE_SSH = '#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done\nshift\nexport HOME="$FAKE_HUB_HOME"\ncd "$HOME" && exec sh -c "$*"\n'

TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"   # built here so no real-looking secret sits in the file


def part(path, texts):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(pa.table({"msgkey": [str(i) for i in range(len(texts))], "text": texts}), path)


@pytest.fixture
def box(tmp_path):
    src, hub, fb = tmp_path / "extract", tmp_path / "hubhome", tmp_path / "fakebin"
    hub.mkdir(); fb.mkdir()
    part(str(src / "text/2026-10.parquet"), ["hello there", "use " + TOKEN + " for the repo", "fine"])
    part(str(src / "tools/2026-10.parquet"), ["ls -la", "ok"])
    (fb / "ssh").write_text(FAKE_SSH); (fb / "ssh").chmod(0o755)
    e = dict(os.environ, HOME=str(tmp_path / "home"), PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub),
             RELIC5_SRC=str(src), RELIC5_HUB="hub", RELIC5_MACHINE="m5", RELIC5_NEW_MACHINE="1", RELIC5_GIT="0",
             RELIC5_DISCORD="0", RELIC5_CONFIG="0", RELIC5_PYTHON=sys.executable, RELIC5_MACHINE_FILE=str(tmp_path / "n"),
             RELIC5_HUB_SSH_FILE=str(tmp_path / "n"), RELIC5_SCAN=str(tmp_path / "noscan"))
    os.makedirs(e["HOME"])
    return src, hub, e


def push(e, *a):
    return subprocess.run([PUSH, *a], env=e, capture_output=True, text=True)


def test_scan_counts_flagged_rows_by_rule_and_never_returns_the_value(box):
    src, _, _ = box
    res = secretscan.scan(str(src), ["text", "tools"])
    assert res["ok"] and res["parts"] == 2 and res["flagged_rows"] == 1 and res["rules"] == {"github-token": 1}
    assert res["flagged_parts"] == [{"part": "text/2026-10.parquet", "rows": 1, "of": 3, "rules": {"github-token": 1}}]
    assert TOKEN not in json.dumps(res)
    assert os.path.exists(src / ".secrets-cache.json") and TOKEN not in open(src / ".secrets-cache.json").read()



def test_scan_cache_skips_unchanged_parts_and_rereads_changed_ones(box, monkeypatch):
    src, _, _ = box
    secretscan.scan(str(src), ["text"])
    monkeypatch.setattr(secretscan, "scan_file", lambda p: pytest.fail("re-read an unchanged part"))
    assert secretscan.scan(str(src), ["text"])["flagged_rows"] == 1
    monkeypatch.undo()
    part(str(src / "text/2026-10.parquet"), ["clean"] * 5)
    os.utime(src / "text/2026-10.parquet", (1, 2))
    assert secretscan.scan(str(src), ["text"])["flagged_rows"] == 0


def test_push_warns_and_still_sends_by_default(box):
    src, hub, e = box
    e = {k: v for k, v in e.items()}
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert "secrets: 1 row(s) key-shaped in 1 of 2 part(s) (github-token 1)" in r.stderr
    assert "text/2026-10.parquet: 1 of 3 rows" in r.stderr
    assert TOKEN not in r.stdout + r.stderr
    assert (hub / "relic5/parts/m5/text/2026-10.parquet").exists()


def test_push_refuse_mode_sends_nothing_when_a_row_is_flagged(box):
    src, hub, e = box
    r = push(dict(e, RELIC5_PUSH_SECRETS="refuse"))
    assert r.returncode == 3 and "nothing was sent" in r.stderr and TOKEN not in r.stdout + r.stderr
    assert not (hub / "relic5/parts/m5/text").exists()
    part(str(src / "text/2026-10.parquet"), ["clean", "also clean"])   # re-cut without the secret
    r = push(dict(e, RELIC5_PUSH_SECRETS="refuse"))
    assert r.returncode == 0, r.stderr
    assert "secrets: no key-shaped text" in r.stdout and (hub / "relic5/parts/m5/text/2026-10.parquet").exists()


def test_refuse_mode_also_refuses_when_the_check_cannot_run(box, tmp_path):
    src, hub, e = box
    r = push(dict(e, RELIC5_PUSH_SECRETS="refuse", RELIC5_PYTHON="false"))
    assert r.returncode == 3 and "could not run" in r.stderr and not (hub / "relic5/parts/m5/text").exists()
    r = push(dict(e, RELIC5_PYTHON="false"))   # warn: says so, sends
    assert r.returncode == 0 and "could not run" in r.stderr


def test_off_skips_the_check_and_a_bad_mode_is_refused(box):
    src, hub, e = box
    r = push(dict(e, RELIC5_PUSH_SECRETS="off"))
    assert r.returncode == 0 and "secrets:" not in r.stdout + r.stderr
    assert push(dict(e, RELIC5_PUSH_SECRETS="maybe")).returncode == 2


def test_a_changed_rule_set_drops_the_cache_and_deleted_parts_are_pruned(box, monkeypatch):
    src, _, _ = box
    secretscan.scan(str(src), ["text"])
    cache = json.load(open(src / ".secrets-cache.json"))
    cache["/gone/2020-01.parquet"] = [1, 1, {"rows": 1, "flagged": 0, "rules": {}}]
    json.dump(cache, open(src / ".secrets-cache.json", "w"))
    secretscan.scan(str(src), ["text"])
    assert "/gone/2020-01.parquet" not in json.load(open(src / ".secrets-cache.json"))
    monkeypatch.setattr(config, "KEY_SHAPED", config.KEY_SHAPED + [("new-rule", re.compile("hello"))])
    calls = []
    real = secretscan.scan_file
    monkeypatch.setattr(secretscan, "scan_file", lambda p: calls.append(p) or real(p))
    secretscan.scan(str(src), ["text"])
    assert calls


def test_the_prefilter_lets_through_every_rule_and_the_high_entropy_run():
    """The RE2 prefilter only skips rows that cannot be key-shaped: every rule's example must pass it (#356 review)."""
    pa = pytest.importorskip("pyarrow")
    import pyarrow.compute as pc
    from relic5 import config
    tok = "Zx9" + "q7Lm2Np4Rt6Vw8Yb1Dc3Fg5Hj" + "K0"
    ex = {
        "private-key-block": "-----BEGIN OPENSSH PRIVATE KEY-----",
        "wireguard-key": "PrivateKey = " + "a" * 42 + "=",
        "github-token": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
        "api-key": "sk-ant-" + "a" * 30,
        "slack-token": "xoxb-" + "1234567890-abc",
        "aws-key": "AKIA" + "ABCDEFGHIJKLMNOP",
        "google-key": "AIza" + "B" * 35,
        "jwt": "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 12,
        "relic5-token": "r5t_" + (tok * 2)[:43],
        "bearer": "Authorization: Bearer " + tok,
        "secret-assigned": f'token: "{tok}"',
        "high-entropy": "value jb8JQMbMoBUzgWatfe6COACi2ljcDdZQ2OxczGA3bGNeWe+6DChMTBJemed7ZnvJ",
    }
    assert {n for n, _ in config.KEY_SHAPED} | {"high-entropy"} == set(ex), "a new rule needs an example here and a branch in PREFILTER"
    for rule, text in ex.items():
        assert (config.key_shaped(text) or "").startswith(rule), rule
        assert pc.match_substring_regex(pa.array([text]), secretscan.PREFILTER)[0].as_py(), rule
    plain = pa.array(["the build failed and the log says why", None, "ok"])
    assert pc.match_substring_regex(plain, secretscan.PREFILTER).to_pylist() == [False, None, False]


def test_a_copy_of_the_push_finds_the_python_of_the_installed_tool(box, tmp_path):
    """Beside ~/.local/bin/relic5-push there is no venv: the check did not run there, and the push went out all the same."""
    src, hub, e = box
    copy = tmp_path / "copy/bin/relic5-push"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(open(PUSH, "rb").read())
    copy.chmod(0o755)
    tool = os.path.join(e["HOME"], ".local/share/uv/tools/relic5/bin/python")
    os.makedirs(os.path.dirname(tool))
    with open(tool, "w") as f:
        f.write(f'#!/bin/sh\nPYTHONPATH={os.path.dirname(os.path.dirname(PUSH))}/src exec {sys.executable} "$@"\n')
    os.chmod(tool, 0o755)
    r = subprocess.run([str(copy)], env={k: v for k, v in e.items() if k != "RELIC5_PYTHON"}, capture_output=True, text=True)
    assert r.returncode == 0 and "secrets: 1 row(s) key-shaped" in r.stderr, r.stderr
