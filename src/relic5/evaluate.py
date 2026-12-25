"""evaluate.py: `relic5 eval tests/eval/semantic.json [--semantic] [--url URL]`: recall@10 of a query file against the
hub, over HTTP like any client. A query passes when any session it wants is among the top-10 hits' sessions."""
import json, os, sys, urllib.parse, urllib.request
from typing import TypedDict

from .types_ import Json
from . import store as rfs


class Row(TypedDict):
    q: str
    rank: int | None


def ask(url: str, body: Json | None = None) -> Json:
    """The hub's answer, asked with this machine's token for that hub (client.py): one with closed doors wants it (#465).
    The token is left out when an answer sends us on to another address."""
    from . import client
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers={"X-Relic5-Client": "eval"}
                                 | ({"Content-Type": "application/json"} if body is not None else {}))
    if tok := client.token_for(url):
        req.add_unredirected_header("Authorization", "Bearer " + tok)
    with urllib.request.urlopen(req, timeout=120) as r:
        res: Json = json.load(r)
    return res


def _post(url: str, q: str, vector: list[float], limit: int, hybrid: bool = False) -> list[Json]:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "relic_search", "arguments": {
        "query": q, "semantic": True, "vector": vector, "limit": limit, **({"hybrid": True} if hybrid else {})}}}
    res = ask(f"{url}/mcp", body)["result"]
    if res.get("isError"):
        raise SystemExit(res["content"][0]["text"])
    hits: list[Json] = json.loads(res["content"][0]["text"])["hits"]
    return hits


def run(path: str, semantic: bool = False, url: str | None = None, limit: int = 10, model: str = "unsloth--embeddinggemma-300m@806f5f90",
        hybrid: bool = False) -> Json:
    spec = rfs.read_json(path)
    from . import client
    url = (url or client.need()).rstrip("/")
    ok = 0
    rows: list[Row] = []
    vecs: dict[str, list[float]] = {}
    if semantic:
        from .encode import encode
        vecs = dict(zip([i["q"] for i in spec["queries"]], encode([i["q"] for i in spec["queries"]], model)))
    for item in spec["queries"]:
        if semantic:
            hits = _post(url, item["q"], vecs[item["q"]], limit, hybrid)
        else:
            p = {"q": item["q"], "limit": limit, "horizon": "archive"}
            hits = ask(f"{url}/api/search?{urllib.parse.urlencode(p)}")["hits"]
        got = [h["session_uuid"] for h in hits]
        want = {spec["sessions"][w] for w in item["want"]}
        rank = next((i + 1 for i, s in enumerate(got) if s in want), None)
        ok += rank is not None
        rows.append({"q": item["q"], "rank": rank})
    mrr = sum(1 / x["rank"] for x in rows if x["rank"]) / len(rows)
    return {"recall@10": round(ok / len(spec["queries"]), 3), "mrr": round(mrr, 3), "passed": ok, "queries": len(spec["queries"]),
            "mode": ("hybrid" if hybrid else "semantic") if semantic else "keyword", "rows": rows}


def main(args: list[str]) -> Json:
    sem, hyb = "--semantic" in args or "--hybrid" in args, "--hybrid" in args
    args = [a for a in args if a not in ("--semantic", "--hybrid")]
    r = run(args[0] if args else "tests/eval/semantic.json", semantic=sem, hybrid=hyb)
    for x in r["rows"]:
        print(f"  {'rank ' + str(x['rank']) if x['rank'] else 'miss':<8} {x['q']}")
    print(f"{r['mode']} recall@10 = {r['recall@10']} ({r['passed']}/{r['queries']}) · MRR {r['mrr']}")
    # every run is kept: the measurement over time (Nat: "keep measurement precision and recall")
    import time
    os.makedirs("tests/eval/runs", exist_ok=True)
    with open("tests/eval/runs/results.jsonl", "a") as f:
        f.write(json.dumps({"at": time.strftime("%FT%T%z"), "file": args[0] if args else "tests/eval/semantic.json",
                            **{k: r[k] for k in ("mode", "recall@10", "mrr", "passed", "queries")}, "rows": r["rows"]}, ensure_ascii=False) + "\n")
    return r
