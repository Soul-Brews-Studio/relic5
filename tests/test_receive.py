"""A machine's key that opens no shell (src/relic5/receive.py, #502). The ssh in here does what sshd does with a line `command="..."`:
it runs that command whatever was asked for, with the request in SSH_ORIGINAL_COMMAND and next to nothing in the environment."""
import json, os, re, shutil, subprocess, sys

import pytest

import test_pushpaths, test_skiplist
from relic5 import pushpaths, receive, skiplist

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH = os.path.join(REPO, "bin/relic5-push")
FORCED = f"""#!/bin/sh
while [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done
shift   # host
printf '%s\\n' "$*" >> "$ASKED"
cd "$FAKE_HUB_HOME" && exec env -i HOME="$FAKE_HUB_HOME" PATH="$HUB_PATH" PYTHONPATH="{REPO}/src" SSH_ORIGINAL_COMMAND="$*" "{sys.executable}" -m relic5.cli receive m5
"""
full, lists = test_pushpaths.world, test_skiplist.world      # fixtures: a machine with every stream, and one with a listed session
JOB = {"job": "push-m5-20261226-101112-77", "verb": "push", "state": "start", "at": "2031-01-01T00:00:00Z", "pid": 77, "host": "laptop", "message": "machine other"}


def limited(e, tmp_path):
    """The same machine with a limited key."""
    fb = tmp_path / "forced"
    fb.mkdir()
    (fb / "ssh").write_text(FORCED)
    (fb / "ssh").chmod(0o755)
    where = os.path.dirname(shutil.which("rsync"))
    return dict(e, PATH=f"{fb}:{e['PATH']}", ASKED=str(tmp_path / "asked"), HUB_PATH=f"{where}:/usr/bin:/bin")


@pytest.fixture
def hub(tmp_path):
    """A hub with two machines, and ask(request, stdin): what m5's key gets."""
    home = tmp_path / "hubhome"
    for m in ("m5", "other"):
        (home / f"relic5/parts/{m}/text").mkdir(parents=True)
        (home / f"relic5/parts/{m}/text/2026-10.parquet").write_text(f"of {m}")
    (home / "relic5/readings/sessions").mkdir(parents=True)
    (home / "relic5/readings/other.jsonl").write_text("of other")
    (home / ".ssh").mkdir()
    (home / ".ssh/authorized_keys").write_text("keys")
    home = home.resolve()

    def ask(request, stdin=b"", machine="m5", **env):
        e = {"HOME": str(home), "PATH": f"{os.path.dirname(shutil.which('rsync'))}:/usr/bin:/bin", "PYTHONPATH": f"{REPO}/src", "SSH_ORIGINAL_COMMAND": request, **env}
        return subprocess.run([sys.executable, "-m", "relic5.cli", "receive", machine], env=e, input=stdin, capture_output=True, cwd=home, timeout=60)
    ask.home, ask.root = home, home / "relic5"
    return ask


def tree(root):
    """{path: what is in it, or where it leads} of all below a folder."""
    out = {}
    for d, dirs, fs in os.walk(root):
        for n in dirs + fs:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root)] = f"-> {os.readlink(p)}" if os.path.islink(p) else None if os.path.isdir(p) else open(p, "rb").read()
    return out


def refused(ask, request, stdin=b"", **env):
    """Exit 3, one line that says why, nothing on stdout, and not a byte on the hub is different."""
    before = tree(ask.home)
    r = ask(request, stdin, **env)
    assert r.returncode == 3 and r.stderr.startswith(b"relic5 receive: refused: ") and r.stdout == b"", (request, r)
    assert tree(ask.home) == before, request
    return r.stderr.decode()


# ---- a push through it ----

def same(p, text):
    """Without what tells one push from another: its time, and the time and number in a job line."""
    if p.endswith("jobs.jsonl"):
        return [{k: v for k, v in json.loads(x).items() if k not in ("job", "at", "pid", "done", "host")} for x in text.splitlines()]
    return re.sub(rb'"at": "[^"]*"', b"", text) if isinstance(text, bytes) and p.endswith(".json") else text


