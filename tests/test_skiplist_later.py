"""What was held back once stays held back, also when the thing that said why is gone: Claude Code deletes a transcript after 30 days,
Codex archives one, and an older relic-scan forgets with them. And what else a second independent check of the skip list found.
Same made-up world as in test_skiplist.py."""
import json, os, re, shutil, subprocess, time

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
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert "unmatched=0 sessions=1 forks=1 " in r.stdout and "session 0f0f0f0f has messages of a listed one" in r.stderr and "typing error" not in r.stderr


def test_an_index_that_began_anew_knows_less(world):
    """The transcript is deleted, and then relic-scan's whole store is made again: nothing in it says whose the fork's messages are."""
    e, src, scan, hub = world
    forked(src, scan, MAIN, FORK)
    listed(e)
    assert push(e).returncode == 0
    listed(e, f"{MAIN}\n{FORK}\n")                       # for a while the fork is listed as well: what it has of the other one is not forgotten
    assert push(e).returncode == 0
    listed(e)
    scanned(scan, [message(i, FORK) for i in range(9)] + [row("the fork went on alone", FORK, D + "12:00:00.000Z"), row("hello", OTHER, D + "10:00:30.000Z")])
    sessions(scan, session(FORK, title=f"{WORD} title (Branch)"), session(OTHER))
    anew(hub)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["hello", "the fork went on alone"], r.stderr
    os.remove(known(e))
    for _ in range(2):                                   # and what the refused push has noted is no answer to it
        r = push(e)
        refused(r, "relic-scan's 2026-10 in")
        assert "has no row of 1 sessions that stay here, though the parts have some" in r.stderr
    r = push(dict(e, RELIC5_SKIP_LOST="2026-10"))        # a person's word for it: that is gone for good
    assert r.returncode == 0 and of(hub, MAIN) == [], r.stderr


@pytest.mark.parametrize("table", [["2026-09"], None])
def test_a_month_that_even_the_table_forgot(world, table):
    """relic-scan makes no lost month again, and its next run takes it out of the table. The parts still have it."""
    e, _, scan, hub = world
    sessions(scan, *([session(MAIN, months=table)] if table else []), session(OTHER))
    os.remove(scan / "2026-10.parquet")
    listed(e)
    refused(push(e), "relic-scan has no 2026-10 in")
    assert not (hub / "relic5/parts/m5/text").exists()
    r = push(dict(e, RELIC5_SKIP_LOST="2026-10"))
    assert r.returncode == 0 and of(hub, MAIN) == [], r.stderr


@pytest.mark.parametrize("line", [{"first_ts": ""}, {"first_ts": None, "last_ts": None}, None])
def test_the_readings_of_a_month_without_parts_and_without_a_first_time(world, line):
    e, src, scan, hub = world
    sessions(scan, *([] if line is None else [session(MAIN, **line)]), session(OTHER))
    for s in STREAMS:
        os.remove(src / f"{s}/2026-10.parquet")
    pq(f"{src}/tools/2026-10.parquet", COLS, [row("a result", OTHER, D + "10:00:50.000Z")])
    listed(e)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert [json.loads(x)["answer"]["focus"] for x in open(hub / "relic5/readings/m5.jsonl")] == ["before", "the day before"]


def codex_rows(src, scan, files, theirs):
    pq(f"{src}/text/2026-10.parquet", COLS, [{**row(f"{WORD} {n}" if n in theirs else f"not of it {n}", sid, f"{D}1{n}:00:00.000Z", p), "engine": "codex"} for n, (sid, p) in enumerate(files)])
    scanned_as_cut(src, scan)
    sessions(scan, *[session(sid, engine="codex", title=WORD if n in theirs else "fine") for n, (sid, _) in enumerate(files)])


