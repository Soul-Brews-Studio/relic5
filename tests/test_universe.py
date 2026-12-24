"""universe.py: one point per session from the mean of its vectors, PCA to 3D, newest sessions first."""
import numpy as np
import pytest

from conftest import made_up, vec_table
from relic5 import universe, vec
from test_vec import OldMatrix


def matrix(folder, rows, machine, name="vec_made_up_history"):
    """A vec.Matrix over a made-up table: rows of (sid, ts, vector) or (sid, ts, vector, uid)."""
    return vec.Matrix(vec_table(folder, [{"sid": r[0], "ts": r[1], "vector": r[2], "uid": r[3] if len(r) > 3 else f"u{i}", "machines": [machine]}
                                         for i, r in enumerate(rows)], name))


class FakeIndex:
    seen = 1.0

    def __init__(self, mats):
        self.mats = mats

    def vector_models(self):
        return ["g"]

    def matrices(self, model):
        return self.mats


class FakeRelic:
    def __init__(self, mats, root="/tmp"):
        self.index = FakeIndex(mats)
        self.parts = type("P", (), {"root": str(root)})()

    def _names(self, sids):
        return {s: s.upper() for s in sids}

    def _repos(self, sids):
        return {s: "repo-" + s for s in sids}


def test_sessions_map_groups_projects_and_orders(tmp_path):
    universe._CACHE.clear()
    rng = np.random.default_rng(1)
    a, b = rng.normal(size=8), rng.normal(size=8)
    rows = [("s1", f"2026-10-0{i}", a + 0.01 * i) for i in range(1, 4)] + [("s2", f"2026-10-1{i}", b + 0.01 * i) for i in range(1, 5)]
    rows += [("s3", "2026-10-20", a), ("s3", "2026-10-21", a)]   # two chunks: under MIN_CHUNKS, left out
    open_m = matrix(tmp_path, rows[:4], "m5", "vec_made_up_open")
    hist_m = matrix(tmp_path, rows[4:], "white")
    out = universe.sessions_map(FakeRelic([open_m, hist_m], tmp_path))
    assert [p["sid"] for p in out["points"]] == ["s2", "s1"]          # newest first, s3 dropped
    s2 = out["points"][0]
    assert s2["n"] == 4 and s2["ts"] == "2026-10-14" and s2["repo"] == "repo-s2" and s2["name"] == "S2"
    assert out["points"][1]["machines"] == ["m5"] and out["sessions"] == 2 and out["chunks"] == 7
    for p in out["points"]:
        assert all(-1.0001 <= p[k] <= 1.0001 for k in "xyz")
    assert abs(sum(out["explained"]) - 1) < 1e-6 or len(out["explained"]) <= 3

    universe._CACHE.clear()                                  # a restart: the map comes back from disk, not rebuilt
    again = universe.sessions_map(FakeRelic([], tmp_path))   # no matrices: only a cached map can answer
    assert [p["sid"] for p in again["points"]] == ["s2", "s1"]
    assert len(list((tmp_path / "index" / "_maps").glob("*.json"))) == 1



def test_a_message_is_placed_in_the_maps_own_space(tmp_path):
    """search_space(): a message's vector through the Map's PCA lands on its session's point; the centre is where
    the hits sit; a uid with no vector is reported, not invented."""
    universe._CACHE.clear()
    universe._BASIS.clear()
    rng = np.random.default_rng(2)
    base = {f"s{k}": rng.normal(size=8) for k in range(1, 7)}   # six sessions: three real PCA axes
    rows = [(s, f"2026-10-{k:02d}", v + 0.001 * i, f"{s}-{i}") for k, (s, v) in enumerate(base.items(), 1) for i in range(4)]
    m = matrix(tmp_path, [(s, t, v / np.linalg.norm(v), u) for s, t, v, u in rows], "m5")
    relic = FakeRelic([m], tmp_path)
    out = universe.search_space(relic, ["s2-1", "nope"], [1.0, 1.0])
    s2 = next(p for p in out["cloud"] if p["sid"] == "s2")
    hit = out["points"][0]
    assert hit["uid"] == "s2-1" and out["missing"] == ["nope"] and len(out["cloud"]) == 6
    assert all(abs(hit[k] - s2[k]) < 0.05 for k in "xyz")      # a session's own message sits on the session
    assert all(abs(out["centre"][k] - hit[k]) < 1e-3 for k in "xyz")


