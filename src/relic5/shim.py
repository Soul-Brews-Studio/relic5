"""shim.py: `relic5 mcp`, a stdio MCP server on a Mac that forwards to the hub and embeds semantic queries here.

Nat, 2026-10-23: "MCP embed from m5, from the client". The hub embeds nothing, so an agent's relic_search with
semantic=true and no `vector` would get keyword hits. This shim adds the vector: it encodes the query on this machine
(encode.py, the same model@hash as the hub's vectors) and forwards the call to <hub>/mcp. Everything else passes
through unchanged. Newline-delimited JSON-RPC on stdin/stdout (as agent-relic-v3 src/mcp/server.ts); nothing else
is ever written to stdout.

  claude mcp add -s user relic5 -- <repo>/.venv/bin/relic5 mcp      (needs the `embed` extra: uv sync --extra embed)
"""
import json, os, sys, time, urllib.error, urllib.request
from typing import TYPE_CHECKING, Callable, Iterable, TextIO

from .types_ import Json
from . import store as rfs

if TYPE_CHECKING:
    from . import local

Encoder = Callable[[list[str], str], list[list[float]]]
"""encode.encode's shape as add_vector calls it: (texts, model) -> unit vectors."""

MODEL = os.environ.get("RELIC5_MODEL", "unsloth--embeddinggemma-300m@806f5f90")


def forward(url: str, msg: object) -> object:
    req = urllib.request.Request(f"{url.rstrip('/')}/mcp", data=json.dumps(msg).encode(), headers={"Content-Type": "application/json"})
    from . import client
    # only this hub's own token (#324: token_for matches the origin). It was sent only with RELIC5_USE_TOKEN=1, which
    # nothing set: fine while the hub let its owner's tailnet in without one (m5), a 401 on every call from m6, whose
    # tailnet has another owner, so every machine needs its token there.
    with urllib.request.urlopen(client.bearer(req), timeout=180) as r:
        body = r.read()
    return json.loads(body) if body else None


def add_vector(msg: Json, encode: Encoder | None = None, engines: list[str] | None = None) -> Json:
    """A semantic relic_search with no vector gets one; anything else is returned as is. `engines`: only these are tried."""
    p = msg.get("params") or {}
    a = p.get("arguments") or {}
    if msg.get("method") != "tools/call" or p.get("name") != "relic_search" or not a.get("semantic") or "vector" in a:
        return msg
    vec = None
    failed: list[str] = []
    if encode is not None:
        vec = encode([a.get("query", "")], a.get("model") or MODEL)[0]
    else:   # query engines in policy order (Nat: "can we do query embed ane too?"): ANE, then MPS, then keyword
        from .encode import encode as enc
        from .worker import policy
        for eng in engines or policy()["query"]:
            try:
                vec = enc([a.get("query", "")], a.get("model") or MODEL, engine=eng)[0]
                break
            except Exception as ex:
                failed.append(f"{eng}: {type(ex).__name__}: {str(ex)[:120]}")
                if not engines:   # who named them tells it in words of its own
                    print(f"relic5 mcp: query embedding on {eng} failed ({type(ex).__name__}: {ex})", file=sys.stderr)
    if vec is None:   # no engine answered: the hub answers by keyword; the reply says why (issue #25 follow-up)
        return msg | {"_embed_failed": failed or ["no query engine"]}
    a = {k: v for k, v in a.items() if k != "model"} | {"vector": vec}
    return msg | {"params": p | {"arguments": a}}


def with_note(out: Json, note: str) -> Json:
    """The note first in a tools/call reply (a long reply is cut at its end), the hub's own note after it. A reply that is no JSON object, as an
    error's text, gets it as a text of its own before it."""
    content = (out.get("result") or {}).get("content")
    if not isinstance(content, list) or not content:
        return out
    try:
        body = json.loads(content[0]["text"])
    except (KeyError, TypeError, ValueError):
        body = None
    if isinstance(body, dict):
        had = body.pop("note", None)
        content[0]["text"] = json.dumps({"note": note + (f" · {had}" if had else "")} | body, ensure_ascii=False)
    else:
        content.insert(0, {"type": "text", "text": note})
    return out


STICKY_S = float(os.environ.get("RELIC5_LOCAL_STICKY", "60"))
"""After the hub could not be reached, answer embedded for this long before trying the hub again (a dead tailnet
address can take a connect timeout per call)."""


