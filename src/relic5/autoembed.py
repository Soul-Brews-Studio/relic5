"""autoembed.py: the hub gives a vector to every text that has none, through an embedder that is registered (#445, part of
#442). Search by words does not wait for it.

Beside autoindex.py and built like it: a thread of the server that looks, and a process of its own that works.

  waits    texts and memory notes without a vector (vec.missing), as the newest index counted them: it does so at its end
  run()    the process. The first embedder that is good and answers (embedders.pick), BATCH texts at a time, newest first,
           each batch a file of vectors of its own; at the end the vector tables once, for that is the dear part (16 s and
           0.84 GB on a store of 1.6 million texts). After RUN_S they are built too, so that a long backlog is found by and by
  stopped  loses nothing: a text without a vector is still missing, and vectors that came after the tables are seen by
           their time
  failed   an embedder that is off: the reason stands in queue.json, and the next try is 1, 5 and then every 10 minutes
           later; after vector tables that could not be built it is later still, as in autoindex.py. A text that it cannot
           do is tried in TRIES runs and then passed over, or it would hold up all the others. Whose fault it is, says a text
           that is known to work (Work)

`relic5 embed` by hand goes on working; while one runs the hub waits. Should both do a text, either vector is right.
"""
import json, os, subprocess, sys, threading, time, uuid
from datetime import datetime, timezone

from . import embedders as E
from . import jobs
from . import queuestate as Q
from . import store as rfs
from .autoindex import NOW, RETRY as DEAR, Lane, _at, _of, open_index, why
from .fts import search_dir
from .types_ import Json

BATCH = 2000
RUN_S = 3600.0
TRIES = 3             # runs in which one text may fail
BAD = 20              # texts that may fail before any was done, where the store has none to ask with
BACK_S = 20.0         # an embedder that a text brought down is asked again after this
CHECK_S = 86400.0     # an embedder is compared again when its last comparison is older
RETRY = (60, 300, 600)   # after an embedder that did not answer; other failures: autoindex.RETRY
BY_HAND = 15.0        # after an index that the hub did not run itself: an older client embeds what it pushed, let it begin
EMBEDDING = 600.0     # an embed job that said nothing for so long has died
NO_EMBEDDER = 3       # exit code: the last line printed is a sentence for a person


# ---- the work, in a process of its own -------------------------------------------------------------------------

def failed_path(root: str) -> str:
    return os.path.join(os.path.dirname(Q.path(root)), "embed-failed.json")


def failed(root: str) -> dict[str, int]:
    """{key of a text that no embedder could do: in how many runs}"""
    try:
        d = rfs.read_json(failed_path(root))
    except (OSError, ValueError):
        return {}
    return {k: n for k, n in d.items() if isinstance(n, int)} if isinstance(d, dict) else {}


def _missing(root: str, skip: set[str]) -> tuple[list[Json], set[str]]:
    """-> (the next texts without a vector, those of `skip` that still have none). Not while an index runs: each of the two
    may take the memory that the hub has for one."""
    import duckdb
    from . import hubmem, vec
    from .fts import one_at_a_time
    with one_at_a_time(root) as tmp:
        with rfs.duck(duckdb.connect(config={"memory_limit": hubmem.for_index(), "temp_directory": tmp}), root) as con:
            rows = vec.missing(root, con, E.MODEL, limit=BATCH + len(skip))["rows"]
    return [r for r in rows if r["key"] not in skip][:BATCH], {r["key"] for r in rows} & skip


def _usable(root: str) -> E.Embedder:
    """The embedder for this run, compared anew when that was a day ago; EmbedderError when none is good and answers."""
    found, passed_over = E.pick(root, E.MODEL, CHECK_S)
    if found is None:
        raise E.EmbedderError(passed_over)
    return found


