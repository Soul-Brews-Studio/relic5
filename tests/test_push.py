"""bin/relic5-push against a fake hub: ssh runs the command here with HOME = the hub's home; rsync is real."""
import json, os, shutil, signal, subprocess, time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_SSH = """#!/bin/sh
while [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done
shift   # host
export HOME="$FAKE_HUB_HOME"
cd "$HOME" && exec sh -c "$*"
"""


@pytest.fixture
def env(tmp_path):
    src, hub, fb = tmp_path / "extract", tmp_path / "hubhome", tmp_path / "fakebin"
    for d in (src / "text", src / "tools", src / "report", hub, fb):
        d.mkdir(parents=True)
    (src / "text/2026-10.parquet").write_bytes(b"x" * 1000)
    (src / "text/.2026-11.parquet.part").write_bytes(b"half")
    (src / "tools/2026-10.parquet").write_bytes(b"y" * 10)
    (src / "report/report.json").write_text("{}")
    (fb / "ssh").write_text(FAKE_SSH)
    (fb / "ssh").chmod(0o755)
    e = dict(os.environ, PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub), RELIC5_SRC=str(src),
             HOME=str(tmp_path / "home"), RELIC5_HUB="hub", RELIC5_MACHINE="m5", RELIC5_GIT="0", RELIC5_PUSH_SECRETS="off",
             RELIC5_NEW_MACHINE="1", RELIC5_MACHINE_FILE=str(tmp_path / "no-name-file"),
             RELIC5_HUB_SSH_FILE=str(tmp_path / "no-hub-ssh"))   # never walk this machine's real ghq tree
    os.makedirs(e["HOME"])
    return src, hub, e


def push(e, *args):
    return subprocess.run([os.path.join(REPO, "bin/relic5-push"), *args], env=e, capture_output=True, text=True)


def test_push_streams_only(env):
    src, hub, e = env
    r = push(e)
    assert r.returncode == 0, r.stderr
    base = hub / "relic5/parts/m5"
    assert (base / "text/2026-10.parquet").stat().st_size == 1000
    assert (base / "tools/2026-10.parquet").exists()
    assert not (base / "report").exists()                       # derived reports stay home
    assert not (base / "text/.2026-11.parquet.part").exists()   # half-written part never sent
    assert os.path.getmtime(base / "text/2026-10.parquet") == pytest.approx(os.path.getmtime(src / "text/2026-10.parquet"), abs=1)
    assert "stream text     files=1" in r.stdout
    v = __import__("json").load(open(base / "_versions.json"))
    assert v["machine"] == "m5" and "relic-scan" in v and v["relic5-push"]
    # the stamp is the commit that last changed the script, not HEAD: identical copies installed at different
    # commits must not read as different versions (2026-10-24: eae351e, 039a4ee, a8e7f33 were one script)
    own = subprocess.run(["git", "-C", os.path.join(REPO, "bin"), "log", "-1", "--format=%h", "--", "relic5-push"],
                         capture_output=True, text=True).stdout.strip()
    assert v["relic5-push"] == own
    evs = [__import__("json").loads(l) for l in open(hub / "relic5/logs/jobs.jsonl")]
    assert [e["state"] for e in evs] == ["start", "done"] and evs[1]["unit"] == "bytes" and evs[1]["done"] > 0


def test_second_push_sends_nothing_and_never_deletes(env):
    src, hub, e = env
    push(e)
    (src / "tools/2026-10.parquet").unlink()
    r = push(e)
    assert r.returncode == 0
    assert "stream text     files=0" in r.stdout
    assert (hub / "relic5/parts/m5/tools/2026-10.parquet").exists()   # no --delete


def test_refuses_symlinked_target(env, tmp_path):
    src, hub, e = env
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (hub / "relic5/parts").mkdir(parents=True)
    os.symlink(elsewhere, hub / "relic5/parts/m5")
    r = push(e)
    assert r.returncode == 1 and "refuse" in r.stderr
    assert list(elsewhere.iterdir()) == []


def test_bad_machine_name(env):
    _, _, e = env
    assert push(dict(e, RELIC5_MACHINE="../x")).returncode == 2


