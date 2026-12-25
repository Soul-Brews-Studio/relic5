"""hubmem.py: the hub's DuckDB memory cap, set from the CLI or MCP (issue #306).

Nat, 2026-11-23: "can we make 6g ram config can config from cli or mcp?" The hub caps DuckDB at 6 GB (white's hub was
OOM-killed at 24 GB beside an index, 2026-10-25), and `relic5 skills --ai` hit that cap once (#305). Until now the only
knob was RELIC5_DUCK_MEM in the environment of `relic5 serve`.

At start, the first of:  `relic5 serve --duck-mem 8GB`  ·  RELIC5_DUCK_MEM  ·  ~/.config/relic5/hub.json
{"duck_mem": "8GB"} (RELIC5_HUB_CONFIG)  ·  6GB. The same file holds the hub's other settings: the occasional machines
and the streams a machine leaves out on purpose (machines.py, #405, #467), and "index_free", the memory that has to be free before the hub indexes by itself (index_free below).

While it runs: `relic5 duck-mem` reads it, `relic5 duck-mem 8GB` sets it on the live connection (DuckDB's SET
memory_limit, no restart) and saves it in hub.json so the next start keeps it; MCP relic_hub_memory does the same.
Reading is open to every door; a change only from a tokenless door (the hub's own loopback or Nat's tailnet), as token
admin: a client token never resizes the hub.
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from typing import Any

from .types_ import Json

DEFAULT = "6GB"
CONFIG = os.path.expanduser(os.environ.get("RELIC5_HUB_CONFIG", "~/.config/relic5/hub.json"))
SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(MB|GB|TB|MiB|GiB|TiB)\s*$", re.IGNORECASE)
UNIT = {"mb": 2**20, "mib": 2**20, "gb": 2**30, "gib": 2**30, "tb": 2**40, "tib": 2**40}
LOW, HIGH = 512 * 2**20, 512 * 2**30   # below 512 MB the hub cannot answer a search; above 512 GB is a typo


def for_index() -> str:
    """DuckDB's cap for one `relic5 index` run: RELIC5_DUCK_MEM, else 8 GB and at most a quarter of the machine's memory,
    for a hub is not alone on it (#426). What does not fit goes to a temp folder."""
    if v := os.environ.get("RELIC5_DUCK_MEM"):
        return v
    quarter = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 4
    return f"{min(8 * 10**9, quarter) // 10**6}MB"


def index_free() -> int | None:
    """How much memory a machine that does other work too wants to have free before the hub indexes by itself, in bytes:
    RELIC5_AUTO_INDEX_FREE, else hub.json {"index_free": "6GB"}; None: the hub does not ask (#442)."""
    v = os.environ.get("RELIC5_AUTO_INDEX_FREE") or read().get("index_free")
    m = SIZE.match(v) if isinstance(v, str) else None
    return int(float(m.group(1)) * UNIT[m.group(2).lower()]) if m else None


def available() -> int | None:
    """The memory that a new process can have before the machine swaps, in bytes: Linux's MemAvailable, on macOS the
    kernel's own level (`memory_pressure` shows it). None where nobody says."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.memorystatus_level", "hw.memsize"], capture_output=True, text=True, timeout=10)
            level, size = map(int, out.stdout.split())
            return size * level // 100
        with open("/proc/meminfo") as f:
            return next(int(ln.split()[1]) * 1024 for ln in f if ln.startswith("MemAvailable:"))
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
        return None


def parse(v: str) -> str:
    """'8GB', '8 gb', '7.5GiB' -> DuckDB's form ('8GB'); anything else, or outside 512 MB .. 512 GB, is a ValueError.
    The value goes into a SET statement, so only this shape ever reaches SQL."""
    m = SIZE.match(v or "")
    if not m:
        raise ValueError(f"memory size like 6GB, 8GB or 12GiB, not {v!r}")
    n, unit = float(m.group(1)), m.group(2)
    size = n * UNIT[unit.lower()]
    if not LOW <= size <= HIGH:
        raise ValueError(f"{v} is outside 512MB .. 512GB")
    num = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1)
    return f"{num}{unit.upper().replace('IB', 'iB')}"


def read(strict: bool = False) -> Json:
    """hub.json, the hub's own settings; {} without one. A file that is no JSON object is {} too, or, before a write
    (strict), a ValueError: writing over it would lose every setting in it."""
    try:
        with open(CONFIG) as f:
            c = json.load(f)
        if isinstance(c, dict):
            return c
        why = "not a JSON object"
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        why = str(ex)
    if strict:
        raise ValueError(f"{CONFIG} cannot be read ({why}): put it right first, it holds the hub's settings")
    return {}


def saved() -> str | None:
    v = read().get("duck_mem")
    return v if isinstance(v, str) else None


def change_saved(key: str, change: Callable[[Any], str | list[str]]) -> None:
    """Save one setting in hub.json, made from the one saved now (None without one); the others stay as they are. One
    writer at a time, from the read to the rename: two commands at once lost one of the two changes, or the whole file."""
    folder = os.path.dirname(os.path.abspath(CONFIG))
    os.makedirs(folder, exist_ok=True)
    lock = os.open(folder, os.O_RDONLY)   # the folder itself, so no lock file stays behind; it goes with the process
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        c = read(strict=True)
        c[key] = change(c.get(key))
        fd, tmp = tempfile.mkstemp(dir=folder, prefix="hub.json.")   # 0600
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(c, f, indent=1)
            os.replace(tmp, CONFIG)
        except BaseException:
            os.unlink(tmp)
            raise
    finally:
        os.close(lock)


def put(key: str, value: str | list[str]) -> None:
    change_saved(key, lambda _: value)


def at_start(flag: str | None = None) -> tuple[str, str]:
    """(value, where it came from) for `relic5 serve`: the flag, the environment, hub.json, then the default."""
    for v, src in ((flag, "--duck-mem"), (os.environ.get("RELIC5_DUCK_MEM"), "RELIC5_DUCK_MEM"), (saved(), CONFIG)):
        if v:
            return parse(v), src
    return DEFAULT, "default"


def current(con: Any) -> str:
    row = con.cursor().execute("SELECT current_setting('memory_limit')").fetchone()
    return str(row[0]) if row else "?"


def tokenless(door: str | None) -> bool:
    """The hub's own loopback or Nat's tailnet: the doors that need no token (doors.py), and the only ones that may
    change the hub itself. A token or an OAuth grant may read, never resize."""
    return bool(door) and str(door).startswith(("loopback", "tailnet:"))


def status(con: Any) -> Json:
    return {"memory_limit": current(con), "saved": saved(), "default": DEFAULT, "config": CONFIG,
            "env": os.environ.get("RELIC5_DUCK_MEM")}


def change(con: Any, value: str, door: str | None, persist: bool = True) -> Json:
    """SET memory_limit on the live connection (no restart), and save it for the next start unless persist=False."""
    if not tokenless(door):
        raise PermissionError("the hub's memory is changed from the hub itself or Nat's tailnet, not with a token")
    v = parse(value)
    if persist:
        read(strict=True)   # refuse before the change, not after half of it
    before = current(con)
    con.cursor().execute(f"SET memory_limit = '{v}'")   # v matched SIZE: digits, a dot, a unit, nothing else
    if persist:
        put("duck_mem", v)
    return status(con) | {"before": before, "set": v, "persisted": persist}