def test_a_full_push_brings_the_same_as_with_an_ordinary_key(full, tmp_path):
    hub, e = full
    os.makedirs(os.path.join(e["HOME"], ".claude/projects/without-notes/session"))      # the hub hears of no such folder, either way
    r = test_pushpaths.run(e)
    assert r.returncode == 0, r.stderr
    old = tree(hub / "relic5")
    hub.rename(tmp_path / "with-a-shell")
    hub.mkdir()
    e = limited(e, tmp_path)
    r = test_pushpaths.run(e)
    assert r.returncode == 0, r.stderr
    new = tree(hub / "relic5")
    assert sorted(new) == sorted(old) and {p.split("/")[2] for p in new if p.startswith("parts/m5/")} >= {"text", "thinking", "tools", "vault", "meta", "memory", "config", "git", "discord", "_versions.json"}
    assert {p for p in new if same(p, new[p]) != same(p, old[p])} == set()
    assert "readings/m5.jsonl" in new and "readings/sessions/m5.jsonl" in new
    assert [p for p, x in new.items() if x is not None and not pushpaths.allowed(p, "m5")] == []
    part = "relic5/parts/m5/text/2026-10.parquet"
    assert int(os.path.getmtime(hub / part)) == int(os.path.getmtime(tmp_path / "with-a-shell" / part))
    # nobody asked for a shell: every request is a folder, an rsync or a word
    asked = (tmp_path / "asked").read_text().splitlines()
    assert asked[0] == receive.HELLO and all(re.match(r"mkdir -p '[^']+'$|rsync --server |relic5 job$", x) for x in asked[1:]), asked
    r = test_pushpaths.run(e)      # and the second one finds all of it there
    assert r.returncode == 0 and "stream text     files=0" in r.stdout and "stream memory:claude files=0" in r.stdout, r.stdout


def test_a_dry_run_through_it_sends_no_file(full, tmp_path):
    hub, e = full
    r = test_pushpaths.run(limited(e, tmp_path), "-n")
    assert r.returncode == 0 and "stream text     files=1" in r.stdout and "stream readings files=1" in r.stdout, (r.stdout, r.stderr)
    assert [p for p, x in tree(hub / "relic5").items() if x is not None] == []


def test_the_listed_sessions_are_put_aside_by_the_hubs_own_program(lists, tmp_path):
    """What the hub had of a session before it was listed: the question goes there, and no program."""
    e, src, _, hub = lists
    e = limited(e, tmp_path)
    assert test_skiplist.push(e).returncode == 0
    test_skiplist.listed(e)
    assert "text=" in (dry := test_skiplist.push(e, "-n")).stdout and "hub keeps" in dry.stdout and not (hub / "relic5/parts/m5-kept-import").exists()
    r = test_skiplist.push(e)
    assert r.returncode == 0 and "hub keeps" in r.stdout, r.stderr
    there = test_skiplist.everything(hub / "relic5")
    mine = [p for p, t in there.items() if test_skiplist.WORD in t and not p.startswith("parts/m5/memory/")]     # (sent before, and a push deletes nothing)
    assert mine and all("kept-import" in p for p in mine), mine
    assert not any("import sys" in x for x in (tmp_path / "asked").read_text().splitlines())
    # a hub with another rule for these lists is not asked
    ssh = tmp_path / "forced/ssh"
    ssh.write_text(ssh.read_text().replace("exec env", "env") + '[ "$?" = 0 ] || exit 3\n')
    ssh.write_text(ssh.read_text().replace(' receive m5\n', ' receive m5 | sed "s/^skiplist=.*/skiplist=0/"\n'))
    before = tree(hub)
    r = test_skiplist.push(e)
    assert r.returncode == 2 and "bring both up to date" in r.stderr.splitlines()[-1] and tree(hub) == before


def test_a_key_of_another_machine_is_noticed(full, tmp_path):
    hub, e = full
    r = test_pushpaths.run(dict(limited(e, tmp_path), RELIC5_MACHINE="mini"))
    assert r.returncode == 2 and "is for the machine 'm5'" in r.stderr.splitlines()[-1] and not (hub / "relic5").exists()


def test_a_new_machine_still_needs_to_be_meant(full, tmp_path):
    _, e = full
    e = limited({k: v for k, v in e.items() if k != "RELIC5_NEW_MACHINE"}, tmp_path)
    r = test_pushpaths.run(e)
    assert r.returncode == 2 and "RELIC5_NEW_MACHINE=1" in r.stderr.splitlines()[-1]


def test_the_lines_that_other_programs_say_are_the_ones_it_knows():
    assert f"on_hub '{receive.HELLO}'" in open(PUSH).read()
    rust = open(os.path.join(REPO, "cli/src/import.rs")).read()
    assert f'HUB_INDEX_DEFAULT: &str = "{receive.INDEX}"' in rust
    assert 'format!("relic5/parts/{machine}/_sync.json")' in rust and 'format!("cat > {rel}")' in rust