def test_waits_for_extract_lock(env):
    src, _, e = env
    (src / ".lock").touch()
    holder = subprocess.Popen(["perl", "-MFcntl=:flock", "-e", 'open(F,"<",$ARGV[0]); flock(F,LOCK_EX); print "held\\n"; $|=1; sleep 30',
                               str(src / ".lock")], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline() == "held\n"
        r = push(e)
        assert r.returncode == 75 and "relic-extract is running" in r.stderr
    finally:
        holder.kill()
    assert push(e).returncode == 0


def test_local_hub_needs_no_ssh(env, tmp_path):
    src, _, e = env
    home = tmp_path / "selfhome"
    home.mkdir()
    e = dict(e, RELIC5_HUB="local", HOME=str(home), PATH="/usr/bin:/bin:/opt/homebrew/bin")   # no fake ssh on PATH
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert (home / "relic5/parts/m5/text/2026-10.parquet").exists()


def test_a_hub_out_of_reach_ends_with_the_reason(env, tmp_path):
    """The last line of a push is all that an import shows of it, and what `relic5 link` looks at (cli/src/link.rs public)."""
    _, _, e = env
    ssh = tmp_path / "fakebin/ssh"
    ssh.write_text("#!/bin/sh\necho 'a banner' >&2\necho 'ssh: connect to host m6 port 22: Operation timed out' >&2\nexit 255\n")
    r = push(e)
    assert r.returncode == 1 and "a banner" in r.stderr
    assert r.stderr.splitlines()[-1] == f"cannot reach {e['RELIC5_HUB']}: ssh: connect to host m6 port 22: Operation timed out"
    ssh.write_text("#!/bin/sh\nexit 255\n")
    assert push(e).stderr.splitlines()[-1] == f"cannot reach {e['RELIC5_HUB']}"


def test_an_http_hub_url_names_no_login_so_the_file_decides(env, tmp_path):
    src, hub, e = env
    e = dict(e, RELIC5_HUB="http://hub:8795")             # what relic-chain exports for its SYNC check
    r = push(e)
    assert r.returncode == 2 and "no hub to push to" in r.stderr and not (hub / "relic5").exists()   # no built-in hub
    f = tmp_path / "hub-ssh"
    f.write_text("nat@hub\n")
    r = push(dict(e, RELIC5_HUB_SSH_FILE=str(f)))
    assert r.returncode == 0, r.stderr
    assert "-> nat@hub:" in r.stdout and (hub / "relic5/parts/m5/text/2026-10.parquet").exists()


def test_no_target_at_all_stops(env):
    src, hub, e = env
    e = {k: v for k, v in e.items() if k != "RELIC5_HUB"}
    r = push(e)
    assert r.returncode == 2 and "no hub to push to" in r.stderr


def test_a_target_that_names_this_machine_is_local(env, tmp_path):
    src, _, e = env
    home = tmp_path / "selfhome"
    home.mkdir()
    f = tmp_path / "hub-ssh"
    me = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    e = {k: v for k, v in e.items() if k != "RELIC5_HUB"}
    for target in (f"{me}@m5.example.ts.net", "M5"):      # RELIC5_MACHINE is m5; without an account in it, ssh takes this one
        f.write_text(target + "\n")
        r = push(dict(e, RELIC5_HUB_SSH_FILE=str(f), HOME=str(home), PATH="/usr/bin:/bin:/opt/homebrew/bin"))   # no fake ssh
        assert r.returncode == 0, r.stderr
        assert (home / "relic5/parts/m5/text/2026-10.parquet").exists()
        shutil.rmtree(home / "relic5")


def test_a_hub_in_another_account_of_this_machine_is_reached_over_ssh(env, tmp_path):
    """#500: the store is in that account's home. What lies in ours is an old one: nothing may be written there."""
    src, hub, e = env
    old = tmp_path / "home/relic5/parts/m5/text"
    old.mkdir(parents=True)
    me = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    r = push(dict(e, RELIC5_HUB=f"not-{me}@m5.example.ts.net"))
    assert r.returncode == 0, r.stderr
    assert f"-> not-{me}@m5.example.ts.net:" in r.stdout and (hub / "relic5/parts/m5/text/2026-10.parquet").exists()
    assert not list(old.iterdir()) and not (tmp_path / "home/relic5/logs").exists()


def test_a_push_that_lost_part_files_is_no_new_push_time(env, tmp_path):
    """#405: the hub calls an old MISMATCH stale once a push came after it, so only a whole push may say it came."""
    src, hub, e = env
    assert push(e).returncode == 0
    versions = hub / "relic5/parts/m5/_versions.json"
    versions.write_text('{"at": "before"}')
    lossy = tmp_path / "fakebin/rsync"   # the line drops while the text parts go up
    lossy.write_text(f'#!/bin/sh\ncase "$*" in *extract/text/*) echo "connection lost" >&2; exit 12;; esac\nexec {shutil.which("rsync")} "$@"\n')
    lossy.chmod(0o755)
    r = push(e)
    assert r.returncode == 1 and "connection lost" in r.stderr and versions.read_text() == '{"at": "before"}'
    evs = [__import__("json").loads(l) for l in open(hub / "relic5/logs/jobs.jsonl")]
    assert evs[-1]["state"] == "error"   # and the hub says so
    lossy.unlink()
    assert push(e).returncode == 0 and "before" not in versions.read_text()


def test_a_push_to_a_bucket_sends_its_time_last_and_only_when_all_arrived(env, tmp_path):
    src, hub, e = env
    bucket, sent, key = tmp_path / "bucket", tmp_path / "sent", tmp_path / "s3-push"
    bucket.mkdir()
    key.write_text("key\nsecret\n")
    aws = tmp_path / "fakebin/aws"   # aws --endpoint-url X s3 cp <file or -> s3://hub/<name>; FAKE_LOSE names one it cannot store
    aws.write_text(f"""#!/bin/sh
shift 3
[ "$1" = ls ] && exit 0
to={bucket}/${{3#s3://hub/}}
case "$3" in *"${{FAKE_LOSE:-nothing}}"*) exit 1;; esac
mkdir -p "$(dirname "$to")" && cat "$2" > "$to" && echo "${{3#s3://hub/}}" >> {sent}
""")
    aws.chmod(0o755)
    e = dict(e, RELIC5_HUB="s3://hub", RELIC5_S3_KEY=str(key), RELIC5_STAGE=str(tmp_path / "stage"))
    r = push(dict(e, FAKE_LOSE="tools/2026-10.parquet"))
    assert r.returncode == 1, r.stderr
    assert (bucket / "parts/m5/text/2026-10.parquet").exists() and not (bucket / "parts/m5/_versions.json").exists()
    assert push(e).returncode == 0
    parts = [x for x in sent.read_text().split() if x.startswith("parts/")]
    assert parts[-2:] == ["parts/m5/tools/2026-10.parquet", "parts/m5/_versions.json"]


def test_push_sends_the_chain_sync_line(env, tmp_path):
    src, hub, e = env
    log = tmp_path / "relic-chain.log"
    log.write_text("x\n2026-10-23 23:10:15 SYNC OK  text|868825 thinking|1 tools|2\nchain start\n")
    assert push(dict(e, RELIC5_CHAIN_LOG=str(log))).returncode == 0
    import json as _j
    assert _j.load(open(hub / "relic5/parts/m5/_sync.json"))["line"] == "2026-10-23 23:10:15 SYNC OK  text|868825 thinking|1 tools|2"


def test_extra_memory_root_gets_its_own_home(env, tmp_path):
    """RELIC5_MEMORY_ROOTS: another user's exported notes go to <parent>-<home>, never on top of this account's."""
    src, hub, e = env
    home, export = tmp_path / "me", tmp_path / "nat-export"
    for h, text in ((home / ".claude", "mine"), (export / ".claude", "nat's")):
        d = h / "projects/-opt-x/memory"
        d.mkdir(parents=True)
        (d / "note.md").write_text(text)
    r = push(dict(e, HOME=str(home), RELIC5_MEMORY_ROOTS=str(export / ".claude")))
    assert r.returncode == 0, r.stderr
    mem = hub / "relic5/parts/m5/memory"
    assert (mem / "claude/-opt-x/memory/note.md").read_text() == "mine"
    assert (mem / "nat-export-claude/-opt-x/memory/note.md").read_text() == "nat's"


def test_git_logs_of_every_ghq_repo(env, tmp_path):
    """Each repo of `ghq list` goes as one raw git log; a repo whose refs did not move is not read again."""
    src, hub, e = env
    root, fb = tmp_path / "ghq", tmp_path / "fakebin"
    repo = root / "github.com/acme/widget"
    repo.mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                                  env=dict(os.environ, GIT_AUTHOR_DATE="2025-03-25T16:28:00+07:00", GIT_COMMITTER_DATE="2025-03-25T16:28:00+07:00"))
    g("init", "-q")
    g("-c", "user.name=Nat", "-c", "user.email=n@x", "commit", "-q", "--allow-empty", "-m",
      "Fix template paths\n\n🤖 Generated with [Claude Code](https://claude.ai/code)\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    (root / "github.com/acme/empty").mkdir(parents=True)   # not a repo: skipped, nothing sent
    (fb / "ghq").write_text(f"#!/bin/sh\n[ \"$1\" = root ] && echo {root} && exit 0\nprintf '%s\\n' {repo} {root}/github.com/acme/empty\n")
    (fb / "ghq").chmod(0o755)
    cache = tmp_path / "gitcache"
    e = dict(e, RELIC5_GIT="1", RELIC5_GIT_CACHE=str(cache))
    r = push(e)
    assert r.returncode == 0, r.stderr
    log = (hub / "relic5/parts/m5/git/github.com/acme/widget.log").read_text()
    h, author, _, name, _, subject, body = log.rstrip("\x1e\n").split("\x1f")
    assert len(h) == 40 and author == "2025-03-25T16:28:00+07:00" and name == "Nat" and subject == "Fix template paths"
    assert "Co-Authored-By: Claude" in body
    assert not list((hub / "relic5/parts/m5/git").rglob("*.refs")) and not (hub / "relic5/parts/m5/git/github.com/acme/empty.log").exists()
    assert "stream git" in r.stdout
    before = os.path.getmtime(cache / "github.com/acme/widget.log")
    os.utime(cache / ".stamp", (0, 0))   # due again, but the refs did not move
    assert push(e).returncode == 0
    assert os.path.getmtime(cache / "github.com/acme/widget.log") == before


@pytest.mark.parametrize("missing", ["ghq", "git"])
def test_a_machine_without_git_pushes_the_rest(env, tmp_path, missing):
    """Its messages and its own config files go, no git logs, and the push does not fail."""
    src, hub, e = env
    tools, root = tmp_path / "tools", tmp_path / "ghq"
    tools.mkdir()
    for d in e["PATH"].split(":")[1:]:   # all of this machine's tools but the two
        for f in os.listdir(d) if os.path.isdir(d) else []:
            if f not in ("ghq", "git") and not (tools / f).is_symlink():
                (tools / f).symlink_to(os.path.join(d, f))
    if missing == "git":
        (root / "github.com/acme/widget").mkdir(parents=True)
        (root / "github.com/acme/CLAUDE.md").write_text("rules of the org")
        (tools / "ghq").write_text(f"#!/bin/sh\n[ \"$1\" = root ] && echo {root} && exit 0\n[ \"$2\" = -p ] && echo {root}/github.com/acme/widget || echo github.com/acme/widget\n")
        (tools / "ghq").chmod(0o755)
    e = dict(e, PATH=f"{e['PATH'].split(':')[0]}:{tools}", RELIC5_GIT="1", RELIC5_GIT_CACHE=str(tmp_path / "c"), RELIC5_CONFIG="1", RELIC5_CONFIG_STAGE=str(tmp_path / "stage"))
    (tmp_path / "home/.claude").mkdir()
    (tmp_path / "home/.claude/CLAUDE.md").write_text("my rules")
    r = push(e)
    assert r.returncode == 0, r.stderr
    base = hub / "relic5/parts/m5"
    sent = {str(p.relative_to(base / "config")).split("/", 1)[1] for p in (base / "config").rglob("*.md")}
    assert (base / "text/2026-10.parquet").exists() and not list(base.rglob("*.log"))
    assert sent == {"home/claude/CLAUDE.md"} | ({"ghq/github.com/acme/CLAUDE.md"} if missing == "git" else set())


def test_every_ssh_of_a_push_gives_up_on_a_silent_hub(env, tmp_path):
    """#527: a timer starts no second push while one stands still, so one that waits for ever would be the last."""
    src, hub, e = env
    ssh, log = tmp_path / "fakebin/ssh", tmp_path / "ssh.log"
    ssh.write_text(FAKE_SSH.replace("#!/bin/sh\n", f'#!/bin/sh\necho "$@" | head -1 >> {log}\n', 1))
    assert push(e).returncode == 0
    calls = log.read_text().splitlines()
    assert sum(" rsync --server" in c for c in calls) > 1 and sum(" rsync --server" not in c for c in calls) > 1, calls
    for c in calls:
        assert all(f"-o {o}" in c for o in ("BatchMode=yes", "ConnectTimeout=10", "ServerAliveInterval=15", "ServerAliveCountMax=4")), c


@pytest.mark.parametrize("how", ["TERM", "INT", "HUP", "nobody reads"])
def test_a_push_that_is_stopped_says_so(env, tmp_path, how):
    """#533: without a last line the hub takes it for one that runs, and indexes for no machine, for ten minutes."""
    src, hub, e = env
    ssh, hold, log = tmp_path / "fakebin/ssh", tmp_path / "hold", hub / "relic5/logs/jobs.jsonl"
    ssh.write_text(FAKE_SSH.replace("export HOME", f'case "$*" in *"rsync --server"*) while [ -e {hold} ]; do sleep 0.05; done;; esac\nexport HOME', 1))
    hold.touch()
    p = subprocess.Popen([os.path.join(REPO, "bin/relic5-push")], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                         preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))      # (tests that run in the background have it ignored)
    until(lambda: log.exists() and '"start"' in log.read_text())
    if how == "nobody reads":      # whoever began it is gone, and it goes on until it says something
        p.stdout.close(), p.stderr.close()
        hold.unlink()
    else:
        time.sleep(0.3)      # rsync is at work
        os.killpg(p.pid, getattr(signal, f"SIG{how}"))
    assert p.wait(timeout=20) == 143
    last = [json.loads(x) for x in log.read_text().splitlines()]
    assert [(x["state"], x.get("rc")) for x in last] == [("start", None), ("error", 143)] and last[0]["job"] == last[1]["job"], last


