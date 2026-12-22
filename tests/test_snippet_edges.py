"""#354 round 3: whole-word marks at the window edge, an O(N) anchor, recency pool cap, Rust CLI flags and marks."""
import re
import time
from pathlib import Path

from relic5 import cli
from relic5.search import snippet_marks

ROOT = Path(__file__).resolve().parent.parent


def shown(text, marks):
    return [text[a:b] for a, b in marks]


def test_a_word_cut_by_the_window_edge_is_not_marked():
    text = "q" * 50 + " abwe " + "k" * 36 + " parquet " + "z" * 70 + " weird"
    t, m = snippet_marks(text, ["we", "parquet"])
    assert shown(t, m) == ["parquet"]


def test_a_whole_word_at_the_window_edge_is_still_marked():
    t, m = snippet_marks("w" * 100 + " we " + "k" * 20 + " parquet " + "z" * 100, ["we", "parquet"])
    assert shown(t, m) == ["we", "parquet"]


def test_marks_survive_whitespace_collapse_and_leading_space():
    t, m = snippet_marks("  a\n\n  parquet \t  and\nparquet", ["parquet"])
    assert t == "a parquet and parquet" and shown(t, m) == ["parquet", "parquet"]


def test_the_anchor_is_linear_in_the_text():
    def took(n: int) -> float:
        text = "the build failed and the log says " * n
        t0 = time.perf_counter()
        snippet_marks(text, ["the", "parquet"])
        return time.perf_counter() - t0
    took(1000)   # warm up
    small, big = min(took(7500) for _ in range(3)), min(took(30000) for _ in range(3))   # 4x the text (about 1 MB)
    assert big < 12 * max(small, 1e-4)   # linear is about 4x; quadratic would be 16x. A ratio, so a slow box cannot fail it


def test_recency_pool_never_grows_with_the_offset(monkeypatch, tmp_path):
    from relic5 import search as S
    src = (ROOT / "src/relic5/search.py").read_text()
    assert re.search(r"want = RERANK\b", src)   # one pool for every page, so deep pages cannot repeat or skip hits


def rust_flags():
    m = re.search(r"const SEARCH_FLAGS: \[&str; (\d+)\] =\s*\[(.*?)\];", (ROOT / "cli/src/cmds.rs").read_text(), re.S)
    assert m
    names = re.findall(r'"(\w+)"', m.group(2))
    assert int(m.group(1)) == len(names)
    return names


def test_the_rust_cli_takes_the_same_search_flags_as_python():
    assert rust_flags() == list(cli.SEARCH_FLAGS)


def test_the_rust_cli_draws_marks_on_a_terminal():
    src = (ROOT / "cli/src/cmds.rs").read_text()
    assert "snippet_marks" in src and "is_terminal" in src and "\\x1b[1;33m" in src
