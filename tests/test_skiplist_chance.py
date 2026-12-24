"""Who is a fork of a listed session, and who only got the same short answer of a tool in the same millisecond (#421). And a listed id that
only a note names. Same made-up world as in test_skiplist.py."""
import glob, hashlib, json, os, shutil

import duckdb
import pytest

from test_skiplist import (CHILD, COLS, GRANDCHILD, MAIN, OTHER, WORD, everything, listed, parts, pq, push, row, scanned_as_cut, table, texts, world)  # noqa: F401
from test_skiplist_gaps import nothing_of_it

D = "2026-10-15T"
T1, T2 = D + "10:00:33.123Z", D + "10:03:07.456Z"       # MAIN was at work, and so was OTHER, since 10:00:30
SHORT = "(Bash completed with no output)"
ALONE, SENT = row("it began alone", OTHER, D + "09:30:00.000Z"), {**row("sent once more", OTHER, D + "10:00:45.000Z"), "type": "api-request-blob"}


def answer(sid, ts, text=SHORT):
    return {**row(text, sid, ts), "type": "user", "kind": "result"}


def own(src, scan, *both, cut=(), said=()):
    """OTHER with rows that repeat something of its own, and `both` in relic-scan's month. The parts of today have no answers of tools; `cut`: these are there.
    `said`: what only the parts have."""
    call = [{**row("ls", OTHER, D + f"10:00:{s}.000Z"), "kind": "call", "name": "Bash", "call_id": "c1"} for s in (41, 46)]
    parts(src, more=[ALONE, SENT])
    tools = [row(f"{WORD} result", MAIN, D + "10:00:20.000Z"), row("a result", OTHER, D + "10:00:50.000Z"), *call]
    pq(f"{src}/tools/2026-10.parquet", COLS, tools)
    pq(f"{src}/text/2026-09.parquet", COLS, [row("september", "e9e9e9e9-1", "2026-09-10T10:00:00.000Z")])      # so OTHER begins in October
    scanned_as_cut(src, scan, *call, SENT, *both)
    table(scan)
    parts(src, more=[ALONE, SENT, *said])
    pq(f"{src}/tools/2026-10.parquet", COLS, [*tools, *cut])       # after the month, which would have them twice, once without their kind


def all_of_other(hub, *more):
    """Every row of OTHER is on the hub, and its title."""
    d = hub / "relic5/parts/m5"
    here = [t for s in ("text", "thinking", "tools") for t, in duckdb.sql(f"SELECT text FROM '{d}/{s}/2026-10.parquet' WHERE sid = '{OTHER}'").fetchall()]
    title, = duckdb.sql(f"SELECT title FROM '{d}/meta/sessions.parquet' WHERE sid = '{OTHER}'").fetchall()[0]
    return sorted(here) == sorted(["it began alone", "a result", "a thought", "hello", "ls", "ls", "sent once more", *more]) and title == "t"


def named(r):
    return f"session {OTHER[:8]} has messages of a listed one" in r.stderr


@pytest.mark.parametrize("cut", [False, True], ids=["in relic-scan's month", "in the parts too"])
def test_the_same_short_answers_at_the_same_moments_make_no_fork(world, cut):
    """As on the first machine with a list: two moments, and nothing else in common. It lost its title, its requests and the calls that it sent again."""
    e, src, scan, hub = world
    both = [answer(s, t, x) for s in (MAIN, OTHER) for t, x in ((T1, SHORT), (T2, "Tool loaded."))]
    own(src, scan, *both, cut=both if cut else ())
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=1 " in r.stdout and not named(r) and "session 0f0f0f0f has messages" in r.stderr, r.stdout + r.stderr
    assert nothing_of_it(hub) == [] and all_of_other(hub, *([SHORT, "Tool loaded."] if cut else []))