def test_a_new_index_generation_serves_the_last_map_and_rebuilds_behind(tmp_path, monkeypatch):
    """A request never waits for a rebuild: after a push (a new generation) it gets the map made before, and the
    rebuild runs in the background (2026-10-25: opening a hit took 10-20 s behind a map rebuild)."""
    universe._CACHE.clear(); universe._BASIS.clear()
    rng = np.random.default_rng(3)
    rows = [(f"s{k}", f"2026-10-{k:02d}", rng.normal(size=8)) for k in range(1, 7) for _ in range(4)]
    relic = FakeRelic([matrix(tmp_path, rows, "m5")], tmp_path)
    first = universe.sessions_map(relic, need_basis=True)
    assert first["map_id"] and universe._basis_by_id(relic, first["map_id"]) is not None
    called = []
    monkeypatch.setattr(universe, "_rebuild_soon", lambda *a: called.append(a))
    relic.index.seen = 2.0                                   # a push: a new generation
    again = universe.sessions_map(relic, need_basis=True)
    assert again["map_id"] == first["map_id"] and called     # the old map at once, a rebuild asked for
    fresh = universe.sessions_map(relic, need_basis=True, wait=True)
    assert fresh["map_id"] != first["map_id"]


def old_sessions(mats, limit, min_chunks):
    """What sessions_map made of the rows before #415, from the ids and times as strings: the kept sessions and their mean vectors."""
    sid = np.concatenate([m.cols["sid"].astype(str) for m in mats])
    ts = np.concatenate([m.cols["ts"].astype(str) for m in mats])
    order = np.lexsort((ts, sid))
    sid_s = sid[order]
    starts = np.flatnonzero(np.r_[True, sid_s[1:] != sid_s[:-1]])
    counts = np.diff(np.r_[starts, len(sid_s)])
    newest = ts[order][starts + counts - 1]
    keep = np.flatnonzero(counts >= min_chunks)
    keep = keep[np.argsort(newest[keep])[::-1][:limit]]
    every, machines, points = np.concatenate([m.M for m in mats]), [x for m in mats for x in m.machines], []
    means = np.zeros((len(keep), every.shape[1]), dtype=np.float32)
    for j, g in enumerate(keep):
        mine = order[starts[g]:starts[g] + counts[g]]
        points.append({"sid": str(sid_s[starts[g]]), "n": int(counts[g]), "ts": str(newest[g]), "machines": machines[mine[0]]})
        means[j] = every[mine].sum(axis=0)   # whole numbers: exact in any order
    means /= np.linalg.norm(means, axis=1, keepdims=True) + 1e-9
    return points, means


@pytest.mark.parametrize("limit, min_chunks", [(3000, 3), (20, 3), (7, 1), (3000, 38)])
def test_the_map_is_the_same_as_before(limit, min_chunks, tmp_path):
    """Sessions in both tables, without an id or a time, and many whose newest rows are of one moment: the same sessions in the same order at the same places."""
    universe._CACHE.clear(); universe._BASIS.clear()
    tables = [vec_table(tmp_path, made_up(n, seed, times=40), f"vec_made_up_{part}") for n, seed, part in ((300, 1, "open"), (1700, 2, "history"))]
    old = [OldMatrix(t) for t in tables]
    assert len(set(old[0].cols["sid"]) & set(old[1].cols["sid"])) > 50
    want, means = old_sessions(old, limit, min_chunks)
    out = universe.sessions_map(FakeRelic([vec.Matrix(t) for t in tables], tmp_path), limit=limit, min_chunks=min_chunks)
    assert [{k: p[k] for k in ("sid", "n", "ts", "machines")} for p in out["points"]] == want
    xyz, explained = universe.project(means)
    assert out["explained"] == pytest.approx(explained, abs=2e-4)
    assert np.abs(np.asarray([[p[k] for k in "xyz"] for p in out["points"]]) - xyz).max() < 2e-4   # rounded to 4 places
    assert out["chunks"] == sum(p["n"] for p in want) and len({p["ts"] for p in want}) < len(want)