# ---- what it refuses ----

@pytest.mark.parametrize("request_", [
    "", "sh", "bash -i", "id", "cat ~/.ssh/authorized_keys", "internal-sftp", "/usr/lib/openssh/sftp-server", "scp -t /tmp", "scp -f relic5",
    'printf "\\nhome=%s\\n" "$HOME"', receive.HELLO + "; id", receive.HELLO + " ", receive.INDEX + " --root /", receive.INDEX + "; id", "relic5", "relic5 token list",
    "relic5 keep", "relic5 keep now", "relic5 keep go /", "relic5 job x", "relic5 receive other", "python3 -c 1", "RELIC5 job",
    "cat > relic5/parts/other/_sync.json", "cat > relic5/parts/m5/_sync.json; id", "cat > relic5/parts/m5/../other/_sync.json", "cat relic5/parts/m5/_sync.json"])
def test_what_is_no_word_of_it(hub, request_):
    refused(hub, request_)


@pytest.mark.parametrize("where", ["{p}/other", "{p}/other/text/", "{p}/m5/../other", "{p}/m5/./text", "{p}/m5/text/../../../.ssh", "{p}", "{p}/", "{p}/m5x", "{p}/m5-kept-import/text", "/", "/tmp/x", "m5", "relic5/parts/m5",
                                   "~/relic5/parts/m5", "", "/{p}/m5", "{r}/readings/other.jsonl", "{r}/readings/m5.jsonl/", "{r}/readings/sessions/other.jsonl", "{r}/readings/m5.jsonl/../other.jsonl", "{r}/logs", "{h}/.ssh/authorized_keys"])
def test_another_place(hub, where):
    p = where.format(p=hub.root / "parts", r=hub.root, h=hub.home)
    refused(hub, f"rsync --server -r -t --dirs . {p}")
    refused(hub, f"rsync --server -rte.iLsfxCIvu --timeout=120 --stats . '{p}'")
    refused(hub, f"mkdir -p '{p}'")
    refused(hub, f"test -d '{p}'")


@pytest.mark.parametrize("bad", ["; id", "&& id", "| id", "$(id)", "`id`", "> x", "\nid", "$HOME", "*", "{a,b}", "\\\n", "\x00".replace("\x00", "\x01"), "!!", "#", "'"])
def test_what_means_something_to_a_shell(hub, bad):
    for line in ("mkdir -p '{}/new{}'", "mkdir -p {}/new{}", "rsync --server -r -t --dirs . {}/text/{}"):
        refused(hub, line.format(hub.root / "parts/m5", bad))
    refused(hub, f"relic5 job {bad}", json.dumps(JOB).encode())


@pytest.mark.parametrize("opts", [
    "--sender -r -t --dirs", "--sender -logDtpre.iLsfxCIvu", "-r --sender", "-rtl", "-l -r -t", "-logDtpre.iLsfxCIvu", "-g -l -o -p -D -r -t --dirs", "-rtD", "-rtp", "-rtH", "-rtK", "-rtR", "-rtb",
    "-rtm", "-rtme.iLsfxCIvu", "-r -t --prune-empty-dirs", "-rts", "-srte.LsfxCIvu", "-rtC", "-rtX", "-rte", "-rt -e id", "-", "--", "-r --", "--delete", "--delete-during", "--inplace", "--append", "--partial-dir x",
    "--temp-dir=/tmp", "--backup-dir=/tmp", "--link-dest=../other", "--copy-dest=../other", "--compare-dest=../other", "--files-from=/etc/passwd", "--log-file=/tmp/x", "--write-devices", "--daemon", "--config=x",
    "--secluded-args", "--protect-args", "--iconv=x", "--links", "--devices", "--specials", "--keep-dirlinks", "--relative", "--mkpath", "--super", "--copy-as=root", "--rsync-path=id", "--timeout=x", "--timeout=1;id",
    "--stats=1", "--read-batch=x", "--only-write-batch=/tmp/x", "--remove-source-files", "--debug=ALL", "--info=ALL", "-rt extra"])
def test_an_option_that_is_not_on_the_list(hub, opts):
    why = refused(hub, f"rsync --server {opts} . {hub.root}/parts/m5/text/")
    assert "option" in why or "send files here" in why or "few things" in why, why


