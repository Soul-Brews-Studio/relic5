"""vec.py: vectors on the hub. The hub embeds nothing: clients make vectors, the hub stores, indexes and searches them.

  <root>/vectors/<model@hash>/*.parquet     shards (key VARCHAR, vector FLOAT[]), float32, L2-normalised
      key = blake2b-128 of the chunk text (relic-extract's key); model@hash = relic4's cache name
      (agent-relic-v4 src/relic4/embed.py cache_name, PR #6 @b399119): the model plus doc_prompt, dtype, max_seq.
      Seeded from m5's ~/relic4-scratch/vec/_cache (1,031,819 keys, gemma-300m@806f5f90, 2026-10-23).
  vec_<slug>_history / vec_<slug>_open      LanceDB tables built by `relic5 index` (fts.py builds them beside BM25):
      the prose rows (text stream, folded across machines) that have a vector, sealed months / the open month.
  vec_<slug>_history.f32                    a big table's vectors once more, as raw float32 beside it: the server writes it
      on first use and maps it (Matrix), so that a hub does not hold them in memory (#415).

A worker (m5 MPS or ANE, gb300 ad hoc) asks `missing()` (GET /api/missing) for keys without a vector, newest
watermark first, embeds them with the SAME model@hash and rsyncs a shard into vectors/<model@hash>/ over ssh: the
search server stays read-only. Any engine may write shards; vectors from another engine must pass a parity probe
before they go in the same folder (relic3: an --also engine passes a parity probe, hub/README.md).
"""
import glob, os, re, shutil, sys, threading
from bisect import bisect_left, bisect_right
from collections.abc import Collection, Iterator, Sequence
from typing import TYPE_CHECKING, Any, TypedDict

from .jobs import _alive
from .parts import Parts, sql_list
from .types_ import Json
from . import store as rfs

if TYPE_CHECKING:   # for annotations only: numpy, duckdb, pyarrow and lancedb are loaded where they are used
    import duckdb
    import lancedb.table
    import numpy as np
    import pyarrow as pa
    from numpy.typing import NDArray

VDIR = "vectors"
MODEL_DIR = re.compile(r"^[A-Za-z0-9._-]+--[A-Za-z0-9._-]+@[0-9a-f]{8}$")
DEFAULT = "unsloth--embeddinggemma-300m@806f5f90"
# Rows shorter than this are not searched by vector: tiny texts ("Let me count the words.") sit near every short query.
# relic3 used 24 (src/vectors/select.ts:22-26); measured here on tests/eval/semantic.json, 2026-10-23: 0 and 24 -> 0/6,
# 80 -> 2/6, 160 -> 2/6. They are still searchable by keyword.
MIN_CHARS = int(os.environ.get("RELIC5_VEC_MIN_CHARS", "80"))   # applied per query (the `chars` column), tunable
BUILD_MIN = int(os.environ.get("RELIC5_VEC_BUILD_MIN", "1"))     # what goes in the table at all
# From this many bytes of vectors on, a table's are mapped from a file and not held in memory (Matrix): 1 GB is 325,000
# rows of 768. The open month is rebuilt after every embed: as long as it is smaller, it is not written to disk each time.
FILE_MIN = int(os.environ.get("RELIC5_VEC_FILE_MIN", "1000000000"))
PIECE = 65_536   # rows of a vector table made at a time (pieces): 200 MB of vectors
BLOCK = 8192   # rows of vectors read at a time, from Lance or from the shards: 25 MB
READ = 16_384  # rows read from the file at a time, when a search reads it (Matrix._scores): 50 MB. Each piece gives the interpreter's lock away twice


class VecFilter(TypedDict, total=False):
    """The filters of one vector search (Matrix.search): a ts window, a role, a session prefix or set, min chars."""
    lo: str | None
    hi: str | None
    role: str | None
    sid_prefix: str | None
    sids: set[str]
    min_chars: int


def models(root: str) -> list[str]:
    d = os.path.join(root, VDIR)
    if not rfs.isdir(d):
        return []
    return sorted(m for m in rfs.listdir(d) if MODEL_DIR.match(m) and shards(root, m))


def shards(root: str, model: str) -> list[str]:
    d = os.path.join(root, VDIR, model)
    return sorted(os.path.join(d, f) for f in rfs.listdir(d) if f.endswith(".parquet") and not f.startswith(".")) if rfs.isdir(d) else []


