"""bin/relic5-fetch (src/relic5/fetch.py, #468): one machine's folder from another store, a second folder here. No ssh."""
import fcntl, hashlib, json, os, shutil, socket, subprocess, sys, time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from relic5 import autoindex as A
from relic5 import fetch as F

BIN = Path(__file__).parent.parent / "bin" / "relic5-fetch"
FAKE_SSH = """#!/bin/sh
while :; do case "$1" in -o|-l) shift 2 ;; -4|-6) shift ;; *) break ;; esac; done
echo "$1" >> "$FAKE_LOG"; shift
cd "$FAKE_HOME" && exec "$FAKE_SHELL" -c "$*"
"""
# a login shell that knows nothing of sh: it starts a program with its words, as every shell does, and no more
PLAIN_SHELL = """#!/bin/sh
case "$2" in "sh -c '"*|rsync\\ --server*) exec sh "$@" ;; esac
echo "not understood: $2" >&2; exit 127
"""


def part(store, m, rel, keys, at=1_760_000_000):
    p = store / "parts" / m / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"msgkey": list(keys), "chunk": [0] * len(keys), "text": [f"text of {k}" for k in keys]}), p)
    os.utime(p, (at, at))
    return p


def receipts(store, m, *rels):
    months = {}
    for rel in rels:
        s, f = rel.split("/")
        months.setdefault(f[:-8], {"parts": {}})["parts"][s] = {"sha256": hashlib.sha256((store / "parts" / m / rel).read_bytes()).hexdigest()}
    p = store / "parts" / m / "meta/receipts.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps({"machine": m, "months": months}))


def pushed(store, m, at, state="done", job=None):
    """What a push leaves: its time in _versions.json, its line in the job log."""
    p = store / "parts" / m / "_versions.json"
    p.write_text(json.dumps({"machine": m, "at": at}))
    os.utime(p, (when := time.mktime(time.strptime(at[:19], "%Y-%m-%dT%H:%M:%S")), when))   # rsync goes by size and time
    (store / "logs").mkdir(exist_ok=True)
    with open(store / "logs/jobs.jsonl", "a") as f:
        f.write(json.dumps({"job": job or f"push-{m}-{at}", "verb": "push", "state": state, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "host": "elsewhere", "pid": 1, "message": f"machine {m}"}) + "\n")


def everything(top):
    return {str(p.relative_to(top)): (p.read_bytes(), int(p.stat().st_mtime)) for p in sorted(top.rglob("*")) if p.is_file()}


def lines(hub):
    p = hub / "logs/jobs.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture
def two(tmp_path):
    """(the hub, the other store, the environment). The other one has a newer month and a fuller open one of mba."""
    hub, old = tmp_path / "hub", tmp_path / "old"
    for st, extra in ((hub, []), (old, ["c", "d"])):
        part(st, "mba", "text/2026-10.parquet", ["a", "b"])
        part(st, "mba", "text/2026-11.parquet", ["x", *extra], at=1_760_000_000 + len(extra))
        part(st, "white", "text/2026-10.parquet", ["w"] if st is hub else ["w", "w2"], at=1_760_000_000 + len(extra))
        pushed(st, "mba", "2026-12-25T10:00:00+0700" if extra else "2026-12-03T10:00:00+0700")
    part(old, "mba", "tools/2026-12.parquet", ["t"])
    (old / "parts/mba/config/me/ghq/.github").mkdir(parents=True)
    (old / "parts/mba/config/me/ghq/.github/CLAUDE.md").write_text("a rule")
    for half in ("text/.2026-12.parquet.aB3xYz", "._versions.json.aB3xYz"):
        (old / "parts/mba" / half).write_bytes(b"half")
    receipts(old, "mba", "text/2026-10.parquet", "text/2026-11.parquet")
    part(hub, "mba", "text/2026-09.parquet", ["a"])        # pruned there: what it says is in another month now
    (hub / "logs/jobs.jsonl").unlink()
    (tmp_path / "bin").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")} | {
        "HOME": str(tmp_path), "RELIC5_ROOT": str(hub), "RELIC5_PYTHON": sys.executable, "RELIC5_FETCH_PAUSE": "0",
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    return hub, old, env


