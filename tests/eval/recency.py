"""Recency boost on a synthetic corpus (#354). No hub and no transcripts: a temp index of generated messages.
  HOME=$(mktemp -d) uv run python tests/eval/recency.py [seed]
Two question shapes, 120 queries each, scored like evaluate.py (recall@10, MRR) at several weights:
  known-item   the wanted message is one of 6 that share the query's words, spread over 12 months: age is no clue
  latest       the wanted one is the newest of the 6 (what was I working on lately): age is the clue
A good default must not lose on known-item and may win on latest. One JSON line per run goes to tests/eval/runs/recency.jsonl."""
import json, os, random, sys, tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["RELIC5_NOW"] = "2026-12-22T00:00:00Z"
os.environ.setdefault("RELIC5_SWR", "0")
import duckdb
from conftest import COLS, row, write_parquet
from relic5 import fts
from relic5.parts import Parts
from relic5.query import Relic5

WORDS = "deploy hub vector index search session rebuild merge bundle cursor schema token window fold marks".split()
FILLER = "and then we looked at the log again before the lunch break about it".split()


def corpus(seed: int):
    rng = random.Random(seed)
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    rows, items = [], []
    for g in range(120):
        key = [f"{rng.choice(WORDS)}{g}x", f"{rng.choice(WORDS)}{g}y"]   # the query: two words only this group has
        ages = sorted(rng.sample(range(1, 330), 6))
        for j, age in enumerate(ages):
            text = " ".join(rng.sample(FILLER, rng.randint(2, 9)) + key + rng.sample(FILLER, rng.randint(2, 9)))
            ts = (now - timedelta(days=age)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            rows.append(row(text, ts, sid=f"g{g}-m{j}"))
        items.append({"q": " ".join(key), "sids": [f"g{g}-m{j}" for j in range(6)], "newest": f"g{g}-m0", "random": f"g{g}-m{rng.randrange(6)}"})
    return rows, items


def main(seed: int = 7):
    root = tempfile.mkdtemp(prefix="recency-eval-")
    rows, items = corpus(seed)
    for m in sorted({r["month"] for r in rows}):
        write_parquet(f"{root}/parts/m5/text/{m}.parquet", COLS, [r for r in rows if r["month"] == m])
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    relic = Relic5(root, duckdb.connect())
    out = {"seed": seed, "queries": len(items), "weights": {}}
    for w in (0, 0.1, 0.3, 1, 3):
        res = {}
        for shape in ("random", "newest"):
            ranks = []
            for it in items:
                got = [h["session_uuid"] for h in relic.search(it["q"], horizon="archive", limit=10, recency=w)["hits"]]
                ranks.append(got.index(it[shape]) + 1 if it[shape] in got else None)
            res["known-item" if shape == "random" else "latest"] = {
                "recall@10": round(sum(r is not None for r in ranks) / len(ranks), 3),
                "mrr": round(sum(1 / r for r in ranks if r) / len(ranks), 3), "top1": round(sum(r == 1 for r in ranks) / len(ranks), 3)}
        out["weights"][str(w)] = res
        print(f"recency {w:<4} known-item {res['known-item']}  latest {res['latest']}")
    os.makedirs(os.path.join(os.path.dirname(__file__), "runs"), exist_ok=True)
    with open(os.path.join(os.path.dirname(__file__), "runs", "recency.jsonl"), "a") as f:
        f.write(json.dumps(out) + "\n")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
