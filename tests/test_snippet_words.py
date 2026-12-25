"""#354 review: whole-word marks for Latin terms, the best-hit anchor, code-point marks, recency paging, the TUI rows."""
import os
from datetime import datetime, timedelta, timezone

import duckdb
import pytest

from conftest import COLS, row, write_parquet
from relic5 import fts, tui
from relic5.parts import Parts
from relic5.query import Relic5
from relic5.search import snippet_marks


def shown(text, marks):
    return [text[a:b] for a, b in marks]


def test_a_common_word_does_not_push_the_rare_one_out_of_the_snippet():
    t, m = snippet_marks("Use the " + "x" * 150 + " parquet writer", ["the", "parquet"])
    assert "parquet" in shown(t, m)


def test_a_short_word_is_not_marked_inside_other_words():
    text = "a deployment in staging " + "y" * 200 + " kubernetes"
    t, m = snippet_marks(text, ["a", "kubernetes"])
    assert shown(t, m) == ["kubernetes"]
    t, m = snippet_marks("we were told we could", ["we"])
    assert shown(t, m) == ["we", "we"]


def test_thai_terms_still_match_inside_text():
    t, m = snippet_marks("ระบบค้นหาข้อความ", ["ค้นหา"])
    assert shown(t, m) == ["ค้นหา"]


def test_marks_are_code_points_so_an_emoji_before_a_mark_is_fine_in_python():
    t, m = snippet_marks("🎉🎉 deploy the parquet file", ["parquet"])
    assert m == [[14, 21]] and shown(t, m) == ["parquet"]


def test_the_fallback_snippet_is_anchored_on_the_best_hit(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")   # by the real clock the row left the 3m window on 2026-12-24
    write_parquet(os.path.join(root, "parts/m5/text/2026-09.parquet"), COLS, [
        row("Use the " + "x" * 120 + " parquet writer " + "z" * 60, "2026-09-25T00:00:00.000Z", sid="s1")])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    h = Relic5(root, duckdb.connect()).search("the parquet", horizon="3m")["hits"][0]
    assert "parquet" in shown(h["text_snippet"], h["snippet_marks"])


def test_recency_on_a_substring_match_is_reported_and_validated(root):
    write_parquet(os.path.join(root, "parts/m5/text/2026-09.parquet"), COLS, [row("zebra here", "2026-09-25T00:00:00.000Z", sid="s1")])
    r = Relic5(root, duckdb.connect())
    assert r.search("zebra", recency=2).get("recency_applied") is False
    assert "recency_applied" not in r.search("zebra")
    from relic5.query import UsageError
    with pytest.raises(UsageError):
        r.search("zebra", recency=99)


def test_recency_pages_joined_equal_one_big_page(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    rows = []
    for i in range(80):
        day = 1 + (i * 7) % 80   # ages 1-80 days, all different
        ts = (datetime(2026, 10, 23, tzinfo=timezone.utc) - timedelta(days=day)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        rows.append(row(f"zebra item{i} " + "pad " * (i % 9), ts, sid=f"s{i}"))
    write_parquet(os.path.join(root, "parts/m5/text/2026-09.parquet"), COLS, rows)
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    r = Relic5(root, duckdb.connect())
    whole = [h["uid"] for h in r.search("zebra", horizon="archive", limit=60, recency=3)["hits"]]
    paged, cur = [], None
    while len(paged) < 60:
        p = r.search("zebra", horizon="archive", limit=5, recency=3, cursor=cur)
        assert "fallback" not in p
        paged += [h["uid"] for h in p["hits"]]
        cur = p["next_cursor"]
        if not cur:
            break
    assert len(set(paged)) == len(paged) and paged == whole[:len(paged)] and len(paged) == 60


def test_tui_rows_carry_marks_shifted_past_the_prefix():
    h = {"ts": "2026-10-23T10:00:00.000Z", "machines": ["m5"], "role": "user", "session_name": "s",
         "text_snippet": "deploy the hub on white", "snippet_marks": [[11, 14], [18, 23]]}
    line, marks = tui.hit_line(h)
    assert [line[a:b] for a, b in marks] == ["hub", "white"]
    assert "".join(t for t, _ in tui.segments(line, marks)) == line
    assert [t for t, mk in tui.segments(line, marks) if mk] == ["hub", "white"]
    h["text_snippet"] = "deploy  the hub"   # marks no longer index the collapsed text
    assert tui.hit_line(h)[1] == []
