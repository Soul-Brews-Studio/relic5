"""vault/ is the memory of this repo that everybody may read. These are the usual slips, not a proof that a note may be public."""
import re, subprocess
from pathlib import Path

import pytest

from relic5.config import key_shaped

ROOT = Path(__file__).resolve().parents[1]
NOTES = sorted((ROOT / "vault").rglob("*"))
PRIVATE = {
    "a session id": r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    "a home path": r"/(?:Users|home)/\w+",
    "a tailnet name": r"\b[\w-]+\.ts\.net\b",
    "an IP address": r"\b\d{1,3}(?:\.\d{1,3}){3}\b",
    "a mail address": r"\b[\w.+-]+@[\w-]+\.\w+",
    "a relic link": r"relic5://\S+",
}


def slips(text: str) -> "list[str]":
    return [what for what, rx in PRIVATE.items() if re.search(rx, text)] + ([key_shaped(text)] if key_shaped(text) else [])


@pytest.mark.parametrize("note", [n for n in NOTES if n.is_file()], ids=lambda n: n.name)
def test_a_note_is_fit_for_everybody(note):
    assert note.suffix == ".md", "only notes"
    text = note.read_text(encoding="utf-8")
    assert slips(text) == []
    for link in re.findall(r"\]\(([^)#]+)[^)]*\)", text):
        if "://" not in link:
            assert (note.parent / link).exists(), link


def test_the_first_page_names_every_note():
    first = (ROOT / "vault" / "README.md").read_text(encoding="utf-8")
    assert [n.name for n in NOTES if n.is_file() and n.name != "README.md" and f"({n.name})" not in first] == []


@pytest.mark.parametrize("bad", ["12345678-1234-1234-1234-123456789abc", "/Users/somebody/x", "https://box.tail1.ts.net:1",
                                 "10.1.2.3", "a.b@example.org", "relic5://2026-01/abc"])
def test_a_slip_is_seen(bad):
    assert slips(f"a note with {bad} in it")


def test_the_private_vault_stays_out():
    out = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode:
        pytest.skip("not a git checkout")
    assert [f for f in out.stdout.splitlines() if f.startswith("ψ")] == []
    assert "ψ/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
