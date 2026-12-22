"""links.py: relic5://<YYYY-MM>/<msgkey>#<seq> (#372), the link that opens at one message, and what /r/<link> does with it.

#353 gave every message relic5://session/<sid>#<seq>. This is the same position on the month/msgkey link that every hit
already carries: the msgkey names the message exactly, the #seq says where it sits in its session (the order
show(session id, seq) counts in). The msgkey wins if the two disagree (a message can move when an older machine's copy
lands); the seq is what the page opens at, so a link that outlived a rebuild still lands on a real message.
"""
import re
from typing import TYPE_CHECKING
from urllib.parse import quote

from .types_ import Json

if TYPE_CHECKING:
    from .query import Relic5

MSG = re.compile(r"relic5://(\d{4}-\d{2}|undated)/[0-9a-f]{32}(?::\d+)?")


def msg_link(month: str, uid: str, seq: int | None = None) -> str:
    """relic5://<month>/<uid>, with #<seq> when the message has a place among its session's messages."""
    return f"relic5://{month}/{uid}" + (f"#{seq}" if seq is not None else "")


def split_msg_link(ident: str) -> tuple[str, int | None]:
    """'relic5://2026-10/<msgkey>#3' -> ('relic5://2026-10/<msgkey>', 3); anything else comes back as it is, with None.
    A '#' (or the %23 a browser sends) that is not followed by a whole number is refused, as for session links."""
    from .query import UsageError
    s = ident.strip().replace("%23", "#")
    base, hash_, frag = s.partition("#")
    if not hash_ or not MSG.fullmatch(base):
        return ident, None
    if not re.fullmatch(r"\d{1,9}", frag):
        raise UsageError(f"{ident}: #{frag} is not a message number (relic5://<YYYY-MM>/<msgkey>#<seq>, seq 0 is the first message)")
    return base, int(frag)


def target(relic: "Relic5", link: str) -> Json:
    """Where /r/<link> goes: {sid, seq, link, at_link, note}. Takes a month/msgkey link (with or without #seq), a
    relic5://session/<sid>#<seq> link, or a bare msgkey. A seq past the session's last message goes to the last one
    (note says so); a message with no place in a session (a tool call, a note) is NotFound: nothing to open it at."""
    from .query import NotFound
    r = relic.show(link, before=0, after=0, nearest=True)
    t = r["target"]
    if not t.get("sid") or not isinstance(t.get("seq"), int):
        raise NotFound(f"{link} is not a message of a session, so there is no place to open it at")
    return {"sid": t["sid"], "seq": t["seq"], "link": r["link"], "at_link": r.get("at_link"), "note": "; ".join(r.get("notes") or []) or None}


def reader_path(sid: str, seq: int) -> str:
    """The page's own address for one message (the hash web/src/openlink.ts reads)."""
    return f"/#open={quote(sid, safe='')}&at={seq}"