def fetch(env, *args):
    return subprocess.run([str(BIN), *map(str, args)], env=env, capture_output=True, text=True, timeout=120)


def fake_rsync(env, after):
    """The real rsync, and then what `after` (python; `stage` is where it copied to, `n` the how-manieth run) does."""
    d = Path(env["HOME"])
    p = d / "bin/rsync"
    p.write_text(f"#!{sys.executable}\nimport os, subprocess, sys\nsys.path.insert(0, {str(Path(__file__).parent)!r})\nfrom pathlib import Path\n"
                 f"real = {shutil.which('rsync')!r}\nif '--server' in sys.argv:   # openrsync starts itself by its name\n    os.execv(real, [real, *sys.argv[1:]])\n"
                 f"rc = subprocess.call([real, *sys.argv[1:]])\nstage = Path(sys.argv[-1])\ncount = Path({str(d / 'runs')!r})\n"
                 f"n = len(count.read_text()) + 1 if count.exists() else 1\ncount.write_text('x' * n)\n{after}\nsys.exit(rc)\n")
    p.chmod(0o755)
    return d / "runs"


def test_new_rows_arrive_and_nothing_else_changes(two):
    hub, old, env = two
    before, there = everything(hub), everything(old)
    r = fetch(env, old, "mba")
    assert r.returncode == 0, r.stderr
    now = everything(hub / "parts/mba")
    for rel in ("text/2026-11.parquet", "tools/2026-12.parquet", "_versions.json", "meta/receipts.json", "config/me/ghq/.github/CLAUDE.md"):
        assert now[rel] == there[f"parts/mba/{rel}"]          # its time too: the hub knows a changed part by it
    assert now["text/2026-09.parquet"] == before["parts/mba/text/2026-09.parquet"]   # no --delete
    assert not [f for f in now if "aB3xYz" in f]
    assert {k: v for k, v in everything(hub).items() if k.startswith("parts/white/")} == {k: v for k, v in before.items() if k.startswith("parts/white/")}
    assert everything(old) == there                            # only read
    assert "2 of 2 sealed parts" in r.stdout and not (hub / "fetch/stage-mba").exists()
    assert not (hub / "fetch/before").stat().st_mode & 0o077    # nobody else on this machine reads what is kept
    ev = lines(hub)
    assert [e["state"] for e in ev] == ["start", "progress", "done"] and ev[-1]["rc"] == 0
    assert {(e["verb"], e["message"]) for e in ev} == {("push", "machine mba")} and len({e["job"] for e in ev}) == 1
    assert A.decide(True, ev, time.time(), 1800) == A.NOW       # the index begins at once

    # the way back, as printed: the folder as it was, every byte
    cmd = next(x for x in r.stdout.splitlines() if x.startswith("way back")).split(None, 2)[2]
    subprocess.run(["sh", "-c", cmd], check=True)
    assert everything(hub / "parts/mba") == {k[len("parts/mba/"):]: v for k, v in before.items() if k.startswith("parts/mba/")}


def test_the_push_time_goes_in_last(two, monkeypatch):
    hub, old, _ = two
    put = []
    real = os.replace
    monkeypatch.setattr(F.os, "replace", lambda a, b: (put.append(os.path.relpath(b, hub / "parts/mba")), real(a, b)))
    F.Fetch(str(hub), F.Source(str(old)), "mba", False).run()
    assert put[0].startswith("text/") and put[-1] == "_versions.json"


