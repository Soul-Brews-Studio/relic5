"""What was held back once stays held back, also when the thing that said why is gone: Claude Code deletes a transcript after 30 days,
Codex archives one, and an older relic-scan forgets with them. And what else a second independent check of the skip list found.
Same made-up world as in test_skiplist.py."""
import calendar, json, os, re, shutil, subprocess, time

import duckdb
import pytest

from relic5 import skiplist
from test_skiplist import CHILD, COLS, FORK, GRANDCHILD, MAIN, OTHER, WORD, everything, listed, parts, pq, push, reading, row, scanned, scanned_as_cut, texts, world  # noqa: F401
from test_skiplist_gaps import CODEX, D, forked, message, nobody, nothing_of_it, of, page, refused, rollout, session, sessions

STREAMS = ("text", "thinking", "tools")


def known(e):
    return os.path.join(e["HOME"], ".config/relic5/skip-sessions.known")


def anew(hub):
    """An empty hub: whatever is there after a push came with that one."""
    shutil.rmtree(hub / "relic5", ignore_errors=True)


def home_of(e, hub):
    return type(hub)(e["HOME"])


@pytest.mark.parametrize("remembered", [True, False])
@pytest.mark.parametrize("kept", ["of both", "of the fork"])
def test_a_fork_after_the_listed_transcript_is_deleted(world, kept, remembered):
    """The table has no line of the listed session any more, and maybe no part has a row with its id. relic-scan's months know."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    if kept == "of the fork":
        pq(f"{src}/text/2026-10.parquet", COLS, [*(message(i, FORK) for i in range(9)), row("hello", OTHER, D + "10:00:30.000Z")])
    september = [{**row(f"{WORD} in september", s, "2026-09-20T10:00:00.000Z"), "msgkey": "m-s"} for s in (MAIN, FORK)]
    pq(f"{src}/text/2026-09.parquet", COLS, september[1:])
    scanned(scan, september, "2026-09")
    listed(e)
    if remembered:
        assert push(e).returncode == 0 and nothing_of_it(hub) == []
    sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    if not remembered:                                   # no push with the list has seen this fork, and maybe no scan the end of the transcript
        refused(push(e), f"List them too: {FORK};")
    r = push(dict(e, RELIC5_SKIP_LOST="" if remembered else FORK))
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert "unmatched=0 sessions=1 forks=1 " in r.stdout and "session 0f0f0f0f has messages of a listed one" in r.stderr and "typing error" not in r.stderr


def began_anew(src, scan, *forks):
    """The transcript is deleted, then relic-scan's whole store is made again, and the parts are cut from that: only the forks have the messages."""
    alone = [row(f"{s[:4]} went on alone", s, D + "12:00:00.000Z") for s in forks]
    rows = [message(i, s) for s in forks for i in range(9)] + alone + [row("hello", OTHER, D + "10:00:30.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    sessions(scan, *(session(s, title=f"{WORD} title (Branch)") for s in forks), session(OTHER))


@pytest.mark.parametrize("both", ["one after the other", "at once"])
def test_an_index_that_began_anew_knows_less(world, both):
    """Nothing in it says whose the fork's messages are. The last push has written down what the two have of each other."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    if both == "one after the other":
        listed(e)
        assert push(e).returncode == 0
    listed(e, f"{MAIN}\n{FORK}\n")                       # for a while the fork is listed as well
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    began_anew(src, scan, FORK)
    for ids in (f"{MAIN}\n{FORK}\n", f"{MAIN}\n"):
        listed(e, ids)
        r = push(e)
        assert r.returncode == 0 and nothing_of_it(hub) == [] and f" forks={int(FORK not in ids)} " in r.stdout, r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "hello"]


@pytest.mark.parametrize("way_out", ["the word", "the list"])
@pytest.mark.parametrize("left", ["nothing", "its subagent's file", "a message in other words"])
def test_a_fork_made_since_the_last_push_of_a_session_that_is_gone(world, left, way_out):
    """No push has seen the fork, and the index has nothing of the one that it was made of, or no more than what a subagent wrote for it. The last
    push has marked its messages, whoever has them later. But it went on after that push, before it was forked: what those are, nobody can say."""
    e, src, scan, hub = world
    rows = [message(i, MAIN) for i in range(9)] + [row("hello", OTHER, D + "10:00:30.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned_as_cut(src, scan)
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    began_anew(src, scan, FORK)
    alone = [row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")]
    if left == "its subagent's file":
        scanned(scan, [*(message(i, FORK) for i in range(9)), *alone, row(f"{WORD} sub", MAIN, D + "10:03:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-a1.jsonl")])
    if left == "a message in other words":               # the new relic-scan writes some of them in another way, or without a word
        scanned(scan, [*(message(i, FORK) for i in range(8)), {**message(8, FORK), "text": None}, *alone])
    why = f"a transcript of a listed session is gone, or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};"
    for _ in range(2):
        refused(push(e), why)
    if way_out == "the list":
        listed(e, f"4c1d0e5f\n{FORK}\n")
        for args in (["-n"], []):
            r = push(e, *args)
            assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
            listed(e)                                    # it comes off the list again, and nobody has said anything about what it has
            refused(push(e), why)
            listed(e, f"4c1d0e5f\n{FORK}\n")
        assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"]
        return
    assert push(dict(e, RELIC5_SKIP_LOST=FORK), "-n").returncode == 0           # a look at what would go is no answer
    refused(push(dict(e, RELIC5_SKIP_LOST="2026-10 1f1f1f1f 0f0f0f")), why)      # nor is a word about something else, or too little of one
    for word in ("0F0F0F0F", ""):                                               # once is enough
        r = push(dict(e, RELIC5_SKIP_LOST=word))
        assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 text=9 " in r.stdout and "session 0f0f0f0f has messages of a listed one" in r.stderr, r.stdout + r.stderr
        assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "hello"]


@pytest.mark.parametrize("parts_are", ["cut again", "older"])
@pytest.mark.parametrize("folder", ["its own", "the project's"])
def test_an_index_that_has_only_what_a_subagent_wrote(world, folder, parts_are):
    """The transcript is deleted, and that of its subagent is not; the index is a new one. What a subagent wrote has the id of its session. That does
    not say that the index has read the session itself, and so nothing says whose the messages in the fork are."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    at = "/home/x/.claude/projects/-p/" + (f"{MAIN}/subagents/agent-a9c4830000000001.jsonl" if folder == "its own" else "agent-a9c48301.jsonl")       # an older Claude Code
    left = [*(message(i, FORK) for i in range(9)), row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z"), row(f"{WORD} sub", MAIN, D + "10:03:00.000Z", at)]
    scanned(scan, left)
    if parts_are == "cut again":
        pq(f"{src}/text/2026-10.parquet", COLS, left)
    sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session("a9c4830000000001", parent_sid=MAIN), session(OTHER))
    listed(e)
    for _ in range(2):
        refused(push(e), "has no row of 1 sessions that stay here, or only what a subagent wrote, though the parts have some")
    listed(e, f"{MAIN}\n{FORK}\n")                       # as the page says
    r = push(dict(e, RELIC5_SKIP_LOST="2026-10"))
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr


@pytest.mark.parametrize("because", ["of the month before", "it is there", "an earlier push knew it", "its rows are in a file called agent", "its row names no file"])
def test_a_month_in_which_only_a_subagent_wrote(world, because):
    """The index has read the session itself, and there is nothing to ask: its own messages are of the month before; or its transcript is there, and has none;
    or an earlier push has marked them; or it has a subagent's file for itself, in the project's folder; or nobody can say which file it has."""
    e, src, scan, hub = world
    nobody(e, src)
    sub = f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-a9c4830000000001.jsonl"
    rest = [row(f"{WORD} sub", MAIN, D + "10:03:00.000Z", sub), row("hello", OTHER, D + "10:00:30.000Z")]
    listed(e)
    if because == "an earlier push knew it":
        pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} its own", MAIN, D + "10:00:00.000Z"), *rest])
        scanned_as_cut(src, scan)
        assert push(e).returncode == 0
    if because == "of the month before":
        pq(f"{src}/text/2026-09.parquet", COLS, [row(f"{WORD} its own", MAIN, "2026-09-30T10:00:00.000Z"), row("september", OTHER, "2026-09-10T10:00:00.000Z")])
    if because == "its rows are in a file called agent":
        listed(e, "agent-a9c4830000000001\n")
        rest[0] = row(f"{WORD} sub", "a9c4830000000001", D + "10:03:00.000Z", "/home/x/.claude/projects/-p/agent-a9c4830000000001.jsonl")
    if because == "its row names no file":
        rest.append({**row(f"{WORD} its own", MAIN, D + "10:00:00.000Z"), "src_path": None})
    pq(f"{src}/text/2026-10.parquet", COLS, rest)
    scanned_as_cut(src, scan)
    sessions(scan, *([session(MAIN)] if because == "it is there" else []), *([session("a9c4830000000001", parent_sid=MAIN)] if "called" not in because else []), session(OTHER))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr


RESUMED = "0b0b0b0b-1111-4222-8333-444455556666"
HOME = "/home/x/.claude/projects/-p"
FIRST, ELSEWHERE, MOVED = f"{HOME}/{MAIN}.jsonl", f"/home/x/.claude-old/projects/-p/{MAIN}.jsonl", f"/home/x/.claude/projects/-new/{MAIN}.jsonl"


@pytest.mark.parametrize("left,remembered", [
    ("nothing", True), ("an older copy", True), ("an older copy, and what its subagent wrote since", True), ("an older copy, and what its subagent wrote since", False),
    ("an older copy, and one that was resumed from it", True), ("a copy as long as the last scan", True), ("a copy as long as the last scan", False), ("a copy that is newer than the last scan", True),
    ("the first one, and not a copy that nobody has read", True), ("the first one, which stayed behind", False), ("it was emptied", True),
    ("a copy as in its own home", True), ("a copy that is newer, in its own home", True), ("a copy as of one that lay in no home", True)])
def test_a_copy_does_not_say_what_the_first_one_had(world, left, remembered):
    """The session went on after the last scan, was forked, and its transcript was deleted. Whatever else is left of it: what it wrote last
    stands in the fork alone, and looks like the fork's own."""
    e, src, scan, hub = world
    nobody(e, src)
    listed(e)
    hello, own = row("hello", OTHER, D + "10:00:30.000Z"), row("0f0f went on alone", FORK, D + "12:00:00.000Z")
    copy = {"an older": 3, "a copy as": 5, "a copy that": 7, "the first one, and": 5, "the first one, which": 5}
    copied = next((n for k, n in copy.items() if left.startswith(k)), 0)
    first, elsewhere = (f"/home/x/.other/{MAIN}.jsonl", f"/mnt/{MAIN}.jsonl") if "no home" in left else (FIRST, MOVED if "own home" in left else ELSEWHERE)
    known = max(5, copied)                               # how many of its nine messages relic-scan has read
    stands = lambda i: [first] * (i < 5) + [elsewhere] * (i < copied and "nobody" not in left)      # noqa: E731
    theirs = [{**message(i, MAIN), "sources": [f"t@x:{p}:{i + 1}" for p in stands(i)]} for i in range(known)]
    for step in ("before", "after") if remembered else ("after",):
        n = 5 if step == "before" else known
        fork = [] if step == "before" else [*(message(i, FORK) for i in range(9)), own]
        scanned(scan, [*theirs[:n], *fork, hello])
        pq(f"{src}/text/2026-10.parquet", COLS, [*({k: v for k, v in r.items() if k != "sources"} for r in theirs[:n]), *fork[n:], hello])
        still = [(first, MAIN, 0 if left == "it was emptied" and step == "after" else 5)] if step == "before" or left.startswith("the first") or "emptied" in left else []
        there = [(elsewhere, MAIN, copied)] if copied and not (step == "after" and left.startswith("the first")) else []
        there += [(f"{HOME}/{MAIN}/subagents/agent-a9c4830000000001.jsonl", MAIN, 99)] * ("subagent" in left) + [(f"{HOME}/{RESUMED}.jsonl", MAIN, 99)] * ("resumed" in left)
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": p, "engine": "claude", "file_sid": s, "lines": n} for p, s, n in still + there])
        sessions(scan, session(MAIN, copies=len(still + there)), *([session(FORK, title=f"{WORD} title (Branch)")] if fork else []), session(OTHER))
        if step == "before":
            assert push(e).returncode == 0
    for _ in range(2):
        listed(e)                                        # also when the fork was listed for a while: nobody has said anything about what it has
        refused(push(e), f"List them too: {FORK};")
        assert nothing_of_it(hub) == [] and FORK not in str(everything(hub))
        listed(e, f"{MAIN}\n{FORK}\n")
        assert push(e).returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"]


@pytest.mark.parametrize("written_out", [9, 1, 2, 3])
def test_a_transcript_that_is_moved_again_and_again(world, written_out):
    """relic-scan goes on naming the first place, and a push has seen each: none of them was there beside another. Also when somebody writes the whole
    id into the list one day."""
    e, src, scan, hub = world
    nobody(e, src)
    for n, at in enumerate((FIRST, MOVED, MOVED, f"/home/x/.claude/projects/-newer/{MAIN}.jsonl", FIRST)):
        theirs = [{**message(i, MAIN), "src_path": FIRST, "src_line": i + 1} for i in range(9)]
        fork = [message(i, f"0f0f0f0{n}-1111-4222-8333-444455556666") for i in range(9)] + [row("0f0f went on alone", f"0f0f0f0{n}-1111-4222-8333-444455556666", D + "12:00:00.000Z")]
        scanned(scan, [*theirs, *fork, row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{src}/text/2026-10.parquet", COLS, [*theirs, fork[-1], row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": at, "engine": "claude", "file_sid": MAIN, "lines": 9}])
        sessions(scan, session(MAIN), session(OTHER))
        listed(e, MAIN if n >= written_out else MAIN[:8])
        r = push(e, *["-n"] * (n == 1))
        assert r.returncode == 0 and f" forks={n + 1} " in r.stdout, r.stderr      # each time there is one more


