import duckdb

from conftest import COLS, row, write_parquet
from relic5 import names
from relic5.parts import Parts
from relic5.query import Relic5
from relic5.recap import conversation, handoff, recap

META = ["sid", "tier", "parent_sid", "proj", "cat", "engine", "first_ts", "last_ts", "n_rows", "base", "months", "text_rows", "text_msgs",
        "user_text", "assistant_text", "thinking", "tool_calls", "tool_results", "tool_errors"]
META_TYPES = {"n_rows": "BIGINT", "months": "VARCHAR[]", **{k: "BIGINT" for k in META[11:]}}


def test_recap_and_handoff(root):
    write_parquet(f"{root}/parts/m5/text/2026-07.parquet", COLS, [
        row("build the thing", "2026-07-01T10:00:00.000Z", sid="r1-x"),
        row("I propose plan A: a long explanation " * 5, "2026-07-01T10:05:00.000Z", sid="r1-x", role="assistant"),
        row("go", "2026-07-01T10:10:00.000Z", sid="r1-x"),
        row("done, all tests pass", "2026-07-01T12:10:00.000Z", sid="r1-x", role="assistant")])
    write_parquet(f"{root}/parts/m5/tools/2026-07.parquet", COLS, [
        dict(row('{"file_path": "/x/a.py", "old_string": "1"}', "2026-07-01T10:11:00.000Z", sid="r1-x", role=""), name="Edit"),
        dict(row('{"command": "pytest"}', "2026-07-01T10:12:00.000Z", sid="r1-x", role=""), name="Bash")])
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META,
                  [{"sid": "r1-x", "tier": "main", "first_ts": "2026-07-01T10:00:00.000Z", "last_ts": "2026-07-01T12:10:00.000Z", "n_rows": 6, "base": "r1-x.jsonl"}],
                  types=META_TYPES)
    r = Relic5(root, duckdb.connect())
    names.build(root, duckdb.connect(), Parts(root))
    c = recap(r, "r1")
    assert [t["text"] for t in c["asked"]] == ["build the thing", "go"] and c["tools"] == {"Edit": 1, "Bash": 1}
    assert c["files_edited"] == {"/x/a.py": 1} and c["ended"]["text"] == "done, all tests pass" and c["name"] == "build the thing"
    assert recap(r, "r1", limit=1)["more"].startswith("relic5 recap r1-x")
    h = handoff(r, "r1")
    assert h["turns"] == 2 and h["span_s"] == 600 and h["longest_gap_s"] == 600
    body = h["text"].splitlines()
    assert body[2].startswith("[2026-07-01 10:00] me: build the thing") and "agent: I propose plan A" in h["text"] and body[-1].endswith("me: go")
    assert "agent:" not in handoff(r, "r1", user_only=True)["text"]
    cv = conversation(r, "r1")
    assert [(t["role"], t["text"]) for t in cv["turns"]][1] == ("assistant", "I propose plan A: a long explanation " * 5)
    assert cv["total"] == 4 and cv["next_offset"] is None
    ct = conversation(r, "r1", tools=True)
    assert [t["role"] for t in ct["turns"]] == ["user", "assistant", "user", "tool", "tool", "assistant"]
    assert ct["turns"][3]["text"] == "/x/a.py" and ct["turns"][4]["text"] == "pytest"
    page = conversation(r, "r1", limit=2)
    assert len(page["turns"]) == 2 and page["next_offset"] == 2 and conversation(r, "r1", offset=2)["turns"][0]["text"] == "go"
    assert [t["text"] for t in conversation(r, "r1", role="user")["turns"]] == ["build the thing", "go"]


def test_a_prompt_stored_twice_is_one_turn(root):
    """Claude Code writes a prompt when it is typed (or queued mid-turn, wrapped) and again when it is submitted."""
    wrap = ("The user sent a new message while you were working:\nshow root tree\n\nThis is how Claude Code surfaces messages "
            "the user sends mid-turn — within the running turn. Address the message above as you continue this turn.")
    write_parquet(f"{root}/parts/m5/text/2026-07.parquet", COLS, [
        row("build the thing", "2026-07-01T10:00:00.000Z", sid="r2-x"),
        row("build the thing", "2026-07-01T10:00:00.000Z", sid="r2-x", msgkey="dup-1"),
        row("on it", "2026-07-01T10:00:30.000Z", sid="r2-x", role="assistant"),
        row(wrap, "2026-07-01T10:01:00.000Z", sid="r2-x"),
        row("show root tree", "2026-07-01T10:12:00.000Z", sid="r2-x"),                       # 11 min later: the submit
        row("[Image #1] look\n[Image: source: /tmp/x/1.png]", "2026-07-01T10:13:00.000Z", sid="r2-x"),
        row("[Image #1] look", "2026-07-01T10:13:20.000Z", sid="r2-x"),
        row("go", "2026-07-01T10:20:00.000Z", sid="r2-x"),
        row("go", "2026-07-01T11:20:00.000Z", sid="r2-x")])                                  # an hour later: said again
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META, [{"sid": "r2-x", "tier": "main", "first_ts": "2026-07-01T10:00:00.000Z",
                  "last_ts": "2026-07-01T11:20:00.000Z", "n_rows": 9, "base": "r2-x.jsonl"}], types=META_TYPES)
    r = Relic5(root, duckdb.connect())
    asked = [t["text"] for t in recap(r, "r2", limit=0)["asked"]]
    assert len(asked) == 5 and asked[0] == "build the thing" and asked[1] == wrap and asked[3:] == ["go", "go"]
    assert handoff(r, "r2")["turns"] == 5


