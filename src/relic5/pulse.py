"""pulse.py: that somebody asks the hub something, for Ammi's sign in the menu bar (#543).

  GET /api/pulse?after=N&wait=25   -> {"n", "running", "from", "minute"}: answered when there was a question after the N-th, or after
                                      `wait` seconds (25 at most). Without `after`: at once.

  n         questions since the hub started
  running   how many are being answered now
  from      whose the last one was: the name of its door (a machine, a connector)
  minute    how many came in the last 60 s

A question is what a person or an agent wants to know: a search, a message, a session, a tool over MCP. What the pages and Ammi ask by
themselves all the time (status, the job log, the links) is none. It never says what was asked, and nothing of it is written down.
"""
import asyncio, threading, time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager

from .types_ import Json

ROUTES = frozenset("/api/" + x for x in ("search", "show", "session", "conversation", "recap", "handoff", "context", "chain", "at", "arc"))
WAIT_S, LOOK_S = 25.0, 0.2
_lock = threading.Lock()
_n = _running = 0
_from = ""
_times: deque[float] = deque(maxlen=10_000)


def asks(msg: object) -> bool:
    """An MCP message (or a batch) that is a question: a call of a tool, and not the status."""
    if isinstance(msg, list):
        return any(asks(m) for m in msg)
    p = msg.get("params") if isinstance(msg, dict) and msg.get("method") == "tools/call" else None
    return isinstance(p, dict) and p.get("name") != "relic_status"


@contextmanager
def question(door: object) -> Iterator[None]:
    global _n, _running, _from
    with _lock:
        _n, _running, _from = _n + 1, _running + 1, str(door or "").split(":", 1)[-1].removesuffix("-cli").removesuffix("-link")
        _times.append(time.monotonic())
    try:
        yield
    finally:
        with _lock:
            _running -= 1


def now() -> Json:
    with _lock:
        since = time.monotonic() - 60
        while _times and _times[0] < since:
            _times.popleft()
        return {"n": _n, "running": _running, "from": _from, "minute": len(_times)}


async def after(n: int | None, wait: float) -> Json:
    """`n` from before a restart of the hub is another number than the one now: answered at once."""
    end = time.monotonic() + max(0.0, min(wait, WAIT_S))
    while n is not None and n == _n and time.monotonic() < end:
        await asyncio.sleep(LOOK_S)
    return now()
