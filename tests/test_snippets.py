"""#354: every query term is marked in a snippet, the snippet is anchored on the earliest hit, case folds per character."""
from relic5.search import snippet, snippet_marks
from relic5.cli import _line, _marked


def shown(text, marks):
    return [text[a:b] for a, b in marks]


def test_every_term_is_marked():
    t, m = snippet_marks("deploy the hub on white, then the hub again", ["hub", "white"])
    assert shown(t, m) == ["hub", "white", "hub"]


def test_anchors_on_the_earliest_hit_not_the_first_term():
    text = "x" * 300 + " white " + "y" * 30 + " hub " + "z" * 300
    t, m = snippet_marks(text, ["hub", "white"])   # the first query word sits later in the text
    assert t.startswith("…") and "white" in t and shown(t, m)[0] == "white"
    assert t.index("white") <= 1 + 41 and len(t) <= 1 + 120 + 1


def test_window_is_about_40_before_and_80_after():
    text = "a" * 200 + " needle " + "b" * 200
    t, _ = snippet_marks(text, ["needle"])
    assert t == "…" + text[160:280].strip() .replace("  ", " ") + "…" or (t.startswith("…") and t.endswith("…"))
    assert 1 + 40 <= t.index("needle") + 1 <= 1 + 41


def test_case_folds_per_character_and_offsets_survive_a_length_changing_letter():
    t, m = snippet_marks("İstanbul HUB Hub", ["hub"])   # "İ".lower() is two characters: a whole-string lower() shifts the marks
    assert shown(t, m) == ["HUB", "Hub"]


def test_whitespace_collapse_keeps_marks_on_the_collapsed_text():
    t, m = snippet_marks("a\n\n  b   hub\t\tc", ["hub"])
    assert t == "a b hub c" and shown(t, m) == ["hub"]


def test_overlapping_terms_make_one_mark_and_quotes_are_ignored():
    t, m = snippet_marks("the workflow runs", ['"work', "workflow"])
    assert shown(t, m) == ["workflow"]


def test_no_hit_starts_at_the_top_without_marks():
    t, m = snippet_marks("a semantic match with none of the words", ["zzz"])
    assert t == "a semantic match with none of the words" and m == []
    assert snippet("hub on white", ["hub"]) == "hub on white"


def test_hits_carry_marks(relic):
    h = relic.search("hub white")["hits"][0]
    assert h["text_snippet"] == "…deploy the hub on white…" and shown(h["text_snippet"], h["snippet_marks"]) == ["hub", "white"]


def test_cli_renders_marks_only_on_a_terminal():
    h = {"text_snippet": "deploy the hub on white", "snippet_marks": [[11, 14], [18, 23]], "ts": "2026-10-23T10:00:00.000Z"}
    assert "\x1b[" not in _line(h, color=False) and _line(h, color=False).endswith("deploy the hub on white")
    assert _line(h, color=True).endswith("deploy the \x1b[1;33mhub\x1b[0m on \x1b[1;33mwhite\x1b[0m")
    assert _marked("abc", [[1, 9]], True) == "a\x1b[1;33mbc\x1b[0m"
