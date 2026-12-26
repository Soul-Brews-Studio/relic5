"""relic5 command line.

  relic5 token new <name> [--expires 90d] | list | rotate <name> [--grace 24h] | revoke <name>
                                  on the hub: tokens stored hashed (tokens.json, 0600), the secret shown once
  relic5 index [--root ~/relic5] [--force] [YYYY-MM ...]   on the hub: month manifests, BM25 tables, names (fast lane)
  relic5 index --vectors                     on the hub: vector tables and watermarks only (slow lane, after shards land)
  relic5 seals [--verify]                    on the hub: each machine's sealed months as the hub holds them (exit 1: a seal broke)
  relic5 seals --retire <machine> --succeeded-by S [--why W]   on the hub: a machine moved to the attic (docs/RETIRED.md)
  relic5 occasional [--not] [machine ...]    on the hub: the machines that come and go. One that has not pushed for a week is
                                  "away", never a problem; no name: list them (docs/MACHINES.md)
  relic5 streams-off [--not] [machine:stream ...]   on the hub: a stream (text, thinking, tools) that a machine leaves out on
                                  purpose, so `relic5 doctor` does not ask for it; none: list them (docs/MACHINES.md)
  relic5 seal-day [YYYY-MM]                  on the hub: reconcile closed months end to end (exit 1: one is blocked)
  relic5 archive [--dry-run | --apply] [YYYY-MM ...]   this machine: what of ~/.claude/projects a sealed, reconciled month
                                  would move to ~/.relic5-archive (dry run by default; --apply only once opted in, docs/ARCHIVE.md)
  relic5 unarchive <session>      this machine: put an archived session's file back for `claude --resume`
  relic5 import [--wait | --lazy]   this machine: scan, extract and push to the hub, once, by hand (--lazy: for a timer;
                                  docs/IMPORT.md; in the Rust relic5 only)
  relic5 import repair-meta <machine> [--root ~/relic5]   on the hub: fill an import machine's session counters
                                  from its parts (the old meta kept as sessions.parquet.bak-<stamp>)
  relic5 import relic3 [--weeks 2026W40-2026-09-28,...] [--all] [--out ~/.relic-import/relic3]
                                  old relic3 weeks -> relic-scan month files of the sessions no machine holds
  relic5 receive <machine> [--root ~/relic5]   on the hub, only as the command of that machine's key in authorized_keys: the key
                                  can push this machine and open no shell (docs/LIMITED-KEYS.md)
  relic5 passkey list | revoke <name>
                                  on the hub: the page's passkeys (passkeys.json, 0600); add one in Settings, Passkeys
  relic5 tui                      the hub in a terminal: status, live, search (+ show), jobs, queries
  relic5 mcp                      stdio MCP on a Mac: forwards to the hub, embeds semantic queries here;
                                  no hub reachable (or RELIC5_LOCAL=1): reads the local store itself (#311)
  relic5 embed [--probe] [--limit 5000] [--prefix 0,1] [--engine mps]   client: embed missing chunks, ship a shard
  relic5 embedders ls | add <name> <url> --model M | check [name] | rm <name>   on the hub: the embedders it may call by
                                  itself (--root: its store). One is taken when its vectors match the stored ones (exit 3: they
                                  do not); the texts of messages are sent to it, so only this machine or the tailnet
  relic5 gc [--json]              on the hub: what could be reclaimed (dry run only; nothing is deleted)
  relic5 eval [tests/eval/semantic.json] [--semantic]   recall@10 of a query file against the hub
  relic5 log [-n 30]              on the hub: the last event of each job (logs/jobs.jsonl, relic3's JobEvent)
  relic5 serve [--root ~/relic5] [--host 127.0.0.1,<tailnet address>] [--port 8795] [--duck-mem 6GB]
  relic5 duck-mem [8GB] [--no-save]   the hub's DuckDB memory cap: read it, or set it live (saved for the next start);
                                  a change only from the hub itself or Nat's tailnet (no token is sent)
  relic5 search <words> [--with tools] [--limit 20] [--since 7d] [--repo R] [--sort newest] [--cursor C] [--semantic] [--json]     any machine, over tailscale
  relic5 searched <words> | --link relic5://…   what was already searched: past queries, found notes, tags; or the searches
                                  that found one message (this one and `trace` are in the Rust relic5 only)
  relic5 trace [<id>] [--json]    a trace chain of searches, first to last; no id: the newest ones
  relic5 recap <session> [--limit 20|0] [--json]   what happened: turns asked, tools, files edited, how it ended
  relic5 show <uid | relic5://… | relic5://<YYYY-MM>/<msgkey>#<seq> | relic3://…> [--before 2] [--after 2]   one hit in full, with its neighbours
  relic5 open [<path> | <words>] [--print]   the page in the browser, signed in with this machine's token (or a search for the
                                  words). --print, or in an ssh session: the link, which works once, for 2 minutes
  relic5 --version
  relic5 conversation <session> [--tools] [--role user] [--offset 0] [--limit 0] [--max-chars N] [--max-message-chars N] [--no-fold]
                                the whole session, every turn in full unless capped; a page ends with `next: --offset N` or `End of transcript.`
  relic5 readings [--since D] [--until D] [--grain day|3h|1h|15m] [--model zai] [--q words] [--limit 20]
                                  what gb300 / z.ai made of each window (relic-extract's readings on the hub)
  relic5 readings --kind sessions [--q words]   one reading per whole session (relic-extract session_readings.py)
  relic5 handoff <session> [--role user]   paste-ready block for a new session's first prompt (relic3 tail --handoff)
  relic5 context [--repo PATH] [--days 14] [--limit 5] [--json]   where the last sessions of this repo left off
                                  (default: the git repo of the current folder; a worktree counts as its repo): short
                                  plain text for a new session's start; prints nothing and exits 0 when the hub is down
  relic5 chain <session> [--before 3] [--after 3] [--scope auto|worktree|repo|branch] [--gap-hours 6]
                                  time travel: the sessions before and after one, same worktree; gaps and parallel runs marked
  relic5 at <relic5://… | uid | 'YYYY-MM-DD HH:MM'> [--span 30m]   everything around one moment: readings, sessions
                                  running, commits, hub searches, the hit's neighbours
  relic5 arc <words> [--since D] [--until D] [--cap 3000]   how a topic began and changed: hits per month, first and
                                  last, turning points, readings and found notes that name it
  relic5 skills [--since D] [--until D] [--project P] [--machine M] [--contains S] [--top 30] [--all] [--auto]
                                  the skills a human typed (/name, $name): prompts, sessions, launched, months
  relic5 skills --sessions [...]  one row per session, newest first, with the skills typed in it
  relic5 skills --session <S>     one session's prompts that typed a skill, in order
  relic5 skills --drift [--machine M] [--contains S]
                                  the skills whose SKILL.md differs between machines: each version's hash and which machines hold it
  relic5 skills --ai [...]        the skills an AI launched on its own (no human /name first), by model and project
  relic5 pending                  what is not searchable yet: stale months (BM25), chunks without vectors, push lag
  relic5 tail [--session S] [--machine M] [--n 50] [-f] [--full]   the newest messages as they land, users and agents
                                  (-f: keep following; --full: each whole message, not its first line)
  relic5 status [--json]
  relic5 doctor [--fix] [--json]  what needs you (the Home page's checks and the hub's warnings), each with its fix
                                  and where it runs; --fix runs this machine's own (import, index, embed, backup)
  relic5 engine [py|rs|default]   the engine a no-hub search uses; switch it (rs: a `just cli --engine rs` build)
  relic5 link [--json] [--stdin-alive]   this machine: keep one request open at the hub, and import when it calls (docs/SYNC.md;
                                  this one and the next two are in the Rust relic5 only)
  relic5 links [--json]           the machines that are registered at the hub, who is here, and their last call
  relic5 sync <machine>... | --all [--no-wait] [--json]   on the hub: have machines import now, and follow them to the end
  relic5 memory [status | list | search <words>] [--limit 20] [--json]   the memory notes that the hub holds (Rust relic5 only)
  relic5 hindsight [status | speed | banks | retain | recall | import | workers | top | backup]   the Hindsight bank
                                  (docs/HINDSIGHT.md; Rust relic5 only)

Client settings: RELIC5_URL (default: the first line of ~/.config/relic5/hub-url; no other hub is built in),
RELIC5_TOKEN_FILE (default ~/.config/relic5/token, 0600: `<origin> <token>` lines, or one bare token for the default
hub; a hub with no token line gets none, which loopback and the owner's tailnet need none of).
No serve needed: with a store on this machine (--root, RELIC5_ROOT, else ~/relic5) the read commands read it directly
(and say so on stderr, with the store's newest row), unless ~/.config/relic5/hub-url names a hub on another machine;
--hub / RELIC5_HUB=1 / RELIC5_URL ask the hub, --local / RELIC5_LOCAL=1 never does. `relic5 mcp`, `status` and `context` ask
the hub first and read the store when it cannot be reached. docs/CLI.md: when you need serve.
Hub settings: RELIC5_ROOT (default ~/relic5), RELIC5_TOKENS (default ~/.config/relic5/tokens: `<machine> <token>` lines).
"""
import http.client, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from typing import overload