@pytest.mark.parametrize("more", [
    [answer(s, T2, "x" * 201) for s in (MAIN, OTHER)],                                        # nobody gets that by chance
    [row("go on", s, T2) for s in (MAIN, OTHER)],                                             # somebody's words
    [{**row("make", s, T2), "kind": "call", "name": "Bash"} for s in (MAIN, OTHER)],          # a call
    # relic-scan has it in other words by now; but its moments are the listed one's, all but one, up to the last that both have
    [r for t in ("09:57:00.000Z", "09:58:00.000Z", "09:59:00.000Z") for r in (row(f"{WORD} as it was at {t}", MAIN, D + t), row(f"in other words, {t}", OTHER, D + t))],
    [row("something else", MAIN, T2), row(f"This session is being continued from a previous conversation. For details, read the full transcript at: /x/{MAIN}.jsonl", OTHER, T2)],     # the summary of a compacted one
    [{**answer(OTHER, T2, "short"), "sources": [f"t@x:/home/x/.claude/projects/-p/{CHILD}.jsonl:3"]}],     # it stands in the file of a session that stays
], ids=["a long answer", "a prompt", "a call", "their moments", "the summary", "their file"])
def test_whoever_has_more_than_that_is_still_a_fork(world, more):
    e, src, scan, hub = world
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1), *more)
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=2 " in r.stdout and named(r), r.stdout + r.stderr
    assert nothing_of_it(hub) == [] and "sent once more" not in texts(hub / "relic5/parts/m5/text/2026-10.parquet")


def remembered(known, *copies, own=()):
    """What an earlier push wrote down about OTHER: moments at which it has something of the listed one."""
    was = json.load(open(known))
    held = was["held"][MAIN[:8]]
    held["copies"] += [[OTHER, t] for t in copies]
    held["own"] += [[r["ts"], hashlib.md5(r["text"].encode()).hexdigest()[:16]] for r in own]
    held["forks"].append(OTHER)
    json.dump(was, open(known, "w"))


def test_the_parts_can_know_more_than_the_months(world):
    """relic-scan has only the answers in common. A prompt that both have is in the parts alone: it was no chance, and all that was held of it stays."""
    e, src, scan, hub = world
    ts = D + "10:02:30.000Z"
    then = [row(f"{WORD} at another moment", MAIN, ts), row("in other words by now", OTHER, ts)]
    both = [row(f"{WORD} in the parts alone", s, T2) for s in (MAIN, OTHER)]
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1), *then, cut=[answer(MAIN, T1), answer(OTHER, T1)], said=[*then, *both])
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=2 " in r.stdout and named(r), r.stdout + r.stderr
    text, tools = (hub / f"relic5/parts/m5/{s}/2026-10.parquet" for s in ("text", "tools"))
    assert nothing_of_it(hub) == [] and texts(text) == ["hello", "it began alone", "nobody knows whose", "the fork went on alone"] and texts(tools) == ["a result", "ls"]


def test_what_an_earlier_push_held_stays_when_the_parts_know_more(world):
    """Also a call of the listed one that nobody would know as such today: its first copy is the fork's."""
    e, src, scan, hub = world
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1))
    known = listed(e) + ".known"
    assert push(e).returncode == 0 and all_of_other(hub)
    remembered(known, T1, D + "10:00:41.000Z~call")
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1), said=[row(f"{WORD} in the parts alone", s, T2) for s in (MAIN, OTHER)])
    r = push(e)
    assert r.returncode == 0 and " forks=2 " in r.stdout and texts(hub / "relic5/parts/m5/tools/2026-10.parquet") == ["a result"], r.stdout + r.stderr


def test_what_only_an_earlier_push_has_seen_is_no_chance(world):
    e, src, scan, hub = world
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1))
    known = listed(e) + ".known"
    assert push(e).returncode == 0
    remembered(known, T1, D + "09:45:00.000Z")          # of that moment nothing is here any more
    r = push(e)
    assert r.returncode == 0 and " forks=2 " in r.stdout and named(r) and nothing_of_it(hub) == [], r.stdout + r.stderr