def _still_listed(e: E.Embedder) -> None:
    """Somebody may take it off the list, or find that its vectors are wrong, while a long run goes on."""
    now = next((x for x in E.embedders() if (x["name"], x["url"], x["model"]) == (e["name"], e["url"], e["model"])), None)
    if now is None:
        raise E.EmbedderError(f"{e['name']} was taken off the list, or changed, while it worked")
    if bad := E.problem(now):
        raise E.EmbedderError(f"{e['name']} {bad}")


class Work:
    """One embedder in one run. When a call fails, a text that is known to work says whose fault it is: if that one fails too
    it is the embedder, and no text is blamed."""

    def __init__(self, root: str, e: E.Embedder, until: float) -> None:
        self.root, self.e, self.until = root, e, until   # until: on the monotonic clock
        self.bad: set[str] = set()       # keys of the texts it cannot do
        self.good: str | None = None     # a text that has a vector, of this run or of the store
        self.looked = False

    def _whose(self) -> None:
        """EmbedderError when it is the embedder's fault. One that a text brought down gets some seconds to come back."""
        if self.good is None and not self.looked:
            self.looked = True
            rows = E._stored(self.root, E.MODEL)
            self.good = min((r["text"] for r in rows), key=len, default=None)
        for last in (False, True):
            try:
                return E.ask(self.e, text=self.good or "relic5")
            except E.EmbedderError:
                if last:
                    raise
                time.sleep(BACK_S)

    def vectors(self, rows: list[Json]) -> list[tuple[str, list[float]]]:
        """The vectors of rows. After a failure they go in smaller parts, until the text is found that it cannot do. What is
        not done by `until` is left out: it is still missing, and the next run does it."""
        if time.monotonic() >= self.until:
            return []
        batch, n = self.e["batch"], len(rows)
        try:   # a part of a batch gets a part of its time, or a text on which it hangs would take an hour to find
            got = E.encode(self.e, [r["text"] for r in rows], timeout=max(30.0, E.WORK_S * min(1.0, n / batch)))
            self.good = self.good or rows[0]["text"]
            return list(zip((r["key"] for r in rows), got, strict=True))
        except E.EmbedderError as ex:
            self._whose()
            if n == 1:
                self.bad.add(rows[0]["key"])
                if self.good is None and len(self.bad) > BAD:
                    raise E.EmbedderError(f"{self.e['name']} answers, and could do none of {len(self.bad)} texts; the last time: {ex}") from None
                return []
        step = batch if n > batch else (n + 1) // 2
        return [v for i in range(0, n, step) for v in self.vectors(rows[i:i + step])]


def _publish(root: str, e: E.Embedder, got: list[tuple[str, list[float]]]) -> None:
    """One file of vectors, whole or not at all, with the facts that worker.py writes."""
    import pyarrow as pa
    from .vec import VDIR
    me = os.uname().nodename.split(".")[0].lower()
    tab = pa.table({"key": [k for k, _ in got], "vector": pa.array([v for _, v in got], type=pa.list_(pa.float32()))})
    tab = tab.replace_schema_metadata({"engine": e["name"], "precision": e["model"], "machine": me, "at": time.strftime("%FT%T%z"), "model": E.MODEL})
    rfs.write_parquet(tab, os.path.join(root, VDIR, E.MODEL, f"{me}-{e['name']}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.parquet"))


def _tables_are_old(root: str) -> bool:
    """Whether vectors came after the vector tables were made: a run was stopped before its end. `at` has whole seconds; a
    file from the future (a clock that was wrong) says nothing, or it would be old after every build."""
    from . import vec
    made = _at({"at": marks(root).get("at")}) or 0.0
    return any(made + 1 <= rfs.getmtime(f) <= time.time() for f in vec.shards(root, E.MODEL))


def command(root: str) -> list[str]:
    return [sys.executable, "-m", "relic5.cli", "index", "--root", root, "--vectors", "--wait"]


