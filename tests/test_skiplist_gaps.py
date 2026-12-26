"""The gaps that an independent check found in the skip list before it was merged: something of a listed session went to the hub,
something that was there went off it, or a push was refused for no reason. Same made-up world as in test_skiplist.py."""
import json, os, re, shutil, subprocess

import duckdb
import pytest

from relic5 import fts, names, readings, skiplist
from relic5.parts import Parts
from relic5.query import Relic5
from relic5.status import status
from test_skiplist import (CHILD, COLS, FORK, MAIN, OTHER, PUSH, TABLE, WORD, everything, listed, parts, pq, push, reading, row, scanned, scanned_as_cut, table, texts, world)  # noqa: F401

D = "2026-10-15T"
CODEX = "019ab111-2222-7333-8444-55556666777"     # and a digit


def nothing_of_it(hub, word=WORD):
    return [p for p, t in everything(hub).items() if word in t]


def refused(r, why):
    """The reason is the last thing it says: the import shows only that line."""
    last = r.stderr.strip().splitlines()[-1]
    assert r.returncode == 2 and why in last and "nothing was sent" in last, (r.returncode, r.stderr)


def session(sid, **more):
    return {"sid": sid, "base": f"{sid}.jsonl", "tier": "main", "engine": "claude", "proj": "-p", "title": "t", "cwd": "/p", "copies": 1, "n_rows": 3,
            "text_rows": 3, "text_msgs": 3, "first_ts": D + "10:00:00.000Z", "last_ts": D + "10:30:00.000Z", "months": ["2026-10"], **more}


def sessions(scan, *rows):
    """The table as relic-scan has it now, with the months of each; and those months."""
    pq(f"{scan}/meta/sessions.parquet", TABLE + ", months VARCHAR[]", rows)
    if not os.path.exists(f"{scan}/2026-10.parquet"):
        scanned(scan, [])


def nobody(e, src):
    """The made-up world without MAIN and what is of it."""
    for p in (src / "thinking/2026-10.parquet", src / "tools/2026-10.parquet", src / "report/readings.jsonl", src / "report/session-readings.jsonl"):
        p.unlink()
    for n in ("home[1].md", "MEMORY.md"):
        os.remove(f"{e['HOME']}/.claude/projects/-p/memory/{n}")


def message(i, sid, word=WORD):
    return {**row(f"{word} message {i}", sid, f"{D}10:{i:02d}:00.000Z"), "msgkey": f"m{i}"}      # the same message, the same msgkey


def forked(src, scan, parent, fork, word=WORD):
    """A fork as relic-extract cuts it by default: of a message that both have it keeps one row, with the id of either."""
    own = row("the fork went on alone", fork, D + "12:00:00.000Z")
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, fork if i % 3 else parent, word) for i in range(9)] + [own, row("hello", OTHER, D + "10:00:30.000Z")])
    scanned(scan, [message(i, s, word) for i in range(9) for s in (parent, fork)] + [own, row("hello", OTHER, D + "10:00:30.000Z")])
    for s in ("thinking", "tools"):
        os.remove(f"{src}/{s}/2026-10.parquet")
    sessions(scan, session(parent, title=f"{word} title"), session(fork, title=f"{word} title (Branch)"), session(OTHER))
    scanned(scan, [], "2026-09")


def of(hub, sid):
    """The messages of a session that the hub has, wherever they lie."""
    return sorted(t for t, in duckdb.sql(f"SELECT DISTINCT text FROM read_parquet('{hub}/relic5/parts/*/text/*.parquet') WHERE sid = '{sid}'").fetchall())


def test_a_fork_whose_row_was_kept_in_place_of_the_listed_ones(world):
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    with open(src / "report/session-readings.jsonl", "a") as f:        # a model read the fork as a whole, with all that it took along
        f.write(json.dumps({"sid": FORK, "model": "m", "at": "x", "answer": {"focus": f"{WORD} in the reading of the fork"}}) + "\n")
    push(e)
    listed(e)
    (hub / "relic5").rename(hub / "before")
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert [p for p in nothing_of_it(hub) if not p.startswith("before/")] == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello", "the fork went on alone"]
    assert "session 0f0f0f0f has messages of a listed one (a fork?). They stay here too (6 rows)" in r.stderr
    # what the hub knew of the fork's name it still knows, also after another push
    (hub / "relic5").rename(hub / "apart")
    (hub / "before").rename(hub / "relic5")
    for _ in range(2):
        sessions(scan, session(MAIN, title=WORD), session(FORK, title=f"{WORD} title (Branch)", n_rows=4), session(OTHER))
        assert push(e).returncode == 0
        got = dict(duckdb.sql(f"SELECT sid, title FROM read_parquet('{hub}/relic5/parts/m5-kept-import/meta/sessions.parquet')").fetchall())
        assert got == {MAIN: f"{WORD} title", FORK: f"{WORD} title (Branch)"}
    (hub / "relic5").rename(hub / "after")
    (hub / "apart").rename(hub / "relic5")
    # a session that nothing here knows (its rows and its line in the table are gone) may be one under the listed one: its reading stays too
    assert [json.loads(x)["sid"] for x in open(hub / "relic5/readings/sessions/m5.jsonl")] == [OTHER]
    # it is named also when all rows of theirs have the listed one's id
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, MAIN) for i in range(9)])
    assert "session 0f0f0f0f has messages of a listed one (a fork?). They stay here too (0 rows)" in push(e).stderr


def test_a_listed_fork_takes_nothing_of_its_parent_off_the_hub(world):
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, MAIN) for i in range(9)])
    assert push(e).returncode == 0
    had = of(hub, MAIN)
    assert len(had) == 9
    forked(src, scan, MAIN, FORK)                      # now somebody forks it, and only the fork is listed
    listed(e, FORK + "\n")
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert of(hub, MAIN) == had and "the fork went on alone" not in of(hub, FORK)


def test_the_hub_keeps_what_the_view_leaves_out_whoever_it_is_of(world):
    """Nobody can tell the machine that its parent has these too: relic-scan has lost that one, and there is one row of each message. The hub has them as the parent's."""
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, MAIN) for i in range(9)])
    assert push(e).returncode == 0
    had = of(hub, MAIN)
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, FORK if i % 2 else MAIN) for i in range(9)])
    scanned(scan, [message(i, FORK) for i in range(9)])
    listed(e, FORK + "\n")
    r = push(e)
    assert r.returncode == 0 and "has messages of a listed one" not in r.stderr and "hub keeps      text=4" in r.stdout, r.stderr
    assert of(hub, MAIN) == had and len(had) == 9 and len(texts(hub / "relic5/parts/m5/text/2026-10.parquet")) == 5


