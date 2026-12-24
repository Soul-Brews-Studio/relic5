import glob, json, math, os, random, shutil, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import duckdb
import numpy as np
import pytest

from conftest import made_up, vec_table
from relic5 import fts, vec
from relic5.parts import Parts
from relic5.query import Relic5, UsageError

M = vec.DEFAULT


def unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


@pytest.fixture
def withvec(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    monkeypatch.setattr(vec, "MIN_CHARS", 0)            # the fixture's texts are short
    con = duckdb.connect()
    keys = [k for (k,) in con.execute(f"SELECT DISTINCT key FROM read_parquet('{root}/parts/*/text/*.parquet') ORDER BY key").fetchall()]
    texts = dict(con.execute(f"SELECT key, any_value(text) FROM read_parquet('{root}/parts/*/text/*.parquet') GROUP BY key").fetchall())
    have = [k for k in keys if "white" in texts[k] or "ไทย" in texts[k] or "mba" in texts[k]]   # some keys get a vector
    d = os.path.join(root, "vectors", M)
    os.makedirs(d)
    rows = ", ".join(f"('{k}', {unit([1.0, 0.1, 0.0] if 'white' in texts[k] else [0.0, 1.0, 0.1])}::FLOAT[])" for k in have)
    con.execute(f"COPY (SELECT * FROM (VALUES {rows}) t(key, vector)) TO '{d}/seed-test.parquet' (FORMAT parquet)")
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None, lane="vectors")
    return root, keys, have


def test_missing_and_watermarks(withvec):
    root, keys, have = withvec
    con = duckdb.connect()
    m = vec.missing(root, con, M, limit=100)
    assert m["pending"] == len(keys) - len(have) and not {r["key"] for r in m["rows"]} & set(have)
    assert [r["ts"] for r in m["rows"]] == sorted((r["ts"] for r in m["rows"]), reverse=True)   # newest first
    first = m["rows"][0]["key"]
    assert all(r["key"].startswith(first[0]) for r in vec.missing(root, con, M, prefix=first[0])["rows"])
    w = vec.watermarks(root, con, M)
    assert w["mba"]["pending"] == 1 and w["m5"]["pending"] >= 1


def test_vector_tables_and_semantic_search(withvec):
    root, _, have = withvec
    assert {"vec_unsloth_embeddinggemma_300m_806f5f90_open"} <= set(fts.current(root))
    r = Relic5(root, duckdb.connect())
    res = r.search("anything", vector=unit([1.0, 0.0, 0.0]))
    assert res["semantic"] and res["hits"][0]["text_snippet"].count("white") and res["hits"][0]["score"] > 0.9
    assert res["horizons_tried"] == ["archive"]                                          # semantic does not widen
    th = r.search("x", vector=unit([0.0, 1.0, 0.0]))["hits"]
    assert any("ไทย" in h["text_snippet"] for h in th)
    with pytest.raises(UsageError):
        r.search("x", vector=[1.0, 0, 0], model="qwen")


def test_vector_tables_rebuild_when_shards_change(withvec):
    root, keys, have = withvec
    con = duckdb.connect()
    assert fts.build(root, con, log=lambda s: None) == [] and fts.build(root, con, log=lambda s: None, lane="vectors") == []
    left = [k for k in keys if k not in have][:1]
    con.execute(f"COPY (SELECT '{left[0]}' AS key, {unit([0.0, 0.0, 1.0])}::FLOAT[] AS vector) TO '{root}/vectors/{M}/m5-run2.parquet' (FORMAT parquet)")
    assert fts.build(root, con, log=lambda s: None) == []                               # the fast lane ignores vectors
    done = fts.build(root, con, log=lambda s: None, lane="vectors")
    assert done and all(n.startswith("vec_") for n in done)
    assert {"prose_open", "vec_unsloth_embeddinggemma_300m_806f5f90_open"} <= set(fts.current(root))   # both lanes published


def test_short_rows_are_skipped_per_query(withvec):
    root, _, _ = withvec
    r = Relic5(root, duckdb.connect())
    allrows = r.search("x", vector=unit([0.0, 1.0, 0.0]), min_chars=0)["hits"]
    longer = r.search("x", vector=unit([0.0, 1.0, 0.0]), min_chars=20)["hits"]
    assert any("mba" in h["text_snippet"] for h in allrows) and not any("mba" in h["text_snippet"] for h in longer)


def test_hybrid_fuses_both_lists(withvec):
    root, _, _ = withvec
    r = Relic5(root, duckdb.connect()).search("hub", vector=unit([1.0, 0.0, 0.0]), hybrid=True)
    assert r["hybrid"] and r["hits"] and "white" in r["hits"][0]["text_snippet"]   # in both lists: ranked first


def test_probe_rows_carry_stored_vectors(withvec):
    root, _, have = withvec
    rows = vec.probe_rows(root, duckdb.connect(), M, n=50)
    assert rows and all(r["key"] in have and len(r["vector"]) == 3 for r in rows)