def run(root: str) -> Json:
    """Give the texts without a vector theirs. -> {"texts", "embedder"}; EmbedderError when that cannot go on. What was
    done until then stays, and is in the tables."""
    root, until = rfs.root_of(root), time.monotonic() + RUN_S
    times, n = failed(root), 0
    over = {k for k, t in times.items() if t >= TRIES}
    stop: E.EmbedderError | None = None
    work: Work | None = None
    rows, left = _missing(root, over)
    old = _tables_are_old(root)
    try:   # before the job begins: an embedder that is off for days would fill the job log
        work = Work(root, _usable(root), until) if rows else None
    except E.EmbedderError as ex:
        if not old:
            raise
        rows, stop = [], ex
    if rows or old:
        with jobs.job(root, "embed") as j:
            try:
                while rows and work:
                    if got := work.vectors(rows):
                        n += len(got)
                        _publish(root, work.e, got)
                        j.progress(done=n, unit="texts", message=f"{n:,} texts by {work.e['name']}")
                    if time.monotonic() >= until:
                        break
                    rows, left = _missing(root, over | work.bad)
                    _still_listed(work.e)
                if work and work.bad and work.good is None:
                    raise E.EmbedderError(f"{work.e['name']} answers, and could do none of the texts")
            except E.EmbedderError as ex:
                stop = ex
            bad = work.bad if work and work.good is not None else set[str]()   # it did nothing at all: not the texts' fault
            # one that has a vector by now is forgotten; a run that did not come to the end does not know which
            now = (times if rows or stop else {}) | {k: t for k in left | bad if (t := times.get(k, 0) + (k in bad))}
            if now != times:   # before the tables, which may fail
                rfs.write_json(failed_path(root), now, indent=1)
            if n or _tables_are_old(root):
                rc = subprocess.run(command(root), stdin=subprocess.DEVNULL).returncode
                if rc < 0:
                    raise RuntimeError(f"the vector tables were stopped by signal {-rc}")
                if rc:
                    sys.exit(rc)   # no traceback of our own: the last one printed is the reason (autoindex.why)
            if stop:
                raise stop
    elif left != set(times):
        rfs.write_json(failed_path(root), {k: times[k] for k in left}, indent=1)
    return {"texts": n, "embedder": work.e["name"] if work else None}


def main(root: str) -> int:
    try:
        print(json.dumps(run(root)))
    except E.EmbedderError as ex:
        print(ex)
        return NO_EMBEDDER
    return 0


# ---- the thread beside the server ------------------------------------------------------------------------------

