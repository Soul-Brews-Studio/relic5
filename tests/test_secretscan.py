"""Secret-shaped text in transcript parts, checked before push (#356). Temp dirs only; no hub is contacted."""
import json, os, random, re, stat, subprocess, sys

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
    monkeypatch.setattr(secretscan, "scan_file", lambda *a: pytest.fail("re-read an unchanged part"))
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
    monkeypatch.setattr(secretscan, "scan_file", lambda *a: calls.append(a) or real(*a))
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


# ---- the open month: a new file after every import, mostly with the same texts (#522) ----

LONG = "see /srv/app/src/module/handlers/request"      # the prefilter lets it through, the rules do not flag it


@pytest.fixture
def month(tmp_path, monkeypatch):
    """(write the open month anew, scan it, the texts that the rules were asked about since the last look)."""
    src, asked, real = tmp_path / "extract", [], secretscan.key_shaped
    monkeypatch.setattr(secretscan, "key_shaped", lambda t: asked.append(t) or real(t))
    monkeypatch.setattr(secretscan.inspect, "getsource", lambda f: "the same rules")
    clock = iter(range(1, 1000))

    def write(texts):
        p = str(src / "text/2026-10.parquet")
        part(p, texts)
        t = next(clock)
        os.utime(p, (t, t))

    def scan():
        asked.clear()
        res = secretscan.scan(str(src), ["text"])
        return res, list(asked)
    return write, scan, src


def marks(src):
    return src / ".secrets-clean/text-2026-10.parquet"


def test_only_new_texts_of_the_open_month_are_tested_and_a_key_in_one_is_found(month):
    write, scan, _ = month
    old = [f"{LONG}/{i}" for i in range(50)]
    write(old)
    assert len(scan()[1]) == 50
    write([f"{LONG}/new", *old, "key " + TOKEN])
    res, asked = scan()
    assert res["flagged_parts"] == [{"part": "text/2026-10.parquet", "rows": 1, "of": 52, "rules": {"github-token": 1}}]
    assert sorted(asked) == sorted([f"{LONG}/new", "key " + TOKEN])


def test_a_key_in_an_old_row_that_changed_is_found(month):
    """Same place, same msgkey (part() numbers them), same count, and even the same length."""
    write, scan, _ = month
    old = [LONG + "x" * 60, LONG, "short"]
    write(old)
    assert scan()[0]["flagged_rows"] == 0
    changed = (LONG + " " + TOKEN).ljust(len(old[0]))
    assert len(changed) == len(old[0])
    write([changed, *old[1:]])
    res, asked = scan()
    assert res["rules"] == {"github-token": 1} and asked == [changed]


def test_a_flagged_text_is_counted_every_time_and_leaves_no_mark(month):
    write, scan, src = month
    write([TOKEN, TOKEN, LONG])
    assert scan()[0]["flagged_rows"] == 2
    assert len(marks(src).read_bytes()) == secretscan.MARK      # one, of LONG
    write([TOKEN, TOKEN, LONG, "more"])
    res, asked = scan()
    assert res["flagged_rows"] == 2 and asked == [TOKEN, TOKEN]


def test_other_rules_test_everything(month, monkeypatch):
    write, scan, src = month
    old = [LONG, LONG + "/hello"]
    write(old)
    scan()
    saved = marks(src).read_bytes()
    for name, value in (("KEY_SHAPED", [*config.KEY_SHAPED, ("new-rule", re.compile("hello"))]), ("_RUN", re.compile("[a-z]{24,}"))):
        with monkeypatch.context() as m:
            m.setattr(config, name, value)
            marks(src).write_bytes(saved)
            write(old)
            res, asked = scan()
            assert asked == old, name
            assert name != "KEY_SHAPED" or res["rules"] == {"new-rule": 1}
    for how in (lambda f: "judged in another way", lambda f: (_ for _ in ()).throw(OSError())):
        with monkeypatch.context() as m:
            m.setattr(secretscan.inspect, "getsource", how)
            marks(src).write_bytes(saved)
            write(old)
            assert scan()[1] == old