def test_near_duplicates_collapse():
    """Issue #25: a templated prompt per worktree differs only in its paths; it is one hit that counts the others."""
    from relic5.search import collapse, near_key
    tpl = ('You are auditing ONE git worktree of the maw-js repo to decide if it is SAFE to remove during a full team teardown. '
           'Worktree path: "{}"  (branch hint: "{}"). NOTE: if "{}" does not exist, that worktree is already gone: report it '
           'as gone and stop. Otherwise list uncommitted files, unpushed commits and stashes, then give a verdict.')
    rows = [{"uid": "target", "text": "delete it, no backup, git can restore", "_score": 0.9}] + \
           [{"uid": f"t{i}", "text": tpl.format(p, b, p), "_score": 0.8 - i / 100}
            for i, (p, b) in enumerate([(f"/opt/Code/github.com/Soul-Brews-Studio/maw-js-{2400 + i}-x", ["detached", "alpha", f"fix/{2783 + i}-resolve-myname"][i % 3])
                                        for i in range(8)])] + \
           [{"uid": "other", "text": "The user sent a new message while you were working: ship the release", "_score": 0.5},
            {"uid": "other2", "text": "The user sent a new message while you were working: revert the bump", "_score": 0.4}]
    got = collapse(rows)
    assert [r["uid"] for r in got] == ["target", "t0", "other", "other2"]        # same opening, different words: kept
    assert got[1]["_dups"] == 7 and "_dups" not in got[0]
    assert near_key(rows[9]).startswith("ship the release") or "ship the release" in near_key(rows[9])


def test_semantic_reply_says_how_fresh_it_is(withvec):
    root, _, _ = withvec
    res = Relic5(root, duckdb.connect()).search("anything", vector=unit([1.0, 0.0, 0.0]))
    f = res["freshness"]
    assert f["index_built"] and f["vectors_at"] is None and f["vectors_pending"] is None   # no vectors.json: unknown, not 0
    assert res["collapsed"] == 0
    import json as _j
    _j.dump({"at": "2026-10-24T03:00:00+0700", "models": {M: {"m5": {"at": "x", "pending": 4}, "mba": {"at": "y", "pending": 1}}}},
            open(os.path.join(fts.search_dir(root), "vectors.json"), "w"))
    f = Relic5(root, duckdb.connect()).search("anything", vector=unit([1.0, 0.0, 0.0]))["freshness"]
    assert f["vectors_at"] == "2026-10-24T03:00:00+0700" and f["vectors_pending"] == 5


def test_fast_lane_recount_keeps_publish_time(withvec):
    """vectors.json was written by the vector lane only, so pending read 0 for hours while new messages landed
    (2026-10-24: 0 shown, 1,062 real). The fast lane recounts it and leaves "at" (last publish) alone."""
    import json as _j
    from conftest import COLS, row, write_parquet
    root, keys, have = withvec
    con = duckdb.connect()
    vec.write_marks(root, con, published=True)
    p = os.path.join(fts.search_dir(root), "vectors.json")
    first = _j.load(open(p))
    before = sum(v["pending"] for v in first["models"][M].values())
    assert before >= len(keys) - len(have) and first["at"] == first["counted_at"]   # per machine: a shared key counts twice
    write_parquet(os.path.join(root, "parts/m7/text/2026-10.parquet"), COLS,   # a new file: the fixture's stay as they are
                  [row("a fresh line that has no vector yet", "2026-10-23T13:59:00.000Z", sid="s9-new")])
    Parts(root).index(con, log=lambda s: None)
    vec.write_marks(root, con, published=False)
    after = _j.load(open(p))
    assert after["at"] == first["at"] and sum(v["pending"] for v in after["models"][M].values()) == before + 1
    f = Relic5(root, duckdb.connect()).search("anything", vector=unit([1.0, 0.0, 0.0]))["freshness"]
    assert f["pending_counted_at"] == after["counted_at"]


def test_an_open_month_shard_rebuilds_only_the_open_table(withvec):
    """Every shard rebuilt both tables: 50 s of history for 100 October chunks (2026-10-24)."""
    root, keys, have = withvec
    con = duckdb.connect()
    oct_keys = [k for (k,) in con.execute(f"SELECT DISTINCT key FROM read_parquet('{root}/parts/*/text/2026-10.parquet')").fetchall()
                if k not in have]
    assert oct_keys, "the fixture has an October key without a vector"
    d = os.path.join(root, "vectors", M)
    con.execute(f"COPY (SELECT '{oct_keys[0]}' AS key, {unit([0.0, 0.1, 1.0])}::FLOAT[] AS vector) TO '{d}/m5-ane-new.parquet' (FORMAT parquet)")
    done = fts.build(root, con, log=lambda s: None, lane="vectors")
    assert done == [f"vec_{vec.slug(M)}_open"]
    assert vec.shard_months(root, M, con, Parts(root))["m5-ane-new.parquet"] == ["2026-10"]
    assert fts.build(root, con, log=lambda s: None, lane="vectors") == []                   # nothing new: nothing rebuilt


