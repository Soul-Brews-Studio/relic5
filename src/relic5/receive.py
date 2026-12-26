"""receive.py: what a machine's ssh key may do on the hub, when it is not to open a shell (#502). docs/LIMITED-KEYS.md.

  restrict,command="/home/hub/relic5/app/.venv/bin/relic5 receive mymac" ssh-ed25519 AAAA...      in ~/.ssh/authorized_keys

sshd then runs this, whatever the machine asked for, and hands the request over as text in SSH_ORIGINAL_COMMAND. That text is
parsed into words here and never reaches a shell. The machine's name comes from the line above only. What is known:

  HELLO                          who is asked: the first line of every bin/relic5-push, which an ordinary shell understands as well
  mkdir -p <folder>              make a folder of its own, and say where it is
  test -d <folder>               is there such a folder of its own?
  rsync --server ... . <target>  take files, into its own folder or one of its two readings files
  relic5 keep go|dry             put aside what the hub has of the listed sessions (skiplist.py). The question comes as data on stdin
  relic5 job                     one line for the job log, on stdin: read, checked and written anew here
  INDEX, `cat > .../_sync.json`  the two that `relic5 import` says after a push (cli/src/import.rs), compared as a whole

Everything else is refused, exit 3. Three things about rsync, for whoever wants to add an option to the list:

  l, D      are not on it, so no link, pipe or device can be made here. A link to another machine's folder would be a way there:
            for the next rsync, and for the index, which reads every part. So no `-a`; the push sends with -rt
  m         (--prune-empty-dirs) and every --delete make the receiving side read filter rules from the sender. A rule can name a
            file of this disk to read more rules from, and what is no rule is sent back in the error. So the push leaves it out and
            the empty folders are removed here afterwards
  s         lets the real arguments come later, over stdin, past every check
"""
import contextlib, json, os, re, shlex, shutil, socket, subprocess, sys, time
from typing import Any, NoReturn

from . import store as rfs

HELLO = ': relic5 hello; printf "\\nhome=%s\\n" "$HOME"'       # bin/relic5-push has the same line, tests/test_receive.py compares them
INDEX = "~/relic5/app/.venv/bin/relic5 index --wait"           # and cli/src/import.rs this one (HUB_INDEX_DEFAULT)
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")                       # a machine's, by the rule of relic5-push
SAFE = re.compile(r"[\w ./@:=,%+'\"\\-]{1,4096}")              # nothing in it means more to a shell than a space or a quote does
SHORT = re.compile(r"-(?=.)([nrt]*)(?:e[0-9]*\.[0-9A-Za-z.]*)?")     # what follows the e says what rsync 3 can do; it is no option
LONG = re.compile(r"--(?:stats|dirs|timeout=[0-9]{1,5})")      # --dirs: openrsync always says it
LINE = 4096                 # bytes of a job line or a verdict
QUESTION = 256 << 20        # and of the question about the listed sessions: it has an id for each message left out
REFUSED = 3                 # to relic5-push this means: the reason has been said


class Refused(Exception):
    """Not with this key."""


def _int(v: object, most: int) -> bool:
    return type(v) is int and 0 <= v <= most


