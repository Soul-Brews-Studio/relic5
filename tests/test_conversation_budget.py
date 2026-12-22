"""#371: a transcript page has a character budget and says how to read on; relic_handoff is an MCP tool."""
import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import mcp, names
from relic5.parts import Parts
from relic5.query import Relic5, UsageError
from relic5.recap import conversation, handoff

META = ["sid", "tier", "parent_sid", "proj", "cat", "engine", "first_ts", "last_ts", "n_rows", "base", "months", "text_rows", "text_msgs",
        "user_text", "assistant_text", "thinking", "tool_calls", "tool_results", "tool_errors"]
META_TYPES = {"n_rows": "BIGINT", "months": "VARCHAR[]", **{k: "BIGINT" for k in META[11:]}}


@pytest.fixture
def r(root):
    write_parquet(f"{root}/parts/m5/text/2026-07.parquet", COLS, [
        row("build the thing", "2026-07-01T10:00:00.000Z", sid="b1-x"),
        row("A" * 500, "2026-07-01T10:05:00.000Z", sid="b1-x", role="assistant"),
        row("go", "2026-07-01T10:10:00.000Z", sid="b1-x"),
        row("done", "2026-07-01T12:10:00.000Z", sid="b1-x", role="assistant")])
    write_parquet(f"{root}/parts/m5/tools/2026-07.parquet", COLS, [
        dict(row('{"description": "run it\\nnow", "command": "pytest   -q\\n  tests/"}', "2026-07-01T10:12:00.000Z", sid="b1-x", role=""), name="Bash")])
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META,
                  [{"sid": "b1-x", "tier": "main", "first_ts": "2026-07-01T10:00:00.000Z", "last_ts": "2026-07-01T12:10:00.000Z", "n_rows": 5, "base": "b1-x.jsonl"}],
                  types=META_TYPES)
    rel = Relic5(root, duckdb.connect())
    names.build(root, duckdb.connect(), Parts(root))
    return rel


def test_the_last_page_says_end_and_an_unfinished_one_says_where_to_go(r):
    assert conversation(r, "b1")["hint"] == "End of transcript."
    p = conversation(r, "b1", limit=2)
    assert p["hint"] == "next: offset=2" and p["next_offset"] == 2


def test_max_message_chars_cuts_one_message_and_says_how_much(r):
    t = conversation(r, "b1", max_message_chars=100)["turns"]
    assert t[1]["text"].startswith("A" * 100) and t[1]["text"].endswith("[…+400 chars]") and t[1]["chars"] == 500 and t[1]["truncated"]
    assert t[0]["text"] == "build the thing" and "truncated" not in t[0]


def test_max_chars_ends_the_page_and_the_hint_continues_it(r):
    p = conversation(r, "b1", max_chars=100)   # turn 0 (15) fits, the 500-char reply does not
    assert [t["text"] for t in p["turns"]] == ["build the thing"] and p["hint"] == "next: offset=1"
    q = conversation(r, "b1", offset=1, max_chars=100)   # one turn always comes, cut to the budget
    assert len(q["turns"]) == 1 and q["turns"][0]["text"].startswith("A" * 100) and q["hint"] == "next: offset=2"
    seen, off = [], 0
    while off is not None:
        pg = conversation(r, "b1", offset=off, max_chars=600)
        seen += [t["text"] for t in pg["turns"]]
        off = pg["next_offset"]
    assert seen == [t["text"] for t in conversation(r, "b1")["turns"]]


def test_tool_calls_are_one_line_unless_unfolded(r):
    call = [t for t in conversation(r, "b1", tools=True)["turns"] if t["role"] == "tool"][0]
    assert call["text"] == "run it now · pytest -q tests/"
    raw = [t for t in conversation(r, "b1", tools=True, fold_tools=False)["turns"] if t["role"] == "tool"][0]
    assert raw["text"] == "run it\nnow · pytest -q tests/"
    assert len([t for t in conversation(r, "b1", tools=True)["turns"]]) == 5


def test_mcp_conversation_budget_and_offset(r):
    out = mcp.run_tool(r, "relic_conversation", {"id": "b1", "max_message_chars": 50})
    assert out["turns"][1]["truncated"] and out["hint"] == "End of transcript."
    assert mcp.run_tool(r, "relic_conversation", {"id": "b1", "offset": 2})["turns"][0]["text"] == "go"
    assert "truncated" not in mcp.run_tool(r, "relic_conversation", {"id": "b1", "max_message_chars": 0})["turns"][1]
    p = mcp.run_tool(r, "relic_conversation", {"id": "b1", "max_chars": 100})
    assert p["hint"] == "next: offset=1"
    with pytest.raises(UsageError):
        mcp.run_tool(r, "relic_conversation", {"id": "b1", "max_chars": -1})


def test_mcp_handoff_is_the_cli_handoff(r):
    out = mcp.run_tool(r, "relic_handoff", {"id": "b1"})
    assert out == handoff(r, "b1") and "me: go" in out["text"] and "agent:" in out["text"]
    assert "agent:" not in mcp.run_tool(r, "relic_handoff", {"id": "b1", "user_only": True})["text"]
    assert "relic_handoff" in [t["name"] for t in mcp.TOOLS]


def test_two_cuts_still_report_the_original_size(r):
    t = conversation(r, "b1", offset=1, max_chars=100, max_message_chars=300)["turns"][0]
    assert t["chars"] == 500 and t["text"].endswith("[…+400 chars]") and t["text"].startswith("A" * 100)


