"""fetch.py: the hub takes in a machine that cannot log in to it (#468). `bin/relic5-fetch <store> <machine> ...` runs it.

A push needs a login on the hub. Where only the hub can log in to the other side, it reads parts/<machine>/ of the store
that the machine does push to. The store there is only read; here only that one machine's folder changes:

  1. what differs is copied beside the store (fetch/stage-<machine>/), so nothing half or broken is ever in parts/
  2. a push that ran there meanwhile: the copy is made again, or parts and receipts would not belong together
  3. it is checked: every part opens, the sealed ones are what the machine's receipts.json says, and this hub has no message
     that the other store lacks (that store is behind then, and its months would replace fuller ones)
  4. the folder as it was is kept in fetch/before/ (hard links), and the command that puts it back is printed
  5. the files go in, each by a rename, _versions.json last as in a push. Nothing is deleted

The lines in logs/jobs.jsonl are those of a push: the index waits while one is open (autoindex.decide) and runs after it, and
a fetch that failed is this machine's failed push.
"""
import contextlib, fcntl, hashlib, json, os, re, shlex, shutil, signal, socket, subprocess, sys, time
from collections.abc import Iterator

from . import jobs
from . import store as rfs
from .autoindex import PUSHING, _at
from .parts import MONTH_STREAMS, STREAMS
from .types_ import Json

NAME = re.compile(r"[a-z0-9][a-z0-9-]*")            # as in relic5-push, and no "-n"
HOST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9@._-]*")   # a plain ssh name: never an option of ssh
STORE = re.compile(r"[A-Za-z0-9._/][A-Za-z0-9._/-]*")   # goes through a shell on the other side
SSH = "ssh -o BatchMode=yes -o ConnectTimeout=10"
TRIES = 3
VERSIONS = "_versions.json"
# rsync's own half files (.<name>.<random>) and anything else hidden. Not in config/: a repo's .github/CLAUDE.md is real there
HIDDEN = ["--exclude=/.*"] + [f"--exclude=/{d}/.*" for d in (*STREAMS, "meta", "discord")]


class Stop(Exception):
    """Why a fetch ends here, for a person. rc: 1 it failed, 2 refused, 75 something else is at it: try later."""
    def __init__(self, why: str, rc: int = 1) -> None:
        super().__init__(why)
        self.rc = rc


class Source:
    """The other store: `you@host`, `you@host:folder` (from the login's home, default relic5), or `/a/folder` on this machine."""
    def __init__(self, spec: str) -> None:
        self.host, _, self.store = ("", "", spec) if spec.startswith("/") else spec.partition(":")
        self.store = self.store.rstrip("/") or "relic5"
        if self.host and not (HOST.fullmatch(self.host) and STORE.fullmatch(self.store)):
            raise Stop(f"'{spec}' is no store: give an ssh name, <ssh name>:<folder>, or a folder of this machine that begins with /", 2)
        if not (self.host or spec.startswith("/")):
            raise Stop("which store? An ssh name, or a folder of this machine that begins with /", 2)

    def look(self, m: str) -> tuple[list[str], list[Json]]:
        """(its part files there and its push time, its last push lines): the same twice = nobody pushed in between."""
        sh = (f"cd {shlex.quote(self.store)} && test -d parts/{m} || exit 3; "
              f"cat parts/{m}/{VERSIONS} 2>/dev/null; echo; echo ==; ls -d parts/{m}/*/*.parquet 2>/dev/null; echo; echo ==; "
              f"tail -c {jobs.TAIL} logs/jobs.jsonl 2>/dev/null | grep '\"message\": \"machine {m}\"' | tail -20; true")
        # quoted, for the login shell there reads it first: to zsh `==` is a command, and csh knows no `2>`
        cmd = [*SSH.split(), self.host, "sh -c " + shlex.quote(sh)] if self.host else ["sh", "-c", sh]
        r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode == 3:
            raise Stop(f"{self.host or self.store} holds no parts/{m}", 2)
        if r.returncode:
            raise Stop(f"cannot read the store on {self.host or 'this machine'}: {r.stderr.strip()[-300:] or r.returncode}")
        said = r.stdout.split("\n==\n")
        if len(said) != 3:   # a login that prints something of its own
            raise Stop(f"the answer of {self.host or 'this machine'} cannot be read: {r.stdout[:200]!r}")
        versions, listed, log = said
        lines = []
        for ln in log.splitlines():
            with contextlib.suppress(ValueError):   # the first one may be cut
                e = json.loads(ln)
                if isinstance(e, dict) and e.get("verb") == "push" and isinstance(e.get("job"), str):
                    lines.append(e)
        return [versions, *listed.split()], lines

    def copy(self, m: str, have: str, stage: str) -> str:
        """What differs from `have` in size or time -> stage. -> why it failed, or "". No links and no owners: a file is a file
        of this hub's user."""
        cmd = ["rsync", "-rpt", "--timeout=120", *HIDDEN, f"--compare-dest={have}"]
        cmd += ["-e", SSH, f"{self.host}:{self.store}/parts/{m}/"] if self.host else [f"{self.store}/parts/{m}/"]
        r = subprocess.run([*cmd, stage + "/"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return f"rsync failed (exit {r.returncode}): {' '.join((r.stderr or r.stdout).split())[-300:]}" if r.returncode else ""


def pushing(lines: list[Json]) -> bool:
    """Whether one of these pushes still runs, judged as the index does (autoindex.decide)."""
    for e in {e["job"]: e for e in lines}.values():
        at = _at(e)
        if e.get("state") not in ("done", "error") and at is not None and abs(time.time() - at) < PUSHING and not jobs.died(e):
            return True
    return False


def files(top: str) -> list[str]:
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top) for f in fs)