def test_the_parent_listed_first_and_the_fork_later(world):
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [message(i, MAIN) for i in range(9)])
    push(e)
    listed(e)
    assert push(e).returncode == 0
    had = of(hub, MAIN)
    forked(src, scan, MAIN, FORK)
    os.remove(os.path.join(e["HOME"], ".config/relic5/skip-sessions"))
    assert push(e).returncode == 0                     # the fork's rows come
    listed(e, f"{MAIN}\n{FORK}\n")
    assert push(e).returncode == 0
    assert of(hub, MAIN) == had and len(had) == 9 and len(of(hub, FORK)) == 7


def test_two_empty_rows_at_the_same_time_make_no_fork(world):
    e, src, scan, hub = world
    at = D + "10:00:00.000Z"
    sessions(scan, session(MAIN), session(OTHER))
    parts(src, more=[row("at the same millisecond", OTHER, at)])
    scanned_as_cut(src, scan, *({"sid": s, "ts": at, "text": ""} for s in (MAIN, OTHER)))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and "session 77cc88dd has" not in r.stderr, r.stderr
    assert "at the same millisecond" in texts(hub / "relic5/parts/m5/text/2026-10.parquet")


def test_only_a_subagent_is_listed(world):
    """Its rows have its parent's id, and the parent was not listed."""
    e, src, scan, hub = world
    agent = "a9c4830000000001"
    parts(src, more=[row("of the agent", MAIN, D + "10:30:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-{agent}.jsonl")])
    note = type(hub)(e["HOME"]) / ".claude/projects/-q/memory/n.md"
    note.write_text(f"what agent-{agent} found\n")
    listed(e, agent + "\n")
    r = push(e)
    assert r.returncode == 0 and "unmatched=0 sessions=1 forks=0 text=1 thinking=0 tools=0 notes=2" in r.stdout, r.stdout + r.stderr
    there = texts(hub / "relic5/parts/m5/text/2026-10.parquet")
    assert "of the agent" not in there and f"{WORD} one" in there and f"{WORD} by its subagent" in there


def test_a_subagent_that_only_a_path_names(world):
    """The session table has no line of it."""
    e, src, _, hub = world
    parts(src, more=[row("of the agent", MAIN, D + "10:30:00.000Z", f"/home/x/.claude/projects/-p/{MAIN}/subagents/agent-b7d2940000000002.jsonl")])
    listed(e, "b7d2940000000002\n")
    r = push(e)
    assert r.returncode == 0 and "unmatched=0" in r.stdout and " text=1 " in r.stdout, r.stdout + r.stderr
    assert "of the agent" not in texts(hub / "relic5/parts/m5/text/2026-10.parquet")


def test_a_note_about_a_subagent_of_a_listed_one(world):
    """It has neither the listed id nor the subagent's as a word of its own: agent-<id>."""
    e, _, _, hub = world
    home = type(hub)(e["HOME"]) / ".claude/projects/-q/memory"
    (home / "about.md").write_text("what agent-a9c4830000000001 found\n")
    (home / "fine.md").write_text("what agent-c9c4830000000009 found\n")
    listed(e)
    assert push(e).returncode == 0
    sent = {p.name for p in (hub / "relic5/parts/m5/memory").rglob("*.md")}
    assert "about.md" not in sent and "fine.md" in sent, sent


def rollout(home, n, zst=False, **payload):
    sid = f"{CODEX}{n}"
    p = home / f".codex/sessions/2026/10/15/rollout-2026-10-15T10-00-00-{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    head = json.dumps({"timestamp": D + "10:00:00.000Z", "type": "session_meta", "payload": {"id": sid, "cwd": "/w", **payload}})
    if zst:
        duckdb.sql(f"SELECT '{head}' AS l").write_csv(f"{p}.zst", header=False, quotechar="", escapechar="", sep="\x01", compression="zstd")
    else:
        p.write_text(head + "\n")
    return sid, f"{p}.zst" if zst == "named" else str(p)


@pytest.mark.parametrize("how", ["an older codex", "packed", "of a fork that is gone", "without its own first line", "its second line is half written"])
def test_a_codex_fork_that_says_it_behind_its_own_line(world, how):
    """A fork's file begins with its own first line, and then comes the whole old session, its first line as well. An older Codex wrote no forked_from_id.
    A file that lost its own first line begins with the old one's."""
    e, src, scan, hub = world
    home = type(hub)(e["HOME"])
    nobody(e, src)
    (one, p1), (fork, p2), (other, p3) = rollout(home, 1), rollout(home, 2), rollout(home, 3)
    lines = [open(p2).read(), open(p1).read(), json.dumps({"type": "turn_context", "payload": {"cwd": "/w"}}) + "\n"]
    with open(p3, "a") as f:                             # it only speaks of the listed one
        f.write(json.dumps({"type": "event_msg", "payload": {"type": "session_meta", "id": one}}) + "\n")
    if how == "without its own first line":
        lines.pop(0)
    if how == "of a fork that is gone":
        lines.insert(1, lines[1].replace(one, f"{CODEX}9"))
    if how == "its second line is half written":
        lines = [lines[0].replace('"cwd"', f'"forked_from_id": "{one}", "cwd"'), lines[1][:60]]
    with open(p2, "w") as f:
        f.writelines(lines)
    if how == "packed":
        duckdb.sql(f"COPY (SELECT * FROM read_csv('{p2}', columns={{'l': 'VARCHAR'}}, sep='\x01', quote='', escape='', header=false)) TO '{p2}.zst' (FORMAT csv, HEADER false, DELIMITER '\x01', QUOTE '', ESCAPE '', COMPRESSION zstd)")
        os.remove(p2)
        p2 += ".zst"
    rows = [{**row(t, sid, D + f"1{n}:00:00.000Z", p), "engine": "codex"} for n, (t, sid, p) in enumerate(((WORD, one, p1), (f"{WORD} again", fork, p2), ("hello", other, p3)))]
    pq(f"{src}/text/2026-10.parquet", COLS, rows)
    scanned_as_cut(src, scan)
    sessions(scan, *(session(s, engine="codex", title=t) for s, t in ((one, WORD), (fork, WORD), (other, "fine"))))
    listed(e, one + "\n")
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello"], r.stderr
    assert " sessions=2 forks=0 " in r.stdout and "unclear=" not in r.stdout, r.stdout