def test_every_turn_carries_its_offset_so_a_cut_one_can_be_read_whole(r):
    p = conversation(r, "b1", offset=1, limit=2, max_message_chars=10)
    assert [t["n"] for t in p["turns"]] == [1, 2]
    whole = conversation(r, "b1", offset=p["turns"][0]["n"], limit=1)["turns"][0]
    assert whole["text"] == "A" * 500


def test_http_route_takes_the_budget_params(r):
    from relic5 import routes
    code, out = routes.conversation(r, "b1", offset=1, max_chars=60, max_message_chars=50, fold=0)
    assert code == 200 and out["turns"][0]["chars"] == 500 and out["hint"] == "next: offset=2"


def test_cli_max_chars_is_one_page_and_from_seq_is_offset(r, monkeypatch, capsys):
    from relic5 import cli, routes
    seen = []

    def fake(path, params, timeout=60):
        seen.append(dict(params))
        return routes.conversation(r, params["id"], int(params["offset"]), int(params["limit"]), int(params.get("tools", 0)),
                                   max_chars=int(params.get("max_chars", 0)), max_message_chars=int(params.get("max_message_chars", 0)))[1]
    monkeypatch.setattr(cli, "call", fake)
    cli._main(["conversation", "b1", "--max-chars", "100"])
    out = capsys.readouterr().out
    assert len(seen) == 1 and "build the thing" in out and "done" not in out and out.rstrip().endswith("next: --offset 1")
    cli._main(["conversation", "b1", "--offset", "2"])
    assert seen[-1]["offset"] == "2" and "End of transcript." in capsys.readouterr().out
    cli._main(["conversation", "b1", "--max-chars", "0"])   # 0 is no budget: pages to the end
    assert "done" in capsys.readouterr().out


def _c1(root):
    write_parquet(f"{root}/parts/m5/text/2026-08.parquet", COLS, [
        row("hi", "2026-08-01T10:00:00.000Z", sid="c1-x"),
        row("B" * 40000, "2026-08-01T10:05:00.000Z", sid="c1-x", role="assistant")])
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", META,
                  [{"sid": "c1-x", "tier": "main", "first_ts": "2026-08-01T10:00:00.000Z", "last_ts": "2026-08-01T10:05:00.000Z", "n_rows": 2, "base": "c1-x.jsonl"}],
                  types=META_TYPES)
    rel = Relic5(root, duckdb.connect())
    names.build(root, duckdb.connect(), Parts(root))
    return rel


def test_mcp_defaults_cut_and_a_whole_re_read_is_not_cut_again(root):
    rel = _c1(root)
    dflt = mcp.run_tool(rel, "relic_conversation", {"id": "c1", "offset": 1})["turns"][0]
    assert dflt["truncated"] and dflt["chars"] == 40000 and len(dflt["text"]) < 4100
    whole = mcp.run_tool(rel, "relic_conversation", {"id": "c1", "offset": 1, "limit": 1, "max_message_chars": 0})["turns"][0]
    assert whole["text"] == "B" * 40000 and "truncated" not in whole


def test_an_explicit_max_chars_is_honoured_with_limit_one(root):
    from relic5 import routes
    rel = _c1(root)
    t = conversation(rel, "c1", offset=1, limit=1, max_chars=1000)["turns"][0]
    assert 1000 <= len(t["text"]) < 1100 and t["truncated"]
    code, out = routes.conversation(rel, "c1", 1, 1, 0, max_chars=1000)
    assert code == 200 and len(out["turns"][0]["text"]) < 1100
    m = mcp.run_tool(rel, "relic_conversation", {"id": "c1", "offset": 1, "limit": 1, "max_message_chars": 0, "max_chars": 1000})["turns"][0]
    assert len(m["text"]) < 1100 and m["truncated"]


def test_a_folded_tool_call_cut_reports_its_real_length(r, root):
    write_parquet(f"{root}/parts/m5/tools/2026-08.parquet", COLS, [
        dict(row('{"description": "' + "w " * 150 + '", "command": "ls"}', "2026-07-01T10:20:00.000Z", sid="b1-x", role=""), name="Bash")])
    r2 = Relic5(root, duckdb.connect())
    raw = [x for x in conversation(r2, "b1", tools=True, fold_tools=False)["turns"] if x["role"] == "tool" and "ww" not in x["text"] and len(x["text"]) > 200][0]["text"]
    call = [x for x in conversation(r2, "b1", tools=True, max_message_chars=50)["turns"] if x["role"] == "tool" and x["ts"] > "2026-07-01T10:15"][0]
    assert call["truncated"] and call["chars"] == len(raw) and call["text"].endswith(f"[…+{len(raw) - 50} chars]")


def test_cli_max_chars_zero_pages_to_the_end(monkeypatch, capsys):
    from relic5 import cli
    pages = iter([{"uuid": "u", "total": 2, "startedAt": "2026-07-01T00:00:00Z", "endedAt": "2026-07-01T00:00:00Z", "next_offset": 1,
                   "turns": [{"role": "user", "ts_th": "2026-07-01T10:00", "text": "one"}]},
                  {"uuid": "u", "total": 2, "startedAt": "2026-07-01T00:00:00Z", "endedAt": "2026-07-01T00:00:00Z", "next_offset": None, "hint": "End of transcript.",
                   "turns": [{"role": "user", "ts_th": "2026-07-01T10:01", "text": "two"}]}])
    monkeypatch.setattr(cli, "call", lambda path, params, timeout=60: next(pages))
    cli._main(["conversation", "u", "--max-chars", "0"])
    out = capsys.readouterr().out
    assert "one" in out and "two" in out and out.rstrip().endswith("End of transcript.")