from .types_ import Json
from . import channel, store as rfs

ROOT = os.environ.get("RELIC5_ROOT", "~/relic5")
TOKENS = os.environ.get("RELIC5_TOKENS", "~/.config/relic5/tokens")
from . import client as _client
URL = _client.url()
TOKEN_FILE = _client.token_file()
PORT = 8795   # 8787, 8791 and 8792 are taken on white (2026-10-23)


@overload
def _opt(args: list[str], name: str, default: str) -> str: ...
@overload
def _opt(args: list[str], name: str, default: None = None) -> str | None: ...
def _opt(args: list[str], name: str, default: str | None = None) -> str | None:
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):   # the Rust client's words, the same exit
            print(f"relic5: {name} needs a value", file=sys.stderr)
            sys.exit(2)
        v = args[i + 1]
        del args[i:i + 2]
        return v
    return default


def read_tokens(path: str = TOKENS) -> dict[str, str]:
    p = os.path.expanduser(path)
    if not rfs.exists(p):
        return {}
    out: dict[str, str] = {}
    for line in open(p):
        parts = line.split()
        if len(parts) == 2 and not line.startswith("#"):
            out[parts[0]] = parts[1]
    return out


def add_token(machine: str, path: str = TOKENS) -> str:
    if not re.match(r"^[a-z0-9-]+$", machine):
        raise SystemExit(f"bad machine name: {machine!r}")
    p = os.path.expanduser(path)
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    have = read_tokens(path)
    if machine in have:
        raise SystemExit(f"{machine} already has a token (remove its line from {p} to replace it)")
    from .tokens import fresh
    tok = fresh()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.write(fd, f"{machine} {tok}\n".encode())
    os.close(fd)
    os.chmod(p, 0o600)
    return tok


def serve(args: list[str]) -> None:
    import socket
    import uvicorn
    from .api import make_app
    root = os.path.expanduser(_opt(args, "--root", ROOT))
    from . import mirror
    # storage.json is the hub's own choice of home and wins over --root (the container always passes --root /data):
    # a switch set on the Storage page takes effect at this start, and the old home becomes the mirror (mirror.py)
    sw = mirror.config().get("switch_to")
    if sw:
        print(f"relic5 serve: switching from {root} to {sw} (storage.json switch_to); {root} stays as the mirror", flush=True)
        mirror.set_config(switched_from=root, switch_to=None, root=sw, mirror=root, verify=None)
        root = sw
    elif mirror.config().get("root"):
        root = mirror.config()["root"]
    hosts = _opt(args, "--host", os.environ.get("RELIC5_HOST") or "127.0.0.1").split(",")   # RELIC5_HOST: a container or unit sets it (#286)
    port = int(_opt(args, "--port", str(PORT)))
    from .doors import Doors, mode
    from .tokens import Tokens
    T, doors = Tokens(), mode()
    from . import hubmem
    mem, src = hubmem.at_start(_opt(args, "--duck-mem"))
    print(f"relic5 serve: DuckDB memory_limit {mem} ({src})", flush=True)
    app = make_app(root, T, Doors(T, enabled=doors == "open"), duck_mem=mem)
    if doors == "token" and not T.list():
        print("relic5 serve: RELIC5_DOORS=token and no token exists: nobody can come in until `relic5 token new <name>` on this machine", flush=True)
    socks = []
    binds = [(h, port) for h in hosts]
    if os.environ.get("RELIC5_SERVE_PORT"):   # tailscale serve's target: loopback only (api.py SERVE_PORT, doors.served)
        binds.append(("127.0.0.1", int(os.environ["RELIC5_SERVE_PORT"])))
    for h, p in binds:   # one process on every address (relic4 cli.py, PR #5 @febfdb7)
        sk = socket.socket(socket.AF_INET6 if ":" in h else socket.AF_INET)
        sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sk.bind((h, p))
        socks.append(sk)
    print("relic5 serve: " + " · ".join(f"http://{h}:{port}" for h in hosts) + f"  root {root}  ("
          + ("a token or a passkey on every request" if doors == "token" else "token, except from this machine and the owner's tailnet") + ")", flush=True)

    class Server(uvicorn.Server):
        async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
            app.state.links.close()   # it waits for open requests without a limit, and a linked machine always has one (machinelinks.py)
            await super().shutdown(sockets)

    # a request that never arrives completely would keep it from stopping: 5 s, and it ends
    Server(uvicorn.Config(app, log_level="warning", proxy_headers=False, timeout_graceful_shutdown=5)).run(sockets=socks)


MODE: Json = {}
"""How the last call() was answered: {"used": "hub" | "local", "why": ..., "url" | "root": ...} (relic5 status shows it)."""


def call(path: str, params: dict[str, str], timeout: float = 60) -> Json:
    """GET a hub route, or answer it from this machine's store (local.py, #311): with RELIC5_LOCAL=1, by default when a
    store is here (local_first), and when no hub can be reached."""
    from . import local
    if local.forced():
        if not local.has_store():   # #318: a wrong --root is an error, not 0 hits
            print(local.no_store_text(), file=sys.stderr)
            sys.exit(EXIT_ERROR)
        return _local(path, params, "RELIC5_LOCAL=1")
    if local.local_first(path):
        return _local(path, params, local.DEFAULT_WHY)
    if not URL:   # #466: nobody to ask, so a store here answers, also for status, context and --hub
        if local.has_store():
            return _local(path, params, "no hub is set")
        raise _client.NoHub
    import io
    # asked by default (no --hub, no RELIC5_URL), so a store here may answer when the hub does not
    elsewhere = not local.hub_forced() and "RELIC5_URL" not in os.environ and local.hub_elsewhere() and local.has_store()
    if elsewhere and path not in local.HUB_FIRST:   # #386: do not wait a minute for a hub that is switched off
        no = local.hub_connects(URL)
        if no:
            return _local(path, params, f"hub unreachable ({URL}): {no}")
    url = URL.rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = _client.bearer(urllib.request.Request(url))   # only this hub's own token (#324); none: the tokenless doors decide (#323)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out: Json = json.load(r)
    except urllib.error.HTTPError as ex:
        body = ex.read()
        if local.has_store():   # #326: something that is not relic5 answered (a proxy, the moved hub's stub) ...
            if not _client.hub_json(body):
                return _local(path, params, f"hub answered {ex.code} (not relic5): read the local store")
            # ... or status / context, asked first by default, was refused: the store answers it as well
            # (#386: so is any read sent to a hub on another machine; each request decides for itself)
            if ex.code in (401, 403) and not local.hub_forced() and "RELIC5_URL" not in os.environ \
                    and (path in local.HUB_FIRST or elsewhere):
                return _local(path, params, f"hub answered {ex.code}: read the local store", refused=ex.code)
        raise urllib.error.HTTPError(ex.url, ex.code, ex.msg, ex.hdrs, io.BytesIO(body)) from None
    except urllib.error.URLError as ex:   # never reached the hub (refused, no route, connect timeout)
        if local.has_store():
            return _local(path, params, f"hub unreachable ({URL}): {ex.reason}")
        raise
    MODE.clear()
    MODE.update(used="hub", why="RELIC5_HUB=1" if local.hub_forced() else "RELIC5_URL" if "RELIC5_URL" in os.environ
                else "the default hub answered", url=URL)
    if path == "/api/status" and local.local_first("/api/search"):
        MODE["reads"] = "local"   # status asked the hub; the other reads answer from the store
    return out