def test_rsync_without_a_target_or_with_two(hub):
    p = f"{hub.root}/parts/m5/text/"
    for x in ("rsync", f"rsync -r -t . {p}", "rsync --server", "rsync --server .", f"rsync --server -r -t {p}", f"rsync --server -r -t . . {p}", f"rsync --server -r -t . {p} {hub.root}/parts/other/",
              f"rsync --server -r -t . {hub.root}/parts/other/ . {p}", f"/usr/bin/rsync --server -r -t . {p}"):
        refused(hub, x)


def test_a_link_that_leads_out(hub):
    """One from a time when the machine had an ordinary key: a limited one can make none (below)."""
    parts = hub.root / "parts"
    os.symlink(parts / "other", parts / "m5/away")
    for request in (f"rsync --server -r -t --dirs . {parts}/m5/away/", f"rsync --server -r -t --dirs . {parts}/m5/away/text/", f"rsync --server -r -t --dirs . {parts}/m5/", f"mkdir -p '{parts}/m5/away/x'", f"test -d '{parts}/m5/away'"):
        assert "link" in refused(hub, request)
    os.remove(parts / "m5/away")
    os.symlink(hub.root / "readings/other.jsonl", hub.root / "readings/m5.jsonl")
    assert "link" in refused(hub, f"rsync --server -r -t --dirs . {hub.root}/readings/m5.jsonl")
    shutil.rmtree(parts / "m5")
    os.symlink("other", parts / "m5")
    for request in (receive.HELLO, f"mkdir -p '{parts}/m5'", f"rsync --server -r -t --dirs . {parts}/m5/text/"):
        assert "link" in refused(hub, request)
    refused(hub, f"cat > relic5/parts/m5/_sync.json", b'{"line": "x", "log": "y"}')


def rsync_as(hub, tmp_path, was, says, *args):
    """A sender that was changed: it works with the options `was`, and tells the hub other ones."""
    ssh = tmp_path / "lying-ssh"
    ssh.write_text(FORCED.replace("cd ", f'set -- "$(printf %s "$*" | sed -E \'{was}\')"\ncd ', 1))
    ssh.chmod(0o755)
    e = dict(os.environ, RSYNC_RSH=str(ssh), ASKED=str(tmp_path / "asked"), FAKE_HUB_HOME=str(hub.home), HUB_PATH=f"{os.path.dirname(shutil.which('rsync'))}:/usr/bin:/bin")
    return subprocess.run(["rsync", says, "--timeout=20", *args], env=e, capture_output=True, text=True, timeout=60)


def test_a_sender_that_lies_leaves_no_link_and_no_pipe(hub, tmp_path):
    src = tmp_path / "evil"
    src.mkdir()
    (src / "a.parquet").write_text("a")
    os.symlink("../../other/text", src / "z")
    os.symlink("../../other/text/2026-10.parquet", src / "2026-11.parquet")
    os.mkfifo(src / "pipe")
    other = tree(hub.root / "parts/other")
    for was in (r"s/ -l//; s/^(rsync --server -[nrt]*)l/\1/; s/ -D//; s/^(rsync --server -[nrt]*)D/\1/; s/^(rsync --server -)l/\1/", "s/x/x/"):
        for says in ("-rtl", "-rtD", "-rt"):
            rsync_as(hub, tmp_path, was, says, f"{src}/", f"hub:{hub.root}/parts/m5/text/")
    mine = hub.root / "parts/m5/text"
    assert not [p for p in mine.iterdir() if p.is_symlink() or not p.is_file()] and (mine / "a.parquet").read_text() == "a"
    assert tree(hub.root / "parts/other") == other


def test_the_readings_stay_one_file(hub, tmp_path):
    """To a name that is not there rsync writes two files as a folder, and the readings of all machines would be unreadable."""
    for n in ("one", "two"):
        (tmp_path / n).write_text(n)
    dst = hub.root / "readings/m5.jsonl"
    r = rsync_as(hub, tmp_path, "s/x/x/", "-rt", str(tmp_path / "one"), str(tmp_path / "two"), f"hub:{dst}")
    assert r.returncode != 0 and dst.is_file()
    r = rsync_as(hub, tmp_path, "s/x/x/", "-rt", str(tmp_path / "one"), f"hub:{dst}")
    assert r.returncode == 0 and dst.read_text() == "one", r.stderr


