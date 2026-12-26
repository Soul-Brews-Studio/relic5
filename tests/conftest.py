import hashlib, os

import duckdb
import pytest

os.environ.setdefault("RELIC5_SWR", "0")   # tests read what they just wrote; swr's own test turns it on
# No warm-up threads in tests: make_app's warm-up asks /api/status and other routes 3 s after start, through the app,
# and perf.RING is shared by every app in the process. A thread left by an earlier test then lands in a later test's
# request counts (test_api::test_every_request_is_timed_and_written saw /api/status twice on CI, 2026-12-21).
os.environ.setdefault("RELIC5_WARM", "0")
import tempfile
# never the real ~/.config/relic5/hub-url or machine name: where the hub lives decides who answers a read (#386)
os.environ["RELIC5_MACHINE_FILE"] = os.path.join(tempfile.mkdtemp(), "machine")
os.environ["RELIC5_HUB_URL_FILE"] = os.path.join(tempfile.mkdtemp(), "hub-url")
os.environ["RELIC5_TOKEN_FILE"] = os.path.join(tempfile.mkdtemp(), "token")   # nor the tokens: a test sends none of ours
os.environ.pop("RELIC5_URL", None)
os.environ["RELIC5_HUB_SSH_FILE"] = os.path.join(tempfile.mkdtemp(), "hub-ssh")   # nor where its parts go: that decides it too (#500)
os.environ.pop("RELIC5_HUB_SSH", None)
os.environ["RELIC5_SEEN_JSON"] = os.path.join(tempfile.mkdtemp(), "seen.json")   # never the real ~/.config/relic5
os.environ["RELIC5_LINKS_JSON"] = os.path.join(tempfile.mkdtemp(), "links.json")   # nor the machines that registered there (#473)
os.environ["RELIC5_EMBEDDERS"] = os.path.join(tempfile.mkdtemp(), "embedders.json")   # nor whom the hub may ask for vectors (#444)
os.environ["RELIC5_HUB_CONFIG"] = os.path.join(tempfile.mkdtemp(), "hub.json")    # a status reads it (#405)
from relic5 import perf
# No thread that writes the request log every 30 s: each app starts one, they share one queue, and the one of an earlier test took lines
# that a later test had just made (test_signin, twice on CI on 2026-12-26)
perf.keep = lambda root: None

COLS = ["key", "msgkey", "chunk", "month", "sid", "ts", "ts_th", "engine", "role", "type", "kind", "name", "cat", "text"]


def write_parquet(path, cols, rows, types=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = duckdb.connect()
    types = types or {}
    con.execute("CREATE TABLE t(" + ", ".join(f"{c} {types.get(c, 'BIGINT' if c == 'chunk' else 'VARCHAR')}" for c in cols) + ")")
    con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(cols))})", [[r.get(c) for c in cols] for r in rows])
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")


def row(text, ts, sid="s1-aaaa", role="user", chunk=0, msgkey=None):
    mk = msgkey or hashlib.md5(f"{sid}{role}{ts}{text}".encode()).hexdigest()
    return {"key": hashlib.md5(text.encode()).hexdigest(), "msgkey": mk, "chunk": chunk, "month": ts[:7], "sid": sid,
            "ts": ts, "ts_th": ts, "engine": "claude", "role": role, "type": role, "cat": "neo", "text": text}


SHARED = row("hub shared by two machines", "2026-10-23T09:00:00.000Z")
META_COLS = ["base", "tier", "sid", "parent_sid", "engine", "proj", "cat", "first_ts", "last_ts", "n_rows", "months",
             "text_rows", "text_msgs", "user_text", "assistant_text", "thinking", "tool_calls", "tool_results", "tool_errors"]


def meta(sid, tier="main", parent=None, first="2026-10-23T09:00:00.000Z", last="2026-10-23T12:00:00.000Z", proj="-opt-Code-github-com-laris-co-neo-oracle"):
    return {"base": sid + ".jsonl", "tier": tier, "sid": sid, "parent_sid": parent, "engine": "claude", "proj": proj, "cat": "neo",
            "first_ts": first, "last_ts": last, "n_rows": 10, "months": ["2026-10"], **{k: 1 for k in META_COLS[11:]}}