def hub_with_vectors(root, n, dim, texts=None, shards=3):
    """A store with n text rows from two machines and their vectors in overlapping shards, and what the table must be:
    [(uid, key, machines, vector)] in its order. Every 11th text has no vector, every 7th row is on both machines."""
    rng, con, texts = random.Random(5), duckdb.connect(), texts or n // 3
    d = os.path.join(root, "vectors", M)
    os.makedirs(d)
    con.execute(f"""CREATE TABLE v AS SELECT 'k' || i AS key, [((i * 31 + j * 17) % 97)::FLOAT FOR j IN range({dim})]::FLOAT[] AS vector FROM range({texts}) t(i) WHERE i % 11 <> 0""")
    for s in range(shards):   # one key in five is in two of them
        con.execute(f"COPY (SELECT * FROM v WHERE hash(key) % {shards} = {s} OR hash(key) % {5 * shards} = {s}) TO '{d}/made-{s}.parquet' (FORMAT parquet)")
    want, by = [], {"box-a": [], "box-b": []}
    for i in range(n):
        k, chunk = rng.randrange(texts), rng.choice([0, 0, 0, 1])
        ts = f"2026-10-{rng.randint(1, 20):02d}T{rng.randint(0, 9):02d}:00:00.000Z"   # many rows of one hour: msgkey and chunk decide
        r = {"msgkey": f"m{rng.randrange(10**9):09d}-{i}", "chunk": chunk, "key": f"k{k}", "month": "2026-10", "sid": "s1", "ts": ts, "ts_th": ts, "role": "user",
             "engine": "claude", "cat": "neo", "text": f"text {k}"}
        on = ["box-a", "box-b"] if i % 7 == 0 else [rng.choice(["box-a", "box-b"])]
        for m in on:
            by[m].append(r)
        if k % 11:
            want.append((ts, r["msgkey"], chunk, r["key"], on, [float((k * 31 + j * 17) % 97) for j in range(dim)]))
    import pyarrow as pa
    import pyarrow.parquet as pq
    for m, rows in by.items():
        p = os.path.join(root, "parts", m, "text")
        os.makedirs(p)
        pq.write_table(pa.Table.from_pylist(rows), os.path.join(p, "2026-10.parquet"))
    Parts(root).index(con, log=lambda s: None)
    return [(mk + (f":{c}" if c else ""), k, on, v) for _, mk, c, k, on, v in sorted(want, key=lambda r: r[:3])]


@pytest.mark.parametrize("piece, span", [(1, 10**9), (7, 3000), (40, 1), (5000, 1), (5000, 10**9)])
def test_a_vector_table_in_pieces_is_the_whole_table_in_order(tmp_path, monkeypatch, piece, span):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    monkeypatch.setattr(vec, "PIECE", piece)
    monkeypatch.setattr(fts, "SPAN", span)
    root = str(tmp_path)
    want = hub_with_vectors(root, 150, 5)
    sizes, real = [], vec.pieces
    monkeypatch.setattr(vec, "pieces", lambda *a: (sizes.append(b.num_rows) or b for b in real(*a)))
    name = f"vec_{vec.slug(M)}_open"
    assert fts.build(root, duckdb.connect(), log=lambda s: None, lane="vectors") == [name]
    import lancedb
    gen, file = fts.current(root)[name].split("/")
    tab = lancedb.connect(os.path.join(fts.search_dir(root), gen)).open_table(name).to_arrow()
    assert list(zip(*(tab.column(c).to_pylist() for c in ("uid", "key", "machines", "vector")))) == want
    assert set(sizes[:-1]) <= {piece} and 0 < sizes[-1] <= piece and sum(sizes) == len(want) > 100   # whatever the spans are
    assert json.load(open(os.path.join(fts.search_dir(root), "state.json")))[name]["rows"] == len(want)
    assert tab.schema.names == ["uid", "msgkey", "chunk", "key", "month", "sid", "ts", "ts_th", "role", "engine", "cat", "text", "layer", "title", "machines", "vector", "chars"]


def test_a_vector_table_is_made_with_little_memory(tmp_path, monkeypatch):
    """30 MB of vectors with 60 MB for DuckDB. One query for the whole table fails with 100 MB (#426)."""
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    monkeypatch.setattr(vec, "PIECE", 4096)
    root, con = str(tmp_path), duckdb.connect()
    for d in (f"vectors/{M}", "parts/box/text"):
        os.makedirs(os.path.join(root, d))
    con.execute(f"COPY (SELECT 'k' || i AS key, [((i * 31 + j * 17) % 97)::FLOAT FOR j IN range(256)]::FLOAT[] AS vector FROM range(30000) t(i)) TO '{root}/vectors/{M}/a.parquet' (FORMAT parquet)")
    con.execute(f"""COPY (SELECT 'm' || i AS msgkey, 0::BIGINT AS chunk, 'k' || i AS key, '2026-10' AS month, 's' AS sid, '2026-10-01T00:00:00.000Z' AS ts, '2026-10-01T07:00:00' AS ts_th,
                    'user' AS role, 'claude' AS engine, 'neo' AS cat, 'text ' || i AS text FROM range(30000) t(i)) TO '{root}/parts/box/text/2026-10.parquet' (FORMAT parquet)""")
    Parts(root).index(con, log=lambda s: None)
    small = duckdb.connect(config={"memory_limit": "60MB", "threads": 2, "temp_directory": f"{root}/spill"})
    fts.build(root, small, log=lambda s: None, lane="vectors")
    assert json.load(open(os.path.join(fts.search_dir(root), "state.json")))[f"vec_{vec.slug(M)}_open"]["rows"] == 30000