def test_a_second_fetch_brings_nothing_and_keeps_no_copy(two):
    hub, old, env = two
    assert fetch(env, old, "mba").returncode == 0
    now, kept = everything(hub / "parts"), os.listdir(hub / "fetch/before")
    r = fetch(env, old, "mba")
    assert r.returncode == 0 and " 0 files" in r.stdout and "way back" not in r.stdout
    assert everything(hub / "parts") == now and os.listdir(hub / "fetch/before") == kept


def test_a_dry_run_changes_nothing(two):
    hub, old, env = two
    before = everything(hub)
    r = fetch(env, "-n", old, "mba")
    assert r.returncode == 0 and "would come" in r.stdout and "text                3 -> 5" in r.stdout, r.stdout + r.stderr
    after = everything(hub)
    after.pop("fetch/mba.lock")
    assert after == before


@pytest.mark.parametrize("dry", [[], ["-n"]])
@pytest.mark.parametrize("keys", [["x"], ["other", "c", "d", "e"]])   # fewer rows; more rows, but not the one that is here
def test_a_store_that_is_behind_is_refused(two, dry, keys):
    hub, old, env = two
    part(hub, "mba", "text/2026-11.parquet", ["x", "y", "z"])
    part(old, "mba", "text/2026-11.parquet", keys, at=1_770_000_000)
    receipts(old, "mba", "text/2026-10.parquet")
    before = everything(hub / "parts")
    r = fetch(env, *dry, old, "mba")
    assert r.returncode == 2 and "rows that the other store does not have" in r.stderr
    assert everything(hub / "parts") == before
    assert [e["state"] for e in lines(hub)] == ([] if dry else ["start", "error"])


@pytest.mark.parametrize("dry", [[], ["-n"]])
def test_an_older_push_is_refused_though_its_rows_are_the_same(two, dry):
    """The machine pushed here last. Notes, settings and the vault would go back to what they were, and the push time with them."""
    hub, old, env = two
    part(hub, "mba", "text/2026-11.parquet", ["x", "c", "d"])
    part(hub, "mba", "tools/2026-12.parquet", ["t"])
    for st, notes, at in ((hub, ["n1", "n2", "n3"], "2026-12-25T11:00:00+0700"), (old, ["n1"], "2026-12-25T03:59:59Z")):   # 10:59:59 here
        part(st, "mba", "vault/notes.parquet", notes, at=1_760_000_000 + len(notes))
        (st / "parts/mba/memory/claude/p/memory").mkdir(parents=True)
        (st / "parts/mba/memory/claude/p/memory/rule.md").write_text(f"a rule of {at}")
        pushed(st, "mba", at)
    before = everything(hub / "parts")
    r = fetch(env, *dry, old, "mba")
    assert r.returncode == 2 and "the other store is behind" in r.stderr and "2026-12-25T11:00:00+0700" in r.stderr, r.stdout + r.stderr
    assert everything(hub / "parts") == before
    for v in ("", '{"machine": "mba", "at": "2026-1'):         # no push there came to its end; a file that was cut
        (old / "parts/mba/_versions.json").write_text(v)
        r = fetch(env, *dry, old, "mba")
        assert r.returncode == 2 and "does not say when" in r.stderr and everything(hub / "parts") == before, r.stdout + r.stderr
    pushed(old, "mba", "2026-12-25T11:00:01+0700")             # the machine went back to that store: its vault may be smaller now
    assert fetch(env, *dry, old, "mba").returncode == 0


def test_a_month_that_only_the_hub_has_is_refused(two):
    hub, old, env = two
    part(hub, "mba", "thinking/2026-08.parquet", ["only here"])
    r = fetch(env, old, "mba")
    assert r.returncode == 2 and "thinking: 1 rows here, 0 there, 1 messages only here" in r.stderr


def test_a_message_that_is_shorter_there_is_refused(two):
    """No message is only here, and still something would go."""
    hub, old, env = two
    pq.write_table(pa.table({"msgkey": ["x"] * 9, "chunk": list(range(9)), "text": ["a piece"] * 9}), hub / "parts/mba/text/2026-11.parquet")
    before = everything(hub / "parts")
    r = fetch(env, old, "mba")
    assert r.returncode == 2 and "text: 11 rows here, 5 there, 0 messages only here" in r.stderr, r.stdout + r.stderr
    assert everything(hub / "parts") == before