def test_a_codex_session_says_in_its_first_line_where_it_comes_from(world):
    e, src, scan, hub = world
    home = type(hub)(e["HOME"])
    nobody(e, src)
    under = lambda n: {"source": {"subagent": {"thread_spawn": {"parent_thread_id": f"{CODEX}{n}", "depth": 1}}}}    # noqa: E731
    # a fork, a sub-agent, one of its own in a packed file, and one in a file that was packed after its rows were cut
    files = [rollout(home, 0), rollout(home, 1, forked_from_id=f"{CODEX}0"), rollout(home, 2, **under(0)), rollout(home, 3, "named", **under(2)), rollout(home, 4, True, **under(1)),
             rollout(home, 5), (f"{CODEX}6", str(home / "gone.jsonl")), (f"{CODEX}7", str(home / "old.jsonl"))]
    (home / "old.jsonl").write_text(json.dumps({"id": f"{CODEX}7", "timestamp": D + "10:00:00.000Z", "instructions": None}) + "\n")
    pq(f"{src}/text/2026-10.parquet", COLS, [{**row(f"{WORD} {n}" if n < 5 else f"not of it {n}", sid, f"{D}1{n}:00:00.000Z", p), "engine": "codex"} for n, (sid, p) in enumerate(files)])
    scanned_as_cut(src, scan)
    sessions(scan, *[session(sid, engine="codex", title=WORD if n < 5 else "fine") for n, (sid, _) in enumerate(files)])
    listed(e, f"{CODEX}0\n")
    r = push(e)
    assert r.returncode == 0, r.stderr
    assert nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 5", "not of it 6", "not of it 7"]
    assert "sessions=5 forks=0 text=5" in r.stdout and " unclear=1\n" in r.stdout and "1 Codex transcripts are gone, " in r.stderr


def in_a_project(src, scan, n):
    """n sessions of somebody else, in the folder of a project that is called project42."""
    rows = [row(f"t{i}", f"s{i:07d}-x", D + "10:00:00.000Z", f"/home/x/project42/{i}.jsonl") for i in range(n)]
    pq(f"{src}/tools/2026-10.parquet", COLS, [row(f"{WORD} result", MAIN, D + "10:00:20.000Z"), *rows])
    return [r["text"] for r in rows]


@pytest.mark.parametrize("wrong", ["4c1d0e5f\nproject42\n", "project42\n"])
def test_a_push_that_was_refused_leaves_nothing_for_the_next_one(world, wrong):
    e, src, scan, hub = world
    others = in_a_project(src, scan, 30)
    listed(e)
    assert push(e).returncode == 0
    there = hub / "relic5/parts/m5/tools/2026-10.parquet"
    assert texts(there) == sorted(others)
    listed(e, wrong)                                     # a wrong word on the list
    refused(push(e, "-n"), "'project42' is in the path of 30 sessions, and it is the id of none")
    listed(e)
    assert push(e).returncode == 0 and texts(there) == sorted(others)


def test_a_view_that_did_not_come_to_its_end_is_built_again(world, monkeypatch):
    """Whatever stops it: here the last look, after every file was written for another list."""
    e, src, scan, _ = world
    build = lambda ids: skiplist.view(ids, str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [])    # noqa: E731
    build(["4c1d0e5f"])
    with monkeypatch.context() as m:
        m.setattr(skiplist.View, "check", lambda self: (_ for _ in ()).throw(skiplist.Stop("no")))
        with pytest.raises(skiplist.Stop):
            build(["4c1d0e5f", "77cc88dd"])
    build(["4c1d0e5f"])
    assert "hello" in texts(src / ".push/text/2026-10.parquet")


def test_a_row_too_few_stops_the_push_as_well(world, monkeypatch):
    e, src, scan, _ = world
    real = skiplist.write_parquet
    monkeypatch.setattr(skiplist, "write_parquet", lambda con, sql, dst, sure=None: real(con, sql + " AND text <> 'hello'" if "/text/" in dst else sql, dst, sure))
    with pytest.raises(skiplist.Stop, match="text/2026-10.parquet: 2 rows are to go, and there should be 3"):
        skiplist.view(["4c1d0e5f"], str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [])


@pytest.mark.parametrize("entry,more", [
    (f"rollout-2026-10-15t10-00-00-{CODEX}0", {"base": f"rollout-2026-10-15T10-00-00-{CODEX}0.jsonl"}),      # as `ls` shows it, without .jsonl
    ("4c1d0e5f", {"proj": f"-private-tmp-{MAIN}-scratchpad"}), ("4c1d0e5f", {"cwd": f"/private/tmp/{MAIN}/scratchpad"})])     # at work in its scratchpad
def test_a_session_that_only_a_path_ties_to_the_list_stays_whole(world, entry, more):
    e, src, scan, hub = world
    sid = f"{CODEX}0"
    nobody(e, src)
    path = f"/home/x/.codex/sessions/{more['base']}" if "base" in more else f"/home/x/.claude/projects/{more.get('proj', '-p')}/{sid}.jsonl"
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} its words", sid, D + "10:00:00.000Z", path), row("hello", OTHER, D + "11:00:00.000Z")])
    scanned_as_cut(src, scan)
    sessions(scan, session(sid, title=f"{WORD} its title", **more), session(OTHER))
    (src / "report/session-readings.jsonl").write_text(json.dumps({"sid": sid, "answer": {"focus": f"{WORD} its reading"}}) + "\n")
    (type(hub)(e["HOME"]) / ".claude/projects/-q/memory/its.md").write_text(f"---\n  originSessionId: {sid}\n---\n{WORD} its note\n")
    listed(e, entry + "\n")
    r = push(e)
    assert r.returncode == 0 and "unmatched=0 sessions=1 forks=0 text=1" in r.stdout, r.stderr
    assert nothing_of_it(hub) == [] and sid not in str(everything(hub))


