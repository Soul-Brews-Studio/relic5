"""A channel message (Discord, MQTT, …) stands in a tag of eight ids, longer than a name or an ask: every place that shows
it reads `nat: the words` (channel.py). The stored text keeps the tag."""
import time

import duckdb

from relic5 import channel, names
from relic5.context import ASK_W, clip
from relic5.recap import handoff
from relic5.search import snippet_marks
from relic5.session_readings import display_title
from relic5.timetravel import one_line

IDS = 'chat_id="1410000000000000001" message_id="1420000000000000002"'
MORE = 'user_id="1000000000000000003" ts="2026-12-01T10:11:00.000Z" tagged="true" channel="general"'


def msg(words: str, user: str = ' user="nat"') -> str:
    return f'<channel source="plugin:discord:discord" {IDS}{user} {MORE}>\n{words}\n</channel>'


def test_a_name_and_an_ask_show_the_words():
    assert names.name_of(msg("please deploy   the hub")) == "please deploy the hub"
    assert one_line(msg("please deploy\nthe hub")) == "nat: please deploy the hub"
    assert clip(msg("please deploy the hub"), ASK_W) == "nat: please deploy the hub"
    assert one_line(msg("no name", "")) == "no name"
    assert one_line(msg("")) == "nat:" and names.name_of(msg("")) == "(untitled)"   # a file and no words
    assert one_line(msg("one") + "\n" + msg("two", ' user="beta"')) == "nat: one beta: two"
    # a generic first message still gives way to what the session was about
    assert display_title(names.name_of(msg("hello")), None, {"focus": "deploying the hub"}) == "deploying the hub"


def test_a_message_sent_while_the_agent_worked():
    t = ("The user sent a new message while you were working:\n" + msg("stop please") + "\n\nThis is how Claude Code surfaces messages "
         "the user sends mid-turn. Address the message above as you continue this turn.")
    assert one_line(t) == "nat: stop please"


def test_a_text_that_quotes_the_tag_is_left_alone():
    for t in ("what does " + msg("x") + " mean?", "<channels>\nx\n</channels>", "plain words", ""):
        assert channel.plain(t) == t and channel.said(t) == t


def test_a_long_run_of_blanks_costs_nothing():
    t0 = time.monotonic()
    t = msg("a" + " " * 200_000 + "b")
    assert channel.said(t).startswith("nat: a ") and len(channel.plain(t)) == len(t)
    channel.said("<channel " + " " * 200_000 + "x")
    assert time.monotonic() - t0 < 2


def test_offsets_stay_in_the_text_a_snippet_is_cut_from():
    t = msg("ลอง deploy the hub 🎉", ' user=" นัท 🎉 "')
    p = channel.plain(t)
    assert len(p) == len(t) and p.index("deploy") == t.index("deploy") and p.split() == ["นัท", "🎉:", "ลอง", "deploy", "the", "hub", "🎉"]


def test_a_snippet_shows_the_name_and_the_words():
    t, m = snippet_marks(msg("please deploy the hub on white"), ["hub", "discord"])
    assert t == "nat: please deploy the hub on white" and [t[a:b] for a, b in m] == ["hub"]
    t, m = snippet_marks(msg("please deploy the hub"), [])   # a semantic match
    assert (t, m) == ("nat: please deploy the hub", [])
    t, m = snippet_marks(msg("please deploy the hub"), ["1410000000000000001"])   # only the tag holds it: the hit explains itself
    assert "chat_id=" in t and [t[a:b] for a, b in m] == ["1410000000000000001"]
    assert snippet_marks('<channel user="nat">x</channel>', ["x"]) == ("nat: x", [[5, 6]])
    long = msg("a " * 60 + "needle " + "b " * 60)
    t, m = snippet_marks(long, ["needle"])
    assert t.startswith("…") and t.endswith("…") and "nat" not in t and [t[a:b] for a, b in m] == ["needle"]


def test_a_handoff_names_who_wrote(root, monkeypatch):
    from relic5 import recap
    from relic5.query import Relic5
    turns = [{"role": r, "ts": f"2026-12-01T10:1{i}:00.000Z", "ts_th": f"2026-12-01T17:1{i}:00.000", "text": t}
             for i, (r, t) in enumerate([("user", msg("deploy the hub\n\nthen tell me")), ("assistant", "done"), ("user", "thanks")])]
    monkeypatch.setattr(recap, "_turns", lambda relic, sid: turns)
    text = handoff(Relic5(root, duckdb.connect()), "s1", user_only=True)["text"]
    assert "] nat: deploy the hub\n\nthen tell me\n" in text and "me: thanks" in text and "chat_id" not in text


def test_the_recap_in_the_terminal(monkeypatch, capsys):
    from relic5 import cli
    r = {"uuid": "s1", "name": "n", "repo": "r", "startedAt": "2026-12-01T10:00:00.000Z", "endedAt": "2026-12-01T11:00:00.000Z",
         "turns": {"user": 1, "shown": 1, "all": 1}, "asked": [{"ts": "2026-12-01T10:11:00.000Z", "text": msg("please deploy the hub")}],
         "tools": {}, "files_edited": {}, "ended": None, "more": None}
    monkeypatch.setattr(cli, "call", lambda path, params: r)
    cli.main(["recap", "s1"])
    assert "  nat: please deploy the hub\n" in capsys.readouterr().out
