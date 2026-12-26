"""fetch.py: the hub takes in a machine that cannot log in to it (#468). `bin/relic5-fetch <store> <machine> ...` runs it.

A push needs a login on the hub. Where only the hub can log in to the other side, it reads parts/<machine>/ of the store
that the machine does push to. The store there is only read; here only that one machine's folder changes:

  1. what differs is copied beside the store (fetch/stage-<machine>/), so nothing half or broken is ever in parts/
  2. a push that ran there meanwhile: the copy is made again, or parts and receipts would not belong together
  3. it is checked: every part is there and opens, the sealed ones are what the machine's receipts.json says, and this hub has
     no later push of the machine and no message that the other store lacks (that store is behind then, and what it has would
     replace newer notes and fuller months)
  4. the folder as it was is kept in fetch/before/ (hard links), and the command that puts it back is printed
  5. the files go in, each by a rename, _versions.json last as in a push. Nothing is deleted

The lines in logs/jobs.jsonl are those of a push: the index waits while one is open (autoindex.decide) and runs after it, and
a fetch that failed is this machine's failed push.
"""
import contextlib, fcntl, hashlib, json, os, re, shlex, shutil, signal, socket, subprocess, sys, time, unicodedata
from collections.abc import Callable, Iterable, Iterator

from . import jobs, local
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


Seen = tuple[str, dict[str, int], list[Json]]
"""What a look finds of one machine: what its _versions.json says, {part: its bytes}, its last push lines."""


def folding(root: str) -> Callable[[str], str] | None:
    """How the disk of this store compares names; None: byte by byte. A Mac's takes `DustBoy` and `Dustboy` for one name, unless
    it was made to tell them apart, and any Mac's does so with the two ways to write an accent (#469). The store's own `parts` is
    looked up in capitals: nothing is written. NFD + casefold is how APFS compares, tried 2026-12-26."""
    def accents(s: str) -> str:
        return unicodedata.normalize("NFD", s)
    p, other = os.path.join(root, "parts"), os.path.join(root, "PARTS")
    if os.path.exists(other) and os.path.samefile(p, other):
        return lambda s: accents(accents(s).casefold())
    return accents if sys.platform == "darwin" else None


def one_name(names: Iterable[str], fold: Callable[[str], str]) -> list[list[str]]:
    """The names that are one to that disk, together: only those that are more than one."""
    groups: dict[str, list[str]] = {}
    for n in names:
        groups.setdefault(fold(n), []).append(n)
    return [sorted(g) for g in groups.values() if len(g) > 1]


