"""hindsight-source.py: runs on the hub (white), reads one relic5 source from ~/relic5/parts and prints Hindsight items
as JSON lines, newest first: {"document_id", "content", "timestamp", "context", "tags"}. embed/hindsight-import.py on m5
runs it over ssh and queues the items (Nat, 2026-10-26: "memory first then vault, git, thinking, then sessions").

  ~/relic5/app/.venv/bin/python - <source> [--parts ~/relic5/parts] < hindsight-source.py

  memory    every memory note (.md) under parts/<machine>/memory/, one item per file (MEMORY.md indexes skipped)
  vault     ψ vault notes (parts/*/vault/notes.parquet), one item per different text of a note, chunks joined in order
  git       our commits (the hub's index/_git: our orgs, our identities), per repo per day
  thinking  thinking blocks per session, in about 3,000-character blocks
  sessions  every session's user and assistant turns, de-duplicated across machines (msgkey, chunk), in ~3,000-character
            blocks, id "<session>#<n>" as `relic5 memory import <session>` writes them; newest sessions first
  readings  relic-extract's LLM insight per window (day, 3h, 1h, 15m), one per window, zai first; id "readings:<grain>:<start>"
            readings-day | readings-3h | readings-1h | readings-15m: one window size alone; readings-15m-2026-10: one month of it
"""
import json, os, re, sys, time
from datetime import datetime, timezone

PARTS = os.path.expanduser(sys.argv[sys.argv.index("--parts") + 1] if "--parts" in sys.argv else "~/relic5/parts")
BLOCK = 3000


def out(doc: str, content: str, ts: str | None, context: str, tags: list[str]) -> None:
    content = content.strip()
    if content:
        sys.stdout.write(json.dumps({"document_id": doc, "content": content, "timestamp": ts, "context": context, "tags": tags},
                                    ensure_ascii=False) + "\n")


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def memory() -> None:
    files = []
    for m in sorted(os.listdir(PARTS)):
        root = os.path.join(PARTS, m, "memory")
        for d, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".md") and f != "MEMORY.md":
                    p = os.path.join(d, f)
                    files.append((os.path.getmtime(p), m, p))
    for mt, m, p in sorted(files, reverse=True):
        rel = os.path.relpath(p, os.path.join(PARTS, m, "memory"))
        project = rel.split("/")[1] if rel.count("/") >= 2 else rel.split("/")[0]
        text = open(p, encoding="utf-8", errors="replace").read()
        kind = re.search(r"^\s*type:\s*(\w+)", text, re.M)
        out(f"memory:{m}/{rel}", text, iso(mt), f"memory note {os.path.basename(p)} · {project} · machine {m}",
            ["relic5", "source:memory", f"machine:{m}"] + ([f"kind:{kind.group(1)}"] if kind else []))


def duck():
    import duckdb
    return duckdb.connect()


def vault() -> None:
    """one item per different text of a note (#402). Every machine and every checkout has its own copy of a vault's note: the
    newest counts. Vaults of one kind have notes at the same path: the text of the first name keeps the id
    vault:<kind>:<path>, another text has the first name that holds it in its id. The copies are chosen by hash, so only the
    chosen texts are joined (joining all of them ran out of 1.4 GB)."""
    con = duck()
    con.execute(f"""CREATE TEMP VIEW notes AS SELECT * FROM read_parquet('{PARTS}/*/vault/notes.parquet', union_by_name = true, filename = true)
                    WHERE text IS NOT NULL""")
    # filename DESC: of two copies with the same ts, a machine's own folder goes before its -kept-import (skiplist.py)
    con.execute("""CREATE TEMP TABLE items AS
                   WITH copies AS (SELECT vault, cat, path, msgkey, filename, any_value(title) AS title, max(ts) AS ts,
                                          md5(string_agg(md5(text), '' ORDER BY chunk)) AS h FROM notes GROUP BY ALL),
                        newest AS (SELECT * FROM copies QUALIFY row_number() OVER
                                   (PARTITION BY vault, cat, path ORDER BY ts DESC NULLS LAST, filename DESC, msgkey) = 1)
                   SELECT *, row_number() OVER (PARTITION BY vault, path ORDER BY cat) = 1 AS first FROM newest
                   QUALIFY row_number() OVER (PARTITION BY vault, path, h ORDER BY cat) = 1""")
    # not "=", which would lose a note that has a null in one of these
    same = " AND ".join(f"n.{c} IS NOT DISTINCT FROM i.{c}" for c in ("vault", "cat", "path", "msgkey", "filename"))
    cur = con.execute(f"""SELECT i.vault, i.cat, i.path, i.title, i.ts, i.first, string_agg(n.text, '' ORDER BY n.chunk) AS text
                          FROM items i JOIN notes n ON {same} GROUP BY ALL ORDER BY i.ts DESC NULLS LAST""")
    while rows := cur.fetchmany(2000):
        for kind, name, path, title, ts, first, text in rows:
            where = kind if first else f"{kind}/{name}"
            out(f"vault:{where}:{path}", text, ts, f"ψ vault note {title or os.path.basename(path or '')} · {path} · vault {where}",
                ["relic5", "source:vault"])


