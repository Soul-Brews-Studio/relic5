"""storecopy.py: a store onto another disk, and the proof that all of it is there (#469). `bin/relic5-store-copy` runs it.

Made for the move to a case-sensitive volume on a Mac (docs/SELF-HOSTING.md, "A store on a Mac"). The old store is only read, and
nothing is deleted at the new place. Not copied: fetch/, the way back of old fetches. It is made of hard links, which would become
whole files, and it stays with the old store.
"""
import contextlib, filecmp, os, shutil, subprocess, sys

from . import local
from .fetch import Stop, folding
from .parts import MONTH_STREAMS

# all but the first is macOS's own, one set to a volume
LEFT = ("fetch", ".Spotlight-V100", ".fseventsd", ".Trashes", ".TemporaryItems", ".DocumentRevisions-V100", ".DS_Store")


def entries(root: str) -> dict[str, int]:
    """{every file and link below a store, by its exact name: its bytes}, without what is not copied."""
    out = {}
    for d, dirs, fs in os.walk(root):
        if d == root:
            dirs[:] = [x for x in dirs if x not in LEFT]
            fs = [f for f in fs if f not in LEFT]
        for f in fs + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, f)
            with contextlib.suppress(FileNotFoundError):   # a hub that runs took it away meanwhile
                out[os.path.relpath(p, root)] = os.lstat(p).st_size
    return out


def same(a: str, b: str) -> bool:
    if os.path.islink(a) or os.path.islink(b):
        return os.path.islink(a) and os.path.islink(b) and os.readlink(a) == os.readlink(b)
    if not (os.path.isfile(a) and os.path.isfile(b)):   # a socket or a pipe: nothing to read
        return os.path.exists(b)
    return filecmp.cmp(a, b, shallow=False)


def rows(root: str, names: dict[str, int], stream: str) -> int:
    """The rows of one stream over all machines, from the parts' footers: so each of them opens, too."""
    import pyarrow.parquet as pq
    return sum(pq.read_metadata(os.path.join(root, n)).num_rows for n in names
               if n.startswith("parts/") and n.endswith(".parquet") and n.split("/")[2:3] == [stream] and n.count("/") == 3)


def copy(old: str, new: str) -> None:
    made = not os.path.exists(os.path.join(new, "parts"))
    os.makedirs(os.path.join(new, "parts"), exist_ok=True)   # its name shows how the disk there compares names
    fold = folding(new)
    if fold and fold("A") == fold("a"):
        if made:
            os.rmdir(os.path.join(new, "parts"))
        raise Stop(f"the disk of {new} does not tell upper from lower case either: make the volume with \"Case-sensitive APFS\"", 2)
    have, there = entries(old), entries(new)
    need, free = sum(n for f, n in have.items() if there.get(f) != n), shutil.disk_usage(new).free
    if need > free * 0.95:
        raise Stop(f"{need:,} bytes to copy, and {free:,} free on {new}", 2)
    r = subprocess.run(["rsync", "-a", *(f"--exclude=/{x}" for x in LEFT), old + "/", new + "/"], stdin=subprocess.DEVNULL)
    if r.returncode not in (0, 23, 24):   # a file went away or changed under it, as below a hub that runs: the comparison says which
        raise Stop(f"rsync failed (exit {r.returncode})")


def compare(old: str, new: str) -> bool:
    a, b = entries(old), entries(new)
    gone = sorted(set(a) - set(b))
    other = []
    for n in sorted(set(a) & set(b)):
        try:
            if not same(os.path.join(old, n), os.path.join(new, n)):
                other.append(n)
        except FileNotFoundError:   # the hub took it away meanwhile
            other.append(n)
    print(f"files      {len(a):>12,} -> {len(b):,}")
    print(f"bytes      {sum(a.values()):>12,} -> {sum(b.values()):,}")
    for s in MONTH_STREAMS:
        print(f"rows       {rows(old, a, s):>12,} -> {rows(new, b, s):,} {s}")
    for why, names in (("not there", gone), ("not the same", other)):
        if names:
            print(f"{why}: {len(names)} files, as {', '.join(names[:5])}")
    if more := len(set(b) - set(a)):
        print(f"only there: {more} files (what the hub has removed since an earlier copy, or what came there since)")
    return not (gone or other)


def main(args: list[str]) -> int:
    only = args[:1] == ["-n"]
    if len(args[only:]) != 2 or args[only].startswith("-"):
        print("usage: relic5-store-copy [-n] <the store> <a folder on the new volume>", file=sys.stderr)
        return 2
    old, new = (os.path.realpath(p) for p in args[only:])
    try:
        if not os.path.isdir(os.path.join(old, "parts")):
            raise Stop(f"no store at {old}", 2)
        if not os.path.isdir(new) or os.path.commonpath([old, new]) in (old, new):
            raise Stop(f"{new} is no folder beside the store", 2)
        if not only:
            if os.path.realpath(local.root()) == new:   # after the switch, with the old store named first: it would undo what came since
                raise Stop(f"{new} is the store that is in use here: nothing is copied over it", 2)
            if os.stat(old).st_dev == os.stat(new).st_dev:
                raise Stop(f"{new} is on the same volume as the store: is the new one mounted?", 2)
            copy(old, new)
        ok = compare(old, new)   # ValueError: pyarrow's, for a part that does not open
    except (Stop, OSError, ValueError) as ex:
        print(f"relic5-store-copy: {ex}", file=sys.stderr)
        return ex.rc if isinstance(ex, Stop) else 1
    print("all of it is there, byte for byte" if ok else "NOT a whole copy: while the hub runs that is normal, once more when it is stopped")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