class Source:
    """The other store: `you@host`, `you@host:folder` (from the login's home, default relic5), or `/a/folder` on this machine."""
    def __init__(self, spec: str) -> None:
        self.host, _, self.store = ("", "", spec) if spec.startswith("/") else spec.partition(":")
        self.store = self.store.rstrip("/") or "relic5"
        if self.host and not (HOST.fullmatch(self.host) and STORE.fullmatch(self.store)):
            raise Stop(f"'{spec}' is no store: give an ssh name, <ssh name>:<folder>, or a folder of this machine that begins with /", 2)
        if not (self.host or spec.startswith("/")):
            raise Stop("which store? An ssh name, or a folder of this machine that begins with /", 2)

    def ask(self, sh: str, errors: str = "replace", given: str = "") -> "subprocess.CompletedProcess[str]":
        # quoted, for the login shell there reads it first: to zsh `==` is a command, and csh knows no `2>`
        cmd = [*SSH.split(), self.host, "sh -c " + shlex.quote(sh)] if self.host else ["sh", "-c", sh]
        return subprocess.run(cmd, capture_output=True, text=True, errors=errors, input=given)

    def twins(self, m: str, fold: Callable[[str], str]) -> list[str]:
        """The files that stay there: of those whose names are one on this hub's disk only the newest comes. Without that every fetch
        brought some of them again, for the one here was always the other one of the pair (#469)."""
        def lines(sh: str, given: str = "") -> list[str]:
            r = self.ask(f"cd {shlex.quote(f'{self.store}/parts/{m}')} && {sh}", "surrogateescape", given)
            if r.returncode:
                raise Stop(f"cannot list the files on {self.host or 'this machine'}: {r.stderr.strip()[-300:] or r.returncode}")
            return [ln[2:] for ln in r.stdout.split("\n") if ln.startswith("./")]
        groups = one_name(lines("find . -type f"), fold)
        if not groups:
            return []
        # -t: the newest first, on Linux as on a Mac. Through stdin, for hundreds of names are too long for one argument
        ordered = lines("sh", "".join("ls -t " + " ".join(shlex.quote("./" + n) for n in g) + " || exit\n" for g in groups))
        if len(ordered) != sum(map(len, groups)):
            raise Stop("names of files there cannot be read")
        stay, at = [], 0
        for g in groups:
            stay += ordered[at + 1:at + len(g)]
            at += len(g)
        return stay

    def look(self, m: str) -> Seen:
        sh = (f"cd {shlex.quote(self.store)} && test -d parts/{m} || exit 3; "
              f"cat parts/{m}/{VERSIONS} 2>/dev/null; echo; echo ==; wc -c parts/{m}/*/*.parquet 2>/dev/null; echo; echo ==; "
              f"tail -c {jobs.TAIL} logs/jobs.jsonl 2>/dev/null | grep -a '\"message\": \"machine {m}\"' | tail -20; true")
        # -a: a power loss can leave zero bytes in a log, and grep prints no line of such a file
        r = self.ask(sh)
        if r.returncode == 3:
            raise Stop(f"{self.host or self.store} holds no parts/{m}", 2)
        if r.returncode:
            raise Stop(f"cannot read the store on {self.host or 'this machine'}: {r.stderr.strip()[-300:] or r.returncode}")
        said = r.stdout.split("\n==\n")
        if len(said) != 3:   # a login that prints something of its own
            raise Stop(f"the answer of {self.host or 'this machine'} cannot be read: {r.stdout[:200]!r}")
        versions, listed, log = said
        parts = {}
        for ln in listed.splitlines():
            size, _, name = ln.lstrip().partition(" ")
            if name.startswith("parts/"):   # the last line is the sum
                parts[name.split("/", 2)[2]] = int(size)
        lines = []
        for ln in log.splitlines():
            with contextlib.suppress(ValueError):   # the first one may be cut
                e = json.loads(ln)
                if isinstance(e, dict) and e.get("verb") == "push" and isinstance(e.get("job"), str):
                    lines.append(e)
        return versions, parts, lines

    def copy(self, m: str, have: str, stage: str, stay: Iterable[str] = ()) -> str:
        """What differs from `have` in size or time -> stage, without the files in `stay`. -> why it failed, or "". No links and no owners: a file is a file
        of this hub's user."""
        cmd = ["rsync", "-rpt", "--timeout=120", *HIDDEN, f"--compare-dest={have}"]
        # to rsync a name with one of *?[ in it is a pattern, and only there a backslash is no letter
        cmd += ["--exclude=/" + (re.sub(r"([*?\[\\])", r"\\\1", n) if re.search(r"[*?\[]", n) else n) for n in stay]
        cmd += ["-e", SSH, f"{self.host}:{self.store}/parts/{m}/"] if self.host else [f"{self.store}/parts/{m}/"]
        r = subprocess.run([*cmd, stage + "/"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return f"rsync failed (exit {r.returncode}): {' '.join((r.stderr or r.stdout).split())[-300:]}" if r.returncode else ""


def quiet(first: Seen, then: Seen) -> bool:
    """Whether nobody pushed between two looks. Of the lines only a new one counts: an old one leaves the end of the log, which is
    all that a look reads, when others are written behind it."""
    return first[:2] == then[:2] and all(e in first[2] for e in then[2])


def pushing(lines: list[Json]) -> bool:
    """Whether one of these pushes still runs, judged as the index does (autoindex.decide)."""
    for e in {e["job"]: e for e in lines}.values():
        at = _at(e)
        if e.get("state") not in ("done", "error") and at is not None and abs(time.time() - at) < PUSHING and not jobs.died(e):
            return True
    return False


def files(top: str) -> list[str]:
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top) for f in fs)