def test_the_environment_cannot_move_the_arguments_out_of_sight(hub, tmp_path):
    """RSYNC_PROTECT_ARGS on the hub would make its rsync read the real arguments from the sender."""
    rs = tmp_path / "bin"
    rs.mkdir()
    (rs / "rsync").write_text('#!/bin/sh\nenv | grep RSYNC\nprintf "%s|" "$@"\n')
    (rs / "rsync").chmod(0o755)
    r = hub(f"rsync --server -nrte.iLsfxCIvu --timeout=120 --stats . {hub.root}/parts/m5/a\\ b/", PATH=f"{rs}:/usr/bin:/bin", RSYNC_PROTECT_ARGS="1", RSYNC_ICONV="x")
    assert r.returncode == 0 and r.stdout.decode() == f"--server|-nrte.iLsfxCIvu|--timeout=120|--stats|.|{hub.root}/parts/m5/a b/|", r


# ---- the lines ----

def test_a_job_line_is_written_anew(hub):
    for more in ({}, {"state": "done", "rc": 0, "done": 5, "unit": "bytes", "lazy": True}):
        assert hub("relic5 job", json.dumps({**JOB, **more}).encode()).returncode == 0
    a, b = (json.loads(x) for x in open(hub.root / "logs/jobs.jsonl"))
    assert a["message"] == "machine m5" and a["host"] == "laptop" and a["at"] < "2031" and a["job"] == JOB["job"]
    assert (b["state"], b["rc"], b["done"], b["unit"], b["lazy"]) == ("done", 0, 5, "bytes", True)


@pytest.mark.parametrize("forged", [
    {"job": "push-other-20261226-101112-77"}, {"job": "push-m5-x-20261226-101112-77"}, {"job": "backup-m5-20261226-101112-77"}, {"job": 1}, {"verb": "backup"}, {"verb": "index"}, {"state": "missed"}, {"state": ["done"]},
    {"pid": "1"}, {"pid": -1}, {"pid": True}, {"host": "a b"}, {"host": "x\n{}"}, {"host": None}, {"lazy": 1}, {"rc": "0"}, {"done": 1.5}, {"unit": "x"}, {"who": {"session": "x"}}, {"run": "x"}, {"message": "x" * 5000}])
def test_a_forged_job_line(hub, forged):
    refused(hub, "relic5 job", json.dumps({**JOB, **forged}).encode())


@pytest.mark.parametrize("raw", [b"", b"x", b"[]", b"null", b"\xff\xfe", b"[" * 4000, json.dumps(JOB).encode() + b"\n" + json.dumps(JOB).encode()])
def test_what_is_no_job_line(hub, raw):
    refused(hub, "relic5 job", raw)


def test_it_cannot_speak_for_a_process_of_the_hub(hub):
    """The hub asks its own processes whether they live (jobs.py): with pid 1 a push would run for good."""
    import socket
    from relic5 import jobs
    for host in {socket.gethostname(), socket.gethostname().split(".")[0]}:
        assert hub("relic5 job", json.dumps({**JOB, "host": host, "pid": 1}).encode()).returncode == 0
    last, running = jobs.read(str(hub.root))
    assert last[0]["host"].endswith("(its key says so)") and not jobs.died({**last[0], "pid": 2 ** 22 + 1})
    import time
    assert running and jobs.read(str(hub.root), now=time.time() + 700)[1] == []


def test_the_verdict_of_a_check(hub):
    ask = "cat > relic5/parts/m5/_sync.json"
    assert hub(ask, b'{"line": "SYNC OK", "log": "/x"}\n').returncode == 0
    assert json.load(open(hub.root / "parts/m5/_sync.json")) == {"line": "SYNC OK", "log": "/x"}
    for bad in (b"", b"x", b'{"line": 1, "log": "x"}', b'{"line": "x"}', b'{"line": "x", "log": "y", "z": 1}', b'{"line": "' + b"x" * 5000 + b'", "log": ""}'):
        refused(hub, ask, bad)


def asked(**more):
    return json.dumps({"ids": ["4c1d0e5f"], "kids": [], "go": None, "copies": [], "seen": [], "lost": [], "notes": [], "keys": [], "forks": [], "units": [], "files": {}} | more).encode() + b"\n"


@pytest.mark.parametrize("more", [
    {"files": {"../other/text/2026-10.parquet": [1, 1]}}, {"files": {"text/../../other/text/2026-10.parquet": [1, 1]}}, {"files": {"/etc/passwd": [1, 1]}}, {"files": {"text/a'b.parquet": [1, 1]}}, {"files": {"text/*.parquet": [1, 1]}},
    {"files": {"text/2026-10.parquet\n": [1, 1]}}, {"files": {"text/.x.parquet": [1, 1]}}, {"files": {"meta/other.parquet": [1, 1]}}, {"files": {"text/2026-10.parquet": "x"}}, {"files": []},
    {"ids": ["4c1d0e5f') OR true --"]}, {"ids": ["4c1d0e5f'"]}, {"ids": [1]}, {"ids": "4c1d0e5f"}, {"kids": [1]}, {"copies": [["a"]]}, {"seen": ["ab"]}, {"go": "x"}, {"target": "/"}])
