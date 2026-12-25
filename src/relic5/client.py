"""client.py: which hub a client talks to, and which token (if any) goes with it. cli/src/hub.rs keeps the same rules.

Hub URL (#322): RELIC5_URL, else the first line of ~/.config/relic5/hub-url (RELIC5_HUB_URL_FILE). There is no built-in
hub (#466): with neither, a store on this machine answers, or the command stops and says what to write where. The built-in
one was a machine that had been the hub; its old store still answered, and nothing said that it was old.

Tokens (#323, #324): a token is sent only to the hub it belongs to. ~/.config/relic5/token (RELIC5_TOKEN_FILE) holds
  <token>                 one bare token: for the default hub only (the hub-url file's; none there: nobody's)
  <origin> <token>        a token for that origin, e.g. `https://hub.example:8796 abc...`
Blank lines and lines starting with # are skipped. No line for the hub asked: the request goes out with no
Authorization header, which the hub's tokenless doors (loopback, the owner's tailnet: doors.py) accept.
"""
import json, os, re, urllib.error, urllib.parse, urllib.request


def hub_url_file() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_HUB_URL_FILE", "~/.config/relic5/hub-url"))


def default_url() -> str:
    """The hub when RELIC5_URL is not set: the hub-url file's first line. "" when there is none."""
    try:
        with open(hub_url_file()) as f:
            line = f.readline().strip()
        if line:
            return line
    except OSError:
        pass
    return ""


def url() -> str:
    """The hub this machine reads, or "" when none is set."""
    return os.environ.get("RELIC5_URL") or default_url()


class NoHub(urllib.error.URLError):
    """No hub is set: there is nobody to ask. (A URLError: whoever expects a hub to be away is ready for it.)"""

    def __init__(self) -> None:
        # bin/relic5-hub-get and cli/src/hub.rs say the same words
        f = hub_url_file()
        super().__init__(f"no hub is set: RELIC5_URL is empty and {f} names none\n  write its address there, one line, for "
                         f"example:  mkdir -p {os.path.dirname(f)} && echo http://hub.example:8795 > {f}")

    def __str__(self) -> str:
        return str(self.reason)


def need() -> str:
    """url(), or NoHub."""
    u = url()
    if not u:
        raise NoHub
    return u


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
    home = default_url()
    return bare if bare and home and want == origin(home) else None


def bearer(req: urllib.request.Request) -> urllib.request.Request:
    """req with this machine's token for the hub it goes to, when there is one. The token stays behind when that hub sends us
    on to another address: urllib hands every ordinary header on."""
    tok = token_for(req.full_url)
    if tok:
        req.add_unredirected_header("Authorization", "Bearer " + tok)
    return req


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
