"""secretscan.py: is anything key-shaped in the parts a push is about to send? (issue #356)

`bin/relic5-push` copies transcript parts (text, thinking, tools, vault) to the hub as they are. Config files get a
refusal for key-shaped content (config.py); transcripts did not. This reads each part's `text` column with the same
`config.key_shaped` check and reports, per part, how many rows are flagged and by which rule. It never prints or
returns a matched value: only the file, the row count and the rule name.

Default behaviour is conservative and non-blocking: `warn` reports and counts, the push still goes (transcripts are
full of false alarms in `tools`: hashes, base64 blobs). `RELIC5_PUSH_SECRETS=refuse` makes the push stop, before
anything is sent, when one row is flagged (or when this check cannot run). `off` skips it.

Results are cached by size + mtime in `<src>/.secrets-cache.json`, so a sealed month is read once.

  python3 -m relic5.secretscan <src> [streams...]   -> exit 0 clean, 1 flagged, 2 cannot run; JSON on stdout
"""
import hashlib, json, os, sys
from collections import Counter
from typing import Any

from . import config
from .config import key_shaped

MODES = ("warn", "refuse", "off")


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


def scan_file(path: str) -> "dict[str, Any] | None":
    """{rows, flagged, rules:{name: n}} for one parquet part; None when pyarrow is missing."""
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
    for batch in pf.iter_batches(columns=["text"], batch_size=8192):
        col = batch.column(0)
        rows += len(col)
        # RE2 in C++ over the whole batch first; only rows that could match go through key_shaped in Python. The open
        # month is rewritten every cycle, so without this each push re-read all of it row by row (#356 review).
        hit = pc.fill_null(pc.match_substring_regex(col, PREFILTER), False)
        for t in col.filter(hit).to_pylist():
            why = key_shaped(t) if t else None
            if why:
                flagged += 1
                rules[_rule(why)] += 1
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
    """Names + patterns of the rules in force: a new or edited rule must re-read parts cached clean under the old ones."""
    return hashlib.sha256(repr([(n, rx.pattern) for n, rx in config.KEY_SHAPED]).encode()).hexdigest()[:16]


def scan(src: str, streams: "list[str]") -> dict[str, Any]:
    cache_p = os.path.join(src, ".secrets-cache.json")
    try:
        cache = json.load(open(cache_p))
    except (OSError, ValueError):
        cache = {}
    rules = _rules_hash()
    if not isinstance(cache, dict) or cache.get("__rules__") != rules:
        cache = {"__rules__": rules}
    res: dict[str, Any] = {"ok": True, "parts": 0, "flagged_rows": 0, "flagged_parts": [], "rules": {}}
    seen = parts(src, streams)
    for k in [k for k in cache if k != "__rules__" and not os.path.exists(k)]:
        del cache[k]   # a part that no longer exists
    for p in seen:
        st = os.stat(p)
        c = cache.get(p)
        if not c or c[0] != st.st_size or c[1] != int(st.st_mtime):
            r = scan_file(p)
            if r is None:
                return {"ok": False, "why": "pyarrow is not installed"}
            c = cache[p] = [st.st_size, int(st.st_mtime), r]
        res["parts"] += 1
        r = c[2]
        if r["flagged"]:
            res["flagged_rows"] += r["flagged"]
            res["flagged_parts"].append({"part": os.path.relpath(p, src), "rows": r["flagged"], "of": r["rows"], "rules": r["rules"]})
            for k, n in r["rules"].items():
                res["rules"][k] = res["rules"].get(k, 0) + n
    try:
        json.dump(cache, open(cache_p + ".tmp", "w"))
        os.replace(cache_p + ".tmp", cache_p)
    except OSError:
        pass   # a read-only source still gets its answer, just not the cache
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
