"""The website's helper: what an AI is told (SKILL.md, the MCP tool) and what the page does (helper.js) are one list, and the page keeps its limits."""
import re, subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "site"
PAGE, WIRE, SKILL = ((SITE / p).read_text(encoding="utf-8") for p in ("public/helper.js", "worker/helper.js", "worker/SKILL.md"))


def test_the_same_ops_everywhere():
    block = PAGE[PAGE.index("const OPS = {"):PAGE.index("// ---- put it on the page")]
    ops = re.findall(r"^    (\w+): (?:async )?\(", block, re.M)
    assert len(ops) == 10
    assert re.findall(r"^\| (\w+) \|", SKILL, re.M)[1:] == ops                 # the first row is the table's head
    assert re.search(r"op: ([\w, ]+)\.", WIRE)[1].split(", ") == ops


def test_the_page_lets_nobody_write_html_or_run_code():
    assert PAGE.count("innerHTML") == 1                                        # the cursor's own drawing
    assert not re.search(r"\beval\(|new Function|insertAdjacentHTML|document\.write", PAGE)
    assert "to.origin !== location.origin" in PAGE and 'path !== "/" && path !== "/th/"' in PAGE


def test_the_notes_that_an_ai_may_read_are_there():
    notes = re.search(r"const NOTES = \{(.*?)\};", WIRE)[1]
    paths = re.findall(r'"([^"]+)"', notes)
    assert len(paths) == 5 and all((SITE.parent / p).is_file() for p in paths)


def test_both_pages_have_it():
    for page in ("index.html", "th/index.html"):
        html = (SITE / "public" / page).read_text(encoding="utf-8")
        assert "helper.js" in html and "helper.css" in html and "data-help" in html


def test_nothing_of_wrangler_is_in_git():
    out = subprocess.run(["git", "ls-files", "site"], cwd=SITE.parent, capture_output=True, text=True)
    if out.returncode:
        pytest.skip("not a git checkout")
    assert [f for f in out.stdout.splitlines() if ".wrangler" in f or ".dev.vars" in f] == []
    assert ".wrangler/" in (SITE.parent / ".gitignore").read_text(encoding="utf-8").splitlines()