@pytest.mark.parametrize("sid", [MAIN, "a9c4830000000001", "3b3b3b3b-1111-4222-8333-444455556666"])      # (of the last one nothing is left but the paths)
def test_an_id_with_many_sessions_in_its_scratchpad_is_still_an_id(world, sid):
    e, src, scan, hub = world
    pq(f"{src}/tools/2026-10.parquet", COLS, [row(f"{WORD} {i}", f"5{i:07d}-x", D + "10:00:00.000Z", f"/x/-tmp-{sid}-scratchpad/{i}.jsonl") for i in range(30)])
    scanned_as_cut(src, scan)
    listed(e, sid + "\n")
    r = push(e)
    assert r.returncode == 0 and "tools=30" in r.stdout and texts(hub / "relic5/parts/m5/tools/2026-10.parquet") == [], r.stderr
    assert sid != MAIN or nothing_of_it(hub) == []


def test_a_note_that_is_written_while_the_push_runs(world, tmp_path):
    e, _, _, hub = world
    listed(e)
    note = type(hub)(e["HOME"]) / ".claude/projects/-q/memory"
    real = shutil.which("rsync", path=e["PATH"])
    late = tmp_path / "late"
    late.mkdir()
    (late / "rsync").write_text(f"#!/bin/sh\ncase \"$*\" in */text/*) printf -- '---\\n  originSessionId: {MAIN}\\n---\\n{WORD} new\\n' > '{note}/new.md'\n"
                                f"  echo '- [new](new.md) {WORD}' >> '{note}/MEMORY.md' ;; esac\nexec {real} \"$@\"\n")
    (late / "rsync").chmod(0o755)
    r = push(dict(e, PATH=f"{late}:{e['PATH']}"))
    assert r.returncode == 0 and (note / "new.md").exists() and nothing_of_it(hub) == [], r.stderr
    assert (hub / "relic5/parts/m5/memory/claude/-q/memory/MEMORY.md").read_text() == "- nothing of it\n"
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == []


def test_the_notes_go_as_they_are(world):
    e, _, _, hub = world
    home = type(hub)(e["HOME"])
    d, more = home / ".claude/projects/-q/memory", home / "export/.claude"
    (d / "a name [with] *all* of \\it ภาษาไทย.md").write_text("fine\n")
    (d / "to.md").symlink_to("/nowhere")
    (d / "no.txt").write_text("no note\n")
    (d / "late.md").write_text("x" * 9000 + f"\n  originSessionId: {MAIN}\n{WORD}\n")     # the origin far below
    (d / "shut.md").write_text(WORD)
    (d / "shut.md").chmod(0)
    os.utime(d / "MEMORY.md", (1e9, 1e9))
    (more / "projects/-r/memory").mkdir(parents=True)
    (more / "projects/-r/memory/x.md").write_text(f"  originSessionId: {CHILD}\n{WORD}\n")
    (more / "projects/-r/memory/y.md").write_text("fine\n")
    (home / ".claude/projects/-link").symlink_to(home / ".claude/projects/-p")
    env = dict(e, RELIC5_MEMORY_ROOTS=str(more))
    for word in (None, "9e8d7c6b\n", "4c1d0e5f\n"):          # no list, one that names nothing, and one that names it: only the notes of it differ
        shutil.rmtree(hub / "relic5", ignore_errors=True)
        if word:
            listed(e, word)
        r = push(env)
        assert r.returncode == (0 if word else 1), r.stderr     # without a list rsync says that it cannot read shut.md
        got = {os.path.relpath(os.path.join(p, f), hub / "relic5/parts/m5/memory") for p, _, fs in os.walk(hub / "relic5/parts/m5/memory") for f in fs}
        want = {"claude/-q/memory/a name [with] *all* of \\it ภาษาไทย.md", "claude/-q/memory/to.md", "claude/-p/memory/other.md", "home-claude/-r/memory/y.md"}
        want = {w.replace("home-claude", "export-claude") for w in want}
        rest = {"claude/-q/memory/MEMORY.md", "claude/-q/memory/late.md", "claude/-p/memory/home[1].md", "claude/-p/memory/MEMORY.md", "export-claude/-r/memory/x.md"}
        if word == "9e8d7c6b\n":
            rest -= {"claude/-q/memory/MEMORY.md"}              # beside a note that nobody can read
        assert got == (want if word == "4c1d0e5f\n" else want | rest), word
        if word is None:
            assert os.stat(hub / "relic5/parts/m5/memory/claude/-q/memory/MEMORY.md").st_mtime == 1e9
    assert nothing_of_it(hub) == []


def test_a_month_that_is_gone_here_still_holds_back_its_readings(world):
    e, src, scan, hub = world
    sessions(scan, session(MAIN), session(OTHER))
    for s in ("text", "thinking", "tools"):
        os.remove(src / f"{s}/2026-10.parquet")
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert [json.loads(x)["answer"]["focus"] for x in open(hub / "relic5/readings/m5.jsonl")] == ["before", "the day before"]


def test_a_month_that_relic_scan_should_have(world):
    """The parts alone cannot say that a fork took a listed session's messages along."""
    e, _, scan, hub = world
    sessions(scan, session(MAIN), session(OTHER))
    os.remove(scan / "2026-10.parquet")
    listed(e)
    refused(push(e), "relic-scan has no 2026-10 in")
    assert not (hub / "relic5/parts/m5/text").exists()


def test_the_lists_of_relic_scan_tell_no_time_and_no_folder(world):
    e, _, scan, hub = world
    m = {"month": "2026-10", "sealed": True, "sealed_at": "2026-11-01T00:00:00Z", "sealed_keys": "s1", "sealed_rows": 9, "resealed": 0}
    (scan / "meta/months.json").write_text(json.dumps({"version": 1, "out": "/home/x/.relic-scan", "months": [{**m, "rows": 9, "max_ts": D + "10:04:00.123Z", "keys": "k"}]}))
    vaults = [{"id": 1, "name": "neo", "path": "/w/neo/ψ"}, {"id": 2, "name": "scratchpad", "path": f"/tmp/{MAIN}/scratchpad/ψ"}]
    (scan / "meta/vaults.json").write_text(json.dumps({"built_ms": 1, "vaults": vaults}))
    listed(e)
    assert push(e).returncode == 0
    meta = hub / "relic5/parts/m5/meta"
    assert json.load(open(meta / "months.json")) == {"months": [m]} and json.load(open(meta / "vaults.json"))["vaults"] == vaults[:1]


