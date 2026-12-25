"""machinelinks.py: the machines that keep a line open to the hub, and the calls that go down it (#473, docs/SYNC.md).

  POST /api/link    a machine asks "anything for me?", and the hub holds the question for up to 55 seconds
  POST /api/sync    somebody on the hub calls machines: the question each of them holds comes back with "import"
  GET  /api/links   who is registered, who is here, what became of the last call

Nothing listens on a machine, and a call is no command: no path, no argument, only the word "import".

  ~/.config/relic5/links.json (0600, beside tokens.json; RELIC5_LINKS_JSON)   {machine: {since, last_seen, app, os, sends, token, call}}

Written when a machine registers, when a call changes and every ten minutes, never for a mere question. Who waits now is in
memory only. The routes in api.py run on the server's one event loop and nobody else comes here, so there is no lock.
"""
import asyncio, calendar, contextlib, math, os, re, secrets, sys, time
from collections.abc import Awaitable, Callable
from typing import Any

from . import jobs
from . import store as rfs
from .types_ import Json

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")   # a machine's name as relic5-push takes it
MACHINES, BODY = 64, 8192
WAIT, LONGEST = 25, 55     # seconds a question is held: what a machine is told to ask for, and the most it gets
ASKED, SPOKE = 40, 120     # a machine is here when it asked so many seconds ago, or spoke of a running call
TAKE, SILENT = 60, 900     # a call that nobody takes is over after the one, a running one without a word after the other
LOG = 300                  # a line in the job log at least this often: jobs.read believes a job that says nothing for 10 minutes
WORDS = 50                 # so many changes of what a machine says of one call go to the job log: more would push the hub's own failures out of it
KEEP = 600                 # when each machine was last seen is on the disk at least this often, for a hub that is killed
YOUNG = 120                # a call has its 60 seconds again when the hub starts anew, but it is never handed out later than this
STALE = 3600               # a call that runs, says the file, but whose machine was not here for so long is over
MUTE = "no word for 15 minutes"   # how the hub itself ends a running call: the only `failed` after which a machine is still heard
OPEN = ("waiting", "running")
FIELDS = ("since", "last_seen", "app", "os", "sends", "token")
CALL = ("id", "state", "by", "at", "taken_at", "ended_at", "step", "rc", "line")


def now() -> float:
    return time.time()