@pytest.mark.parametrize("first", [MAIN, OTHER])
def test_what_a_push_saw_holds_for_every_list(world, first):
    """A push saw the transcript, and it is gone. Then another id comes on the list, and the session is one under that: the copy that is left says no more."""
    e, src, scan, hub = world
    nobody(e, src)
    for n, ids in enumerate((first, CHILD)):
        theirs = [{**message(i, MAIN), "src_path": (FIRST, ELSEWHERE)[n], "src_line": i + 1} for i in range(5)]
        fork = [*(message(i, FORK) for i in range(9)), row("0f0f went on alone", FORK, D + "12:00:00.000Z")] * n
        scanned(scan, [*theirs, *fork, row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{src}/text/2026-10.parquet", COLS, [*theirs, *fork[5:], row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": (FIRST, ELSEWHERE)[n], "engine": "claude", "file_sid": MAIN, "lines": 5}])
        sessions(scan, session(MAIN, parent_sid=CHILD, tier="subagent"), session(OTHER))
        listed(e, ids)
        r = push(e)
        if n and first == MAIN:
            refused(r, f"List them too: {FORK};")
        else:                                            # (nobody ever saw the first one, or a push had no reason to look at it)
            assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("where", ["there", "moved", "called otherwise", "of another agent, and called after another id"])
