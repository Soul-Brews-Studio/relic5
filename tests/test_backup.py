"""bin/relic5-backup against a fake hub (ssh runs the command here with HOME = the hub's home; rsync is real), and
relic_status's "last backup" line and its 36 h warning."""
import hashlib, http.server, json, os, subprocess, threading
from datetime import datetime, timedelta, timezone

import pytest

from relic5.status import last_backup, status

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_SSH = """#!/bin/sh
while [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done
shift   # host
export HOME="$FAKE_HUB_HOME"
cd "$HOME" && exec sh -c "$*"
"""


HOSTNAME = """#!/bin/sh
[ "$HOME" = "$FAKE_HUB_HOME" ] && [ -z "$SAME_MACHINE" ] && echo hub-box || exec /bin/hostname "$@"
"""


@pytest.fixture
def env(tmp_path):
    hub, fb, dest = tmp_path / "hubhome", tmp_path / "fakebin", tmp_path / "backup"
    for d in ("relic5/parts/m5/text", "relic5/vectors/g@1", "relic5/index/_search", "relic5/logs", ".config/relic5"):
        (hub / d).mkdir(parents=True)
    (hub / "relic5/parts/m5/text/2026-10.parquet").write_bytes(b"x" * 5000)
    (hub / "relic5/vectors/g@1/shard.npy").write_bytes(b"v" * 3000)
    (hub / "relic5/index/_search/big.lance").write_bytes(b"i" * 9000)     # rebuilt from parts: never backed up
    (hub / ".config/relic5/tokens").write_text("m5 secret\n")
    st = tmp_path / "status.json"
    st.write_text(json.dumps({"rows": {"text": 1}}))
    fb.mkdir()
    (fb / "ssh").write_text(FAKE_SSH), (fb / "hostname").write_text(HOSTNAME)
    (fb / "ssh").chmod(0o755), (fb / "hostname").chmod(0o755)
    e = dict(os.environ, PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub), RELIC5_HUB_SSH="hub",
             RELIC5_BACKUP_DIR=str(dest), RELIC5_BACKUP_STATUS_URL=f"file://{st}", RELIC5_BACKUP_KEEP="2")
    return hub, dest, e


def backup(e):
    return subprocess.run([os.path.join(REPO, "bin/relic5-backup")], env=e, capture_output=True, text=True)


def test_snapshot_keeps_data_not_index_and_logs_a_job(env):
    hub, dest, e = env
    r = backup(e)
    assert r.returncode == 0, r.stderr
    snap = dest / "latest"
    assert (snap / "parts/m5/text/2026-10.parquet").stat().st_size == 5000
    assert (snap / "vectors/g@1/shard.npy").exists() and (snap / "config/tokens").read_text() == "m5 secret\n"
    assert not (snap / "index").exists()                                   # rebuilt, not copied
    assert json.load(open(snap / "hub-status.json"))["rows"]["text"] == 1   # what the restore test compares to
    assert not (dest / "latest").resolve().stat().st_mode & 0o077 and not dest.stat().st_mode & 0o077   # 700: only us
    evs = [json.loads(l) for l in open(hub / "relic5/logs/jobs.jsonl")]
    assert [x["state"] for x in evs] == ["start", "done"] and evs[1]["verb"] == "backup" and evs[1]["done"] > 0


FOLDERS = ("artifacts/neo/a.md", "readings/m5.jsonl", "recaps/r.json", "archive/x.parquet", "a-folder-of-next-year/y")
AGAIN = ("index/_search/current.json", "app/pyproject.toml", "fetch/before/z")   # what can be made again


def fill(store, files):
    for f in files:
        (store / f).parent.mkdir(parents=True, exist_ok=True)
        (store / f).write_text(f)


def test_a_snapshot_holds_every_folder_but_what_can_be_made_again(env):
    """#501: the list was written by hand, and artifacts, readings, recaps and archive were in no snapshot."""
    hub, dest, e = env
    fill(hub / "relic5", FOLDERS + AGAIN)
    fill(hub / ".config", ("relic5-hub/passkeys.json", "another-program/secret", "relic5-notes.txt"))
    r = backup(e)
    assert r.returncode == 0, r.stderr
    snap = dest / "latest"
    assert {p.name for p in snap.iterdir()} == {f.split("/")[0] for f in FOLDERS} | {"parts", "vectors", "logs", "config", "config-hub", "hub-status.json"}
    assert all((snap / f).read_text() == f for f in FOLDERS) and (snap / "config-hub/passkeys.json").exists()


@pytest.mark.parametrize("where, tokens, held", [
    (".config/relic5-hub/tokens.json", json.dumps({"m5": {"sha256": hashlib.sha256(b"sesame").hexdigest()}}, indent=1), True),
    (".config/relic5/tokens", "m5 sesame\n", True),
    (".config/relic5/tokens", "m5 the-one-before\n", False),   # a hub's old file, and it reads another one now
    ("elsewhere/tokens.json", json.dumps({"m5": {"sha256": hashlib.sha256(b"sesame").hexdigest()}}, indent=1), False)])