def test_a_row_without_a_time_stops_nothing(world):
    e, src, scan, hub = world
    none = [{**row(f"{WORD} undated", MAIN, D + "10:00:00.000Z"), "ts": t, "ts_th": t} for t in ("", None, "when?")]
    pq(f"{src}/text/undated.parquet", COLS, [*none, {**row("undated", OTHER, D + "10:00:00.000Z"), "ts": "", "ts_th": ""}])
    scanned_as_cut(src, scan)
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/undated.parquet") == ["undated"], r.stderr


def test_a_message_without_a_time_that_a_fork_has_too_stays(world):
    """The parts are asked by the time first (#522), and "no time" is one as well."""
    e, src, scan, hub = world
    parts(src, more=[{**row(f"{WORD} undated", s, D + "10:00:00.000Z"), "ts": None, "ts_th": None} for s in (MAIN, FORK)]
          + [{**row("undated, the fork's own", FORK, D + "10:00:00.000Z"), "ts": None, "ts_th": None}])
    scanned_as_cut(src, scan)
    listed(e)
    r = push(e)
    assert r.returncode == 0, r.stderr
    there = texts(hub / "relic5/parts/m5/text/2026-10.parquet")
    assert not [t for t in there if WORD in t] and "the fork went on alone" in there


def test_parts_of_another_extractor(world):
    """docs/PARTS.md: key may be null, and src_path need not be there."""
    e, src, _, hub = world
    parts(src)
    for s in ("text", "thinking", "tools"):
        p = src / f"{s}/2026-10.parquet"
        duckdb.sql(f"SELECT * EXCLUDE (src_path) REPLACE (NULL::VARCHAR AS key) FROM read_parquet('{p}') WHERE sid <> 'a1b2c3d4e5f6a7b8c'").write_parquet(str(p) + ".new")
        os.replace(str(p) + ".new", p)
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert "3 parts do not say which file a row is from" in r.stderr and "session 0f0f0f0f has messages of a listed one" in r.stderr


def test_rows_without_a_session(world):
    """One in a listed session's file stays with it, and does not take all others without a session along."""
    e, src, _, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [{**row(t, OTHER, D + "10:00:00.000Z", p), "sid": s} for s in ("", None) for t, p in
                                             ((f"{WORD} its line", f"/home/x/.claude/projects/-p/{MAIN}.jsonl"), (f"nobody's {s}", "/home/x/.claude/projects/-p/other.jsonl"))])
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["nobody's ", "nobody's None"]


def test_ids_in_capital_letters_in_the_parts(world):
    e, src, scan, hub = world
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} a", MAIN.upper(), D + "10:00:00.000Z"), row("hello", OTHER, D + "10:00:00.000Z")])
    scanned_as_cut(src, scan)
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []


def test_a_list_that_nobody_can_look_at_is_not_none(world, tmp_path):
    e, _, _, hub = world
    p = listed(e)
    d = os.path.dirname(p)
    for mode in (0o000, 0o600):
        os.chmod(d, mode)
        try:
            refused(push(e), "cannot look into")
        finally:
            os.chmod(d, 0o755)
    os.rename(d, tmp_path / "aside")
    os.symlink(tmp_path / "a disk that is not there", d)
    refused(push(e), "cannot look into")
    os.mkfifo(tmp_path / "pipe")
    refused(push(dict(e, RELIC5_SKIP_FILE=str(tmp_path / "pipe"))), "is no file")
    os.remove(d)
    assert not (hub / "relic5/parts/m5/text").exists()
    r = push(e)                                                # and where there is no folder at all there is no list
    assert r.returncode == 0 and "skip list      none" in r.stdout


def test_the_file_that_was_started_also_does_the_push(world, tmp_path):
    e, _, _, hub = world
    listed(e)
    old = tmp_path / "old"
    old.mkdir()
    (old / "relic5-push").write_text("#!/bin/sh\necho an older one\n")
    (old / "relic5-push").chmod(0o755)
    r = subprocess.run(["sh", "relic5-push"], cwd=os.path.dirname(PUSH), env=dict(e, PATH=f"{old}:{e['PATH']}"), capture_output=True, text=True)
    assert r.returncode == 0 and "an older one" not in r.stdout and "skip list      ids=1" in r.stdout and nothing_of_it(hub) == [], r.stderr


def test_a_session_that_only_the_hub_still_knows_under_it(world):
    e, src, scan, hub = world
    assert push(e).returncode == 0
    before = {p: os.stat(hub / p).st_mtime_ns for p in everything(hub)}
    sessions(scan, session(MAIN), session(FORK), session(OTHER))         # relic-scan began anew, and two transcripts are gone
    listed(e)
    refused(push(e), "the hub knows 3 more sessions under a listed one, which this machine has lost sight of. List them too: 0a0a0a0a")
    assert before.items() <= {p: os.stat(hub / p).st_mtime_ns for p in everything(hub)}.items()


def test_the_hub_keeps_all_or_the_push_stops(world, monkeypatch):
    e, src, _, hub = world
    assert push(e).returncode == 0
    p = hub / "relic5/parts/m5/tools/2026-10.parquet"
    whole = p.read_bytes()
    p.write_bytes(b"half a file")
    before = {q: os.stat(hub / q).st_mtime_ns for q in map(str, (x.relative_to(hub) for x in (hub / "relic5/parts/m5").rglob("*.parquet")))}
    listed(e)
    refused(push(e), "skip list, on the hub: ")
    assert before == {q: os.stat(hub / q).st_mtime_ns for q in before}
    p.write_bytes(whole)
    assert push(e).returncode == 0
    # a second session, and a result that lacks a row: the file that is there stays as it was
    kept = hub / "relic5/parts/m5-kept-import/text/2026-10.parquet"
    had, real = kept.read_bytes(), skiplist.write_parquet
    monkeypatch.setattr(skiplist, "write_parquet", lambda con, sql, dst, sure=None: real(con, f"SELECT * FROM ({sql}) WHERE text <> '{WORD} one'", dst, sure))
    ask = {"ids": ["4c1d0e5f", "77cc88dd"], "kids": [MAIN, OTHER, CHILD, "a9c4830000000001", "0b0b0b0b-1111-4222-8333-444455556666"], "copies": [], "keys": [], "forks": [], "units": [],
           "notes": [], "seen": [], "lost": ["2026-10"], "files": {"text/2026-10.parquet": [1, 1]}}
    with pytest.raises(skiplist.Stop, match="rows would be missing in m5-kept-import"):
        skiplist.keep(ask, str(hub / "relic5/parts/m5"), str(hub / "relic5/readings"), False)
    assert kept.read_bytes() == had