def tick() -> float:
    """For how long something takes: this clock is never set back."""
    return time.monotonic()


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def epoch(s: object) -> float:
    try:
        return calendar.timegm(time.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return 0.0


def clean(v: object, most: int) -> str | None:
    """What a machine says about itself, as one short line: no control characters, no line breaks."""
    return " ".join("".join(c if c.isprintable() else " " for c in v).split())[:most] or None if isinstance(v, str) else None


def seconds(v: object) -> float:
    """How long a question may be held. The order in max() is for NaN, which is neither more nor less than 0."""
    return min(LONGEST, max(0, v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else WAIT


def speaks(door: str, machine: str, hub: str) -> bool:
    """Whether who came in through this door is that machine: its own token, its own tailnet node, or the hub's machine itself."""
    kind, _, name = door.partition(":")
    return (kind == "token" and name in (machine, f"{machine}-cli", f"{machine}-link")) \
        or (kind == "tailnet" and name == machine) or (door == "loopback" and machine == hub)


def may_call(door: str, hub: str) -> bool:
    """A call makes another machine work: only the hub's own machine may do that, or the owner in person."""
    return door == "loopback" or door.startswith(("tailnet:", "passkey:")) or speaks(door, hub, hub)


def place() -> str:
    beside = os.path.dirname(os.path.expanduser(os.environ.get("RELIC5_TOKENS_JSON", "~/.config/relic5/tokens.json")))
    return os.path.abspath(os.path.expanduser(os.environ.get("RELIC5_LINKS_JSON") or os.path.join(beside, "links.json")))


def load(path: str) -> dict[str, Json]:
    """The file as the last hub left it. One that cannot be read is begun anew: the machines register again by themselves."""
    try:
        kept = rfs.read_json(path)
    except (OSError, ValueError):
        return {}
    out: dict[str, Json] = {}
    for m, r in kept.items() if isinstance(kept, dict) else ():
        if NAME.fullmatch(m) and isinstance(r, dict):
            c = r.get("call")
            if not (isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("state"), str)):
                c = None
            c = c and {k: c.get(k) for k in CALL}
            if c and c["state"] == "running" and now() - epoch(r.get("last_seen")) > STALE:
                c.update(state="failed", line=MUTE, ended_at=r.get("last_seen"))
            out[m] = {k: r.get(k) for k in FIELDS} | {"call": c}
    return out


class Links:
    def __init__(self, root: str) -> None:
        self.root, self.path = root, place()
        self.machines = load(self.path)
        self.held: dict[str, asyncio.Future[bool]] = {}   # the question a machine waits with: True is news, False a newer question
        self.due: dict[str, float] = {}      # until when its open call has to be taken, or something said about it (tick)
        self.logged: dict[str, float] = {}   # when that last went to the job log (tick)
        self.words: dict[str, int] = {}      # how often it changed its word on this call
        self.timer: asyncio.TimerHandle | None = None
        self.closing = False
        self.saved = tick()
        self.kept = True

    def save(self) -> None:
        self.saved = tick()
        try:
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            rfs.write_json(self.path, self.machines, 0o600, indent=1)
            self.kept = True
        except OSError as e:   # a full disk or a read-only folder: all of it still works until a restart
            if self.kept:
                print(f"relic5: {self.path} cannot be written ({e.strerror}): a hub that starts anew knows its machines and calls as this file has them now", file=sys.stderr, flush=True)
            self.kept = False

    def here(self, m: str) -> bool:
        r = self.machines[m]
        most = SPOKE if r["call"] and r["call"]["state"] == "running" else ASKED
        return m in self.held or now() - epoch(r["last_seen"]) < most

    def view(self) -> list[Json]:
        self.sweep()
        return [{"machine": m, "online": self.here(m), **r, "last_seen": iso(now()) if m in self.held else r["last_seen"]}
                for m, r in sorted(self.machines.items())]

    # ---- what a machine says ----
    def register(self, m: str, body: Json, token: str | None) -> bool:
        """Who it is, and that it is here. False: this hub has as many machines as it takes."""
        new = {"app": clean(body.get("app"), 40), "os": clean(body.get("os"), 60), "sends": "own" if body.get("sends") == "own" else "hub", "token": token}
        if m not in self.machines:
            if len(self.machines) >= MACHINES:
                return False
            self.machines[m] = {**dict.fromkeys(FIELDS), "call": None}
        r = self.machines[m]
        if not self.here(m):
            r["since"] = iso(now())   # it comes, or comes back: since when it is here
        r["last_seen"] = iso(now())
        if any(r[k] != v for k, v in new.items()) or tick() - self.saved > KEEP:
            r.update(new)
            self.save()
        return True

    def word(self, m: str, said: object) -> None:
        """How its call goes. The first word is what takes the call: an answer that a sleeping laptop never read has taken nothing.
        A word counts too when the call was given up here meanwhile (missed, or silent for too long). After an end that the machine said
        itself none does: a word that a hub in trouble reads late would open the call again, and no new one gets through beside it."""
        c = self.machines[m]["call"]
        if not c or not isinstance(said, dict) or said.get("call") != c["id"] or said.get("state") not in ("running", "done", "failed") \
                or c["state"] == "done" or (c["state"] == "failed" and c["line"] != MUTE):
            return
        self.due[m] = tick() + SILENT
        rc = said.get("rc")
        new = {"state": said["state"], "step": clean(said.get("step"), 20), "line": clean(said.get("line"), 200),
               "rc": rc if isinstance(rc, int) and not isinstance(rc, bool) and abs(rc) < 1000 else None}
        if any(c[k] != v for k, v in new.items()):
            c.update(new, taken_at=c["taken_at"] or iso(now()), ended_at=None if new["state"] == "running" else iso(now()))
            self.save()
            self.words[m] = self.words.get(m, 0) + 1
            if self.words[m] <= WORDS or new["state"] != "running":   # its end always: it says that once
                self.log(m)
        elif c["state"] == "running" and tick() - self.logged.get(m, -math.inf) > LOG:
            self.log(m)

    async def ask(self, m: str, wait: float, hangs_up: Callable[[], Awaitable[object]]) -> Json:
        """The answer to a question: at once when a call waits, else when one comes, or nothing after `wait` seconds. One that is not
        held (wait 0: a machine that only says how it goes) leaves the held one alone."""
        self.sweep()
        r = self.machines[m]
        if wait and not self.closing and not (r["call"] and r["call"]["state"] == "waiting"):
            news: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            if (older := self.held.get(m)) and not older.done():
                older.set_result(False)
            self.held[m] = news
            gone = asyncio.ensure_future(hangs_up())
            either: set[asyncio.Future[Any]] = {news, gone}
            try:
                await asyncio.wait(either, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if self.held.get(m) is news:
                    del self.held[m]
                left = gone.done()
                gone.cancel()
            if news.done() and not news.result():
                return {"call": None, "again": False}
            if not left:
                r["last_seen"] = iso(now())
        c = r["call"]
        return {"call": {"id": c["id"], "do": "import", "by": c["by"], "at": c["at"]}} if c and c["state"] == "waiting" else {"call": None, "wait": WAIT}

    # ---- what somebody on the hub wants ----
    def call(self, m: str, by: str) -> tuple[str | None, str]:
        """-> (the id of its call, ""), or (None, why not). A machine that is not here is not called later either: an import that
        begins hours after somebody asked is one that nobody expects."""
        self.sweep()
        r = self.machines.get(m)
        if r is None:
            return None, "not registered here: `relic5 link` never ran there"
        if r["call"] and r["call"]["state"] in OPEN:
            return r["call"]["id"], ""   # never a second import beside it
        if not self.here(m):
            return None, f"not here, last seen {r['last_seen']}"
        t = now()
        r["call"] = {**dict.fromkeys(CALL), "id": f"sync-{m}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime(t))}-{secrets.token_hex(2)}",
                     "state": "waiting", "by": by, "at": iso(t)}
        self.words.pop(m, None)
        self.due[m] = tick() + TAKE
        self.save()
        self.log(m)
        if (held := self.held.get(m)) and not held.done():
            held.set_result(True)
        self.sweep()
        return r["call"]["id"], ""

    def log(self, m: str) -> None:
        """A call is a job like any other (jobs.py). Its host is the machine that works: nothing of this hub does, so there is no pid, and a
        page that looks for "the same job, gone well since" looks at that machine. One that nobody took is `missed`, not an error: a
        laptop that sleeps is no fault, and who called it was told."""
        c = self.machines[m]["call"]
        state = {"waiting": "start", "running": "progress", "failed": "error"}.get(c["state"], c["state"])
        ended = {} if c["state"] in OPEN else {"rc": {"done": 0, "missed": None}.get(state, c["rc"] or 1), "line": c["line"]}
        ev = {"job": c["id"], "verb": "sync", "state": state, "at": iso(now()), "host": m, "message": f"machine {m}", "step": c["step"], **ended}
        with contextlib.suppress(OSError):
            jobs.emit(self.root, {k: v for k, v in ev.items() if v is not None})
        self.logged[m] = tick()

    def sweep(self) -> None:
        """Ends the calls that nobody took and those that went silent, and comes back when the next one can run out."""
        t, soon = now(), math.inf
        for m, r in self.machines.items():
            c = r["call"]
            if not c or c["state"] not in OPEN:
                continue
            waits = c["state"] == "waiting"
            # a hub that starts anew: nobody could take a call or say a word while it was away, so both have their time again
            left = self.due.setdefault(m, tick() + (TAKE if waits else SILENT)) - tick()
            if waits:
                left = min(left, epoch(c["at"]) + YOUNG - t)
            if left > 0:
                soon = min(soon, left)
                continue
            c.update(state="missed" if waits else "failed", line=f"nobody took it within {TAKE} s" if waits else MUTE, ended_at=iso(t))
            self.save()
            self.log(m)
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(soon, self.sweep) if soon < math.inf else None

    def close(self) -> None:
        """The server stops: every held question has its answer now, for uvicorn waits for open requests as long as they take."""
        self.closing = True
        for m, q in self.held.items():
            self.machines[m]["last_seen"] = iso(now())
            if not q.done():
                q.set_result(True)
        if self.machines:
            self.save()