def marks(root: str) -> Json:
    """index/_search/vectors.json (vec.write_marks): what has no vector, as the last index counted it."""
    try:
        d = rfs.read_json(os.path.join(search_dir(rfs.root_of(root)), "vectors.json"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def waiting(root: str) -> tuple[int, str]:
    """-> (texts and notes without a vector, when they were counted). In a store without vectors nobody counts: then all
    wait, since its newest search tables were made."""
    m = marks(root)
    if m.get("models"):
        return sum(v["pending"] for w in m["models"].values() for v in w.values()) + m.get("notes", 0), m.get("counted_at", "")
    try:
        t = rfs.getmtime(os.path.join(search_dir(rfs.root_of(root)), "current.json"))
    except OSError:
        return 0, ""
    return 1, datetime.fromtimestamp(t, timezone.utc).isoformat()


def due(left: int, new: bool, events: list[Json], now: float, counted: float, fails: int = 0, tried: float = 0.0,
        retry: tuple[int, ...] = RETRY) -> str | float | None:
    """NOW, the time to go on, or None when there is nothing to do in this look.

    left     texts and notes without a vector      new   whether they were counted anew since a run found none of them
    counted  when that was, 0.0 after an index of the hub's own      fails, tried   runs that failed since a good one, and the last
    retry    the seconds to wait after the 1st, 2nd … failure"""
    if left <= 0:
        return None
    for _, n in _of(events, "embed").values():
        at = _at(events[n])
        if events[n].get("state") not in ("done", "error") and at is not None and abs(now - at) < EMBEDDING and not jobs.died(events[n]):
            return None   # somebody does it
    if fails:
        wait = retry[min(fails, len(retry)) - 1]
        return tried + wait if now < tried + wait <= now + wait else NOW
    if not new:
        return None
    return counted + BY_HAND if counted <= now < counted + BY_HAND else NOW


class AutoEmbed(Lane):
    """The I/O around due(): one look() at a time, from a thread of its own, so an index never waits for a long backlog."""
    name = "embed"
    looks_for = "texts without a vector"

    def __init__(self, root: str) -> None:
        super().__init__(root)
        self.wake = threading.Event()     # set when an index of the hub's own has ended
        self.none: tuple[int, str] | None = None   # the count (waiting) in which the last run left nothing that it could do
        self._old: tuple[object, bool] = (None, False)

    def tables_are_old(self) -> bool:
        """_tables_are_old, asked again only when there are other files: on S3 it asks for each of them."""
        from . import vec
        key = (marks(self.root).get("at"), tuple(vec.shards(self.root, E.MODEL)))
        if self._old[0] != key:
            self._old = key, _tables_are_old(self.root)
        return self._old[1]

    def look(self, now: float | None = None, own: bool = False) -> bool:
        """One look, and a run when it is time for one. True when it ran."""
        now = time.time() if now is None else now
        self.said = self.lane()
        if self.said.get("worker") and not Q._pid(self.said["worker"]):   # a server before this one began it
            self.say(worker=None)
        try:
            names = [e["name"] for e in E.embedders()]
        except E.EmbedderError as ex:   # a file that somebody broke by hand
            self.say(error=str(ex), next_at=None, worker=None)
            return False
        if not names:
            self.fails, self.error = 0, None
            self.say(embedder=None, error=None, held=None, next_at=None, worker=None, failed=0, fails=0)
            return False
        texts, counted = waiting(self.root)
        events, old = self.events(), self.tables_are_old()
        own = own and not open_index(events)   # one of somebody else began after it: an older client's import
        left = max(texts, int(old))            # nothing is missing, and the tables do not have it all
        off = (self.said.get("last") or {}).get("rc") == NO_EMBEDDER
        plan = due(left, old or (texts, counted) != self.none, events, now, 0.0 if own else _at({"at": counted}) or 0.0, self.fails, self.tried,
                   RETRY if off else DEAR)
        if left <= 0:
            self.fails, self.error, self._held = 0, None, None   # also when somebody did it by hand
            self.say(held=None)
        used = self.said.get("embedder")
        self.say(embedder=used if used in names else names[0], error=self.error, fails=self.fails, failed=len(failed(self.root)),
                 next_at=Q.utc(plan) if isinstance(plan, float) else None)
        if plan != NOW or self.held(now):
            return False
        self.run()
        return True

    def run(self) -> None:
        """One run, to its end."""
        start, before = time.time(), waiting(self.root)
        self.fails, self.tried, self.error = self.fails + 1, start, None
        self.say(fails=self.fails, tried=Q.utc(start))
        rc, text = self.work([sys.executable, "-m", "relic5.autoembed", self.root])
        end, said = time.time(), text.strip().splitlines()[-1:] or [""]
        did: Json = {}
        if rc == 0:
            try:
                did = json.loads(said[0])
            except ValueError:
                rc = 1
        if rc:
            self.error = said[0][:600] if rc == NO_EMBEDDER else why(rc, text, "embedding")
        else:
            self.fails = 0
            now = waiting(self.root)   # more than the bad ones: an index brought new ones, or its hour was over
            self.none = now if now[0] <= len(failed(self.root)) else None if did["texts"] else before
        self.tried = end
        self.say(worker=None, last={"at": Q.utc(end), "seconds": round(end - start, 1), "rc": rc, "texts": did.get("texts", 0)},
                 error=self.error, fails=self.fails, tried=Q.utc(end), failed=len(failed(self.root)),
                 **({"embedder": did["embedder"]} if did.get("embedder") else {}))

    def nap(self) -> bool:
        own = self.wake.wait(self.every)
        self.wake.clear()
        return own


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
