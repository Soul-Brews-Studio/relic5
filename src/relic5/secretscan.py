"""secretscan.py: is anything key-shaped in the parts a push is about to send? (issue #356)

`bin/relic5-push` copies transcript parts (text, thinking, tools, vault) to the hub as they are. Config files get a
refusal for key-shaped content (config.py); transcripts did not. This reads each part's `text` column with the same
`config.key_shaped` check and reports, per part, how many rows are flagged and by which rule. It never prints or
returns a matched value: only the file, the row count and the rule name.

Default behaviour is conservative and non-blocking: `warn` reports and counts, the push still goes (transcripts are
full of false alarms in `tools`: hashes, base64 blobs). `RELIC5_PUSH_SECRETS=refuse` makes the push stop, before
anything is sent, when one row is flagged (or when this check cannot run). `off` skips it.

Results are cached by size + mtime in `<src>/.secrets-cache.json`, so a sealed month is read once. The open month is a new
file after every import (#522), and a row in it can be another one under the same msgkey: relic-extract cuts the whole month
again, with another copy's session and path, or cleaned in another way. So nothing is taken from where a row stands or what it
is called. Its text is read every time, and only the rules, which take nine tenths of the time, are left out for a text that passed
them before: `<src>/.secrets-clean/<stream>-<month>.parquet` has a mark of each, a hash of the rules and the whole text. A mark says
nothing about any other text or under any other rules, so one that is old, lost or damaged can only make this slower. A
flagged text gets none: it is tested, and counted, every time.

  python3 -m relic5.secretscan <src> [streams...]   -> exit 0 clean, 1 flagged, 2 cannot run; JSON on stdout
"""
import contextlib, hashlib, inspect, json, os, sys
from collections import Counter
from typing import Any

from . import config
from .config import key_shaped

MODES = ("warn", "refuse", "off")
MARK = 16              # bytes of a mark: two texts with the same one do not happen


# A superset of config.KEY_SHAPED and its high-entropy run, in RE2 syntax (no lookaheads): a row it does not match
# cannot be key-shaped. tests/test_secretscan.py checks it against every rule's examples; a new rule needs a branch here.
PREFILTER = "|".join([
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----",
    r"(?i:PrivateKey|PresharedKey)\s*=",
    r"gh[pousr]_|github_pat_",
    r"sk-",
    r"xox[abprs]-",
    r"(?:AKIA|ASIA)[0-9A-Z]{16}",
    r"AIza",
    r"eyJ",
    r"r5[a-z]_",
    r"(?i:bearer)\s",
    r"(?i:api[_-]?key|secret|token|password|passwd|client[_-]?secret|access[_-]?key)",
    r"[A-Za-z0-9+/]{24,}",
])


def _rule(why: str) -> str:
    return why.rsplit(" line ", 1)[0]


def _marks(path: str) -> "set[bytes]":
    """The marks of an earlier scan. Whatever else is in the file matches no text."""
    try:
        with open(path, "rb") as f:
            b = f.read()
    except OSError:
        return set()
    return {b[i:i + MARK] for i in range(0, len(b), MARK)}


def _put(path: str, data: bytes) -> None:
    """Whole or not at all, and for this account only. A read-only source still gets its answer, just not the cache."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def scan_file(path: str, marks: str = "") -> "dict[str, Any] | None":
    """{rows, flagged, rules:{name: n}} for one parquet part; None when pyarrow is missing. `marks`: the file with the marks of
    the texts that passed before; it is written anew, with those of this part and no others. Without it every text is tested."""
    try:
        import pyarrow.parquet as pq
    except ImportError:
        return None
    rules: "Counter[str]" = Counter()
    rows = flagged = 0
    pf = pq.ParquetFile(path)
    if "text" not in pf.schema_arrow.names:
        return {"rows": pf.metadata.num_rows, "flagged": 0, "rules": {}}
    import pyarrow.compute as pc
    under, before, clean = _rules_hash().encode(), _marks(marks) if marks else set(), set()
    for batch in pf.iter_batches(columns=["text"], batch_size=8192):
        col = batch.column(0)
        rows += len(col)
        # RE2 in C++ over the whole batch first; only rows that could match go through key_shaped in Python (#356 review).
        hit = pc.fill_null(pc.match_substring_regex(col, PREFILTER), False)
        for t in col.filter(hit).to_pylist():
            mark = hashlib.blake2b(t.encode(), digest_size=MARK, key=under).digest() if marks else b""
            if mark and (mark in before or mark in clean):
                clean.add(mark)
                continue
            why = key_shaped(t) if t else None
            if why:
                flagged += 1
                rules[_rule(why)] += 1
            elif mark:
                clean.add(mark)
    if marks:
        _put(marks, b"".join(clean))      # only now: a part that could not be read to its end leaves the old ones
    return {"rows": rows, "flagged": flagged, "rules": dict(rules)}


def parts(src: str, streams: "list[str]") -> "list[str]":
    """The parquet files push would send: a stream's *.parquet, no dot names (push excludes '.*')."""
    out = []
    for s in streams:
        d = os.path.join(src, s)
        if os.path.isdir(d):
            out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".parquet") and not f.startswith(".")]
    return out


