"""#354: a smooth recency multiplier on the BM25 score, off by default."""
import os
from datetime import datetime, timezone

import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import fts
from relic5.parts import Parts
from relic5.query import Relic5, UsageError
from relic5.search import recency_boost

NOW = datetime(2026, 10, 23, 14, tzinfo=timezone.utc)


def hit(uid, ts, score, layer="prose"):
    return {"uid": uid, "ts": ts, "_score": score, "layer": layer}


def test_off_by_default_and_a_no_op_at_zero():
    rows = [hit("a", "2026-01-01T00:00:00Z", 2.0), hit("b", "2026-10-23T00:00:00Z", 1.9)]
    assert recency_boost(rows, 0.0, NOW) is rows


def test_a_close_score_goes_to_the_newer_hit_a_far_one_does_not():
    old, new = hit("old", "2026-06-01T00:00:00Z", 2.0), hit("new", "2026-10-23T00:00:00Z", 1.8)
    assert [r["uid"] for r in recency_boost([old, new], 0.3, NOW)] == ["new", "old"]
    far = hit("new", "2026-10-23T00:00:00Z", 1.0)
    assert [r["uid"] for r in recency_boost([old, far], 0.3, NOW)] == ["old", "new"]


def test_layers_keep_their_order():
    rows = [hit("prose-old", "2026-01-01T00:00:00Z", 1.0), hit("tool-new", "2026-10-23T00:00:00Z", 9.0, "tools")]
    assert [r["uid"] for r in recency_boost(rows, 5.0, NOW)] == ["prose-old", "tool-new"]


def test_unreadable_timestamps_are_not_boosted():
    assert [r["uid"] for r in recency_boost([hit("a", None, 2.0), hit("b", "bad", 1.0)], 1.0, NOW)] == ["a", "b"]


@pytest.fixture
def built(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    write_parquet(os.path.join(root, "parts/m5/text/2026-09.parquet"), COLS, [
        row("zebra stripes in september", "2026-09-25T00:00:00.000Z", sid="s7-old"),
        row("zebra stripes in october", "2026-10-22T00:00:00.000Z", sid="s8-new"),
    ])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    return Relic5(root, duckdb.connect())


def test_search_recency_reorders_close_hits_and_default_is_unchanged(built):
    base = [h["session_uuid"] for h in built.search("zebra", horizon="3m")["hits"]]
    assert "fallback" not in built.search("zebra", horizon="3m")   # the index answered, not the substring fallback
    boosted = [h["session_uuid"] for h in built.search("zebra", horizon="3m", recency=5)["hits"]]
    assert [h["uid"] for h in built.search("zebra", horizon="3m", recency=0)["hits"]] == [h["uid"] for h in built.search("zebra", horizon="3m")["hits"]]
    assert set(base) == set(boosted) == {"s7-old", "s8-new"} and boosted[0] == "s8-new"


def test_recency_is_validated_and_part_of_the_cursor(built):
    with pytest.raises(UsageError):
        built.search("zebra", recency=-1)
    with pytest.raises(UsageError):
        built.search("zebra", recency=11)
    a = built.search("zebra", horizon="3m", limit=1)["next_cursor"]
    with pytest.raises(UsageError):
        built.search("zebra", horizon="3m", limit=1, recency=2, cursor=a)


def test_indexed_hits_carry_marks(built):
    r = built.search("zebra stripes", horizon="3m")
    assert "fallback" not in r
    h = r["hits"][0]
    assert [h["text_snippet"][a:b] for a, b in h["snippet_marks"]] == ["zebra", "stripes"]


def test_the_fixture_eval_corpus_is_deterministic(monkeypatch):
    import sys
    monkeypatch.setenv("RELIC5_NOW", "")   # the script sets a clock for its whole process: the tests after this one get theirs back
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "eval"))
    import recency
    rows, items = recency.corpus(7)
    assert len(items) == 120 and len(rows) == 720 and rows == recency.corpus(7)[0]
    assert all(it["newest"].endswith("-m0") for it in items)
