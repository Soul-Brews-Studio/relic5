"""autoindex.py: the hub indexes by itself what a push brought (#443, part of #442), so that nobody has to wait for it.

A thread of the server looks every 10 seconds (a hub on S3: every 2 minutes, a listing there is a round trip). Nothing it
needs lives in memory only: what waits is read off the store and the job log, and a restart goes on where the last one stopped.

  waits    a month whose parts differ from its manifest (Parts.stale); after a push also what has no month: notes, settings,
           git history (fts.unseen); or a newest index that never came to its end. That one matters: an index writes the
           manifests first and the search tables after them, so one that was stopped in between leaves nothing stale and a
           search that is old
  when     not while a push runs. After a normal push at once; after lazy ones only (RELIC5_PUSH_LAZY=1, the 5-minute send)
           once in RELIC5_AUTO_INDEX_EVERY seconds; after a failure 1, 5, 15 and then every 60 minutes later
  how      `relic5 index --wait` as a process of its own, niced: its memory goes back, the server keeps answering, and the
           lock in it keeps it to one at a time

decide() says when, from what it is given; AutoIndex reads, runs and writes down (queuestate.py, lane "index"). Beside the
fields listed there it keeps two of its own: `fails`, the runs since the last good one, and `tried`, when the newest of them
ended, or began while it has no end. Both are written before a run starts: an index that takes the whole server down with
it must not be started again by every restart.
"""
import contextlib, fcntl, json, os, subprocess, sys, tempfile, threading, time
from datetime import datetime, timezone

from . import hubmem, jobs
from . import queuestate as Q
from . import store as rfs
from .parts import FileSig, Parts
from .types_ import Json

LOOK, LOOK_S3 = 10.0, 120.0
RETRY = (60, 300, 900, 3600)   # seconds after the 1st, 2nd, 3rd failure and every later one
HELD = 3600.0     # a run that is due waits this long for memory, then it begins all the same
PUSHING = 600.0   # a push that said "start" and nothing since is believed this long; after that it died on its way
NOW = "now"