def _rules_hash() -> str:
    """All that decides whether a text is flagged: a new or edited rule must re-read parts cached clean under the old ones, and so
    must another way to judge a run of characters. Where nobody can read the source, no two runs have the same rules."""
    try:
        how = [inspect.getsource(f) for f in (key_shaped, config._entropy)]
    except (OSError, TypeError):
        how = [os.urandom(16).hex()]
    return hashlib.sha256(repr([[(n, rx.pattern, rx.flags) for n, rx in config.KEY_SHAPED], config._RUN.pattern, PREFILTER, how]).encode()).hexdigest()[:32]


def _fits(c: Any, st: os.stat_result) -> bool:
    """Is this what an earlier scan said of this very file?"""
    return (isinstance(c, list) and len(c) == 3 and c[:2] == [st.st_size, st.st_mtime_ns] and isinstance(c[2], dict)
            and all(isinstance(c[2].get(k), int) for k in ("rows", "flagged"))
            and isinstance(c[2].get("rules"), dict) and all(isinstance(n, int) for n in c[2]["rules"].values()))


def scan(src: str, streams: "list[str]") -> dict[str, Any]:
    cache_p, clean = os.path.join(src, ".secrets-cache.json"), os.path.join(src, ".secrets-clean")
    try:
        with open(cache_p, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    rules = _rules_hash()
    if not isinstance(cache, dict) or cache.get("__rules__") != rules:
        cache = {"__rules__": rules}
    res: dict[str, Any] = {"ok": True, "parts": 0, "flagged_rows": 0, "flagged_parts": [], "rules": {}}
    seen = parts(src, streams)
    for k in [k for k in cache if k != "__rules__" and not os.path.exists(k)]:
        del cache[k]   # a part that no longer exists
    with contextlib.suppress(OSError):
        os.mkdir(clean, 0o700)
    for name in os.listdir(clean) if os.path.isdir(clean) else []:
        if not os.path.exists(os.path.join(src, *name.split("-", 1))):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(clean, name))
    for p in seen:
        st = os.stat(p)
        if not _fits(cache.get(p), st):
            r = scan_file(p, os.path.join(clean, os.path.relpath(p, src).replace(os.sep, "-", 1)))
            if r is None:
                return {"ok": False, "why": "pyarrow is not installed"}
            cache[p] = [st.st_size, st.st_mtime_ns, r]
        res["parts"] += 1
        r = cache[p][2]
        if r["flagged"]:
            res["flagged_rows"] += r["flagged"]
            res["flagged_parts"].append({"part": os.path.relpath(p, src), "rows": r["flagged"], "of": r["rows"], "rules": r["rules"]})
            for k, n in r["rules"].items():
                res["rules"][k] = res["rules"].get(k, 0) + n
    _put(cache_p, json.dumps(cache).encode())
    return res


def main(argv: "list[str]") -> int:
    if not argv:
        print("usage: python3 -m relic5.secretscan <src> [streams...]", file=sys.stderr)
        return 2
    src, streams = argv[0], argv[1:] or ["text", "thinking", "tools", "vault"]
    try:
        res = scan(src, streams)
    except Exception as e:   # unreadable part, bad parquet: the check could not run, say so
        res = {"ok": False, "why": f"{type(e).__name__}"}
    print(json.dumps(res))
    return 2 if not res["ok"] else (1 if res["flagged_rows"] else 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