@pytest.mark.parametrize("to,remembered", [("archived", True), ("archived", False), ("packed there", False), ("deleted", True)])
def test_codex_transcripts_that_were_put_away(world, to, remembered):
    """`codex archive` moves a session and all its sub-agents, and relic-scan goes on naming the old place."""
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    files = [rollout(home, 0), rollout(home, 1, forked_from_id=f"{CODEX}0"), rollout(home, 2, source={"subagent": {"thread_spawn": {"parent_thread_id": f"{CODEX}1"}}}), rollout(home, 3)]
    codex_rows(src, scan, files, {0, 1, 2})
    listed(e, f"{CODEX}0\n")
    if remembered:
        assert push(e).returncode == 0 and nothing_of_it(hub) == []
    away = home / ".codex/archived_sessions"
    away.mkdir()
    for n in range(3):
        p = files[n][1]
        if to == "packed there":
            os.remove(p)
            duckdb.sql(f"SELECT '{json.dumps({'type': 'session_meta', 'payload': {'id': files[n][0], 'forked_from_id': f'{CODEX}0'}})}' AS l").write_csv(
                f"{away}/{os.path.basename(p)}.zst", header=False, quotechar="", escapechar="", sep="\x01", compression="zstd")
        elif to == "deleted":
            os.remove(p)
        else:
            shutil.move(p, away)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [] and texts(hub / "relic5/parts/m5/text/2026-10.parquet") == ["not of it 3"], r.stderr
    assert "unmatched=0 sessions=3 " in r.stdout and "unclear" not in r.stdout


def test_a_codex_session_that_says_it_in_another_field(world):
    e, src, scan, hub = world
    home = home_of(e, hub)
    nobody(e, src)
    account = "0d0d0d0d-1111-4222-8333-444455556666"       # the same in all of them, and nobody's parent
    files = [rollout(home, 0, creator_account_id=account), rollout(home, 1, session_id=f"{CODEX}0", source={"subagent": "review"}),
             rollout(home, 2, parent_thread_id=f"{CODEX}0", source={"subagent": {"other": "x"}}),
             rollout(home, 3, source={"subagent": "compact"}),                                         # a sub-agent, and it does not say whose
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
        return {i: {"sessions": list(sids), "copies": [], "times": [], "seen": []}}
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
    sessions(scan, session(MAIN), session("a98c6ff", parent_sid=MAIN), session(CHILD, parent_sid=MAIN), session(GRANDCHILD, parent_sid=CHILD), session(OTHER))
    assert push(e).returncode == 0
    sessions(scan, session(MAIN), session(CHILD, parent_sid=MAIN), session(GRANDCHILD, parent_sid=CHILD), session(OTHER))
    listed(e)
    refused(push(e), "List them too: agent-a98c6ff;")
    listed(e, "4c1d0e5f\nagent-a98c6ff\n")
    assert push(e).returncode == 0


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


def test_a_session_that_carries_out_its_plan_is_named(world):
    e, src, scan, hub = world
    plan = "Implement the following plan:\n\nfirst this\n\nIf you need specific details from before exiting plan mode, read the full transcript at: /home/x/.claude/projects/-p/{}.jsonl"
    parts(src, more=[row(plan.format(MAIN), OTHER, D + "11:00:00.000Z"), row(plan.format(OTHER), "0e0e0e0e-1111-4222-8333-444455556666", D + "11:30:00.000Z")])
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
        assert push(e).returncode == 0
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


@pytest.mark.parametrize("shell", ["sh", "bash", "zsh"])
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


def test_a_quarter_hour_of_a_deleted_session_is_remembered(world):
    """Its part is gone, and relic-scan began anew: the readings of the time in which it wrote are held back all the same."""
    e, src, scan, hub = world
    listed(e)
    assert push(e).returncode == 0 and nothing_of_it(hub) == []
    for s in STREAMS:
        os.remove(src / f"{s}/2026-10.parquet")
    scanned(scan, [row("hello", OTHER, D + "10:00:30.000Z")])
    sessions(scan, session(OTHER))
    (src / "report/readings.jsonl").write_text(reading("2026-10-15 17:00-17:15 15m", f"{WORD} quarter") + reading("2026-10-14 day", "the day before"))
    anew(hub)
    r = push(e)
    assert r.returncode == 0 and nothing_of_it(hub) == [], r.stderr
    assert len((hub / "relic5/readings/m5.jsonl").read_text().splitlines()) == 1