def shard_months(root: str, model: str, con: "duckdb.DuckDBPyConnection", parts: Parts) -> dict[str, list[str]]:
    """{shard file: the months its keys belong to}, cached in index/_search/shard_months.json by (name, size). A new
    shard of 100 October chunks then changes only the open table's inputs, and the 1M-row history table is left
    alone (2026-10-24: every shard rebuilt both, 50 s of a 58 s embed)."""
    import json
    from .fts import search_dir
    p = os.path.join(search_dir(root), "shard_months.json")
    try:
        cache: dict[str, Json] = rfs.read_json(p)
    except (OSError, ValueError):
        cache = {}
    fs = [p_ for _, _, p_ in parts.files("text")]
    out: dict[str, list[str]] = {}
    for f in shards(root, model):
        name, size = os.path.basename(f), rfs.getsize(f)
        hit = cache.get(name)
        if hit and hit.get("size") == size:
            out[name] = list(hit["months"])
            continue
        months = [m for (m,) in con.execute(f"""SELECT DISTINCT coalesce(month, substr(ts_th, 1, 7)) FROM read_parquet({sql_list(fs)}, union_by_name = true)
                                                WHERE key IN (SELECT key FROM read_parquet({sql_list([f])})) ORDER BY 1""").fetchall() if m] if fs else []
        cache[name] = {"size": size, "months": months}
        out[name] = months
    rfs.write_json(p, {k: v for k, v in cache.items() if k in out})
    return out