def _at(ev: Json) -> float | None:
    """When a job event was written, None when it does not say."""
    try:
        t = datetime.fromisoformat(ev["at"])
    except (KeyError, TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def _of(events: list[Json], verb: str) -> dict[str, tuple[int, int]]:
    """{job: (place of its first line, place of its last)} for one verb, the job that spoke last at the end."""
    out: dict[str, tuple[int, int]] = {}
    for n, e in enumerate(events):
        if e["verb"] == verb:
            first = out.pop(e["job"], (n, n))[0]
            out[e["job"]] = (first, n)
    return out


def open_index(events: list[Json]) -> Json | None:
    """The last line of the newest index when it did not end well: it failed, was stopped, or still runs."""
    last = [events[n] for _, n in _of(events, "index").values()][-1:]
    return last[0] if last and last[0].get("state") != "done" else None


def since_index(events: list[Json]) -> tuple[Json | None, list[Json]]:
    """-> (the last line of the newest index, the last line of each push that spoke after that index began). Told by the
    order of the lines, for the hub appends them; the times in a push's lines are its own machine's, whose clock may be off."""
    began, last = -1, None
    for first, n in _of(events, "index").values():
        began, last = first, events[n]
    return last, [events[n] for _, n in _of(events, "push").values() if n > began]


def decide(waits: bool, events: list[Json], now: float, every: float, fails: int = 0, tried: float = 0.0) -> str | float | None:
    """NOW, the time to go on, or None when there is nothing to do in this look.

    waits    whether anything is not indexed yet      events   the push and index lines of the job log, in its order
    every    seconds between two indexes for lazy pushes      fails, tried   runs that failed since a good one, and the last"""
    if not waits:
        return None
    pushes = _of(events, "push").values()
    for _, n in pushes:
        at = _at(events[n])
        if events[n].get("state") not in ("done", "error") and at is not None and abs(now - at) < PUSHING and not jobs.died(events[n]):
            return None   # its files are still coming: one index for all of them
    if fails:
        wait = RETRY[min(fails, len(RETRY)) - 1]
        return tried + wait if now < tried + wait <= now + wait else NOW   # a time further off: the clock was set back
    if open_index(events):
        return NOW   # it was due when it began
    ended, new = since_index(events)   # it ended well
    last = _at(ended) if ended else None
    if last is None or not new or not all(e.get("lazy") is True for e in new):   # no push at all: a copy by hand
        return NOW
    return last + every if now < last + every <= now + every else NOW


def why(rc: int, out: str, what: str = "index") -> str:
    """One sentence for a person from what a failed run printed: the exception at its end, not the traceback."""
    lines = [ln.rstrip() for ln in out.splitlines() if ln.strip()]
    frames = [n for n, ln in enumerate(lines) if ln.startswith("  File ")]
    said = [ln for ln in lines[frames[-1] + 1:] if not ln.startswith(" ")][:2] if frames else lines[-1:]
    how = f"was stopped by signal {-rc}" if rc < 0 else f"failed (exit {rc})"
    return f"the {what} {how}" + (": " + " ".join(said)[:400] if said else "")


def command(root: str) -> list[str]:
    return [sys.executable, "-m", "relic5.cli", "index", "--root", root, "--wait"]


class Lane:
    """What the hub's two lanes have in common (this one and autoembed.py): their fields in queue.json, the job log, a
    process that does the work, and a loop that no error ends."""
    name = "index"
    looks_for = "new parts"

    def __init__(self, root: str) -> None:
        self.root = rfs.root_of(root)
        self.every = LOOK_S3 if rfs.is_s3(self.root) else LOOK
        self.said = self.lane()   # what queue.json holds: only changes are written
        fails = self.said.get("fails")
        self.fails: int = fails if isinstance(fails, int) else 0
        self.tried: float = _at({"at": self.said.get("tried")}) or 0.0
        self.error: str | None = self.said.get("error") if self.fails else None   # of the last run
        self._log: tuple[tuple[object, ...], list[Json]] | None = None
        self._held: float | None = None   # since when a run that is due waits for memory

    def lane(self) -> Json:
        lane = Q.read(self.root).get(self.name)
        return dict(lane) if isinstance(lane, dict) else {}

    def say(self, **fields: object) -> None:
        """Into queue.json what differs from it. A disk that is full must not stop the work: the next look says it again."""
        new = {k: v for k, v in fields.items() if k not in self.said or self.said[k] != v}
        if new:
            with contextlib.suppress(OSError):
                Q.note(self.root, self.name, **new)
                self.said.update(new)

    def events(self) -> list[Json]:
        """The push, index and embed lines at the end of the job log, in its order; read again only when it grew."""
        p = jobs.log_path(self.root)
        sig = rfs.log_signature(p)
        if self._log is None or self._log[0] != sig:
            got: list[Json] = []
            for line in rfs.tail_lines(p, jobs.TAIL):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get("verb") in ("push", "index", "embed") and isinstance(e.get("job"), str):
                    got.append(e)
            self._log = (sig, got)
        return self._log[1]

    def held(self, now: float) -> bool:
        """Whether a run that is due waits, because the machine has too little memory free for it (hubmem.index_free): a hub
        may stand beside other work, and an index takes some GB. An hour at most: there may never be so much."""
        want, have = hubmem.index_free(), hubmem.available()
        why = None
        if want and have is not None and have < want:
            self._held = now if self._held is None else self._held
            if now - self._held < HELD:
                why = f"it waits for memory: {have / 1e9:.0f} GB are free, and it begins with {want / 1e9:.0f} GB, or after an hour"
        if not why:
            self._held = None
        self.say(held=why)
        return bool(why)

    def work(self, cmd: list[str]) -> tuple[int, str]:
        """A process to its end, niced: its memory goes back and the server keeps answering. -> (exit code, the end of what
        it printed)"""
        env = os.environ | {"PYTHONUNBUFFERED": "1"}   # or what it printed first is written after its error
        with tempfile.TemporaryFile() as out:   # not a pipe: one that outlives this server can still print
            try:
                p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            except OSError as ex:   # no process to be had
                return 127, f"{type(ex).__name__}: {ex}"
            with contextlib.suppress(OSError):
                os.setpriority(os.PRIO_PROCESS, p.pid, 10)
            self.say(worker=p.pid)
            rc = p.wait()
            out.seek(max(0, out.seek(0, os.SEEK_END) - 8000))
            return rc, out.read().decode("utf-8", "replace")

    def nap(self) -> bool:
        """Until the next look. True when the hub's own index ended meanwhile."""
        time.sleep(self.every)
        return False

    def look(self, now: float | None = None, own: bool = False) -> bool:
        raise NotImplementedError

    def loop(self) -> None:
        self.say(loop=os.getpid())
        while True:
            own = self.nap()
            try:
                self.look(own=own)
            except Exception as ex:   # a store that is away for a moment, a file that went while it was read
                said = f"the hub could not look for {self.looks_for}: {type(ex).__name__}: {ex}"[:400]
                if self.fails and not self.error:   # it broke off in run(): the reason stays until the next try
                    self.error = said
                self.say(error=said)


class AutoIndex(Lane):
    """The I/O around decide(): one look() at a time, from one thread."""

    def __init__(self, root: str) -> None:
        super().__init__(root)
        self.parts = Parts(self.root)   # its own, for the server's requests renew the listing of theirs
        self.ended = threading.Event()   # an index of ours has: its texts want their vectors
        self._beside: tuple[object, list[str]] = (None, [])

    def locked(self) -> bool:
        """Whether an index runs now, whoever started it: a person, an older client's import, a server that is gone. The
        lock knows (cli.py, `index`); a pid in the log may be another process by now. It is let go again at once."""
        from .fts import lock_dir
        try:
            with open(os.path.join(lock_dir(self.root), ".lock")) as f:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except FileNotFoundError:   # never indexed
            pass
        return False

    def beside(self, events: list[Json]) -> list[str]:
        """What the pushes since the last index brought that has no month (fts.unseen); looked at once after each push."""
        came = [e for e in since_index(events)[1] if e.get("state") in ("done", "error")]
        if not came:
            return []
        key = (len(came), came[-1]["job"])
        if self._beside[0] != key:
            from .fts import unseen
            self._beside = key, unseen(self.root)
        return self._beside[1]

    def look(self, now: float | None = None, own: bool = False) -> bool:
        """One look, and the index when it is time for one. True when it ran."""
        now = time.time() if now is None else now
        self.said = self.lane()   # another server on this store may have written its pid there, and be gone
        stale, events = self.parts.stale(), self.events()
        begun = open_index(events)
        also = [] if stale or begun else self.beside(events)
        if not (stale or begun or also):
            self.fails, self.error = 0, None   # also when somebody else's index did it
            self._held = None
            self.say(loop=os.getpid(), also=[], held=None, since=None, next_at=None, worker=None, error=None, fails=0)
            return False
        plan = decide(True, events, now, Q.every(), self.fails, self.tried)
        self.say(loop=os.getpid(), also=also, since=self.said.get("since") or Q.utc(now), error=self.error,
                 next_at=Q.utc(plan) if isinstance(plan, float) else None)
        if plan != NOW:
            return False
        if self.locked():   # what waits may be gone when that one is done: look again then
            self.say(worker=(begun or {}).get("pid"))
            return False
        if self.held(now):
            return False
        self.run(stale)
        return True

    def sigs(self, months: list[str]) -> dict[str, FileSig]:
        return {m: self.parts.file_sig(m) for m in months}

    def run(self, stale: list[str]) -> None:
        """One index, to its end."""
        before, start = self.sigs(stale), time.time()
        self.fails, self.tried, self.error = self.fails + 1, start, None
        self.say(fails=self.fails, tried=Q.utc(start))
        rc, text = self.work(command(self.root))
        end = time.time()
        self.tried, self.error = end, why(rc, text) if rc else None
        if not rc:
            left = self.parts.stale()
            if left and self.sigs(left) == {m: before.get(m) for m in left}:   # or it would run again in every look
                self.error = f"the index ran, but {', '.join(left)} still differs from its manifest"
        if not self.error:
            self.fails = 0
        self.say(worker=None, last={"at": Q.utc(end), "seconds": round(end - start, 1), "rc": rc}, error=self.error,
                 fails=self.fails, tried=Q.utc(end), **({} if self.error else {"since": None, "also": []}))
        self.ended.set()


def keep_indexed(root: str) -> threading.Thread | None:
    """Start both lanes beside a server, this one and autoembed.py; None where the hub must not index by itself: it is turned off, it is a test
    (RELIC5_WARM=0), or it is a copy of a hub to look at."""
    from .status import copy_of
    if os.environ.get("RELIC5_WARM", "1") == "0" or not Q.on() or copy_of(rfs.root_of(root)) is not None:
        return None
    from .autoembed import AutoEmbed   # here: it is made of this module
    index, embed = AutoIndex(root), AutoEmbed(root)
    embed.wake = index.ended
    threading.Thread(target=embed.loop, name="relic5-auto-embed", daemon=True).start()
    t = threading.Thread(target=index.loop, name="relic5-auto-index", daemon=True)
    t.start()
    return t
