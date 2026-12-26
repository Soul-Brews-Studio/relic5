"""folders.py: whole folders that stay on the machine, or the only ones that go to the hub (#528). docs/IMPORT.md, "Whole folders".

  ~/.config/relic5/skip-folders    what lies in one of these, or below it, stays here
  ~/.config/relic5/only-folders    only what lies in one of these goes. All the rest stays, a new folder too, until somebody has looked

One folder a line, and ` #` begins a remark: its path (/opt/Code/github.com/acme/widget, ~/Code/widget), or its name below ~/.claude/projects
(-opt-Code-github-com-acme-widget). It is the whole name: widget is not widget-tools. A star stands for any characters of one folder's name, and
*/ at the beginning for whatever is before it.

A push asks here about all that it sends, not only about sessions: memory notes, rule files, the commit list of a repo, the notes of a vault.
Whatever nobody can place stays, with either list: a session that does not say where it began, a note of a vault that is gone. A name below
~/.claude/projects has lost what was a / in it and can be two folders; where a session that lies there began says which.

Standard library only. bin/relic5-push runs it, and skiplist.py asks it who stays.
"""
import glob, json, os, re, shutil, sys, unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from functools import cached_property

from .skiplist import Stop

TRANSCRIPT = re.compile(r".*/projects/(-[^/]+)/(?:([^/]+)/subagents/)?")      # the folder below ~/.claude/projects; and whose subagent it is


def encoded(path: str) -> str:
    """The name that Claude Code gives a folder below ~/.claude/projects. (It counts as JavaScript does: an emoji is two characters.)"""
    return "".join(c if c.isascii() and c.isalnum() else "--" if ord(c) > 0xFFFF else "-" for c in path)


def clean(path: str) -> str:
    return unicodedata.normalize("NFC", re.sub("/+", "/", path).rstrip("/"))


def up(path: str) -> Iterable[str]:
    """A folder, and every one that it lies in."""
    while path:
        yield path
        path = path.rpartition("/")[0]


class Line:
    """One folder of a list. fold: large and small letters are the same, in the list of what stays."""

    def __init__(self, text: str, fold: bool) -> None:
        path = clean(text if text.startswith("-") else os.path.expanduser(text))
        if m := re.fullmatch(r".*/\.claude[^/]*/projects/(-[^/]+)", path):
            path = m[1]             # somebody wrote where the transcripts lie
        self.path, self.by_name = path, path.startswith("-")
        before, rest = (True, path[2:]) if path.startswith("*/") else (False, path)
        # a session says where it began without links: ~/Code can be one
        all_of = {rest} | ({clean(os.path.realpath(rest))} if rest.startswith("/") and "*" not in rest else set())
        flags = re.IGNORECASE if fold else re.NOFLAG
        paths = "|".join("[^/]*".join(map(re.escape, x.split("*"))) for x in sorted(all_of))
        names = "|".join(".*".join(re.escape(encoded(y)) for y in x.split("*")) for x in sorted(all_of))
        self._path = re.compile(("(.*/)?" if before else "") + f"({paths})", flags)
        self._name = re.compile(("(.*-)?" if before else "") + f"({names})", flags)
        self._below = re.compile(f"({self._name.pattern})(-.*)?", flags)

    def is_path(self, path: str) -> bool:
        """This very folder?"""
        return bool(self._name.fullmatch(encoded(path)) if self.by_name else self._path.fullmatch(path))

    def is_name(self, name: str, or_below: bool = False) -> bool:
        """Can it be this one, by its name below ~/.claude/projects?"""
        return bool((self._below if or_below else self._name).fullmatch(name))