def git() -> None:
    """our commits only: the hub's index/_git (relic5 gitlog.py keeps every commit of the orgs our identities wrote most of,
    and our own commits elsewhere; a name match let qemu, openai and others in, 2026-10-26). This month's are in a file of
    their own (#456); a hub from before that has one file with all"""
    con = duck()
    d = os.path.join(os.path.dirname(PARTS), "index", "_git")
    src = [p for f in ("commits.parquet", "open.parquet") if os.path.exists(p := os.path.join(d, f))]
    cur = con.execute(f"""SELECT repo, substr(ts_th, 1, 10) AS day, substr(ts_th, 12, 5) AS hm, hash, author, role, text
                          FROM read_parquet({src}, union_by_name = true) WHERE repo IS NOT NULL ORDER BY day DESC, repo, ts_th, hash""")
    key, lines = None, []

    def flush() -> None:
        if not lines:
            return
        repo, day = key
        for i in range(0, len(lines), 40):
            out(f"git:{repo}:{day}#{i // 40 + 1}", f"Commits in {repo} on {day}:\n" + "\n".join(lines[i:i + 40]),
                f"{day}T12:00:00+07:00", f"git history of {repo}", ["relic5", "source:git"])

    while rows := cur.fetchmany(5000):
        for repo, day, hm, h, author, role, text in rows:
            if (repo, day) != key:
                flush()
                key, lines = (repo, day), []
            who = author + (" (with Claude)" if role == "commit-claude" else " (with Codex)" if role == "commit-codex" else "")
            lines.append(f"{hm} {(h or '')[:8]} {who}: {' '.join((text or '').split())[:400]}")
    flush()


def thinking() -> None:
    con = duck()
    cur = con.execute(f"""SELECT sid, list(text ORDER BY ts, chunk) AS t, min(ts) AS first, max(ts) AS last
                          FROM read_parquet('{PARTS}/*/thinking/*.parquet', union_by_name = true)
                          WHERE sid IS NOT NULL AND text IS NOT NULL GROUP BY sid ORDER BY max(ts) DESC""")
    while rows := cur.fetchmany(500):
        for sid, texts, first, _ in rows:
            block, n = "", 0
            for t in dict.fromkeys(texts):   # copies from two machines once
                if block and len(block) + len(t) > BLOCK:
                    n += 1
                    out(f"thinking:{sid}#{n}", block, first, f"the assistant's thinking in session {sid}", ["relic5", "source:thinking"])
                    block = ""
                block += t.strip() + "\n\n"
            if block:
                n += 1
                out(f"thinking:{sid}#{n}", block, first, f"the assistant's thinking in session {sid}", ["relic5", "source:thinking"])


