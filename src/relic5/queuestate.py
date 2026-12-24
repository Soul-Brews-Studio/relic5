"""queuestate.py: what the hub still has to do by itself, as `/api/status` says it under `queue` (#442).

The two queues are not lists of their own. What waits is read off the store: months whose parts differ from their manifest
(Parts.stale) and texts without a vector (vec.missing), so a restart loses nothing. This file only remembers what the store
cannot tell: whether the hub's loops are on, when one last ran, how long that took, what went wrong, when it goes on.

  <root>/logs/queue.json    {"index": {...}, "embed": {...}}     (an S3 root: in the hub machine's own cache folder)

Written by the loops only (note), read by status (view). A lane's fields, all optional:
  loop      pid of the server whose loop looks after this lane; it says so once, when it starts
  worker    pid of the run going on now; None when none is
  also      (index) what waits beside the months: memory, config, git, discord, vault (fts.unseen)
  since     when the loop first saw what waits now        next_at   when it goes on, when that is not at once
  last      {"at", "seconds", "rc"}, for embed also "texts"
  error     one sentence for a person, None after a good run       embedder  (embed) the name of the one in use
  held      why a run that is due does not begin yet: too little memory is free (Lane.held)
  failed    (embed) texts that the embedder could not do; they do not count as waiting (autoembed.py)
Times are UTC, like the jobs' (2026-12-24T09:25:51Z).
"""
import fcntl, os, threading, time

from . import store as rfs
from .jobs import _alive
from .types_ import Json

LANES = ("index", "embed")
_lock = threading.Lock()


def on() -> bool:
    """Whether the hub may index and embed by itself; RELIC5_AUTO_INDEX=0 turns it off."""
    return os.environ.get("RELIC5_AUTO_INDEX", "1") != "0"


def every() -> float:
    """Seconds between two indexes for what a lazy push brings (the 5-minute send): RELIC5_AUTO_INDEX_EVERY, an hour by
    default, for one run writes the whole open month anew, 1.7 GB with its vectors on a store of 1.6 million texts."""
    try:
        return max(0.0, float(os.environ.get("RELIC5_AUTO_INDEX_EVERY") or 3600))
    except ValueError:
        return 3600.0


def utc(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def path(root: str) -> str:
    root = rfs.root_of(root)
    return os.path.join(rfs.cache_dir(root, "logs") if rfs.is_s3(root) else os.path.join(root, "logs"), "queue.json")


def read(root: str) -> Json:
    """The file as it is; {} without one, or when it is no JSON object."""
    try:
        d = rfs.read_json(path(root))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def note(root: str, lane: str, **fields: object) -> None:
    """Set some fields of one lane; the others stay. Safe from several threads and processes at once."""
    if lane not in LANES:
        raise ValueError(f"no lane {lane!r}, only {', '.join(LANES)}")
    p = path(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with _lock, open(p + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = read(root)
        d[lane] = {**(d.get(lane) or {}), **fields}
        rfs.write_json(p, d, indent=1)


def _pid(v: object) -> bool:
    return isinstance(v, int) and v > 0 and _alive(v)


def view(root: str, months: list[str], pending: int) -> Json:
    """`queue` of /api/status, always with every key. months: what Parts.stale() says; pending: texts without a vector.
    `auto` is true only while a running server looks after the index by itself: a client that sees it may leave after its
    push (#446), so a hub without the loop must never say it. An error counts only then, too: without the loop nobody would
    take an old one away."""
    d = read(root)
    i, e = (d.get(k) or {} for k in LANES)
    auto = on() and _pid(i.get("loop"))
    also = i.get("also") if auto and isinstance(i.get("also"), list) else []
    error = i.get("error")
    if not error and i.get("fails") and isinstance(i.get("worker"), int) and not _pid(i["worker"]):
        # its server went with it, maybe between the manifests and the search tables: then no month waits, and the counts are new
        error = "the last index was stopped before its end; the hub does it again by itself"
    failed = min(e["failed"], pending) if isinstance(e.get("failed"), int) else 0
    pending -= failed
    return {"auto": auto,
            "index": {"months": months, "also": also, "since": i.get("since") if months or also else None, "running": _pid(i.get("worker")),
                      "next_at": i.get("next_at") if months or also else None, "last": i.get("last"), "error": error if auto else None,
                      "held": i.get("held") if auto and (months or also) else None},
            "embed": {"pending": pending, "failed": failed, "embedder": e.get("embedder"), "running": _pid(e.get("worker")),
                      "next_at": e.get("next_at") if pending else None, "last": e.get("last"), "error": e.get("error") if auto else None,
                      "held": e.get("held") if auto and pending else None}}