def vec_table(folder, rows, name="vec_made_up_history"):
    """A vector table with the columns, their order and types as `relic5 index` makes one (vec.table_sql, fts.build), from dicts. What a row leaves out is NULL."""
    import lancedb
    import pyarrow as pa
    from relic5.schema import check
    text = lambda *names: [(c, pa.string()) for c in names]
    schema = pa.schema([*text("uid", "msgkey"), ("chunk", pa.int64()), *text("key", "month", "sid", "ts", "ts_th", "role", "engine", "cat", "text", "layer", "title"),
                        ("machines", pa.list_(pa.string())), ("vector", pa.list_(pa.float32(), len(rows[0]["vector"]))), ("chars", pa.int64())])
    assert check(name, schema) == []
    return lancedb.connect(str(folder)).create_table(name, pa.Table.from_pylist([{**r, "vector": [float(x) for x in r["vector"]]} for r in rows], schema=schema))


def made_up(n, seed=1, times=None, dim=16):
    """n rows for vec_table, with what makes a real table hard: NULLs, few different times and sessions, several roles, and
    equal scores: the vectors are small whole numbers, so every score is exact in float32."""
    import random
    rng, ids = random.Random(seed), random.Random(0)   # the same sessions whatever the seed: one may be in two tables
    sids = [f"{ids.getrandbits(32):08x}-{k:04d}" for k in range(60)] + ["None", "agent-é", "agent-ไทย", None, None]
    stamps = [f"2026-{rng.randint(8, 11):02d}-{rng.randint(1, 28):02d}T{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:00.000Z" for _ in range(times or n // 6)]
    out = []
    for i in range(n):
        text, chunk, ts = "ก x" * rng.randint(0, 90), rng.choice([0, 0, 0, 1, 2]), rng.choice(stamps) if rng.random() > 0.03 else None
        out.append({"uid": f"m{seed}-{i:05x}" + (f":{chunk}" if chunk else ""), "msgkey": f"m{seed}-{i:05x}", "chunk": chunk, "key": f"k{i}", "month": (ts or "undated")[:7],
                    "sid": rng.choice(sids), "ts": ts, "ts_th": ts, "role": rng.choice(["user", "user", "assistant", "note", None]), "engine": rng.choice(["claude", "codex", None]),
                    "cat": rng.choice(["neo", None]), "text": text, "layer": "prose", "machines": rng.sample(["box-a", "box-b", "box-c"], rng.randint(1, 3)),
                    "vector": [rng.randint(-2, 2) for _ in range(dim)], "chars": len(text)})
    return out


@pytest.fixture
def root(tmp_path):
    long_mk = "f" * 32
    write_parquet(str(tmp_path / "parts/m5/text/2026-10.parquet"), COLS, [
        SHARED,
        row("deploy the hub on white", "2026-10-23T10:00:00.000Z"),
        row("ทดสอบภาษาไทย ค้นหาได้ไหม", "2026-10-23T11:00:00.000Z", role="assistant"),
        row("first chunk of a long one", "2026-10-23T11:30:00.000Z", msgkey=long_mk),
        row("second chunk of a long one", "2026-10-23T11:30:00.000Z", msgkey=long_mk, chunk=1),
        row("100% done_now", "2026-10-22T09:00:00.000Z", sid="s2-bbbb"),
    ])
    write_parquet(str(tmp_path / "parts/m5/tools/2026-10.parquet"), COLS, [row("rg hub src/", "2026-10-23T10:00:01.000Z", role="tool")])
    write_parquet(str(tmp_path / "parts/mba/text/2026-09.parquet"), COLS, [row("hub from the mba", "2026-09-01T00:00:00.000Z", sid="s3-cccc")])
    write_parquet(str(tmp_path / "parts/mba/text/2026-10.parquet"), COLS, [SHARED])
    write_parquet(str(tmp_path / "parts/m5/meta/sessions.parquet"), META_COLS, [
        meta("s1-aaaa"), meta("s2-bbbb", last="2026-10-22T10:00:00.000Z", proj="-opt-Code-github-com-Soul-Brews-Studio-relic5"),
        meta("agent-1", tier="subagent", parent="s1-aaaa")], types={"n_rows": "BIGINT", "months": "VARCHAR[]",
                                                                    **{k: "BIGINT" for k in META_COLS[11:]}})
    return str(tmp_path)


@pytest.fixture
def relic(root):
    from relic5.query import Relic5
    return Relic5(root, duckdb.connect())