def slug(model: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_")


def keys_sql(root: str, model: str) -> str | None:
    """The keys that have a vector, and nothing else: for joins and counts, which then hold no vectors (#347)."""
    fs = shards(root, model)
    return f"(SELECT DISTINCT key FROM read_parquet({sql_list(fs)}))" if fs else None


def vectors_within(root: str, model: str, within: str) -> str | None:
    """One vector per key, for the keys of `within` (a SQL query of keys) only: the filter runs before the GROUP BY, so
    only those vectors are held (#347; the probe had the same fix on 2026-10-29)."""
    fs = shards(root, model)
    return (f"(SELECT key, any_value(vector) AS vector FROM read_parquet({sql_list(fs)}) WHERE key IN ({within}) GROUP BY key)"
            if fs else None)


def text_sql(parts: Parts, months: Collection[str] | None = None) -> str | None:
    fs = [p for _, mon, p in parts.files("text") if months is None or mon in months]
    if not fs:
        return None
    return f"""(SELECT regexp_extract(filename, '/parts/([^/]+)/', 1) AS machine, msgkey, chunk, key, month, sid, ts, ts_th,
               role, engine, cat, text FROM read_parquet({sql_list(fs)}, union_by_name = true, filename = true)
               WHERE text IS NOT NULL AND text <> '')"""


def notes_sql(root: str) -> str | None:
    """The memory notes (index/_memory/notes.parquet, key = the note's msgkey): each gets its own vector too, so the
    Knowledge page can place notes by meaning (Nat, 2026-10-24: "vectorized (individual) vector visualize")."""
    mem = os.path.join(root, "index", "_memory", "notes.parquet")
    return f"(SELECT key, ts, text FROM read_parquet({sql_list([mem])}) WHERE text IS NOT NULL AND text <> '')" if rfs.exists(mem) else None


def missing(root: str, con: "duckdb.DuckDBPyConnection", model: str = DEFAULT, limit: int = 1000, prefix: str = "",
            max_chars: int = 6000) -> Json:
    """Keys of the prose text stream with no vector yet, newest first (the open month first), one row per key.
    prefix: only keys starting with it, so two workers (m5, gb300) can take disjoint slices."""
    src = text_sql(Parts(root))
    if notes := notes_sql(root):
        src = f"(SELECT key, ts, text FROM {src} UNION ALL SELECT * FROM {notes})" if src else notes
    if src is None:
        return {"model": model, "rows": [], "pending": 0}
    have = keys_sql(root, model)
    anti = f"AND key NOT IN (SELECT key FROM {have})" if have else ""
    pre = "AND starts_with(key, ?)" if prefix else ""
    params: list[object] = [prefix] if prefix else []
    base = f"SELECT key, max(ts) AS ts, any_value(substr(text, 1, {int(max_chars)})) AS text FROM {src} WHERE TRUE {anti} {pre} GROUP BY key"
    one = con.execute(f"SELECT count(*) FROM ({base})", params).fetchone()
    assert one is not None   # count(*) always answers one row
    pending = one[0]
    rows = con.execute(f"SELECT key, ts, text FROM ({base}) ORDER BY ts DESC LIMIT ?", params + [int(limit)]).fetchall()
    return {"model": model, "pending": pending, "rows": [{"key": k, "ts": t, "text": x} for k, t, x in rows]}


def watermarks(root: str, con: "duckdb.DuckDBPyConnection", model: str = DEFAULT) -> dict[str, Json]:
    """Per machine: the newest ts at or before which every text chunk has a vector, and how many have none."""
    parts = Parts(root)
    src, have = text_sql(parts), keys_sql(root, model)
    if src is None:
        return {}
    if have is None:
        return {m: {"at": None, "pending": n} for m, n in con.execute(f"SELECT machine, count(*) FROM {src} GROUP BY 1").fetchall()}
    rows = con.execute(f"""SELECT machine, min(ts) FILTER (WHERE v.key IS NULL) AS first_gap, max(ts) AS newest,
                           count(*) FILTER (WHERE v.key IS NULL) AS pending
                           FROM {src} t LEFT JOIN {have} v USING (key) GROUP BY machine""").fetchall()
    out: dict[str, Json] = {}
    for m, gap, newest, pending in rows:
        if gap is None:
            at = newest
        else:
            one = con.execute(f"SELECT max(ts) FROM {src} WHERE machine = ? AND ts < ?", [m, gap]).fetchone()
            assert one is not None   # max() always answers one row
            at = one[0]
        out[m] = {"at": at, "pending": pending}
    return out


def write_marks(root: str, con: "duckdb.DuckDBPyConnection", published: bool) -> dict[str, dict[str, Json]]:
    """Write index/_search/vectors.json: per model and machine the watermark and how many chunks have no vector.
    The vector lane (published=True) moves "at", the time vectors were last published. The fast lane recounts after
    every push (published=False, about 1 s), so pending grows as new messages land instead of reading 0 until the
    next embed; "counted_at" says when the count was taken. "notes" is how many memory notes have no vector of the default
    model: they are of no machine's messages, and the hub's own embedding has to see them (autoembed.py)."""
    import json, time
    from .fts import search_dir
    p = os.path.join(search_dir(root), "vectors.json")
    try:
        old = rfs.read_json(p).get("at")
    except (OSError, ValueError, AttributeError):
        old = None
    marks = {m: watermarks(root, con, m) for m in models(root)}
    notes, have = notes_sql(root), keys_sql(root, DEFAULT)
    one = con.execute(f"SELECT count(DISTINCT key) FROM {notes} WHERE key NOT IN (SELECT key FROM {have})").fetchone() if notes and have else None
    now = time.strftime("%FT%T%z")
    rfs.write_json(p, {"at": now if published else old, "counted_at": now, "models": marks, "notes": one[0] if one else 0}, indent=1)
    return marks


def table_sql(parts: Parts, root: str, model: str, months: Collection[str], when: str = "TRUE") -> str | None:
    """Folded prose text rows of some months, those that have a vector, in the table's order; `when`: only one of their
    spans (fts.spans). Without the vectors: pieces adds them."""
    src, have = text_sql(parts, months), keys_sql(root, model)
    if src is None or have is None:
        return None
    return f"""SELECT w.uid, w.* EXCLUDE (uid, rn, machine, chars), w.chars FROM (
               SELECT msgkey || CASE WHEN chunk > 0 THEN ':' || chunk ELSE '' END AS uid, t.*, 'prose' AS layer,
                 NULL::VARCHAR AS title, length(t.text) AS chars,
                 list(machine) OVER (PARTITION BY msgkey, chunk ORDER BY machine
                   ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS machines,
                 row_number() OVER (PARTITION BY msgkey, chunk ORDER BY machine) AS rn
               FROM {src} t WHERE length(t.text) >= {BUILD_MIN} AND {when}) w
               WHERE w.rn = 1 AND w.key IN {have} ORDER BY w.ts, w.msgkey, w.chunk"""


def pieces(con: "duckdb.DuckDBPyConnection", parts: Parts, root: str, model: str, months: Collection[str]) -> "Iterator[pa.RecordBatch]":
    """A vector table's rows in their order, PIECE at a time. The shards are read once for each piece, and only that
    piece's vectors are held. One query for the whole table held every vector of every shard, in a GROUP BY that cannot
    spill, and then the table twice: more than 7 GB for 207,000 rows (#426). Sets the threads of `con`."""
    from .fts import spans
    if not (have := shards(root, model)):
        raise FileNotFoundError(f"the shards of {model} went away during the build")
    vectors = f"read_parquet({sql_list(have)})"
    # in a look-up each thread unpacks 300 MB of a large shard; one of them takes 2.8 s, two take 2.4 s
    con.execute("SET threads = least(current_setting('threads'), 2)")
    with con.cursor() as text, con.cursor() as look:   # the rows are still being read while their vectors are looked up
        dim = 0   # not known before the first vector is there
        found = (b for when in spans(text, [p for _, mon, p in parts.files("text") if mon in months])
                 for b in text.execute(table_sql(parts, root, model, months, when) or "").to_arrow_reader(PIECE))
        for rows in _even(found, PIECE):
            done = _with_vectors(look, vectors, rows, dim)
            dim = done.schema.field("vector").type.list_size
            yield done


def _even(batches: "Iterator[pa.RecordBatch]", size: int) -> "Iterator[pa.RecordBatch]":
    """The same rows, `size` at a time."""
    import pyarrow as pa
    held: "list[pa.RecordBatch]" = []
    n = 0
    for b in batches:
        while n + b.num_rows >= size:
            yield pa.concat_batches([*held, b.slice(0, size - n)])
            b, held, n = b.slice(size - n), [], 0
        if b.num_rows:
            held.append(b)
            n += b.num_rows
    if held:
        yield pa.concat_batches(held)


def _with_vectors(look: "duckdb.DuckDBPyConnection", vectors: str, rows: "pa.RecordBatch", dim: int) -> "pa.RecordBatch":
    """Rows of table_sql and their vectors, as the vector table has them. `dim`: their length, 0 for that of the first."""
    import numpy as np
    import pyarrow as pa
    out, found = np.empty((rows.num_rows, dim), dtype=np.float32), np.zeros(rows.num_rows, dtype=bool)
    look.register("piece", pa.table({"key": rows.column("key"), "nr": np.arange(rows.num_rows)}))
    # NULL or an empty list is no vector: another shard may have one for the key
    for b in look.execute(f"SELECT nr, vector::FLOAT[] AS vector FROM {vectors} JOIN piece USING (key) WHERE len(vector) > 0").to_arrow_reader(BLOCK):
        nr, v = b.column(0).to_numpy(), b.column(1)
        sizes = v.value_lengths().to_numpy(zero_copy_only=False)
        if not dim:
            dim = int(sizes[0])
            out = np.empty((rows.num_rows, dim), dtype=np.float32)
        if (sizes != dim).any():
            raise ValueError(f"vectors of different lengths: {dim} and others")
        out[nr] = v.flatten().to_numpy().reshape(-1, dim)   # shards may overlap: one of a key's vectors, whichever comes last
        found[nr] = True
    if not found.all():
        raise ValueError(f"{(~found).sum()} rows without their vector: a shard went away during the build, or has none under their key")
    i = rows.schema.get_field_index("chars")   # the vector stands before it
    cols, names = list(rows.columns), list(rows.schema.names)
    cols.insert(i, pa.FixedSizeListArray.from_arrays(pa.array(out.reshape(-1)), dim))
    names.insert(i, "vector")
    return pa.RecordBatch.from_arrays(cols, names=names)


def probe_rows(root: str, con: "duckdb.DuckDBPyConnection", model: str = DEFAULT, n: int = 200, few: bool = False,
               chars: int | None = None) -> list[Json]:
    """n random text chunks (>= `chars`, else MIN_CHARS) with their stored vector: a parity probe for another engine. The sample is of all
    texts, so where few of them have a vector it may hold none that has one; few=True samples only those that have (#444)."""
    src, fs = text_sql(Parts(root)), shards(root, model)
    if src is None or not fs:
        return []
    those = f" AND key IN (SELECT key FROM {keys_sql(root, model)})" if few else ""
    # the sample is taken from the rows that pass the length filter: USING SAMPLE runs right after FROM, before the
    # WHERE, and the filter sat in the WHERE, so n=200 gave 132 rows on a 1.5 M chunk hub (2026-12-18)
    rows = con.execute(f"""SELECT key, any_value(substr(text, 1, 6000)) AS text
                           FROM (SELECT key, text FROM {src} WHERE length(text) >= {MIN_CHARS if chars is None else int(chars)}{those}) t
                           GROUP BY key USING SAMPLE reservoir({int(n)} ROWS) REPEATABLE (23)""").fetchall()
    keys = [k for k, _ in rows]
    # filter the keys BEFORE the GROUP BY: grouping every shard first held all ~1.16 M vectors in the hash table and ran
    # the hub out of memory (white, 2026-10-29: OOM at 5.6 of 5.5 GiB, /probe answered 500)
    vec = dict(con.execute(f"""SELECT key, any_value(vector) AS vector FROM read_parquet({sql_list(fs)})
                               WHERE key IN (SELECT unnest(?)) GROUP BY key""", [keys]).fetchall())
    return [{"key": k, "text": t, "vector": list(vec[k])} for k, t in rows if k in vec]


def _coded(col: Any) -> "tuple[Any, NDArray[np.int32]]":
    """A text column (an Arrow array) as its values, each once and sorted, and every row's number in that list, -1 for a
    NULL. Arrow sorts by bytes, and UTF-8 bytes sort as Python's strings do."""
    import numpy as np
    import pyarrow.compute as pc
    d = col.dictionary_encode()
    order = pc.sort_indices(d.dictionary)
    rank = np.full(len(order) + 1, -1, dtype=np.int32)   # the last one is for NULL
    rank[order.to_numpy()] = np.arange(len(order), dtype=np.int32)
    return d.dictionary.take(order), rank[d.indices.fill_null(len(order)).to_numpy()]


def joined(mats: "Sequence[Matrix]", col: str) -> "tuple[Any, NDArray[np.int32]]":
    """sid or ts of several matrices end to end: one sorted list of values for all of them, and each row's number in it."""
    import numpy as np
    import pyarrow as pa
    values, new = _coded(pa.concat_arrays([m.values[col] for m in mats]))
    cut = np.cumsum([0] + [len(m.values[col]) for m in mats])
    return values, np.concatenate([new[cut[k]:cut[k + 1]][m.codes[col]] for k, m in enumerate(mats)])


class Matrix:
    """Exact vector search, ported from agent-relic-v4 src/relic4/vecmem.py (PR #6 @b399119): LanceDB's flat scan cost
    ~2.2 s a query here (measured 2026-10-23, 593 k rows); one float32 matrix makes it a matmul plus a boolean mask for
    the filters, same results. Made on first use, replaced when a new generation is published.

    In memory are only the columns a filter reads, as numbers. A big table's vectors are mapped from a file, so their
    pages are clean and the system can drop them; every other column is read from the table for the rows asked for. With
    all of it in memory, each text a Python object, 1.0 M chunks took about 10 GB (#415)."""
    META: list[str] = ["uid", "msgkey", "chunk", "key", "month", "sid", "ts", "ts_th", "role", "engine", "cat", "layer", "text", "title", "chars"]

    def __init__(self, table: "lancedb.table.Table") -> None:
        self.ds: Any = table.to_lance()
        self.n: int = self.ds.count_rows()
        self.dim: int = self.ds.schema.field("vector").type.list_size
        self.path: str | None = None   # the file of the vectors, when they are mapped from one
        self.M: NDArray[np.float32] = self._vectors()
        self.chars: NDArray[np.int32] = self.ds.to_table(columns=["chars"]).column(0).cast("int32").to_numpy()
        self.values: dict[str, Any] = {}                # role, sid and ts: the values that occur, sorted,
        self.codes: dict[str, NDArray[np.int32]] = {}   # and each row's number in that list
        for c in ("role", "sid", "ts"):
            col = self.ds.to_table(columns=[c]).column(0).combine_chunks()
            # a NULL sid or ts is compared as the text "None", as numpy's astype(str) made it; a NULL role is no role
            self.values[c], self.codes[c] = _coded(col if c == "role" else col.fill_null("None"))
        self._lock = threading.Lock()
        self._by_uid: tuple[NDArray[np.int64], NDArray[np.int32]] | None = None   # _uids

    def _vectors(self) -> "NDArray[np.float32]":
        """All vectors, row after row: mapped from a file when they are FILE_MIN bytes or more, else in memory."""
        import numpy as np
        size = self.n * self.dim * 4
        if size >= max(FILE_MIN, 1):   # an empty file cannot be mapped
            try:
                path = self._file(size)
                mapped = np.asarray(np.memmap(path, dtype=np.float32, mode="r", shape=(self.n, self.dim)))
                self.path = path
                return mapped
            except OSError as ex:
                print(f"relic5: {os.path.basename(self.ds.uri)}: {size / 1e9:.1f} GB of vectors are held in memory, no file for them: {ex}", file=sys.stderr)
        out = np.empty((self.n, self.dim), dtype=np.float32)
        at = 0
        for v in self._blocks():
            out[at:at + len(v)] = v
            at += len(v)
        return out

    def _in_memory(self) -> bool:
        """Is all of the mapped file in memory at the moment? Asked of 256 of its pages, evenly spread: 0.4 ms. (Through `pythonapi`,
        which keeps the interpreter's lock. A CDLL gives it away at each call, and beside a busy thread it comes back 5 ms later or more)"""
        import ctypes, mmap
        import numpy as np
        ask, page, state = ctypes.pythonapi.mincore, mmap.PAGESIZE, ctypes.c_char()
        return all(ask(ctypes.c_void_p(self.M.ctypes.data + int(i) * page), ctypes.c_size_t(page), ctypes.byref(state)) == 0 and state.value[0] & 1
                   for i in np.linspace(0, (self.M.nbytes - 1) // page, 256))

    def _scores(self, q: "NDArray[np.float32]") -> "NDArray[np.float32]":
        """Every row's product with q. After a start, or when something else needed the memory, the system has dropped pages of the file. A matmul
        gets them back one by one, and while memory is short each search does so anew: 4 to 11 s for 4 GB. Read in order it is 1.2 s (measured 2026-12-24)."""
        import numpy as np
        if self.path is None or self._in_memory():
            return self.M @ q
        out, buf = np.empty(self.n, dtype=np.float32), np.empty((READ, self.dim), dtype=np.float32)
        try:
            with open(self.path, "rb") as fh:
                for at in range(0, self.n, READ):
                    rows = buf[:self.n - at]
                    if fh.readinto(rows) != rows.nbytes:
                        raise OSError(f"{self.path} is too short")
                    out[at:at + READ] = rows @ q
        except OSError:   # its generation is gone by now, and somebody still searches in it: what is mapped stays
            return self.M @ q
        return out

    def _file(self, size: int) -> str:
        """The table's vectors as <table>.f32 beside it, written once: a table is never rewritten in its generation, so a
        file of the right size is the right one, and it goes with the generation's folder (fts._prune)."""
        path: str = os.path.splitext(self.ds.uri)[0] + ".f32"
        if os.path.isfile(path) and os.path.getsize(path) == size:
            return path
        for old in glob.glob(glob.escape(path[:-4]) + ".*.tmp.f32"):   # a server that was stopped while it wrote leaves one
            pid = old.split(".")[-3]
            if pid.isdigit() and (int(pid) == os.getpid() or not _alive(int(pid))):      # (in a container the next one has the same number)
                os.remove(old)
        free = shutil.disk_usage(os.path.dirname(path)).free
        if free < 2 * size:
            raise OSError(f"{free / 1e9:.1f} GB free on its disk, {2 * size / 1e9:.1f} GB needed")
        # a process makes one matrix at a time (fts._MX_LOCK); .f32 at the end: a copy that leaves those files out leaves this one out too
        tmp = f"{path[:-4]}.{os.getpid()}.tmp.f32"
        try:
            with open(tmp, "wb") as fh:
                for v in self._blocks():
                    fh.write(v)
                fh.flush()
                os.fsync(fh.fileno())   # its size will say that the file is whole, so the bytes go to the disk before the name
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return path

    def _blocks(self) -> "Iterator[NDArray[np.float32]]":
        """The vectors in the order of the rows, BLOCK rows at a time at most. One scan for each block: a scan of the whole
        column holds all of it, more than twice its size, whatever batch size it is asked for (measured 2026-12-24)."""
        import numpy as np
        n = 0
        for at in range(0, self.n, BLOCK):
            for b in self.ds.to_batches(columns=["vector"], offset=at, limit=BLOCK):
                v: NDArray[np.float32] = b.column(0).flatten().to_numpy(zero_copy_only=False).astype(np.float32, copy=False).reshape(-1, self.dim)
                n += len(v)
                yield v
        if n != self.n:
            raise ValueError(f"{self.ds.uri}: {n} vectors for {self.n} rows")

    def rows(self, at: "Sequence[int] | NDArray[Any]", cols: Sequence[str] | None = None) -> list[Json]:
        """Rows by number, in the order asked: META and machines, or only `cols`. Read from the table on disk."""
        import numpy as np
        if not len(at):
            return []
        want, back = np.unique(np.asarray(at), return_inverse=True)   # each row once, in the table's order
        names = list(cols or [*self.META, "machines"])
        out: list[Json] = self.ds.take(want.tolist(), columns=names).select(names).take(back).to_pylist()
        return out

    def find(self, uids: Sequence[str]) -> dict[str, int]:
        """{uid: its row number} for the uids this table has, in the order asked. A hash only says which rows to look at:
        their own uid decides."""
        import numpy as np
        out: dict[str, int] = {}
        if not uids:
            return out
        hashes, rows = self._uids()
        want = np.fromiter(map(hash, uids), np.int64, len(uids))
        lo, hi = np.searchsorted(hashes, want, "left"), np.searchsorted(hashes, want, "right")
        near: list[list[int]] = [rows[a:b].tolist() for a, b in zip(lo, hi)]
        at = [i for x in near for i in x]
        uid = dict(zip(at, (r["uid"] for r in self.rows(at, ["uid"]))))
        for u, x in zip(uids, near):
            for i in x:
                if uid[i] == u:
                    out.setdefault(u, i)
        return out

    def _uids(self) -> "tuple[NDArray[np.int64], NDArray[np.int32]]":
        """Python's own 64-bit hash of every uid, sorted, and the row of each: made on the first lookup, 12 bytes a row."""
        import numpy as np
        with self._lock:
            if self._by_uid is None:
                h = np.fromiter((hash(u) for b in self.ds.to_batches(columns=["uid"]) for u in b.column(0).to_pylist()), np.int64, self.n)
                order = np.argsort(h, kind="stable")
                self._by_uid = h[order], order.astype(np.int32)
            return self._by_uid

    def _having(self, col: str, ok: Any) -> "NDArray[np.bool_]":
        """The rows whose value of a column passes, from `ok`: a boolean (Arrow) for each value of the column."""
        import numpy as np
        passes: NDArray[np.bool_] = np.append(ok.to_numpy(zero_copy_only=False), False)   # the last one is for NULL, -1
        return passes[self.codes[col]]

    def search(self, q: Sequence[float], f: VecFilter, limit: int) -> list[Json]:
        """q: unit vector; f: {lo, hi, role, sid_prefix, sids, min_chars}. -> rows with _score = cosine.
        The filters as a mask, one matmul over every row (no copy of the matrix: M[idx] copied 2.5 GB a query)."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc
        ts, sid = self.values["ts"], self.values["sid"]
        mask = self.chars >= f.get("min_chars", MIN_CHARS)
        if lo := f.get("lo"):
            mask &= self.codes["ts"] >= bisect_left(range(len(ts)), lo, key=lambda i: ts[i].as_py())
        if hi := f.get("hi"):
            mask &= self.codes["ts"] < bisect_right(range(len(ts)), hi, key=lambda i: ts[i].as_py())
        if role := f.get("role"):
            mask &= self._having("role", pc.equal(self.values["role"], role))
        if prefix := f.get("sid_prefix"):
            mask &= self._having("sid", pc.starts_with(sid, prefix))
        if (sids := f.get("sids")) is not None:
            mask &= self._having("sid", pc.is_in(sid, pa.array(list(sids), sid.type)))
        k = min(limit, int(mask.sum()))
        if k <= 0:
            return []
        s = np.where(mask, self._scores(np.asarray(q, dtype=np.float32)), -np.inf)
        top = np.argpartition(-s, k - 1)[:k]
        top = top[np.argsort(-s[top])]
        out = self.rows(top)
        for r, i in zip(out, top):
            r["_score"] = float(s[i])
        return out
