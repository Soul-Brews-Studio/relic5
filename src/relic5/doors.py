"""doors.py: who may read the hub without a token. Nat, 2026-10-23: "if localhost or vpn follow-rankine please bypass
the password, i never let others join follow-rankine".

A request comes in through one door, checked in this order, using the socket's addresses only (never X-Forwarded-For;
uvicorn runs with proxy_headers=False):
  loopback          server and client are 127.0.0.1 / ::1 and the Host names this box (localhost, 127.0.0.1, [::1])
  tailnet:<node>    the client is a tailscale address (100.64.0.0/10) and `tailscale whois` says its owner is the
                    hub's own owner (nat.wrw@gmail.com on follow-rankine). A node shared in from another tailnet
                    has another owner and still needs a token.
  token:<machine>   a Bearer token (or the UI cookie), one per machine, for anything else and for scripts
Both tokenless doors also need a Host header that names the hub (its tailnet name, short name, tailnet IP or
loopback), so a web page in a browser cannot reach the hub by DNS rebinding (relic4's Host check, api.py PR #5).
Honest limit: no password inside follow-rankine; anyone who joins that tailnet as Nat can read everything.

RELIC5_DOORS=token closes both tokenless doors: nobody comes in without a token or a passkey, not from the hub's own
machine and not from the owner's tailnet. It is for a hub whose machine or tailnet other people use too: loopback does
not say which account is calling, and the tailnet names the login a device is signed in with, not the person at it.
"""
import ipaddress, json, os, socket, subprocess, time
from collections.abc import Callable
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from .tokens import Tokens

LOOPBACK = {"127.0.0.1", "::1"}
CGNAT = ipaddress.ip_network("100.64.0.0/10")
TTL = 300
AGAIN = 30   # seconds between two questions, while tailscale does not say who this hub is, or who an address is
MODES = ("open", "token")


def mode() -> str:
    """RELIC5_DOORS: `open` (the default: the two tokenless doors) or `token` (nobody without a token or a passkey). Another word stops
    the start: a typing mistake must not leave a hub open that was meant to be closed."""
    m = os.environ.get("RELIC5_DOORS", "").strip() or "open"
    if m not in MODES:
        raise SystemExit(f"relic5 serve: RELIC5_DOORS={m!r} is not one of: {', '.join(MODES)}")
    return m


class Whois(TypedDict):
    node: str
    login: str


def tailscale_whois(ip: str) -> Whois | None:
    """-> {"node": name, "login": owner} or None."""
    try:
        out = subprocess.run(["tailscale", "whois", "--json", ip], capture_output=True, text=True, timeout=3)
        d = json.loads(out.stdout)
        return {"node": d["Node"]["Name"].rstrip("."), "login": d["UserProfile"]["LoginName"]}
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None


def tailscale_self() -> tuple[str | None, set[str]]:
    """-> (owner login, {names and addresses that mean this hub}); (None, empty) while tailscale starts or is signed out: "User" is null
    then, and the name empty."""
    try:
        d = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=3).stdout)
        s = d["Self"]
        name = s["DNSName"].rstrip(".")
        owner = d["User"][str(s["UserID"])]["LoginName"]
        return (owner, {name, name.split(".")[0], *(s.get("TailscaleIPs") or [])}) if owner and name else (None, set())
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None, set()


class Doors:
    def __init__(self, tokens: "Tokens | dict[str, str]", owner: str | None = None, names: set[str] | None = None,
                 whois: Callable[[str], Whois | None] = tailscale_whois, enabled: bool = True) -> None:
        self.tokens, self.whois, self.enabled = tokens, whois, enabled
        self.owner = owner
        self.names = {x.lower() for x in (names or set())} | {socket.gethostname().lower(), "localhost", "127.0.0.1", "::1"}
        self.cache: dict[str, tuple[float, Whois | None]] = {}
        # None: it is known who this hub is. Closed doors ask too: a passkey belongs to the hub's name (api.py rp_of)
        self.ask_at = 0.0 if owner is None or names is None else None
        self._ask()

    def _ask(self) -> None:
        """Who owns this hub and what it is called, from tailscale. A hub that starts before tailscale is up, as after a boot, does not
        get to know it at once: it asks again when somebody comes in, or it would refuse its owner until the next restart."""
        if self.ask_at is None or time.monotonic() < self.ask_at:
            return
        owner, names = tailscale_self()
        self.ask_at = None if owner else time.monotonic() + AGAIN
        self.owner = self.owner or owner
        self.names |= {x.lower() for x in names}

    def hub_names(self) -> set[str]:
        """What this hub is called. Asks again while tailscale has not said it yet."""
        self._ask()
        return self.names

    def _whois(self, ip: str) -> Whois | None:
        hit = self.cache.get(ip)
        if hit and time.time() - hit[0] < (TTL if hit[1] else AGAIN):   # no answer in time is no answer for good
            return hit[1]
        r = self.whois(ip)
        self.cache[ip] = (time.time(), r)
        return r

    def served(self, client_ip: str, login: str, host: str | None) -> str | None:
        """A request `tailscale serve` (HTTPS on the tailnet) passed on to the hub's serve port: tailscaled names the
        caller (Tailscale-User-Login, X-Forwarded-For), and the hub asks tailscaled again who that address is. Only
        trusted on the serve port, which only tailscale serve connects to (api.py SERVE_PORT)."""
        self._ask()
        if not self.enabled or not self.owner or (host or "").lower().strip("[]") not in self.names:
            return None
        try:
            ip = ipaddress.ip_address(client_ip)
        except ValueError:
            return None
        if ip.version != 4 or ip not in CGNAT:
            return None
        w = self._whois(client_ip)
        if w and w["login"] == self.owner and login == self.owner:
            return f"tailnet:{w['node'].split('.')[0]}"
        return None

    def door(self, server: str, client: str, host: str | None, bearer: str) -> str | None:
        """-> "loopback" | "tailnet:<node>" | "token:<machine>" | None (refused)."""
        if bearer:
            if hasattr(self.tokens, "check"):          # tokens.Tokens: hashed, expiring, rotating
                n = self.tokens.check(bearer)
                return f"token:{n}" if n else None
            import hmac
            ok = [m for m, t in self.tokens.items() if hmac.compare_digest(bearer.encode(), t.encode())]
            return f"token:{ok[0]}" if ok else None
        if not self.enabled:
            return None
        host = (host or "").lower().strip("[]")
        if server in LOOPBACK and client in LOOPBACK and host in {"localhost", "127.0.0.1", "::1"}:
            return "loopback"
        self._ask()
        if host not in self.names:
            return None
        try:
            ip = ipaddress.ip_address(client)
        except ValueError:
            return None
        if ip.version == 4 and ip in CGNAT and self.owner:
            w = self._whois(client)
            if w and w["login"] == self.owner:
                return f"tailnet:{w['node'].split('.')[0]}"
        return None
