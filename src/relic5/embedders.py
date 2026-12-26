"""embedders.py: the embedders that the hub may call by itself, kept on the hub (#444, part of #442).

  relic5 embedders add <name> <url> --model M [--batch 64] [--note "..."]    compare its vectors, then take it (exit 3: refused)
  relic5 embedders ls                      name, address, up or down, texts/s, last used, parity
  relic5 embedders check [name]            ask it now and compare its vectors again (exit 3: they differ, 1: no answer)
  relic5 embedders rm <name>

  ~/.config/relic5/embedders.json (RELIC5_EMBEDDERS)    {"embed": [{name, url, api, model, batch, note, ...}]}

The shape is that of embed/embed-router.py's workers.json, so that one list can serve both later; other keys in the file stay
as they are. The order of the list is the order in which pick() asks. What the hub measured stands beside each entry:
  parity        the last comparison with stored vectors, with the address and the model it was made with. After a change of
                either it counts no more, so a new address never inherits an old pass.
  texts_per_s   last_used

The texts of messages are sent there. So an address is this machine (loopback) or the tailnet, never a LAN or public one,
and that is looked at again on every connection, before a text is sent. No proxy is used and no redirect is followed.
An empty list changes nothing: `relic5 embed` works without this file.
"""
import fcntl, http.client, ipaddress, json, math, os, re, socket, sys, tempfile, threading, time, urllib.parse
from collections.abc import Callable
from typing import NotRequired, TypedDict

from . import store as rfs
from .encode import PROMPT
from .queuestate import utc
from .types_ import Json

MODEL = "unsloth--embeddinggemma-300m@806f5f90"   # vec.DEFAULT, without loading vec for it
DIMS = {MODEL: 768}   # the stored models an embedder can work for, and how long their vectors are
MIN_COS = 0.99        # the 5th percentile of the cosine has to be above it, as for `relic5 embed`
COMPARE = 200         # texts for one comparison
CONNECT_S, ASK_S, WORK_S = 3.0, 10.0, 300.0   # to connect; for one word, which may have to load the model first; for a batch
NAME = re.compile(r"[a-z0-9-]+")
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
_lock = threading.Lock()


class Parity(TypedDict):
    url: str
    model: str          # the embedder's name for the model
    vectors: str        # the stored vectors it was compared with (model@hash)
    n: int              # texts compared; 0: the store had no vectors yet
    p05: float | None   # 5th percentile of the cosine; None when n is 0
    at: str


class Embedder(TypedDict):
    name: str
    url: str
    api: str
    model: str
    batch: int
    note: str
    parity: NotRequired[Parity]
    texts_per_s: NotRequired[float]
    last_used: NotRequired[str]


class EmbedderError(RuntimeError):
    """What is wrong with an embedder or with the list, in a sentence for a person."""


class ParityRefused(EmbedderError):
    """Its vectors are not those of the store."""


# ---- the address ----------------------------------------------------------------------------------------------

def _place(ip: str) -> str | None:
    """'this machine' or 'the tailnet'; None for any other address."""
    a = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return "this machine" if a.is_loopback else "the tailnet" if any(a in n for n in TAILNET) else None