def test_what_is_twice_or_has_no_key_does_not_wedge_the_hub(world):
    e, src, scan, hub = world
    twice, none = row(f"{WORD} twice", MAIN, D + "10:20:00.000Z"), [{**row(f"{WORD} no key {i}", MAIN, f"{D}10:2{i}:00.000Z"), "msgkey": None} for i in (1, 2, 3)]
    parts(src, more=[twice, twice, *none[:2]])
    sessions(scan, session(MAIN), session(MAIN), session(FORK), session(OTHER), session(CHILD), session("0b0b0b0b-1111-4222-8333-444455556666"), session("a9c4830000000001"))
    p = listed(e)
    os.rename(p, p + ".off")

    def turn(on):
        os.rename(*((p + ".off", p) if on else (p, p + ".off")))
        r = push(e)
        assert r.returncode == 0, r.stderr
    assert push(e).returncode == 0
    turn(True)
    turn(False)                                                 # taken off the list, and cut again with another row
    parts(src, more=[twice, none[2]])
    table(scan)
    push(e)
    turn(True)
    for _ in range(2):
        assert push(e).returncode == 0
    kept = texts(hub / "relic5/parts/m5-kept-import/text/2026-10.parquet")
    assert [t for t in kept if "no key" in t] == [f"{WORD} no key {i}" for i in (1, 2, 3)] and f"{WORD} twice" in kept


def test_modes_stay_as_they_are(world):
    e, src, _, hub = world
    private = [src / s for s in ("text", "thinking", "tools", "vault", "report")]
    for d in private:
        d.chmod(0o700)
        [f.chmod(0o600) for f in d.iterdir()]

    def modes(*under):
        return {os.path.relpath(os.path.join(p, f), hub): oct(os.stat(os.path.join(p, f)).st_mode & 0o777) for u in under for p, ds, fs in os.walk(hub / u) for f in (*ds, *fs)}
    mine = [f"relic5/parts/m5/{s}" for s in ("text", "thinking", "tools", "vault", "memory")] + ["relic5/readings"]
    push(e)
    was = modes(*mine)
    listed(e)
    assert push(e).returncode == 0
    now = modes(*mine)
    assert {p: m for p, m in now.items() if p in was} == was and was["relic5/readings/m5.jsonl"] == "0o600"
    assert {m[-2:] for m in modes("relic5/parts/m5-kept-import").values()} == {"00"} and now["relic5/readings/m5-kept-import.jsonl"] == "0o600"
    assert {oct(os.stat(src / ".push" / f).st_mode)[-2:] for f in ("", ".keep.in", ".cache.json")} == {"00"}      # they have the ids


def counted(root, day="2026-10-15"):
    con = duckdb.connect()
    p = Parts(root)
    p.index(con, log=lambda *_: None)
    fts.build(root, con, log=lambda *_: None)
    names.build(root, con, p)
    homes = dict(duckdb.sql(f"SELECT sid, messages FROM read_parquet('{names.homes_path(root)}')").fetchall())
    return readings.readings(root, since=day, until=day)["total"], homes


def test_a_session_that_was_taken_off_the_list_again_counts_once(world):
    e, _, _, hub = world
    root = str(hub / "relic5")
    push(e)
    before = counted(root)
    p = listed(e)
    assert push(e).returncode == 0 and counted(root) == before
    os.remove(p)
    for _ in range(2):
        assert push(e).returncode == 0 and counted(root) == before


def test_readings_that_are_all_of_listed_sessions(world):
    e, src, _, hub = world
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 17:00-17:15 15m", WORD) + reading("2026-10-15 day", WORD))
    (src / "report/session-readings.jsonl").write_text(json.dumps({"sid": MAIN, "answer": {"focus": WORD}}) + "\n")
    push(e)
    listed(e)
    for i in range(3):
        r = push(e)
        assert r.returncode == 0 and (re.search("^hub keeps .*readings=3", r.stdout, re.M) is not None) == (i == 0), r.stdout
    here, aside = hub / "relic5/readings", hub / "aside"
    assert (here / "m5.jsonl").read_text() == (here / "sessions/m5.jsonl").read_text() == ""
    aside.mkdir()                                              # as docs/IMPORT.md says, should they go
    for a, b in ((hub / "relic5/parts/m5-kept-import", "parts"), (here / "m5-kept-import.jsonl", "r"), (here / "sessions/m5-kept-import.jsonl", "s")):
        shutil.move(a, aside / b)
    assert push(e).returncode == 0
    assert [q for q in everything(hub) if WORD in everything(hub)[q] and not q.startswith("aside") and "/memory/" not in q] == []


def test_kept_readings_stay_and_an_editor_does_not_glue_them(world):
    e, src, _, hub = world
    push(e)
    p, kept = listed(e), hub / "relic5/readings/m5-kept-import.jsonl"
    push(e)
    had = kept.read_text().splitlines()
    kept.write_text("\n".join(had))                            # without the last line break
    os.remove(p)
    push(e)
    again = [x for x in (src / "report/readings.jsonl").read_text().splitlines(True) if "three hours" not in x]      # that one is lost here
    (src / "report/readings.jsonl").write_text("".join(again) + reading("2026-10-15 17:00-18:00 1h", f"{WORD} one more"))
    push(e)
    listed(e)
    assert push(e).returncode == 0
    now = kept.read_text().splitlines()
    assert set(had) < set(now) and any("one more" in x for x in now) and len(now) == len(had) + 1 and any("three hours" in x for x in now)


def test_the_machine_that_listed_it_still_speaks_for_it(world, tmp_path):
    e, src, scan, hub = world
    push(e)
    pq(f"{hub}/relic5/parts/mba/meta/sessions.parquet", TABLE, [{**session(MAIN), "title": "an early title", "n_rows": 1, "last_ts": "2026-09-30T00:00:00.000Z"}])
    pq(f"{hub}/relic5/parts/mba/text/2026-09.parquet", COLS, [row("early", MAIN, "2026-09-30T00:00:00.000Z")])

    def title():
        r = Relic5(str(hub / "relic5"), duckdb.connect())
        return {x["sid"]: (x["title"], x["n_rows"]) for x in r._rows(f"SELECT sid, title, n_rows FROM {r._meta()} WHERE sid IS NOT NULL")}[MAIN]
    was = title()
    listed(e)
    assert push(e).returncode == 0 and title() == was == (f"{WORD} title", 3)