def check_parts(stage: str, there: dict[str, str]) -> None:
    """Every part that came can be opened, and the sealed ones are byte for byte what the machine holds. there: {part: its file}"""
    import pyarrow.parquet as pq
    for rel in files(stage):
        if rel.endswith(".parquet"):
            try:
                pq.ParquetFile(os.path.join(stage, rel)).close()
            except Exception as ex:   # pyarrow has its own errors beside OSError
                raise Stop(f"a broken copy: {rel} cannot be opened ({type(ex).__name__})")
    receipts = there.get("meta/receipts.json")
    if receipts is None:
        print("receipts   none there (no sealed month yet, or an old relic5-push): the sealed parts are not compared")
        return
    bad, n = [], 0
    try:
        with open(receipts) as f:
            sums = {f"{s}/{mo}.parquet": p["sha256"] for mo, x in json.load(f)["months"].items() for s, p in x["parts"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as ex:
        raise Stop(f"a broken copy: meta/receipts.json cannot be read ({type(ex).__name__})")
    for rel, want in sums.items():
        n += 1
        if rel not in there:
            bad.append(rel)
            continue
        with open(there[rel], "rb") as fb:
            if hashlib.file_digest(fb, "sha256").hexdigest() != want:
                bad.append(rel)
    if bad:
        raise Stop(f"{len(bad)} of {n} sealed parts are not what the machine's receipts say: {', '.join(bad[:5])}")
    print(f"receipts   {n} of {n} sealed parts as the machine holds them")


def check_rows(have: dict[str, str], there: dict[str, str]) -> None:
    """Refuse a store that is behind this hub: a part from it replaces the whole part here. Per stream and not per month, for a
    message can move to another month, and each row once, as the hub folds them: the part it left there stays here. have, there: {part: its file} here, and as it would be."""
    import duckdb
    from .parts import sql_list
    con = duckdb.connect()
    behind = []
    for s in MONTH_STREAMS:
        a, b = ([p for rel, p in d.items() if rel.startswith(s + "/")] for d in (have, there))
        def one(sql: str) -> int:
            try:
                row = con.execute(sql).fetchone()
            except duckdb.Error as ex:
                raise Stop(f"the {s} parts cannot be compared: {str(ex).splitlines()[0][:200]}")
            return int(row[0]) if row else 0
        def of(fs: list[str]) -> str:
            return f"read_parquet({sql_list(fs)}, union_by_name = true)"
        was, now = (one(f"SELECT count(*) FROM (SELECT DISTINCT msgkey, chunk FROM {of(x)})") if x else 0 for x in (a, b))
        old = [p for p in a if p not in b]   # those that stay say nothing new
        only = one(f"SELECT count(*) FROM (SELECT msgkey FROM {of(old)}" + (f" EXCEPT SELECT msgkey FROM {of(b)})" if b else ")")) if old else 0
        if was or now:
            print(f"rows       {s:<8} {was:>12,} -> {now:,}")
        if now < was or only:
            behind.append(f"{s}: {was:,} rows here, {now:,} there, {only:,} messages only here")
    if behind:
        raise Stop("this hub holds rows that the other store does not have (" + "; ".join(behind) + ")", 2)


def check_places(stage: str, target: str) -> None:
    """No file may land outside this machine's folder, through a link that somebody made in it."""
    for rel in files(stage):
        p = os.path.join(target, rel)
        if os.path.realpath(p) != p or os.path.isdir(p):
            raise Stop(f"refuse: {p} is a link or a folder here, not a file", 2)


@contextlib.contextmanager
def only_one(work: str, m: str) -> Iterator[None]:
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, f"{m}.lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(f"another fetch of {m} is running: try later", 75)
        yield


class Fetch:
    """One machine from one store into this hub's."""

    def __init__(self, root: str, src: Source, m: str, dry: bool) -> None:
        self.root, self.src, self.m, self.dry = root, src, m, dry
        self.target = os.path.join(root, "parts", m)
        self.work = os.path.join(root, "fetch")
        self.stage = os.path.join(self.work, f"stage-{m}")
        self.back: str | None = None   # the command, once there is something to put back
        self.job = f"push-{m}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{os.getpid()}"

    def say(self, state: str, **more: object) -> None:
        if not self.dry:   # the message is a push's own, by which the hub knows whose it is (status.py)
            jobs.emit(self.root, {"job": self.job, "verb": "push", "state": state, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "pid": os.getpid(), "host": socket.gethostname(), "message": f"machine {self.m}",
                                  "fetched_from": self.src.host or self.src.store, **more})

    def here(self) -> tuple[list[str], list[Json]]:
        """The same look at this hub, without our own lines: does the machine push here too?"""
        if not os.path.isdir(self.target):
            return [], []
        seen, lines = Source(self.root).look(self.m)
        return seen, [e for e in lines if e["job"] != self.job]

    def clear(self) -> None:
        shutil.rmtree(self.stage, ignore_errors=True)   # ours only: a copy that a killed fetch left, or this one's

    def bring(self) -> dict[str, str]:
        """A whole copy of what differs, into the stage. -> {part file or receipts: where it lies}, as the folder would be."""
        for n in range(TRIES):
            if n:
                print(f"{self.m} pushed there meanwhile: once more")
            before = self.src.look(self.m)
            if not pushing(before[1]):
                self.clear()
                os.makedirs(self.stage)
                failed = self.src.copy(self.m, self.target, self.stage)
                if self.src.look(self.m) == before:
                    if failed:   # not by a push, which can take a file away that rsync was about to send
                        raise Stop(failed)
                    came = set(files(self.stage))
                    names = [p.split("/", 2)[2] for p in before[0][1:]] + ["meta/receipts.json"]
                    at = {rel: os.path.join(self.stage if rel in came else self.target, rel) for rel in names}
                    return {rel: p for rel, p in at.items() if os.path.exists(p)}
            elif n < TRIES - 1:
                time.sleep(float(os.environ.get("RELIC5_FETCH_PAUSE", "10")))
        raise Stop(f"{self.m} keeps pushing to that store: try later", 75)

    def keep(self) -> None:
        """The way back. Hard links: no copy, on any disk, and whole, for every push and fetch puts a new file in the place of the old."""
        kept = os.path.join(self.work, "before", self.job.removeprefix("push-"))
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        q = shlex.quote
        if os.path.isdir(self.target):
            shutil.copytree(self.target, kept, symlinks=True, copy_function=os.link)
            self.back = f"mv {q(self.target)} {q(kept + '.fetched')} && mv {q(kept)} {q(self.target)}"
        else:
            self.back = f"mv {q(self.target)} {q(kept + '.fetched')}"

    def put(self) -> None:
        for rel in sorted(files(self.stage), key=lambda f: (f == VERSIONS, f.split("/")[0] not in STREAMS, f)):   # parts, the rest, the push time
            p = os.path.join(self.target, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            os.replace(os.path.join(self.stage, rel), p)

    def steps(self) -> int:
        """-> bytes that came."""
        was = self.here()
        if pushing(was[1]):
            raise Stop(f"{self.m} is pushing to this hub itself: try later", 75)
        there = self.bring()
        came = files(self.stage)
        size = sum(os.path.getsize(os.path.join(self.stage, f)) for f in came)
        have = {p.split("/", 2)[2]: os.path.join(self.root, p) for p in was[0][1:]}
        check_parts(self.stage, there)
        check_rows(have, there)
        check_places(self.stage, self.target)
        print(f"{'would come' if self.dry else 'new'}{'' if self.dry else '       '} {len(came)} files, {size:,} bytes")
        if self.dry or not came:
            return size
        self.say("progress")   # a new time: the index believes a start for 10 minutes only, and the copy may have taken them
        if self.here() != was:
            raise Stop(f"{self.m} pushed to this hub itself meanwhile: nothing was put in", 75)
        self.keep()
        self.put()
        return size

    def run(self) -> None:
        t0 = time.time()
        with only_one(self.work, self.m):
            self.say("start")
            try:
                size = self.steps()
            except BaseException as ex:   # also Ctrl-C and a kill: an open line would hold the index up
                self.say("error", rc=ex.rc if isinstance(ex, Stop) else 1, error=(str(ex) or type(ex).__name__)[:400])
                raise
            finally:
                self.clear()
                if self.back:
                    print(f"way back   {self.back}")
            self.say("done", rc=0, done=size, unit="bytes")
        print(f"fetch {self.m}: ok, {time.time() - t0:.0f}s" + (" (dry run, nothing changed)" if self.dry else ""))


def main(args: list[str]) -> int:
    dry = "-n" in args[:1]
    spec, names = (args[dry:] or [""])[0], list(dict.fromkeys(args[dry + 1:]))
    if not names or spec.startswith("-"):
        print("usage: relic5-fetch [-n] <ssh name>[:<store folder>] | /<store folder>  <machine> [<machine> ...]", file=sys.stderr)
        return 2
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so that the last line is written
    try:   # all that can be refused at once is, before the first machine changes
        src, home = Source(spec), rfs.root_of(os.environ.get("RELIC5_ROOT") or "~/relic5")
        if rfs.is_s3(home):
            raise Stop("this hub's store is a bucket: a fetch needs one on a disk", 2)
        root = os.path.realpath(os.path.expanduser(home))
        if not os.path.isdir(os.path.join(root, "parts")):
            raise Stop(f"no store at {root}: run this on the hub (RELIC5_ROOT names another folder)", 2)
        if not src.host and os.path.realpath(src.store) == root:
            raise Stop("that is this hub's own store", 2)
        for m in names:
            p = os.path.join(root, "parts", m)
            if not NAME.fullmatch(m):
                raise Stop(f"bad machine name: '{m}'", 2)
            if os.path.realpath(p) != p:
                raise Stop(f"refuse: {p} resolves to {os.path.realpath(p)}", 2)
            if not os.path.isdir(p) and not os.environ.get("RELIC5_NEW_MACHINE"):
                raise Stop(f"this hub has no machine '{m}' yet: RELIC5_NEW_MACHINE=1 starts a new one on purpose", 2)
            src.look(m)
    except Stop as ex:
        print(f"relic5-fetch: {ex}; nothing was changed", file=sys.stderr)
        return ex.rc
    rc = 0
    for m in names:
        f = Fetch(root, src, m, dry)
        try:
            f.run()
        except (Stop, OSError, shutil.Error) as ex:
            how = "files may already be in, each of them whole: run it again, or take the way back" if f.back else f"parts/{m} is as it was"
            print(f"relic5-fetch: {m}: {str(ex)[:600]}; {how}", file=sys.stderr)
            rc = rc or (ex.rc if isinstance(ex, Stop) else 1)
        except KeyboardInterrupt:
            return 130
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