def read(path: str, fold: bool) -> list[Line] | None:
    """The lines of a list. No file: None. Anything unclear: Stop."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError as e:
        if os.path.lexists(path):
            raise Stop(f"cannot read {path} (a link to nothing)") from e
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"cannot read {path} ({type(e).__name__})") from e
    out: dict[str, Line] = {}
    for n, line in enumerate(text.splitlines(), 1):
        w = re.split(r"(?:^|\s)#", line, maxsplit=1)[0].strip()
        if not w:
            continue
        if w != "~" and (not w.startswith(("/", "~/", "-", "*/")) or not w.strip("/*-~.") or {".", ".."} & set(w.split("/"))):
            raise Stop(f"{path} line {n}: '{w}' is no folder. Write its whole path (/... or ~/...), or its name below ~/.claude/projects (-...)")
        x = Line(w, fold)
        out.setdefault(x.path, x)
    return list(out.values())


class Folders:
    """Both lists. only: None when there is no such list."""

    def __init__(self, only: list[Line] | None, skip: list[Line] | None) -> None:
        self.only, self.skip = only, skip or []
        self._kept: dict[str, Line | None] = {}
        self._let: dict[str, Line | None] = {}

    def __bool__(self) -> bool:
        return self.only is not None or bool(self.skip)

    def kept_by(self, path: str) -> Line | None:
        """The line of skip-folders for this folder, or for one that it lies in."""
        if path not in self._kept:
            self._kept[path] = next((x for x in self.skip for a in up(clean(path)) if x.is_path(a)), None)
        return self._kept[path]

    def let_by(self, path: str) -> Line | None:
        """The line of only-folders for this very folder."""
        if path not in self._let:
            self._let[path] = next((x for x in self.only or () if x.is_path(clean(path))), None)
        return self._let[path]

    def goes(self, path: str) -> bool:
        """May what belongs to this folder be sent?"""
        return bool(path) and not self.kept_by(path) and (self.only is None or bool(self.let_by(path)))

    # The same for a folder below ~/.claude/projects. real: the folders that are known to have this name

    def kept_name(self, name: str, real: Sequence[str]) -> Line | None:
        if real:
            return next((x for p in real if (x := self.kept_by(p))), None)
        return next((x for x in self.skip if x.is_name(name, or_below=True)), None)

    def let_name(self, name: str, real: Sequence[str]) -> bool:
        if any(x.by_name and x.is_name(name) for x in self.only or ()):
            return True
        return bool(real) and all(self.let_by(p) for p in real)

    def name_goes(self, name: str, real: Sequence[str]) -> bool:
        return not self.kept_name(name, real) and (self.only is None or self.let_name(name, real))

    def vault_goes(self, path: str, links: Iterable[str]) -> bool:
        """The notes of a vault: they are of the folder that it lies in. (links: where else it can be reached from.)"""
        return self.goes(path.removesuffix("/ψ")) and not any(self.kept_by(x) for x in links)

    def said(self) -> str:
        """Which lists are in force, for the first line of a push."""
        def n(x: list[Line] | None) -> str:
            return "none" if not x else f"{len(x)} line{'' if len(x) == 1 else 's'}"
        return f"skip-folders: {n(self.skip)} · only-folders: {n(self.only)}" if self else ""


def load(only: str, skip: str) -> Folders:
    f = Folders(read(only, False), read(skip, True))
    if f.only == []:
        raise Stop(f"{only} names no folder, and only what it names may be sent")
    return f


class Who:
    """Where every session belongs. It is asked by where it began, and by where its transcripts lie: one that lies in a named folder can be a link to one
    of another. One under another session goes and stays with that one: a subagent can have a folder of its own, a worktree."""

    def __init__(self, rules: Folders, table: Iterable[Sequence[str | None]], files: Iterable[Sequence[str | None]]) -> None:
        """table: (sid, parent, where it began, the folder of its transcript). files: (sid, path of a transcript)."""
        self.rules, self.known = rules, set[str]()
        self.began: dict[str, str] = {}
        self.over: dict[str, set[str]] = {}      # the sessions that one is under
        self.lies: dict[str, set[str]] = {}      # names below ~/.claude/projects; and the paths of other folders with a transcript
        own, by_path = set(), dict[str, set[str]]()
        for sid, parent, cwd, proj in table:
            if sid:
                self.known.add(sid)
                if parent and parent != sid:
                    self.over.setdefault(sid, set()).add(parent)
                elif proj and proj.startswith("-"):
                    self.lies.setdefault(sid, set()).add(proj)
                if cwd:
                    self.began.setdefault(sid, cwd)
        for sid, path in files:
            if sid and path:
                m = TRANSCRIPT.match(path)
                self.known.add(sid)
                self.lies.setdefault(sid, set()).add(m[1] if m else os.path.dirname(path))
                if m and m[2] and m[2] != sid:
                    by_path.setdefault(sid, set()).add(m[2])
                elif not (m and m[2]):
                    own.add(sid)
        for sid, over in by_path.items():      # it has no transcript of its own, and the table does not say whose it is
            if sid not in own and sid not in self.over:
                self.over[sid] = over
        self.real: dict[str, list[str]] = {}     # the folders that a name below ~/.claude/projects stands for
        for p in sorted(set(self.began.values())):
            self.real.setdefault(encoded(p), []).append(p)

    def folders_of(self, sid: str, name: str) -> list[str]:
        """What a name below ~/.claude/projects means for this session."""
        cwd = self.began.get(sid, "")
        return [cwd] if encoded(cwd) == name else self.real.get(name, [])

    @cached_property
    def heads(self) -> set[str]:
        """The sessions that are under no other one that is known."""
        return {s for s in self.known if self.known.isdisjoint(self.over.get(s, ()))}

    @cached_property
    def held(self) -> dict[str, Line]:
        """The sessions that skip-folders keeps, each with its line. (Those under one of them stay with it: skiplist.py knows them.)"""
        out = {}
        for sid in self.heads if self.rules.skip else ():
            cwd = self.began.get(sid, "")
            lies = (self.rules.kept_name(n, self.folders_of(sid, n)) if n.startswith("-") else self.rules.kept_by(n) for n in sorted(self.lies.get(sid, ())))
            if x := (self.rules.kept_by(cwd) if cwd else None) or next((x for x in lies if x), None):
                out[sid] = x
        return out

    def placed(self, sid: str) -> bool:
        """Can anybody tell its folder?"""
        return sid in self.began or any(n.startswith("-") for n in self.lies.get(sid, ()))

    def may(self, sid: str) -> bool:
        """Do the lists let this one go? sid: one of `heads`."""
        if sid in self.held or not self.placed(sid):
            return False
        if self.rules.only is None:
            return True
        cwd, lies = self.began.get(sid), self.lies.get(sid)
        return bool(cwd and lies and self.rules.let_by(cwd) and all(self.rules.let_name(n, self.folders_of(sid, n)) if n.startswith("-") else self.reads(n) for n in lies))

    def reads(self, folder: str) -> bool:
        """Does a line name the folder of another agent's transcripts, or one that it lies in? Codex keeps them by day, so it says nothing of the work."""
        return any(self.rules.let_by(a) for a in up(folder))

    @cached_property
    def going(self) -> set[str]:
        """The sessions that the lists let go, with those under them."""
        yes = {s: self.may(s) for s in self.heads}

        def goes(sid: str, seen: frozenset[str]) -> bool:
            if sid not in yes:
                over = self.over.get(sid, set())
                yes[sid] = sid not in seen and bool(over) and all(goes(p, seen | {sid}) for p in over)
            return yes[sid]
        return {s for s in self.known if goes(s, frozenset())}

    def tell(self, stay: set[str], homes: Sequence[str]) -> list[str]:
        """For a person who reads a dry run: what goes, and what each line does. stay: all that stay, whatever the reason."""
        def n(k: int, of: str = "session") -> str:
            return f"{k:,} {of}{'' if k == 1 else 's'}"
        rules, out, rest = self.rules, [], self.heads - set(self.held)
        untold = {s for s in rest if not self.placed(s) or (rules.only is not None and s not in self.began)}
        if rules.only is not None:
            let = {s for s in self.heads if self.may(s)}
            for f, k in sorted(Counter(self.began[s] for s in let).items()):
                back = sum(self.began[s] == f for s in let & stay)
                out.append(f"goes           {f}: {n(k - back)}" + (f", and {back:,} more by another list not" if back else ""))
            here = {s for s in rest - let - untold if rules.let_by(self.began[s])}       # only its transcript lies elsewhere
            others = rest - let - untold - here
            out.append(f"stays          {n(len(others))} of {n(len({self.began[s] for s in others}), 'other folder')}")
            by = Counter(x for s in here for x in {re.sub(r"/sessions/\d{4}/.*", "/sessions", x) for x in self.lies.get(s, ()) if not x.startswith("-") and not self.reads(x)})
            out += [f"needs a line   {x}: {n(k)} that began in a folder on the list {'has its transcript' if k == 1 else 'have their transcripts'} there" for x, k in sorted(by.items())]
        count = Counter(x.path for x in self.held.values())
        out += [f"stays          {x.path}: {n(count[x.path])}" for x in rules.skip]
        out += [f"stays          {n(len(untold))} of which nobody can tell the folder"] if untold else []
        return out + [f"names nothing  {x.path}" for x in self.idle(homes)]

    def idle(self, homes: Sequence[str]) -> list[Line]:
        """The lines that name nothing here: no session, and no folder."""
        began, names = {clean(p) for p in self.began.values()}, {n for x in self.lies.values() for n in x if n.startswith("-")}
        names |= {os.path.basename(p) for h in homes for p in glob.glob(os.path.join(glob.escape(h), "projects", "*"))}

        def there(x: Line, below: bool) -> bool:
            if any(x.is_path(a) for p in began for a in (up(p) if below else [p])) or any(x.is_name(n) for n in names):
                return True
            return not x.by_name and not x.path.startswith("*/") and bool(glob.glob("*".join(glob.escape(p) for p in x.path.split("*"))))
        return [x for x in self.rules.only or () if not there(x, False)] + [x for x in self.rules.skip if not there(x, True)]