def semantic(query: str, params: dict[str, str]) -> Json:
    """A search by meaning (#541): the embedder that runs on this Mac makes the vector, the hub searches. It loads no model
    of its own for one question: when no embedder answers, the hub gives hits by words, and the note says why. Without the
    hub the store here answers, by words too (call)."""
    import io
    from . import local, shim
    from .routes import args_of
    if local.forced() or not URL:
        return call("/api/search", {"q": query, "semantic": "1", **params})
    ask: Json = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "relic_search", "arguments": args_of(params.items()) | {"query": query, "semantic": True}}}
    msg = shim.add_vector(ask, engines=["running"])
    failed = msg.pop("_embed_failed", None)
    try:
        out = shim.forward(URL, msg)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError:   # nobody there: call() knows whether a store here may answer
        return call("/api/search", {"q": query, "semantic": "1", **params})
    got: Json = (out.get("result") if isinstance(out, dict) else None) or {"isError": True, "content": [{"text": str(out)}]}
    said = got["content"][0]["text"]
    if got.get("isError"):   # as /api/search words it
        raise urllib.error.HTTPError(URL, 400, "", None, io.BytesIO(json.dumps({"error": said}, ensure_ascii=False).encode()))  # type: ignore[arg-type]
    r: Json = json.loads(said)
    if failed:
        r["note"] = "searched by words, not by meaning: " + "; ".join(failed).removeprefix("running: RuntimeError: ")
    return r


def _local(path: str, params: dict[str, str], why: str, refused: int = 0) -> Json:
    """The same route answered from this machine's store; an error is raised as the hub's would be (same text, same exit).
    It says so on stderr, with the store's newest row (#386)."""
    import io
    from . import local
    print(local.notice(why, refused), file=sys.stderr)
    status, body = local.Reader().get(path, list(params.items()))
    MODE.clear()
    MODE.update(used="local", why=why, root=local.root())
    if status != 200:
        raise urllib.error.HTTPError(path, status, "embedded", None, io.BytesIO(local.error_text(body).encode()))  # type: ignore[arg-type]
    return body


def git_project(cwd: str | None = None) -> str:
    """The repo a folder is in: the main checkout of its git repo (a linked worktree's common dir is <repo>/.git), else
    its toplevel, else the folder itself. cli/src/cmds.rs git_project() keeps the same rule."""
    import subprocess
    here = os.path.abspath(cwd or os.getcwd())
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel"], cwd=here,
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return here
    lines = r.stdout.splitlines() if r.returncode == 0 else []
    if len(lines) == 2:
        common, top = lines
        return os.path.dirname(common) if os.path.basename(common) == ".git" else top
    return here


def context_project(value: str | None) -> str:
    """What --project names, as the hub reads it: a host/org/repo tail (github.com/org/repo) as typed; a folder on this
    machine ('.', a subfolder, a worktree) as its repo (git_project); anything else as typed. None: the current folder's
    repo. cli/src/cmds.rs context_project() keeps the same rule."""
    if not value:
        return git_project()
    if not re.fullmatch(r"[^/]+\.[^/]+/[^/]+/[^/]+", value.strip().strip("/")) and os.path.isdir(value):
        return git_project(os.path.realpath(value))
    return value


def _context(rest: list[str], as_json: bool) -> None:
    """relic5 context: never fails a session start. Bad flags exit 2; a hub that is down, slow or refuses prints one
    line on stderr and nothing on stdout, exit 0."""
    if rest and rest[0] == "install-hook":   # the SessionStart hook into a settings file named with --settings (#370)
        from .context_hook import install
        sys.exit(install(rest[1:]))
    project = _opt(rest, "--project")
    repo = _opt(rest, "--repo")   # --repo is --project's other name (#370)
    p = {"project": context_project(project or repo), "days": _opt(rest, "--days", "14"), "limit": _opt(rest, "--limit", "5")}
    for k in ("days", "limit"):
        if not p[k].isdigit() or (k == "limit" and int(p[k]) < 1):
            print(f"relic5: --{k} must be a whole number" + (" >= 1" if k == "limit" else ""), file=sys.stderr)
            sys.exit(EXIT_USAGE)
    try:
        r = call("/api/context", p, timeout=float(os.environ.get("RELIC5_CONTEXT_TIMEOUT") or 5))
    except urllib.error.HTTPError as ex:
        print(f"relic5 context: the hub answered {ex.code}", file=sys.stderr)
        return
    except _client.NoHub as ex:
        print(f"relic5 context: {str(ex).splitlines()[0]}", file=sys.stderr)
        return
    except (OSError, ValueError) as ex:   # URLError, a timeout, a reset, an answer that is not JSON
        print(f"relic5 context: hub unreachable ({URL}): {getattr(ex, 'reason', ex)}", file=sys.stderr)
        return
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    elif r.get("text"):
        sys.stdout.write(r["text"])


def _th(ts: str | None) -> str:
    """A UTC ISO time on the fleet's clock: 'YYYY-MM-DDTHH:MM' in Bangkok (+07), as ts_th prints (#325). py.rs th()."""
    from datetime import datetime, timedelta, timezone
    if not ts:
        return ""
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts[:16]
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%dT%H:%M")


def _left_out(r: Json) -> str:
    """skills' footer (#321): what the catalogue left out, and that --all shows it."""
    x = r.get("excluded") or {}
    parts = [f"{n} {what}" for n, what in ((x.get("unknown_words", 0), "unknown /words"), (x.get("automated", 0), "scheduled prompts")) if n]
    return f" ({', '.join(parts)} left out: --all shows them)" if parts else ""


def _marked(txt: str, marks: list[list[int]], on: bool) -> str:
    """The snippet with its query terms in bold when the output is a terminal (#354); the plain text otherwise."""
    if not on:
        return txt
    out, at = "", 0
    for a, b in marks:
        if a >= len(txt):
            break
        out += txt[at:a] + "\x1b[1;33m" + txt[a:b] + "\x1b[0m"
        at = min(b, len(txt))
    return out + txt[at:]


def _line(h: Json, width: int = 110, color: bool | None = None) -> str:
    raw = h.get("text_snippet") or h.get("text") or ""
    txt = " ".join(raw.split())[:width]
    marks = h.get("snippet_marks") if " ".join(raw.split()) == raw else None   # marks index the snippet as sent
    txt = _marked(txt, [[a, min(b, width)] for a, b in marks or [] if a < width], sys.stdout.isatty() if color is None else color)
    who = ",".join(h.get("machines") or [])
    return f"{_th(h.get('ts'))}  {who:<7} {h.get('role') or '':<9} {(h.get('session_uuid') or '')[:8]}  {txt}"


SEARCH_FLAGS = ("with", "limit", "role", "since", "until", "repo", "session", "horizon", "cursor", "sort", "cwd", "branch",
                "home", "title", "tier", "recency")
"""`relic5 search`'s options, as relic_search takes them (#316, #317): anything else that starts with -- is refused."""

USAGE = {ln.split()[1]: re.split(r" {3,}", ln.strip())[0] for ln in (__doc__ or "").splitlines()
         if ln.startswith("  relic5 ") and len(ln.split()) > 2 and not ln.split()[1].startswith("-")}