def sessions() -> None:
    con = duck()
    con.execute(f"""CREATE TEMP TABLE t AS
                    SELECT DISTINCT ON (msgkey, chunk) sid, ts, role, text FROM read_parquet('{PARTS}/*/text/*.parquet', union_by_name = true)
                    WHERE sid IS NOT NULL AND text IS NOT NULL AND role IN ('user', 'assistant')""")
    cur = con.execute("""SELECT t.sid, t.ts, t.role, t.text FROM t
                         JOIN (SELECT sid, max(ts) AS last FROM t GROUP BY sid) s USING (sid)
                         ORDER BY s.last DESC, t.sid, t.ts""")
    sid, block, first, n = None, "", None, 0

    def flush() -> None:
        nonlocal block, first, n
        if block:
            n += 1
            out(f"{sid}#{n}", block, first, f"relic5 session {sid}", ["relic5", "source:session"])
        block, first = "", None

    while rows := cur.fetchmany(5000):
        for s_, ts, role, text in rows:
            if s_ != sid:
                flush()
                sid, n = s_, 0
            line = f"[{(ts or '')[:16]}] {role}: {text.strip()}\n\n"
            if block and len(block) + len(line) > BLOCK:
                flush()
            first = first or ts
            block += line
    flush()


def readings(only: str | None = None, month: str | None = None) -> None:
    """relic-extract's readings (Nat, 2026-10-27: "import readings into hindsight"): an LLM's insight per time window
    (day, 3h, 1h, 15m) from <root>/readings/*.jsonl, which the hub already serves (src/relic5/readings.py parses the
    three scripts' unit strings and keeps the newest answer per window and model). One item per window, one model per
    window: zai glm-5.3 first (its deep pass for 15m), else gb300 qwen3:14b; the trial models are skipped (relic-extract,
    2026-10-27). The text is already an LLM summary, so it goes in embed-first: no second extraction."""
    sys.path.insert(0, os.path.join(os.path.dirname(PARTS), "app", "src"))
    from relic5 import readings as R
    rank = {("zai:glm-5.3", True): 0, ("zai:glm-5.3", False): 1, ("gb300:qwen3:14b", True): 2, ("gb300:qwen3:14b", False): 3}
    best: dict[tuple[str, str], dict] = {}
    for path in R.files(os.path.dirname(PARTS)):
        for r in R._load(path):
            k = (r["model"], r["deep"])
            if k not in rank:
                continue
            w = (r["grain"], r["start"])
            if w not in best or rank[k] < rank[(best[w]["model"], best[w]["deep"])]:
                best[w] = r
    label = {"day": "day", "3h": "3 hours", "1h": "1 hour", "15m": "15 minutes"}
    for (grain, start), r in sorted(best.items(), key=lambda kv: kv[0][1], reverse=True):
        if (only and grain != only) or (month and not start.startswith(month)):
            continue
        lines = [f"What happened, {label[grain]} from {start} to {r['end'][-5:]} (Bangkok time):"]
        for k in ("type", "focus", "work", "agents", "pattern", "distraction", "friction", "lesson", "en", "th"):
            v = r.get(k)
            if v in (None, "", [], {}):
                continue
            if isinstance(v, list):
                v = "; ".join(str(x) for x in v)
            elif isinstance(v, dict):
                v = json.dumps(v, ensure_ascii=False)
            lines.append(f"{k}: {v}")
        model = r["model"] + (" deep" if r["deep"] else "")
        out(f"readings:{grain}:{start.replace(' ', 'T')}", "\n".join(lines), start.replace(" ", "T") + ":00+07:00",
            f"relic-extract reading by {model} of the {label[grain]} window {start}", ["relic5", "source:readings", f"grain:{grain}"])


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"memory": memory, "vault": vault, "git": git, "thinking": thinking, "sessions": sessions, "readings": readings,
          # one window size alone (Nat, 2026-10-27: a bank per size consolidates four at a time)
          **{f"readings-{g}": (lambda g=g: readings(g)) for g in ("day", "3h", "1h", "15m")}}.get(src)
    if fn is None and (m := re.fullmatch(r"readings-(day|3h|1h|15m)-(\d{4}-\d{2})", src)):   # one size, one month
        fn = lambda: readings(m[1], m[2])
    if not fn:
        sys.exit("hindsight-source.py memory|vault|git|thinking|sessions|readings [--parts DIR]")
    t0 = time.time()
    fn()
    print(f"# {src} done in {time.time() - t0:.0f}s", file=sys.stderr)