@pytest.mark.parametrize("threads", [1, 3])
def test_a_look_up_has_two_threads_at_most(withvec, monkeypatch, threads):
    seen, real = [], vec._with_vectors
    monkeypatch.setattr(vec, "_with_vectors", lambda look, *a: seen.append(look.execute("SELECT current_setting('threads')").fetchone()[0]) or real(look, *a))
    con = duckdb.connect(config={"threads": threads})
    assert fts.build(withvec[0], con, log=lambda s: None, lane="vectors", force=True)
    assert set(seen) == {min(threads, 2)} and con.execute("SELECT current_setting('threads')").fetchone() == (threads,)


@pytest.mark.parametrize("rest, says", [("[0.0, 0.0, 1.0]", "without their vector"), ("NULL", "without their vector"), ("", "the shards of .* went away")])
def test_a_shard_that_goes_away_during_the_build_stops_it(withvec, monkeypatch, rest, says):
    root, _, have = withvec
    before = fts.current(root)
    if rest:
        duckdb.execute(f"COPY (SELECT '{have[0]}' AS key, {rest}::FLOAT[] AS vector) TO '{root}/vectors/{M}/z-one.parquet' (FORMAT parquet)")
    os.remove(os.path.join(root, "vectors", M, "seed-test.parquet"))
    monkeypatch.setattr(vec, "models", lambda root: [M])   # both read while it was still there
    monkeypatch.setattr(vec, "keys_sql", lambda *a: f"(SELECT unnest({have!r}) AS key)")
    with pytest.raises(Exception, match=says):
        fts.build(root, duckdb.connect(), log=lambda s: None, lane="vectors")
    assert fts.current(root) == before   # what was published stays


@pytest.mark.parametrize("keys, vector", [("all", "NULL"), ("all", "[]"), ("nobody's", "[0.6, 0.8]")])
@pytest.mark.parametrize("name", ["a-first", "z-last"])
def test_what_is_no_vector_in_one_shard_does_not_matter_when_another_has_it(withvec, keys, vector, name):
    """The length of the vectors was read from the first row of the first shard, whosever it was."""
    import lancedb
    root, _, have = withvec
    table = f"vec_{vec.slug(M)}_open"

    def rows():
        gen, file = fts.current(root)[table].split("/")
        return lancedb.connect(os.path.join(fts.search_dir(root), gen)).open_table(table).to_arrow().select(["key", "vector"]).to_pylist()
    before = rows()
    duckdb.execute(f"COPY (SELECT unnest({['nobody', *have] if keys == 'all' else ['nobody']!r}) AS key, {vector}::FLOAT[] AS vector) TO '{root}/vectors/{M}/{name}.parquet' (FORMAT parquet)")
    assert table in fts.build(root, duckdb.connect(), log=lambda s: None, lane="vectors", force=True)
    assert rows() == before and before


@pytest.mark.parametrize("piece", [1, 5000])   # found in a later piece, while the table is being written; and in the first one
def test_a_vector_of_another_length_stops_the_build(withvec, monkeypatch, piece):
    root, keys, have = withvec
    before, con = fts.current(root), duckdb.connect()
    monkeypatch.setattr(vec, "PIECE", piece)
    left = [k for k in keys if k not in have]
    con.execute(f"COPY (SELECT '{left[0]}' AS key, [0.6, 0.8]::FLOAT[] AS vector) TO '{root}/vectors/{M}/m5-other.parquet' (FORMAT parquet)")
    with pytest.raises(Exception, match="vectors of different lengths"):
        fts.build(root, con, log=lambda s: None, lane="vectors")
    assert fts.current(root) == before   # what was published stays


def test_parity_is_checked_once_a_day(tmp_path, monkeypatch):
    from relic5 import worker
    monkeypatch.setattr(worker, "PARITY", str(tmp_path / "parity.json"))
    assert not worker.parity_fresh(M, "ane")
    worker.parity_ok(M, "ane", 0.999)
    import time
    assert worker.parity_fresh(M, "ane") and not worker.parity_fresh(M, "mps")
    assert not worker.parity_fresh(M, "ane", now=time.time() + worker.PARITY_TTL_S + 1)


def test_missing_hands_memory_notes_to_the_worker(tmp_path):
    """Each memory note gets its own vector: missing() lists notes.parquet's keys beside the text stream's."""
    import duckdb
    import pyarrow as pa
    import pyarrow.parquet as pq
    d = tmp_path / "index" / "_memory"
    d.mkdir(parents=True)
    pq.write_table(pa.table({"key": ["n1", "n2"], "ts": ["2026-10-01", "2026-10-02"], "text": ["rule one", "decision two"]}), d / "notes.parquet")
    (tmp_path / "parts").mkdir()
    m = vec.missing(str(tmp_path), duckdb.connect(), "g--m@00000000", limit=10)
    assert m["pending"] == 2 and [r["key"] for r in m["rows"]] == ["n2", "n1"]



