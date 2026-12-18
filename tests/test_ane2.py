"""ane2's bookkeeping, without a model: buckets from the manifest, length bucketing, and the golden-ratio split that
deals each batch to exactly one engine (the vectors themselves are checked by `relic5 embed --probe --engine ane2`)."""
import json
from typing import Any

import numpy as np

from relic5 import ane2


class WordTok:
    """A stand-in tokenizer: one token per word, cut at max_length."""

    def __call__(self, texts: list[str], truncation: bool = True, max_length: int = 0, **kw: Any) -> Any:
        ids = [[1] * min(len(t.split()), max_length) for t in texts]
        if "return_tensors" not in kw:
            return {"input_ids": ids}
        width = max_length if kw.get("padding") == "max_length" else max(map(len, ids))
        rows = [x + [0] * (width - len(x)) for x in ids]
        return {"input_ids": np.array(rows), "attention_mask": (np.array(rows) > 0).astype(int)}


def engine(monkeypatch: Any, tmp_path: Any) -> ane2.Engine:
    man = {"packages": {"32": "packages/w16-32x64.mlpackage", "64": "packages/w16-64x32.mlpackage",
                        "2048": "packages/w16-2048x1.mlpackage"}}
    (tmp_path / "manifest.json").write_text(json.dumps(man))
    monkeypatch.setattr(ane2, "ASSETS", tmp_path)
    e = ane2.Engine.__new__(ane2.Engine)
    e.kind, e.model, e.buckets, e.tok = "ane", "m", ane2.buckets(), WordTok()
    return e


def test_buckets_come_from_the_manifest(monkeypatch: Any, tmp_path: Any) -> None:
    assert engine(monkeypatch, tmp_path).buckets == ((64, 32), (32, 64), (1, 2048))


def test_jobs_put_each_text_in_the_smallest_bucket_that_holds_it(monkeypatch: Any, tmp_path: Any) -> None:
    e = engine(monkeypatch, tmp_path)
    texts = ["w " * 10, "w " * 40, "w " * 3000, "w " * 5]
    jobs = e.jobs(texts)
    seq = {i: s for _, s, part in jobs for i in part}
    assert seq == {0: 32, 1: 64, 2: 2048, 3: 32}
    assert [i for _, s, part in jobs if s == 32 for i in part] == [3, 0]   # shortest first


def test_golden_split_deals_every_batch_to_exactly_one_engine(monkeypatch: Any, tmp_path: Any) -> None:
    e = engine(monkeypatch, tmp_path)
    texts = [("w " * (1 + i % 70)) for i in range(1000)]
    e.run = lambda ids, mask: np.ones((len(ids), 1))   # type: ignore[method-assign]
    for a in (0.0, 0.3, 0.5, 1.0):
        ane_rows, _ = e.encode(texts, (0.0, a))
        gpu_rows, _ = e.encode(texts, (a, 1.0))
        assert sorted(ane_rows + gpu_rows) == list(range(1000))


def test_a_package_is_loaded_on_its_first_use_only(monkeypatch: Any, tmp_path: Any) -> None:
    """A query process needs one shape (the 32-token package): it must not load all nine at start."""
    import sys
    import types
    e = engine(monkeypatch, tmp_path)
    e.ml = {}
    loads: list[str] = []

    class Compiled:
        def __init__(self, path: str, units: Any) -> None:
            loads.append(path.rsplit("/", 1)[-1])

    fake = types.SimpleNamespace(models=types.SimpleNamespace(CompiledMLModel=Compiled),
                                 ComputeUnit=types.SimpleNamespace(CPU_AND_NE="ne"))
    monkeypatch.setitem(sys.modules, "coremltools", fake)
    first = e.package(32)
    assert e.package(32) is first and loads == ["32.mlmodelc"]
    e.package(64)
    assert loads == ["32.mlmodelc", "64.mlmodelc"]


def test_engine_names_pick_the_ane2_mode(monkeypatch: Any) -> None:
    """ane2 keeps RELIC5_ANE2_MODE (split by default); ane2-ane / ane2-gpu / ane2-split name the mode."""
    from relic5 import encode as E
    seen: list[Any] = []

    def fake(texts: list[str], model: str, kind: str = "document", mode: Any = None) -> list[list[float]]:
        seen.append((kind, mode))
        return [[1.0] for _ in texts]

    monkeypatch.setattr(ane2, "encode", fake)
    for name in ("ane2", "ane2-ane", "ane2-gpu", "ane2-split"):
        assert E.encode(["x"], "m", kind="query", engine=name) == [[1.0]]
    assert seen == [("query", None), ("query", "ane"), ("query", "gpu"), ("query", "split")]