"""usage: lines from the help above, by command (#319): a known command without its argument prints its own line."""


def help_of(cmd: str) -> str:
    """The lines of the help above that belong to one command, with the lines that go on below them (#497); "" when unknown."""
    return "\n".join(re.findall(rf"^  relic5 {re.escape(cmd)}(?= |$).*(?:\n {{3,}}.*)*", __doc__ or "", re.M))


CLIENT = {"search", "show", "conversation", "readings", "recap", "chain", "at", "arc", "skills", "handoff", "pending",
          "tail", "status", "mcp", "context"}
"""Commands that read through call() (or the MCP shim): they take --local, --hub and --root (embedded mode, #311)."""

# Exit codes, as relic3: 0 ok · 1 error · 2 usage · 3 parity refused (embed) · 75 locked · 130 cancelled
EXIT_ERROR, EXIT_USAGE, EXIT_LOCKED, EXIT_CANCELLED = 1, 2, 75, 130


def main(argv: list[str] | None = None) -> None:
    try:
        return _main(argv)
    except KeyboardInterrupt:
        sys.exit(EXIT_CANCELLED)
    except urllib.error.HTTPError as ex:
        full = ex.read().decode("utf-8", "replace")
        hint = "" if str(ex.url).startswith("/") else _client.error_hint(ex.code, full, URL)   # a path: the store answered
        print(f"relic5: {ex.code} {full[:300]}" + (f"\n{hint}" if hint else ""), file=sys.stderr)
        sys.exit(EXIT_USAGE if ex.code in (400, 404) else EXIT_ERROR)
    except _client.NoHub as ex:
        print(f"relic5: {ex}", file=sys.stderr)
        sys.exit(EXIT_ERROR)
    except urllib.error.URLError as ex:
        from . import local
        print(f"relic5: hub unreachable ({URL}): {ex.reason}\n{local.fix_hint(URL)}", file=sys.stderr)
        sys.exit(EXIT_ERROR)