@pytest.mark.parametrize("more", [
    [],
    [row("of its own, at that very moment", OTHER, T1)],                                      # that push has written it down as the listed one's words
    [row(f"{WORD} at the same time", MAIN, T2), row("something else", OTHER, T2)],            # and this as a copy in other words
], ids=["an answer", "with a line of its own", "and both wrote at another moment"])
def test_who_was_held_for_a_fork_by_an_earlier_push_is_let_go(world, more):
    e, src, scan, hub = world
    own(src, scan, answer(MAIN, T1), answer(OTHER, T1), *more)
    known = listed(e) + ".known"
    assert push(e).returncode == 0
    its = [r for r in more if r["sid"] == OTHER]
    remembered(known, T1, D + "10:00:46.000Z~call", *(r["ts"] for r in its), own=its)      # as a push before #421 wrote it down
    r = push(e)
    assert r.returncode == 0 and " forks=1 " in r.stdout and not named(r) and nothing_of_it(hub) == [] and all_of_other(hub), r.stdout + r.stderr
    assert OTHER not in open(known).read()


# ---- an id that only a note names ----

def before_it_came(src, scan):
    """No row of the listed session, of one under it or of its fork's copy, no line in the table, no reading of its time."""
    for p in [*glob.glob(f"{src}/*/*.parquet"), *glob.glob(f"{scan}/*.parquet"), f"{scan}/meta/sessions.parquet"]:
        cols = [r[0] for r in duckdb.sql(f"DESCRIBE SELECT * FROM '{p}'").fetchall()]
        its = [f"coalesce(sid, '') IN ('{MAIN}', '{CHILD}', '{GRANDCHILD}', 'a9c4830000000001', 'a1b2c3d4e5f6a7b8c')"] * ("sid" in cols) + [f"contains(coalesce(text, ''), '{WORD}')"] * ("text" in cols)
        duckdb.sql(f"COPY (SELECT * FROM '{p}' WHERE NOT ({' OR '.join(its)})) TO '{p}.new' (FORMAT parquet)")
        os.replace(p + ".new", p)
    for p in glob.glob(f"{src}/report/*.jsonl"):
        lines = [x for x in open(p) if WORD not in x]
        open(p, "w").writelines(lines)


@pytest.mark.parametrize("first", [["-n"], []], ids=["a dry run before", "a push before"])
def test_a_session_that_comes_with_the_very_run_that_pushes(world, tmp_path, first):
    """`relic5 import` scans, cuts and pushes without a look in between. No dry run has seen the transcript, only a note named it."""
    e, src, scan, hub = world
    shutil.copytree(src, tmp_path / "later-src")
    shutil.copytree(scan, tmp_path / "later-scan")
    before_it_came(src, scan)
    (hub / "relic5/readings/sessions").mkdir(parents=True)       # any hub has it; a dry run makes no folder, and GNU rsync asks for one
    listed(e)
    r = push(e, *first)
    assert r.returncode == 0 and "ids=1 unmatched=1 sessions=0 forks=0 " in r.stdout and nothing_of_it(hub) == [], r.stdout + r.stderr
    assert f"only notes here name {MAIN[:8]}" in r.stderr and "typing error" not in r.stderr
    for name, there in (("later-src", src), ("later-scan", scan)):       # relic-scan reads it, relic-extract cuts it
        shutil.copytree(tmp_path / name, there, dirs_exist_ok=True)
    r = push(e)
    assert r.returncode == 0 and "ids=1 unmatched=0 sessions=5 forks=1 text=6 thinking=1 tools=1 " in r.stdout, r.stdout + r.stderr
    assert nothing_of_it(hub) == [] and "only notes" not in r.stderr
    assert not any(s in t for s in (CHILD, GRANDCHILD) for p, t in everything(hub).items() if "/parts/" in p)
    assert "hello" in texts(hub / "relic5/parts/m5/text/2026-10.parquet")
