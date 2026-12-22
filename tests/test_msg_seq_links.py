"""relic5://<YYYY-MM>/<msgkey>#<seq> and /r/<link> (#372). Session s1-aaaa of the conftest root, in order: SHARED (seq 0),
"deploy the hub on white" (1), the Thai line (2), the long message in two chunks (3)."""
import pytest
from fastapi.testclient import TestClient

from relic5 import links, mcp
from relic5.api import make_app
from relic5.doors import Doors
from relic5.query import NotFound, UsageError

H = {"Authorization": "Bearer tok-m5"}
KEY = "a" * 32


def test_format_and_split():
    assert links.msg_link("2026-10", KEY, 3) == f"relic5://2026-10/{KEY}#3" and links.msg_link("2026-10", KEY) == f"relic5://2026-10/{KEY}"
    assert links.split_msg_link(f"relic5://2026-10/{KEY}#3") == (f"relic5://2026-10/{KEY}", 3)
    assert links.split_msg_link(f"relic5://2026-10/{KEY}%233") == (f"relic5://2026-10/{KEY}", 3)   # a browser's encoded '#'
    assert links.split_msg_link(f"relic5://2026-10/{KEY}") == (f"relic5://2026-10/{KEY}", None)
    assert links.split_msg_link("relic5://session/s1#2") == ("relic5://session/s1#2", None)   # the session link is parse_session_link's
    for bad in ("#", "#x", "#-1", "#1.5", "#2#3"):
        with pytest.raises(UsageError, match="is not a message number"):
            links.split_msg_link(f"relic5://2026-10/{KEY}{bad}")


def test_hits_and_show_carry_the_at_link(relic):
    hit = relic.search("deploy")["hits"][0]
    assert hit["at_link"] == hit["link"] + "#1" and hit["link"] == f"relic5://2026-10/{hit['uid']}"   # the old link is kept
    r = relic.show(hit["at_link"], before=1, after=1)
    assert r["target"]["text"] == "deploy the hub on white" and r["at_link"] == hit["at_link"] and r["notes"] == []
    assert [x["at_link"].rsplit("#", 1)[1] for x in r["before"] + r["after"]] == ["0", "2"]
    tool = next(h for h in relic.search("rg hub", with_="tools")["hits"] if h["layer"] == "tools")
    assert tool["at_link"] is None   # a tool call has no place among the messages
    assert relic.tail(10)["rows"][0]["at_link"].count("#") == 1


def test_the_msgkey_wins_over_a_stale_seq(relic):
    hit = relic.search("deploy")["hits"][0]
    r = relic.show(f"{hit['link']}#9")
    assert r["target"]["text"] == "deploy the hub on white"
    assert any("said #9" in n and "#1 now" in n for n in r["notes"])
    with pytest.raises(UsageError, match="is not a message number"):
        relic.show(f"{hit['link']}#x")


def test_nearest_message_when_the_seq_is_past_the_end(relic):
    with pytest.raises(NotFound, match="no message 99"):
        relic.show("relic5://session/s1-aaaa#99")   # exact by default
    r = relic.show("relic5://session/s1-aaaa#99", nearest=True)
    assert r["target"]["seq"] == 3 and r["target"]["text"] == "first chunk of a long one"
    assert "past the end" in r["notes"][0] and "#3" in r["notes"][0]
    assert relic.show("relic5://session/s1-aaaa#2", nearest=True)["notes"] == []
    with pytest.raises(NotFound):
        relic.show("relic5://session/s9-none#4", nearest=True)
    assert mcp.run_tool(relic, "relic_show", {"id": "s1-aaaa", "seq": 50, "nearest": True})["target"]["seq"] == 3


def test_target_of_a_link(relic):
    hit = relic.search("deploy")["hits"][0]
    for link in (hit["link"], hit["at_link"], hit["link"] + "#44", hit["seq_link"], hit["uid"].split(":")[0]):
        t = links.target(relic, link)
        assert (t["sid"], t["seq"]) == ("s1-aaaa", 1), link
    assert links.target(relic, "relic5://session/s1-aaaa#77")["seq"] == 3
    assert links.reader_path("s1-aaaa", 1) == "/#open=s1-aaaa&at=1"
    tool = next(h for h in relic.search("rg hub", with_="tools")["hits"] if h["layer"] == "tools")
    with pytest.raises(NotFound, match="no place to open"):
        links.target(relic, tool["link"])


def _client(root):
    tokens = {"m5": "tok-m5"}
    return TestClient(make_app(root, tokens, Doors(tokens, enabled=False)), follow_redirects=False)


def test_r_redirects_to_the_page_at_the_message(root, relic):
    c = _client(root)
    hit = relic.search("deploy")["hits"][0]
    want = "/#open=s1-aaaa&at=1"
    for path in (f"/r/{hit['link']}%231", f"/r/{hit['at_link'].replace('#', '%23')}", f"/r/{hit['link']}?at=1",
                 f"/r/{hit['link'].removeprefix('relic5://')}", f"/r/{hit['uid']}", "/r/session/s1-aaaa?at=1", "/r/relic5://session/s1-aaaa%231"):
        r = c.get(path, headers=H)
        assert r.status_code == 302 and r.headers["location"] == want, (path, r.status_code, r.text[:100])
    r = c.get("/r/relic5://session/s1-aaaa%2399", headers=H)   # past the end: the nearest message
    assert r.status_code == 302 and r.headers["location"] == "/#open=s1-aaaa&at=3"
    r = c.get(f"/r/{hit['link']}%231", headers=H | {"Accept": "text/html"})
    assert r.headers["location"] == want


def test_r_refuses_what_it_cannot_open(root):
    c = _client(root)
    assert c.get("/r/relic5://2026-10/" + KEY, headers=H).status_code == 404
    assert c.get("/r/relic5://2026-10/" + KEY + "%23x", headers=H).status_code == 400
    assert c.get("/r/relic5://session/s1-aaaa", headers=H).status_code == 400   # a whole session: no message to open at
    assert c.get("/r/relic5://session/s9-none%233", headers=H).status_code == 404
    assert c.get("/r/relic5://2026-10/" + KEY, headers={"Authorization": "Bearer wrong"}).status_code in (401, 403)


def _cli(root, tmp_path, *a):
    import os, subprocess, sys
    env = dict(os.environ, HOME=str(tmp_path), RELIC5_ROOT=root, RELIC5_LOCAL="1", RELIC5_URL="http://127.0.0.1:9",
               RELIC5_TOKEN_FILE="/nonexistent/token")
    return subprocess.run([sys.executable, "-m", "relic5.cli", *a], capture_output=True, text=True, env=env)


def test_cli_prints_the_at_link(root, relic, tmp_path):
    hit = relic.search("deploy")["hits"][0]
    r = _cli(root, tmp_path, "search", "deploy")
    assert r.returncode == 0, r.stderr
    assert any(ln.strip() == hit["at_link"] for ln in r.stdout.splitlines()), r.stdout
    r = _cli(root, tmp_path, "show", hit["at_link"], "--before", "0", "--after", "0")
    assert r.returncode == 0, r.stderr
    assert any(ln.strip() == hit["at_link"] for ln in r.stdout.splitlines()) and "deploy the hub on white" in r.stdout