# ---- what a push sends besides sessions: a folder of links with only what may go ----

def afresh(out: str) -> None:
    if os.path.islink(out):
        os.remove(out)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out, mode=0o700)


def link(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:       # another disk
        shutil.copy2(src, dst)


def commits(rules: Folders, lists: str, root: str, out: str) -> tuple[int, int]:
    """The commit lists (<host>/<org>/<repo>.log) of the repos that may go; how many, and how many there are. root: ghq's, which can end in the host."""
    afresh(out)
    host, go, n = os.path.basename(root), 0, 0
    for d, dirs, fs in os.walk(lists):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for rel in (os.path.relpath(os.path.join(d, f), lists) for f in fs if f.endswith(".log") and not f.startswith(".")):
            repo = os.path.join(os.path.dirname(root) if "." in host and rel.startswith(host + "/") else root, rel.removesuffix(".log"))
            if not os.path.isdir(repo) and os.path.isdir("/" + rel.removesuffix(".log")):
                repo = "/" + rel.removesuffix(".log")      # a second root of ghq: its repos are listed by their whole path
            n += 1
            if root and rules.goes(repo):
                link(os.path.join(lists, rel), os.path.join(out, rel))
                go += 1
    return go, n


def rule_files(rules: Folders, stage: str, out: str) -> tuple[int, int]:
    """The rule files of the folders that may go; how many, and how many there are. <stage>.folders.json says of each one: the folder that it belongs to
    (a repo, or a ~/.claude), and the one that it lies in."""
    afresh(out)
    try:
        with open(stage + ".folders.json", encoding="utf-8") as f:
            of = json.load(f)
        with open(os.path.join(stage, "_files.json"), encoding="utf-8") as f:
            j = json.load(f)
    except (OSError, ValueError) as e:
        raise Stop(f"nobody can say whose the rule files in {stage} are ({type(e).__name__})") from e

    def may(rel: str) -> bool:
        repo, lies = of.get(rel, ("", ""))
        if not rules.goes(repo) or rules.kept_by(lies):
            return False
        real = os.path.realpath(lies)          # a skill can be a link into a repo, and then it is that one's
        inside = (real + "/").startswith(os.path.realpath(repo) + "/")
        return not rules.kept_by(real) and (inside or rules.only is None or any(rules.let_by(a) for a in up(real)))
    go = [rel for rel in j["files"] if may(rel)]
    n = len(j["files"])
    for rel in go:
        link(os.path.join(stage, rel), os.path.join(out, rel))
    j["files"], j["refused"] = go, [r for r in j.get("refused", []) if may(r["rel"])]
    with open(os.path.join(out, "_files.json"), "w", encoding="utf-8") as f:
        json.dump(j, f, indent=1)
    return len(go), n


def transcripts(rules: Folders, homes: Sequence[str]) -> list[str]:
    """What relic-scan has to read for only-folders: the folders below ~/.claude/projects that a line can mean (the push asks again, session by session),
    and what a line names in the home of another agent, such as ~/.codex/sessions."""
    out = []
    for h in homes:
        top = os.path.join(h, "projects")
        for n in sorted(os.listdir(top)) if os.path.isdir(top) else ():
            if os.path.isdir(os.path.join(top, n)) and any(x.is_name(n) for x in rules.only or ()):
                out.append(os.path.join(top, n))
    dots = os.path.expanduser("~/.")
    return out + [x.path for x in rules.only or () if x.path.startswith(dots) and "*" not in x.path and os.path.isdir(x.path) and not any(a in homes for a in up(x.path))]


def main(argv: list[str]) -> int:
    import argparse
    a = argparse.ArgumentParser(prog="relic5.folders", description="Used by bin/relic5-push.")
    a.add_argument("--only", required=True)
    a.add_argument("--skip", required=True)
    a.add_argument("--home", action="append", default=[], help="a ~/.claude")
    a.add_argument("do", choices=["said", "scan", "goes", "commits", "rules"])
    a.add_argument("args", nargs="*")
    o = a.parse_args(argv)
    os.umask(0o077)
    try:
        rules = load(o.only, o.skip)
        if o.do == "said":
            print(rules.said())
        elif o.do == "scan":
            there = transcripts(rules, o.home) if rules.only is not None else []
            if rules.only is not None and not there:
                raise Stop(f"no folder of transcripts here is one of {o.only}, so there is nothing to read")
            print("\n".join(there), end="\n" if there else "")
        elif o.do == "goes":
            return 0 if rules.goes(o.args[0]) else 1
        else:
            go, n = commits(rules, *o.args) if o.do == "commits" else rule_files(rules, *o.args)
            print(f"{go:,} of {n:,}")
    except Exception as e:
        print(f"folders: {str(e) if isinstance(e, Stop) else f'{type(e).__name__}: {e}'}; nothing was sent".replace("\n", " "), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