def until(true, most=20.0):
    t = time.time()
    while not true():
        assert time.time() - t < most, "that did not happen"
        time.sleep(0.05)


def test_git_repo_paths_always_carry_the_host(env, tmp_path):
    """mba's ghq root is ~/Code/github.com: its repos still land as github.com/<org>/<repo>.log."""
    src, hub, e = env
    root, fb = tmp_path / "Code/github.com", tmp_path / "fakebin"
    repo = root / "acme/widget"
    repo.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=N", "-c", "user.email=n@x", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    (fb / "ghq").write_text(f"#!/bin/sh\n[ \"$1\" = root ] && echo {root} && exit 0\necho {repo}\n")
    (fb / "ghq").chmod(0o755)
    r = push(dict(e, RELIC5_GIT="1", RELIC5_GIT_CACHE=str(tmp_path / "c")))
    assert r.returncode == 0, r.stderr
    assert (hub / "relic5/parts/m5/git/github.com/acme/widget.log").exists()


def test_an_unknown_machine_name_is_refused_unless_new_on_purpose(env, tmp_path):
    """2026-10-25: a push run by hand on the Air took its hostname and opened parts/nats-macbook-air beside mba."""
    src, hub, e = env
    e = {k: v for k, v in e.items() if k not in ("RELIC5_NEW_MACHINE", "RELIC5_MACHINE")}
    r = push(e)
    assert r.returncode == 2 and not (hub / "relic5/parts").exists()
    last = r.stderr.splitlines()[-1]      # an import shows no other line
    assert last.startswith("refuse: the hub has no machine '") and "RELIC5_NEW_MACHINE=1" in last, r.stderr
    name = tmp_path / "machine"
    name.write_text("mba\n")
    e["RELIC5_MACHINE_FILE"] = str(name)
    assert push(e).returncode == 2                      # the name file names it, but mba is new to this hub too
    assert push(e | {"RELIC5_NEW_MACHINE": "1"}).returncode == 0 and (hub / "relic5/parts/mba/text").is_dir()
    r = push(e)                                         # known now: pushes without the flag
    assert r.returncode == 0, r.stderr