def _away(url: str, ex: BaseException) -> str:
    """Why this was no answer of the hub: nobody there, or something else in front of it (tailscale's 502 while the hub is down). "" when the
    hub itself answered with an error, and that is the answer."""
    from . import client
    if isinstance(ex, urllib.error.HTTPError):
        return "" if client.hub_json(_body(ex)) else f"hub answered {ex.code} (not relic5)"
    return f"hub unreachable ({url}): {getattr(ex, 'reason', ex)}" if isinstance(ex, (urllib.error.URLError, ConnectionError)) else ""


def _body(ex: urllib.error.HTTPError) -> str:
    """An error's body, also a second time."""
    if not hasattr(ex, "said"):
        ex.said = ex.read().decode(errors="replace")   # type: ignore[attr-defined]
    return str(ex.said)


def _trouble(url: str, ex: BaseException, root: str) -> str:
    """What a call that nobody answered says: what is wrong, and what to do."""
    from . import client, local
    if isinstance(ex, client.NoHub):
        return str(ex)
    if isinstance(ex, urllib.error.HTTPError):
        return f"the hub at {client.origin(url)} answers {ex.code} {ex.reason}\n{client.error_hint(ex.code, _body(ex), url)}".rstrip()
    if local.elsewhere(url):   # not "start it here": that would be a second hub
        off = ". Its machine is off, asleep, or nobody has signed in there yet; no store here can answer instead"
        return f"hub unreachable ({url}): {ex}" + (off if _away(url, ex) else "")
    if there := local.sent_away():   # on this machine, in an account of its own (#500): the same
        return f"hub unreachable ({url}): {ex}. It does not run in this account: hub-ssh names {there}"
    return f"hub unreachable: {ex} (start it: relic5 serve --root {root}, or run relic5 mcp with RELIC5_LOCAL=1 and a store at --root/RELIC5_ROOT)"


def serve(url: str | None = None, stdin: Iterable[str] = sys.stdin, stdout: TextIO = sys.stdout, encode: Encoder | None = None,
          reader: "local.Reader | local.Worker | None" = None) -> None:
    """Forward to the hub. This machine's store (local.py) answers with RELIC5_LOCAL=1, while the hub cannot be reached (#311) and when none is
    set (#466), and every such reply says so in its `note`, with the store's newest row: on a machine that was the hub once it is an old copy,
    and an agent sees no stderr (#484). The hub's address is read for every call (url None): one that moved needs no new session. The
    embedded store is opened on a call and closed again after RELIC5_LOCAL_IDLE seconds idle."""
    from . import client, local, mcp
    rd = reader or local.Worker()   # the store in a child process, ended when idle
    if reader is None:
        rd.keep_closing()
    away, why, until = "", "", 0.0   # the hub that did not answer, the reason, and until when it is not asked again

    def embedded(msg: object, why: str) -> object:
        def one(m: object) -> Json | None:
            out = mcp.handle(None, m, local.DOOR, lambda _r, n, a, _d: rd.tool(n, a))  # type: ignore[arg-type]
            asked = isinstance(m, dict) and m.get("method") == "tools/call"
            return with_note(out, local.notice(why, at=rd.root).removeprefix("relic5: ")) if out and asked else out
        return ([r for r in map(one, msg) if r is not None] or None) if isinstance(msg, list) else one(msg)

    def ask(hub: str, msg: object) -> object:
        sent = add_vector(msg, encode) if isinstance(msg, dict) else msg
        failed = sent.pop("_embed_failed", None) if isinstance(sent, dict) else None
        out = forward(hub, sent)
        return with_note(out, "query embedding failed on this Mac (" + "; ".join(failed) + "): keyword hits") if failed and isinstance(out, dict) else out

    for line in stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            stdout.flush()
            continue
        hub, out = client.url() if url is None else url, None
        try:
            if local.forced():
                out = embedded(msg, "RELIC5_LOCAL=1")
            elif not hub:
                if not local.has_store(rd.root):
                    raise client.NoHub
                out = embedded(msg, "no hub is set")
            elif hub == away and time.monotonic() < until:
                out = embedded(msg, why)
            else:
                try:
                    if local.elsewhere(hub) and local.has_store(rd.root) and (no := local.hub_connects(hub)):
                        raise urllib.error.URLError(no)   # #386: do not wait a minute for a Mac that is switched off
                    out = ask(hub, msg)
                except Exception as ex:
                    if not (reason := _away(hub, ex)) or not local.has_store(rd.root):
                        raise
                    away, why, until = hub, reason, time.monotonic() + STICKY_S
                    print(f"relic5 mcp: {why}; answering from {rd.root} (embedded) for {STICKY_S:g}s", file=sys.stderr)
                    out = embedded(msg, why)
        except Exception as ex:
            if not isinstance(msg, dict) or "id" in msg:
                out = {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                       "error": {"code": -32603, "message": _trouble(hub, ex, rd.root)}}
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()