def _main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args[0] in ("--version", "-V", "version"):   # #96
        from . import __version__
        print(f"relic5 {__version__}")
        return
    cmd, rest = args[0], args[1:]
    # #497: before the command's own code, which may write or ask the hub. After a bare -- it is a word to search for
    if {"-h", "--help"} & set(rest[:rest.index("--")] if "--" in rest else rest) and (lines := help_of(cmd)):
        print(lines)
        return
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if cmd in CLIENT:   # embedded mode switches (#311): --local, and --root for the store it reads
        if "--local" in rest:
            rest.remove("--local")
            os.environ["RELIC5_LOCAL"] = "1"
        if "--hub" in rest:
            rest.remove("--hub")
            os.environ["RELIC5_HUB"] = "1"
        if (r_ := _opt(rest, "--root")) is not None:
            os.environ["RELIC5_ROOT"] = r_
    if cmd == "receive":   # the one command of a machine's limited key (#502)
        from .receive import main as receive
        receive(rest)
    if cmd == "local-worker":   # relic5 mcp's embedded reader, in a child it can end when idle (local.Worker)
        from .local import worker_main
        return worker_main()
    if cmd == "local-call":   # the Rust client's embedded mode (#311): one hub route from this machine's store, its JSON on stdout
        from . import local
        if len(rest) != 2:
            print("usage: relic5-core local-call <path> <json [[k, v], ...]>", file=sys.stderr)
            sys.exit(EXIT_USAGE)
        st_, ans = local.Reader().get(rest[0], [(str(k), str(v)) for k, v in json.loads(rest[1])])
        if st_ != 200:
            print(f"relic5: {st_} {local.error_text(ans)[:300]}", file=sys.stderr)
            sys.exit(EXIT_USAGE if st_ in (400, 404) else EXIT_ERROR)
        print(json.dumps(ans, ensure_ascii=False))
        return
    if cmd == "token":
        from .tokens import Tokens
        T, sub = Tokens(), rest[:1]
        if sub == ["add"] and len(rest) == 2:          # 2026-10-23 form, kept: a plain legacy line
            print(add_token(rest[1]))
        elif sub == ["new"] and len(rest) >= 2:
            print(T.new(rest[1], _opt(rest, "--expires")))
        elif sub == ["rotate"] and len(rest) >= 2:
            print(T.rotate(rest[1], _opt(rest, "--grace", "24h")))
        elif sub == ["revoke"] and len(rest) == 2:
            T.revoke(rest[1])
            print(f"revoked {rest[1]}")
        elif sub == ["list"]:
            for t in T.list():
                print(f"{t['name']:<16} {t['store']:<15} created {t.get('created') or '-':<21} expires {t.get('expires') or 'never':<21}"
                      + (f" rotating until {t['rotating_until']}" if t.get("rotating_until") else ""))
        else:
            sys.exit("relic5 token new <name> [--expires 90d] | list | rotate <name> [--grace 24h] | revoke <name>")
    elif cmd == "passkey":   # passkeys.py: added from the page (Settings > Passkeys); listed and revoked here
        from .passkeys import Passkeys
        P, sub = Passkeys(), rest[:1]
        if sub == ["list"]:
            rows = P.list()
            for pk_row in rows:
                print(f"{pk_row['name']:<16} rp_id {pk_row.get('rp_id') or '-':<36} created {pk_row.get('created') or '-':<21} "
                      f"last used {pk_row.get('last_used') or 'never'}")
            if not rows:
                print(f"no passkeys ({P.path}); add one in the page: Settings, Passkeys")
        elif sub == ["revoke"] and len(rest) == 2:
            if not P.revoke(rest[1]):
                sys.exit(f"no passkey {rest[1]}")
            print(f"revoked {rest[1]} (its browser sessions end at once)")
        else:
            sys.exit("relic5 passkey list | revoke <name>")
    elif cmd == "index":
        import duckdb
        from .parts import MONTH, Parts
        root = os.path.expanduser(_opt(rest, "--root", ROOT))
        from . import fts, hubmem
        force, vectors, wait = "--force" in rest, "--vectors" in rest, "--wait" in rest
        rest = [a for a in rest if a not in ("--force", "--vectors", "--wait")]
        if strange := [a for a in rest if not MONTH.match(a)]:   # each would be a month without parts, and nothing built
            sys.exit(print(f"relic5 index: not a month: {' '.join(strange)} (2026-12 is one; none = all that changed)", file=sys.stderr) or EXIT_USAGE)
        from .jobs import job
        import fcntl
        # one index at a time, both lanes (relic3 hub/README.md:76: run one indexer at a time). A kernel flock: it goes
        # away with the process, so a dead run never blocks the next one (relic4-scan LEARNED.md:53). Exit 75 = locked.
        lock_dir = fts.lock_dir(root)
        os.makedirs(lock_dir, exist_ok=True)
        lockf = open(os.path.join(lock_dir, ".lock"), "w")
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            sys.exit(print("relic5 index: another index is running (exit 75; --wait to queue)", file=sys.stderr) or 75)
        # an in-memory DuckDB has no temp directory, so at its memory_limit it fails instead of spilling (white,
        # 2026-10-25: index-vectors OOM at 7.4 GiB in 7 s); give it one beside the lock
        con = rfs.duck(duckdb.connect(config={"memory_limit": hubmem.for_index(),
                                              "temp_directory": os.path.join(lock_dir, ".duck-tmp")}),
                         rfs.root_of(root))
        if vectors:   # the slow lane, on its own: vector tables and watermarks only
            if mem := os.environ.get("RELIC5_DUCK_MEM_VECTORS"):
                con.execute(f"SET memory_limit = '{mem}'")
            con.execute("SET preserve_insertion_order = false")   # table_sql ends in ORDER BY
            with job(root, "index-vectors") as j:
                def echo(m: str) -> None:   # each line printed and kept as the job's progress
                    print(m)
                    j.progress(message=m)
                tabs = fts.build(root, con, force=force, lane="vectors", log=echo)
                j.progress(done=len(tabs), unit="tables", message="vectors: " + (",".join(tabs) or "none changed"))
                from . import vec as V
                marks = V.write_marks(root, con, published=True)
                for m, w in marks.items():
                    print(f"vectors {m}: " + ", ".join(f"{k} pending {v['pending']:,} at {v['at']}" for k, v in sorted(w.items())))
            return
        with job(root, "index") as j:
            done = Parts(root).index(con, months=rest or None)
            j.progress(done=len(done), unit="months", message="manifests: " + (",".join(done) or "none changed"))
            def echo_(m: str) -> None:
                print(m)
                j.progress(message=m)
            tabs = fts.build(root, con, force=force, log=echo_)
            j.progress(done=len(tabs), unit="tables", message="fts: " + (",".join(tabs) or "none changed"))
            from . import names as NM
            j.progress(done=NM.build(root, con, Parts(root)), unit="sessions", message="names")
            from . import seals
            _, v = seals.update(rfs.root_of(root))
            j.progress(done=v["checked"], unit="seals", message=f"seals: {v['checked']} checked, {len(v['problems'])} problems")
            from . import sealday
            days = sealday.run(rfs.root_of(root))
            j.progress(done=sum(d["state"] == "reconciled" for d in days), unit="months",
                       message="seal day: " + ", ".join(f"{d['month']} {d['state']}" for d in days if d["state"] != "open")[-300:])
            from . import vec as V
            if V.models(root):   # recount what still waits for a vector (the vector lane alone left it stale for hours)
                marks = V.write_marks(root, con, published=False)
                j.progress(done=sum(v["pending"] for w in marks.values() for v in w.values()), unit="pending", message="vectors pending recounted")
            from . import selfknow
            selfknow.record_size(root)
    elif cmd == "tui":
        from .tui import main as tui
        tui(_client.need(), _client.token_for(URL))   # --token asked for it once; a hub with closed doors needs it every time
    elif cmd == "mcp":
        from .shim import serve as shim
        shim()
    elif cmd == "import" and rest[:1] == ["repair-meta"] and rest[1:2]:   # on the hub: an import machine's counters
        import duckdb
        from . import importer
        root = os.path.abspath(os.path.expanduser(_opt(rest, "--root", ROOT)))
        importer.repair_meta(root, rest[1], duckdb.connect())
    elif cmd == "import" and rest[:1] == ["relic3-links"]:
        import duckdb
        from . import importer
        out = os.path.expanduser(_opt(rest, "--out", "~/.relic-import/relic3-links.parquet"))
        importer.relic3_links(duckdb.connect(), os.path.expanduser(_opt(rest, "--index", "~/.relic3-hub/index")), out)
    elif cmd == "import" and rest[:1] in (["relic3"], ["jsonl-truth"]):
        import duckdb, subprocess as sp
        from . import importer
        idx = os.path.expanduser(_opt(rest, "--index", "~/.relic3-hub/index"))
        out = os.path.expanduser(_opt(rest, "--out", "~/.relic-import/relic3"))
        weeks = [w for w in (_opt(rest, "--weeks", "") or "").split(",") if w]
        known = None
        if "--all" not in rest:   # sessions some machine already holds are skipped (relic4-scan: import by session)
            from .worker import HUB_ROOT   # RELIC5_HUB_ROOT (#286)
            from . import hubssh
            HUB = hubssh.need()
            q = f"COPY ({importer.known_sql(f'{HUB_ROOT}/parts')}) TO '/dev/stdout' (FORMAT csv, HEADER false)"
            known = set(sp.run(["ssh", "-o", "BatchMode=yes", HUB, f'duckdb -c "{q}"'],
                               capture_output=True, text=True, check=True).stdout.split())
            print(f"known sessions on the hub: {len(known):,}")
        if rest[0] == "jsonl-truth":
            importer.convert_truth(duckdb.connect(), os.path.expanduser(_opt(rest, "--truth", "~/jsonl-truth/nat")),
                                   os.path.expanduser(_opt(rest, "--out", "~/.relic-import/jsonl-truth")) if "--out" not in sys.argv else out, known)
        else:
            importer.convert(duckdb.connect(), idx, out, known, weeks=weeks or None)
    elif cmd == "embed":
        from .worker import main as wm
        wm(rest)
    elif cmd == "embedders":   # on the hub: whom it may ask for vectors by itself (#444)
        from .embedders import main as em
        sys.exit(em(rest, as_json))
    elif cmd == "gc":   # dry run only, on the hub
        from .gc import report
        r = report(os.path.expanduser(_opt(rest, "--root", ROOT)))
        if as_json:
            print(json.dumps(r, indent=1))
        else:
            for g in r["generations"]:
                print(f"gen   {g['gen']:<28} {g['bytes'] / 1e9:6.2f} GB  {'live' if g['live'] else 'reclaimable'}")
            for a in r["attic"]:
                print(f"attic {a['item']:<28} {a['bytes'] / 1e9:6.2f} GB  " + (f"safe: other copy = {a['other_copy']}" if a["safe"] else "KEEP: no other copy known"))
            for f, b in r["logs"].items():
                print(f"log   {f:<28} {b / 1e6:6.1f} MB")
            print(f"reclaimable {r['reclaimable_bytes'] / 1e9:.2f} GB (dry run: nothing deleted)")
            if r["not_ours"]:
                print("not relic5's, for Nat to decide (never touched):")
                for o in r["not_ours"]:
                    size = f"{o['bytes'] / 1e9:6.1f} GB" if o["bytes"] is not None else "        "
                    print(f"  {o['what']:<24} {size}  {o['about']}")
    elif cmd == "eval":
        from .evaluate import main as ev
        ev(rest)
    elif cmd == "log":
        from .jobs import read
        root = os.path.expanduser(_opt(rest, "--root", ROOT))
        evs, _ = read(root)
        for e in reversed(evs[:int(_opt(rest, "-n", "30"))]):
            what = ": ".join(x for x in (e.get("message"), e.get("line") or e.get("step")) if x)
            print(f"{e['at']}  {e['verb']:<7} {e['state']:<8} rc={e.get('rc', '')!s:<2} {e.get('host', '')[:12]:<12} {what[:90]}")
    elif cmd == "serve":
        serve(rest)
    elif cmd == "search":
        lit = rest[rest.index("--") + 1:] if "--" in rest else []   # after a bare --, every word is searched as is
        rest = rest[:rest.index("--")] if "--" in rest else rest
        params = {k: o for k in SEARCH_FLAGS if (o := _opt(rest, "--" + k))}
        by_meaning = "--semantic" in rest
        rest = [w for w in rest if w != "--semantic"]
        if bad := [w for w in rest if w.startswith("--") and len(w) > 2]:   # #316: never search a flag as a word
            print(f"relic5: unknown option {bad[0]} for search (known: {' '.join('--' + k for k in SEARCH_FLAGS)} --semantic --json --local "
                  f"--hub --root; search a literal --word after --)", file=sys.stderr)
            sys.exit(EXIT_USAGE)
        words = rest + lit
        if not " ".join(words).strip():   # #319
            print(f"usage: {USAGE['search']}", file=sys.stderr)
            sys.exit(EXIT_USAGE)
        r = semantic(" ".join(words), params) if by_meaning else call("/api/search", {"q": " ".join(words), **params})
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            for h in r["hits"]:
                print(_line(h))
                if h.get("at_link"):
                    print(f"{'':>9}{h['at_link']}")   # #372: the link that opens at this message
            more = ""
            if r.get("next_cursor"):   # #317: the next page, as a command to run
                import shlex
                again = [*words, *["--semantic"] * by_meaning] + [x for k, v in params.items() if k != "cursor" for x in ("--" + k, v)] + ["--cursor", r["next_cursor"]]
                more = " (more: relic5 search " + " ".join(shlex.quote(x) for x in again) + ")"
            print(f"{len(r['hits'])} hits" + more)
            if r.get("note"):
                print(f"note: {r['note']}")
    elif cmd == "show" and rest:   # #96: open a hit (uid, relic5:// or relic3:// link), the same as MCP relic_show
        r = call("/api/show", {"id": rest[0], "before": _opt(rest, "--before", "2"), "after": _opt(rest, "--after", "2")})
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            t = r["target"]
            for x in r.get("before") or []:
                print(f"   {x['ts_th'][:16].replace('T', ' ')} {x['role']}: {' '.join((x.get('text') or '').split())[:200]}")
            print(f"── {t['ts_th'][:16].replace('T', ' ')} {t['role']}  {t.get('sid') or ''}  {t.get('src_path') or ''}:{t.get('src_line') or ''}")
            if r.get("at_link"):
                print(f"   {r['at_link']}")
            print("".join(x.get("text") or "" for x in r.get("parts") or [t]).rstrip() + "\n")
            for x in r.get("after") or []:
                print(f"   {x['ts_th'][:16].replace('T', ' ')} {x['role']}: {' '.join((x.get('text') or '').split())[:200]}")
    elif cmd == "conversation" and rest:
        p: dict[str, str] = {"id": rest[0], "offset": _opt(rest, "--offset", "0"), "limit": _opt(rest, "--limit", "0") or "0"}
        if "--tools" in rest:
            p["tools"] = "1"
        if who := _opt(rest, "--role"):
            p["role"] = who
        for flag, key in (("--max-chars", "max_chars"), ("--max-message-chars", "max_message_chars")):
            if val := _opt(rest, flag):
                p[key] = val
        if "--no-fold" in rest:
            p["fold"] = "0"
        off, total = int(p["offset"]), None
        while True:
            r = call("/api/conversation", p | {"offset": str(off), "limit": p["limit"] if p["limit"] != "0" else "1000"})
            if as_json:
                print(json.dumps(r, ensure_ascii=False, indent=1))
                break
            if total is None:
                total = r["total"]
                print(f"{r['uuid']}  {r.get('name') or ''}\n{r.get('repo') or ''}  {_th(r['startedAt'])} .. {_th(r['endedAt'])} +07  {total} turns\n")
            for t in r["turns"]:
                if t["role"] == "tool":
                    print(f"   {t['ts_th'][11:16]} {t['name']}: {t['text']}")
                else:
                    print(f"── {t['ts_th'][:16].replace('T', ' ')} {t['role']}\n{(t['text'] or '').rstrip()}\n")
            if p["limit"] != "0" or int(p.get("max_chars") or 0) > 0 or r["next_offset"] is None:   # a budget is one page, not a total to page through
                print(f"next: --offset {r['next_offset']}" if r["next_offset"] is not None else r.get("hint") or "")
                break
            off = r["next_offset"]
    elif cmd == "readings":
        p = {k: o for k in ("since", "until", "grain", "model", "q", "limit", "offset", "kind") if (o := _opt(rest, "--" + k))}
        p.setdefault("limit", "20")
        r = call("/api/readings", p)
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        elif r.get("kind") == "sessions":
            print(f"{r['total']:,} session readings" + (f"\n{r['note']}" if r.get("note") else ""))
            for x in r["rows"]:
                print(f"\n── {(x.get('at') or '')[:16]} {x['sid']}  {x['model']}  {x.get('type') or ''}")
                print(f"focus: {x.get('focus')}")
                for w in x.get("work") or []:
                    print(f"  - {w}")
                if x.get("ended"):
                    print(f"ended: {x['ended']}")
                for o in x.get("open") or []:
                    print(f"  open: {o}")
                if x.get("th"):
                    print(f"th: {x['th']}")
        else:
            print(f"{r['total']:,} readings · " + ", ".join(f"{m} {n:,}" for m, n in r["models"].items()) + (f"\n{r['note']}" if r.get("note") else ""))
            for x in r["rows"]:
                print(f"\n── {x['start']} {x['grain']}  {x['model']}{' deep' if x['deep'] else ''}  {x.get('type') or ''}")
                print(f"focus: {x.get('focus')}")
                for w in x.get("work") or []:
                    print(f"  - {w}")
                for k in ("distraction", "friction", "lesson"):
                    if x.get(k) and x[k] != "none":
                        print(f"{k}: {x[k]}")
                if x.get("th"):
                    print(f"th: {x['th']}")
    elif cmd == "recap" and rest:
        r = call("/api/recap", {"id": rest[0], "limit": _opt(rest, "--limit", "20")})
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print(f"{r['uuid']}  {r.get('name') or ''}\n{r.get('repo') or ''}  {_th(r['startedAt'])} .. {_th(r['endedAt'])} +07  "
                  f"{r['turns']['user']} turns asked, {r['turns']['shown']} shown")
            for t in r["asked"]:
                print(f"  {_th(t['ts'])}  {' '.join(channel.plain(t['text']).split())[:160]}")
            print("tools: " + ", ".join(f"{k} {v}" for k, v in list(r["tools"].items())[:12]))
            print("files edited: " + (", ".join(list(r["files_edited"])[:12]) or "none"))
            if r["ended"]:
                print(f"ended {_th(r['ended']['ts'])}: {' '.join(r['ended']['text'].split())[:300]}")
            rd = r.get("reading")
            if rd:
                print(f"reading ({rd.get('model')}): {rd.get('focus')}")
                for o in rd.get("open") or []:
                    print(f"  open: {o}")
            if r["more"]:
                print(r["more"])
    elif cmd == "chain" and rest:
        p = {"id": rest[0]} | {k: o for k in ("before", "after", "scope", "gap-hours") if (o := _opt(rest, "--" + k))}
        p = {k.replace("-", "_"): v for k, v in p.items()}
        r = call("/api/chain", p)
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print(f"{r['scope']} {r['scope_value']}: session {r['position']} of {r['in_scope']}"
                  + (f"  ({r['more']})" if r.get("more") else ""))
            for n in r["nodes"]:
                if n.get("gap_before") == "gap":
                    print(f"   ┆ {n['gap_before_s'] / 3600:.1f} h gap")
                elif n.get("gap_before") == "parallel":
                    print("   ┆ ran in parallel with the one above")
                mark = "▶" if n["is_target"] else "•"
                print(f"{mark} {n['start_th']} .. {(n['end_th'] or '')[11:]}  {n['uuid'][:8]} {n['machine']}  {n.get('title') or ''}")
                if n.get("first_ask"):
                    print(f"     asked: {n['first_ask']}")
                if n.get("last_reply"):
                    print(f"     ended: {n['last_reply']}")
                if n.get("files_edited"):
                    print("     edited: " + ", ".join(n["files_edited"]))
    elif cmd == "at" and rest:
        p = {"moment": rest[0]} | {k: o for k in ("span", "limit") if (o := _opt(rest, "--" + k))}
        r = call("/api/at", p)
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print(f"at {r['moment_th']} (Bangkok), {r['from_th']} .. {r['to_th'][11:]}")
            for x in r["readings"]:
                print(f"  reading {x['grain']:>3} {x['start'][11:]}-{x['end'][11:]} {x['model']}: {x.get('focus')}")
            print(f"{len(r['sessions'])} sessions running")
            for x in r["sessions"]:
                lt = x.get("last_turn") or {}
                print(f"  {'▶' if x['is_hit'] else '•'} {x['uuid'][:8]} {x['machine']}  {x.get('title') or ''}")
                if lt.get("text"):
                    print(f"      {lt.get('at_th') or ''} {lt.get('role')}: {lt['text']}")
            for c in r["commits"]:
                print(f"  commit {c['at_th']} {c['repo']} {c['hash'][:8]}  {c['title']}")
            for q in r["searches"]:
                print(f"  searched: {q['query']} ({q['times']}x, {q['hits']} hits)")
    elif cmd == "arc" and rest:
        rest2 = list(rest)
        p = {k: o for k in ("since", "until", "cap") if (o := _opt(rest2, "--" + k))}
        p["words"] = " ".join(w for w in rest2 if not w.startswith("--"))
        r = call("/api/arc", p)
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print(f"arc of '{r['words']}': {r['hits']:,} hits ({r['how']})")
            for k in ("first", "last"):
                if r.get(k):
                    print(f"{k}: {r[k]['at_th']} [{r[k]['project']}] {r[k]['text'][:160]}\n       {r[k]['link']}")
            for m in r["months"]:
                print(f"  {m['month']}  {m['hits']:>5} hits  {m['sessions']:>4} sessions  " + ", ".join(f"{k} {v}" for k, v in m["projects"].items()))
            for t in r["turning_points"]:
                print(f"turn {t['month']}: {t['why']}\n   {t['hit']['text'][:160]}\n   {t['hit']['link']}")
            for x in r["readings"][:12]:
                print(f"  read {x['day']} {x['model']}: {x.get('focus')}")
    elif cmd == "duck-mem":   # #306: no token on purpose, so only a tokenless door (this box, Nat's tailnet) may change it
        rest2 = [x for x in rest if x != "--no-save"]
        url = _client.need().rstrip("/") + "/api/duck-mem"
        if rest2:
            body = json.dumps({"memory_limit": rest2[0], "persist": "--no-save" not in rest}).encode()
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-Relic5-Request": "1"})
        else:
            req = _client.bearer(urllib.request.Request(url))
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                r = json.load(resp)
        except urllib.error.HTTPError as ex:
            print(f"relic5 duck-mem: {ex.code} {json.loads(ex.read() or b'{}').get('error', '')}", file=sys.stderr)
            raise SystemExit(EXIT_USAGE if ex.code in (400, 403) else EXIT_ERROR) from None
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print(f"memory_limit {r['memory_limit']}" + (f" (was {r['before']})" if r.get("before") else "")
                  + f" · saved {r.get('saved') or '-'} · default {r['default']}" + (f" · env {r['env']}" if r.get("env") else ""))
    elif cmd == "skills":   # #299
        rest2 = list(rest)
        p = {k: o for k in ("since", "until", "project", "machine", "contains", "top", "session") if (o := _opt(rest2, "--" + k))}
        for k in ("sessions", "all", "auto", "ai", "drift"):
            if "--" + k in rest2:
                p[k] = "1"
        r = call("/api/skills", p)
        if as_json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        elif "drifted" in r:   # #374
            from .skills_drift import render
            print("\n".join(render(r)))
        elif "total_ai" in r:
            n, a = r["total_launched"], r["total_ai"]
            print(f"skills an AI launched on its own{' since ' + r['since'] if r.get('since') else ''}"
                  f"{' until ' + r['until'] if r.get('until') else ''}: {a:,} of {n:,} Skill calls ({round(100 * a / n) if n else 0}%) "
                  f"had no human /name typed before them in that session")
            print(f"  {'by AI':>6} {'launched':>8} {'share':>5} {'sessions':>8}  {'first':<10} {'last':<10}  skill")
            for x in r["skills"]:
                months = "  ".join(f"{m[2:]} {k}" for m, k in x["months"].items())
                print(f"  {x['ai']:>6} {x['launched']:>8} {round(100 * x['share']):>4}% {x['sessions']:>8}  {(x['first'] or '')[:10]:<10} "
                      f"{(x['last'] or '')[:10]:<10}  /{x['skill']}  | {months}")
            for title, key in (("by model", "by_model"), ("by project", "by_project")):
                print(f"{title}: " + " · ".join(f"{k} {v['ai']}/{v['launched']}" for k, v in r[key].items()))
        elif "prompts" in r and isinstance(r.get("prompts"), list):
            print(f"session {r['session']}: {len(r['prompts'])} prompts typed a {'' if '--all' in rest2 else 'known '}skill"
                  + _left_out(r))
            for x in r["prompts"]:
                print(f"  {x['at'][:16].replace('T', ' ')}  {' '.join('/' + s for s in x['skills'])}  " + x["text"].replace("\n", " ")[:120])
        elif "sessions" in r and isinstance(r.get("sessions"), list):
            for x in r["sessions"]:
                sk = " ".join("/" + k + (f"x{n}" if n > 1 else "") for k, n in x["skills"].items())
                print(f"{x['start'][:16].replace('T', ' ')}  {x['machine']:<6} {x['sid'][:8]}  {(x.get('title') or x.get('project') or '')[:40]:<40}  {sk}")
            print(f"{len(r['sessions'])} sessions" + _left_out(r))
        else:
            left = r.get("excluded") or {}
            print(f"skills typed{' since ' + r['since'] if r.get('since') else ''}{' until ' + r['until'] if r.get('until') else ''}: "
                  f"{r.get('total_skills', 0)} skills, {r.get('total_prompts', 0)} prompts, {r.get('sessions', 0)} sessions "
                  f"(catalogue {r.get('catalogue', 0)}; left out: {left.get('automated', 0)} scheduled prompts, {left.get('unknown_words', 0)} unknown /words)")
            print(f"  {'sessions':>8} {'prompts':>7} {'launched':>8} {'by AI':>6}  {'first':<10} {'last':<10}  skill")
            for x in r["skills"]:
                months = "  ".join(f"{m[2:]} {n}" for m, n in x["months"].items())
                kind = "" if x["kind"] == "skill" else f" ({x['kind']})"
                print(f"  {x['sessions']:>8} {x['prompts']:>7} {x['launched']:>8} {x.get('ai', 0):>6}  {x['first'][:10]:<10} "
                      f"{x['last'][:10]:<10}  /{x['skill']}{kind}  {' '.join(x['machines'])}  | {months}")
    elif cmd == "context":
        _context(rest, as_json)
    elif cmd == "handoff" and rest:
        print(call("/api/handoff", {"id": rest[0], "user_only": "1" if "--role" in rest else "0"})["text"])
    elif cmd == "pending":   # relic3 `pending`: what is not searchable yet, by lane
        st = call("/api/status", {})
        f, v = st.get("freshness", {}), st["watermarks"]["vectors"]
        lane = (st.get("queue") or {}).get("index")   # a hub before #447 only warns of them
        waits = lane["months"] if lane else [w.split()[1].rstrip(":") for w in st["warnings"] if w.startswith("month ")]
        print(f"BM25: index {st['watermarks']['fts']['at']} ({(f.get('fts') or {}).get('age_s')} s ago); stale months: "
              + (", ".join(waits) or "none"))
        for model, per in (v.get("models") or {}).items():
            print(f"vectors {model}: " + ", ".join(f"{m} {x['pending']:,} pending (embedded to {x['at']})" for m, x in sorted(per.items())))
        for m, x in sorted(f.get("machines", {}).items()):
            print(f"push {m}: newest row {x['newest_ts']}, pushed {x['pushed_at']}, {x['lag_s']} s behind now")
        rd = st.get("readings") or {}
        if rd.get("newest_day"):
            print(f"readings: newest day {rd['newest_day']}, {rd['lag_days']} days behind"
                  + (f"; month recap missing: {', '.join(rd['recap_missing'])}" if rd.get("recap_missing") else ""))
    elif cmd == "tail":
        import time as _t
        params = {k: o for k in ("session", "machine", "n") if (o := _opt(rest, "--" + k))}
        full = "--full" in rest
        if full:
            params["full"] = "1"
        follow, seen = "-f" in rest, set[str]()
        while True:
            r = call("/api/tail", params)
            for x in reversed(r["rows"]):
                # one message is often written twice (a queued prompt, a re-sent assistant block): show it once
                said = (x["sid"], x["role"], " ".join((x["text"] or "").split()))
                if x["msgkey"] in seen or str(said) in seen:
                    continue
                seen.update((x["msgkey"], str(said)))
                head = f"{x['ts_th'][:16]} {','.join(x['machines']):<9} {x['role']:<9} {(x['session_name'] or x['sid'] or '')[:24]:<24}"
                if full:
                    print(f"── {head.rstrip()}  {(x['sid'] or '')[:8]}\n{(x['text'] or '').rstrip()}\n")
                else:
                    print(f"{head} {said[2][:110]}")
            if not follow:
                break
            sys.stdout.flush()   # #320: a pipe or a file sees each poll's rows now, not at 8 KB or at exit
            _t.sleep(30)
    elif cmd == "seal-day":   # on the hub: reconcile closed months (sealday.py); every index runs it too
        from . import sealday
        root = os.path.abspath(os.path.expanduser(_opt(rest, "--root", ROOT)))
        want = [a for a in rest if len(a) == 7 and a[4] == "-"]
        states = [sealday.reconcile(root, m) for m in want] if want else sealday.run(root)
        for d in states:
            if d["state"] == "open":
                continue
            extra = d["fingerprint"] or "; ".join((d["problems"] or d["waiting"])[:3])
            print(f"{d['month']}  {d['state']:<10} {extra}" + (f"  ({d['amendments']} amendment(s))" if d["amendments"] else ""))
        sys.exit(1 if any(d["state"] == "blocked" for d in states) else 0)
    elif cmd == "seals":   # on the hub: the machines' month seals as the hub holds them; --verify exits 1 on a difference
        from . import seals
        root = os.path.abspath(os.path.expanduser(_opt(rest, "--root", ROOT)))
        if "--retire" in rest:   # relic5 seals --retire <machine> --why "..."  (after its parts went to the attic)
            m = _opt(rest, "--retire", "")
            by = _opt(rest, "--succeeded-by", "")
            if not by:
                sys.exit(print("relic5 seals --retire needs --succeeded-by <machine | 'nothing: reason'> (docs/RETIRED.md)", file=sys.stderr) or 2)
            n = seals.retire(root, m, _opt(rest, "--why", "parts moved to the attic"), by)
            if not n:
                sys.exit(print(f"{m}: no seal records", file=sys.stderr) or 1)
            print(f"{m}: {n} sealed months moved to index/_seals/retired.json")
            from . import local, machines
            if os.path.realpath(root) == os.path.realpath(local.root()):   # this hub's own store
                if m in machines.occasional():
                    machines.mark([m], on=False)
                    print(f"{m}: no longer marked as occasional")
                if off_ := [x for x in machines.streams_off() if x.split(":")[0] == m]:
                    machines.mark(off_, on=False, key="streams-off")
                    print(f"{m}: its streams-off marks are gone")
            sys.exit(0)
        vf = seals.verify(root) if "--verify" in rest else None
        for m, x in seals.summary(root)["machines"].items():
            print(f"{m:<20} {x['sealed']:>3} sealed months · newest seal {x['newest_sealed_at'] or 'none'} · resealed {x['resealed']}")
        if vf is not None:
            print(f"verify: {vf['checked']} sealed months checked, {len(vf['problems'])} problems")
            for p_ in vf["problems"]:
                print("  " + p_)
            sys.exit(1 if vf["problems"] else 0)
    elif cmd in ("occasional", "streams-off"):   # the hub's own settings (hub.json, #405, #467): nothing changes on the machine they name
        import shlex
        from . import hubmem, local, machines
        from .parts import Parts
        if (r_ := _opt(rest, "--root")) is not None:
            os.environ["RELIC5_ROOT"] = r_
        off, names = "--not" in rest, [a for a in rest if a != "--not"]
        there = machines.streams_off() if off else []   # one written wrong by hand can still go
        if off and not names or any(a.startswith("-") for a in names) or \
                cmd == "streams-off" and any(a.partition(":")[2] not in machines.STREAMS and a not in there for a in names):
            sys.exit(print(f"usage: {USAGE[cmd]}", file=sys.stderr) or EXIT_USAGE)
        named = os.environ.get("RELIC5_URL")
        if (local.elsewhere(named) if named else local.hub_elsewhere()) or not local.has_store():
            but = f" (RELIC5_URL says {named}; if that is this machine, put RELIC5_URL= before the command)" if named else ""
            sys.exit(print(f"relic5 {cmd}: this is a setting of the hub, and the hub is not this machine, or in another account of it: run it there{but}", file=sys.stderr) or EXIT_USAGE)
        here = [m for m in Parts(local.root()).machines() if not m.endswith("-import")]
        if not off and (strange := [m for a in names if (m := a.split(":")[0]) not in here]):
            sys.exit(print(f"relic5 {cmd}: the hub has no machine {', '.join(strange)}; it has {', '.join(here)}", file=sys.stderr) or EXIT_USAGE)
        try:
            before = (machines.occasional if cmd == "occasional" else machines.streams_off)(strict=True)   # a file that cannot be read is not "none"
            have = machines.mark(names, on=not off, key=cmd) if names else before
        except (OSError, ValueError) as ex:
            sys.exit(print(f"relic5 {cmd}: {ex}", file=sys.stderr) or EXIT_ERROR)
        print(json.dumps({cmd: have, "config": hubmem.CONFIG}) if as_json else
              f"{cmd}: {', '.join(have) or 'none'}  ({hubmem.CONFIG})")
        if off and (never := [m for m in names if m not in before]):
            print(f"{', '.join(never)}: not marked before either", file=sys.stderr)
        if gone := [m for m in have if m.split(":")[0] not in here]:
            print(f"the hub has no machine {', '.join(dict.fromkeys(m.split(':')[0] for m in gone))} (any more): relic5 {cmd} --not {shlex.join(gone)}", file=sys.stderr)
    elif cmd in ("archive", "unarchive"):   # this machine only, no hub (archive.py, #367)
        from . import archive
        sys.exit(archive.cli(cmd, rest))
    elif cmd == "engine":   # the Rust relic5 switches engines (#311); the Python CLI has only its own
        if rest and rest[0] not in ("py", "default"):
            print("relic5: this relic5 has only the py engine\n  install the rs one: just cli --engine rs (in a relic5 checkout)",
                  file=sys.stderr)
            sys.exit(EXIT_USAGE)
        print("engine py   (the Python CLI)\nthis build has: py")
    elif cmd in ("link", "links", "sync", "searched", "trace", "memory", "hindsight"):
        print(f"relic5 {cmd}: only the Rust relic5 has it (docs/CLI.md, \"Install\")", file=sys.stderr)
        sys.exit(EXIT_USAGE)
    elif cmd == "doctor":
        from . import doctor
        from . import local

        def store() -> Json | None:   # #386: a store here while the hub is elsewhere, and the hub answered
            if MODE.get("used") != "hub" or not (local.hub_elsewhere() and local.has_store()):
                return None
            return {"root": local.root(), "newest_ts": local.newest(machine=doctor.this_machine()), "newest_all": local.newest()}

        def homes() -> list[Json]:   # #467: asked of the hub that gave the status, and only a hint: no answer is no problem
            if MODE.get("used") != "hub":
                return []
            tok = _client.token_for(URL)
            try:
                with urllib.request.urlopen(urllib.request.Request(URL.rstrip("/") + "/api/homes", headers={"Authorization": "Bearer " + tok} if tok else {}),
                                            timeout=20) as r:
                    return json.load(r).get("homes") or []
            except (OSError, ValueError, http.client.HTTPException):   # the last: the hub went away in the middle of it
                return []
        sys.exit(doctor.main(rest, lambda: call("/api/status", {}), store, doctor.sending, homes))
    elif cmd == "status":
        r = call("/api/status", {})
        print(json.dumps({"mode": dict(MODE) | {"engine": "py"}, **r}, ensure_ascii=False, indent=1))   # the Python CLI: py only
    elif cmd == "open":   # #475
        print('relic5 open: only the Rust relic5 has it (docs/CLI.md, "Install")', file=sys.stderr)
        sys.exit(EXIT_USAGE)
    elif cmd in USAGE:   # #319: a known command, called without what it needs
        print(f"usage: {USAGE[cmd]}", file=sys.stderr)
        sys.exit(EXIT_USAGE)
    else:
        print(f"unknown command '{cmd}'\n  relic5 --help", file=sys.stderr)
        sys.exit(EXIT_USAGE)


if __name__ == "__main__":
    main()
