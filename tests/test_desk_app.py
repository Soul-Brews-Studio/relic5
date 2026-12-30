"""desk/relic5/feed.py: what goes from the hub's status to the app in Oracle Desk, and that nothing else does."""
import importlib.util, json
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "desk" / "relic5"
spec = importlib.util.spec_from_file_location("desk_feed", APP / "feed.py")
feed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feed)

NOW = datetime(2026, 1, 2, 3, 30, tzinfo=timezone.utc).timestamp()
STATUS = {"rows": {"text": 1200, "sessions": 30, "tools": 9}, "code": {"version": "1.2"}, "queue": {"embed": {"pending": 4}}, "backup": {"at": "2026-01-01T00:00:00Z"},
          "queries": {"per_hour": {"2026-01-02T03": {"n": 7}, "2026-01-01T04": {"n": 2}, "2026-01-01T03": {"n": 99}}, "last": [{"query": "a private word"}]},
          "freshness": {"machines": {"desktop": {"pushed_at": "2026-01-01T10:00:00+0700"}, "laptop": {"pushed_at": "2026-01-02T10:00:00+0700"}, "old-import": {"pushed_at": None}, "new": {"pushed_at": None}}}}


def test_numbers():
    n = feed.numbers(STATUS, NOW)
    assert n["messages"] == 1200 and n["sessions"] == 30 and n["waiting"] == 4 and n["version"] == "1.2"
    assert len(n["searches"]) == 24 and n["searches"][-1] == 7 and n["searches"][0] == 2       # the hour of now last, and not one hour more
    assert [m["name"] for m in n["machines"]] == ["laptop", "desktop", "new"] and n["machines"][-1]["sent"] == 0
    assert n["backup"] == 1767225600


def test_only_what_the_tool_names_goes_along():
    n = feed.numbers(STATUS, NOW)
    tool = json.loads((APP / "plugin.json").read_text(encoding="utf-8"))["tools"][0]["input"]["properties"]
    assert set(n) <= set(tool) and "a private word" not in json.dumps(n)


def test_a_hub_without_a_backup():
    assert feed.numbers({**STATUS, "backup": None}, NOW)["backup"] == 0
