"""machines.py: what a machine's last push and last sync check say about it today, and which machines come and go (#405).

`parts/<machine>/_sync.json` is the line of that machine's last sync check. Nothing rewrites it while the machine is off:
on 2026-12-23 Home and `relic5 doctor` still showed mba's MISMATCH of 2026-12-10 and white's of 2026-11-28 as failures.
So the hub judges every machine once, here (`freshness.machines[m].state` of /api/status), and the Home page, the
doctor, the TUI and the hub's warnings only word it:

  mismatch   the last check found a difference, within a week, and no push came after it: the only red one
  away       an occasional machine with no push for a week, and no check either. Never a problem: no warning about what only
             that machine could put right, its older tools are not held against the others, and the seal-day warning does not
             name it
  late       any other machine with no push for a week. Its check can be newer than that (`partial`): it is there and pushes,
             and no push arrives whole
  stale      the last check found a difference, but it is older than a week, or a push came after it: what it compared is
             not what the hub holds now, and the machine's next import compares again
  ok         pushed within a week
  unknown    no push seen

Occasional machines are the hub's own setting, so nothing changes on the machine: `relic5 occasional mba white` on the
hub, kept in hub.json ({"occasional": ["mba", "white"]}, hubmem.py). docs/MACHINES.md: add, mark, retire a machine.
Beside them, {"streams-off": ["mini:thinking"]}: what a machine does not send on purpose (#467), so no doctor asks for it.
"""
import os, re
from collections.abc import Iterable
from datetime import datetime, tzinfo
from typing import Literal

from . import hubmem
from . import store as rfs
from .parts import BKK, Parts
from .types_ import Json

WEEK = 7 * 24 * 3600
STAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?")
STREAMS = ("text", "thinking", "tools")
State = Literal["mismatch", "away", "late", "stale", "ok", "unknown"]


def _names(v: object) -> list[str]:
    """The names in hub.json; by hand it may also be one string, "mba, white"."""
    v = [v] if isinstance(v, str) else v
    return sorted({m for x in v for m in re.split(r"[,\s]+", str(x)) if m}) if isinstance(v, list) else []


def occasional(strict: bool = False) -> list[str]:
    """The machines hub.json calls occasional. strict: a file that cannot be read is a ValueError, not "none"."""
    return _names(hubmem.read(strict).get("occasional"))


def streams_off(strict: bool = False) -> list[str]:
    """What hub.json says is not sent on purpose, as "machine:stream"."""
    return _names(hubmem.read(strict).get("streams-off"))


def mark(names: Iterable[str], on: bool = True, key: str = "occasional") -> list[str]:
    """Call machines occasional (or, key "streams-off", a machine's streams off on purpose), or take the mark away.
    -> all that have the mark, as saved."""
    these = set(names)
    saved: list[str] = []
    def change(v: object) -> list[str]:
        saved[:] = sorted(set(_names(v)) | these if on else set(_names(v)) - these)
        return saved
    hubmem.change_saved(key, change)
    return saved


def said(line: str) -> tuple[str, str]:
    """A check's line in two parts: when ("12-18 15:50") and what it counted ("mba: text|2  hub: text|1"); "" for a part
    it does not have."""
    stamp = STAMP.match(line)
    return stamp[0][5:16] if stamp else "", re.split(r"\bSYNC (?:OK|MISMATCH)\b", line, maxsplit=1)[-1].strip()


def _at(iso: str | None, zone: tzinfo = BKK) -> datetime | None:
    """A time as written, in `zone` when it names none; None when it is no time (also "2026-02-30")."""
    try:
        t = datetime.fromisoformat(iso or "")
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=zone)


def _ran(f: Json) -> datetime | None:
    """When the last check ran. Its line is in the machine's own clock and names no zone; its last push names it."""
    stamp, pushed = STAMP.match(f.get("sync") or ""), _at(f.get("pushed_at"))
    return _at(stamp[0], (pushed.tzinfo if pushed else None) or BKK) if stamp else None


def partial(f: Json, now: float) -> bool:
    """It checked within a week, and no push arrived whole in that time: it is there, and its pushes lose something."""
    ran, age = _ran(f), f.get("push_age_s")
    return ran is not None and now - ran.timestamp() <= WEEK and (age is None or age > WEEK)


def judge(f: Json, now: float, marked: bool = False) -> tuple[State, bool]:
    """One machine from its freshness (sync, pushed_at, push_age_s) -> (state, its line is an old MISMATCH). marked: it is an
    occasional one. A MISMATCH whose time cannot be read counts as a fresh one."""
    age, pushed, ran = f.get("push_age_s"), _at(f.get("pushed_at")), _ran(f)
    bad = "MISMATCH" in (f.get("sync") or "")
    old = bad and ran is not None and (now - ran.timestamp() > WEEK or (pushed is not None and ran < pushed))
    if bad and not old:
        return "mismatch", False
    if age is not None and age <= WEEK:
        return "stale" if old else "ok", old
    if marked and not partial(f, now):
        return "away", old
    return "unknown" if age is None else "late", old


def freshness(p: Parts, newest: dict[str, str | None], versions: dict[str, Json], now: float) -> dict[str, Json]:
    """Per machine: newest_ts (its newest row here), pushed_at, both as ages (lag_s, push_age_s), sync (the line of its
    last check, as relic-chain or `relic5 import` sent it) and state; sync_stale, occasional and partial only when true,
    streams_off (the streams it leaves out on purpose) only when there are any.
    An old push is no warning by itself: since 2026-10-26 every machine imports by hand (Nat: "go fully manual, no auto
    import"; docs/IMPORT.md)."""
    def age(iso: str | None) -> int | None:
        t = _at(iso)
        return round(now - t.timestamp()) if t else None
    out: dict[str, Json] = {}
    marked, off = occasional(), streams_off()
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
        f |= ({"sync_stale": True} if old else {}) | ({"occasional": True} if m in marked else {}) | \
            ({"partial": True} if partial(f, now) else {}) | ({"streams_off": here} if (here := [s for s in STREAMS if f"{m}:{s}" in off]) else {})
    return out