def test_a_transcript_that_was_read_to_its_end(world, where):
    """Then every message of it is marked, whoever has it, and a new fork is no question. relic-scan goes on naming the old place of one that was moved."""
    e, src, scan, hub = world
    nobody(e, src)
    at = {"called otherwise": f"{HOME}/letters.jsonl", "of another agent, and called after another id": f"/home/x/.other/{RESUMED}.jsonl"}.get(where, FIRST)
    engine = "other" if "agent" in where else "claude"
    theirs = [{**message(i, MAIN), "engine": engine, "src_path": at, "src_line": i + 1} for i in range(9)]
    rows = [*theirs, *(message(i, FORK) for i in range(9)), row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")]
    scanned(scan, rows)
    pq(f"{src}/text/2026-10.parquet", COLS, [*theirs, *rows[18:]])
    pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": MOVED if where == "moved" else at, "engine": engine, "file_sid": MAIN, "lines": 9}])
    sessions(scan, session(MAIN), session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    listed(e)
    for then in ("", "an index without that table", "the transcript is gone"):      # what a push knew once needs no second look
        if then.startswith("an index"):
            os.remove(f"{scan}/meta/files.parquet")
        if then.startswith("the transcript"):
            sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
        r = push(e)
        assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 text=9 " in r.stdout, r.stderr
        assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "hello"]


def test_only_its_own_transcript_counts(world):
    """What its subagents wrote is cleaned away, and the file of a session that an older Claude Code resumed from it: it is still there itself."""
    e, src, scan, hub = world
    nobody(e, src)
    listed(e)
    others = [f"{HOME}/{MAIN}/subagents/workflows/wf_1/journal.jsonl", f"{HOME}/{MAIN}/subagents/agent-a9c4830000000001.jsonl", f"{HOME}/agent-a9c4830000000002.jsonl", f"{HOME}/{RESUMED}.jsonl"]
    theirs = [{**message(i, MAIN), "sources": [f"t@x:{p}:{i + 1}" for p in (FIRST, *others)]} for i in range(9)]
    for n, there in enumerate(([FIRST, *others], [FIRST])):
        fork = [*(message(i, FORK) for i in range(9)), row("0f0f went on alone", FORK, D + "12:00:00.000Z")] * n
        scanned(scan, [*theirs, *fork, row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{src}/text/2026-10.parquet", COLS, [*({k: v for k, v in r.items() if k != "sources"} for r in theirs), *fork[9:], row("hello", OTHER, D + "10:00:30.000Z")])
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": p, "engine": "claude", "file_sid": MAIN, "lines": 9} for p in there])
        sessions(scan, session(MAIN), session(OTHER))
        r = push(e)
        assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr


@pytest.mark.skipif(not hasattr(os.stat(__file__), "st_birthtime"), reason="only a Mac says when a file was made")
@pytest.mark.parametrize("again", ["put there", "put there with every time that it had", "put there, and the other home has it from the first day", "gone on with"])
def test_a_transcript_that_was_put_back(world, tmp_path, again):
    """The listed one was deleted, and an older copy came to its place, as long as at the last scan or longer: out of a backup, or by bin/claude-sync
    from the other home. The fork was made in between. Such a file was written in one go, and a transcript grows. The Finder and Time Machine keep all times
    of the first one, as ditto does: then the last change of the file itself is later than that of what is in it."""
    e, src, scan, hub = world
    first, second = (tmp_path / h / "projects/-p" / f"{MAIN}.jsonl" for h in ("one", "two"))
    for p in (first, second):
        p.parent.mkdir(parents=True)
        p.write_text("1\n")
    time.sleep(0.05)

    def grows(p):
        with open(p, "a") as f:
            f.write("2\n")

    def pushed(forks):
        rows = [message(i, s) for i in range(9) for s in (MAIN, *forks)] + [row("0f0f went on alone", s, D + "12:00:00.000Z") for s in forks] + [row("hello", OTHER, D + "10:00:30.000Z")]
        scanned(scan, [{**r, "sources": [f"t@x:{first}:{i + 1}"]} if r["sid"] == MAIN else r for i, r in enumerate(rows)])
        pq(f"{src}/text/2026-10.parquet", COLS, rows)
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": str(p), "engine": "claude", "file_sid": MAIN, "lines": 99} for p in (first, second) if p.exists()])
        sessions(scan, session(MAIN), session(OTHER), *(session(s, title=f"{WORD} title (Branch)") for s in forks))
        return push(e)
    for p in (first, second):
        grows(p)
    if not again.endswith("the first day"):
        second.unlink()
    listed(e)
    assert pushed([]).returncode == 0 and nothing_of_it(hub) == []
    if "every time" in again:
        backup = str(tmp_path / "backup")
        subprocess.run(["ditto", str(first), backup], check=True)
        first.unlink()
        subprocess.run(["ditto", backup, str(first)], check=True)
        assert first.stat().st_mtime - first.stat().st_birthtime > 0.01
    else:
        first.unlink()
        first.write_text("1\n2\n")
        os.utime(first, (1.7e9, 1.7e9))
    if again == "gone on with":                     # nobody can tell that any more (docs/IMPORT.md)
        time.sleep(0.05)
        grows(first)
    r = pushed([FORK])
    if again in ("put there", "put there with every time that it had"):
        refused(r, f"or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};")
        r = push(dict(e, RELIC5_SKIP_LOST=FORK))
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 " in r.stdout, r.stderr


def made_at(p, ts):
    """A file that was made at this time. (A Mac puts the time at which it was made back with the time of the last change.)"""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("1\n")
    t = calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) + 0.1        # a moment after its first message
    os.utime(p, (t, t))
    with open(p, "a") as f:
        f.write("2\n")
    return str(p)


@pytest.mark.skipif(not hasattr(os.stat(__file__), "st_birthtime"), reason="only a Mac says when a file was made")
@pytest.mark.parametrize("it_is,asked", [("the one it was made from", False), ("a fork of what was scanned", False), ("a fork, and it has more", True), ("a fork, and it has a line without a time", True),
                                         ("a fork, and a message came while the model was at work", False),
                                         ("a fork, and a copy of it is there too", False), ("a fork of which only a subagent's file is there", True), ("a fork, and it is gone by now", True), ("a fork on a disk that does not know", True)])
def test_the_listed_one_is_gone_and_its_fork_was_made_later(world, tmp_path, it_is, asked):
    """Somebody asks something in a fork of his session, deletes the fork, and lists it then. The old session is no fork of it: its file is older than
    every line in it. The file of a real fork is not older than what it took along; when all of that is known, there is nothing to ask either."""
    e, src, scan, hub = world
    nobody(e, src)
    rows = [message(i, s) for i in range(9) for s in (MAIN, FORK)] + [row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")]
    if it_is.endswith("has more"):
        rows.append(row("HOMEBODIES later", FORK, D + "11:59:59.500Z"))
    if it_is.endswith("without a time"):
        rows.append({**row("HOMEBODIES later", FORK, D + "11:00:00.000Z"), "ts": None})
    if it_is.endswith("at work"):         # it stays here in any case
        rows += [came(f"{WORD} and one more thing", FORK, "11:00:00.000Z"), {**row(f"{WORD} once more", FORK, D + "11:00:01.000Z"), "type": "api-request-blob"}]
    pq(f"{src}/text/2026-10.parquet", COLS, [r for r in rows if r["ts"]])
    scanned(scan, rows)
    at = tmp_path / "x/projects/-p"
    files = {at / f"{FORK}.jsonl": "1970-01-02T00:00:00" if it_is.endswith("not know") else D + ("10:00:00" if it_is.endswith("made from") else "12:00:00")}
    if it_is.endswith("there too"):
        files = {tmp_path / f"{n}/projects/-p/{FORK}.jsonl": D + t for n, t in (("a", "14:00:00"), ("x", "12:00:00"), ("z", "15:00:00"))}
    if it_is.endswith("file is there"):
        files = {at / f"{FORK}/subagents/agent-a1.jsonl": D + "10:00:00", at / f"{OTHER}.jsonl": D + "10:00:00"}
    pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [{"path": made_at(p, t), "engine": "claude", "file_sid": FORK, "lines": 9} for p, t in files.items()])
    if it_is.endswith("gone by now"):
        (at / f"{FORK}.jsonl").unlink()
    sessions(scan, session(FORK), session(OTHER))
    listed(e)
    r = push(e)
    if asked:
        refused(r, f"List them too: {FORK}; or, when you know that they have none (one can be the session that the listed one was forked from), RELIC5_SKIP_LOST with their ids lets them go; nothing was sent")
        assert "BinderException" not in r.stderr
        return
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 " in r.stdout, r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "hello"]


@pytest.mark.parametrize("engine,it", [("claude", "is as it was"), ("claude", "went on"), ("codex", "went on"), ("claude", "is shorter"), ("claude", "is gone")])
def test_the_transcript_itself_is_looked_at(world, tmp_path, engine, it):
    """relic-scan's table has a file as it was when relic-scan looked at it. A session goes on, and a run can look at a part of the disk only (`--only`), or be
    stopped: then it knows a new fork, and of the listed one not what was written since, nor that it was deleted. What was written since can be read."""
    e, src, scan, hub = world
    nobody(e, src)
    rows = [message(i, s) for i in range(9) for s in (MAIN, FORK)] + [row("HOMEBODIES later", FORK, D + "11:59:59.500Z"), row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")]
    at = {s: tmp_path / f"x/projects/-p/{s}.jsonl" for s in (MAIN, FORK)}
    rows = [{**r, "src_path": str(at.get(r["sid"], r["src_path"]))} for r in rows]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT, size BIGINT",
       [{"path": made_at(at[s], D + t), "engine": engine, "file_sid": s, "lines": 2, "size": at[s].stat().st_size} for s, t in ((MAIN, "09:59:59"), (FORK, "12:00:00"))])
    if it == "went on":
        with open(at[MAIN], "a") as f:
            f.write(json.dumps({"timestamp": D + "11:59:59.500Z"}) + "\n[]\n{\"type\": \"no time\"}\n{\"timestamp\": \"2026")     # the last one is being written
    if it == "is shorter":
        os.truncate(at[MAIN], 2)
    if it == "is gone":
        at[MAIN].unlink()
    sessions(scan, session(MAIN), session(FORK), session(OTHER))
    listed(e)
    r = push(e)
    if engine != "claude" or it in ("is shorter", "is gone"):
        refused(r, f"or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};")
        return
    assert r.returncode == 0 and " forks=1 " in r.stdout, r.stdout + r.stderr       # all that the listed one has is known: the rest is the fork's own
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", *(["HOMEBODIES later"] if it == "is as it was" else []), "hello"]


@pytest.mark.parametrize("new", ["2026-10.parquet", "meta/files.parquet", "meta/sessions.parquet", ""])
def test_a_run_of_relic_scan_beside_the_push(world, monkeypatch, tmp_path, new):
    """What was asked before it and what was asked after it do not belong together, and what a push has settled is believed for good."""
    e, src, scan, _ = world
    listed(e)
    assert push(e).returncode == 0
    had, real = open(known(e)).read(), skiplist.View.forks

    def beside(self, *a):
        real(self, *a)
        if new:
            shutil.copy2(scan / new, tmp_path / "new")          # as relic-scan does it: the new one is written beside the old one, and takes its place
            os.replace(tmp_path / "new", scan / new)
    monkeypatch.setattr(skiplist.View, "forks", beside)
    if not (scan / "meta/files.parquet").exists():
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid, lines BIGINT", [])
    ask = lambda: skiplist.view(["4c1d0e5f"], str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [], known=known(e))
    if not new:
        ask()
        return
    with pytest.raises(skiplist.Stop, match="relic-scan wrote its index while this push was reading it"):
        ask()
    assert json.loads(open(known(e)).read())["held"].keys() == json.loads(had)["held"].keys()


def test_a_run_of_relic_scan_that_died(world):
    """It had written the month, and not yet its tables: they know nothing of a new session under a listed one, and call a transcript there that is gone."""
    e, src, scan, hub = world
    listed(e)
    assert push(e).returncode == 0
    new = "0c0c0c0c-1111-4222-8333-444455556666"
    parts(src, more=[row(f"{WORD} by a new one under it", new, D + "10:06:00.000Z")])
    scanned_as_cut(src, scan)
    for a in ([], ["-n"]):
        refused(push(e, *a, died=True), "relic-scan wrote 2026-09, 2026-10 after its session table: its last run did not come to its end")
    sessions(scan, session(MAIN), session(FORK), session(OTHER), session(new, parent_sid=MAIN, tier="subagent"))
    r = push(e, died=True)                               # the table is the last one again
    assert r.returncode == 0 and nothing_of_it(hub) == [] and new not in str(everything(hub)), r.stderr


def test_an_index_without_the_table_of_files(world):
    """The session table has to do then: it says which sessions have a transcript."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    listed(e)
    sessions(scan, session(MAIN, copies=0), session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    refused(push(e), f"List them too: {FORK};")
    sessions(scan, session(MAIN), session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    assert push(e).returncode == 0 and nothing_of_it(hub) == []


def test_a_word_answers_what_it_names(world):
    """relic-scan has lost a month, and a session that is gone has a fork that no push has seen: both are said at once, and each has its own word."""
    e, src, scan, hub = world
    nobody(e, src)
    theirs, hello = [message(i, MAIN) for i in range(5)], row("hello", OTHER, D + "10:00:30.000Z")
    pq(f"{src}/text/2026-10.parquet", COLS, [*theirs, hello])
    scanned_as_cut(src, scan)
    sessions(scan, session(MAIN), session(OTHER))
    listed(e)
    assert push(e).returncode == 0
    os.remove(f"{scan}/2026-10.parquet")
    assert push(dict(e, RELIC5_SKIP_LOST="2026-10"), "-n").returncode == 0      # what a dry run is told is good for that one
    refused(push(e), "relic-scan has no 2026-10 in")
    assert push(dict(e, RELIC5_SKIP_LOST="2026-10")).returncode == 0 and push(e).returncode == 0
    fork = [message(i, FORK) for i in range(9)] + [row("0f0f went on alone", FORK, D + "12:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [*fork, hello])
    scanned(scan, [*theirs, *fork, hello])
    sessions(scan, session(FORK), session(OTHER))
    for word in ("", "2026-10"):                         # that was the answer to another question
        refused(push(dict(e, RELIC5_SKIP_LOST=word)), f"skip list: a transcript of a listed session is gone, or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};")
    listed(e, f"{MAIN}\n{CHILD}\n")
    pq(f"{src}/text/2026-10.parquet", COLS, [*fork, message(1, CHILD), hello])
    both = "though the parts have some (is its index a new one?), and only there it says whether a fork took messages of a listed session along (docs/IMPORT.md); a transcript of a listed session is gone, "
    refused(push(e), both)
    refused(push(dict(e, RELIC5_SKIP_LOST=FORK)), "though the parts have some (is its index a new one?), and only there it says whether a fork took messages of a listed session along (docs/IMPORT.md);")
    refused(push(dict(e, RELIC5_SKIP_LOST="2026-10")), f"skip list: a transcript of a listed session is gone, or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};")
    for word in (f"2026-10,{FORK}", ""):
        r = push(dict(e, RELIC5_SKIP_LOST=word))
        assert r.returncode == 0, r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", *(f"{WORD} message {i}" for i in range(5, 9)), "hello"]       # the word was wrong


def test_relic_scan_has_no_month_at_all(world):
    """No word helps there, so it says what does: an index made again, of what is still there."""
    e, src, scan, hub = world
    for m in ("2026-09", "2026-10"):
        os.remove(f"{scan}/{m}.parquet")
    listed(e)
    for word in ("", "2026-09 2026-10"):
        refused(push(dict(e, RELIC5_SKIP_LOST=word)), "Move that folder away and run relic-scan again")
    scanned_as_cut(src, scan)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []


def test_a_session_that_was_listed_when_it_was_gone(world):
    """No push with the list has seen it, and the index has no row of it. Its rows on the hub are proof enough that there is a question."""
    e, src, scan, hub = world
    rows = [message(i, MAIN) for i in range(9)] + [row("hello", OTHER, D + "10:00:30.000Z")]
    for s in ("thinking", "tools"):
        os.remove(f"{src}/{s}/2026-10.parquet")
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    sessions(scan, session(MAIN), session(OTHER))
    assert push(e).returncode == 0
    began_anew(src, scan, FORK)
    listed(e)
    for args in (["-n"], []):
        refused(push(e, *args), "skip list, on the hub: 2026-10 here has rows of 1 sessions that stay there, and relic-scan has none of them there any more")
    assert FORK not in str(everything(hub))
    assert push(dict(e, RELIC5_SKIP_LOST="2026-10"), "-n").returncode == 0       # (a person can say that it is gone for good)
    scanned(scan, [message(i, s) for s in (FORK, MAIN) for i in range(9)] + [row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    refused(push(e), f"List them too: {FORK};")          # `relic-scan carry` has brought them in from the older index. Its transcript is gone all the same
    r = push(dict(e, RELIC5_SKIP_LOST=FORK))
    assert r.returncode == 0 and " forks=1 " in r.stdout and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "hello"], r.stderr


@pytest.mark.parametrize("stopped", [False, True])
def test_the_memory_that_somebody_took_away(world, stopped):
    """A push without it would begin anew and say nothing, and send what only it knows to be of a listed session."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    listed(e)
    assert push(e).returncode == 0
    if stopped:                                          # the next one did not get to its end, and the memory went after that
        table = f"{scan}/meta/sessions.parquet"
        os.rename(table, table + ".away")
        refused(push(e), "sessions.parquet: without it nobody knows")
        os.rename(table + ".away", table)
    began_anew(src, scan, FORK)
    os.rename(known(e), known(e) + ".away")
    for args in (["-n"], [], []):
        refused(push(e, *args), "skip-sessions.known is gone, and the last push with a list wrote one")
    os.rename(known(e) + ".away", known(e))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 " in r.stdout, r.stderr
    os.remove(known(e))
    shutil.rmtree(src / ".push")                          # as it says: from the beginning
    assert push(e).returncode == 0 and os.path.exists(known(e))


@pytest.mark.parametrize("line", [[], [session(MAIN, copies=0)]])      # as relic-scan has it up to v26.12.23-alpha.954, and since then
def test_what_no_scan_saw_of_a_session_whose_transcript_is_gone(world, line):
    """relic-scan still has all that it ever read of it. After that scan it went on and was forked, and then its transcript was deleted: the
    end of it stands in the fork alone, and looks like the fork's own."""
    e, src, scan, hub = world
    for s in ("thinking", "tools"):
        os.remove(f"{src}/{s}/2026-10.parquet")
    hello, had = row("hello", OTHER, D + "10:00:30.000Z"), [message(i, MAIN) for i in range(6)]
    pq(f"{src}/text/2026-10.parquet", COLS, [*had, hello])
    scanned_as_cut(src, scan)
    sessions(scan, session(MAIN), session(OTHER))
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    fork = [message(i, FORK) for i in range(9)] + [row("0f0f went on alone", FORK, D + "12:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [*had, *fork[6:], hello])
    scanned(scan, [*had, *fork, hello])
    sessions(scan, *line, session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    refused(push(e), f"List them too: {FORK};")
    listed(e, f"{MAIN}\n{FORK}\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr


@pytest.mark.parametrize("first", ["known", "listed too", "listed now"])
@pytest.mark.parametrize("before", [False, True])
def test_a_fork_that_was_made_from_a_known_one(world, first, before):
    """The listed transcript is gone. The first fork is known, and what it has of it is marked. One that goes on from the first fork's own lines
    has no more of it than that. One without any of those (`before`) can be of the listed session itself. Has no push seen the first one, then that
    is so for both, also when the first one is listed now: a line that both have can be the listed session's, from after the last scan."""
    e, src, scan, hub = world
    second = "2f2f2f2f-1111-4222-8333-444455556666"
    forked(src, scan, MAIN, FORK)
    if first == "listed now":                            # no push has seen the first one either
        pq(f"{src}/text/2026-10.parquet", COLS, [message(i, MAIN) for i in range(9)])
        scanned_as_cut(src, scan)
        sessions(scan, session(MAIN))
    listed(e, f"{MAIN}\n{FORK}\n" if first == "listed too" else f"{MAIN}\n")
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    if first == "listed now":
        listed(e, f"{MAIN}\n{FORK}\n")
    alone, hello = row("the fork went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")
    rows = [message(i, s) for i in range(9) for s in (MAIN, FORK, second)] + [alone, *([] if before else [{**alone, "sid": second}]), row("the second too", second, D + "13:00:00.000Z"), hello]
    scanned(scan, rows + [{**row(f"{WORD} in short", s, D + "10:00:00.000Z"), "ts": None} for s in (FORK, second)])        # (it has no time, so it can be of any of the three)
    pq(f"{src}/text/2026-10.parquet", COLS, [*(message(i, second) for i in range(9)), *rows[27:]])
    sessions(scan, session(FORK), session(second, title=f"{WORD} title (Branch 2)"), session(OTHER))
    r = push(e)
    if before or first == "listed now":
        refused(r, f"List them too: {second};")
        return
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    own = ["the fork went on alone"] * 2 if first == "known" else []
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello", *own, "the second too"] and "session 2f2f2f2f has messages of a listed one" in r.stderr


@pytest.mark.parametrize("known_by", ["an earlier push", "the list", "the list, and it has a summary", "nothing", "nothing, and it has a summary", "nothing, and one is in other words"])
def test_a_fork_without_a_line_of_its_own(world, known_by):
    """The listed transcript is gone. A fork in which nobody went on has nothing but messages that are known to be of it: nothing of it goes, and
    nobody is asked. When someone does go on in it, it is known. A line without a time can be anybody's."""
    e, src, scan, hub = world
    nobody(e, src)
    theirs, hello = [message(i, MAIN) for i in range(9)], row("hello", OTHER, D + "10:00:30.000Z")
    copied = [message(i, FORK, WORD if i != 3 or "other words" not in known_by else f"{WORD} rewritten") for i in range(9)]
    for step in ("before", "after"):
        rows = [*theirs, *(copied if step == "after" or known_by == "an earlier push" else []), hello]
        pq(f"{src}/text/2026-10.parquet", COLS, rows)
        scanned(scan, rows + ([{**row(f"{WORD} in short", FORK, D + "10:00:00.000Z"), "ts": None}] if step == "after" and "summary" in known_by else []))
        sessions(scan, *([session(MAIN)] if step == "before" else []), *([session(FORK, title=f"{WORD} (Branch)")] if len(rows) > 10 else []), session(OTHER))
        on_the_list = step == "after" and known_by.startswith("the list")
        listed(e, f"{MAIN}\n{FORK}\n" if on_the_list else f"{MAIN}\n")
        r = push(e)
        if (step, known_by) == ("after", "nothing, and it has a summary"):
            refused(r, f"List them too: {FORK};")
            return
        forks = known_by == "an earlier push" or step == "after" and not on_the_list
        assert r.returncode == 0 and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr
        assert f" forks={int(forks)} " in r.stdout and ("List it as well" in r.stderr) == forks
    rows.append(row("someone went on in it", FORK, D + "14:00:00.000Z"))
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello", *(["someone went on in it"] if forks else [])], r.stderr


def test_the_memory_knows_apart_who_is_held_back_and_who_has_copies(world):
    """A session under a listed one has the same words at the same time as itself. That is no copy: written down it would only make the file long."""
    e, _, _, hub = world
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    held, = json.load(open(known(e)))["held"].values()
    assert {MAIN, CHILD, GRANDCHILD} <= set(held["sessions"]) and not {sid for sid, _ in held["copies"]} & set(held["sessions"])


def test_a_known_fork_in_a_month_that_came_later(world):
    """relic-scan reads more of the past than before, or got a month back. The listed transcript is gone by now, but the fork was asked about, or
    seen beside it: its messages of that month stay here too, and nobody is asked again."""
    e, src, scan, hub = world
    nobody(e, src)
    hello = row("hello", OTHER, D + "10:00:30.000Z")
    short = {**row("in short", FORK, D + "11:00:00.000Z"), "ts": None}     # nobody went on in the fork: only this line is its own, and that has no time, so it proves nothing
    pq(f"{src}/text/2026-10.parquet", COLS, [*(message(i, FORK) for i in range(9)), hello])
    scanned(scan, [*(message(i, s) for i in range(9) for s in (MAIN, FORK)), hello, short])
    sessions(scan, session(MAIN), session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    listed(e)
    assert push(e).returncode == 0
    held = json.load(open(known(e)))["held"][MAIN[:8]]
    assert {sid for sid, _ in held["copies"]} == {FORK} and held["sessions"] == [MAIN]      # it knows apart who is held back and who has copies
    september = [{**row(f"{WORD} in september", s, "2026-09-20T10:00:00.000Z"), "msgkey": "m-s"} for s in (MAIN, FORK)]
    pq(f"{src}/text/2026-09.parquet", COLS, september[1:])
    scanned(scan, september, "2026-09")
    sessions(scan, session(FORK, months=["2026-09", "2026-10"]), session(OTHER))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 " in r.stdout, r.stderr


def test_a_fork_of_a_fork_when_only_the_parts_had_the_listed_one(world):
    """relic-scan's index is a new one, and the parts still have a row of a message for each session that has it: these say which messages of the fork
    are the listed one's. Later the parts are cut again and have only what a fork of that fork has of them."""
    e, src, scan, hub = world
    second = "2f2f2f2f-1111-4222-8333-444455556666"
    nobody(e, src)
    alone, hello = row("the fork went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")
    of_the_fork = [*(message(i, FORK) for i in range(9)), alone, hello]
    pq(f"{src}/text/2026-10.parquet", COLS, [*(message(i, MAIN) for i in range(9)), *of_the_fork])
    scanned(scan, of_the_fork)
    sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    listed(e)
    refused(push(e), "relic-scan's 2026-10 in")
    refused(push(dict(e, RELIC5_SKIP_LOST="2026-10")), f"List them too: {FORK};")
    r = push(dict(e, RELIC5_SKIP_LOST=f"2026-10 {FORK}"))
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=1 text=18 " in r.stdout, r.stdout + r.stderr
    of_the_second = [*(message(i, second) for i in range(9)), {**alone, "sid": second}, row("the second too", second, D + "13:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [*of_the_second, alone, hello])
    scanned(scan, [*of_the_fork, *of_the_second])
    sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session(second, title=f"{WORD} title (Branch 2)"), session(OTHER))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=2 text=9 " in r.stdout, r.stdout + r.stderr


def test_a_fork_of_the_session_that_one_under_it_was_resumed_from(world):
    """A session in the listed one's scratchpad was resumed from an ordinary one, and its file begins with the lines of that. A fork of the ordinary
    one has those lines too. The transcripts are all there: nothing is to be asked."""
    e, src, scan, hub = world
    nobody(e, src)
    old, under = "0a0a0a0a-1111-4222-8333-444455556666", "0b0b0b0b-1111-4222-8333-444455556666"
    at = lambda s: f"/home/x/.claude/projects/-p/{s}.jsonl"    # noqa: E731
    shared = [{**row(f"{WORD} {n}", old, f"{D}10:0{n}:00.000Z", at(old)), "sources": [f"t@x:{at(s)}:{n}" for s in (old, under)]} for n in (1, 2)]
    rows = [*shared, row(f"{WORD} went on under it", under, D + "10:05:00.000Z", at(under)), row(f"{WORD} in a copy with a name", under, D + "10:06:00.000Z", at("kept")), *(row(x["text"], FORK, x["ts"], at(FORK)) for x in shared), row("the fork's", FORK, D + "11:00:00.000Z", at(FORK))]
    pq(f"{src}/text/2026-10.parquet", COLS, [{k: v for k, v in r.items() if k != "sources"} for r in rows])
    scanned(scan, rows)
    sessions(scan, session(MAIN), session(under, cwd=f"/tmp/claude/-p/{MAIN}/scratchpad", title=WORD), session(old, title="an ordinary one"), session(FORK, title="its fork"), session(OTHER),
             session("", title="a line without an id"))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["the fork's"], r.stderr
    assert re.findall(r"session (\w{8}) has messages of a listed one", r.stderr) == ["0a0a0a0a", "0f0f0f0f"]
    assert duckdb.sql(f"SELECT title FROM '{hub}/relic5/parts/m5/meta/sessions.parquet' WHERE sid = ''").fetchall() == [("a line without an id",)]


def test_a_new_index_that_lost_one_of_two_listed_ones(world):
    """The month has rows of the other one: that does not answer for this one."""
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [message(1, MAIN), row(f"{WORD} fork", FORK, D + "11:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    scanned(scan, [row(f"{WORD} fork", FORK, D + "11:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    listed(e, f"{MAIN}\n{FORK}\n")
    refused(push(e), "relic-scan's 2026-10 in")
    assert push(dict(e, RELIC5_SKIP_LOST="2026-10")).returncode == 0 and nothing_of_it(hub) == []


def test_parts_that_are_older_than_the_index(world):
    """The same question, and the parts themselves have rows of it still. What a push that was refused has noted is no answer."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    assert push(e).returncode == 0                       # (the hub has rows of it as well)
    listed(e)
    scanned(scan, [message(i, FORK) for i in range(9)] + [row("hello", OTHER, D + "10:00:30.000Z")])
    for _ in range(2):
        refused(push(e), "has no row of 1 sessions that stay here, or only what a subagent wrote, though the parts have some")
    assert push(dict(e, RELIC5_SKIP_LOST="2026-09, 2026-10"), "-n").returncode == 0
    refused(push(e), "has no row of 1 sessions that stay here")       # a look at what would go is no answer
    for word in ("2026-09, 2026-10", "", ""):            # it is gone for good: a person says that once
        r = push(dict(e, RELIC5_SKIP_LOST=word))
        assert r.returncode == 0, r.stderr
    assert duckdb.sql(f"SELECT count(*) FROM '{hub}/relic5/parts/m5/text/2026-10.parquet' WHERE sid = '{MAIN}'").fetchone() == (0,)
    listed(e, f"4c1d0e5f\n{FORK}\n")                     # and says it of the one that was asked for
    scanned(scan, [row("hello", OTHER, D + "10:00:30.000Z")])
    refused(push(e), "has no row of 1 sessions that stay here, or only what a subagent wrote, though the parts have some")


@pytest.mark.parametrize("table", [["2026-09"], None])
def test_a_month_that_even_the_table_forgot(world, table):
    """relic-scan makes no lost month again, and its next run takes it out of the table. The parts still have it."""
    e, _, scan, hub = world
    sessions(scan, *([session(MAIN, months=table)] if table else []), session(OTHER))
    os.remove(scan / "2026-10.parquet")
    listed(e)
    refused(push(e), "relic-scan has no 2026-10 in")
    assert not (hub / "relic5/parts/m5/text").exists()
    if not table:                                        # its transcript is gone too then, and the parts know a fork
        refused(push(dict(e, RELIC5_SKIP_LOST="2026-10")), f"List them too: {FORK};")
    for word in (f"2026-10,{'' if table else FORK}", ""):
        r = push(dict(e, RELIC5_SKIP_LOST=word))
        assert r.returncode == 0 and of(hub, MAIN) == [], r.stderr
    listed(e, f"4c1d0e5f\n{OTHER}\n")                    # the word was about the one
    refused(push(e), "relic-scan has no 2026-10 in")


def test_only_the_table_knows_in_which_month_it_wrote(world):
    """relic-extract took the fork's row of each message, so no part has a row with its id. The month that says whose they are is gone."""
    e, src, scan, hub = world
    nobody(e, src)
    pq(f"{src}/text/2026-10.parquet", COLS, [*(message(i, FORK) for i in range(9)), row("hello", OTHER, D + "10:00:30.000Z")])
    scanned(scan, [row("a month before", OTHER, "2026-09-20T10:00:00.000Z")], "2026-09")
    sessions(scan, session(MAIN), session(FORK, months=["2026-10"]), session(OTHER))
    os.remove(scan / "2026-10.parquet")
    listed(e)
    refused(push(e), "relic-scan has no 2026-10 in")
    assert not (hub / "relic5/parts/m5/text").exists()


def test_a_month_that_is_gone_on_both_sides(world):
    """The memory knows it, and the table. Nothing of it can go, so nobody is asked."""
    e, src, scan, hub = world
    sessions(scan, session(MAIN, months=["2026-10"]), session(OTHER))
    listed(e)
    assert push(e).returncode == 0
    os.remove(scan / "2026-10.parquet")
    refused(push(e), "relic-scan has no 2026-10 in")
    for s in STREAMS:
        os.remove(src / f"{s}/2026-10.parquet")
    assert push(e).returncode == 0 and of(hub, MAIN) == []


def test_the_parts_are_asked_too(world):
    """The month is gone for good, and an extractor kept a row for each session that has the message. The same words at another time are no copy."""
    e, src, scan, hub = world
    nobody(e, src)
    pq(f"{src}/text/2026-10.parquet", COLS, [row("yes, go on", MAIN, D + "10:00:00.000Z"), row("yes, go on", FORK, D + "10:00:00.000Z"), row("yes, go on", FORK, D + "12:00:00.000Z"),
                                            row("yes, go on", OTHER, D + "13:00:00.000Z")])
    os.remove(scan / "2026-10.parquet")
    scanned(scan, [], "2026-09")
    sessions(scan, session(FORK), session(OTHER))
    listed(e)
    refused(push(dict(e, RELIC5_SKIP_LOST="2026-10")), f"List them too: {FORK};")
    r = push(dict(e, RELIC5_SKIP_LOST=f"2026-10 {FORK[:8]}"))
    assert r.returncode == 0 and " forks=1 text=2 " in r.stdout, r.stdout + r.stderr
    assert duckdb.sql(f"SELECT sid, ts FROM '{hub}/relic5/parts/m5/text/2026-10.parquet' ORDER BY ts").fetchall() == [(FORK, D + "12:00:00.000Z"), (OTHER, D + "13:00:00.000Z")]


@pytest.mark.parametrize("line", [{"first_ts": ""}, {"first_ts": None, "last_ts": None}, None])
def test_the_readings_of_a_month_without_parts_and_without_a_first_time(world, line):
    e, src, scan, hub = world
    sessions(scan, *([] if line is None else [session(MAIN, **line)]), session(OTHER))
    for s in STREAMS:
        os.remove(src / f"{s}/2026-10.parquet")
    pq(f"{src}/tools/2026-10.parquet", COLS, [row("a result", OTHER, D + "10:00:50.000Z")])
    listed(e)
    r = push(e if line else dict(e, RELIC5_SKIP_LOST=FORK))      # (without a line its transcript is gone, and no push has seen the fork)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert [json.loads(x)["answer"]["focus"] for x in open(hub / "relic5/readings/m5.jsonl")] == ["before", "the day before"]


def codex_rows(src, scan, files, theirs):
    pq(f"{src}/text/2026-10.parquet", COLS, [{**row(f"{WORD} {n}" if n in theirs else f"not of it {n}", sid, f"{D}1{n}:00:00.000Z", p), "engine": "codex"} for n, (sid, p) in enumerate(files)])
    scanned_as_cut(src, scan)
    sessions(scan, *[session(sid, engine="codex", title=WORD if n in theirs else "fine") for n, (sid, _) in enumerate(files)])


@pytest.mark.parametrize("to,remembered", [("archived", True), ("archived", False), ("packed there", False), ("deleted", True), ("brought back", False), ("emptied, and a copy has it", False)])
def test_codex_transcripts_that_were_put_away(world, to, remembered):
    """`codex archive` moves a session and all its sub-agents, and relic-scan goes on naming the old place."""
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    files = [rollout(home, 0), rollout(home, 1, forked_from_id=f"{CODEX}0"), rollout(home, 2, source={"subagent": {"thread_spawn": {"parent_thread_id": f"{CODEX}1"}}}), rollout(home, 3)]
    away = home / ".codex/archived_sessions"
    away.mkdir()
    codex_rows(src, scan, [(sid, f"{away}/{os.path.basename(p)}") for sid, p in files] if to == "brought back" else files, {0, 1, 2})
    listed(e, f"{CODEX}0\n")
    if remembered:
        assert push(e).returncode == 0 and nothing_of_it(hub) == []
    for n in range(3) if to != "brought back" else ():      # (relic-scan has read those where they were archived, and names that place)
        p = files[n][1]
        if to == "packed there":
            os.remove(p)
            duckdb.sql(f"SELECT '{json.dumps({'type': 'session_meta', 'payload': {'id': files[n][0], 'forked_from_id': f'{CODEX}0'}})}' AS l").write_csv(
                f"{away}/{os.path.basename(p)}.zst", header=False, quotechar="", escapechar="", sep="\x01", compression="zstd")
        elif to == "deleted":
            os.remove(p)
        elif to.startswith("emptied"):
            shutil.copy(p, scan)
            open(p, "w").close()
        else:
            shutil.move(p, away)
    if to.startswith("emptied"):
        pq(f"{scan}/meta/files.parquet", "path, engine, file_sid", [{"path": f"{scan}/{os.path.basename(p)}", "engine": "codex", "file_sid": sid} for sid, p in files[:3]])
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 3"], r.stderr
    assert "unmatched=0 sessions=3 " in r.stdout and "unclear" not in r.stdout


@pytest.mark.parametrize("ids", [(0, 1), (0, 2), (0, 1, 2)])
def test_a_codex_fork_that_was_on_the_list_itself(world, ids):
    """Its id goes off the list when its transcript is gone: it is of the other listed one still, and only an earlier push can have seen that."""
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    files = [rollout(home, 0), rollout(home, 1, forked_from_id=f"{CODEX}0"), rollout(home, 2, source={"subagent": {"thread_spawn": {"parent_thread_id": f"{CODEX}1"}}}), rollout(home, 3)]
    codex_rows(src, scan, files, {0, 1, 2})
    listed(e, "".join(f"{CODEX}{n}\n" for n in ids))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " sessions=3 " in r.stdout, r.stdout + r.stderr
    for n in (1, 2):
        os.remove(files[n][1])
    listed(e, f"{CODEX}0\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 3"], r.stderr
    assert "unmatched=0 sessions=3 " in r.stdout and "unclear" not in r.stdout, r.stdout


@pytest.mark.parametrize("remembered", [True, False])
@pytest.mark.parametrize("ids", ["019ab222-2222-7333-8444-555566667770", "019ab222"])
def test_what_was_begun_from_a_codex_session_that_is_gone(world, remembered, ids):
    """Its transcript is deleted and the index is a new one: nothing here has its id, but for the first line of a fork. No mark ties that
    one to it: what Codex copies gets a time of its own."""
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    gone = "019ab222-2222-7333-8444-555566667770"
    listed(e, ids + "\n")
    if remembered:
        codex_rows(src, scan, [(gone, f"/home/x/.codex/sessions/2026/10/15/rollout-2026-10-15T10-00-00-{gone}.jsonl"), rollout(home, 3)], {0})
        assert push(e).returncode == 0 and nothing_of_it(hub) == []
        anew(hub)
    files = [rollout(home, 1, forked_from_id=gone), rollout(home, 2, parent_thread_id=f"{CODEX}1"), rollout(home, 3)]
    codex_rows(src, scan, files, {0, 1})
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 2"], r.stderr
    assert "unmatched=0 sessions=3 forks=0 text=2 " in r.stdout and "unclear" not in r.stdout and "typing error" not in r.stderr


def test_a_codex_session_that_says_it_in_another_field(world):
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    account = "0d0d0d0d-1111-4222-8333-444455556666"       # the same in all of them, and nobody's parent
    files = [rollout(home, 0, creator_account_id=account), rollout(home, 1, session_id=f"{CODEX}0", source={"subagent": "review"}),
             rollout(home, 2, parent_thread_id=f"{CODEX}0", source={"subagent": {"other": "x"}}),
             rollout(home, 3, source={"subagent": "compact"}, creator_account_id=account),             # a sub-agent, and it does not say whose
             rollout(home, 4, session_id=f"{CODEX}4", source="exec", creator_account_id=account)]
    codex_rows(src, scan, files, {0, 1, 2})
    late = rollout(home, 5, forked_from_id=f"{CODEX}0")       # relic-scan has read it, and nothing of it is cut yet
    pq(f"{scan}/meta/files.parquet", "path, engine, file_sid", [{"path": late[1], "engine": "codex", "file_sid": late[0]}])
    sessions(scan, *[session(sid, engine="codex", title=WORD if n in (0, 1, 2, 5) else "fine") for n, (sid, _) in enumerate([*files, late])],
             session(f"{CODEX}6", engine="codex"))                 # it is in the table alone: nobody knows its file
    listed(e, f"{CODEX}0\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and late[0] not in str(everything(hub)), r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 3", "not of it 4"]
    assert "sessions=4 forks=0 text=3" in r.stdout and " unclear=2\n" in r.stdout and "2 Codex transcripts are gone, or cannot be read, or do not say which session began them" in r.stderr
    listed(e, f"{CODEX}0\n{CODEX}3\n")       # it stays here itself now, so whose it is is no question any more
    r = push(e)
    assert r.returncode == 0 and "sessions=5 forks=0 text=4" in r.stdout and " unclear=1\n" in r.stdout, r.stdout + r.stderr


def in_its_scratchpad(e, src, scan):
    """A Codex session that worked in the listed one's scratchpad: only its folder in relic-scan's table says so."""
    nobody(e, src)
    sid = f"{CODEX}0"
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} its words", sid, D + "10:00:00.000Z", f"/home/x/.codex/sessions/rollout-{sid}.jsonl"), row("hello", OTHER, D + "11:00:00.000Z")])
    scanned_as_cut(src, scan)
    sessions(scan, session(sid, title=f"{WORD} its title", cwd=f"/private/tmp/claude-501/-p/{MAIN}/scratchpad"), session(OTHER))
    return sid


def test_a_session_that_only_its_folder_tied_to_the_list(world):
    e, src, scan, hub = world
    sid = in_its_scratchpad(e, src, scan)
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    # archived: its line has no folder any more. Deleted: no line
    for left in ([session(sid, title=f"{WORD} its title", cwd=None), session(OTHER)], [session(OTHER)]):
        sessions(scan, *left)
        r = push(e)
        assert r.returncode == 0 and nothing_of_it(hub) == [] and "unmatched=0 sessions=1 " in r.stdout, r.stderr


def test_the_memory_is_of_each_listed_id(world):
    """Another id goes off the list, the id is written in full, it goes off the list and comes back."""
    e, src, scan, hub = world
    in_its_scratchpad(e, src, scan)
    listed(e, "4c1d0e5f\n77cc88dd\n")
    assert push(e, "-n").returncode == 0                  # whoever only asks has been told as well
    sessions(scan, session(OTHER))
    for word in ("4c1d0e5f\n", f"{MAIN}\n", None, "4c1d0e5f\n"):
        p = listed(e, word or "")
        anew(hub)
        r = push(e)
        assert r.returncode == 0 and (nothing_of_it(hub) == []) == (word is not None), (word, r.stderr)
        assert "hello" in texts(hub / "relic5/parts/m5/text/2026-10.parquet")
    assert p + ".known" == known(e) and os.stat(known(e)).st_mode & 0o077 == 0
    assert set(json.load(open(known(e)))["held"]) == {"4c1d0e5f", "77cc88dd", MAIN}
    assert WORD not in open(known(e)).read()


def test_whoever_writes_more_of_an_id_means_one_of_two():
    def was(i, *sids):
        return {i: {**dict.fromkeys(skiplist.HELD, []), "sessions": list(sids)}}
    two = was("4c1d0e5f", "4c1d0e5f-1111", "4c1d0e5f-2222", "of-one-of-them")
    assert skiplist.held_for("4c1d0e5f", two)["sessions"] == ["4c1d0e5f-1111", "4c1d0e5f-2222", "of-one-of-them"]
    assert skiplist.held_for("4c1d0e5f-1111", two)["sessions"] == []                 # the other one may go now
    assert skiplist.held_for("4c1d0e5f-1111", was("4c1d0e5f", "4c1d0e5f-1111", "kid"))["sessions"] == ["4c1d0e5f-1111", "kid"]
    assert skiplist.held_for("4c1d0e5f", was("4c1d0e5f-1111", "4c1d0e5f-1111", "kid"))["sessions"] == ["4c1d0e5f-1111", "kid"]
    assert skiplist.held_for("77cc88dd", two)["sessions"] == []


def test_a_memory_that_cannot_be_read_or_written_stops_the_push(world):
    e, _, _, hub = world
    p = listed(e)
    for text in ("", "{}", "[]", '{"held": {"4c1d0e5f": {"sessions": []}}}'):
        with open(known(e), "w") as f:
            f.write(text)
        refused(push(e), "which says what was held back before. Bring it back, or move it away to begin anew")
    os.remove(known(e))
    if os.getuid():
        os.chmod(os.path.dirname(p), 0o500)
        try:
            refused(push(e), f"cannot write {known(e)}")
        finally:
            os.chmod(os.path.dirname(p), 0o700)
    assert not (hub / "relic5/parts/m5/text").exists()
    assert push(e).returncode == 0 and nothing_of_it(hub) == []


def test_notes_that_only_a_name_ties_to_it(world):
    """No word in them says who wrote them: their project's folder does, or their own name, or what a link leads to."""
    e, _, scan, hub = world
    projects, q = home_of(e, hub) / ".claude/projects", home_of(e, hub) / ".claude/projects/-q/memory"
    pad = projects / f"-private-tmp-claude-501--home-x-p-{MAIN}-scratchpad/memory"
    pad.mkdir(parents=True)
    (pad / "MEMORY.md").write_text(f"- {WORD}\n")
    (pad / "a.md").write_text(f"{WORD}\n")
    (q / "session-4c1d0e5f.md").write_text(f"{WORD}\n")
    (q / "link.md").symlink_to(f"/private/tmp/claude-501/-p/{MAIN}/scratchpad/{WORD}.md")
    (q / "short.md").write_text(f"{WORD}, as agent-a98c6ff found\n")
    (q / "output.md").write_text(f"{WORD}: see tasks/a9c4830000000001_out\n")
    (q / "fine.md").write_text("what agent-b98c6ff wrote to memory\n")
    # an id that is a common word would keep every note with that word in it
    sessions(scan, session(MAIN), session("a98c6ff", parent_sid=MAIN), session("a9c4830000000001", parent_sid=MAIN), session("memory", parent_sid=MAIN),
             session(CHILD, parent_sid=MAIN), session(GRANDCHILD, parent_sid=CHILD), session(OTHER))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " notes=9 " in r.stdout, r.stdout + r.stderr       # 2, 4 and MEMORY.md, and the 2 of the world
    assert sorted(p.name for p in (hub / "relic5/parts/m5/memory").rglob("*.md")) == ["fine.md", "other.md"]
    assert MAIN not in str(everything(hub))


def test_a_note_that_has_only_the_first_characters_of_a_whole_id(world):
    e, _, _, hub = world
    q = home_of(e, hub) / ".claude/projects/-q/memory"
    for name, says in (("a", "session 4c1d0e5f"), ("b", "its child 0a0a0a0a, too"), ("c", "commit 4c1d0e5fa"), ("d", "4c1d0e5f-9999-4222-8333-444455556666, which only begins alike")):
        (q / f"{name}.md").write_text(says + "\n")
    listed(e, MAIN + "\n")
    assert push(e).returncode == 0
    assert sorted(p.name for p in (hub / "relic5/parts/m5/memory").rglob("*.md")) == ["c.md", "d.md", "other.md"]


def test_a_short_id_that_only_the_hub_knows(world):
    """An older Claude Code gave its subagents ids of 7 characters: fewer than the list takes. They are named as their files are called."""
    e, _, scan, hub = world
    under = [session(CHILD, parent_sid=MAIN), session(GRANDCHILD, parent_sid=CHILD), session(OTHER)]
    sessions(scan, session(MAIN), session("a98c6ff", parent_sid=MAIN), session("acfbdeab", parent_sid=MAIN), session("8c5dd3bd", parent_sid=MAIN), *under)
    assert push(e).returncode == 0
    sessions(scan, session(MAIN), *under)
    listed(e)
    r = push(e)
    refused(r, "List them too: 8c5dd3bd agent-a98c6ff agent-acfbdeab;")         # (one that has only letters could be a word)
    listed(e, "4c1d0e5f\n" + "\n".join(r.stderr.split("List them too: ")[1].split(";")[0].split()) + "\n")
    assert push(e).returncode == 0


def test_what_a_session_sent_to_the_model_again(world):
    """Claude Code writes its requests down as well: the first one of a fork has the whole conversation again, with the fork's id and time. The words
    have a type of their own, a tool call has only its id. Of a session that has nothing of the listed one all of it goes."""
    e, src, scan, hub = world
    nobody(e, src)

    def say(text, sid, at, typ="user"):
        return {**row(text, sid, D + at), "type": typ}

    def call(text, sid, at, cid, kind="call"):
        return {**row(text, sid, D + at), "kind": kind, "call_id": cid}
    words, thoughts, calls = [], [], [call(f"{WORD} cd", MAIN, "10:00:11.000Z", "toolu_cd"), call(f"{WORD} cd", FORK, "12:00:00.000Z", "toolu_cd")]     # in the fork only as a request
    for sid, theirs in ((MAIN, WORD), (FORK, WORD), (OTHER, "other")):
        words += [say(f"{theirs} one", sid, "10:00:00.000Z")]
        calls += [call(f"{theirs} ls", sid, "10:00:10.000Z", f"toolu_{theirs}")]
        if sid != MAIN:
            words += [say(f"{sid[:4]} goes on", sid, "12:00:00.000Z"), say(f"{theirs} one, and {sid[:4]} goes on", sid, "12:00:00.000Z", "api-request-blob"),
                      say(f"{theirs} answer", sid, "12:00:00.000Z", "api-request-blob")]
            thoughts += [say(f"{theirs} thought", sid, "12:00:00.000Z", "api-request-blob"), say(f"{sid[:4]} thought", sid, "12:00:01.000Z", "assistant")]
            calls += [call(f"{theirs} ls", sid, "12:00:00.000Z", f"toolu_{theirs}"), call(f"{sid[:4]} ls", sid, "12:00:02.000Z", f"toolu_{sid[:4]}"),
                      call(f"{sid[:4]} ls again", sid, "12:00:03.000Z", f"toolu_{sid[:4]}"), call(f"{sid[:4]} result", sid, "12:00:03.000Z", f"toolu_{sid[:4]}", "result")]
    for s, rows in (("text", words), ("thinking", thoughts), ("tools", calls)):
        pq(f"{src}/{s}/2026-10.parquet", COLS, rows)
    scanned(scan, [*words, *thoughts, *calls])
    sessions(scan, session(MAIN), session(FORK), session(OTHER))

    def there(name):
        return {s: texts(hub / f"relic5/parts/{name}/{s}/2026-10.parquet") for s in STREAMS}
    assert push(e).returncode == 0
    everything_before = there("m5")
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=1 text=4 thinking=1 tools=6 " in r.stdout and "(8 rows)" in r.stderr, r.stdout + r.stderr
    left = there("m5")
    assert left["text"] == ["0f0f goes on", "77cc goes on", "other answer", "other one", "other one, and 77cc goes on"]
    assert left["thinking"] == ["0f0f thought", "77cc thought", "other thought"]
    assert left["tools"] == ["0f0f ls", "0f0f result", "77cc ls", "77cc ls again", "77cc result", "other ls", "other ls"]
    kept = there("m5-kept-import")                      # and nothing of it went off the hub
    assert {s: sorted(left[s] + kept[s]) for s in STREAMS} == everything_before
    scanned(scan, [r for r in (*words, *thoughts, *calls) if r["sid"] != FORK or not r.get("kind")])      # a later relic-scan does not have the calls any more
    anew(hub)
    assert push(e).returncode == 0 and nothing_of_it(hub) == [] and there("m5") == left


def came(text, sid, at, who="human"):
    """A message that came while the model was at work, as relic-scan has it when no request beside it says it too."""
    return {**row(text, sid, D + at), "type": f"queued_command/{who}"}


def test_a_message_that_came_while_the_model_was_at_work(world):
    """relic-scan has it once: in the listed session as a part of the next request, and in a fork, which takes no requests along, as it came. So no row of
    the two is the same, and the last one can be behind everything that they have in common. All of them stay that such a session has; those of others go."""
    e, src, scan, hub = world
    nobody(e, src)
    asks = f"The user sent a new message while you were working:\n{WORD} and one more thing\n\nThis is how it goes on"
    rows = [message(0, MAIN), message(0, FORK), {**row(asks, MAIN, D + "10:00:06.000Z"), "type": "api-request-blob"}, came(f"{WORD} and one more thing", FORK, "10:00:05.000Z"),
            came(f"{WORD} and the last thing", FORK, "10:00:20.000Z", "peer"), row("0f0f went on alone", FORK, D + "12:00:00.000Z"),
            row("hello", OTHER, D + "10:00:30.000Z"), came("other, and one more thing", OTHER, "10:00:31.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    sessions(scan, session(MAIN), session(FORK), session(OTHER))
    assert push(e).returncode == 0
    before = texts(hub / "relic5/parts/m5/text/2026-10.parquet")
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=1 text=5 " in r.stdout and "(3 rows)" in r.stderr, r.stdout + r.stderr
    left = texts(hub / "relic5/parts/m5/text/2026-10.parquet")
    assert left == ["0f0f went on alone", "hello", "other, and one more thing"]
    assert sorted(left + texts(hub / "relic5/parts/m5-kept-import/text/2026-10.parquet")) == before


def test_the_readings_of_the_times_at_which_it_was_sent_again(world):
    """A model that made a reading of a quarter hour has read the requests in it: the first one of a fork has the whole conversation, in the same words or
    in others, and a later one can have a part of it once more. What a fork sent beside that is its own. Each fork has a first one; one without a time is in
    no quarter hour."""
    e, src, scan, hub = world
    nobody(e, src)
    second = "2b2b2b2b-0000-4000-8000-000000000002"
    sent = lambda text, at, sid=FORK: {**row(text, sid, D + at), "type": "api-request-blob"}
    rows = [row(f"{WORD} one", s, D + "10:00:00.000Z") for s in (MAIN, FORK, second)] + [came(f"{WORD} and one more thing", FORK, "10:20:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z"),
            sent(f"{WORD} one, and what the fork asks", "12:00:00.000Z"), sent("what the fork asks", "13:00:00.000Z"), sent(f"{WORD} one", "14:00:00.000Z"), sent(f"{WORD} one", "15:00:00.000Z", OTHER), sent(f"{WORD} one, and what the second one asks", "16:00:00.000Z", second)]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, [*rows, {**sent(f"{WORD} one", "12:00:00.000Z"), "ts": None}])
    sessions(scan, session(MAIN), session(FORK), session(second), session(OTHER))
    units = {f"2026-10-15 {t} 15m": stays for t, stays in (("16:45-17:00", False), ("17:00-17:15", True), ("17:15-17:30", True), ("19:00-19:15", True), ("20:00-20:15", False), ("21:00-21:15", True), ("22:00-22:15", False),
                                                            ("23:00-23:15", True))}
    (src / "report/readings.jsonl").write_text("".join(reading(u, WORD if stays else "other") for u, stays in units.items()))
    listed(e)
    assert push(e).returncode == 0
    assert [json.loads(x)["unit"] for x in (hub / "relic5/readings/m5.jsonl").read_text().splitlines()] == [u for u, stays in units.items() if not stays]


@pytest.mark.parametrize("again", ["a word", "a call", "a message that came at work"])
def test_the_last_look_knows_what_was_sent_again(world, monkeypatch, again):
    e, src, scan, _ = world
    nobody(e, src)
    request = {**row(f"{WORD} again", FORK, D + "12:00:00.000Z"), **{"a word": {"type": "api-request-blob"}, "a call": {"kind": "call", "call_id": "toolu_1"}}.get(again, {"type": "queued_command/human"})}
    rows = [message(0, MAIN), message(0, FORK), {**row(f"{WORD} again", MAIN, D + "10:00:01.000Z"), "kind": "call", "call_id": "toolu_1"}, request, row("hello", OTHER, D + "10:00:30.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, rows)
    sessions(scan, session(MAIN), session(FORK, title=None), session(OTHER))
    real = skiplist.rows_of

    def blind(con, path, ids):
        own, copied, cols = real(con, path, ids)
        return own, copied if copied == "false" else f"(NOT {own} AND coalesce((sid, ts) IN (SELECT (sid, ts) FROM copies), false))", cols
    monkeypatch.setattr(skiplist, "rows_of", blind)
    with pytest.raises(skiplist.Stop, match="text/2026-10.parquet: 1 rows of a session that stays are still in it"):
        skiplist.view(["4c1d0e5f"], str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [])


@pytest.mark.parametrize("ids", [MAIN, MAIN[:8]])
@pytest.mark.parametrize("still", ["there", "gone", "gone, and nothing knows it"])
def test_a_fork_of_a_session_that_was_compacted(world, ids, still):
    """It has no line from before that, and what is behind it no scan has seen in the listed one. Only the summary says of which transcript it is one."""
    e, src, scan, hub = world
    nobody(e, src)
    mine = [message(i, MAIN) for i in range(5)] if still != "gone, and nothing knows it" else []
    said = f"This session is being continued from a previous conversation that ran out of context.\n{WORD} in short. An earlier summary: read the full transcript at: /p/{OTHER}.jsonl\n" \
           f"If you need specific details from before compaction, read the full transcript at: /home/x y/.claude/projects/-p/{{}}.jsonl\nContinue from where it left off."
    summary = [row(said.format(MAIN.upper()), FORK, D + "11:00:00.000Z"), row("HOMEBODIES after it", FORK, D + "11:01:00.000Z"), {**row(f"{WORD} in a request", FORK, D + "12:00:00.500Z"), "type": "api-request-blob"}]
    others = [row("0f0f went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z"),
              row(said.format(OTHER).replace(WORD, "other"), OTHER, D + "10:00:40.000Z"), row(f"what is read the full transcript at: /p/{MAIN}.jsonl", OTHER, D + "10:00:50.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [*mine, *summary, *others])
    theirs = [{**r, "sid": MAIN} for r in summary[:2]] if still == "there" else []
    scanned(scan, [*mine, *theirs, *summary, *others, {**summary[0], "sid": None}])
    sessions(scan, *([session(MAIN)] if still == "there" else []), session(FORK, title=f"{WORD} title"), session(OTHER))
    listed(e, ids + "\n")
    r = push(e)
    if still != "there":
        refused(r, f"nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). List them too: {FORK};")
        r = push(dict(e, RELIC5_SKIP_LOST=FORK))
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " unmatched=0 " in r.stdout and " forks=1 " in r.stdout and "session 0f0f0f0f has messages of a listed one" in r.stderr, r.stdout + r.stderr
    assert bool(nothing_of_it(hub, "HOMEBODIES")) == (still != "there")            # what the person has answered for
    assert {s for s, _ in json.load(open(known(e)))["held"][ids]["copies"]} == {FORK}
    assert len(texts(hub / "relic5/parts/m5/text/2026-10.parquet")) == 4 + (still != "there")


def test_a_fork_whose_messages_relic_scan_has_in_other_words(world):
    """Another release of relic-scan read it, and hides a key in another way. A fork has its parent's messages at their old times."""
    e, src, scan, hub = world
    nobody(e, src)
    rows = [row(f"{WORD} the key is [redacted:api-key]", MAIN, D + "10:00:00.000Z"), row(f"{WORD} the key is [redacted:token]", FORK, D + "10:00:00.000Z"),
            row(f"{WORD} same", MAIN, D + "10:00:01.000Z"), row(f"{WORD} same", FORK, D + "10:00:01.000Z"), row("alone", FORK, D + "12:00:00.000Z"),
            row("at the same moment, and no fork", OTHER, D + "10:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned_as_cut(src, scan)
    sessions(scan, session(MAIN), session(FORK), session(OTHER))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=1 text=4 " in r.stdout, r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["alone", "at the same moment, and no fork"]


def test_a_session_that_was_resumed_under_a_new_id(world):
    """An older Claude Code began its file with the lines of the old one as they were: relic-scan says that such a line stands in both."""
    e, src, scan, hub = world
    line = {**row(f"{WORD} one", MAIN, D + "10:00:00.000Z"), "sources": [f"t@x:/home/x/.claude/projects/-p/{s}.jsonl:1" for s in (MAIN, OTHER)]}
    scanned_as_cut(src, scan, line)
    sessions(scan, session(MAIN), session(CHILD, parent_sid=MAIN), session(GRANDCHILD, parent_sid=CHILD), session(OTHER, title=f"{WORD} title"))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and "session 77cc88dd has messages of a listed one" in r.stderr, r.stderr
    assert "hello" in texts(hub / "relic5/parts/m5/text/2026-10.parquet") and not (hub / "relic5/readings/sessions/m5.jsonl").read_text()


@pytest.mark.parametrize("on", [D + "11:00:00.000Z", "2026-11-01T01:00:00.000Z"])        # by then it can be another month
def test_a_session_that_carries_out_its_plan_is_named(world, on):
    e, src, scan, hub = world
    plan = "Implement the following plan:\n\nfirst this\n\nIf you need specific details from before exiting plan mode, read the full transcript at: /home/x/.claude/projects/-p/{}.jsonl"
    said = [row(plan.format(MAIN), OTHER, on), row(plan.format(OTHER), "0e0e0e0e-1111-4222-8333-444455556666", on)]
    parts(src, more=said if on.startswith(D) else [])
    if not on.startswith(D):
        pq(f"{src}/text/2026-11.parquet", COLS, said)
    scanned_as_cut(src, scan)
    listed(e)
    r = push(e)
    assert r.returncode == 0 and r.stderr.count("carries out what a listed one planned") == 1 and "session 77cc88dd carries out" in r.stderr and " plans=1\n" in r.stdout, r.stderr


@pytest.mark.parametrize("itself", [True, False])
def test_listing_the_ones_that_only_the_hub_knows_lets_it_through(world, itself):
    e, src, scan, hub = world
    assert push(e).returncode == 0
    if itself:                                         # nothing here knows the listed one either
        for s in STREAMS:
            pq(f"{src}/{s}/2026-10.parquet", COLS, [row("hello", OTHER, D + "10:00:30.000Z")])
        scanned_as_cut(src, scan)
    sessions(scan, *([] if itself else [session(MAIN)]), session(FORK), session(OTHER))
    listed(e)
    r = push(e)
    refused(r, "List them too: ")
    more = r.stderr.split("List them too: ")[1].split(";")[0].split()
    assert MAIN not in more and len(more) == 3 and "a9c4830000000001" in more
    listed(e, "\n".join([MAIN, *more]).replace("a9c4830000000001", "agent-a9c4830000000001") + "\n")        # as its file is called
    if itself:
        refused(push(e), "sessions that stay ")       # whoever is gone may have been forked
        e["RELIC5_SKIP_LOST"] = "2026-10"
    r = push(e)
    assert r.returncode == 0 and [p for p in nothing_of_it(hub / "relic5/parts/m5") if p.endswith(".parquet")] == [], r.stderr
    assert sorted(p.split("/", 3)[-1] for p in nothing_of_it(hub) if "parts/m5-kept-import" in p) == ["meta/sessions.parquet", *(f"{s}/2026-10.parquet" for s in STREAMS)]


@pytest.mark.parametrize("first,then", [(MAIN, FORK), (FORK, MAIN)])
def test_the_titles_of_a_fork_and_its_parent_listed_one_after_the_other(world, first, then):
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    assert push(e).returncode == 0
    for ids in (first, f"{first}\n{then}"):
        listed(e, ids + "\n")
        r = push(e)
        assert r.returncode == 0 and f" forks={2 - len(ids.split())} " in r.stdout, r.stdout      # one that is listed itself is not named as a copy
        got = dict(duckdb.sql(f"SELECT sid, title FROM read_parquet('{hub}/relic5/parts/m5-kept-import/meta/sessions.parquet')").fetchall())
        assert got == {MAIN: f"{WORD} title", FORK: f"{WORD} title (Branch)"}, ids


def test_the_vaults_of_two_sessions_listed_one_after_the_other(world):
    e, src, scan, hub = world
    vaults = [{"id": 1, "name": "neo", "path": "/w/neo/ψ"}, *({"id": n, "name": f"of {s[:2]}", "path": f"/tmp/{s}/scratchpad/ψ"} for n, s in ((2, MAIN), (3, OTHER)))]
    (scan / "meta/vaults.json").write_text(json.dumps({"vaults": vaults}))
    pq(f"{src}/vault/notes.parquet", COLS.replace("src_path, src_line BIGINT", "path, section, title"),
       [{**row(f"note {v['id']}", f"vault:{v['id']}", D + "10:00:00.000Z"), "path": f"{v['path']}/n.md"} for v in vaults])
    assert push(e).returncode == 0
    for ids in (MAIN, f"{MAIN}\n{OTHER}"):
        listed(e, ids + "\n")
        assert push(e).returncode == 0
    kept = hub / "relic5/parts/m5-kept-import"
    assert sorted(texts(kept / "vault/notes.parquet")) == ["note 2", "note 3"]
    assert json.load(open(kept / "meta/vaults.json"))["vaults"] == vaults and json.load(open(hub / "relic5/parts/m5/meta/vaults.json"))["vaults"] == vaults[:1]


def test_the_page_used_twice_on_one_day(world):
    """What the first use put into the attic stays there."""
    e, _, _, hub = world
    block = "".join(x + "\n" for x in page("IMPORT.md", "mv parts/m5-kept-import").splitlines() if not x.startswith("relic5 "))
    assert push(e).returncode == 0
    for ids in (MAIN, f"{MAIN}\n{OTHER}"):
        listed(e, ids + "\n")
        assert push(e).returncode == 0
        subprocess.run(["sh", "-c", block], env=dict(os.environ, HOME=str(hub)), check=True)
        time.sleep(1.1)
    got = [(hub / "relic5/attic" / d / "session-readings.jsonl").read_text() for d in sorted(os.listdir(hub / "relic5/attic"))]
    assert len(got) == 2 and MAIN in got[0] and OTHER in got[1] and MAIN not in got[1]


@pytest.mark.parametrize("shell", ["sh", "bash", "zsh", "dash", "ksh"])
def test_the_line_that_looks_for_an_old_push(tmp_path, shell):
    """It names the old ones and says nothing else, in every shell."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    line = re.search(r"^grep .*relic5-push.*$", page("IMPORT.md", "cp bin/relic5-push"), re.M)[0]
    for d, text in (("bin", "skip-sessions"), ("new", "skip-sessions"), ("old", "nothing of it")):
        (tmp_path / d).mkdir()
        (tmp_path / d / "relic5-push").write_text(f"#!/bin/sh\n# {text}\n")
        (tmp_path / d / "relic5-push").chmod(0o755)
    for path, want in (([], []), (["new"], []), (["old"], ["old"]), (["new", "old"], ["old"])):
        r = subprocess.run([shell, "-c", line], cwd=tmp_path, env={"PATH": ":".join([*(str(tmp_path / d) for d in path), "/usr/bin", "/bin"])}, capture_output=True, text=True)
        assert (r.stdout.split(), r.stderr) == ([str(tmp_path / d / "relic5-push") for d in want], ""), path


@pytest.mark.parametrize("word,says", [("decafbad", "best all of it"), ("20261015", "best all of it"), ("4c1d0e5", "at least its first 8 characters"), ("agent-builder", "best all of it")])
def test_what_it_says_about_too_short_an_id(world, word, says):
    e, *_ = world
    listed(e, word + "\n")
    refused(push(e), says)
    assert skiplist.read_list(listed(e, "decafbad-1\nagent-abcdefa\n")) == ["decafbad-1", "agent-abcdefa"]       # a subagent can have only letters


@pytest.mark.parametrize("told_by", ["relic-scan", "a part"])
def test_a_quarter_hour_of_a_deleted_session_is_remembered(world, told_by):
    """Its part is gone, and relic-scan began anew: the readings of the time in which it wrote are held back all the same."""
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} late", MAIN, D + "15:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    scanned_as_cut(src, scan)
    listed(e)
    if told_by == "a part":                              # relic-scan's month was lost before
        os.remove(scan / "2026-10.parquet")
        refused(push(e), "relic-scan has no 2026-10 in")
        e["RELIC5_SKIP_LOST"] = "2026-10"
    assert push(e).returncode == 0 and of(hub, MAIN) == []
    e.pop("RELIC5_SKIP_LOST", None)
    for s in STREAMS:
        os.remove(src / f"{s}/2026-10.parquet")
    scanned(scan, [row("hello", OTHER, D + "10:00:30.000Z")])
    sessions(scan, session(OTHER))
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 22:00-22:15 15m", f"{WORD} quarter") + reading("2026-10-14 day", "the day before"))
    anew(hub)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert len((hub / "relic5/readings/m5.jsonl").read_text().splitlines()) == 1
    # and it is that session's: with only another one on the list the reading may go
    listed(e, f"{MAIN}\n{OTHER}\n")
    assert push(e).returncode == 0
    listed(e, f"{OTHER}\n")
    assert push(e).returncode == 0 and "quarter" in (hub / "relic5/readings/m5.jsonl").read_text()


def test_a_push_that_stopped_has_noted_who_is_held_back(world):
    """It stops for want of a month. Until the next one, what tied the session to the listed one is gone."""
    e, src, scan, hub = world
    in_its_scratchpad(e, src, scan)
    month = (scan / "2026-10.parquet").read_bytes()
    os.remove(scan / "2026-10.parquet")
    listed(e)
    refused(push(e), "relic-scan has no")
    (scan / "2026-10.parquet").write_bytes(month)
    sessions(scan, session(OTHER))
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and "unmatched=0 sessions=1 " in r.stdout, r.stderr


def test_a_month_that_only_the_parts_know(world):
    e, src, scan, hub = world
    pq(f"{src}/text/2026-08.parquet", COLS, [row(f"{WORD} in august", MAIN, "2026-08-20T10:00:00.000Z"), row("august", OTHER, "2026-08-20T10:00:00.000Z")])
    listed(e)
    refused(push(e), "relic-scan has no 2026-08 in")
    for word in ("2026-08", ""):
        r = push(dict(e, RELIC5_SKIP_LOST=word))
        assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-08.parquet") == ["august"], r.stderr


def test_a_fork_of_a_fork_after_the_first_transcript_is_deleted(world):
    """relic-scan began anew without the listed one. What the first fork has of it is known, so the same messages in another fork are its too.
    That one a push has not seen yet: whether it was made of the first, or of the listed one later on, nobody can say."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    listed(e)
    assert push(e).returncode == 0
    began_anew(src, scan, "1f1f1f1f-1111-4222-8333-444455556666", FORK)
    anew(hub)
    refused(push(e), "List them too: 1f1f1f1f-1111-4222-8333-444455556666;")
    r = push(dict(e, RELIC5_SKIP_LOST="1f1f1f1f"))
    assert r.returncode == 0 and nothing_of_it(hub) == [] and " forks=2 " in r.stdout, r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["0f0f went on alone", "1f1f went on alone", "hello"]
    assert re.findall(r"session (\w{8}) has messages of a listed one", r.stderr) == ["0f0f0f0f", "1f1f1f1f"]


def test_a_copy_of_a_line_that_only_its_path_ties_to_the_list(world):
    """Only a subagent is listed: its lines have the id of the session that it worked for. Later only the fork's copy of one is left."""
    e, src, scan, hub = world
    nobody(e, src)
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 16:45-17:00 15m", "before") + reading("2026-10-15 17:00-17:15 15m", f"{WORD} quarter"))
    its = row(f"{WORD} of the subagent", MAIN, D + "10:00:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-a9c4830000000001.jsonl")
    copy, rest = row(its["text"], FORK, its["ts"]), [row("alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [its, copy, *rest])
    scanned_as_cut(src, scan)
    sessions(scan, session(MAIN), session("a9c4830000000001", parent_sid=MAIN), session(FORK), session(OTHER))
    listed(e, "agent-a9c4830000000001\n")
    for left in ([its, copy], [copy]):
        pq(f"{src}/text/2026-10.parquet", COLS, [*left, *rest])
        r = push(e)
        assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["alone", "hello"], r.stderr
        assert re.findall(r"session (\w{8}) has messages of a listed one", r.stderr) == ["0f0f0f0f"]      # and not the one that it worked for
        assert (hub / "relic5/readings/m5.jsonl").read_text() == reading("2026-10-15 16:45-17:00 15m", "before")        # it wrote at 17:00 in Bangkok


@pytest.mark.parametrize("left", ["the fork's copy", "nothing"])
def test_a_subagent_was_listed_together_with_its_session(world, left):
    """The session goes off the list, the subagent stays on it, and its transcript is gone by then. While both were listed, its line was the session's as well."""
    e, src, scan, hub = world
    nobody(e, src)
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 16:45-17:00 15m", "before") + reading("2026-10-15 17:00-17:15 15m", f"{WORD} quarter"))
    agent = "a9c4830000000001"
    its = row(f"{WORD} of the subagent", MAIN, D + "10:00:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-{agent}.jsonl")
    copy = row(its["text"], FORK, its["ts"])
    rest = [row("alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z"), row("its session", MAIN, D + "11:00:00.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [its, copy, *rest])
    scanned_as_cut(src, scan)
    sessions(scan, session(MAIN, title="fine"), session(agent, parent_sid=MAIN), session(FORK), session(OTHER))
    listed(e, f"{MAIN}\nagent-{agent}\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["alone", "hello"], r.stderr
    anew(hub)
    pq(f"{src}/text/2026-10.parquet", COLS, [copy, *rest] if left == "the fork's copy" else rest)
    if left == "nothing":                                # (is only the fork's copy left, then relic-scan has lost that too: it has it in the parts alone)
        scanned_as_cut(src, scan)
    else:
        scanned(scan, rest)
    sessions(scan, session(MAIN, title="fine"), session(FORK), session(OTHER))
    listed(e, f"agent-{agent}\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["alone", "hello", "its session"], r.stdout + r.stderr
    assert (hub / "relic5/readings/m5.jsonl").read_text() == reading("2026-10-15 16:45-17:00 15m", "before")
    assert re.findall(r"session (\w{8}) has messages of a listed one", r.stderr) == ["0f0f0f0f"]          # and not its session, which goes with its title
    assert duckdb.sql(f"SELECT title FROM '{hub}/relic5/parts/m5/meta/sessions.parquet' WHERE sid = '{MAIN}'").fetchall() == [("fine",)]


def test_a_month_on_the_hub_with_fewer_columns(world):
    """From an extractor that did not cut a long message into pieces yet. Its rows are put aside as they are, and those of the next month file with them."""
    e, src, _, hub = world
    short = COLS.replace(" chunk BIGINT,", "")
    pq(f"{src}/text/2026-10.parquet", short, [row(f"{WORD} once", MAIN, D + "10:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    assert push(e).returncode == 0
    listed(e)
    assert push(e).returncode == 0 and texts(hub / "relic5/parts/m5-kept-import/text/2026-10.parquet") == [f"{WORD} once"]
    os.remove(e["HOME"] + "/.config/relic5/skip-sessions")
    long = [row(f"{WORD} long {n}", MAIN, D + "10:01:00.000Z", n=n) for n in (0, 1)]
    pq(f"{src}/text/2026-10.parquet", COLS, [*({**x, "msgkey": "m-long"} for x in long), row("hello", OTHER, D + "10:00:30.000Z")])
    assert push(e).returncode == 0
    listed(e)
    r = push(e)
    assert r.returncode == 0 and "hub keeps      text=2 " in r.stdout, r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5-kept-import/text/2026-10.parquet") == [f"{WORD} long 0", f"{WORD} long 1", f"{WORD} once"]
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"]


def test_parts_without_a_key_tie_nobody_by_the_time_alone(world):
    """Who never embeds has none. Two sessions that said another thing at the same moment have nothing of each other."""
    e, src, scan, hub = world
    nobody(e, src)
    rows = [{**row(t, s, D + "10:00:00.000Z"), "key": None} for t, s in ((f"{WORD} one", MAIN), (f"{WORD} one", FORK), ("hello", OTHER))]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned(scan, [rows[0]])                               # so that only the parts tell of the fork
    sessions(scan, session(MAIN), session(FORK), session(OTHER))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and " forks=1 text=2 " in r.stdout and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stdout + r.stderr


def test_a_line_of_the_hubs_table_without_an_id(world):
    """It says the listed id and has none of its own: nobody can list it, so it stops no push. It is put aside like the others."""
    e, _, scan, hub = world
    sessions(scan, session(MAIN), session("", title=WORD, cwd=f"/tmp/{MAIN}/scratchpad"), session("a9c4830000000001", parent_sid=MAIN), session(CHILD, parent_sid=MAIN),
             session(GRANDCHILD, parent_sid=CHILD), session(FORK), session(OTHER))
    assert push(e).returncode == 0
    listed(e)
    r = push(e)
    assert r.returncode == 0 and WORD not in (hub / "relic5/parts/m5/meta/sessions.parquet").read_bytes().decode("latin-1"), r.stderr
    assert duckdb.sql(f"SELECT count(*) FROM '{hub}/relic5/parts/m5-kept-import/meta/sessions.parquet' WHERE sid = ''").fetchone() == (1,)


@pytest.mark.parametrize("went_on", [True, False])
@pytest.mark.parametrize("first", ["the listed one", "the old one"])
def test_only_the_session_that_was_resumed_from_an_old_one_is_listed(world, first, went_on):
    """Its file, as an older Claude Code made it, begins with the lines of the old one. relic-scan has one row of such a line, and it names either file.
    The lines that stand in both stay here, and the old session is named. The rest of that is its own."""
    e, src, scan, hub = world
    nobody(e, src)
    old, new = (f"{c * 8}-1111-4222-8333-444455556666" for c in ("ef" if first == "the old one" else "fe"))
    at = {s: f"/home/x/.claude/projects/-p/{s}.jsonl" for s in (old, new)}
    both = [{**row(f"{WORD} {n}", old, f"{D}10:0{n}:00.000Z", min(at.values())), "sources": [f"t@x:{at[s]}:{n}" for s in sorted(at)]} for n in (1, 2)]
    rows = [*both, *([row(f"{WORD} 3", new, D + "10:03:00.000Z", at[new])] if went_on else []), row("the old one went on", old, D + "11:00:00.000Z", at[old]),
            row("its subagent", old, D + "11:01:00.000Z", at[old].replace(".jsonl", "/subagents/agent-a5.jsonl")), row("hello", OTHER, D + "10:00:30.000Z")]
    pq(f"{src}/text/2026-10.parquet", COLS, [{k: v for k, v in r.items() if k != "sources"} for r in rows])
    scanned(scan, rows)
    sessions(scan, session(old), *([session(new, title=WORD)] if went_on else []), session("a5", parent_sid=old), session(OTHER))     # (else nothing but the file has its id)
    listed(e, new + "\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello", "its subagent", "the old one went on"]
    assert f" unmatched=0 sessions={1 if went_on else 0} forks=1 text={3 if went_on else 2} " in r.stdout and f"session {old[:8]} has messages of a listed one" in r.stderr


@pytest.mark.parametrize("both", [False, True])
def test_a_resumed_session_begins_with_lines_of_the_month_before(world, both):
    """The listed one wrote nothing itself in that month. Its file begins with what the old one wrote there (and in this month: `both`), so those lines stay here too."""
    e, src, scan, hub = world
    nobody(e, src)
    old, new = "0a0a0a0a-1111-4222-8333-444455556666", "0b0b0b0b-1111-4222-8333-444455556666"
    at = lambda s: f"/home/x/.claude/projects/-p/{s}.jsonl"    # noqa: E731
    before = [{**row(f"{WORD} {n}", old, f"2026-09-30T10:0{n}:00.000Z", at(old)), "sources": [f"t@x:{at(s)}:{n}" for s in (old, new)]} for n in (1, 2)]
    before.append(row("the old one went on", old, "2026-09-30T11:00:00.000Z", at(old)))
    after = [row(f"{WORD} 3", new, D + "10:03:00.000Z", at(new)), row("hello", OTHER, D + "10:00:30.000Z")]
    after += [{**row(f"{WORD} 2b", old, D + "10:02:00.000Z", at(old)), "sources": [f"t@x:{at(s)}:9" for s in (old, new)]}] if both else []
    pq(f"{src}/text/2026-09.parquet", COLS, [{k: v for k, v in r.items() if k != "sources"} for r in before])
    pq(f"{src}/text/2026-10.parquet", COLS, [{k: v for k, v in r.items() if k != "sources"} for r in after])
    scanned(scan, before, "2026-09")
    scanned(scan, after)
    sessions(scan, session(old, months=["2026-09", "2026-10"][:1 + both]), session(new, title=WORD, months=["2026-09", "2026-10"]), session(OTHER))
    listed(e, new + "\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and f" sessions=1 forks=1 text={3 + both} " in r.stdout, r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-09.parquet") == ["the old one went on"] and "session 0a0a0a0a has messages of a listed one" in r.stderr


@pytest.mark.parametrize("by", ["session", "file"])
def test_a_file_that_is_called_otherwise_than_its_session(world, by):
    """Of another tool than Claude Code: one file, one session, each with an id of its own. Either of the two names all of it, and it is nobody's fork."""
    e, src, scan, hub = world
    nobody(e, src)
    ids = {"session": "5e5e5e5e-1111-4222-8333-444455556666", "file": "6f6f6f6f-1111-4222-8333-444455556666"}
    pq(f"{src}/text/2026-10.parquet", COLS, [{**row(f"{WORD} {n}", ids["session"], f"{D}10:0{n}:00.000Z", f"/home/x/.other/chat-{ids['file']}.json"), "engine": "other"} for n in range(3)] + [row("hello", OTHER, D + "11:00:00.000Z")])
    scanned_as_cut(src, scan)
    sessions(scan, session(ids["session"], engine="other", title=WORD, base="chat.json"), session(OTHER))
    listed(e, ids[by] + "\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr
    assert " unmatched=0 sessions=1 forks=0 text=3 " in r.stdout


def test_a_month_that_only_the_hub_has_is_named(world):
    """A part that was taken away here stays on the hub. No push replaces it, so nothing of it is put aside: a person has to know that."""
    e, src, _, hub = world
    pq(f"{src}/text/2026-08.parquet", COLS, [row("august", OTHER, "2026-08-20T10:00:00.000Z")])       # (nothing of it in that one)
    assert push(e).returncode == 0
    os.remove(src / "text/2026-10.parquet")
    os.remove(src / "text/2026-08.parquet")
    listed(e)
    r = push(e)
    line = "hub also has   text/2026-10.parquet=6: rows of theirs in files that this machine does not have any more. They stay where they are"
    assert r.returncode == 0 and line in r.stdout.splitlines() and "hub keeps      thinking=1 tools=1 sessions=5 " in r.stdout, r.stdout
    assert len(texts(hub / "relic5/parts/m5/text/2026-10.parquet")) == 9


def test_a_vault_note_that_names_the_session_stays(world):
    """A retrospective says which session wrote it. It is judged like a memory note, and all of it stays."""
    e, src, _, hub = world
    vault = COLS.replace("src_path, src_line BIGINT", "path, section, title")
    note = lambda n, text, chunk=0, ts="2026-10-01T10:00:00.000Z", **more: {**row(text, "vault:1", ts, n=chunk), "msgkey": f"n-{n}", "path": f"/w/neo/\u03c8/{n}.md", **more}    # noqa: E731
    fine = [note("d", "commit 4c1d0e5fa of another thing"), note("e", "agent-b9c4830000000001 is somebody else's")]
    notes = [note("a", f"session: {MAIN}"), note("a", f"{WORD}: how it went", 1), note("b", f"{WORD} by its subagent agent-a9c4830000000001"), note("c", f"{WORD} (4c1d0e5f)"), *fine]
    notes += [note(f"r-{MAIN[:8]}", f"{WORD}: only its path says it"), note(f"r-{MAIN}", f"{WORD}: and says all of it", ts="2026-10-14T03:00:00.000Z")]
    pq(f"{src}/vault/notes.parquet", vault, [*notes[1:], note("a", "as it was once", msgkey="n-a0")])
    assert push(e).returncode == 0
    pq(f"{src}/vault/notes.parquet", vault, notes)
    listed(e, MAIN + "\n")
    r = push(e)
    assert r.returncode == 0 and " vault=6 " in r.stdout and " vault=6 " in r.stdout.split("hub keeps")[1], r.stdout + r.stderr
    assert texts(hub / "relic5/parts/m5/vault/notes.parquet") == sorted(x["text"] for x in fine)
    assert texts(hub / "relic5/parts/m5-kept-import/vault/notes.parquet") == sorted(["as it was once", *(x["text"] for x in notes[1:] if x not in fine)])
    assert "readings=0" not in r.stdout and '"day before"' not in r.stdout                        # its time holds no reading back
    assert "the day before" in (hub / "relic5/readings/m5.jsonl").read_text()


def test_a_push_never_asks(world):
    """A memory note that nobody may write to: its copy in the view goes when the list does, also on a terminal."""
    e, _, _, hub = world
    note = home_of(e, hub) / ".claude/projects/-p/memory/other.md"
    note.chmod(0o444)
    p = listed(e)
    assert push(e).returncode == 0
    os.remove(p)
    ours, theirs = os.openpty()
    try:
        r = subprocess.run(["bin/relic5-push"], env=e, stdin=theirs, capture_output=True, text=True, timeout=60)
    finally:
        os.close(ours)
        os.close(theirs)
    assert r.returncode == 0 and "override" not in r.stderr and not (home_of(e, hub) / ".relic-extract/.push").exists()