def address(url: str) -> tuple[str, str]:
    """-> (the address as it is kept, 'this machine' or 'the tailnet'). EmbedderError for any other place. Every address
    that a name has must be allowed. A .ts.net name is not looked up here; _post looks at where its connection ends."""
    try:
        u = urllib.parse.urlsplit(url)
        host, port = (u.hostname or "").rstrip("."), u.port
    except ValueError as ex:
        raise EmbedderError(f"{url!r} is not an address: {ex}") from None
    if u.scheme not in ("http", "https") or not host or not re.fullmatch(r"[!-~]+", url):
        raise EmbedderError(f"{url!r} is not an address like http://127.0.0.1:11445")
    if u.username is not None or u.password is not None or u.query or u.fragment:
        raise EmbedderError("an embedder's address has no user, password, ? or #")
    kept = f"{u.scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port is not None else ''}{u.path.rstrip('/')}"
    if host.endswith(".ts.net"):
        return kept, "the tailnet"
    try:
        ips = sorted({str(x[4][0]) for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    except (OSError, UnicodeError) as ex:
        raise EmbedderError(f"{host} cannot be looked up ({_why(ex)})") from None
    places = {ip: _place(ip) for ip in ips}
    if bad := [ip for ip, p in places.items() if p is None]:
        raise EmbedderError(f"{kept} is refused: {', '.join(bad)} is neither this machine nor the tailnet, and the texts of messages "
                            "would be sent there")
    return kept, "this machine" if set(places.values()) == {"this machine"} else "the tailnet"


def _why(ex: BaseException) -> str:
    return getattr(ex, "strerror", None) or str(ex) or type(ex).__name__


# ---- the list -------------------------------------------------------------------------------------------------

def path() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_EMBEDDERS") or "~/.config/relic5/embedders.json")


def _read() -> Json:
    """The whole file; {"embed": []} without one. A file that is not a list of embedders is an error, never an empty list:
    the next write would lose what stands in it."""
    p = path()
    try:
        d = rfs.read_json(p)
    except FileNotFoundError:
        return {"embed": []}
    except (OSError, ValueError) as ex:
        raise EmbedderError(f"{p} cannot be read ({_why(ex)})") from None
    if not isinstance(d, dict) or not isinstance(d.setdefault("embed", []), list):
        raise EmbedderError(f'{p} is not a list of embedders: {{"embed": [...]}}')
    for w in d["embed"]:
        if not (isinstance(w, dict) and isinstance(w.get("name"), str) and NAME.fullmatch(w["name"]) and isinstance(w.get("url"), str)):
            raise EmbedderError(f"{p}: every embedder needs a name (a-z, 0-9, -) and a url, and this one has not: {json.dumps(w)[:200]}")
        if not isinstance(w.get("batch") or 64, int) or (w.get("batch") or 64) < 1:
            raise EmbedderError(f"{p}: batch of {w['name']} is not a whole number from 1 on")
    return d


def _entry(w: Json) -> Embedder:
    """An entry as it stands in the file, which a person may have written, with what it leaves out."""
    e = Embedder(name=w["name"], url=w["url"].rstrip("/"), api=str(w.get("api") or "ollama"), model=str(w.get("model") or ""),
                 batch=w.get("batch") or 64, note=str(w.get("note") or ""))
    if isinstance(w.get("parity"), dict):
        e["parity"] = w["parity"]
    if isinstance(w.get("texts_per_s"), (int, float)):
        e["texts_per_s"] = w["texts_per_s"]
    if isinstance(w.get("last_used"), str):
        e["last_used"] = w["last_used"]
    return e


def embedders() -> list[Embedder]:
    """The list in its order. EmbedderError when the file cannot be read."""
    return [_entry(w) for w in _read()["embed"]]


def _change(change: Callable[[list[Json]], list[Json]]) -> None:
    """Put a new list, made from the one there now, into the file. One writer at a time from the read to the rename, so that
    two commands at once lose nothing."""
    p = path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with _lock, open(p + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = _read()
        d["embed"] = change(d["embed"])
        rfs.write_json(p, d, mode=0o600, indent=1)


def _measured(e: Embedder, **fields: object) -> None:
    """Write what was measured beside its entry, unless that one has another address or model by now."""
    def change(ws: list[Json]) -> list[Json]:
        same = [(x := _entry(w))["name"] == e["name"] and (x["url"], x["model"]) == (e["url"], e["model"]) for w in ws]
        return [{**w, **fields} if s else w for w, s in zip(ws, same)]
    _change(change)


# ---- asking ---------------------------------------------------------------------------------------------------

def _cut(s: socket.socket, late: threading.Event) -> None:
    """The time is up: whoever reads from this connection gets an error."""
    late.set()
    try:
        s.shutdown(socket.SHUT_RDWR)
    except (OSError, ValueError):   # it is over already
        pass


def _post(e: Embedder, texts: list[str], timeout: float) -> object:
    """One POST /api/embed, and the JSON that came back. The connection is looked at before anything is sent on it: a name
    may lead somewhere else than when it was registered."""
    url, _ = address(e["url"])
    u = urllib.parse.urlsplit(url)
    kind, port = (http.client.HTTPSConnection, 443) if u.scheme == "https" else (http.client.HTTPConnection, 80)
    c = kind(u.hostname or "", u.port or port, timeout=CONNECT_S)
    late = threading.Event()
    clock: threading.Timer | None = None
    try:
        c.connect()
        peer = str(c.sock.getpeername()[0])
        if _place(peer) is None:
            raise EmbedderError(f"{e['name']} is refused: {url} leads to {peer}, which is neither this machine nor the tailnet")
        c.sock.settimeout(timeout)   # for one wait; the clock is for the whole answer, which may come in drops
        clock = threading.Timer(timeout, _cut, (c.sock, late))
        clock.daemon = True
        clock.start()
        body = {"input": texts} | ({"model": e["model"]} if e["model"] else {})
        c.request("POST", f"{u.path}/api/embed", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = c.getresponse()
        raw = r.read()
    except (OSError, http.client.HTTPException, ValueError) as ex:   # ValueError: a .ts.net name that can be none, a TLS socket that was cut
        said = f"not done after {timeout:g} s" if late.is_set() else _why(ex)
        raise EmbedderError(f"{e['name']} does not answer at {url} ({said})") from None
    finally:
        if clock:
            clock.cancel()
        c.close()
    if 300 <= r.status < 400:
        raise EmbedderError(f"{e['name']} sends the request on to {str(r.getheader('Location'))[:200]}, and relic5 does not follow")
    if r.status != 200:
        raise EmbedderError(f"{e['name']} answered {r.status}: {' '.join(raw.decode('utf-8', 'replace').split())[:200]}")
    try:
        got: object = json.loads(raw)
    except ValueError:
        raise EmbedderError(f"{e['name']} answered something that is not JSON at {url}") from None
    return got


def _vectors(e: Embedder, texts: list[str], model: str, timeout: float) -> list[list[float]]:
    """Unit vectors of texts, sent as they are, a batch at a time; EmbedderError unless each text has one of the right length."""
    if e["api"] != "ollama":
        raise EmbedderError(f"{e['name']} has the api {e['api']!r}, and only ollama (POST /api/embed) is supported")
    if (dim := DIMS.get(model)) is None:
        raise EmbedderError(f"no embedder can work for {model}, only for {', '.join(DIMS)}")
    out: list[list[float]] = []
    for i in range(0, len(texts), e["batch"]):
        part = texts[i:i + e["batch"]]
        d = _post(e, part, timeout)
        got = d.get("embeddings") if isinstance(d, dict) else None
        if not isinstance(got, list) or len(got) != len(part):
            raise EmbedderError(f"{e['name']} gave {len(got) if isinstance(got, list) else 'no'} vectors for {len(part)} texts")
        for v in got:
            if not isinstance(v, list) or len(v) != dim:
                found = len(v) if isinstance(v, list) else "no"
                raise EmbedderError(f"{e['name']} gave a vector of {found} numbers, and those of {model} have {dim}")
            try:
                size = math.sqrt(math.sumprod(v, v))
            except (TypeError, ValueError, OverflowError):
                size = math.nan
            if not (0 < size < math.inf):   # NaN too
                raise EmbedderError(f"{e['name']} gave a vector that is all zero or holds something that is not a number")
            out.append([x / size for x in v])
    return out


def ask(e: Embedder, model: str = MODEL, text: str = "relic5") -> None:
    """Does it answer now? One word that is nobody's is embedded, for a service can be up without its model. EmbedderError
    says why not."""
    _vectors(e, [PROMPT["document"] + text], model, ASK_S)


def encode(embedder: Embedder, texts: list[str], model: str = MODEL, timeout: float | None = None) -> list[list[float]]:
    """Unit vectors of stored texts (they get the model's document prompt here), one for each text, in their order.
    Anything else is an EmbedderError whose message can be shown to a person; then no vector of this call is given. It
    waits up to `timeout`, else WORK_S, for each batch of the embedder's `batch` texts. Notes when it was used and how fast it was."""
    if not texts:
        return []
    t = time.monotonic()
    out = _vectors(embedder, [PROMPT["document"] + x for x in texts], model, timeout or WORK_S)
    fields: Json = {"last_used": utc()}
    if len(texts) >= 8:   # fewer say nothing about its speed (embed-router.py)
        fields["texts_per_s"] = _rate(len(texts), t)
    try:
        _measured(embedder, **fields)
    except (OSError, EmbedderError):   # the vectors are there: a note that cannot be written does not cost them
        pass
    return out


def _rate(n: int, since: float) -> float:
    return round(n / max(time.monotonic() - since, 1e-6), 1)


# ---- parity ---------------------------------------------------------------------------------------------------

def _stored(root: str, model: str) -> list[Json]:
    """Up to COMPARE texts and their stored vectors; [] only when the store has no vectors of this model yet."""
    import duckdb
    from . import hubmem, local, vec
    root = rfs.root_of(os.path.expanduser(root))
    if not local.has_store(root):   # not "no vectors yet": with a wrong --root any embedder would be taken
        raise EmbedderError(f"there is no store at {root} to compare with: this runs on the hub, with --root when its store is elsewhere")
    if not vec.shards(root, model):
        return []
    # beside a running hub: the memory limit of an index, and a folder for what does not fit
    with tempfile.TemporaryDirectory(prefix="relic5-embedders-") as tmp:
        try:
            with rfs.duck(duckdb.connect(config={"memory_limit": hubmem.for_index(), "temp_directory": tmp}), root) as con:
                rows = vec.probe_rows(root, con, model, COMPARE)
                rows = rows if len(rows) >= COMPARE // 2 else vec.probe_rows(root, con, model, COMPARE, few=True)
                rows = rows or vec.probe_rows(root, con, model, COMPARE, few=True, chars=1)   # a new hub: short ones only
        except duckdb.Error as ex:   # a broken shard, no memory, a limit that is none
            raise EmbedderError(f"the store at {root} cannot be read to compare with it ({' '.join(str(ex).split())[:300]})") from None
    if not rows:
        raise EmbedderError(f"the store has vectors, but no text was found that has one: nothing to compare with")
    return rows


def compare(e: Embedder, root: str, model: str = MODEL) -> tuple[Parity, float | None]:
    """Embed texts whose vectors the store has. -> (the comparison, passed or not: see problem; texts/s).
    EmbedderError when it does not answer or there is no store."""
    ask(e, model)   # before the store is read, which takes seconds
    rows = _stored(root, model)
    p = Parity(url=e["url"], model=e["model"], vectors=model, n=len(rows), p05=None, at=utc())
    if not rows:
        return p, None
    t = time.monotonic()
    mine = _vectors(e, [PROMPT["document"] + r["text"] for r in rows], model, WORK_S)
    rate = _rate(len(rows), t)
    try:
        cos = sorted(math.sumprod(a, r["vector"]) for a, r in zip(mine, rows, strict=True))
    except ValueError:
        raise EmbedderError(f"the store's own vectors of {model} do not have {DIMS[model]} numbers: nothing to compare with") from None
    p["p05"] = round(cos[len(cos) // 20], 4)
    return p, rate


def problem(e: Embedder, model: str = MODEL, root: str | None = None) -> str | None:
    """Why its vectors may not go into the store, or None when the last comparison was good. An embedder that was taken
    while the store had no vectors is good as long as `root` has none: there is nothing to compare with."""
    p = e.get("parity")
    if not p:
        return f"was never compared with the store's vectors (relic5 embedders check {e['name']})"
    if (p.get("url"), p.get("model"), p.get("vectors")) != (e["url"], e["model"], model):
        return f"has another address or model than when it was compared (relic5 embedders check {e['name']})"
    if p.get("n") == 0:
        from . import vec
        return None if root is None or not vec.shards(rfs.root_of(os.path.expanduser(root)), model) else \
            f"was taken when the store had no vectors, and never compared since (relic5 embedders check {e['name']})"
    p05 = p.get("p05")
    if not isinstance(p05, (int, float)) or not p05 > MIN_COS:
        return f"makes other vectors than the store's: the 5th percentile of the cosine is {p05}, and it has to be above {MIN_COS}"
    return None


def pick(root: str, model: str = MODEL, older: float | None = None) -> tuple[Embedder | None, str]:
    """The first embedder for the store at root, in the order of the list, whose last comparison was good and that answers
    now: (embedder, why) or (None, why). `why` is for a person and names each one that was passed over, with its reason; "" when none was.
    With `older` the one that is about to be taken is compared anew when its last comparison is that many seconds old, or
    was made when the store had no vectors. Never raises for an embedder that is off or a file that is broken. A dead one costs up to CONNECT_S, a silent one ASK_S."""
    try:
        es = embedders()
    except EmbedderError as ex:
        return None, str(ex)
    if not es:
        return None, "no embedder is registered (relic5 embedders add)"
    passed: list[str] = []
    for e in es:
        p = e.get("parity")
        try:
            if older is not None and p and (not p.get("n") or str(p.get("at")) <= utc(time.time() - older)):
                return check(e, root), "; ".join(passed)
            if bad := problem(e, model, root):
                passed.append(f"{e['name']} {bad}")
                continue
            ask(e, model)
            return e, "; ".join(passed)
        except EmbedderError as ex:
            passed.append(str(ex))
    return None, "; ".join(passed)


# ---- the commands ---------------------------------------------------------------------------------------------

def add(name: str, url: str, model: str, root: str, batch: int = 64, note: str = "") -> Embedder:
    """Compare it, then put it at the end of the list, or in the place of the one with this name. ParityRefused or
    EmbedderError, and the list stays as it was."""
    if not NAME.fullmatch(name):
        raise EmbedderError(f"bad name {name!r}: only a-z, 0-9 and -")
    if batch < 1:
        raise EmbedderError("--batch is a whole number from 1 on")
    e = Embedder(name=name, url=address(url)[0], api="ollama", model=model, batch=batch, note=note)
    _read()   # a broken file is said now, not after the work
    e["parity"], rate = compare(e, root)
    if rate is not None:
        e["texts_per_s"] = rate
    if bad := problem(e):
        raise ParityRefused(f"{name} is refused: it {bad}")

    def change(ws: list[Json]) -> list[Json]:
        at = next((i for i, w in enumerate(ws) if w["name"] == name), len(ws))
        return [*ws[:at], dict(e), *(w for w in ws[at:] if w["name"] != name)]
    _change(change)
    return e


def check(e: Embedder, root: str) -> Embedder:
    """Compare it again and write down what came out, good or not; -> the entry with it. ParityRefused when its vectors
    differ: pick() passes it over from then on. EmbedderError when it does not answer: its last comparison stays."""
    p, rate = compare(e, root)
    now = e.copy()
    now["parity"] = p
    if rate is not None:
        now["texts_per_s"] = rate
    _measured(e, parity=p, **({"texts_per_s": rate} if rate is not None else {}))
    if bad := problem(now):
        raise ParityRefused(f"{e['name']} {bad}")
    return now


def remove(name: str) -> None:
    def change(ws: list[Json]) -> list[Json]:
        left = [w for w in ws if w["name"] != name]
        if len(left) == len(ws):
            raise EmbedderError(f"no embedder {name}; there is {', '.join(w['name'] for w in ws) or 'none'}")
        return left
    _change(change)


def _parity_text(e: Embedder) -> str:
    if bad := problem(e):
        return "NOT OK: " + bad
    p = e["parity"]
    return f"p05 {p['p05']} of {p['n']} texts, {p['at']}" if p["n"] else f"not compared: the store had no vectors yet, {p['at']}"


def _ls(as_json: bool) -> int:
    rows: list[Json] = []
    for e in embedders():
        try:
            ask(e)
            down = None
        except EmbedderError as ex:
            down = str(ex)
        rows.append({**e, "up": down is None, "down": down, "problem": problem(e)})
        if not as_json:
            print(f"{e['name']:<12} {e['url']:<32} {'down' if down else 'up':<4}  {e.get('texts_per_s') or '-':>7} texts/s  "
                  f"last used {e.get('last_used') or 'never':<20}  {_parity_text(e)}" + (f"\n{'':<12} {down}" if down else ""))
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif not rows:
        print(f"no embedders ({path()}): relic5 embedders add <name> <url> --model M")
    return 0


def _check(names: list[str], root: str) -> int:
    es = [e for e in embedders() if not names or e["name"] == names[0]]
    if names and not es:
        raise EmbedderError(f"no embedder {names[0]} (relic5 embedders ls)")
    if not es:
        print(f"no embedders ({path()})")
    rc = 0
    for e in es:
        try:
            now = check(e, root)
            print(f"{e['name']}: OK, {_parity_text(now)}, {now.get('texts_per_s') or '-'} texts/s")
        except EmbedderError as ex:
            print(f"relic5 embedders: {ex}", file=sys.stderr)
            rc = max(rc, 3 if isinstance(ex, ParityRefused) else 1)
    return rc


def main(args: list[str], as_json: bool = False) -> int:
    """-> the exit code, as everywhere: 1 an error, 2 usage, 3 parity refused."""
    from . import local
    from .cli import EXIT_ERROR, EXIT_USAGE, USAGE, _opt
    own = _opt(args, "--root")
    model, batch, note = _opt(args, "--model"), _opt(args, "--batch"), _opt(args, "--note")
    sub, rest = (args[0], args[1:]) if args else ("", [])
    adding = sub == "add" and len(rest) == 2 and bool(model) and (batch or "64").isdecimal()
    if any(a.startswith("-") for a in rest) or not (adding or model is batch is note is None and (
            (sub == "ls" and not rest) or (sub == "check" and len(rest) < 2) or (sub == "rm" and len(rest) == 1))):
        print(f"usage: {USAGE['embedders']}", file=sys.stderr)
        return EXIT_USAGE
    if own is None and local.hub_elsewhere():   # a list on another machine would be read by nobody
        print("relic5 embedders: this is a list of the hub, and the hub is not this machine, or in another account of it: run it there", file=sys.stderr)
        return EXIT_USAGE
    root = own or local.root()
    try:
        if sub == "ls":
            return _ls(as_json)
        if sub == "check":
            return _check(rest, root)
        if sub == "rm":
            remove(rest[0])
            print(f"removed {rest[0]}")
            return 0
        url, place = address(rest[1])
        print(f"The texts of messages will be sent to {url} ({place}), some of them now, to compare its vectors.", file=sys.stderr, flush=True)
        e = add(rest[0], url, model or "", root, int(batch or 64), note or "")
        print(json.dumps(e, ensure_ascii=False, indent=1) if as_json else f"added {e['name']}: {_parity_text(e)}")
        return 0
    except (EmbedderError, OSError) as ex:
        print(f"relic5 embedders: {ex}", file=sys.stderr)
        return 3 if isinstance(ex, ParityRefused) else EXIT_ERROR