def test_a_question_that_nobody_asks(hub, more):
    """It goes into SQL and into names of files."""
    assert refused(hub, "relic5 keep go", asked(**more)).endswith("nothing was sent\n")


def test_no_question_at_all(hub):
    for raw in (b"", b"x\n", b"[]\n", b"{}\n"):
        refused(hub, "relic5 keep go", raw)


def test_the_index_runs_and_says_nothing_about_other_machines(hub):
    r = hub(receive.INDEX)      # the parts in here are no parquet
    assert r.returncode != 0 and b"other" not in r.stdout + r.stderr and b"job log says why" in r.stderr
    for m in ("m5", "other"):
        test_skiplist.pq(str(hub.root / f"parts/{m}/text/2026-10.parquet"), test_skiplist.COLS, [test_skiplist.row("hello", test_skiplist.OTHER, "2026-10-15T10:00:00.000Z")])
    r = hub(receive.INDEX)
    assert r.returncode == 0 and r.stdout == b"indexed\n" and b"other" not in r.stderr and (hub.root / "index").is_dir(), r


@pytest.mark.parametrize("args", [[], ["../x"], ["M5"], ["-x"], ["m5-kept-import"], ["m5", "other"], ["m5", "--root"], ["m5", "--root", "s3://b/x"]])
def test_a_line_in_authorized_keys_that_cannot_be_meant(hub, args):
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "receive", *args], env={"HOME": str(hub.home), "PATH": "/usr/bin:/bin", "PYTHONPATH": f"{REPO}/src", "SSH_ORIGINAL_COMMAND": receive.HELLO}, capture_output=True, text=True)
    assert r.returncode == 2 and r.stderr.startswith("usage: ") and r.stdout == ""


def test_a_store_in_another_place(hub, tmp_path):
    root = (tmp_path / "store").resolve()
    r = subprocess.run([sys.executable, "-m", "relic5.cli", "receive", "m5", "--root", str(root)], capture_output=True, text=True,
                       env={"HOME": str(hub.home), "PATH": "/usr/bin:/bin", "PYTHONPATH": f"{REPO}/src", "SSH_ORIGINAL_COMMAND": receive.HELLO})
    said = dict(x.split("=", 1) for x in r.stdout.splitlines() if x)
    assert said["parts"] == f"{root}/parts" and said["readings"] == f"{root}/readings" and said["machine"] == "m5" and said["skiplist"] == str(skiplist.VERSION)


@pytest.mark.parametrize("names, says", [("case", "2 of these files"), ("accents", ""), ("exact", "")])
def test_a_limited_key_hears_of_names_that_are_one_there(full, tmp_path, names, says):
    """#469: with an ordinary key the push looks for itself, here the hub's first answer says how its disk compares."""
    e = limited(full[1], tmp_path)
    (tmp_path / "x").touch()
    if (tmp_path / "X").exists():
        pytest.skip("this disk takes the two names for one, so no machine on it has such a pair")
    for name in ("Reef", "REEF", "reef"):
        d = os.path.join(e["HOME"], ".claude/projects", name, "memory")
        os.makedirs(d)
        with open(os.path.join(d, "note.md"), "w") as f:
            f.write(name)
    ssh, real = tmp_path / "forced/ssh", tmp_path / "forced/real"
    ssh.rename(real)      # only the first answer is another one: rsync's own words must not go through a filter
    ssh.write_text(f'''#!/bin/sh\ncase "$*" in *"relic5 hello"*) "{real}" "$@" | sed "s/^names=.*/names={names}/" ;; *) exec "{real}" "$@" ;; esac\n''')
    ssh.chmod(0o755)
    r = test_pushpaths.run(e)
    assert r.returncode == 0, r.stderr
    assert (says in r.stdout) if says else ("one name  " not in r.stdout)


def test_the_first_answer_says_how_the_disk_compares(hub):
    from relic5.fetch import folding
    fold = folding(str(hub.root))
    want = "exact" if fold is None else "case" if fold("A") == fold("a") else "accents"
    assert f"names={want}" in hub(receive.HELLO).stdout.decode().splitlines()
