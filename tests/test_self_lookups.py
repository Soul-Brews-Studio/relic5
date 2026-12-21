"""relic's own MCP calls are the layer "self", not "tools": a search does not find earlier searches (#357)."""
import json, os

import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import fts, parts
from relic5.explain import explain
from relic5.parts import Parts
from relic5.query import Relic5, UsageError

OWN = ["mcp__relic5__relic_search", "mcp__relic3__relic_show", "mcp__relic__relic_sessions", "mcp__plugin_x_relic5__relic_found"]
OTHER = ["Bash", "mcp__fleet__fleet_send", "mcp__notes__relic_search", "relic_search", None]


def call(name, ts):
    return row(json.dumps({"query": f"zebra {name}", "at": ts}), ts, role="tool") | {"kind": "call", "name": name}


@pytest.fixture
def calls(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    for month in ("2026-09", "2026-10"):   # history and open
        write_parquet(os.path.join(root, f"parts/m5/tools/{month}.parquet"), COLS,
                      [call(n, f"{month}-02T00:00:{i:02}.000Z") for i, n in enumerate(OWN + OTHER)])
    return root


def index(root):
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    return fts.build(root, con, log=lambda s: None)


def found(r, with_, how="search"):
    res = getattr(r, how)("zebra", with_=with_, limit=50)
    assert "fallback" not in res
    return sorted((h["layer"], h["text_snippet"].split("zebra ")[1].split('"')[0]) for h in res["hits"])


def want(layer, names):
    return [(layer, str(n)) for n in names for _ in range(2)]


@pytest.mark.parametrize("how", ["search", "search_ilike"])
def test_tools_and_all_leave_own_calls_out_and_self_has_them(calls, how):
    index(calls)
    r = Relic5(calls, duckdb.connect())
    others, own = want("tools", OTHER), want("self", OWN)
    assert found(r, "tools", how) == found(r, "all", how) == sorted(others)
    assert found(r, "self", how) == sorted(own)
    assert found(r, "tools,self", how) == sorted(others + own)
    assert found(r, None, how) == []
    with pytest.raises(UsageError, match="self"):
        getattr(r, how)("zebra", with_="selfish")


def test_an_own_call_still_opens_by_its_link(calls):
    index(calls)
    r = Relic5(calls, duckdb.connect())
    hit = r.search("zebra", with_="self")["hits"][0]
    assert "zebra" in r.show(hit["link"])["target"]["text"]


def test_explain_counts_the_layer_it_is_asked_for(calls):
    index(calls)
    r = Relic5(calls, duckdb.connect())
    assert explain(r, "zebra", "tools")["terms"][0]["rows"] == 2 * len(OTHER)
    assert explain(r, "zebra", "self")["terms"][0]["rows"] == 2 * len(OWN)


def test_an_older_index_is_rebuilt_once_for_tools_only(calls, monkeypatch):
    with monkeypatch.context() as m:   # as built before #357: one tools layer, no rule in its signature
        m.setattr(fts, "LAYER_WHERE", {})
        m.setattr(fts, "LAYERS", {k: v for k, v in fts.LAYERS.items() if k != "self"})
        index(calls)
    assert len(found(Relic5(calls, duckdb.connect()), "tools")) == 2 * len(OWN + OTHER)
    assert sorted(index(calls)) == ["self_history", "self_open", "tools_history", "tools_open"]
    assert found(Relic5(calls, duckdb.connect()), "tools") == sorted(want("tools", OTHER))
    assert index(calls) == []


def test_a_hub_with_no_own_calls_does_not_rebuild_the_empty_layer(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    assert not [t for t in index(root) if t.startswith("self")]
    gens = sorted(os.listdir(fts.search_dir(root)))
    assert index(root) == [] and sorted(os.listdir(fts.search_dir(root))) == gens   # nothing planned: no new generation
    assert Relic5(root, duckdb.connect()).search("hub", with_="self", limit=50)["hits"]   # prose answers, no error


def test_the_rule_covers_the_tools_stream_exactly_once():
    assert set(parts.LAYER_WHERE) == {l for l, s in fts.LAYERS.items() if s == ("tools",)}