def check_parts(stage: str, there: dict[str, str], sizes: dict[str, int]) -> None:
    """Every part that came can be opened, none is missing, and the sealed ones are byte for byte what the machine holds.
    there: {part: its file}, sizes: {part: its bytes at the other side}"""
    import pyarrow.parquet as pq
    for rel in files(stage):
        if rel.endswith(".parquet"):
            try:
                pq.ParquetFile(os.path.join(stage, rel)).close()
            except Exception as ex:   # pyarrow has its own errors beside OSError
                raise Stop(f"a broken copy: {rel} cannot be opened ({type(ex).__name__})")
    for rel, size in sizes.items():
        if rel not in there or os.path.getsize(there[rel]) != size:
            raise Stop(f"not a whole copy: {rel} has {size:,} bytes there and did not come (a link is not followed)")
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


def push_time(versions: str) -> tuple[float, str] | None:
    """When the machine's last whole push was, from what it wrote into _versions.json; None when that does not say."""
    try:
        said = json.loads(versions)
        at = _at(said)
    except ValueError:
        return None
    return None if at is None else (at, said["at"])


def check_push(here: str, there: str) -> None:
    """Refuse a store that the machine pushed to before it pushed here. Its rows may well be the same (check_rows), but its
    notes, settings and vault would take the place of newer ones, and no count says so. here, there: the two _versions.json"""
    was, last = push_time(here), push_time(there)
    if was and (last is None or last[0] < was[0]):
        how = f"is behind: the last push there is of {last[1]}" if last else "does not say when the last push there was"
        raise Stop(f"the other store {how}, and this hub has one of {was[1]}", 2)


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
    """No file may land outside this machine's folder, through a link that somebody made in it. And none may find a file in the
    place of its folder: that would stop the fetch halfway."""
    for rel in files(stage):
        p = os.path.join(target, rel)
        if os.path.realpath(p) != p or os.path.isdir(p):
            raise Stop(f"refuse: {p} is a link or a folder here, not a file", 2)
        d = os.path.dirname(p)
        while not os.path.exists(d):
            d = os.path.dirname(d)
        if not os.path.isdir(d):
            raise Stop(f"refuse: {d} is a file here, and a folder there", 2)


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
        self.kept = os.path.join(self.work, "before", self.job.removeprefix("push-"))

    def say(self, state: str, **more: object) -> None:
        if not self.dry:   # the message is a push's own, by which the hub knows whose it is (status.py)
            jobs.emit(self.root, {"job": self.job, "verb": "push", "state": state, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "pid": os.getpid(), "host": socket.gethostname(), "message": f"machine {self.m}",
                                  "fetched_from": self.src.host or self.src.store, **more})

    def here(self) -> Seen:
        """The same look at this hub, without our own lines: does the machine push here too?"""
        if not os.path.isdir(self.target):
            return "", {}, []
        versions, parts, lines = Source(self.root).look(self.m)
        return versions, parts, [e for e in lines if e["job"] != self.job]

    @contextlib.contextmanager
    def alone(self, was: Seen) -> Iterator[None]:
        """A push to this hub meanwhile wins. A check that fails can come of it too: files that it replaces are being read."""
        failed: Exception | None = None
        try:
            yield
        except (Stop, OSError, shutil.Error) as ex:
            failed = ex
        if not quiet(was, self.here()):
            raise Stop(f"{self.m} pushed to this hub itself meanwhile: nothing was put in", 75)
        if failed:
            raise failed

    def unlock(self, top: str) -> None:
        """rsync gives a folder its mode too, and nothing can be moved out of a read-only one, or removed from it."""
        for d, _, _ in os.walk(top):
            os.chmod(d, 0o700)

    def clear(self, top: str) -> None:
        self.unlock(top)
        shutil.rmtree(top, ignore_errors=True)   # ours only: a copy that a killed fetch left, or this one's

    def bring(self) -> tuple[dict[str, str], Seen]:
        """A whole copy of what differs, into the stage. -> {part file or receipts: where it lies}, as the folder would be, and
        what the other store says of it."""
        for n in range(TRIES):
            if n:
                print(f"{self.m} pushed there meanwhile: once more")
            before = self.src.look(self.m)
            if not pushing(before[2]):
                self.clear(self.stage)
                os.makedirs(self.stage)
                try:
                    stay = self.src.twins(self.m, fold) if (fold := folding(self.root)) else []
                    failed = self.src.copy(self.m, self.target, self.stage, stay)
                except Stop as ex:   # judged below, like a copy that failed: a push there may be the reason
                    stay, failed = [], str(ex)
                self.unlock(self.stage)
                if quiet(before, self.src.look(self.m)):
                    if failed:   # not by a push, which can take a file away that rsync was about to send
                        raise Stop(failed)
                    if stay:
                        print(f"one name   {len(stay)} files stay there: this disk takes their names for that of a newer one (docs/SELF-HOSTING.md)")
                    came = set(files(self.stage))
                    at = {rel: os.path.join(self.stage if rel in came else self.target, rel) for rel in (*before[1], "meta/receipts.json")}
                    return {rel: p for rel, p in at.items() if os.path.exists(p)}, before
            elif n < TRIES - 1:
                time.sleep(float(os.environ.get("RELIC5_FETCH_PAUSE", "10")))
        raise Stop(f"{self.m} keeps pushing to that store: try later", 75)

    def keep(self) -> None:
        """The way back. Hard links: no copy, on any disk, and whole, for every push and fetch puts a new file in the place of the old."""
        os.makedirs(os.path.dirname(self.kept), exist_ok=True)
        if os.path.isdir(self.target):
            shutil.copytree(self.target, self.kept, symlinks=True, copy_function=os.link)

    def put(self) -> None:
        q = shlex.quote
        self.back = f"mv {q(self.target)} {q(self.kept + '.fetched')}"
        if os.path.isdir(self.kept):
            self.back += f" && mv {q(self.kept)} {q(self.target)}"
        for rel in sorted(files(self.stage), key=lambda f: (f == VERSIONS, f.split("/")[0] not in STREAMS, f)):   # parts, the rest, the push time
            p = os.path.join(self.target, rel)
            d = os.path.dirname(p)
            os.makedirs(d, exist_ok=True)
            os.chmod(d, os.stat(d).st_mode | 0o700)   # it may have come read-only with an earlier push
            os.replace(os.path.join(self.stage, rel), p)

    def steps(self) -> int:
        """-> bytes that came."""
        was = self.here()
        if pushing(was[2]):
            raise Stop(f"{self.m} is pushing to this hub itself: try later", 75)
        with self.alone(was):
            there, seen = self.bring()
            came = files(self.stage)
            size = sum(os.path.getsize(os.path.join(self.stage, f)) for f in came)
            check_parts(self.stage, there, seen[1])
            check_push(was[0], seen[0])
            check_rows({rel: os.path.join(self.target, rel) for rel in was[1]}, there)
            check_places(self.stage, self.target)
            print(f"{'would come' if self.dry else 'new'}{'' if self.dry else '       '} {len(came)} files, {size:,} bytes")
            if came and not self.dry:
                self.say("progress")   # a new time: the index believes a start for 10 minutes only, and the copy may have taken them
                self.keep()   # seconds, for thousands of files
        if came and not self.dry:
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
                self.clear(self.stage)
                if self.back:
                    print(f"way back   {self.back}")
                else:
                    self.clear(self.kept)   # nothing went in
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
        src, home = Source(spec), rfs.root_of(local.root())   # the folder that the hub reads, also when it was switched to another one
        if rfs.is_s3(home):
            raise Stop("this hub's store is a bucket: a fetch needs one on a disk", 2)
        root = os.path.realpath(home)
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