def test_vector_reads_fit_a_cap_smaller_than_the_vectors(tmp_path):
    """#347: a 16 GB hub at the default 6 GB cap answered /api/probe with 500. The memory notes' map (5 s after start and
    after every embed) and the pending count (/api/pending) carried every stored vector through a GROUP BY; the probe
    beside them found the cap used up. Here the store holds ~120 MB of vectors and DuckDB gets 48 MB, no temp directory."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from relic5 import universe
    root = str(tmp_path)
    d, v = tmp_path / "parts" / "m5" / "text", tmp_path / "vectors" / M
    d.mkdir(parents=True), v.mkdir(parents=True)
    (tmp_path / "index" / "_memory").mkdir(parents=True)
    w = duckdb.connect()
    w.execute(f"""COPY (SELECT 'k' || i AS msgkey, 0 AS chunk, 'k' || i AS key, '2026-10' AS month, 's' || (i % 50) AS sid,
                         '2026-10-01T00:00:00Z' AS ts, '2026-10-01T07:00:00' AS ts_th, 'user' AS role, 'claude' AS engine,
                         'chat' AS cat, repeat('x', 100) AS text FROM range(40000) t(i)) TO '{d}/2026-10.parquet' (FORMAT parquet)""")
    w.execute(f"""COPY (SELECT 'k' || i AS key, list_transform(range(768), j -> ((i + j) % 7)::FLOAT) AS vector
                         FROM range(39990) t(i)) TO '{v}/seed-test.parquet' (FORMAT parquet)""")
    pq.write_table(pa.table({"key": ["k1", "k2", "k3"], "msgkey": ["k1", "k2", "k3"], "ts": ["2026-10-01"] * 3,
                             "role": ["memory-feedback"] * 3, "cat": ["p"] * 3, "title": ["a", "b", "c"],
                             "machines": [["m5"]] * 3, "text": ["x"] * 3}), tmp_path / "index" / "_memory" / "notes.parquet")
    con = duckdb.connect(":memory:", config={"memory_limit": "48MB", "threads": 2})

    class R:   # what memory_map needs of Relic5
        parts = Parts(root)
        def __init__(self): self.con = con
        def _rows(self, q):
            cur = con.execute(q)
            return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]

    m = universe.memory_map(R(), M)
    assert m["embedded"] == 3 and len(m["points"]) == 3
    assert vec.missing(root, con, M, limit=5)["pending"] == 10
    assert len(vec.probe_rows(root, con, M, n=20)) == 20


# ---- #415: the matrix holds numbers only, a big table's vectors are a mapped file ----
class OldMatrix:
    """vec.Matrix as it was before #415 (7c27450), every column in memory: what the new one is compared with."""
    META = ["uid", "msgkey", "chunk", "key", "month", "sid", "ts", "ts_th", "role", "engine", "cat", "layer", "text", "title", "chars"]

    def __init__(self, table):
        import numpy as np
        tab = table.to_lance().to_table(columns=self.META + ["machines", "vector"])
        n = tab.num_rows
        self.M = tab.column("vector").combine_chunks().values.to_numpy(zero_copy_only=False).astype(np.float32).reshape(n, -1)
        self.cols = {c: tab.column(c).to_numpy(zero_copy_only=False) for c in self.META}
        self.machines = tab.column("machines").to_pylist()
        self.n = n

    def search(self, q, f, limit):
        import numpy as np
        c = self.cols
        if not hasattr(self, "_ts"):
            self._ts, self._sid = c["ts"].astype(str), c["sid"].astype(str)
        s = self.M @ np.asarray(q, dtype=np.float32)
        mask = c["chars"] >= f.get("min_chars", vec.MIN_CHARS)
        if f.get("lo"):
            mask &= self._ts >= f["lo"]
        if f.get("hi"):
            mask &= self._ts <= f["hi"]
        if f.get("role"):
            mask &= c["role"] == f["role"]
        if sid_prefix := f.get("sid_prefix"):
            mask &= np.char.startswith(self._sid, sid_prefix)
        if f.get("sids") is not None:
            mask &= np.isin(self._sid, list(f["sids"]))
        s = np.where(mask, s, -np.inf)
        k = min(limit, int(mask.sum()))
        if k <= 0:
            return []
        top = np.argpartition(-s, k - 1)[:k]
        top = top[np.argsort(-s[top])]
        out = []
        for i in top:
            r = {k2: (v.item() if hasattr(v, "item") else v) for k2, v in ((k2, c[k2][i]) for k2 in self.META)}
            r["machines"] = self.machines[i]
            r["_score"] = float(s[i])
            out.append(r)
        return out


FILE = "vec_made_up_history.f32"   # beside conftest.vec_table's table


@pytest.fixture(params=["file", "memory", "dropped"])
def held(request, monkeypatch):
    """A test in every way to hold the vectors, read in several blocks. dropped: the system has taken the file's pages out of the memory."""
    monkeypatch.setattr(vec, "FILE_MIN", 10**15 if request.param == "memory" else 0)
    monkeypatch.setattr(vec, "BLOCK", 300)
    if request.param == "dropped":
        monkeypatch.setattr(vec, "READ", 300)
        monkeypatch.setattr(vec.Matrix, "_in_memory", lambda self: False)
    return request.param


def random_filter(rng, rows):
    sids, times = sorted({r["sid"] or "None" for r in rows}), sorted({r["ts"] or "None" for r in rows})
    edge = lambda: rng.choice([None, "", "0", "2026-10", "2026-10-03", "2026-10-03T12", "9999", "N", "None", "None "] + rng.sample(times, 12))
    f = {}
    if rng.random() < 0.5:
        f["lo"] = edge()
    if rng.random() < 0.5:
        f["hi"] = edge()
    if rng.random() < 0.4:
        f["role"] = rng.choice(["user", "assistant", "note", "nobody", "None", "", None])
    if rng.random() < 0.3:
        s = rng.choice(sids)
        f["sid_prefix"] = rng.choice([s, s[:1], s[:2], s + "x", "agent-", "N", "", None])
    if rng.random() < 0.4:
        f["sids"] = rng.choice([set(), {"nobody"}, {rng.choice(sids)}, {"None", rng.choice(sids)}, set(rng.sample(sids, 50)) | {"nobody"}, None])
    if rng.random() < 0.7:
        f["min_chars"] = rng.choice([0, 0, 1, 100, 270, 271])
    return f


