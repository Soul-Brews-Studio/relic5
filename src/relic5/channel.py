"""channel.py: what a channel message says. Claude Code hands a message from a channel (Discord, MQTT, …) to the agent
inside a tag, <channel source="plugin:discord:discord" chat_id="…" message_id="…" user="nat" user_id="…" ts="…" …>: 236
characters at the median, where a name shows 70 and an ask 160, so a list of sessions showed ids and no word. To a person
it reads `nat: the words`. The stored text keeps the tag: a search for one of its ids still finds the message."""
import re

OPEN = r'<channel(?:[ \t\r\n]+[A-Za-z0-9_:-]+="[^"]*")*[ \t\r\n]*>'
TAG = re.compile(OPEN + "|</channel>")
AROUND = re.compile(rf"({OPEN})\s*|(?:(?<!\s)\s+)?</channel>\s*")   # white space is tried once per run, not at each blank of it
USER = re.compile(r'[ \t\r\n]user="([^"]*)"')


def _who(tag: str) -> str:
    u = USER.search(tag)
    return u[1].strip() + ": " if u and u[1].strip() else ""


def is_channel(text: str) -> bool:
    """A text that begins with the tag. One that only quotes it (code, an answer about it) is not a channel message."""
    return text.lstrip().startswith("<channel ")


def plain(text: str) -> str:
    """The message for a snippet: the name stands at the end of its tag and the rest of the tag is spaces, so every
    offset stays where it was. cli/src/snip.rs plain() is its port."""
    return TAG.sub(lambda m: _who(m[0]).rjust(len(m[0])), text) if is_channel(text) else text


def said(text: str, who: bool = True) -> str:
    """The message shown whole: `nat: the words`, their own lines kept, one paragraph per message."""
    if not is_channel(text):
        return text
    return AROUND.sub(lambda m: "\n\n" if not m[1] else _who(m[1]) if who else "", text).strip()
