"""export.py: one session as a Markdown file (#373, the web reader's "Download Markdown").

The shape follows Wake's exporter (crates/wake-core/src/services/exporter.rs): a title, a line of facts, then one
section per turn, `## User` and `## Assistant`. Tool calls and thinking go inside <details> so a viewer folds them.
A projection of stored rows, never a summary: the same turns relic5 conversation prints, with tools and thinking.
"""
import re
from typing import TYPE_CHECKING

from .types_ import Json

if TYPE_CHECKING:
    from .query import Relic5

PAGE = 1000


def _fence(text: str) -> str:
    """A code fence longer than any run of backticks inside the text, so a tool call can never close it early."""
    n = max([len(m) for m in re.findall(r"`+", text)] + [2]) + 1
    return "`" * n


def _block(t: Json) -> str:
    text = (t.get("text") or "").rstrip()
    if t["kind"] == "thinking":
        return f"<details>\n<summary>Thinking</summary>\n\n{text}\n\n</details>"
    if t["kind"] == "call":
        f = _fence(text)
        return f"<details>\n<summary>Tool: {t.get('name') or '?'}</summary>\n\n{f}\n{text}\n{f}\n\n</details>"
    return f"## {'User' if t['role'] == 'user' else 'Assistant'}\n\n*{(t.get('ts_th') or t.get('ts') or '')[:16].replace('T', ' ')}*\n\n{text}"


def slug(name: str | None, sid: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", name or "").strip("-").lower()[:40]
    return f"{s + '-' if s else ''}{sid[:8]}.md"


def export_markdown(relic: "Relic5", ident: str) -> Json:
    from .recap import conversation
    turns: list[Json] = []
    off = 0
    head: Json = {}
    while True:
        r = conversation(relic, ident, offset=off, limit=PAGE, tools=True, fold_tools=False, thinking=True)
        head = head or r
        turns += r["turns"]
        if r["next_offset"] is None:
            break
        off = r["next_offset"]
    sid, name = head["uuid"], head.get("name")
    facts = " · ".join(x for x in (head.get("repo"), f"{head.get('startedAt') or ''} .. {head.get('endedAt') or ''}".strip(" ."),
                                   f"{len(turns)} entries", f"session {sid}") if x)
    text = f"# {name or sid}\n\n{facts}\n\n" + "\n\n".join(_block(t) for t in turns) + "\n"
    return {"uuid": sid, "name": name, "filename": slug(name, sid), "text": text}
