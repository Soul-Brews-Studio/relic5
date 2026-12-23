"""machines.py: what a machine's last push and last sync check say about it today, and which machines come and go (#405).

`parts/<machine>/_sync.json` is the line of that machine's last sync check. Nothing rewrites it while the machine is off:
on 2026-12-23 Home and `relic5 doctor` still showed mba's MISMATCH of 2026-12-10 and white's of 2026-11-28 as failures.
So the hub judges every machine once, here (`freshness.machines[m].state` of /api/status), and the Home page, the
doctor, the TUI and the hub's warnings only word it:

  mismatch   the last check found a difference, within a week, and no push came after it: the only red one
  away       an occasional machine with no push for a week. Never a problem: no warning, its older tools are not held
             against the other machines, and the seal-day warning does not name it
  late       any other machine with no push for a week
  stale      the last check found a difference, but it is older than a week, or a push came after it: what it compared is
             not what the hub holds now, and the machine's next import compares again
  ok         pushed within a week
  unknown    no push seen

Occasional machines are the hub's own setting, so nothing changes on the machine: `relic5 occasional mba white` on the
hub, kept in hub.json ({"occasional": ["mba", "white"]}, hubmem.py). docs/MACHINES.md: add, mark, retire a machine.
"""
import os, re
from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from . import hubmem
from . import store as rfs
from .parts import BKK, Parts
from .types_ import Json

WEEK = 7 * 24 * 3600
STAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?")
State = Literal["mismatch", "away", "late", "stale", "ok", "unknown"]


def occasional() -> list[str]:
    """The machines hub.json calls occasional."""
    v = hubmem.read().get("occasional")
    v = [v] if isinstance(v, str) else v
    return sorted({str(m) for m in v}) if isinstance(v, list) else []


def mark(names: Iterable[str], on: bool = True) -> list[str]:
    """Call machines occasional, or take the mark away. -> every occasional machine, as saved."""
    have = set(occasional())
    have = have | set(names) if on else have - set(names)
    hubmem.put("occasional", sorted(have))
    return sorted(have)


def _at(iso: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(iso or "")
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=BKK)


def judge(f: Json, now: float, marked: bool = False) -> tuple[State, bool]:
    """One machine from its freshness (sync, pushed_at, push_age_s) -> (state, its line is an old MISMATCH). marked: it is an
    occasional one. A MISMATCH whose time cannot be read counts as a fresh one."""
    line, age, pushed = f.get("sync") or "", f.get("push_age_s"), _at(f.get("pushed_at"))
    old, bad, stamp = False, "MISMATCH" in line, STAMP.match(line)
    if bad and stamp:
        # the line is in the machine's own clock and names no zone; its last push names it
        ran = datetime.fromisoformat(stamp[0]).replace(tzinfo=pushed.tzinfo if pushed else BKK)
        old = now - ran.timestamp() > WEEK or (pushed is not None and ran < pushed)
    if bad and not old:
        return "mismatch", False
    if age is None:
        return "away" if marked else "unknown", old
    if age > WEEK:
        return "away" if marked else "late", old
    return "stale" if old else "ok", old


def freshness(p: Parts, newest: dict[str, str | None], versions: dict[str, Json], now: float) -> dict[str, Json]:
    """Per machine: newest_ts (its newest row here), pushed_at, both as ages (lag_s, push_age_s), sync (the line of its
    last check, as relic-chain or `relic5 import` sent it) and state; sync_stale and occasional only when they are true.
    An old push is no warning by itself: since 2026-10-26 every machine imports by hand (Nat: "go fully manual, no auto
    import"; docs/IMPORT.md)."""
    def age(iso: str | None) -> int | None:
        t = _at(iso)
        return round(now - t.timestamp()) if t else None
    out: dict[str, Json] = {}
    marked = occasional()
    for m in p.machines():
        pushed = versions.get(m, {}).get("at")
        f = out[m] = {"newest_ts": newest.get(m), "pushed_at": pushed, "lag_s": age(newest.get(m)), "push_age_s": age(pushed)}
        sp = os.path.join(p.dir, m, "_sync.json")
        if rfs.isfile(sp):
            try:
                f["sync"] = rfs.read_json(sp).get("line", "")
            except ValueError:
                pass
        if m.endswith("-import"):   # a one-off push: it never comes back, so there is nothing to judge
            continue
        f["state"], old = judge(f, now, m in marked)
        f |= ({"sync_stale": True} if old else {}) | ({"occasional": True} if m in marked else {})
    return out