def test_a_sealed_month_that_the_other_store_lost(two):
    hub, old, env = two
    (old / "parts/mba/text/2026-10.parquet").unlink()
    before = everything(hub / "parts")
    r = fetch(env, old, "mba")
    assert r.returncode == 1 and "1 of 2 sealed parts are not what the machine's receipts say: text/2026-10.parquet" in r.stderr, r.stderr
    assert everything(hub / "parts") == before


@pytest.mark.parametrize("harm, says", [
    ("(stage / 'text/2026-11.parquet').write_bytes((stage / 'text/2026-11.parquet').read_bytes()[:-9])", "cannot be opened"),
    ("import test_fetch as T; T.part(stage.parent / 'x', 'm', 't', list('xce')); os.replace(stage.parent / 'x/parts/m/t', stage / 'text/2026-11.parquet')", "receipts say"),
    ("(stage / 'tools/2026-12.parquet').unlink()", "did not come"),   # no receipt speaks of the open month
    ("(stage / 'meta/receipts.json').write_text('{')", "receipts.json cannot be read"),
    ("sys.stderr.write('connection lost'); rc = 12", "connection lost"),
])
def test_a_broken_copy_is_an_error_and_the_old_data_is_whole(two, harm, says):
    hub, old, env = two
    before = everything(hub / "parts")
    fake_rsync(env, harm)
    r = fetch(env, old, "mba")
    assert r.returncode == 1 and says in r.stderr, r.stdout + r.stderr
    ev = lines(hub)
    assert [e["state"] for e in ev] == ["start", "error"] and says in ev[-1]["error"]
    assert everything(hub / "parts") == before and not (hub / "fetch/stage-mba").exists()


@pytest.mark.parametrize("gone", ["", "sys.stderr.write('file has vanished'); rc = 24"])   # a push renames its files: rsync may miss one
def test_a_push_that_lands_during_the_copy_is_copied_again(two, gone):
    hub, old, env = two
    runs = fake_rsync(env, f"""if n == 1:
    import test_fetch as T
    old = Path({str(old)!r})
    T.part(old, 'mba', 'text/2026-11.parquet', list('xcdef'), at=1_770_000_000)
    T.receipts(old, 'mba', 'text/2026-10.parquet', 'text/2026-11.parquet')
    T.pushed(old, 'mba', '2026-12-25T10:10:00+0700')
    {gone}""")
    r = fetch(env, old, "mba")
    assert r.returncode == 0 and runs.read_text() == "xx", r.stderr
    assert pq.read_table(hub / "parts/mba/text/2026-11.parquet").num_rows == 5
    assert "10:10" in (hub / "parts/mba/_versions.json").read_text()


@pytest.mark.parametrize("junk", [b"", b"\0\0\0\n", b'\xb8", "message": "machine mba"}\n'])   # after a power loss; a letter cut in half
def test_a_push_that_still_runs_there_is_waited_for_and_then_left(two, junk):
    hub, old, env = two
    with open(old / "logs/jobs.jsonl", "ab") as f:
        f.write(junk)
    pushed(old, "mba", "2026-12-25T10:00:00+0700", state="start", job="open")
    before, runs = everything(hub / "parts"), fake_rsync(env, "")
    r = fetch(env, old, "mba")
    assert r.returncode == 75 and "keeps pushing" in r.stderr and not runs.exists()
    assert everything(hub / "parts") == before and lines(hub)[-1]["state"] == "error"
    pushed(old, "mba", "2026-12-25T10:20:00+0700", job="open")
    assert fetch(env, old, "mba").returncode == 0