def test_one_text_takes_the_batch_1_query_package_when_there_is_one(monkeypatch: Any, tmp_path: Any) -> None:
    """A search query is one text: with <seq>x1.mlmodelc in RELIC5_ANE2_QUERY it runs one row, not 1 of the 64 rows of
    the 32-token package; without it, or for a longer text, or for a batch of texts, the 2,048-slot packages as before."""
    e = engine(monkeypatch, tmp_path)
    q = tmp_path / "query"
    (q / "32x1.mlmodelc").mkdir(parents=True)
    monkeypatch.setattr(ane2, "QUERY", q)
    e.table, e.d1, e.d2 = np.ones((4, 768), np.float16), np.eye(768, dtype=np.float32), np.eye(768, dtype=np.float32)
    used: list[tuple[int, bool, tuple[int, ...]]] = []

    class Pkg:
        def __init__(self, seq: int, one: bool) -> None:
            self.seq, self.one = seq, one

        def predict(self, x: dict[str, Any]) -> dict[str, Any]:
            b, s, h = x["embeds"].shape
            used.append((self.seq, self.one, (b, s)))
            return {"hidden": np.ones((b, h, 1, s), np.float16)}

    monkeypatch.setattr(e, "package", lambda seq, one=False: Pkg(seq, one))
    e.encode(["one short query"])                     # 32-token bucket, query package present: 1 row
    e.encode(["w " * 40])                             # 64-token bucket, no 64x1 package: the full 32-row package
    e.encode(["a b", "c d"])                          # two texts: the 64-row package, as for documents
    e.encode(["w " * 3000])                           # the 2,048 bucket has batch 1 already: never the query package
    assert used == [(32, True, (1, 32)), (64, False, (32, 64)), (32, False, (64, 32)), (2048, False, (1, 2048))]


def test_a_lone_query_refuses_the_padded_path_without_query_packages(monkeypatch: Any, tmp_path: Any) -> None:
    """Without <seq>x1.mlmodelc a search query in mode ane would pay for 64 rows (slower than mps): it fails at once, before
    any package loads, so the query policy goes on to the next engine. Documents, several texts and split are unchanged."""
    import pytest
    monkeypatch.setattr(ane2, "QUERY", tmp_path / "query")   # empty: no batch-1 packages
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(ane2, "_share", lambda kind, model, texts, share: calls.append((kind, len(texts))) or
                        (list(range(len(texts))), [[1.0]] * len(texts), 0.0))
    with pytest.raises(RuntimeError, match="no batch-1 query packages"):
        ane2.encode(["a query"], "m", "query", mode="ane")
    assert calls == []
    assert ane2.encode(["a chunk"], "m", "document", mode="ane") == [[1.0]]
    assert ane2.encode(["q1", "q2"], "m", "query", mode="ane") == [[1.0], [1.0]]
    assert ane2.encode(["a query"], "m", "query", mode="gpu") == [[1.0]]
    (tmp_path / "query" / "32x1.mlmodelc").mkdir(parents=True)
    assert ane2.encode(["a query"], "m", "query", mode="ane") == [[1.0]]
    assert calls == [("ane", 1), ("ane", 2), ("gpu", 1), ("ane", 1)]


def test_queue_mode_runs_every_batch_once_on_whichever_engine_is_free(monkeypatch: Any, tmp_path: Any) -> None:
    """Queue mode: both engines draw batch numbers from one counter, longest batches first, and each runs what it draws.
    Every batch runs exactly once, the faster engine takes more, and a lone engine takes all (here: two threads)."""
    import itertools
    import threading
    import time
    texts = [("w " * (1 + i % 70)) for i in range(1000)]
    monkeypatch.setattr(ane2, "QUERY", tmp_path / "none")   # no batch-1 packages: every batch at its own shape
    engines = {"ane": engine(monkeypatch, tmp_path), "gpu": engine(monkeypatch, tmp_path)}
    for name, delay in (("ane", 0.001), ("gpu", 0.004)):
        engines[name].run = lambda ids, mask, d=delay: time.sleep(d) or np.ones((len(ids), 1))   # type: ignore[method-assign]
    take = itertools.count().__next__
    got: dict[str, list[int]] = {}

    def work(name: str) -> None:
        got[name] = engines[name].encode(texts, take=take)[0]

    threads = [threading.Thread(target=work, args=(n,)) for n in engines]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got["ane"] + got["gpu"]) == list(range(1000))
    assert len(got["ane"]) > len(got["gpu"]) > 0
    alone = engines["ane"].encode(texts, take=itertools.count().__next__)[0]
    assert sorted(alone) == list(range(1000)) and len(texts[alone[0]].split()) > 64   # longest first