def test_the_rows_and_scores_are_the_same_as_before(held, tmp_path):
    rows = made_up(2000)
    table = vec_table(tmp_path, rows)
    old, new = OldMatrix(table), vec.Matrix(table)
    assert (held != "memory") == os.path.exists(tmp_path / FILE) == isinstance(new.M.base, np.memmap)
    assert new.M.dtype == np.float32 and np.array_equal(new.M, old.M)
    rng, sizes = random.Random(4), []
    for _ in range(400):
        q, f, limit = [rng.randint(-2, 2) for _ in range(16)], random_filter(rng, rows), rng.choice([0, 1, 5, 40, 40, 300, 5000])
        want, got = old.search(q, f, limit), new.search(q, f, limit)
        assert json.dumps(got) == json.dumps(want), (f, limit)   # the order, the types and the keys' order too
        sizes.append(len(want))
    assert sizes.count(0) > 40 and sum(0 < x < 40 for x in sizes) > 100 and max(sizes) == 2000   # the filters were neither all empty nor all open


def test_real_numbers_score_the_same_too(held, tmp_path, monkeypatch):
    """Unit vectors as a model gives them, 768 wide: every score is the one the old matmul gave, to the last bit."""
    monkeypatch.setattr(vec, "READ", 2048)   # all rows in one piece, as in the old one: where a piece ends, the last bit may differ
    rng = np.random.default_rng(6)
    rows = made_up(700)
    for r in rows:
        v = rng.normal(size=768)
        r["vector"] = v / np.linalg.norm(v)
    table = vec_table(tmp_path, rows)
    old, new = OldMatrix(table), vec.Matrix(table)
    for i in range(20):
        q, f = old.M[i * 30].tolist(), {"min_chars": 0, **({"role": "user"} if i % 2 else {})}
        assert new.search(q, f, 50) == old.search(q, f, 50)


def test_the_file_is_written_once(tmp_path, monkeypatch):
    monkeypatch.setattr(vec, "BLOCK", 300)
    table = vec_table(tmp_path, made_up(1000))
    size = 1000 * 16 * 4
    monkeypatch.setattr(vec, "FILE_MIN", size + 1)
    vec.Matrix(table)
    assert not os.path.exists(tmp_path / FILE)                            # below the line: memory only
    monkeypatch.setattr(vec, "FILE_MIN", size)
    first = vec.Matrix(table)
    was = os.stat(tmp_path / FILE)
    assert was.st_size == size and np.array_equal(np.fromfile(tmp_path / FILE, dtype=np.float32).reshape(1000, 16), OldMatrix(table).M)
    assert sorted(os.listdir(tmp_path)) == [FILE, "vec_made_up_history.lance"]   # the temporary file is gone
    assert not first.M.flags.writeable
    monkeypatch.setattr(vec.Matrix, "_blocks", lambda self: pytest.fail("the vectors were read from the table again"))
    again = vec.Matrix(table)
    now = os.stat(tmp_path / FILE)
    assert (now.st_ino, now.st_mtime_ns) == (was.st_ino, was.st_mtime_ns) and np.array_equal(again.M, first.M)


def test_a_search_reads_the_file_only_when_pages_of_it_are_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    monkeypatch.setattr(vec, "READ", 300)
    table = vec_table(tmp_path, made_up(1000))
    mx, opened, real = vec.Matrix(table), [], open
    monkeypatch.setattr(vec, "open", lambda p, *a, **kw: opened.append(p) or real(p, *a, **kw), raising=False)
    ask = lambda m=mx, **f: m.search([1.0] * 16, {"min_chars": 0, **f}, 5)
    assert np.isfinite(mx.M).all() and mx._in_memory()                          # somebody has just read all of it
    first = ask()
    assert len(first) == 5 and opened == []
    monkeypatch.setattr(vec.Matrix, "_in_memory", lambda self: False)
    assert ask(role="nobody") == [] and opened == []                            # no row passes: nothing to read
    assert ask() == first and opened == [str(tmp_path / FILE)]
    os.truncate(shutil.copy(mx.path, tmp_path / "short"), 4000)
    mx.path = str(tmp_path / "short")
    assert ask() == first                                                       # what is mapped is whole
    os.remove(mx.path)                                                          # its generation is gone, and somebody still searches in it
    assert ask() == first and len(opened) == 3
    monkeypatch.setattr(vec, "FILE_MIN", 10**15)
    assert ask(vec.Matrix(table)) == first and len(opened) == 3


def test_pages_that_nobody_has_read_are_not_in_memory(tmp_path):
    """The system is asked, and a file with nothing written in it yet has no page there."""
    p = tmp_path / "hole"
    p.touch()
    os.truncate(p, 64 << 20)
    mx = SimpleNamespace(M=np.asarray(np.memmap(p, dtype=np.float32, mode="r")))
    assert not vec.Matrix._in_memory(mx)
    assert not mx.M.any() and vec.Matrix._in_memory(mx)


