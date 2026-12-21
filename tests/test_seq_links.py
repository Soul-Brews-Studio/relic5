"""relic5://session/<sid>#<seq> (#353): a link that opens one message of a session, read and written everywhere a link is.
Session s1-aaaa of the conftest root, in order: SHARED (seq 0), "deploy the hub on white" (1), the Thai line (2), the long
message in two chunks (3)."""
import duckdb
import pytest
from fastapi.testclient import TestClient

from conftest import SHARED
from relic5 import fts, mcp, timetravel
from relic5.api import make_app
from relic5.doors import Doors
from relic5.parts import Parts
from relic5.query import NotFound, Relic5, UsageError, parse_session_link, session_link

H = {"Authorization": "Bearer tok-m5"}


def test_parse_with_and_without_seq():
    assert parse_session_link("relic5://session/s1-aaaa#3") == ("s1-aaaa", 3)
    assert parse_session_link("  relic5://session/s1-aaaa#0 ") == ("s1-aaaa", 0)
    assert parse_session_link("relic5://session/s1-aaaa%233") == ("s1-aaaa", 3)   # a browser's encoded '#'
    assert parse_session_link("relic5://session/s1-aaaa") == ("s1-aaaa", None)
    assert parse_session_link("relic5://2026-10/" + "a" * 32) is None
    assert parse_session_link("s1-aaaa") is None
    assert session_link("s1-aaaa", 3) == "relic5://session/s1-aaaa#3" and session_link("s1-aaaa") == "relic5://session/s1-aaaa"


@pytest.mark.parametrize("bad", ["relic5://session/s1-aaaa#", "relic5://session/s1-aaaa#abc", "relic5://session/s1-aaaa#-1",
                                 "relic5://session/s1-aaaa#1.5", "relic5://session/s1-aaaa#2#3"])
def test_bad_seq_is_a_clear_error(bad):
    with pytest.raises(UsageError, match="is not a message number"):
        parse_session_link(bad)


def test_no_session_id_is_refused():
    with pytest.raises(UsageError, match="no session id"):
        parse_session_link("relic5://session/#2")


def test_show_opens_the_message_with_its_neighbours(relic):
    r = relic.show("relic5://session/s1-aaaa#1", before=1, after=1)
    assert r["target"]["text"] == "deploy the hub on white"
    assert r["seq_link"] == r["target"]["seq_link"] == "relic5://session/s1-aaaa#1" and r["target"]["seq"] == 1
    assert [(x["text"][:6], x["seq"], x["seq_link"]) for x in r["before"]] == [("hub sh", 0, "relic5://session/s1-aaaa#0")]
    assert [(x["text"][:6], x["seq"]) for x in r["after"]] == [("ทดสอบภ", 2)]
    assert r["link"].startswith("relic5://2026-10/")   # the msgkey link stays
    # the same as the session id + seq it was always given, and as seq beside a bare session link
    assert relic.show("s1-aaaa", seq=1)["target"]["msgkey"] == r["target"]["msgkey"]
    assert relic.show("relic5://session/s1-aaaa", seq=1)["target"]["msgkey"] == r["target"]["msgkey"]
    assert relic.show("relic5://session/s1-aaaa#3")["target"]["text"] == "first chunk of a long one"


def test_show_link_errors(relic):
    with pytest.raises(UsageError, match="names a whole session"):
        relic.show("relic5://session/s1-aaaa")
    with pytest.raises(UsageError, match="names message 1, seq says 2"):
        relic.show("relic5://session/s1-aaaa#1", seq=2)
    with pytest.raises(UsageError, match="is not a message number"):
        relic.show("relic5://session/s1-aaaa#x")
    with pytest.raises(UsageError, match="count from 0"):
        relic.show("s1-aaaa", seq=-1)
    with pytest.raises(NotFound, match="no message 99"):
        relic.show("relic5://session/s1-aaaa#99")
    with pytest.raises(NotFound):
        relic.show("relic5://session/s1-aa#0")   # a link names the session exactly; a prefix is for the bare id + seq


def test_every_seq_link_opens_its_own_message(relic):
    """The round trip: the seq printed next to a message opens that same message."""
    for q in ("hub", "ภาษาไทย", "long one"):
        for h in relic.search(q)["hits"]:
            assert h["seq_link"], h
            assert relic.show(h["seq_link"])["target"]["msgkey"] == h["uid"].split(":")[0]