def test_an_index_without_a_word_of_a_user(world):
    e, src, scan, hub = world
    listed(e)
    for f in (src / "text").iterdir():
        f.unlink()
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} one", MAIN, D + "10:00:00.000Z"), {**row("an answer", OTHER, D + "10:00:00.000Z"), "role": "assistant"}])
    assert push(e).returncode == 0
    root, con = str(hub / "relic5"), duckdb.connect()
    Parts(root).index(con, log=lambda *_: None)
    assert names.build(root, con, Parts(root)) == 0


def test_no_lock_file_yet(world):
    """Two pushes with a list must not build one folder, also on a machine where relic-extract never made its lock."""
    e, src, _, _ = world
    listed(e)
    assert not (src / ".lock").exists()
    assert push(e).returncode == 0 and (src / ".lock").exists()


def page(name, first):
    """The shell block of a page in docs/ that has this line in it, as it stands there."""
    text = open(os.path.join(os.path.dirname(os.path.dirname(PUSH)), "docs", name)).read()
    return next(b for b in re.findall(r"^```sh\n(.*?)^```", text, re.M | re.S) if first in b)


@pytest.mark.parametrize("name,first,old", [("IMPORT.md", "mv parts/m5-kept-import", "m5-kept-import"), ("MACHINES.md", "mv ~/relic5/parts/old ", "m5")])
def test_the_page_that_takes_it_off_the_hub(world, name, first, old):
    e, _, _, hub = world
    push(e)
    listed(e)
    push(e)
    shutil.rmtree(hub / "relic5/parts/m5/memory")               # single files, as the page says
    block = "".join(x + "\n" for x in page(name, first).splitlines() if not x.startswith("relic5 "))
    block = re.sub(r"\bold\b(?!-\$)", "m5", block) if name == "MACHINES.md" else block
    r = subprocess.run(["sh", "-c", block], env=dict(os.environ, HOME=str(hub)), capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr, r.stderr
    left = [p for p in nothing_of_it(hub) if not p.startswith("relic5/attic/")]
    assert left == [] and any(old in p for p in ("m5-kept-import", "m5")) and len(nothing_of_it(hub)) == 6       # 3 streams, the table, 2 readings
    assert (hub / "relic5/parts/m5").exists() == (name == "IMPORT.md")


def test_the_view_goes_when_no_session_is_listed_any_more(world):
    e, src, _, hub = world
    p = listed(e)
    push(e)
    assert (src / ".push").is_dir()
    os.remove(p)
    before = everything(src)
    push(e, "-n")
    assert (src / ".push").is_dir()
    assert push(e).returncode == 0 and not (src / ".push").exists()
    assert everything(src) == {k: v for k, v in before.items() if not k.startswith(".push/")} | {k: v for k, v in everything(src).items() if k.startswith(".")}


def test_what_the_page_says_to_type(world):
    """docs/IMPORT.md: the line that adds an id, on a list that an editor left without a last line break."""
    e, _, _, hub = world
    add = re.search(r"^printf .*skip-sessions$", page("IMPORT.md", "printf"), re.M)[0]
    p = listed(e, "77cc88dd   # the first one, written in an editor")
    subprocess.run(["sh", "-c", add.replace("1234abcd", "4c1d0e5f")], env=e, check=True)
    assert skiplist.read_list(p) == ["77cc88dd", "4c1d0e5f"]


def test_a_session_that_turns_out_to_be_under_it(world):
    """The part is the same file as before; what relic-scan says about one of its sessions is new."""
    e, src, scan, hub = world
    late = "0c0c0c0c-1111-4222-8333-444455556666"
    parts(src, more=[row("nobody knew whose", late, D + "10:20:00.000Z")])
    scanned_as_cut(src, scan)
    listed(e)
    push(e)
    there = hub / "relic5/parts/m5/text/2026-10.parquet"
    assert "nobody knew whose" in texts(there)
    sessions(scan, session(MAIN), *(session(s, parent_sid=MAIN) for s in ("a9c4830000000001", CHILD, late)), session("0b0b0b0b-1111-4222-8333-444455556666", parent_sid=CHILD), session(FORK), session(OTHER))
    assert push(e).returncode == 0
    assert "nobody knew whose" not in texts(there) and "nobody knew whose" in texts(hub / "relic5/parts/m5-kept-import/text/2026-10.parquet")


def test_the_rows_are_written_nowhere_else():
    assert skiplist.connect("1GB").execute("SELECT current_setting('temp_directory')").fetchone() == ("",)


def test_many_ids_go_in_at_once():
    con = skiplist.connect("1GB")
    odd = ["\u0e44\u0e17\u0e22", "a\"b", "a\nb", "", "\\"]
    skiplist.fill(con, "kids", odd + [str(i) for i in range(45_000)])
    skiplist.fill(con, "copies(sid, ts)", [[a, a] for a in odd])
    skiplist.fill(con, "gone", [])
    assert con.execute("SELECT count(DISTINCT sid) FROM kids").fetchone() == (45_005,)
    assert sorted(con.execute("SELECT sid FROM copies WHERE sid = ts").fetchall()) == sorted((a,) for a in odd)


def test_the_last_look_knows_the_sessions_under_a_listed_one(world, monkeypatch):
    _, src, scan, _ = world
    real = skiplist.rows_of

    def blind(con, path, ids):
        _, copied, cols = real(con, path, ids)
        return skiplist._says(cols, ids), copied, cols
    monkeypatch.setattr(skiplist, "rows_of", blind)
    with pytest.raises(skiplist.Stop, match="rows of a session that stays are still in it"):
        skiplist.view(["4c1d0e5f"], str(src), str(scan / "meta"), str(src / "report"), str(src / ".push"), [])


def test_the_kept_folder_has_a_session_table_also_without_a_row(world):
    """A hub from before this change warns about a machine without one."""
    e, _, scan, hub = world
    push(e)
    p = hub / "relic5/parts/m5/meta/sessions.parquet"
    pq(p, TABLE, [session(OTHER)])
    listed(e)
    assert push(e).returncode == 0
    assert duckdb.sql(f"SELECT count(*) FROM '{hub}/relic5/parts/m5-kept-import/meta/sessions.parquet'").fetchone() == (0,)


def test_a_hub_without_a_session_table_does_not_warn_about_the_kept_folder(world):
    e, _, _, hub = world
    push(e)
    os.remove(hub / "relic5/parts/m5/meta/sessions.parquet")
    listed(e)
    assert push(e).returncode == 0 and not (hub / "relic5/parts/m5-kept-import/meta/sessions.parquet").exists()
    Parts(str(hub / "relic5")).index(duckdb.connect(), log=lambda *_: None)
    assert not [w for w in status(str(hub / "relic5"))["warnings"] if "kept-import" in w]


def test_a_home_that_came_while_the_push_ran(world, tmp_path):
    e, _, _, hub = world
    listed(e)
    real, late, home = shutil.which("rsync", path=e["PATH"]), tmp_path / "late", type(hub)(e["HOME"]) / ".claude-late/projects/-z/memory"
    late.mkdir()
    (late / "rsync").write_text(f"#!/bin/sh\ncase \"$*\" in */text/*) mkdir -p '{home}'; printf -- 'originSessionId: {MAIN}\\n{WORD}\\n' > '{home}/n.md' ;; esac\nexec {real} \"$@\"\n")
    (late / "rsync").chmod(0o755)
    r = push(dict(e, PATH=f"{late}:{e['PATH']}"))
    assert (home / "n.md").exists() and r.returncode == 1 and "was not there when this push began" in r.stderr and nothing_of_it(hub) == []
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and "notes=3" in r.stdout


def test_readings_in_another_folder(world, tmp_path):
    e, src, _, hub = world
    os.rename(src / "report", tmp_path / "elsewhere")
    listed(e)
    r = push(dict(e, RELIC5_READINGS=str(tmp_path / "elsewhere")))
    assert r.returncode == 0 and nothing_of_it(hub) == []
    assert len((hub / "relic5/readings/m5.jsonl").read_text().splitlines()) == 2 and (hub / "relic5/readings/sessions/m5.jsonl").exists()


def test_a_quarter_of_which_only_a_forks_rows_tell(world):
    """relic-extract kept the fork's row of each message of that quarter hour; the reading of it is of the listed session all the same."""
    e, src, scan, hub = world
    nobody(e, src)
    both = [row(f"{WORD} at 11", s, D + "11:01:00.000Z") for s in (MAIN, FORK)]
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} one", MAIN, D + "10:00:00.000Z"), both[1], row("hello", OTHER, D + "13:00:00.000Z")])
    sessions(scan, session(MAIN), session(FORK), session(OTHER))
    scanned(scan, both)
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 18:00-18:15 15m", f"{WORD} quarter") + reading("2026-10-15 20:00-20:15 15m", "fine"))
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert len((hub / "relic5/readings/m5.jsonl").read_text().splitlines()) == 1