def test_the_vectors_are_read_block_by_block(held, tmp_path, monkeypatch):
    """A scan of the whole column holds all of it, whatever batch size it is asked for: 870 MB for 369 MB of vectors (measured 2026-12-24)."""
    import lance
    table, asked, scan = vec_table(tmp_path, made_up(1000)), [], lance.LanceDataset.to_batches
    monkeypatch.setattr(lance.LanceDataset, "to_batches", lambda self, **kw: asked.append(kw) or scan(self, **kw))
    vec.Matrix(table)
    assert [(kw["offset"], kw["limit"]) for kw in asked if "vector" in kw["columns"]] == [(0, 300), (300, 300), (600, 300), (900, 300)]


def test_asking_about_the_pages_keeps_the_interpreter(tmp_path, monkeypatch):
    """Another thread computes meanwhile. Each time that the search lets it in, it may keep it waiting."""
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    mx, ticks, stop, was = vec.Matrix(vec_table(tmp_path, made_up(1000))), [0], threading.Event(), sys.getswitchinterval()

    def busy():
        while not stop.is_set():
            ticks[0] += 1
    other = threading.Thread(target=busy)
    assert mx._in_memory() in (True, False)      # what it imports is there
    sys.setswitchinterval(0.05)
    try:
        other.start()
        time.sleep(0.2)
        before = ticks[0]
        mx._in_memory()
        after = ticks[0]
    finally:
        stop.set()
        sys.setswitchinterval(was)
        other.join()
    assert before > 0 and after == before


def test_what_an_earlier_start_with_this_number_left_takes_no_room(tmp_path, monkeypatch):
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    table, own = vec_table(tmp_path, made_up(1000)), tmp_path / FILE.replace(".f32", f".{os.getpid()}.tmp.f32")      # in a container every start has the same pid
    own.write_bytes(b"\0" * 100)
    monkeypatch.setattr(vec.shutil, "disk_usage", lambda p: SimpleNamespace(free=0 if own.exists() else 10**12))
    assert vec.Matrix(table).path == str(tmp_path / FILE) and not own.exists()


def test_what_a_stopped_server_left_is_not_used(tmp_path, monkeypatch):
    """A file of another size is written again. A temporary file is never read, whole or not; it is removed when the process that wrote it is gone."""
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    table = vec_table(tmp_path, made_up(1000))
    want = OldMatrix(table).M
    dead, alive = (str(tmp_path / FILE.replace(".f32", f".{pid}.tmp.f32")) for pid in (2**22 + 1, os.getppid()))   # past the highest pid of macOS and Linux
    own = str(tmp_path / FILE.replace(".f32", f".{os.getpid()}.tmp.f32"))   # in a container every start has the same pid
    for p in (dead, alive, own):
        np.zeros(1000 * 16 + 7, dtype=np.float32).tofile(p)
    (tmp_path / FILE).write_bytes(b"\0" * (1000 * 16 * 4 - 4))
    assert np.array_equal(vec.Matrix(table).M, want)
    assert os.path.getsize(tmp_path / FILE) == 1000 * 16 * 4
    assert [os.path.exists(p) for p in (dead, alive, own)] == [False, True, False]


@pytest.mark.parametrize("why", ["read-only folder", "little disk", "the disk fills up"])
def test_without_a_file_the_vectors_are_in_memory(why, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    monkeypatch.setattr(vec, "BLOCK", 300)
    table = vec_table(tmp_path, made_up(1000))
    size, blocks = 1000 * 16 * 4, vec.Matrix._blocks
    if why == "read-only folder":
        if os.geteuid() == 0:
            pytest.skip("root writes anywhere")
        os.chmod(tmp_path, 0o555)
    elif why == "little disk":
        monkeypatch.setattr(vec.shutil, "disk_usage", lambda p: SimpleNamespace(free=2 * size - 1))
    else:
        def full(self):
            monkeypatch.setattr(vec.Matrix, "_blocks", blocks)   # the next reader gets them all
            yield next(blocks(self))
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(vec.Matrix, "_blocks", full)
    try:
        m = vec.Matrix(table)
    finally:
        os.chmod(tmp_path, 0o755)
    assert np.array_equal(m.M, OldMatrix(table).M) and not isinstance(m.M.base, np.memmap)
    assert os.listdir(tmp_path) == ["vec_made_up_history.lance"]
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("relic5: vec_made_up_history.lance: 0.0 GB of vectors are held in memory, no file for them: ")
    monkeypatch.setattr(vec.shutil, "disk_usage", lambda p: SimpleNamespace(free=2 * size))
    vec.Matrix(table)
    assert os.path.exists(tmp_path / FILE) and not capsys.readouterr().err   # room again: the file is written


def test_rows_by_number_come_in_the_order_asked(tmp_path):
    rows = made_up(1000)
    m = vec.Matrix(vec_table(tmp_path, rows))
    at = [999, 3, 500, 3, 0, 998, 3]
    got = m.rows(at)
    assert [r["uid"] for r in got] == [rows[i]["uid"] for i in at] and list(got[0]) == [*m.META, "machines"]
    assert got == [{c: rows[i].get(c) for c in [*m.META, "machines"]} for i in at]
    assert m.rows(np.asarray(at), ["machines", "sid"]) == [{"machines": rows[i]["machines"], "sid": rows[i]["sid"]} for i in at]
    assert m.rows([]) == []


def test_a_uid_is_found_and_an_unknown_one_is_not(tmp_path, monkeypatch):
    rows = made_up(1000)
    table = vec_table(tmp_path, rows)
    where = {r["uid"]: i for i, r in enumerate(rows)}
    asked = [rows[7]["uid"], "nobody", rows[999]["uid"], "", rows[0]["uid"], rows[7]["uid"]]
    want = {rows[i]["uid"]: i for i in (7, 999, 0)}
    m = vec.Matrix(table)
    assert m.find(asked) == want and list(m.find(asked)) == list(want)     # in the order asked
    assert m.find(list(where)) == where and m.find([]) == {} and m.find(["nobody"]) == {}
    monkeypatch.setattr(vec, "hash", lambda s: len(s) % 2, raising=False)   # two hashes for 1,000 uids
    m = vec.Matrix(table)
    assert m.find(asked) == want and m.find(["nobody", "nobody else"]) == {}


def test_searches_and_lookups_in_several_threads(held, tmp_path):
    rows = made_up(2000)
    table = vec_table(tmp_path, rows)
    old, new, rng = OldMatrix(table), vec.Matrix(table), random.Random(8)
    asked = [([rng.randint(-2, 2) for _ in range(16)], random_filter(rng, rows), rng.choice([5, 40, 300])) for _ in range(120)]
    want = [old.search(*a) for a in asked]
    uids = [[rows[rng.randrange(2000)]["uid"], "nobody"] for _ in asked]
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda x: (new.search(*x[0]), new.find(x[1])), zip(asked, uids)))
    assert [g for g, _ in got] == want
    assert all(rows[f[u[0]]]["uid"] == u[0] and len(f) == 1 for u, (_, f) in zip(uids, got))