def test_a_snapshot_without_the_hubs_tokens_says_so(env, tmp_path, where, tokens, held):
    """#501: a hub kept them in a folder of its own, every snapshot said "done", and one put back from it would have let nobody in."""
    class Hub(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.headers.get("Authorization") == "Bearer sesame"
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(b'{"rows": {"text": 1}}')

        def log_message(self, *a):
            pass
    hub, dest, e = env
    (hub / ".config/relic5/tokens").unlink()
    fill(hub, (where,))
    (hub / where).write_text(tokens)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    (tmp_path / "token").write_text(f"{url} sesame\n")
    try:
        r = backup(dict(e, RELIC5_BACKUP_STATUS_URL=f"{url}/api/status", RELIC5_TOKEN_FILE=str(tmp_path / "token")))
    finally:
        srv.shutdown()
    job = (hub / "relic5/logs/jobs.jsonl").read_text()
    assert r.returncode == 0 and (dest / "latest/hub-status.json").exists(), r.stderr   # the data is good either way
    for said in (r.stdout, r.stderr, job):
        assert ("WITHOUT the tokens of the hub" in said) is not held and "sesame" not in said, said


def test_a_snapshot_on_the_machine_of_the_hub_says_so(env):
    """A hub in an account of its own on this machine (#500): one disk holds both."""
    hub, _, e = env
    for same in ("", "1"):
        r = backup(dict(e, SAME_MACHINE=same))
        assert r.returncode == 0, r.stderr
        for said in (r.stdout, r.stderr, (hub / "relic5/logs/jobs.jsonl").read_text()):
            assert ("ON THE MACHINE OF THE HUB" in said) is bool(same), said


def test_a_hub_that_asks_nobody_for_a_token_has_none_to_keep(env):
    hub, _, e = env
    (hub / ".config/relic5/tokens").unlink()
    r = backup(e)
    assert r.returncode == 0 and "right for a hub that asks nobody for one" in r.stderr and "WITHOUT" not in r.stdout + r.stderr


def test_the_copies_elsewhere_take_the_same_folders(tmp_path):
    """bin/relic5-offsite, and a mirror (mirror.py), also one that lies in the store itself."""
    from relic5 import mirror
    store, b, want = tmp_path / "store", tmp_path / "bin", {f.split("/")[0] for f in FOLDERS} | {"parts", "logs"}
    fill(store, FOLDERS + AGAIN + ("parts/m5/meta.parquet", "logs/jobs.jsonl", ".cache-s3/big"))
    b.mkdir(), (tmp_path / "key").write_text("a\nb\n")
    (b / "aws").write_text(f'#!/bin/sh\nfor a; do case "$a" in s3://*) echo "$a" >> "{tmp_path}/sent";; esac; done\n')
    (b / "aws").chmod(0o755)
    r = subprocess.run([os.path.join(REPO, "bin/relic5-offsite")], capture_output=True, text=True, env=os.environ | {
        "PATH": f"{b}:{os.environ['PATH']}", "RELIC5_ROOT": str(store), "RELIC5_S3_KEY": str(tmp_path / "key"), "RELIC5_HUB_URL": "http://127.0.0.1:9"})
    assert r.returncode == 0 and {l.split("/")[3] for l in (tmp_path / "sent").read_text().splitlines()} == want, r.stderr
    for dst in (tmp_path / "mirror", store / "mirror"):
        out = mirror.copy(str(store), str(dst))
        assert not out["errors"] and {p.name for p in dst.iterdir()} == want | {"index"}   # a hub on a bucket needs the index too
        assert mirror.verify(str(store), str(dst))["ok"] and mirror.copy(str(store), str(dst))["files"] == 0


def test_second_snapshot_hardlinks_and_old_ones_are_pruned(env):
    import time
    hub, dest, e = env
    for _ in range(3):
        assert backup(e).returncode == 0
        time.sleep(1.1)                                                     # snapshot names are per second
    snaps = sorted(p for p in dest.iterdir() if p.name[0] == "2")
    assert len(snaps) == 2                                                  # RELIC5_BACKUP_KEEP=2
    a, b = (s / "parts/m5/text/2026-10.parquet" for s in snaps)
    assert a.stat().st_ino == b.stat().st_ino                               # unchanged file: one copy on disk


def test_failure_leaves_a_partial_and_an_error_event(env):
    hub, dest, e = env
    r = backup(dict(e, RELIC5_BACKUP_STATUS_URL="file:///no/such/status.json"))
    assert r.returncode == 1 and "no hub status saved" in r.stderr
    assert not (dest / "latest").exists() and any(p.name.endswith(".partial") for p in dest.iterdir())
    evs = [json.loads(l) for l in open(hub / "relic5/logs/jobs.jsonl")]
    assert evs[-1]["state"] == "error"


def ev(at, state="done", verb="backup"):
    return {"job": f"{verb}-x", "verb": verb, "state": state, "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "done": 123}


def test_last_backup_and_its_warning(root):
    now = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)
    assert last_backup([], now)["at"] is None
    b = last_backup([ev(now - timedelta(hours=40), "start"), ev(now - timedelta(hours=5))], now)
    assert b["age_s"] == 5 * 3600 and b["bytes"] == 123
    assert any("no backup yet" in w for w in status(root)["warnings"])
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    with open(os.path.join(root, "logs/jobs.jsonl"), "a") as f:
        f.write(json.dumps(ev(datetime.now(timezone.utc) - timedelta(hours=40))) + "\n")
    s = status(root)
    late = [w for w in s["warnings"] if w.startswith("last backup 40 h ago")]
    assert s["backup"]["at"] and len(late) == 1 and "made by hand" in late[0] and "nightly" not in late[0]   # no timer makes one
    assert s["offsite"]["at"] is None and not any("offsite" in w for w in s["warnings"])   # none yet: no warning
    with open(os.path.join(root, "logs/jobs.jsonl"), "a") as f:
        f.write(json.dumps(ev(datetime.now(timezone.utc) - timedelta(hours=50), verb="offsite")) + "\n")
    s = status(root)
    assert s["offsite"]["bytes"] == 123 and any(w.startswith("last offsite copy 50 h ago") for w in s["warnings"])


def test_restore_test_rebuilds_a_snapshot_and_matches(root, tmp_path):
    """The whole loop on the fixture hub: index it, back it up (hub-status.json from its own status), restore-test."""
    import shutil
    from relic5.cli import main as _  # noqa: F401  (the CLI is importable: the restore test calls it as a process)
    hub = tmp_path / "hubhome2"
    (hub / ".config/relic5").mkdir(parents=True)
    (hub / ".config/relic5/tokens").write_text("m5 t\n")
    shutil.copytree(os.path.join(root, "parts"), hub / "relic5/parts")
    fill(hub / "relic5", ("artifacts/neo/a.md",))
    venv = os.path.join(REPO, ".venv/bin")
    assert subprocess.run([f"{venv}/relic5", "index", "--root", str(hub / "relic5")], capture_output=True).returncode == 0
    st = tmp_path / "st.json"
    st.write_text(json.dumps(status(str(hub / "relic5"))))
    fb = tmp_path / "fb2"
    fb.mkdir()
    (fb / "ssh").write_text(FAKE_SSH)
    (fb / "ssh").chmod(0o755)
    e = dict(os.environ, PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub), RELIC5_HUB_SSH="hub",
             RELIC5_BACKUP_DIR=str(tmp_path / "bk"), RELIC5_BACKUP_STATUS_URL=f"file://{st}")
    assert backup(e).returncode == 0
    r = subprocess.run([os.path.join(REPO, "bin/relic5-restore-test"), str(tmp_path / "bk/latest")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "restore test PASSED" in r.stdout and "parts/m5 text" in r.stdout
    (tmp_path / "bk/latest/hub-status.json").write_text(json.dumps(dict(json.load(open(st)), rows={"text": 999})))
    r = subprocess.run([os.path.join(REPO, "bin/relic5-restore-test"), str(tmp_path / "bk/latest")], capture_output=True, text=True)
    assert r.returncode == 1 and "DIFFERS" in r.stdout                        # a wrong count fails loudly
    # a hub on this machine from the same snapshot: the whole store, and none of the hub's settings and tokens
    r = subprocess.run([os.path.join(REPO, "bin/relic5-local-copy")], capture_output=True, text=True, env=e | {"RELIC5_BACKUP_DIR": str(tmp_path / "bk"), "RELIC5_ROOT": str(tmp_path / "here")})
    assert r.returncode == 0, r.stderr
    assert {p.name for p in (tmp_path / "here").iterdir() if p.is_dir()} == {"parts", "logs", "artifacts", "index"}


def test_a_backup_older_than_the_log_tail_is_still_the_last_backup(root):
    """2026-10-25: a good snapshot from the day before had scrolled out of the 512 KB tail behind index events, and
    the hub said "no backup yet"."""
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    at = datetime.now(timezone.utc) - timedelta(hours=20)
    with open(os.path.join(root, "logs/jobs.jsonl"), "a") as f:
        f.write(json.dumps(ev(at)) + "\n")
        for i in range(6000):   # about 700 KB of index events after it
            f.write(json.dumps({"job": f"index-{i}", "verb": "index", "state": "done", "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "rc": 0, "message": "x" * 40}) + "\n")
    s = status(root)
    assert s["backup"]["at"] == at.strftime("%Y-%m-%dT%H:%M:%SZ") and not any("no backup yet" in w for w in s["warnings"])
