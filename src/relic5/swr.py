"""swr.py: stale-while-revalidate for the hub's heavy GET answers (2026-10-25: /api/sessions p50 1.3 s, p95 7.2 s,
/api/status 1.2 s, /api/memory 4.5 s, measured in perf.py; every page reads sessions and status).

get(key, ttl, fn): a fresh answer comes from memory; a stale one comes from memory at once while one thread
recomputes it; a missing one is computed, once, however many requests ask at the same time. RELIC5_SWR=0 turns it
off (every call computes).

An old answer says so (#529: one call got a list that ended nine days before, and nothing told it):

  AGES       the hub puts an empty list here for each request; get adds the age of every answer it gives, in seconds, and the
             hub sends the oldest as the header `Age`. A list, because a route runs in a thread with a copy of the context:
             what it sets there is not seen outside, what it adds to the list is.
  max_age()  an answer this old counts as missing: computed first, then given. RELIC5_SWR_MAX_AGE in seconds, an hour without
             it. That is twelve times the longest ttl (300 s), so whoever asks now and then still gets the answer at once; the
             first one after a quiet hour waits as after a start of the hub (seconds, for the slowest routes).
"""
import contextvars, os, threading, time
from collections.abc import Callable
from typing import Any

_VAL: dict[str, tuple[float, Any]] = {}
_BUSY: dict[str, threading.Event] = {}
_LOCK = threading.Lock()
MAX = 512
MAX_AGE_S = 3600.0
ERROR_S = 5.0
AGES: "contextvars.ContextVar[list[float] | None]" = contextvars.ContextVar("relic5_ages", default=None)
STATS = {"hit": 0, "stale": 0, "miss": 0}


def max_age() -> float:
    try:
        return float(os.environ.get("RELIC5_SWR_MAX_AGE") or MAX_AGE_S)
    except ValueError:
        return MAX_AGE_S


def _told(v: Any, age: float = 0.0) -> Any:
    """The answer, its age noted for the request that asked."""
    ages = AGES.get()
    if ages is not None:
        ages.append(max(age, 0.0))   # the clock may have been set back
    return v


def _failed(v: Any) -> bool:
    """An error, as a route answers it (a status of 400 or more) or a tool (ok, answer)."""
    return getattr(v, "status_code", 200) >= 400 or (isinstance(v, tuple) and len(v) == 2 and v[0] is False)


def _compute(key: str, fn: Callable[[], Any], ev: threading.Event) -> Any:
    try:
        v = fn()
        with _LOCK:
            if _failed(v) and (old := _VAL.get(key)) and not _failed(old[1]):
                return v      # an error does not take the place of an answer
            _VAL[key] = (time.time(), v)
            if len(_VAL) > MAX:   # the oldest out
                for k in sorted(_VAL, key=lambda k: _VAL[k][0])[: len(_VAL) - MAX]:
                    del _VAL[k]
        return v
    finally:
        with _LOCK:
            _BUSY.pop(key, None)
        ev.set()


def get(key: str, ttl: float, fn: Callable[[], Any]) -> Any:
    if os.environ.get("RELIC5_SWR", "1") == "0":
        return _told(fn())
    oldest = max_age()
    with _LOCK:
        have = _VAL.get(key)
        # an error counts for a few seconds: "no vectors on the hub yet" stayed on the Map for minutes after they had come
        if have and _failed(have[1]):
            oldest = min(oldest, ERROR_S)
        busy = _BUSY.get(key)
        age = time.time() - have[0] if have else 0.0
        if have and age < min(ttl, oldest):
            STATS["hit"] += 1
            return _told(have[1], age)
        if have and age < oldest:
            STATS["stale"] += 1
            if not busy:
                ev = _BUSY[key] = threading.Event()
                threading.Thread(target=_compute, args=(key, fn, ev), name="relic5-swr", daemon=True).start()
            return _told(have[1], age)
        STATS["miss"] += 1
        if busy:
            wait = busy
        else:
            ev = _BUSY[key] = threading.Event()
            wait = None
    if wait is not None:
        wait.wait(120)
        with _LOCK:
            now = _VAL.get(key)
        # the same one as before: whoever computed it failed or is not done, and what is there is still missing or too old
        return _told(now[1], time.time() - now[0]) if now and now is not have else _told(fn())
    return _told(_compute(key, fn, ev))


def clear() -> None:
    with _LOCK:
        _VAL.clear()