def test_a_push_to_this_hub_that_still_runs(two):
    hub, old, env = two
    pushed(hub, "mba", "2026-12-25T11:00:00+0700", state="start", job="open")
    before, runs = everything(hub / "parts"), fake_rsync(env, "")
    r = fetch(env, old, "mba")
    assert r.returncode == 75 and "is pushing to this hub itself" in r.stderr and not runs.exists()
    assert everything(hub / "parts") == before


@pytest.mark.parametrize("does", ["", "T.part(hub, 'mba', 'text/2026-10.parquet', 'abc')", "(hub / 'parts/mba/text/2026-10.parquet').write_bytes(b'')"])
def test_a_push_to_this_hub_during_the_copy_wins(two, does):
    """Also when a check fails by it: rsync left the part out as the same one, and then the push put another in its place."""
    hub, old, env = two
    fake_rsync(env, f"import test_fetch as T; hub = Path({str(hub)!r}); T.pushed(hub, 'mba', '2026-12-25T11:00:00+0700'); {does}")
    r = fetch(env, old, "mba")
    assert r.returncode == 75 and "pushed to this hub itself" in r.stderr, r.stderr
    assert "11:00" in (hub / "parts/mba/_versions.json").read_text() and not (hub / "parts/mba/tools").exists()


def test_a_push_to_this_hub_after_the_copy_wins_too(two, monkeypatch):
    """While the folder as it was is kept: seconds, for thousands of files."""
    hub, old, _ = two
    keep = F.Fetch.keep
    monkeypatch.setattr(F.Fetch, "keep", lambda self: (keep(self), pushed(hub, "mba", "2026-12-25T11:00:00+0700"))[0])
    f = F.Fetch(str(hub), F.Source(str(old)), "mba", False)
    with pytest.raises(F.Stop, match="pushed to this hub itself"):
        f.run()
    assert "11:00" in (hub / "parts/mba/_versions.json").read_text() and not (hub / "parts/mba/tools").exists()
    assert f.back is None and os.listdir(hub / "fetch/before") == []


def test_a_folder_that_cannot_be_kept(two, monkeypatch):
    """No way back, no change: and what was kept of it does not stay, for it looks like a whole one."""
    hub, old, _ = two
    link = os.link
    def not_all(a, b, **kw):
        if a.endswith("2026-11.parquet"):
            raise OSError(18, "Cross-device link", a)
        link(a, b, **kw)
    monkeypatch.setattr(os, "link", not_all)
    before = everything(hub / "parts")
    with pytest.raises(shutil.Error):
        F.Fetch(str(hub), F.Source(str(old)), "mba", False).run()
    assert everything(hub / "parts") == before and os.listdir(hub / "fetch/before") == [] and lines(hub)[-1]["state"] == "error"


def test_a_long_job_log(two):
    """Old lines leave the end of the log that is read, and nobody pushed for that. Here the fetch's own lines moved them out: from the
    eighth one of a machine on, each stopped with "pushed to this hub itself"."""
    hub, old, env = two
    for n in range(30):
        pushed(hub, "mba", f"2026-12-03T10:00:{n:02d}+0700")
    log = old / "logs/jobs.jsonl"                                # mba's line is the first that a look finds; others push during the copy
    other = json.dumps({"job": "push-m5", "verb": "push", "state": "done", "message": "machine m5"}) + "\n"
    full = F.jobs.TAIL - len(log.read_text())
    with open(log, "a") as f:
        f.write(other * (full // len(other) - 1) + " " * (full % len(other) + len(other) - 1) + "\n")
    runs = fake_rsync(env, f"open({str(log)!r}, 'a').write({other!r})")
    r = fetch(env, old, "mba")
    assert r.returncode == 0 and runs.read_text() == "x", r.stdout + r.stderr


def test_a_push_that_is_dead_or_old_is_not_waited_for():
    def line(ago, **kw):
        return {"job": "push-mba-1", "state": "start", "host": "elsewhere", "pid": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago)), **kw}
    dead = subprocess.Popen(["true"])
    dead.wait()
    assert F.pushing([line(5)]) and not F.pushing([line(5), line(4, state="done")])
    assert not F.pushing([line(A.PUSHING + 60)])
    assert not F.pushing([line(5, host=socket.gethostname(), pid=dead.pid)])