def test_marks_that_are_lost_cut_off_or_damaged_test_everything_they_do_not_name(month):
    write, scan, src = month
    old = [f"{LONG}/{i}" for i in range(9)]
    write(old)
    scan()
    good = marks(src).read_bytes()
    for bad, tested in ((None, 9), (b"", 9), (b"x" + good, 9), (bytes(b ^ 1 for b in good), 9), (good[:-1], 1), (os.urandom(4096), 9), (b'{"not": "marks"}', 9)):
        marks(src).unlink()
        if bad is not None:
            marks(src).write_bytes(bad)
        write([*old, TOKEN])
        res, asked = scan()
        assert res["flagged_rows"] == 1 and len(asked) == tested + 1
        assert len(marks(src).read_bytes()) == len(good)          # and they are whole again
    marks(src).unlink()
    marks(src).mkdir()             # it can be neither read nor written
    write([*old, TOKEN])
    res, asked = scan()
    assert res["ok"] and res["flagged_rows"] == 1 and len(asked) == 10


def test_an_older_file_and_one_with_fewer_rows_are_judged_by_what_is_in_them(month):
    write, scan, src = month
    first = [f"{LONG}/{i}" for i in range(9)]
    write([*first, TOKEN])
    scan()
    write(first[:3])
    assert scan()[0]["flagged_rows"] == 0 and len(marks(src).read_bytes()) == 3 * secretscan.MARK     # what is gone is forgotten
    write([*first, TOKEN])                                              # the older one is back
    os.utime(src / "text/2026-10.parquet", (0, 0))
    res, asked = scan()
    assert res["flagged_rows"] == 1 and sorted(asked) == sorted([*first[3:], TOKEN])


@pytest.mark.parametrize("broken", [b"", b"[1, 2]", b"not json", b"\xff\xfe", b"entry"])
def test_a_broken_result_cache_reads_every_part_again(month, broken):
    write, scan, src = month
    write([TOKEN])
    assert scan()[0]["flagged_rows"] == 1
    p, cache = src / ".secrets-cache.json", json.loads((src / ".secrets-cache.json").read_text())
    if broken == b"entry":           # right file, but not what a scan writes
        k = next(k for k in cache if k != "__rules__")
        for wrong in (7, [], cache[k][:2], [*cache[k][:2], {"rows": 1}], [*cache[k][:2], {"rows": 1, "flagged": "0", "rules": {}}], [cache[k][0], cache[k][1] + 1, {"rows": 1, "flagged": 0, "rules": {}}]):
            p.write_text(json.dumps({**cache, k: wrong}))
            assert scan()[0]["flagged_rows"] == 1
        return
    p.write_bytes(broken)
    assert scan()[0]["flagged_rows"] == 1


def test_a_part_that_cannot_be_read_is_no_clean_one_and_keeps_the_old_marks(month):
    write, scan, src = month
    write([LONG])
    scan()
    good = marks(src).read_bytes()
    (src / "text/2026-10.parquet").write_bytes(b"PAR1 half a file")
    with pytest.raises(Exception):
        scan()
    assert marks(src).read_bytes() == good


def test_the_caches_hold_no_text_and_are_for_this_account_only(month):
    write, scan, src = month
    write([LONG, "key " + TOKEN])
    scan()
    files = [src / ".secrets-cache.json", *(src / ".secrets-clean").iterdir()]
    assert len(files) == 2 and all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in files)
    assert stat.S_IMODE((src / ".secrets-clean").stat().st_mode) == 0o700
    assert not any(w in f.read_bytes() for f in files for w in (TOKEN.encode(), TOKEN[4:12].encode(), b"handlers"))
    os.remove(src / "text/2026-10.parquet")
    scan()
    assert not list((src / ".secrets-clean").iterdir())       # a part that is gone takes its marks along


def test_the_result_is_that_of_a_full_read_on_random_months(month):
    write, scan, src = month
    rnd = random.Random(522)
    word = lambda n: "".join(rnd.choices("abcXYZ019/+", k=n))
    make = [lambda: None, lambda: "", lambda: f"fine {rnd.random()}", lambda: f"{LONG}/{rnd.randrange(30)}", lambda: word(rnd.randrange(20, 60)),
            lambda: "ghp_" + word(36).replace("/", "a").replace("+", "b"), lambda: f"token: {word(20)}", lambda: "ไทย " + word(30)]
    rows, reused = [], 0
    for _ in range(40):
        rows = [make[rnd.randrange(len(make))]() if rnd.random() < .1 else r for r in rows if rnd.random() > .05] + [rnd.choice(make)() for _ in range(rnd.randrange(40))]
        rnd.shuffle(rows)
        write(rows)
        res, asked = scan()
        full = secretscan.scan_file(str(src / "text/2026-10.parquet"))
        assert (res["flagged_rows"], res["rules"]) == (full["flagged"], full["rules"])
        reused += len(asked) < len([t for t in rows if t])
    assert reused > 30