def _session_with_everything(root):
    write_parquet(f"{root}/parts/m5/text/2026-07.parquet", COLS, [
        row("build the thing", "2026-07-01T10:00:00.000Z", sid="r3-x"),
        row("on it, `code` here", "2026-07-01T10:05:00.000Z", sid="r3-x", role="assistant")])
    write_parquet(f"{root}/parts/m5/thinking/2026-07.parquet", COLS, [
        row("plan: read the file first", "2026-07-01T10:04:00.000Z", sid="r3-x", role="assistant")])
    write_parquet(f"{root}/parts/m5/tools/2026-07.parquet", COLS, [
        dict(row('{"command": "echo ```x```"}', "2026-07-01T10:04:30.000Z", sid="r3-x", role=""), name="Bash")])
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META, [{"sid": "r3-x", "tier": "main", "first_ts": "2026-07-01T10:00:00.000Z",
                  "last_ts": "2026-07-01T10:05:00.000Z", "n_rows": 4, "base": "r3-x.jsonl"}], types=META_TYPES)
    r = Relic5(root, duckdb.connect())
    names.build(root, duckdb.connect(), Parts(root))
    return r


def test_conversation_can_carry_thinking(root):
    r = _session_with_everything(root)
    assert [t["role"] for t in conversation(r, "r3")["turns"]] == ["user", "assistant"]          # off by default
    c = conversation(r, "r3", tools=True, thinking=True)["turns"]
    assert [(t["role"], t["kind"]) for t in c] == [("user", "text"), ("thinking", "thinking"), ("tool", "call"), ("assistant", "text")]
    assert c[1]["text"] == "plan: read the file first"
    assert [t["kind"] for t in conversation(r, "r3", thinking=True)["turns"]] == ["text", "thinking", "text"]


def test_export_markdown_folds_tools_and_thinking(root):
    from relic5.export import export_markdown
    e = export_markdown(_session_with_everything(root), "r3")
    assert e["uuid"] == "r3-x" and e["filename"] == "build-the-thing-r3-x.md"
    md = e["text"]
    assert md.startswith("# build the thing\n") and "## User" in md and "## Assistant" in md
    assert "<summary>Thinking</summary>" in md and "<summary>Tool: Bash</summary>" in md
    assert md.index("## User") < md.index("Thinking") < md.index("Tool: Bash") < md.index("## Assistant")
    assert "````\n" in md   # the tool call holds ``` inside, so its fence is longer


def test_a_subagent_is_read_from_its_parents_rows(root):
    """relic-scan files a sub-agent's rows under the session that started it; only the path of its file says whose they are.
    The reader asked for the agent's own id and opened it empty (2026-12-24)."""
    cols = COLS + ["src_path"]
    at = lambda text, ts, path, **kw: dict(row(text, ts, sid="p1-main", **kw), src_path=path)
    sub, other = "/h/.claude/projects/x/p1-main/subagents/agent-a1b2.jsonl", "/h/.claude/projects/x/p1-main/subagents/agent-a1b2c.jsonl"
    write_parquet(f"{root}/parts/m5/text/2026-07.parquet", cols, [
        at("the parent asks", "2026-07-01T10:00:00.000Z", "/h/.claude/projects/x/p1-main.jsonl"),
        at("find the bug", "2026-07-01T10:01:00.000Z", sub),
        at("it is in a.py", "2026-07-01T10:02:00.000Z", sub, role="assistant"),
        at("another agent's task", "2026-07-01T10:01:30.000Z", other)])
    write_parquet(f"{root}/parts/m5/tools/2026-07.parquet", cols, [dict(at('{"command": "rg bug"}', "2026-07-01T10:01:10.000Z", sub, role=""), name="Bash")])
    write_parquet(f"{root}/parts/m5/thinking/2026-07.parquet", cols, [at("where could it be", "2026-07-01T10:01:05.000Z", sub, role="thinking")])
    m = lambda sid, tier, parent: {"sid": sid, "tier": tier, "parent_sid": parent, "first_ts": "2026-07-01T10:00:00.000Z", "last_ts": "2026-07-01T10:02:00.000Z", "n_rows": 4, "base": sid + ".jsonl"}
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META, [m("p1-main", "main", None), m("a1b2", "subagent", "p1-main"), m("a1b2c", "subagent", "p1-main")], types=META_TYPES)
    r = Relic5(root, duckdb.connect())
    c = conversation(r, "relic5://session/a1b2", tools=True, thinking=True)
    assert [(t["role"], t["text"]) for t in c["turns"]] == [("user", "find the bug"), ("thinking", "where could it be"), ("tool", "rg bug"), ("assistant", "it is in a.py")]
    assert recap(r, "relic5://session/a1b2")["tools"] == {"Bash": 1}
    assert len(conversation(r, "p1-main")["turns"]) == 4   # the parent reads as before
