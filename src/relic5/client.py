"""client.py: which hub a client talks to, and which token (if any) goes with it. cli/src/hub.rs keeps the same rules.

Hub URL (#322): RELIC5_URL, else the first line of ~/.config/relic5/hub-url (RELIC5_HUB_URL_FILE), else DEFAULT_URL.
The hub moved from white to m5 on 2026-11-13; white's old port now answers 403 "relic5 (switched to m5)".

Tokens (#323, #324): a token is sent only to the hub it belongs to. ~/.config/relic5/token (RELIC5_TOKEN_FILE) holds
  <token>                 one bare token: for the default hub only (the hub-url file's, else DEFAULT_URL)
  <origin> <token>        a token for that origin, e.g. `http://m5.follow-rankine.ts.net:8795 abc...`
Blank lines and lines starting with # are skipped. No line for the hub asked: the request goes out with no
Authorization header, which the hub's tokenless doors (loopback, the owner's tailnet: doors.py) accept.
"""
import json, os, re, urllib.parse

DEFAULT_URL = "http://m5.follow-rankine.ts.net:8795"


def hub_url_file() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_HUB_URL_FILE", "~/.config/relic5/hub-url"))


def default_url() -> str:
    """The hub when RELIC5_URL is not set: the hub-url file's first line, else DEFAULT_URL."""
    try:
        with open(hub_url_file()) as f:
            line = f.readline().strip()
        if line:
            return line
    except OSError:
        pass
    return DEFAULT_URL


def url() -> str:
    return os.environ.get("RELIC5_URL") or default_url()


def origin(u: str) -> str:
    """scheme://host:port, lower case, with the scheme's port filled in: what a token is bound to."""
    p = urllib.parse.urlsplit(u.strip())
    scheme = (p.scheme or "http").lower()
    port = p.port or (443 if scheme == "https" else 80)
    return f"{scheme}://{(p.hostname or '').lower()}:{port}"


def token_file() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_TOKEN_FILE", "~/.config/relic5/token"))


def token_for(u: str) -> str | None:
    """The token for the hub at u, or None (then nothing is sent)."""
    try:
        with open(token_file()) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    bare, want = None, origin(u)
    for line in lines:
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if len(parts) == 1:
            bare = bare or parts[0]
        elif origin(parts[0]) == want:
            return parts[1]
    return bare if bare and want == origin(default_url()) else None


def hub_json(body: bytes | str) -> bool:
    """Whether an error body is relic5's own (a JSON object with error/detail), not a proxy's or a stub's (#326)."""
    try:
        v = json.loads(body)
    except (ValueError, TypeError):
        return False
    return isinstance(v, dict) and ("error" in v or "detail" in v)


def error_hint(code: int, body: str, u: str) -> str:
    """The lines that fix an HTTP error from the hub (fleet rule: every error prints the fixing command)."""
    o = origin(u)
    if m := re.search(r"switched to ([A-Za-z0-9-]+)", body):   # white's stub after the move (#322)
        host = urllib.parse.urlsplit(u).hostname or ""
        # white.follow-rankine.ts.net -> m5.follow-rankine.ts.net; an address (127.0.0.1) keeps no part of itself
        new = m.group(1) + host[host.index("."):] if "." in host and not host.split(".")[0].isdigit() else m.group(1)
        port = urllib.parse.urlsplit(u).port or 8795
        return f"  the hub moved: export RELIC5_URL=http://{new}:{port}   (or put that URL in {hub_url_file()})"
    if not hub_json(body):
        return f"  that answer is not relic5's: check RELIC5_URL (now {u}), or read this machine's store with --local"
    if code == 401:
        return (f"  the hub at {o} wants a token: put the line `{o} <token>` in {token_file()} (0600;\n"
                f"  `relic5 token add <name>` on the hub prints one)")
    return ""