class Door:
    def __init__(self, machine: str, root: str) -> None:
        self.m = machine
        self.root = os.path.realpath(os.path.expanduser(root))
        self.parts = os.path.realpath(os.path.join(self.root, "parts"))
        self.readings = os.path.realpath(os.path.join(self.root, "readings"))
        self.mine = os.path.join(self.parts, machine)
        self.files = (os.path.join(self.readings, machine + ".jsonl"), os.path.join(self.readings, "sessions", machine + ".jsonl"))

    # ---- where ----

    def place(self, path: str, also: tuple[str, ...] = ()) -> str:
        """The path without a slash at its end, when it is the machine's folder, lies in it, or is one of `also`. No `..`, and no link
        on the way: then what is checked here is what rsync opens. (This key can make no link, so there is none a moment later either.)"""
        q = os.path.normpath(path)
        if not path.startswith("/") or {".", ".."} & set(path.split("/")) or not (q in also or q == self.mine or q.startswith(self.mine + "/")):
            raise Refused(f"this key is for the machine '{self.m}', and that is not a place of its own")
        if os.path.realpath(q) != q:
            raise Refused("a link on the hub leads from there to another place")
        return q

    # ---- the words ----

    def hello(self) -> int:
        """Lines `name=value` that relic5-push reads, the first one as an ordinary shell answers it."""
        from . import __version__
        from .fetch import folding
        from .skiplist import VERSION
        fold = folding(self.root)       # which names are one to this disk (#469)
        names = "exact" if fold is None else "case" if fold("A") == fold("a") else "accents"
        self.place(self.mine)
        for k, v in (("home", os.path.expanduser("~")), ("receive", 1), ("machine", self.m), ("parts", self.parts), ("readings", self.readings),
                     ("skiplist", VERSION), ("names", names), ("version", __version__)):
            print(f"\n{k}={v}" if k == "home" else f"{k}={v}")
        return 0

    def folder(self, path: str, make: bool) -> int:
        d = self.place(path, (self.readings, os.path.join(self.readings, "sessions")))
        if not make:
            return 0 if os.path.isdir(d) else 1
        os.makedirs(d, exist_ok=True)
        print(d)
        return 0

    def rsync(self, words: list[str]) -> int:
        """Take files. The options are the few that relic5-push needs, as rsync 3 (`-rte.iLsfxCIvu --timeout=120 --stats`) and a
        Mac's openrsync (`-r -t --dirs`) write them; the target is checked, and rsync gets it as one argument."""
        if "--sender" in words:
            raise Refused("this key can send files here, and get none")
        if len(words) < 3 or words[-2] != ".":
            raise Refused("rsync has to say where to")
        short = [m for w in words[:-2] if (m := SHORT.fullmatch(w))]
        if odd := [w for w in words[:-2] if not SHORT.fullmatch(w) and not LONG.fullmatch(w)]:
            raise Refused(f"rsync's option {odd[0][:40]} is not one that relic5-push needs")
        dry, path = any("n" in m[1] for m in short), words[-1]
        target = self.place(path, self.files)
        if target in self.files:
            if path != target or os.path.lexists(target) and not os.path.isfile(target):
                raise Refused("the readings are one file")
            if not dry and not os.path.exists(target):       # to a name that is not there yet rsync writes several files as a folder
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with contextlib.suppress(FileExistsError), open(target, "x"):
                    pass
        elif any(os.path.islink(os.path.join(d, n)) for d, dirs, _ in os.walk(target) for n in dirs):     # from before this key was a limited one
            raise Refused("a folder in there is a link to another place on the hub")
        exe = shutil.which("rsync") or next((p for p in ("/usr/bin/rsync", "/opt/homebrew/bin/rsync", "/usr/local/bin/rsync") if os.path.exists(p)), "")
        if not exe:
            raise Refused("there is no rsync on the hub")
        # without RSYNC_PROTECT_ARGS and its like: that one does what the option s does
        rc = subprocess.call([exe, "--server", *words[:-2], ".", target + "/" * path.endswith("/")], env={k: v for k, v in os.environ.items() if not k.startswith("RSYNC_")})
        if not dry and target not in self.files and target != self.mine:
            for d, _, _ in os.walk(target, topdown=False):
                if d != target:
                    with contextlib.suppress(OSError):       # it is not empty
                        os.rmdir(d)
        return rc if rc >= 0 else 128 - rc

    def keep(self, mode: str) -> int:
        """skiplist.py's part on the hub, by the hub's own copy of it. Its question ends up in SQL and in names of files, and it was
        written to be asked by the machine's owner, who had a shell here anyway: so all of it is checked first."""
        from . import skiplist
        raw = sys.stdin.buffer.readline(QUESTION + 1)
        try:
            ask = question(raw)
            for rel in (*ask["files"], "meta/sessions.parquet", "meta/vaults.json"):
                if not rel.startswith("report/"):
                    self.place(os.path.join(self.mine, rel))
            for p in (self.mine, *self.files):
                self.place(p, self.files)
        except Refused as e:
            raise Refused(f"{e}; nothing was sent") from e
        return skiplist.on_hub(json.dumps(ask), self.mine, self.readings, mode)

    def job(self) -> int:
        """A push says how it goes. Which machine it is and what time it is says the hub; so nobody's last push looks newer than it is."""
        e = record({"job", "verb", "state", "at", "pid", "host", "message", "lazy", "rc", "done", "unit"})
        job, host = e.get("job"), e.get("host")
        if not (isinstance(job, str) and re.fullmatch(rf"push-{self.m}-\d{{8}}-\d{{6}}-\d{{1,10}}", job, re.A) and e.get("verb") == "push"
                and e.get("state") in ("start", "done", "error") and _int(e.get("pid"), 1 << 32)
                and isinstance(host, str) and re.fullmatch(r"[\w.-]{1,64}", host, re.A) and e.get("lazy", True) is True
                and _int(e.get("rc", 0), 255) and _int(e.get("done", 0), 1 << 60) and e.get("unit", "bytes") == "bytes"):
            raise Refused(f"that is no line about a push of '{self.m}'")
        if host.split(".")[0].lower() == socket.gethostname().split(".")[0].lower():
            host = host.split(".")[0] + " (its key says so)"         # of its own processes the hub asks whether they live (jobs.py): not of one that a key can name
        from . import jobs
        jobs.emit(self.root, {"job": job, "verb": "push", "state": e["state"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "pid": e["pid"],
                              "host": host, "message": f"machine {self.m}", **{k: e[k] for k in ("lazy", "rc", "done", "unit") if k in e}})
        return 0

    def verdict(self) -> int:
        """The line of the machine's last sync check."""
        e = record({"line", "log"})
        if not all(isinstance(e.get(k), str) for k in ("line", "log")):
            raise Refused("that is no line of a sync check")
        dst = self.place(os.path.join(self.mine, "_sync.json"))
        tmp = os.path.join(self.mine, f"._sync.json.{os.getpid()}")
        with open(tmp, "x", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        os.replace(tmp, dst)
        return 0

    def index(self) -> int:
        """What it prints is about every machine, so it stays here."""
        from .autoindex import command
        rc = subprocess.call(command(self.root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("indexed" if rc == 0 else f"the index on the hub failed (exit {rc}); its job log says why (relic5 log)", file=sys.stdout if rc == 0 else sys.stderr)
        return rc if rc >= 0 else 128 - rc

    def answer(self, request: str) -> int:
        if request == HELLO:
            return self.hello()
        if request == INDEX:
            return self.index()
        if request == f"cat > relic5/parts/{self.m}/_sync.json":
            return self.verdict()
        try:
            words = shlex.split(request) if SAFE.fullmatch(request) else []
        except ValueError:     # a quote without its other half
            words = []
        match words:
            case ["mkdir", "-p", path]:
                return self.folder(path, True)
            case ["test", "-d", path]:
                return self.folder(path, False)
            case ["rsync", "--server", *rest]:
                return self.rsync(rest)
            case ["relic5", "keep", ("go" | "dry") as mode]:
                return self.keep(mode)
            case ["relic5", "job"]:
                return self.job()
        raise Refused("not one of the few things that this key may ask for. (Is this machine's relic5-push older than the hub?)")


def record(known: set[str]) -> dict[str, Any]:
    """One JSON object from stdin, with these fields and no other."""
    raw = sys.stdin.buffer.read(LINE + 1)
    try:
        d = json.loads(raw) if len(raw) <= LINE else None
    except (ValueError, RecursionError):
        d = None
    if not isinstance(d, dict) or set(d) - known:
        raise Refused("that line is too long, or not as relic5 writes it")
    return d


def question(raw: bytes) -> dict[str, Any]:
    """What `skiplist.keep` is asked, when every field is what relic5-push writes there."""
    from .skiplist import is_id
    bad = Refused("the question about the listed sessions is not as relic5-push writes it")
    try:
        ask = json.loads(raw) if len(raw) <= QUESTION else None
    except (ValueError, RecursionError):
        ask = None
    words = ("kids", "lost", "notes", "keys", "forks", "units")
    pairs = ("copies", "seen")

    def strings(v: object, n: int = -1) -> bool:
        return isinstance(v, list) and n in (-1, len(v)) and all(isinstance(x, str) for x in v)
    if (not isinstance(ask, dict) or set(ask) != {"ids", "go", "files", *words, *pairs}
            or not all(strings(ask[k]) for k in words) or not all(isinstance(ask[k], list) and all(strings(x, 2) for x in ask[k]) for k in pairs)
            or not strings(ask["ids"]) or not all(is_id(i) for i in ask["ids"])          # they go into a pattern, and that into SQL
            or not (ask["go"] is None or strings(ask["go"])) or not isinstance(ask["files"], dict)):
        raise bad
    for rel, sig in ask["files"].items():
        if not re.fullmatch(r"(?:text|thinking|tools|vault)/[\w-][\w.-]*\.parquet|meta/sessions\.parquet|report/(?:session-)?readings\.jsonl", rel, re.A) \
                or not isinstance(sig, list) or len(sig) != 2 or not all(type(x) is int for x in sig):
            raise bad
    return ask


def main(args: list[str]) -> NoReturn:
    """relic5 receive <machine> [--root ~/relic5]: only ever out of authorized_keys."""
    from .skiplist import KEPT
    root = os.environ.get("RELIC5_ROOT", "~/relic5")
    if len(args) == 3 and args[1] == "--root":
        root, args = args[2], args[:1]
    if len(args) != 1 or not NAME.fullmatch(args[0]) or args[0].endswith(KEPT) or rfs.is_s3(root):
        sys.exit(print("usage: relic5 receive <machine> [--root ~/relic5], as the command of that machine's key in ~/.ssh/authorized_keys; "
                       "the store is a folder of this disk (docs/LIMITED-KEYS.md)", file=sys.stderr) or 2)
    request = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    try:
        if not request:
            raise Refused(f"no shell with this key: it is for the pushes of the machine '{args[0]}'")
        rc = Door(args[0], root).answer(request)
    except Refused as e:
        print(f"relic5 receive: refused: {e}", file=sys.stderr)
        rc = REFUSED
    except OSError as e:
        print(f"relic5 receive: {type(e).__name__}: {e.strerror}", file=sys.stderr)
        rc = 1
    sys.exit(rc)