def test_two_fetches_at_once(two):
    hub, old, env = two
    (hub / "fetch").mkdir()
    before = everything(hub / "parts")
    with open(hub / "fetch/mba.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = fetch(env, old, "mba")
        assert r.returncode == 75 and "another fetch of mba" in r.stderr
        assert everything(hub / "parts") == before and lines(hub) == []
    both = [subprocess.Popen([str(BIN), str(old), "mba"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(2)]
    assert sorted(p.wait(timeout=120) for p in both) in ([0, 75], [0, 0])
    assert pq.read_table(hub / "parts/mba/text/2026-11.parquet").num_rows == 3


def test_a_kill_writes_the_last_line(two):
    hub, old, env = two
    before = everything(hub / "parts")
    fake_rsync(env, "import signal, time; os.kill(os.getppid(), signal.SIGTERM); time.sleep(1)")
    assert fetch(env, old, "mba").returncode == 143
    assert [e["state"] for e in lines(hub)] == ["start", "error"] and everything(hub / "parts") == before


@pytest.mark.parametrize("name", ["../old", "..", ".", "", "mba/text", "/etc", "Mba", "mba\n", "-n", "a b", "$(id)"])
def test_a_name_that_is_no_folder_of_parts(two, name):
    hub, old, env = two
    before = everything(hub)
    r = fetch(env | {"RELIC5_NEW_MACHINE": "1"}, old, "mba", name)   # the good one before it does not run either
    assert r.returncode == 2 and "bad machine name" in r.stderr
    assert everything(hub) == before


def test_links_do_not_lead_out(two, tmp_path):
    hub, old, env = two
    out = tmp_path / "out"
    out.mkdir()
    (hub / "parts/linked").symlink_to(out)
    part(old, "linked", "text/2026-10.parquet", ["a"])
    r = fetch(env, old, "linked")
    assert r.returncode == 2 and "resolves to" in r.stderr
    (hub / "parts/mba/tools").symlink_to(out)
    r = fetch(env, old, "mba")
    assert r.returncode == 2 and "is a link" in r.stderr and os.listdir(out) == []
    (hub / "parts/mba/tools").unlink()
    (old / "parts/mba/memory").symlink_to("/etc")              # and none is taken over
    (old / "parts/mba/meta/vaults.json").symlink_to("/etc/hosts")
    assert fetch(env, old, "mba").returncode == 0
    assert not (hub / "parts/mba/memory").exists() and not (hub / "parts/mba/meta/vaults.json").is_symlink()


def test_a_folder_that_is_a_file_here(two):
    """With GNU rsync it stopped with the parts in and the rest not, each time again. openrsync stops at the copy."""
    hub, old, env = two
    here, there = (st / "parts/mba/memory/claude/p/topic" for st in (hub, old))
    here.parent.mkdir(parents=True)
    here.write_text("a note")
    there.mkdir(parents=True)
    (there / "one.md").write_text("a note of a folder of notes")
    before = everything(hub / "parts")
    r = fetch(env, old, "mba")
    assert r.returncode in (1, 2) and "topic" in r.stderr and everything(hub / "parts") == before, r.stderr
    with pytest.raises(F.Stop, match="is a file here"):
        F.check_places(str(old / "parts/mba"), str(hub / "parts/mba"))


@pytest.mark.parametrize("m", ["mba", "mini"])
def test_a_folder_that_is_a_link_there_is_no_whole_copy(two, tmp_path, m):
    """rsync leaves a link out and says nothing: it was "ok" with the new push time, and without the rows."""
    hub, old, env = two
    part(old, m, "text/2026-11.parquet", ["x", "c", "d"])
    (old / f"parts/{m}/text").rename(tmp_path / "another disk")
    (old / f"parts/{m}/text").symlink_to(tmp_path / "another disk")
    before = everything(hub / "parts")
    r = fetch(env | {"RELIC5_NEW_MACHINE": "1"}, old, m)
    assert r.returncode == 1 and "text/2026-11.parquet has" in r.stderr and "did not come" in r.stderr, r.stdout + r.stderr
    assert everything(hub / "parts") == before


def test_a_read_only_folder(two):
    """It stopped with half of the files in, and every later fetch of the machine stopped at the copy that nobody could remove."""
    hub, old, env = two
    here, there = (st / "parts/mba/memory/claude/p/memory" for st in (hub, old))
    for d, text in ((here, "a rule"), (there, "a newer rule"), (hub / "fetch/stage-mba/x", "of a fetch that was killed")):
        d.mkdir(parents=True)
        (d / "rule.md").write_text(text)
        d.chmod(0o555)
    try:
        r = fetch(env, old, "mba")
        assert r.returncode == 0 and (here / "rule.md").read_text() == "a newer rule", r.stderr
        assert not (hub / "fetch/stage-mba").exists()
        cmd = next(x for x in r.stdout.splitlines() if x.startswith("way back")).split(None, 2)[2]
        subprocess.run(["sh", "-c", cmd], check=True)
        assert (here / "rule.md").read_text() == "a rule"
    finally:
        for d in [here, there, *hub.glob("fetch/**/memory/claude/p/memory")]:
            d.chmod(0o755)


def test_a_part_with_a_blank_in_its_name(two):
    """The Finder names a second copy "2026-10 2.parquet"."""
    hub, old, env = two
    for st in (hub, old):
        part(st, "mba", "text/2026-10 2.parquet", ["a", "b"], at=1_760_000_000 + (st is old))
    r = fetch(env, old, "mba")
    assert r.returncode == 0 and "3 -> 5" in r.stdout, r.stderr


def test_a_machine_that_the_hub_does_not_know(two):
    hub, old, env = two
    part(old, "mini", "text/2026-10.parquet", ["n"])
    r = fetch(env, old, "mini")
    assert r.returncode == 2 and "RELIC5_NEW_MACHINE=1" in r.stderr and not (hub / "parts/mini").exists()
    r = fetch(env | {"RELIC5_NEW_MACHINE": "1"}, old, "mini")
    assert r.returncode == 0 and (hub / "parts/mini/text/2026-10.parquet").exists(), r.stderr
    r = fetch(env, old, "nobody")
    assert r.returncode == 2


def test_all_machines_are_looked_at_before_the_first_one_changes(two):
    hub, old, env = two
    part(hub, "m5", "text/2026-10.parquet", ["m"])
    before = everything(hub)
    r = fetch(env, old, "mba", "m5")
    assert r.returncode == 2 and "holds no parts/m5" in r.stderr and everything(hub) == before


def test_no_store_here(two, tmp_path):
    _, old, env = two
    r = fetch(env | {"RELIC5_ROOT": str(tmp_path / "nowhere"), "RELIC5_NEW_MACHINE": "1"}, old, "mba")
    assert r.returncode == 2 and "no store at" in r.stderr and not (tmp_path / "nowhere").exists()


def test_a_hub_that_was_switched_to_another_folder(two, tmp_path):
    """On the Storage page: ~/relic5 is its mirror from then on, and what goes in there the hub never sees."""
    hub, old, env = two
    shutil.copytree(hub, tmp_path / "relic5")
    (tmp_path / ".config/relic5").mkdir(parents=True)
    (tmp_path / ".config/relic5/storage.json").write_text(json.dumps({"root": str(hub), "mirror": str(tmp_path / "relic5")}))
    del env["RELIC5_ROOT"]
    before = everything(tmp_path / "relic5")
    r = fetch(env, old, "mba")
    assert r.returncode == 0 and (hub / "parts/mba/tools/2026-12.parquet").exists() and everything(tmp_path / "relic5") == before, r.stderr


@pytest.mark.parametrize("store", ["-oProxyCommand=x", "me@old:a b", "me@old:$(id)", ":x", ""])
def test_a_store_that_is_none(two, store):
    hub, _, env = two
    assert fetch(env, store, "mba").returncode == 2 and lines(hub) == []
    assert fetch(env, hub, "mba").returncode == 2                # itself


@pytest.mark.parametrize("shell", ["sh", "zsh", "tcsh", "fish", "plain"])   # zsh is what a Mac has
def test_over_ssh(two, tmp_path, shell):
    hub, old, env = two
    for name, text in (("ssh", FAKE_SSH), ("plain", PLAIN_SHELL)):
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)
    if not shutil.which(shell, path=env["PATH"]):
        pytest.skip(f"no {shell} here")
    env = env | {"FAKE_HOME": str(tmp_path), "FAKE_LOG": str(tmp_path / "hosts"), "FAKE_SHELL": shell}
    r = fetch(env, "me@old-hub:old", "mba", "white")
    assert r.returncode == 0, r.stderr
    assert {h.split("@")[-1] for h in (tmp_path / "hosts").read_text().split()} == {"old-hub"}   # GNU rsync gives the login as -l
    assert pq.read_table(hub / "parts/mba/text/2026-11.parquet").num_rows == 3
    assert pq.read_table(hub / "parts/white/text/2026-10.parquet").num_rows == 2
    assert lines(hub)[0]["fetched_from"] == "me@old-hub"


# Two names that are one to a Mac's disk (#469). The tests run on Linux too, whose disk tells them apart: there both files come

def test_how_apfs_compares_names():
    fold = lambda s: F.unicodedata.normalize("NFD", F.unicodedata.normalize("NFD", s).casefold())
    assert F.one_name(["o/Dust", "O/dust", "o/dusts", "caf\u00e9", "cafe\u0301"], fold) == [["O/dust", "o/Dust"], ["cafe\u0301", "caf\u00e9"]]


@pytest.fixture
def pairs(two):
    """The other store with a pair, when this disk can hold one, and a file that has only its folder in common with it."""
    hub, old, env = two
    top = old / "parts/mba/git/h.example"
    for name, text, at in (("Org/[a] b.log", "old", 1_760_000_000), ("org/[a] b.log", "newer", 1_760_000_100), ("Org/one.log", "1", 1_760_000_000)):
        (top / name).parent.mkdir(parents=True, exist_ok=True)
        (top / name).write_text(text)
        os.utime(top / name, (at, at))
    return hub, old, env, top


def test_of_a_pair_the_newest_comes_and_only_once(pairs):
    hub, old, env, top = pairs
    apart = len(list(top.iterdir())) == 2
    assert fetch(env, old, "mba").returncode == 0
    git = hub / "parts/mba/git/h.example"
    assert (git / "org/[a] b.log").read_text() == "newer" and (git / "Org/one.log").read_text() == "1"
    assert not apart or (git / "Org/[a] b.log").read_text() == "old"
    r = fetch(env, "-n", old, "mba")
    assert "would come 0 files" in r.stdout, r.stdout + r.stderr


def test_which_of_a_pair_stays_there(pairs, tmp_path, monkeypatch):
    """The choice itself, as if this hub's disk took the two for one."""
    hub, old, env, top = pairs
    if len(list(top.iterdir())) != 2:
        pytest.skip("this disk cannot hold a pair")
    monkeypatch.setattr(F, "folding", lambda root: str.casefold)
    f = F.Fetch(str(hub), F.Source(str(old)), "mba", False)
    f.run()
    git = hub / "parts/mba/git/h.example"
    assert (git / "org/[a] b.log").read_text() == "newer" and (git / "Org/one.log").read_text() == "1"
    assert not (git / "Org/[a] b.log").exists()