def test_the_reading_of_a_session_that_nothing_else_knows(world):
    """Its rows and its line in the table are gone, here and on the hub: it may have run under the listed one."""
    e, src, scan, hub = world
    parts(src)
    push(e)
    left = [session(MAIN), session(FORK), session(OTHER)]
    pq(hub / "relic5/parts/m5/meta/sessions.parquet", TABLE, left)
    pq(f"{src}/text/2026-10.parquet", COLS, [row(f"{WORD} one", MAIN, D + "10:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    sessions(scan, *left)
    listed(e)
    r = push(e)
    assert r.returncode == 0, r.stderr
    got = {f: [json.loads(x)["sid"] for x in open(hub / f"relic5/readings/sessions/{f}.jsonl")] for f in ("m5", "m5-kept-import")}
    assert got == {"m5": [OTHER], "m5-kept-import": [MAIN, CHILD]}


def test_the_hub_says_why_its_readings_look_old(world):
    e, _, _, hub = world
    root = str(hub / "relic5")
    push(e)
    listed(e)
    push(e)
    Parts(root).index(duckdb.connect(), log=lambda *_: None)
    from datetime import datetime, timezone
    now = datetime(2026, 10, 20, tzinfo=timezone.utc)
    assert [w for w in status(root, now=now)["warnings"] if w.startswith("readings: the newest day reading is 2026-10-15, 5 days ago (a skip list holds 7 back, perhaps the newer ones; if not, relic-extract")]
    assert "holds" not in readings.freshness(root, now)["warnings"][0]


VAULT = COLS.replace("src_path, src_line BIGINT", "path, section, title, vault")


def test_a_note_in_two_versions_is_read_once(world):
    """A vault note in a folder with the session's id: put aside, and later, off the list, sent again with another text."""
    e, src, scan, hub = world
    from relic5 import oracles, parts as P, vaults
    note = {**row("first", "vault:7", "2026-10-01T10:00:00.000Z"), "msgkey": "note-1", "cat": "neo", "section": "memory/learnings", "title": "a", "path": f"/w/{MAIN}/a.md"}
    gone = {**note, "msgkey": "note-2", "text": "only then", "title": "b"}
    (scan / "meta/vaults.json").write_text(json.dumps({"built_ms": 1, "vaults": [{"id": 7, "name": "neo", "path": "/w/neo/\u03c8", "kind": "own", "notes": 2}]}))
    pq(f"{src}/vault/notes.parquet", VAULT, [note, {**note, "chunk": 1, "text": " version"}, gone])
    push(e)
    p = listed(e)
    r = push(e)
    assert r.returncode == 0 and "vault=3" in r.stdout, r.stderr
    os.remove(p)
    pq(f"{src}/vault/notes.parquet", VAULT, [{**note, "ts": "2026-10-02T10:00:00.000Z", "text": "second"}])
    push(e)
    root = str(hub / "relic5")
    files = [f"{root}/parts/{m}/vault/notes.parquet" for m in ("m5", "m5-kept-import")]
    assert sorted(duckdb.sql(f"SELECT text FROM {P.note_rows(files)}").fetchall()) == [("only then",), ("second",)]
    assert duckdb.sql(f"SELECT count(*) FROM {P.note_rows(files[1:])}").fetchone() == (3,)
    # which vault a note there is of, and that it is no vault on another machine
    assert vaults.load(root)[("m5-kept-import", "vault:7")]["name"] == "neo" and [v["machine"] for v in oracles._vaults(root)] == ["m5"]


def test_a_link_in_the_view_does_not_lead_to_the_originals(world):
    e, src, _, hub = world
    (src / ".push").mkdir()
    for s in ("report", "text"):
        (src / ".push" / s).symlink_to(src / s)
    before = {p: t for p, t in everything(src).items() if not p.startswith(".")}
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    assert before == {p: t for p, t in everything(src).items() if not p.startswith(".")}