def test_search_hits_carry_the_seq_link_and_keep_the_old_one(relic):
    hit = relic.search("deploy")["hits"][0]
    assert hit["seq"] == 1 and hit["seq_link"] == "relic5://session/s1-aaaa#1"
    assert hit["link"] == f"relic5://2026-10/{hit['uid']}" and relic.show(hit["link"])["target"]["text"] == "deploy the hub on white"
    shared = relic.search("shared")["hits"][0]   # held by two machines: counted once
    assert shared["uid"] == SHARED["msgkey"] and shared["seq"] == 0
    assert relic.search("second chunk")["hits"][0]["seq_link"] == "relic5://session/s1-aaaa#3"   # a later chunk: its message
    tool = next(h for h in relic.search("rg hub", with_="tools")["hits"] if h["layer"] == "tools")
    assert tool["seq"] is None and tool["seq_link"] is None   # a tool call has no place among the messages
    tshow = relic.show(tool["link"], before=1, after=1)
    assert tshow["seq_link"] is None and tshow["before"][0]["seq_link"] == "relic5://session/s1-aaaa#1"


def test_bm25_hits_carry_the_seq_link(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    r = Relic5(root, duckdb.connect())
    res = r.search("deploy white")
    assert "fallback" not in res
    hit = res["hits"][0]
    assert hit["seq_link"] == "relic5://session/s1-aaaa#1" and hit["link"] == f"relic5://2026-10/{hit['uid']}"
    mba = r.search("hub from the mba", horizon="archive")["hits"][0]
    assert mba["seq_link"] == "relic5://session/s3-cccc#0"
    tools = [h for h in r.search("rg", with_="tools")["hits"] if h["layer"] == "tools"]
    assert tools and all(h["seq_link"] is None for h in tools)


def test_mcp_show_and_at_take_the_link(relic):
    r = mcp.run_tool(relic, "relic_show", {"id": "relic5://session/s1-aaaa#2", "before": 0, "after": 0})
    assert r["target"]["role"] == "assistant" and r["seq_link"] == "relic5://session/s1-aaaa#2"
    a = timetravel.at(relic, "relic5://session/s1-aaaa#1", span="10m")
    assert a["hit"]["target"]["text"] == "deploy the hub on white" and a["moment"] == "2026-10-23T10:00:00.000Z"
    ok, (kind, err) = mcp.call_tool(relic, "relic_show", {"id": "relic5://session/s1-aaaa#nope"})
    assert not ok and kind == "usage" and "#nope is not a message number" in err


def test_api_show_takes_the_link(root):
    tokens = {"m5": "tok-m5"}
    c = TestClient(make_app(root, tokens, Doors(tokens, enabled=False)))
    r = c.get("/api/show", params={"id": "relic5://session/s1-aaaa#1", "before": "0", "after": "0"}, headers=H)
    assert r.status_code == 200 and r.json()["target"]["text"] == "deploy the hub on white"
    assert c.get("/api/show", params={"id": "relic5://session/s1-aaaa#x"}, headers=H).status_code == 400
    assert c.get("/api/show", params={"id": "relic5://session/s1-aaaa#99"}, headers=H).status_code == 404
    hits = c.get("/api/search", params={"q": "deploy"}, headers=H).json()["hits"]
    assert hits[0]["seq_link"] == "relic5://session/s1-aaaa#1" and hits[0]["link"].startswith("relic5://2026-10/")


def test_session_tools_take_a_seq_link(relic):
    """A printed seq_link pasted into the session tools names its session; the #seq does not make it 'no session'."""
    link = relic.search("deploy")["hits"][0]["seq_link"]
    assert link == "relic5://session/s1-aaaa#1"
    assert mcp.run_tool(relic, "relic_session", {"id": link})["uuid"] == "s1-aaaa"
    assert mcp.run_tool(relic, "relic_session", {"id": "relic5://session/s1-aaaa%231"})["uuid"] == "s1-aaaa"
    assert mcp.run_tool(relic, "relic_chain", {"id": link})["target"] == "s1-aaaa"
    assert mcp.run_tool(relic, "relic_recap", {"id": link})["uuid"] == "s1-aaaa"
    ok, (kind, err) = mcp.call_tool(relic, "relic_session", {"id": "relic5://session/s1-aaaa#x"})
    assert not ok and kind == "usage" and "#x is not a message number" in err