def test_the_file_goes_with_its_generation(tmp_path, monkeypatch):
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    gens = [f"20261224-00000{i}-1" for i in range(5)]
    for i, g in enumerate(gens):
        vec.Matrix(vec_table(tmp_path / g, made_up(20)))
        os.utime(tmp_path / g, (i + 1, i + 1))
    fts._prune(str(tmp_path), {"vec_made_up_history": f"{gens[0]}/vec_made_up_history.lance"})
    assert sorted(glob.glob("*/*.f32", root_dir=tmp_path)) == [f"{g}/{FILE}" for g in (gens[0], *gens[2:])]   # the published one and the newest three
    vec_table(tmp_path / gens[0], made_up(20), "vec_made_up_open")   # published beside it, and the large one is built anew
    os.utime(tmp_path / gens[0], (1, 1))
    fts._prune(str(tmp_path), {"vec_made_up_open": f"{gens[0]}/vec_made_up_open.lance", "vec_made_up_history": f"{gens[4]}/vec_made_up_history.lance"})
    assert os.listdir(tmp_path / gens[0]) == ["vec_made_up_open.lance"] and os.path.getmtime(tmp_path / gens[0]) == 1


def test_a_hub_answers_the_same_from_the_file(withvec, monkeypatch):
    root, _, _ = withvec
    ask = lambda: [Relic5(root, duckdb.connect()).search("x", vector=unit(v), **kw)["hits"] for v in ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0])
                   for kw in ({}, {"min_chars": 20}, {"session": "s1"}, {"role": "assistant"}, {"until": "2026-09-30"}, {"sort": "newest"})]
    want = ask()
    assert any(want) and not glob.glob(f"{root}/index/_search/*/*.f32")
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    assert json.dumps(ask()) == json.dumps(want)
    assert {os.path.basename(p) for p in glob.glob(f"{root}/index/_search/*/*.f32")} == {f"vec_{vec.slug(M)}_{part}.f32" for part in ("open", "history")}


def test_a_copy_of_the_store_leaves_the_file_out(withvec, tmp_path_factory, monkeypatch):
    """Every server writes its own. A mirror only grows, so it would keep one per history generation, 4 GB each, and a hub on a bucket would fetch them all."""
    from relic5 import mirror, store as rfs
    root, _, _ = withvec
    monkeypatch.setattr(vec, "FILE_MIN", 0)
    assert Relic5(root, duckdb.connect()).search("x", vector=unit([1.0, 0.0, 0.0]))["hits"]
    mine = glob.glob(f"{root}/index/_search/*/*.f32")
    dst = str(tmp_path_factory.mktemp("mirror"))
    out = mirror.copy(root, dst)
    assert mine and out["files"] and not out["errors"] and not glob.glob(f"{dst}/**/*.f32", recursive=True)
    check = mirror.verify(root, dst)
    assert check["ok"] and check["behind"] == 0
    shutil.copy(mine[0], mine[0].replace(root, dst, 1))        # one that got there all the same is not fetched
    monkeypatch.setenv("RELIC5_CACHE", str(tmp_path_factory.mktemp("cache")))
    monkeypatch.setattr(rfs, "is_s3", lambda p: str(p) == dst)   # the mirror plays the bucket
    assert fts.seed_local(dst, log=lambda m: None) > 0
    here = fts.search_dir(dst)
    assert not here.startswith(dst) and fts.current(dst) and not glob.glob(f"{here}/**/*.f32", recursive=True)
