"""skiplist.py: sessions that stay on the machine they were written on. docs/IMPORT.md, "Keep a session at home".

~/.config/relic5/skip-sessions names them, one a line: the session's id, or its first 8 or more characters. The push is
the one door through which a machine's history reaches a hub (pushpaths.py), so that is where the list holds, whatever
relic-scan and relic-extract the machine runs, and also for what they cut before the session was listed. Whole folders can stay
too, or be the only ones that go (folders.py): then a row goes only when its session is one that those lists let go.

`view` (on the machine, before anything is sent) builds a second folder of what may go, and bin/relic5-push reads only
that one from then on: the secrets check, the receipts and every rsync. A part without a listed row is a hard link (the
push holds relic-extract's lock), one with some is written again without them, and whatever another program may write to
meanwhile is a copy. First it finds out who stays, all of them, and only then it writes. Who was held back stays so while the
id is listed: that is kept beside the list, in skip-sessions.known, because what said so goes away. Claude Code deletes a
transcript after 30 days, Codex archives one, and a new index of relic-scan has nothing of it. There is a mark (a hash) of each
of their messages too, so that a fork is known when only it has them. Left out:

  text, thinking, tools   rows of a listed session and of every session under it: with its id, or out of a file under its
                          folder (<session>/subagents/...). And what another session has of its messages: a fork takes them
                          along, and relic-extract keeps one row of a message, whichever of the two it takes it from. So
                          relic-scan's months are asked, which have both
  meta/sessions.parquet   their rows, and the title of a fork, which is theirs
  readings                their session readings, those of a fork, and the readings of each stretch of time in which one of
                          them wrote something: a model read all sessions of that stretch together
  memory notes            the ones with an id of theirs in them (originSessionId says who wrote one), in their name, or in the
                          name of their project; and the MEMORY.md of a folder with such a note
  vault notes             the same: a retrospective names its session
  months.json             all but the seals: no time of a last message

`keep` (on the hub, sent there over ssh as text, so it needs nothing newer on the hub) runs before a file is replaced:
the hub's copy may have rows of a listed session from before it was listed. They go into a folder of their own,
parts/<machine>-kept-import/, and stay searchable: the push takes nothing off a hub. The same goes for a message that the
view leaves out and that the hub has under another session, a fork or its parent. Whether they stay is a decision for a
person, and then it is about that one folder.

Whatever cannot be read or decided stops the push before anything is sent. Standard library and DuckDB only, because
`keep` runs as plain text on another machine.
"""
import itertools, json, os, re, shutil, sys
from collections import Counter
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:         # (on the hub this file is alone)
    from .folders import Folders, Who

VERSION = 4            # of the rule below: another number builds the filtered files again
FOLDER = "folder:"     # and the path of a line of skip-folders: the id under which all of its sessions are held, as if it were a listed one's
MANY = 20              # an id names one session, or two that begin alike; one that names more is no session id
ID = re.compile(r"[0-9a-z][0-9a-z_-]{7,}")
DATE = re.compile(r"(19|20)\d\d-?[01]\d-?[0-3]\d[t_-]?[0-9-]*")   # it would name every file with that date in its name
MONTH = re.compile(r"(\d{4}-\d\d|undated)\.parquet")
START = re.compile(r"(?<![0-9a-z])(?=[0-9a-z])")     # every place where an id could begin: agent-<id> has two
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SHORT = re.compile(r"(?<![0-9a-z])[0-9a-f]{8}(?![0-9a-z]|-[0-9a-f]{4}-)")       # how people write a UUID, and this push too
PLAN = "read the full transcript at"   # Claude Code, to the session that it begins with another one's plan ("Yes, clear context"); and at the end of
SUMMARY = "This session is being continued from a previous conversation"     # what it writes behind a compaction
REQUEST = "api-request-blob"           # what Claude Code sent to the model, written down once more: with the first request of a fork the whole conversation
# SQL: a row that says what another one says too. That is also one that came while the model was at work: relic-scan has it once, in the listed session as a
# part of the next request, and in a fork, which takes no requests along, as it came
AGAIN = f"(type = '{REQUEST}' OR starts_with(type, 'queued_command'))"
ANSWER = 200           # characters: what a tool says to many ("(Bash completed with no output)") is shorter. Two sessions can get it in the same millisecond
KEPT = "-kept-import"  # "-import": to the hub, rows that came once, not a machine that should push again
STREAMS = ("text", "thinking", "tools")
COUNTED = (*STREAMS, "vault")
WHO = ("sid", "parent_sid", "src_path", "path", "base", "proj", "cwd")   # the columns that can say whose a row is
SEALS = ("month", "sealed", "sealed_at", "sealed_keys", "sealed_rows", "resealed")   # all that the hub reads of months.json (seals.py, sealday.py)


class Stop(Exception):
    """Nothing may be sent."""


def is_id(w: str) -> bool:
    """Can the list take this word? It names one session, and no plain word or date does. (A subagent can have only letters.)"""
    return bool(ID.fullmatch(w) and (any(c.isdigit() for c in w) or re.fullmatch("agent-[0-9a-f]{7,}", w)) and not DATE.fullmatch(w))


def read_list(path: str) -> list[str]:
    """The ids of a skip list, in lower case. `#` begins a remark. No file: no list. Anything unclear: Stop."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except FileNotFoundError as e:
        if os.path.lexists(path):
            raise Stop(f"cannot read {path} (a link to nothing)") from e
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(f"cannot read {path} ({type(e).__name__})") from e
    ids: list[str] = []
    for n, line in enumerate(lines, 1):
        words = line.split("#", 1)[0].lower().split()
        if not words:
            continue
        if len(words) > 1:
            raise Stop(f"{path} line {n}: one id a line (a remark goes behind a #)")
        w = words[0]
        if not is_id(w):
            why = "it could be a plain word or a date: write more of the id, best all of it" if ID.fullmatch(w) else "write the id, or at least its first 8 characters"
            raise Stop(f"{path} line {n}: '{w}' is no session id, or too little of one; {why}")
        if w not in ids:
            ids.append(w)
    return ids


# ---- who was held back before ----

Held = dict[str, list[Any]]
# sids; [sid, time] of the messages that another session has too; quarter hours in which one of them wrote; [sid, month] of which relic-scan had
# rows, and [time, mark] of each of these messages, for when its index began anew; the months that a person has given up (RELIC5_SKIP_LOST);
# and the forks about which there is nothing left to ask
HELD = ("sessions", "copies", "times", "seen", "own", "lost", "forks")


def recall(path: str) -> tuple[dict[str, Held], list[Any]]:
    """Per listed id, as `View.remember` wrote it after an earlier push; and [sid, path, lines] of the transcripts of them all."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
            return {str(i): {k: list(h[k]) for k in HELD} for i, h in d["held"].items()}, list(d["places"])
    except FileNotFoundError:
        return {}, []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Stop(f"cannot read {path} ({type(e).__name__}), which says what was held back before. Bring it back, or move it away to begin anew") from e


def held_for(i: str, was: dict[str, Held]) -> Held:
    """What was held back for this id, also when more or less of it was written then. (Two sessions can begin alike: whoever writes
    more of an id means one of them.)"""
    out: Held = {k: [] for k in HELD}
    for j, h in was.items() if not i.startswith(FOLDER) else [(i, was[i])] if i in was else ():
        if j.startswith(i) or (i.startswith(j) and not any(str(x).lower().startswith(j) and not str(x).lower().startswith(i) for x in h["sessions"])):
            for k in HELD:
                out[k] += h[k]
    return out


# ---- which rows: one rule, in Python and in SQL ----

def _rx(ids: Iterable[str]) -> str:
    """An id at the start of a word: a sid that begins with it, <id>.jsonl, <id>/subagents/..., rollout-<date>-<id>.jsonl. No id: nothing."""
    return "(^|[^0-9a-z])(" + ("|".join(re.escape(i) for i in ids) or r"a\bb") + ")"


def named(value: object, ids: list[str]) -> bool:
    return bool(re.search(_rx(ids), str(value or "").lower()))


class Names:
    """The sessions that stay, to find one of them named in a text: a memory note, a vault note, the name of a project."""

    def __init__(self, ids: list[str], kids: Iterable[str]) -> None:
        self.ids = ids
        self.small = {k.lower() for k in kids}
        self.sizes = {len(k) for k in self.small if len(k) > 6 and any(c.isdigit() for c in k)}      # how long their ids are, of those that are no common word
        self.short = {k[:8] for k in (*self.small, *ids) if re.match(r"[0-9a-f]{8}-", k)}            # the first 8 characters of those that are a UUID

    def within(self, text: object) -> bool:
        low = str(text).lower()
        return (named(low, self.ids) or any(low[m.start():m.start() + n] in self.small for m in START.finditer(low) for n in self.sizes)
                or not self.short.isdisjoint(SHORT.findall(low)))

    def notes(self, con: Any, p: str) -> list[tuple[str, str]]:
        """(path, text) of the vault notes that may speak of one: `within` says whether a text does."""
        cols = columns(con, p)
        if "path" not in cols:
            return []
        text = f"concat_ws(chr(10), {', '.join(c for c in ('path', 'title', 'section', 'text') if c in cols)})"
        begin = sorted({k.removeprefix("agent-")[:8] for k in (*self.ids, *self.small, *self.short) if k in self.ids or k in self.short or len(k) in self.sizes})
        return [r for r in con.execute(f"SELECT path, {text} FROM {_pq(p)} WHERE regexp_matches(lower({text}), '{_rx(begin)}')").fetchall() if r[0]]


STAYS = "NOT coalesce(sid IN (SELECT sid FROM go), false)"      # also a row without a session: nobody knows whose it is


def _lit(p: str) -> str:
    return "'" + p.replace("'", "''") + "'"


def _pq(path: str) -> str:
    return f"read_parquet({_lit(path)})"


def _says(cols: Iterable[str], ids: Iterable[str]) -> str:
    """SQL, never NULL: one of these columns names one of these ids."""
    rx = _rx(ids)
    return "(" + (" OR ".join(f"regexp_matches(lower(coalesce({c}, '')), '{rx}')" for c in WHO if c in cols) or "false") + ")"


def quarter(ts: str) -> str:
    """SQL: the quarter hour in Bangkok, "YYYY-MM-DD HH:MM", of a time in UTC."""
    return f"strftime(time_bucket(INTERVAL 15 MINUTE, try_cast(replace({ts}, 'Z', '') AS TIMESTAMP) + INTERVAL 7 HOUR), '%Y-%m-%d %H:%M')"


def mark_of(cols: list[str]) -> str:
    """SQL: a mark of the words of a row in one of relic-scan's months; '' when it has none."""
    words = "concat_ws('|', " + ", ".join(f"nullif({c}, '')" for c in ("text", "body") if c in cols) + ")"
    return f"coalesce(left(md5(nullif({words}, '')), 16), '')"


def answer_of(cols: list[str]) -> str:
    """SQL, never NULL: this row is a short answer of a tool."""
    size = " + ".join(f"length(coalesce({c}, ''))" for c in ("text", "body") if c in cols)
    return f"(coalesce(kind, '') = 'result' AND {size} <= {ANSWER})" if "kind" in cols and size else "false"


def columns(con: Any, path: str) -> list[str]:
    return [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_pq(path)}").fetchall()]


def connect(memory: str) -> Any:
    import duckdb
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 2")
    con.execute("SET temp_directory = ''")   # these rows are written nowhere else, not even for a moment
    con.execute("CREATE TEMP TABLE kids(sid VARCHAR)")                    # the listed sessions, and every one under them
    con.execute("CREATE TEMP TABLE links(sid VARCHAR, parent VARCHAR)")   # which session is under which
    # where another session has a listed one's messages, and because of which id; the time - when only its title is theirs, and <time>~call for the
    # tool calls that it has sent to the model again at that time
    con.execute("CREATE TEMP TABLE copies(sid VARCHAR, ts VARCHAR, id VARCHAR)")
    con.execute("CREATE TEMP TABLE gone(msgkey VARCHAR)")                 # the messages that the view leaves out
    con.execute("CREATE TEMP TABLE notes(path VARCHAR)")                  # the vault notes that speak of them
    con.execute("CREATE TEMP TABLE seen(sid VARCHAR, month VARCHAR)")     # of whom relic-scan's months have rows, or had at an earlier push
    con.execute("CREATE TEMP TABLE go(sid VARCHAR)")                      # with a list of folders: the only sessions, and vaults, that may go
    return con


def fill(con: Any, table: str, rows: list[Any]) -> None:
    """Many values into a table of one column, or lists into one of several. As JSON: 150,000 in a list parameter took 12 s and 950 MB."""
    for i in range(0, len(rows), 20_000):
        x, shape = (", ".join(f"x[{n}]" for n in range(1, len(rows[0]) + 1)), '[["VARCHAR"]]') if isinstance(rows[0], list) else ("x", '["VARCHAR"]')
        con.execute(f"INSERT INTO {table} SELECT {x} FROM (SELECT unnest(from_json(?, '{shape}')) AS x)", [json.dumps(rows[i:i + 20_000])])


def find_links(con: Any, src: str, cols: Iterable[str]) -> None:
    """Into `links`: which session is under which, as the rows of `src` say it."""
    if "parent_sid" in cols:
        con.execute(f"INSERT INTO links SELECT DISTINCT sid, parent_sid FROM {src} WHERE sid IS NOT NULL AND parent_sid IS NOT NULL")


def know(con: Any, table: str, ids: list[str]) -> None:
    """Whom this session table ties to a listed id (into `kids`), and who is under whom."""
    cols = columns(con, table)
    con.execute(f"INSERT INTO kids SELECT DISTINCT sid FROM {_pq(table)} WHERE sid <> '' AND {_says(cols, ids)}")
    find_links(con, _pq(table), cols)


def all_kids(con: Any) -> set[str]:
    """With every session under one of them, at any depth."""
    con.execute("INSERT INTO kids WITH RECURSIVE k(sid) AS (SELECT sid FROM kids UNION SELECT l.sid FROM links l JOIN k ON l.parent = k.sid) "
                "SELECT sid FROM k EXCEPT SELECT sid FROM kids")
    return {r[0] for r in con.execute("SELECT DISTINCT sid FROM kids").fetchall()}


def rows_of(con: Any, path: str, ids: list[str], folders: bool = False) -> tuple[str, str, list[str]]:
    """(own, copied, columns) of a parquet file: SQL conditions, never NULL. own: a row of a listed session or of one under it; and with
    a list of folders, whatever is not in `go`. copied: a row of another session that is one of its messages too (`copies`), or that this one
    has sent to the model again (`requests`)."""
    cols = columns(con, path)
    if "sid" not in cols:
        raise Stop(f"{path} has no column sid")
    note = " OR coalesce(path IN (SELECT path FROM notes), false)" if "path" in cols else ""
    own = f"({_says(cols, ids)} OR coalesce(sid IN (SELECT sid FROM kids), false){note}{' OR ' + STAYS if folders else ''})"
    copied = ["(sid, coalesce(ts, '')) IN (SELECT (sid, ts) FROM copies)"]
    copied += [f"({AGAIN} AND sid IN (SELECT sid FROM copies))"] if "type" in cols else []
    copied += ["(sid, concat(ts, '~', kind)) IN (SELECT (sid, ts) FROM copies)"] if "kind" in cols else []
    return own, f"(NOT {own} AND coalesce({' OR '.join(copied)}, false))" if "ts" in cols else "false", cols


def write_parquet(con: Any, sql: str, dst: str, sure: Callable[[str], None] | None = None) -> None:
    """By way of a dot name beside it: nobody sees half a file, and no reader and no rsync takes a dot name. `sure` looks at the
    new file while the old one is still there."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dst), f".{os.path.basename(dst)}.{os.getpid()}")
    try:
        con.execute(f"COPY ({sql}) TO {_lit(tmp)} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 10000)")     # a larger group takes more memory
        if sure:
            sure(tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ---- on the machine ----

def bring(src: str, dst: str, copy: bool) -> None:
    """The file as it is into the view: the same file (a hard link), or one of its own that nobody else writes to."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dst), f".{os.path.basename(dst)}.{os.getpid()}")
    try:
        if copy:
            raise OSError
        os.link(src, tmp)
    except OSError:   # also: another disk, or a file system without hard links
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def alike(src: str, dst: str) -> None:
    """The same time and mode, which rsync hands on."""
    st = os.stat(src)
    os.chmod(dst, st.st_mode & 0o777)
    if not os.path.isdir(dst):
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def put(path: str, text: str) -> None:
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def without_lines(src: str, dst: str, stays: Callable[[Any], bool]) -> int:
    """The .jsonl at dst without the records `stays` names, and how many those are. One that cannot be read stays too."""
    n = 0
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    with open(src, encoding="utf-8", errors="surrogateescape") as f, open(tmp, "w", encoding="utf-8", errors="surrogateescape") as g:
        for line in f:
            if line.strip():
                try:
                    out = stays(json.loads(line))
                except (ValueError, KeyError, TypeError):
                    out = True
                if out:
                    n += 1
                    continue
            g.write(line)
    alike(src, tmp)
    os.replace(tmp, dst)   # never a link, even when nothing was left out: these files grow in place, also right now
    return n


def folder_of_notes(src: str, dst: str, mine: Callable[[str], bool]) -> int:
    """Copy one project's memory notes, without those that have a listed session's id in them, or in their name; how many stay here.
    What is judged is what is sent: a session that is at work may write one at any moment. MEMORY.md, the list of them, stays with the first of
    them (the hub does not read it). A note that cannot be read counts as one of theirs."""
    stay = 0
    go: list[tuple[str, bytes, os.stat_result | None]] = []
    for name in sorted(os.listdir(src)):
        p = os.path.join(src, name)
        if not name.endswith(".md") or os.path.isdir(p):
            continue
        try:
            if os.path.islink(p):
                text, st = os.fsencode(os.readlink(p)), None     # rsync -a sends the link, not what it leads to
            else:
                with open(p, "rb") as f:
                    text, st = f.read(), os.fstat(f.fileno())
        except FileNotFoundError:
            continue
        except OSError:
            stay += 1
            continue
        if mine(name + "\n" + text.decode("utf-8", "replace")):
            stay += 1
        else:
            go.append((name, text, st))
    for name, text, st in go:
        if stay and name == "MEMORY.md":
            stay += 1
            continue
        if not os.path.isdir(dst):
            os.makedirs(dst)
            alike(src, dst)
            alike(os.path.dirname(src), os.path.dirname(dst))
        to = os.path.join(dst, name)
        if st is None:
            os.symlink(os.fsdecode(text), to)
            continue
        with open(to, "wb") as f:
            f.write(text)
        os.chmod(to, st.st_mode & 0o777)
        os.utime(to, ns=(st.st_atime_ns, st.st_mtime_ns))
    return stay


def begins(con: Any, path: str) -> list[dict[str, Any]]:
    """What a Codex transcript says of its session in its first lines: of its own, and behind that, in a fork, of the one that it was made from.
    Also of one that was packed since, or moved: Codex has a folder for archived ones."""
    m = re.fullmatch(r"(.*)/(?:archived_sessions|sessions/\d{4}/\d\d/\d\d)/(rollout-(\d{4})-(\d\d)-(\d\d)[^/]*)", path)
    where = [path] + ([f"{m[1]}/archived_sessions/{m[2]}", f"{m[1]}/sessions/{m[3]}/{m[4]}/{m[5]}/{m[2]}"] if m else [])
    path = next(p for w in where for p in (w, w + ".zst", w.removesuffix(".zst")) if os.path.isfile(p))

    def said(lines: Iterable[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for x in lines:
            try:
                d = dict(json.loads(x))
            except (TypeError, ValueError):
                break                    # it is being written: what the lines before this one say holds
            if out and d.get("type") != "session_meta":
                break
            out.append(dict(d.get("payload") or {}))      # an old one has none, and says nothing
        return out
    if path.endswith(".zst"):
        return said(r[0] for r in con.execute(f"SELECT json::VARCHAR FROM read_ndjson_objects({_lit(path)}, compression='zstd', ignore_errors=true) LIMIT 9").fetchall())
    with open(path, "rb") as f:
        return said(f)


def born(path: str) -> float:
    """When this file was made: a transcript's right after its first own message. Only a Mac says it. 0: nobody knows (a disk that is not a Mac's
    can say 1904 or 1970), or it is gone."""
    try:
        t = float(getattr(os.stat(path), "st_birthtime", 0))
    except OSError:
        return 0
    return t if t > 1577836800 else 0      # 2020: no transcript is that old


def put_there(path: str) -> bool:
    """Is it a copy? One is written in one go (rsync, cp, tar), and a transcript grows. One that has all times of the first (the Finder, Time Machine, ditto)
    was given them after its last line, and the disk notes when: a line that is written sets both times."""
    st = os.stat(path)
    return st.st_mtime - born(path) < 0.01 or st.st_ctime - st.st_mtime > 0.01


def look(path: str) -> tuple[int, ...]:
    """How long a file is, and which one: relic-scan puts a new one in the place of the old one. Nothing: there is none."""
    try:
        st = os.stat(path)
    except OSError:
        return ()
    return st.st_size, st.st_ino, st.st_mtime_ns


def since(path: str, lines: int) -> set[str]:
    """When each line of a Claude Code transcript was written that is behind the first <lines> of them."""
    times = set()
    with open(path, "rb") as f:
        for x in itertools.islice(f, lines, None):
            try:
                times.add(str(json.loads(x).get("timestamp") or ""))
            except (ValueError, AttributeError):
                pass                     # the one that is being written: no fork that relic-scan knows can have it
    return times - {""}


class View:
    """What a push may send, as a folder of its own."""

    def __init__(self, ids: list[str], out: str, was: dict[str, Held], places: list[Any], dry: bool = False, rules: "Folders | None" = None) -> None:
        self.ids, self.out, self.con, self.dry = ids, out, connect("2GB"), dry
        self.rules = rules                     # the lists of folders, when there is one
        self.where: Who | None = None          # what they say of every session
        self.lines: dict[str, list[str]] = {f"{FOLDER}{x.path}": [] for x in rules.skip} if rules else {}      # the sessions of each line of skip-folders
        self.why = [*ids, *self.lines]         # because of what a session can stay, with all that the others have of it
        self.was = {i: held_for(i, was) for i in self.why}     # what was held back before, for each of them
        self.con.execute("CREATE TEMP TABLE listed(id VARCHAR)")
        fill(self.con, "listed", ids)
        self.con.execute("CREATE TEMP TABLE held(id VARCHAR, sid VARCHAR)")      # every session that stays, and because of which id
        self.con.execute("CREATE TEMP TABLE own(ts VARCHAR, words VARCHAR, id VARCHAR)")      # what they wrote, whoever has it: when, and a mark of the words
        self.con.execute("CREATE TEMP TABLE times(id VARCHAR, quart VARCHAR)")   # the quarter hours in which one of them wrote
        self.con.execute("CREATE TEMP TABLE places(sid VARCHAR, path VARCHAR, lines BIGINT)")      # their transcripts, and how long each was: also of those that are off the list
        fill(self.con, "places", places)
        for i, h in self.was.items():
            fill(self.con, "copies", [[*x, i] for x in h["copies"]])
            fill(self.con, "times", [[i, x] for x in h["times"]])
            fill(self.con, "own", [[*x, i] for x in h["own"]])
            fill(self.con, "seen", h["seen"])
        # a person's word: these months are gone for good, and these forks (by their ids) have no more of a listed session than is known
        self.word = set(os.environ.get("RELIC5_SKIP_LOST", "").lower().replace(",", " ").split())
        self.lost_months: dict[str, set[str]] = {i: set(h["lost"]) for i, h in self.was.items()}
        self.settled: dict[str, set[str]] = {i: set(h["forks"]) for i, h in self.was.items()}     # the forks about which there is nothing left to ask
        self.files: dict[str, str] = {}        # path in the view -> the original
        self.should: dict[str, int] = {}       # of each parquet file there: how many rows it must have
        self.rows: Counter[str] = Counter()    # rows left out, per stream
        self.copies: Counter[str] = Counter()  # of them, another session's copies of a listed one's messages
        self.hits: set[str] = set()            # the ids that name a session here, or something of one
        self.noted: set[str] = set()           # the ids that a note here has in it
        self.units: list[str] = []             # the window readings left out
        self.lost: set[str] = set()            # sessions with a reading that nothing else here knows: nobody can say whose they are
        self.kids: set[str] = set()            # every session that stays
        self.names = Names(ids, ())
        self.unclear = 0                       # Codex sessions of which nobody can say whether they are of a listed one
        self.go: set[str] = set()              # with a list of folders: the sessions, and the vaults, that may go
        self.count: dict[str, tuple[int, int]] = {}      # and of the notes: how many go, and how many there are
        self.plans: list[str] = []             # sessions that carry out what a listed one planned: they go, and are named
        self.warn: list[str] = []
        self.cache: dict[str, Any] = {}

    def is_mine(self, text: object) -> bool:
        """Is this the id of a session that stays, or a text with one in it?"""
        mine = self.names.within(text)
        self.noted |= {i for i in self.ids if named(text, [i])} if mine else set()
        return mine

    def who(self, table: str, src: str, scan: str) -> None:
        """Every session that stays, before anything is written: `held`, and all of them in `kids`. A listed one can be in relic-scan's
        months alone: its transcript is gone, so it is not in the table, and all that is in the parts of it has the id of a fork."""
        con, blind = self.con, []
        con.execute("CREATE TEMP TABLE files(sid VARCHAR, src_path VARCHAR, parent_sid VARCHAR, engine VARCHAR, part VARCHAR, path VARCHAR)")
        for s in STREAMS:
            for name in parts_in(os.path.join(src, s)):
                p = os.path.join(src, s, name)
                cols = columns(con, p)
                if "sid" not in cols:
                    raise Stop(f"{p} has no column sid")
                blind += [f"{s}/{name}"] if "src_path" not in cols else []
                con.execute("INSERT INTO files BY NAME SELECT DISTINCT " + ", ".join(c for c in ("sid", "src_path", "parent_sid", "engine") if c in cols) + f", {_lit(p)} AS part FROM {_pq(p)}")
        if blind:
            self.warn.append(f"{len(blind)} parts do not say which file a row is from ({blind[0]}, ...): of a session under a listed one that is not in the session table either, nobody knows it")
        # the name of a file says whose it is, and not whose every line in it is. A subagent's have its parent's id, and an older Claude Code
        # began a resumed session's file with the lines of the old one: is only that file's session listed, then not all of the other one stays
        con.execute("UPDATE files SET path = CASE WHEN contains(src_path, '/subagents/') THEN split_part(src_path, '/subagents/', 1) "
                    "WHEN engine = 'claude' AND sid <> '' AND NOT contains(lower(parse_filename(src_path)), lower(sid)) THEN parse_dirpath(src_path) ELSE src_path END")
        have = columns(con, table)
        con.execute("CREATE TEMP TABLE tied(sid VARCHAR, says VARCHAR)")     # what names a listed id, and by which words
        for f, cols in (("files", ["sid", "path", "parent_sid"]), (_pq(table), have)):
            says = f"lower(concat_ws(chr(10), {', '.join(c for c in WHO if c in cols)}))"
            con.execute(f"INSERT INTO tied SELECT DISTINCT sid, {says} FROM {f} WHERE {_says(cols, self.ids)}")
            find_links(con, f, cols)
        for p in months_in(scan).values():
            con.execute(f"INSERT INTO tied SELECT sid, lower(sid) FROM (SELECT DISTINCT sid FROM {_pq(p)}) WHERE {_says(['sid'], self.ids)}")
        for i in self.ids:
            rx = _rx([i])
            # a word that is no session id but looks like one would keep half of the history here, without a sound
            n, k = con.execute(f"SELECT count(DISTINCT sid) FILTER (WHERE regexp_matches(lower(coalesce(sid, '')), '{rx}')), count(DISTINCT sid) FROM tied WHERE regexp_matches(says, '{rx}')").fetchone()
            if n > MANY:
                raise Stop(f"'{i}' names {n:,} sessions: that is no session id")
            if not n and k > MANY and not any(u.startswith(i) for x, in con.execute(f"SELECT says FROM tied WHERE regexp_matches(says, '{rx}')").fetchall() for u in UUID.findall(x)):
                raise Stop(f"'{i}' is in the path of {k:,} sessions, and it is the id of none")
            if k or self.was[i]["sessions"] or con.execute(f"SELECT count(*) FROM files WHERE {_says(['src_path'], [i])}").fetchone()[0]:
                self.hits.add(i)
        if self.rules:
            self.place(table, os.path.join(scan, "meta", "files.parquet"))
        self.under()
        if self.codex(table, os.path.join(scan, "meta", "files.parquet")):
            self.under()
        self.names = Names(self.ids, self.kids)

    def place(self, table: str, files: str) -> None:
        """Ask the lists of folders about every session: where it began says the table, and where its transcripts lie say the parts and relic-scan's list of files."""
        from .folders import Who
        assert self.rules is not None
        con, have = self.con, columns(self.con, table)
        rows = con.execute(f"SELECT {', '.join(c if c in have else 'NULL' for c in ('sid', 'parent_sid', 'cwd', 'proj'))} FROM {_pq(table)}").fetchall()
        lie = con.execute("SELECT DISTINCT sid, src_path FROM files").fetchall()
        if os.path.isfile(files) and {"file_sid", "path"} <= set(columns(con, files)):
            lie += con.execute(f"SELECT DISTINCT file_sid, path FROM {_pq(files)}").fetchall()
        self.where = Who(self.rules, rows, lie)
        for sid, line in self.where.held.items():
            self.lines[FOLDER + line.path].append(sid)
        fill(con, "links", [[sid, p] for sid, over in self.where.over.items() for p in over])      # also what only the path of a subagent's file says

    def under(self) -> None:
        """Of each listed id, and of each line of skip-folders: the sessions that it names, those that were held back for it before, and every one under one of them."""
        con = self.con
        con.execute("DELETE FROM held")
        for i in self.why:
            con.execute("DELETE FROM kids")
            if i in self.lines:
                fill(con, "kids", self.lines[i])
            else:
                con.execute(f"INSERT INTO kids SELECT DISTINCT sid FROM tied WHERE sid <> '' AND regexp_matches(says, '{_rx([i])}')")
            fill(con, "kids", self.was[i]["sessions"])
            all_kids(con)
            con.execute("INSERT INTO held SELECT DISTINCT ?, sid FROM kids", [i])
        con.execute("DELETE FROM kids")
        con.execute("INSERT INTO kids SELECT DISTINCT sid FROM held")
        self.kids = {r[0] for r in con.execute("SELECT sid FROM kids").fetchall()}

    def codex(self, table: str, files: str) -> bool:
        """A Codex transcript says in its first lines which session it was forked from, or which one began it as a sub-agent. Nothing
        else does: it lies among all others, and a fork's copies have a time of their own. Asked only for a listed one of Codex, or one
        that nothing here knows any more and that can be of Codex: such an id begins with its time. True: it has said something."""
        con, new = self.con, False
        where: dict[str, set[str]] = {}
        rolls = con.execute("SELECT DISTINCT sid, src_path FROM files WHERE engine = 'codex' AND sid <> '' AND src_path <> ''").fetchall()
        if os.path.isfile(files) and {"file_sid", "path", "engine"} <= set(columns(con, files)):      # relic-scan's: also those that are in no part yet
            rolls += con.execute(f"SELECT DISTINCT file_sid, path FROM {_pq(files)} WHERE engine = 'codex' AND file_sid <> ''").fetchall()
        for sid, path in rolls:
            where.setdefault(sid, set()).add(path)
        if {"sid", "engine"} <= set(columns(con, table)):      # one that is only there, and nobody knows its file
            for sid, in con.execute(f"SELECT DISTINCT sid FROM {_pq(table)} WHERE engine = 'codex' AND sid <> ''").fetchall():
                where.setdefault(sid, set())
        if self.kids.isdisjoint(where) and not any(re.match("01[0-9a-f]{6}(-[0-9a-f]{4}-7|$)", k.lower()) for k in (*self.kids, *set(self.ids) - self.hits)):
            return False
        for sid, paths in where.items():      # also one that stays anyway: it can be of a second listed one, and its own id can go off the list
            said: list[dict[str, Any]] = []
            for path in sorted(paths):
                try:
                    said = begins(con, path)
                except Exception:
                    continue
                if said:
                    break
            if not said:
                self.unclear += sid not in self.kids
                continue
            # not every field with an id in it: the account is one, the same in all of them. An older Codex wrote no forked_from_id: there only
            # the line behind its own says it, the first one of the old session. (One that lost its own begins with that)
            from_ = {x for d in said for x in UUID.findall(json.dumps([d.get(k) for k in ("id", "forked_from_id", "parent_thread_id", "session_id", "source")]).lower())} - {sid.lower()}
            if from_:
                con.executemany("INSERT INTO links VALUES (?, ?)", [[sid, x] for x in sorted(from_)])
                for x in from_:
                    if named(x, self.ids):      # it may be known from here alone
                        con.execute("INSERT INTO tied VALUES (?, ?)", [x, x])
                        self.hits |= {i for i in self.ids if named(x, [i])}
                new = True
            elif isinstance(said[0].get("source"), dict):     # {"subagent": "review"}: begun by one, and it does not say by which
                self.unclear += sid not in self.kids
        if self.unclear:
            self.warn.append(f"{self.unclear:,} Codex transcripts are gone, or cannot be read, or do not say which session began them: whether one of them is of a listed session, nobody knows")
        return new

    def forks(self, scan: str, table: str) -> None:
        """What else is theirs, and because of which id. `copies`: which session has one of their messages too, and at what time: the same
        words at the same time. relic-extract keeps one row of a message, of whichever session, so relic-scan's months are asked, all of
        them; and the parts, for what those lack. What the months had at an earlier push, `own` still knows: the transcript can be gone,
        and relic-scan's index a new one. `times`: when one of them wrote something."""
        con, there = self.con, months_in(scan)
        cut = {m for m, in con.execute("SELECT DISTINCT parse_filename(part, true) FROM files").fetchall()}
        con.execute("CREATE TEMP TABLE wrote(id VARCHAR, sid VARCHAR, month VARCHAR)")   # in which months one of them did, as the parts and the table say
        con.execute("INSERT INTO wrote SELECT DISTINCT h.id, f.sid, parse_filename(f.part, true) FROM files f JOIN held h USING (sid)")
        if "months" in columns(con, table):       # (no sid: a subagent's rows have another one there)
            con.execute(f"INSERT INTO wrote SELECT DISTINCT h.id, '', m FROM (SELECT sid, unnest(months) AS m FROM {_pq(table)}) JOIN held h USING (sid) WHERE m <> ''")

        def missed(rows: list[Any]) -> list[Any]:
            """Those that nobody has given up. What was said to a dry run is not kept."""
            for i, m, _ in () if self.dry else rows:
                self.lost_months[i] |= {m} & self.word
            return [r for r in rows if r[1] not in self.word | self.lost_months[r[0]]]
        only = "and only there it says whether a fork took messages of a listed session along (docs/IMPORT.md)"
        if not there:
            raise Stop(f"relic-scan has no month at all in {scan}, {only}. Move that folder away and run relic-scan again: it reads what is still there")
        need = con.execute("SELECT DISTINCT *, 1 FROM (SELECT id, month FROM wrote UNION ALL SELECT id, month FROM seen JOIN held USING (sid))").fetchall()
        gone = missed([r for r in need if r[1] in cut and r[1] not in there])
        asks = [f"relic-scan has no {', '.join(sorted({r[1] for r in gone}))} in {scan}, {only}"] if gone else []
        con.execute("CREATE TEMP TABLE beside(sid VARCHAR, ts VARCHAR, id VARCHAR)")      # who wrote something at the very moment that one of them did
        con.execute("CREATE TEMP TABLE met(sid VARCHAR, ts VARCHAR, id VARCHAR, answer BOOLEAN)")      # by what a copy is known; answer: by a short one of a tool, and nothing else at that moment
        con.execute("CREATE TEMP TABLE forks(id VARCHAR, sid VARCHAR, ask BOOLEAN)")      # who has messages of theirs; ask: also of one that was not read to its end
        # (an older relic-scan has no line of a session whose transcript is gone, a newer one says that it has 0 of them)
        con.execute(f"CREATE TEMP TABLE living AS SELECT sid FROM {_pq(table)} WHERE sid IS NOT NULL" + (" AND coalesce(copies, 1) > 0" if "copies" in columns(con, table) else ""))
        mine, another = "coalesce(sid IN (SELECT sid FROM kids), false)", "(o.sid, t.id) NOT IN (SELECT (sid, id) FROM held)"     # one that does not stay because of the same id
        self.whole(there, os.path.join(scan, "meta", "files.parquet"))
        # what a subagent wrote has the id of its session. Has the index no more than that of one, then it has not read that one
        each = "unnest(CASE WHEN len(sources) > 0 THEN sources ELSE [''] END)"       # a row that names no file is one row as well
        con.execute("CREATE TEMP TABLE partly AS SELECT sid FROM held EXCEPT SELECT sid FROM living")
        for p in there.values() if con.execute("SELECT count(*) FROM partly").fetchone()[0] else ():
            rows, its = _pq(p), "true"
            if "sources" in columns(con, p):
                rows = f"(SELECT sid, lower(sid) AS low, lower({each}) AS file FROM {rows} WHERE sid IN (SELECT sid FROM partly))"
                its = ("NOT contains(file, '/' || low || '/subagents/') "       # (an older Claude Code had them beside it)
                       "AND (contains(file, '/subagents/') OR NOT regexp_matches(file, '/agent-[^/]*$') OR contains(regexp_extract(file, '[^/]*$'), low))")
            con.execute(f"DELETE FROM partly WHERE sid IN (SELECT sid FROM {rows} WHERE {its})")
        for m, p in there.items():
            cols, src = columns(con, p), _pq(p)
            files = "lower(array_to_string(sources, chr(10)))" if "sources" in cols else "''"
            # an older Claude Code began a resumed session's file, called like that one, with the lines of the old one: also with those of months
            # in which the resumed one has written nothing itself
            con.execute("CREATE OR REPLACE TEMP TABLE stood(sid VARCHAR, ts VARCHAR, id VARCHAR)")
            if "sources" in cols:
                con.execute(f"CREATE OR REPLACE TEMP TABLE stands AS SELECT DISTINCT sid, ts, regexp_extract(file, '({UUID.pattern})[^/]*$', 1) AS file FROM ("
                            f"SELECT sid, coalesce(ts, '') AS ts, lower(unnest(sources)) AS file FROM {src} WHERE engine = 'claude' AND sid <> '') WHERE NOT contains(file, lower(sid))")
                con.execute("DELETE FROM stands WHERE file = ''")
                con.execute("INSERT INTO copies SELECT DISTINCT o.file, '-', t.id FROM stands o JOIN held t USING (sid) WHERE (o.file, t.id) NOT IN (SELECT (lower(sid), id) FROM held)")
                con.execute(f"INSERT INTO stood SELECT DISTINCT o.sid, o.ts, t.id FROM stands o JOIN (SELECT id, lower(sid) AS file FROM held UNION SELECT id, id FROM listed) t ON starts_with(o.file, t.file) WHERE {another}")
                con.execute("INSERT INTO copies SELECT * FROM stood EXCEPT SELECT * FROM copies")
                con.execute("INSERT INTO met SELECT *, false FROM stood")
            # a fork of a compacted session has no line from before that, only the summary, and it names the transcript
            if "text" in cols:
                con.execute(f"CREATE OR REPLACE TEMP TABLE summed AS SELECT o.*, t.id, bool_or(t.sid IN (SELECT sid FROM whole)) AS read FROM (SELECT DISTINCT sid, coalesce(ts, '') AS ts, "
                            f"lower(unnest(regexp_extract_all(text, '{PLAN}[^\\n]*/([^/\\n]+)[.]jsonl', 1))) AS file FROM {src} WHERE starts_with(text, '{SUMMARY}') AND sid <> '') o "
                            f"JOIN (SELECT id, sid FROM held UNION SELECT id, id FROM listed) t ON starts_with(o.file, lower(t.sid)) WHERE {another} GROUP BY ALL")
                con.execute("INSERT INTO copies SELECT DISTINCT sid, ts, id FROM summed EXCEPT SELECT * FROM copies")
                con.execute("INSERT INTO met SELECT sid, ts, id, false FROM summed")
                con.execute("INSERT INTO forks SELECT id, sid, NOT read FROM summed")
            if not con.execute(f"SELECT count(*) FROM {src} WHERE {mine} OR sid IN (SELECT sid FROM copies) OR ts IN (SELECT ts FROM own)").fetchone()[0]:
                continue
            con.execute(f"INSERT INTO seen SELECT DISTINCT sid, '{m}' FROM {src} WHERE {mine} AND sid NOT IN (SELECT sid FROM partly) EXCEPT SELECT * FROM seen")
            # when one of them wrote that was read to its end
            con.execute(f"CREATE OR REPLACE TEMP TABLE here AS SELECT DISTINCT ts, x.id FROM {src} JOIN held x USING (sid) WHERE ts <> '' AND sid IN (SELECT sid FROM whole) UNION SELECT ts, id FROM stood")
            mark = mark_of(cols)
            con.execute(f"CREATE OR REPLACE TEMP TABLE own_now AS SELECT DISTINCT ts, {mark} AS words, x.id FROM {src} JOIN held x USING (sid) WHERE ts <> ''")
            # a copy that is known counts as one of their messages: a fork of the fork has it too
            con.execute(f"INSERT INTO own SELECT * FROM own_now UNION SELECT ts, {mark}, x.id FROM {src} JOIN copies x USING (sid, ts) WHERE ts <> '' EXCEPT SELECT * FROM own")
            con.execute(f"CREATE OR REPLACE TEMP TABLE said AS SELECT DISTINCT sid, ts, {mark} AS words, {files} AS files, {answer_of(cols)} AS answer FROM {src} WHERE ts IN (SELECT ts FROM own) AND sid IS NOT NULL")
            # what stands in a listed one's file, or under its folder, is no copy, whatever its id
            con.execute(f"CREATE OR REPLACE TEMP TABLE named AS SELECT DISTINCT w.sid, w.ts, l.id FROM (SELECT sid, ts, unnest(regexp_extract_all(files, '{_rx(self.ids)}[0-9a-z_-]*')) AS word FROM said) w JOIN listed l ON contains(w.word, l.id)")
            another_file = f"{another} AND (o.sid, ts, t.id) NOT IN (SELECT (sid, ts, id) FROM named)"
            # also what two listed ones have of each other: one of the two can go off the list
            con.execute(f"CREATE OR REPLACE TEMP TABLE same AS SELECT DISTINCT o.sid, ts, t.id FROM said o JOIN own t USING (ts, words) WHERE words <> '' AND {another_file}")
            con.execute("INSERT INTO copies SELECT * FROM same EXCEPT SELECT * FROM copies")
            # (`own` can have words of the other one, from a copy that was known. What the month has of the listed one's at that moment says more)
            con.execute(f"INSERT INTO met SELECT o.sid, ts, t.id, bool_and(answer) FROM said o JOIN own t USING (ts, words) WHERE words <> '' AND {another_file} "
                        "AND ((ts, words, t.id) IN (SELECT (ts, words, id) FROM own_now) OR (ts, t.id) NOT IN (SELECT (ts, id) FROM own_now)) GROUP BY ALL")
            con.execute("INSERT INTO forks SELECT id, sid, bool_or((ts, id) NOT IN (SELECT (ts, id) FROM here)) FROM same GROUP BY ALL")
            con.execute(f"INSERT INTO beside SELECT o.sid, ts, t.id FROM said o JOIN (SELECT DISTINCT ts, id FROM own) t USING (ts) WHERE {another_file}")
        self.by_chance(there)
        # a fork has their messages at their old times: also one that relic-scan has in other words by now, or without any
        con.execute("INSERT INTO copies SELECT * FROM beside WHERE (sid, id) IN (SELECT (sid, id) FROM copies) EXCEPT SELECT * FROM copies")
        con.execute(f"INSERT INTO times SELECT DISTINCT id, {quarter('ts')} AS q FROM own WHERE q IS NOT NULL")
        bare = missed([r for r in con.execute("SELECT DISTINCT id, month, sid FROM wrote WHERE sid <> '' AND (sid, month) NOT IN (SELECT (sid, month) FROM seen)").fetchall() if r[1] in there])
        if bare:
            asks.append(f"relic-scan's {', '.join(sorted({r[1] for r in bare}))} in {scan} has no row of {len({r[2] for r in bare}):,} sessions that stay here, or only what a subagent wrote, though the parts have some (is its index a new one?), {only}")
        ask = "SELECT DISTINCT id, sid FROM forks WHERE ask"
        old = {(i, s) for i in self.why for s in self.settled[i]}
        old |= self.sure_of(set(con.execute(ask).fetchall()) - old, old, list(there.values()), os.path.join(scan, "meta", "files.parquet"))
        for p, in con.execute(f"SELECT DISTINCT part FROM files WHERE sid IN (SELECT sid FROM kids) OR {_says(['src_path'], self.ids)}").fetchall():
            own, _, cols = rows_of(con, p, self.ids)
            if {"ts", "text"} <= set(cols):
                key = "key" in cols and not con.execute(f"SELECT count(*) FROM {_pq(p)} WHERE key IS NULL").fetchone()[0]   # who never embeds needs none
                what = f"concat_ws(chr(10), {'key' if key else 'md5(text)'}, ts)"
                con.execute(f"CREATE OR REPLACE TEMP TABLE theirs AS SELECT h.id, ts, {what} AS what, bool_or(sid IN (SELECT sid FROM whole)) AS read FROM {_pq(p)} JOIN held h USING (sid) GROUP BY ALL")
                for i in self.by_path(p):
                    con.execute(f"INSERT INTO theirs SELECT DISTINCT '{i}', ts, {what}, true FROM {_pq(p)} WHERE {_says(cols, [i])}")
                # (whoever has the same words at the same time has the time: asked first, it saves putting the other rows' words together, #522)
                file = "lower(coalesce(src_path, ''))" if "src_path" in cols else "''"
                con.execute(f"CREATE OR REPLACE TEMP TABLE same AS SELECT o.sid, o.ts, t.id, bool_or(t.read) AS read FROM (SELECT sid, coalesce(ts, '') AS ts, {what} AS what, {file} AS file, {answer_of(cols)} AS answer FROM {_pq(p)} r "
                            f"WHERE sid IS NOT NULL AND (r.ts IS NULL OR r.ts IN (SELECT ts FROM theirs)) AND (NOT {own} OR {mine})) o JOIN theirs t USING (what) WHERE {another} AND NOT contains(o.file, t.id) "
                            "AND NOT (o.answer AND (o.sid, o.ts, t.id) IN (SELECT (sid, ts, id) FROM chance)) GROUP BY ALL")
                con.execute("INSERT INTO copies SELECT sid, ts, id FROM same EXCEPT SELECT * FROM copies")
                con.execute("INSERT INTO forks SELECT id, sid, bool_or(NOT read) FROM same WHERE sid <> '' GROUP BY ALL")
        for t in ("chance", "beside"):      # the parts know more of such a session: it was no chance
            con.execute(f"INSERT INTO copies SELECT * FROM {t} WHERE (sid, id) IN (SELECT (sid, id) FROM chance) AND (sid, id) IN (SELECT (sid, id) FROM copies) EXCEPT SELECT * FROM copies")
        # its messages up to the last scan are marked. What it wrote after that, and before a fork was made, nobody can tell from the fork's own
        new = {(i, s) for i, s in set(con.execute(ask).fetchall()) - old if s not in self.kids}
        told = {(i, s) for i, s in new for w in self.word if is_id(w) and s.lower().startswith(w)}
        if new - told:
            asks.append("a transcript of a listed session is gone, or only a copy of it is there, and nobody can say whether its forks have more of it than relic-scan ever read (docs/IMPORT.md). "
                        f"List them too: {' '.join(sorted({s for _, s in new - told}))}; or, when you know that they have none (one can be the session that the listed one was forked from), "
                        "RELIC5_SKIP_LOST with their ids lets them go")
        if asks:
            raise Stop("; ".join(asks))
        for i, s in {*old, *con.execute(f"SELECT DISTINCT id, sid FROM forks EXCEPT {ask}").fetchall(), *(() if self.dry else told)}:     # a dry run takes no answer
            self.settled[i].add(s)
        self.requests(list(there.values()))
        for sid, in con.execute("SELECT DISTINCT sid FROM copies WHERE sid <> '' AND sid NOT IN (SELECT sid FROM kids) ORDER BY 1").fetchall():
            self.copies[str(sid)] += 0
        self.hits |= {i for i, in con.execute("SELECT DISTINCT id FROM copies").fetchall()}

    def by_chance(self, there: dict[str, str]) -> None:
        """Out of `copies` into `chance`: who has nothing of a listed one but short answers of tools, each in the same millisecond (#421). Two sessions on a
        busy machine can get the same one at the same time, and an earlier push took that for a fork. A fork has more. And it begins with the lines that
        it took along: up to the last moment that both have, its moments are the listed one's, whatever its words are by now. The other one had most of
        them for itself."""
        con = self.con
        con.execute("CREATE TEMP TABLE chance AS SELECT * FROM copies WHERE (sid, id) IN (SELECT (c.sid, c.id) FROM copies c LEFT JOIN met m USING (sid, ts, id) WHERE NOT contains(c.ts, '~') "
                    "AND (m.answer IS NOT NULL OR (c.sid, c.ts, c.id) NOT IN (SELECT (sid, ts, id) FROM beside)) "      # both wrote then, and not the same: it says nothing
                    "GROUP BY c.sid, c.id HAVING bool_and(coalesce(m.answer, false)))")
        if not con.execute("SELECT count(*) FROM chance").fetchone()[0]:
            return
        rows = " UNION ALL ".join(f"SELECT sid, ts FROM {_pq(p)} WHERE ts <> '' AND sid IN (SELECT sid FROM chance)" for p in there.values())
        con.execute(f"CREATE TEMP TABLE moments AS SELECT DISTINCT c.sid, c.id, ts, (ts, c.id) IN (SELECT (ts, id) FROM own) AS theirs FROM ({rows}) JOIN (SELECT DISTINCT sid, id FROM chance) c USING (sid)")
        con.execute("DELETE FROM chance WHERE (sid, id) IN (SELECT (sid, id) FROM (SELECT *, max(ts) FILTER (WHERE theirs) OVER (PARTITION BY sid, id) AS last FROM moments) "
                    "WHERE ts <= last GROUP BY sid, id HAVING 2 * count(*) FILTER (WHERE theirs) >= count(*))")
        for table in ("copies", "forks"):
            con.execute(f"DELETE FROM {table} WHERE (sid, id) IN (SELECT (sid, id) FROM chance)")
        for sid, i in con.execute("SELECT DISTINCT sid, id FROM chance").fetchall():
            self.settled[i].discard(sid)

    def requests(self, months: list[str]) -> None:
        """Into `copies`: the tool calls that a session with messages of a listed one has sent to the model again. Claude Code writes its requests down as
        well. The first one of a fork has the whole conversation in it, with the fork's id and time; and a message can be there in a longer text. The words
        have a type of their own (`rows_of`). A tool call has none, but it keeps its id: the first one with it is the call, and the later ones are requests.
        Into `times`: when that was. A model that made a reading of this quarter hour has read it all."""
        con = self.con
        con.execute("CREATE TEMP TABLE calls(sid VARCHAR, ts VARCHAR, kind VARCHAR, call VARCHAR)")
        con.execute("CREATE TEMP TABLE sent(sid VARCHAR, ts VARCHAR, request BOOLEAN, words VARCHAR)")
        for p in months if con.execute("SELECT count(*) FROM copies").fetchone()[0] else ():
            con.execute(f"INSERT INTO calls SELECT DISTINCT sid, ts, kind, call_id FROM {_pq(p)} WHERE call_id <> '' AND (sid IN (SELECT sid FROM copies) OR sid IN (SELECT sid FROM kids))")
            if "type" in (cols := columns(con, p)):
                con.execute(f"INSERT INTO sent SELECT DISTINCT sid, ts, type = '{REQUEST}', {mark_of(cols)} FROM {_pq(p)} WHERE {AGAIN} AND sid IN (SELECT sid FROM copies)")
        con.execute(f"INSERT INTO times SELECT DISTINCT id, {quarter('ts')} AS q FROM (SELECT *, min(ts) FILTER (WHERE request) OVER (PARTITION BY sid) AS first FROM sent) JOIN (SELECT DISTINCT sid, id FROM copies) USING (sid) "
                    "WHERE q IS NOT NULL AND (NOT request OR ts = first OR (words, id) IN (SELECT (words, id) FROM own WHERE words <> ''))")
        con.execute("INSERT INTO copies SELECT DISTINCT a.sid, concat(a.ts, '~', a.kind), c.id FROM (SELECT *, min(ts) OVER (PARTITION BY kind, call) AS first FROM calls) a "
                    "JOIN (SELECT DISTINCT sid, id FROM copies) c USING (sid) WHERE a.ts > a.first EXCEPT SELECT * FROM copies")

    def whole(self, there: dict[str, str], files: str) -> None:
        """Which sessions relic-scan has read to their end, as far as anybody can know: every transcript of theirs that it ever read, or that a push saw,
        is still there, and no shorter. (One that was moved in its home has its name still; relic-scan goes on naming the old place.) When one is gone, a
        copy of it does not help, how new it may be: nobody knows what came into the first one after the last scan. A copy is a file in another home, or
        one that a push saw beside the first, or one that was put there: out of a backup, or by bin/claude-sync from the other home."""
        con = self.con
        if not os.path.isfile(files) or not {"path", "lines", "file_sid", "engine"} <= set(columns(con, files)):
            con.execute("CREATE TEMP TABLE whole AS SELECT sid FROM living")
            return
        # a subagent's file has the id of its session, and an older Claude Code began a resumed session's file with the lines of the old one
        its = (f"NOT contains(path, '/subagents/') AND NOT regexp_matches(path, '/agent-[^/]*$') AND "
               f"(engine <> 'claude' OR contains(lower(parse_filename(path)), lower(sid)) OR NOT regexp_matches(lower(parse_filename(path)), '{UUID.pattern}'))")
        con.execute("CREATE TEMP TABLE before AS SELECT DISTINCT sid, path FROM places")
        con.execute(f"INSERT INTO places SELECT sid, path, lines FROM (SELECT file_sid AS sid, path, lines, engine FROM {_pq(files)}) WHERE sid IN (SELECT sid FROM held) AND {its}")
        for p in there.values():
            if "sources" in columns(con, p):
                con.execute("INSERT INTO places SELECT sid, path, max(line) FROM (SELECT sid, engine, regexp_extract(file, '^[^:]*:(.*):[0-9]+$', 1) AS path, try_cast(regexp_extract(file, '[0-9]+$') AS BIGINT) AS line "
                            f"FROM (SELECT sid, engine, unnest(sources) AS file FROM {_pq(p)} WHERE sid IN (SELECT sid FROM held))) WHERE {its} GROUP BY ALL")
        con.execute("CREATE OR REPLACE TEMP TABLE places AS SELECT sid, path, max(lines) AS lines FROM places GROUP BY ALL")
        home = "regexp_extract({}.path, '^(.*)/(projects|sessions|archived_sessions)/', 1)"
        con.execute(f"CREATE TEMP TABLE whole AS SELECT sid FROM places WHERE sid IN (SELECT sid FROM held) EXCEPT SELECT sid FROM places WHERE (sid, path) NOT IN (SELECT (p.sid, p.path) FROM places p JOIN {_pq(files)} f "
                    f"ON parse_filename(p.path) = parse_filename(f.path) WHERE f.lines >= p.lines AND (f.path = p.path OR {home.format('f')} <> '' AND {home.format('f')} = {home.format('p')} "
                    "AND ((p.sid, p.path) NOT IN (SELECT (sid, path) FROM before) OR (p.sid, f.path) NOT IN (SELECT (sid, path) FROM before))))")
        con.execute(f"DELETE FROM places WHERE sid IN (SELECT sid FROM whole) AND path NOT IN (SELECT path FROM {_pq(files)})")      # it was moved: from now on the new place counts
        for sid, paths in con.execute("SELECT sid, list(path) FROM places WHERE sid IN (SELECT sid FROM whole) GROUP BY 1").fetchall():
            if (put := [put_there(p) for p in paths if born(p)]) and all(put):
                con.execute("DELETE FROM whole WHERE sid = ?", [sid])
        # the table knows a file as it was when relic-scan looked. A session goes on, and the last run can have looked at a part of the disk only (--only), or
        # was stopped. When one was written since, it is read here: a fork has these lines at their old times
        if "size" in columns(con, files):
            for sid, path, engine, size, lines in con.execute(f"SELECT p.sid, path, f.engine, f.size, f.lines FROM places p JOIN {_pq(files)} f USING (path) WHERE p.sid IN (SELECT sid FROM whole)").fetchall():
                now = look(path)[:1]
                if engine == "claude" and now > (size,):
                    fill(con, "own", [[t, "", i] for t in since(path, lines) for i, in con.execute("SELECT id FROM held WHERE sid = ?", [sid]).fetchall()])
                elif now != (size,):
                    con.execute("DELETE FROM whole WHERE sid = ?", [sid])

    def sure_of(self, new: set[tuple[str, str]], old: set[tuple[str, str]], months: list[str], files: str) -> set[tuple[str, str]]:
        """About which of these new forks there is nothing to ask. One in which nobody went on: all that it has is marked, and stays here.
        And one that goes on from a fork that an earlier push knew: they have a line that this one wrote itself. It has no more of the listed
        session than that one, and what that one has is marked. (Of a new one nobody can say that, even if it is listed: the line can be the listed session's)
        And one whose file is older than every line in it that is not marked. A fork's file is made after the lines that it takes along. So those are its
        own; it can also be that it is no fork, and the listed one was made from it."""
        con, more, made = self.con, set(), set()
        if not new:
            return set()
        con.execute("CREATE TEMP TABLE kin(id VARCHAR, sid VARCHAR, known VARCHAR, made BIGINT)")
        fill(con, "kin", [[i, s, "no", "0"] for i, s in new] + [[i, s, "yes", "0"] for i, s in old])
        if os.path.isfile(files):
            of = f"SELECT file_sid, path FROM {_pq(files)} WHERE file_sid IN (SELECT sid FROM kin) AND contains(parse_filename(path), file_sid)"      # (a subagent's is called otherwise)
            for sid, t in sorted((sid, t) for sid, p in con.execute(of).fetchall() if (t := born(p))):       # the first one of its files, if there are copies
                con.execute("UPDATE kin SET made = ? WHERE sid = ? AND made = 0", [int(t * 1000) - 500, sid])      # its first line is a tenth of a second older
        for p in months:
            cols = columns(con, p)
            go = f"NOT coalesce({AGAIN}, false)" if "type" in cols else "true"      # the others stay here in any case
            con.execute(f"CREATE OR REPLACE TEMP TABLE alone AS SELECT DISTINCT id, sid, known, made, ts, words FROM (SELECT sid, coalesce(ts, '') AS ts, {mark_of(cols)} AS words FROM {_pq(p)} WHERE {go}) JOIN kin USING (sid) "
                        "WHERE words <> '' AND (ts, words, id) NOT IN (SELECT (ts, words, id) FROM own) AND (sid, ts, id) NOT IN (SELECT (sid, ts, id) FROM copies)")
            more |= set(con.execute("SELECT DISTINCT id, sid FROM alone WHERE known = 'no' AND (made = 0 OR coalesce(epoch_ms(try_cast(replace(ts, 'Z', '') AS TIMESTAMP)) < made, true))").fetchall())
            made |= set(con.execute("SELECT DISTINCT a.id, a.sid FROM alone a JOIN alone b USING (id, ts, words) WHERE ts <> '' AND a.known = 'no' AND b.known = 'yes'").fetchall())
        return (new - more) | made

    def by_path(self, p: str) -> list[str]:
        """The listed ids of which this part has rows with the id of another session, so that only the path says it: mostly none. A subagent's
        have its parent's, also when that one is listed too: it can go off the list."""
        return [i for i in self.ids if self.con.execute(f"SELECT count(*) FROM files WHERE part = {_lit(p)} AND {_says(['src_path'], [i])} AND (sid, '{i}') NOT IN (SELECT (sid, id) FROM held)").fetchone()[0]]

    def vault(self, p: str) -> None:
        """The vault notes with an id of theirs in them, judged like the memory notes: a retrospective names its session. All of such a note
        stays."""
        if os.path.isfile(p):
            fill(self.con, "notes", sorted({path for path, t in self.names.notes(self.con, p) if self.is_mine(t)}))

    def may_go(self, notes: str, vaults: str) -> None:
        """Into `go`: with a list of folders, the sessions and the vaults that it lets go. All others stay, and so does whatever nobody can place."""
        if self.where is None:
            return
        self.go = self.where.going - self.kids
        if os.path.isfile(notes):
            cats: dict[str, set[str]] = {}
            for sid, cat in self.con.execute(f"SELECT DISTINCT sid, {'cat' if 'cat' in columns(self.con, notes) else 'NULL'} FROM {_pq(notes)} WHERE sid <> ''").fetchall():
                cats.setdefault(sid, set()).add(str(cat or ""))
            there = self.vaults_in(vaults)
            of = {f"vault:{v.get('id')}": v for v in there}

            def may(sid: str, cat: str) -> bool:      # an id counts for a vault of that name only: an older relic-scan gave it to another one later (vaults.py)
                v = of.get(sid)
                them = [v] if v and cat in ("", v.get("name")) else [v for v in there if v.get("name") == cat]
                return bool(them) and all(map(self.vault_goes, them))
            self.go |= {sid for sid, names in cats.items() if all(may(sid, c) for c in names)}
        fill(self.con, "go", sorted(self.go))

    @staticmethod
    def vaults_in(p: str) -> list[dict[str, Any]]:
        if not os.path.isfile(p):
            return []
        with open(p, encoding="utf-8") as f:
            return [v for v in json.load(f).get("vaults") or [] if isinstance(v, dict)]

    def vault_goes(self, v: dict[str, Any]) -> bool:
        return not self.rules or self.rules.vault_goes(str(v.get("path") or ""), [str(x) for x in v.get("links") or []])

    def planned(self) -> None:
        """Which session carries out what a listed one planned: its first message has the whole plan and the path of the old transcript."""
        con = self.con
        months = {m for m, in con.execute("SELECT DISTINCT month FROM seen WHERE month LIKE '____-__'").fetchall()}
        months |= {f"{int(m[:4]) + int(m[5:]) // 12}-{int(m[5:]) % 12 + 1:02d}" for m in months}      # it can be the 1st by now
        found: set[str] = set()
        for p, in con.execute("SELECT DISTINCT part FROM files WHERE part LIKE '%/text/%'").fetchall():
            if os.path.basename(p)[:-len(".parquet")] in months and "text" in columns(con, p):
                rest = f"FROM {_pq(p)} WHERE contains(text, '{PLAN}') AND sid <> '' AND sid NOT IN (SELECT sid FROM kids)" + (f" AND NOT {STAYS}" if self.rules else "")
                found |= {str(r[0]) for r in con.execute(f"SELECT DISTINCT sid {rest} AND regexp_matches(lower(text), '{_rx(self.ids)}')").fetchall()}
                if self.lines:
                    found |= {str(r[0]) for r in con.execute(f"SELECT DISTINCT sid FROM (SELECT sid, lower(unnest(regexp_extract_all(text, '{PLAN}[^\n]*/([^/\n]+)[.]jsonl', 1))) AS file {rest}) "
                                                             "WHERE file IN (SELECT lower(sid) FROM held)").fetchall()}
        self.plans = sorted(found)

    def remember(self) -> dict[str, Held]:
        """What is held back now, per listed id and per line of skip-folders, for the next push."""
        out, told = {}, self.con.execute
        for i in self.why:
            out[i] = {"sessions": [r[0] for r in told(f"SELECT DISTINCT sid FROM held WHERE id = {_lit(i)} ORDER BY 1").fetchall()],
                      "copies": [list(r) for r in told(f"SELECT DISTINCT sid, ts FROM copies WHERE id = {_lit(i)} ORDER BY ALL").fetchall()],
                      "times": [r[0] for r in told(f"SELECT DISTINCT quart FROM times WHERE id = {_lit(i)} ORDER BY 1").fetchall()],
                      "seen": [list(r) for r in told(f"SELECT DISTINCT sid, month FROM seen JOIN held USING (sid) WHERE id = {_lit(i)} ORDER BY ALL").fetchall()],
                      "own": [list(r) for r in told(f"SELECT DISTINCT ts, words FROM own WHERE id = {_lit(i)} ORDER BY ALL").fetchall()],
                      "lost": sorted(self.lost_months[i]),
                      "forks": sorted(self.settled[i])}
        return out

    def parquet(self, rel: str, p: str) -> None:
        """One parquet file into the view: the file itself when no row stays here, else a copy without them."""
        self.files[rel], dst, con, src = p, os.path.join(self.out, rel), self.con, _pq(p)
        own, copied, cols = rows_of(con, p, self.ids)
        theirs = own
        if self.rules:
            own, copied, cols = rows_of(con, p, self.ids, True)
        title = "title" in cols and rel.startswith("meta/") and bool(self.copies)
        total, = con.execute(f"SELECT count(*) FROM {src}").fetchone()
        # one question to the file, and all others to its answer (#522): whatever is counted below is of a row that stays here. What is
        # written, though, asks the rule itself once more, and `check` reads all of that again with a plainer one
        q = "NULL"
        if "ts" in cols:
            q = quarter("nullif(ts, '')")
            if "ts_th" in cols:
                q = f"coalesce(strftime(time_bucket(INTERVAL 15 MINUTE, try_cast(ts_th[:16] AS TIMESTAMP)), '%Y-%m-%d %H:%M'), {q})"
        paths = self.by_path(p) if "ts" in cols else []
        more = {"theirs": theirs if self.rules else "own", "nowhere": STAYS if self.rules else "false", **{f"path{k}": _says(cols, [i]) for k, i in enumerate(paths)}}
        con.execute(f"CREATE OR REPLACE TEMP TABLE staying AS SELECT sid, {'msgkey' if 'msgkey' in cols else 'NULL'} AS msgkey, own, copied, {q} AS quart, {', '.join(f'{x} AS {name}' for name, x in more.items())} "
                    f"FROM (SELECT *, {own} AS own, {copied} AS copied FROM {src}) WHERE own OR copied")
        n, = con.execute("SELECT count(*) FROM staying WHERE own").fetchone()
        for sid, k in con.execute("SELECT sid, count(*) FROM staying WHERE copied GROUP BY 1").fetchall() if self.copies else []:
            n += k
            if sid:
                self.copies[str(sid)] += k
        self.should[rel] = total - n
        if not n and not title:
            self.cache["files"].pop(rel, None)
            bring(p, dst, copy=rel.startswith("meta/"))
            return
        self.rows[rel.split("/")[0]] += n
        con.execute("INSERT INTO gone SELECT DISTINCT msgkey FROM staying WHERE msgkey IS NOT NULL AND (theirs OR copied)")
        con.execute("INSERT INTO times SELECT DISTINCT h.id, quart FROM staying JOIN held h USING (sid) WHERE quart IS NOT NULL")     # a row without a time is in no stretch of time
        for k, i in enumerate(paths):
            con.execute(f"INSERT INTO times SELECT DISTINCT '{i}', quart FROM staying WHERE path{k} AND quart IS NOT NULL")
        if self.rules:       # and those that nobody can place
            con.execute("INSERT INTO times SELECT DISTINCT '', quart FROM staying WHERE nowhere AND quart IS NOT NULL")
        st = os.stat(p)
        sig: list[Any] = [st.st_size, st.st_mtime_ns]
        if self.rules:           # whose rows are left out: a new session elsewhere changes nothing here
            sig += [con.execute("SELECT md5(string_agg(DISTINCT coalesce(sid, ''), ' ' ORDER BY coalesce(sid, ''))) FROM staying WHERE nowhere").fetchone()[0]]
        con.execute("DROP TABLE staying")      # its memory is needed for the writing
        if self.cache["files"].get(rel) != sig or not os.path.isfile(dst) or os.path.samefile(dst, p):
            what = "* REPLACE (CASE WHEN sid IN (SELECT sid FROM copies) THEN NULL ELSE title END AS title)" if title else "*"
            write_parquet(con, f"SELECT {what} FROM {src} WHERE NOT {own} AND NOT {copied}", dst)
            alike(p, dst)
            self.cache["files"][rel] = sig

    def notes_in(self, p: str) -> tuple[int, int]:
        """Of the vault notes: how many are in the view, and how many there are."""
        go, n = (self.con.execute(f"SELECT count(DISTINCT (sid, {'path' if 'path' in columns(self.con, f) else 'msgkey'})) FROM {_pq(f)}").fetchone()[0] if os.path.isfile(f) else 0
                 for f in (os.path.join(self.out, "vault", os.path.basename(p)), p))
        return go, n

    def readings(self, folder: str) -> int:
        from .readings import window
        only = self.rules is not None and self.rules.only is not None      # a model read all sessions of a stretch together, also those that stay
        by_day: dict[str, list[str]] = {}
        for t, in self.con.execute("SELECT DISTINCT quart FROM times").fetchall():
            by_day.setdefault(t[:10], []).append(t)

        def in_time(d: Any) -> bool:
            w = window(str(d["unit"]))
            if w and not only and not any(w[1] <= t < w[2] for t in by_day.get(w[1][:10], ())):
                return False
            self.units.append(str(d["unit"]))   # a unit nobody can place in time stays here as well
            return True
        known = {r[0] for r in self.con.execute(f"SELECT sid FROM files UNION SELECT sid FROM {_pq(os.path.join(self.out, '.sessions.parquet'))}").fetchall()}

        def of_them(d: Any) -> bool:
            self.lost |= {str(d["sid"])} - known
            return (named(d["sid"], self.ids) or str(d["sid"]) in self.kids or str(d["sid"]) in self.copies or str(d["sid"]) not in known
                    or bool(self.rules) and str(d["sid"]) not in self.go)
        n = 0
        for name, stays in (("readings", in_time), ("session-readings", of_them)):
            p, rel = os.path.join(folder, name + ".jsonl"), f"report/{name}.jsonl"
            if os.path.isfile(p):
                self.files[rel] = p
                n += without_lines(p, os.path.join(self.out, rel), stays)
        return n

    def memory(self, homes: list[str]) -> int:
        """The memory notes that may go, per home in a folder named after it: the push refuses a home that has none."""
        d, n, there = os.path.join(self.out, "notes"), 0, 0
        shutil.rmtree(d, ignore_errors=True)
        for h in homes:
            top = os.path.join(h, "projects")
            if not os.path.isdir(top):
                continue
            to = os.path.join(d, h.replace("/", "%"))
            os.makedirs(to)
            alike(top, to)
            for e in os.scandir(top):          # rsync goes into no link either
                src = os.path.join(e.path, "memory")
                if e.is_dir(follow_symlinks=False) and os.path.isdir(src) and not os.path.islink(src):
                    there += (all_of := sum(f.endswith(".md") for f in os.listdir(src)))
                    if (self.is_mine(e.name)       # the project of a session that worked in its scratchpad
                            or self.rules and self.where and not self.rules.name_goes(e.name, self.where.real.get(e.name, []))):
                        n += all_of
                        continue
                    n += folder_of_notes(src, os.path.join(to, e.name, "memory"), self.is_mine)
        self.count["memory notes"] = max(there - n, 0), there
        return n

    def lists(self, scan: str) -> None:
        """relic-scan's two lists: of months.json only the seals (its last time and its counts are of all sessions), of vaults.json no
        vault in a folder with a listed id, and none that a list of folders keeps here."""
        for name in ("months.json", "vaults.json"):
            p, rel = os.path.join(scan, name), f"meta/{name}"
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    j = json.load(f)
                if name == "months.json":
                    j = {"months": [{k: m[k] for k in SEALS if k in m} for m in j.get("months", [])]}
                elif isinstance(j.get("vaults"), list):
                    j["vaults"] = [v for v in j["vaults"] if not named(json.dumps([v.get("path"), v.get("name")]), self.ids) and self.vault_goes(v)]
                self.files[rel] = p
                put(os.path.join(self.out, rel), json.dumps(j))
                alike(p, os.path.join(self.out, rel))

    def tidy(self) -> None:
        """What is gone at the source goes here too (a hard link keeps a replaced part's space in use)."""
        for s in (*COUNTED, "meta", "report"):
            d = os.path.join(self.out, s)
            for f in os.listdir(d) if os.path.isdir(d) else []:
                if f"{s}/{f}" not in self.files:
                    os.remove(os.path.join(d, f))

    def check(self) -> None:
        """Read the finished view again, all of it, with a plainer question than the one that built it. No row of theirs may be in it,
        and no other one may be missing: the push would take that one off the hub."""
        begins = {"sid": ("",), "parent_sid": ("",), "base": ("",), "src_path": ("/",), "path": ("/",), "proj": ("-", "/"), "cwd": ("-", "/")}
        for rel, should in self.should.items():
            src = _pq(os.path.join(self.out, rel))
            have = columns(self.con, os.path.join(self.out, rel))
            q = [f"starts_with(lower({c}), '{i}')" if b == "" else f"contains(lower({c}), '{b}{i}')" for c in WHO if c in have for b in begins[c] for i in self.ids]
            if "ts" in have and self.copies:
                q += ["(sid, ts) IN (SELECT (sid, ts) FROM copies)"]
                q += [f"({AGAIN} AND sid IN (SELECT sid FROM copies))"] if "type" in have else []
                q += ["(sid, ts || '~' || kind) IN (SELECT (sid, ts) FROM copies)"] if "kind" in have else []
            q += ["path IN (SELECT path FROM notes)"] if "path" in have else []
            q += ["sid IS NULL", "sid NOT IN (SELECT sid FROM go)"] if self.rules else ["false"]
            total, n = self.con.execute(f"SELECT count(*), count(*) FILTER (WHERE {' OR '.join(q)} OR sid IN (SELECT sid FROM kids)) FROM {src}").fetchone()
            if n or (rel.startswith("meta/") and "title" in have and self.con.execute(f"SELECT count(title) FROM {src} WHERE sid IN (SELECT sid FROM copies)").fetchone()[0]):
                raise Stop(f"{rel}: {n or 'titles of'} rows of a session that stays are still in it")
            if total != should:
                raise Stop(f"{rel}: {total:,} rows are to go, and there should be {should:,}")

    def question(self) -> dict[str, Any]:
        """What `keep` needs to know on the hub: who and what stays here, and size and time of each file it is about to get."""
        files, told = {}, self.con.execute
        for rel in self.files:
            if rel.endswith((".parquet", ".jsonl")):
                st = os.stat(os.path.join(self.out, rel))
                files[rel] = [st.st_size, int(st.st_mtime)]
        settled = {(sid, m) for i in self.why for m in self.lost_months[i] for sid, in told(f"SELECT sid FROM held WHERE id = {_lit(i)}").fetchall()}
        return {"ids": self.ids, "kids": sorted(self.kids), "go": sorted(self.go) if self.rules else None, "copies": [list(r) for r in told("SELECT DISTINCT sid, ts FROM copies WHERE sid NOT IN (SELECT sid FROM kids) ORDER BY ALL").fetchall()],
                "seen": [list(r) for r in sorted({*told("SELECT sid, month FROM seen").fetchall(), *settled})], "lost": sorted(w for w in self.word if not is_id(w)),
                "notes": [r[0] for r in told("SELECT path FROM notes ORDER BY 1").fetchall()],
                "keys": [r[0] for r in told("SELECT DISTINCT msgkey FROM gone ORDER BY 1").fetchall()],
                "forks": sorted({*self.copies, *self.lost}), "units": sorted(set(self.units)), "files": files}


def parts_in(folder: str) -> list[str]:
    return [n for n in sorted(os.listdir(folder)) if n.endswith(".parquet") and not n.startswith(".") and os.path.isfile(os.path.join(folder, n))] if os.path.isdir(folder) else []


def months_in(scan: str) -> dict[str, str]:
    """relic-scan's months, and where each lies."""
    return {m[1]: os.path.join(scan, n) for n in parts_in(scan) if (m := MONTH.fullmatch(n))}


def view(ids: list[str], src: str, scan: str, readings: str, out: str, homes: list[str], known: str = "", dry: bool = False,
         rules: "Folders | None" = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the view at <out>. (What it leaves out, counted; the question for `keep`.) `known`: the file in which it is kept who was
    held back before; there it is written down for the next time, before anything is sent. `rules`: the lists of folders."""
    if not ids and not rules:
        raise Stop("no session is listed")   # the push saw a list, or it had not asked
    if os.path.realpath(out) in (os.path.realpath(src), os.path.realpath(scan)):
        raise Stop("the view needs a folder of its own")
    was, places = recall(known) if known else ({}, [])
    v, cache_p, noted = View(ids, out, was, places, dry, rules or None), os.path.join(out, ".cache.json"), os.path.join(out, ".noted")
    try:
        with open(cache_p) as f:
            v.cache = json.load(f)
    except (OSError, ValueError):
        pass
    if known and os.path.exists(noted) and not os.path.exists(known):
        raise Stop(f"{known} is gone, and the last push with a list wrote one: it says what was held back before. Bring it back, or remove {out} to begin anew")
    if os.path.lexists(cache_p):
        os.remove(cache_p)         # it is true of a view that came to its end, and whatever stops this one leaves other files behind
    for s in (*COUNTED, "meta", "report", "notes"):
        if os.path.islink(os.path.join(out, s)):
            os.remove(os.path.join(out, s))      # what is written into the view must never land in an original
    table, theirs, months = os.path.join(out, ".sessions.parquet"), os.path.join(scan, "sessions.parquet"), os.path.dirname(os.path.abspath(scan))

    def index() -> dict[str, tuple[int, ...]]:
        return {p: look(p) for p in (theirs, os.path.join(scan, "files.parquet"), *months_in(months).values())}
    begun = index()
    if not os.path.isfile(theirs):
        raise Stop(f"no {scan}/sessions.parquet: without it nobody knows which sessions run under a listed one")
    if late := [m for m, p in months_in(months).items() if os.stat(p).st_mtime_ns > os.stat(theirs).st_mtime_ns]:      # every run writes its tables last
        raise Stop(f"relic-scan wrote {', '.join(late)} after its session table: its last run did not come to its end, or one is going on. So nobody knows yet "
                   "which sessions run under a listed one, and which transcripts are gone. Run relic-scan run first")
    bring(theirs, table, copy=True)     # relic-scan may write a new one at any moment

    def note() -> None:      # an id that is off the list now may come back
        if known and v.why:
            try:
                put(known, json.dumps({"held": {**was, **v.remember()}, "places": v.con.execute("SELECT DISTINCT * FROM places ORDER BY ALL").fetchall()}))
            except OSError as e:
                raise Stop(f"cannot write {known} ({type(e).__name__}): it says what is held back, for when the transcripts are gone") from e
            put(noted, "")
    v.who(table, src, months)
    note()
    if ids or v.kids:        # with only-folders alone nobody is held whose messages another one could have: a fork begins with the lines, and the folder, of the first
        v.forks(months, table)
    if index() != begun:           # half of what was asked is from before it, and what is written down now would be believed for good
        raise Stop("relic-scan wrote its index while this push was reading it, so nobody can say what belongs together. Nothing was sent; run it again")
    v.may_go(notes := os.path.join(src, "vault", "notes.parquet"), os.path.join(scan, "vaults.json"))
    v.planned()
    v.vault(notes)
    now = {"version": VERSION, "ids": ids, "kids": sorted(v.kids),     # which rows stay
           "copies": [list(r) for r in v.con.execute("SELECT DISTINCT sid, ts FROM copies ORDER BY ALL").fetchall()],
           "notes": [r[0] for r in v.con.execute("SELECT path FROM notes ORDER BY 1").fetchall()]}
    v.cache = {**now, "files": v.cache.get("files", {}) if {k: v.cache.get(k) for k in now} == now else {}}
    v.parquet("meta/sessions.parquet", table)
    for s in COUNTED:              # all of them, whatever RELIC5_STREAMS sends: the readings need every time one of them wrote
        for name in parts_in(os.path.join(src, s)):
            v.parquet(f"{s}/{name}", os.path.join(src, s, name))
        if os.path.isdir(os.path.join(out, s)) and os.path.isdir(os.path.join(src, s)):
            alike(os.path.join(src, s), os.path.join(out, s))
    v.lists(scan)
    n_readings, n_notes = v.readings(readings), v.memory(homes)
    v.tidy()
    v.check()
    note()
    put(cache_p, json.dumps(v.cache))
    stay, told, idle = v.kids, [], []
    if v.where:
        stay = v.where.known - v.go | v.kids
        told, idle = v.where.tell(stay, homes), [x.path for x in v.where.idle(homes)]
        told += [f"goes           {what}: {go:,} of {n:,}" for what, (go, n) in {**v.count, "vault notes": v.notes_in(notes)}.items()]
    return {"ids": len(ids), "folders": len(rules.skip) + len(rules.only or ()) if rules else 0, "sessions": len(stay), "rows": {s: v.rows[s] for s in COUNTED if s != "vault" or v.rows[s]}, "notes": n_notes,
            "readings": n_readings, "copies": dict(v.copies), "unmatched": [i for i in ids if i not in v.hits], "noted": [i for i in ids if i in v.noted - v.hits], "warn": v.warn,
            "plans": v.plans, "unclear": v.unclear, "tell": told, "idle": idle}, v.question()


# ---- on the hub ----

def keep(ask: dict[str, Any], target: str, readings: str, dry: bool) -> tuple[dict[str, int], dict[str, int]]:
    """Before a push replaces files here: the rows of listed sessions in them go to <target>-kept-import. Counts them; and those in
    months that the machine does not have any more, which stay where they are."""
    con, ids, machine = connect("1GB"), ask["ids"], os.path.basename(target)
    folders, go = ask.get("go") is not None, set(ask.get("go") or ())
    for name, rows in (("kids", ask["kids"]), ("copies(sid, ts)", ask["copies"]), ("gone", ask["keys"]), ("notes", ask["notes"]), ("seen", ask["seen"]), ("go", sorted(go))):
        fill(con, name, rows)
    table, before = (os.path.join(t, "meta", "sessions.parquet") for t in (target, target + KEPT))
    for t in (table, before):   # as the hub knows them: the machine may have forgotten one, and its rows would go
        if os.path.isfile(t):
            know(con, t, ids)
    more = sorted(k if is_id(k.lower()) else f"agent-{k}" for k in all_kids(con) - set(ask["kids"]) if not named(f"agent-{k}", ids))     # as its file is called, or not
    if more:
        raise Stop(f"the hub knows {len(more)} more sessions under a listed one, which this machine has lost sight of. List them too: {' '.join(more)}")
    got: Counter[str] = Counter()

    def replaced(rel: str, p: str) -> bool:   # rsync leaves a file of the same size and time as it is
        if not os.path.isfile(p):
            return False
        st = os.stat(p)
        return bool([st.st_size, int(st.st_mtime)] != ask["files"][rel])
    bare, gone = set(), set()
    for rel in ask["files"]:
        what, month = os.path.dirname(rel), os.path.basename(rel)[:-len(".parquet")]
        if what in STREAMS and month not in ask["lost"] and replaced(rel, p := os.path.join(target, rel)):
            there = {str(r[0]) for r in con.execute(f"SELECT DISTINCT sid FROM {_pq(p)} WHERE sid <> '' AND (sid IN (SELECT sid FROM kids) OR {_says(['sid'], ids)}) AND (sid, '{month}') NOT IN (SELECT (sid, month) FROM seen)").fetchall()}
            gone |= there
            bare |= {month} if there else set()
    if bare:
        raise Stop(f"{', '.join(sorted(bare))} here has rows of {len(gone):,} sessions that stay there, and relic-scan has none of them there any more, or only what a subagent wrote (is its index a new one?), "
                   "and only there it says whether a fork took messages of a listed session along (docs/IMPORT.md)")
    for rel in ask["files"]:
        p, dst = os.path.join(target, rel), os.path.join(target + KEPT, rel)
        if not rel.endswith(".parquet") or not replaced(rel, p):
            continue
        own, copied, cols = rows_of(con, p, ids, folders)
        if rel.startswith("meta/") and "title" in cols:
            copied = "coalesce(title IS NOT NULL AND sid IN (SELECT sid FROM copies), false)"     # the fork's title does not come again
        elif "msgkey" in cols:
            copied = f"({copied} OR coalesce(msgkey IN (SELECT msgkey FROM gone), false))"
        src = _pq(p)
        n, = con.execute(f"SELECT count(*) FROM {src} WHERE {own} OR {copied}").fetchone()
        if not n:
            continue
        got["sessions" if rel.startswith("meta/") else rel.split("/")[0]] += n
        if dry:
            continue
        # what a row is: a message of one session. A fork and its parent have the same one, and both stay
        which = ["sid", "base"] if rel.startswith("meta/") else ["sid", "chunk", "coalesce(msgkey, md5(concat_ws('|', ts, text)))"]
        there = set(columns(con, dst)) if os.path.isfile(dst) else set(cols)
        which = [c for c in which if c not in ("chunk", "base") or (c in cols and c in there)]
        new = f"SELECT * FROM {src} WHERE {own} OR {copied}"
        sql, must = new, [f"({new})"]
        if os.path.isfile(dst):   # from an earlier listing: what the hub has now, and of the older ones those it has not
            must.append(_pq(dst))
            row = f"({', '.join(which)}, 0)"
            if "title" in cols and "title" in there and rel.startswith("meta/"):     # a fork's row can have lost its title when its parent was listed
                same = " AND ".join(f"o.{c} IS NOT DISTINCT FROM n.{c}" for c in which)
                new = f"SELECT n.* REPLACE (coalesce(n.title, (SELECT max(o.title) FROM {_pq(dst)} o WHERE {same})) AS title) FROM ({new}) n"
            sql = f"{new} UNION ALL BY NAME SELECT * FROM {_pq(dst)} WHERE NOT coalesce({row} IN (SELECT {row} FROM {src} WHERE {own} OR {copied}), false)"

        def sure(tmp: str) -> None:
            for f in must:
                lost, = con.execute(f"SELECT count(*) FROM (SELECT {', '.join(which)} FROM {f} EXCEPT SELECT {', '.join(which)} FROM {_pq(tmp)})").fetchone()
                if lost:
                    raise Stop(f"{rel}: {lost:,} rows would be missing in {machine}{KEPT}")
        write_parquet(con, sql, dst, sure)
    if got and not dry and os.path.isfile(table) and not os.path.isfile(dst := os.path.join(target + KEPT, "meta", "sessions.parquet")):
        write_parquet(con, f"SELECT * FROM {_pq(table)} WHERE false", dst)   # a folder without a session table is a warning
    names = os.path.join(target, "meta", "vaults.json")
    if got["vault"] and not dry and os.path.isfile(names):     # which vault a note is of; the machine's list has less of them each time
        was = os.path.join(target + KEPT, "meta", "vaults.json")
        vaults: list[dict[str, Any]] = []
        for p in (was, names):
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    vaults += [v for v in json.load(f).get("vaults") or [] if v.get("id") not in {x.get("id") for x in vaults}]
        os.makedirs(os.path.dirname(was), exist_ok=True)
        put(was, json.dumps({"vaults": vaults}))
    kids, units = set(ask["kids"]) | set(ask["forks"]), set(ask["units"])
    for rel, folder in (("report/readings.jsonl", readings), ("report/session-readings.jsonl", os.path.join(readings, "sessions"))):
        p, dst = os.path.join(folder, machine + ".jsonl"), os.path.join(folder, machine + KEPT + ".jsonl")
        if rel not in ask["files"] or not replaced(rel, p):
            continue
        mine: dict[str, None] = {}
        with open(p, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    goes = d["unit"] in units if "unit" in d else named(d["sid"], ids) or d["sid"] in kids or folders and d["sid"] not in go
                except (ValueError, KeyError, TypeError):
                    goes = True             # the view leaves out what nobody can read, so it would be gone here
                if goes:
                    mine[line.rstrip("\n") + "\n"] = None
        if not mine:
            continue
        got["readings"] += len(mine)
        have: list[str] = []
        if os.path.isfile(dst):
            with open(dst, encoding="utf-8", errors="surrogateescape") as f:
                have = [x.rstrip("\n") + "\n" for x in f if x.strip()]     # an editor may have taken the last line break
        if not dry:
            with open(dst + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
                f.writelines(have + [x for x in mine if x not in set(have)])
            os.replace(dst + ".tmp", dst)
    left: Counter[str] = Counter()
    for rel in (f"{s}/{name}" for s in COUNTED for name in parts_in(os.path.join(target, s))):
        if rel not in ask["files"]:
            own, copied, _ = rows_of(con, os.path.join(target, rel), ids, folders)
            left[rel] += con.execute(f"SELECT count(*) FROM {_pq(os.path.join(target, rel))} WHERE {own} OR {copied}").fetchone()[0]
    return dict(got), {k: n for k, n in left.items() if n}


def command(target: str, readings: str, mode: str, python: str) -> str:
    """The line for the hub's shell. Its input is the question (one line) and behind it this file: see main and on_hub."""
    from shlex import quote as q
    run = 'import sys; ask = sys.stdin.readline(); m = {"__name__": "skiplist"}; exec(compile(sys.stdin.read(), "skiplist.py", "exec"), m); sys.exit(m["on_hub"](ask, *sys.argv[1:]))'
    return (f"for p in {q(python)} \"$HOME/relic5/app/.venv/bin/python\" \"$HOME/.local/share/uv/tools/relic5/bin/python\" python3 ''; do "
            "[ -n \"$p\" ] && \"$p\" -c 'import duckdb' </dev/null >/dev/null 2>&1 && break; done; "
            "[ -n \"$p\" ] || { echo 'skip list: the hub has no python with duckdb in ~/relic5/app/.venv (or name one: RELIC5_HUB_PYTHON); nothing was sent' >&2; exit 3; }; "
            f"exec \"$p\" -c {q(run)} {q(target)} {q(readings)} {q(mode)}")


def why(e: Exception) -> str:
    """The last line that a refused push says: the import shows only that one."""
    return f"{str(e) if isinstance(e, Stop) else f'{type(e).__name__}: {e}'}".replace("\n", " ") + "; nothing was sent"


def on_hub(question: str, target: str, readings: str, mode: str) -> int:
    """`keep`, as the program that came over ssh. 3: it has said why not."""
    os.umask(0o077)            # what the hub puts aside is for its own account
    try:
        got, left = keep(json.loads(question), target, readings, mode == "dry")
    except Exception as e:
        print(f"skip list, on the hub: {why(e)}", file=sys.stderr)
        return 3
    if got:
        print("hub keeps      " + " ".join(f"{k}={got[k]}" for k in (*COUNTED, "sessions", "readings") if k in got)
              + f" (from before they were listed, in {os.path.basename(target)}{KEPT})")
    if left:
        print("hub also has   " + " ".join(f"{k}={n}" for k, n in left.items()) + ": rows of theirs in files that this machine does not have any more. They stay where they are")
    return 0


def main(argv: list[str]) -> int:
    import argparse
    a = argparse.ArgumentParser(prog="relic5.skiplist", description="Used by bin/relic5-push. Without --out: how many ids are listed.")
    a.add_argument("--list", required=True)
    for name in ("--src", "--scan", "--readings", "--out"):
        a.add_argument(name)
    a.add_argument("--only", default="", help="the list only-folders (folders.py)")
    a.add_argument("--skip", default="", help="the list skip-folders")
    a.add_argument("--home", action="append", default=[], help="a ~/.claude whose memory notes the push sends")
    a.add_argument("--target", help="this machine's folder on the hub")
    a.add_argument("--hub-python", default="")
    a.add_argument("--dry", action="store_true")
    o = a.parse_args(argv)
    os.umask(0o077)
    try:
        ids = read_list(o.list)
        if not o.out:
            print(len(ids))
            return 0
        rules = None
        if o.only or o.skip:
            from .folders import load
            rules = load(o.only, o.skip)
        r, ask = view(ids, o.src, o.scan, o.readings, o.out, o.home, o.list + ".known", o.dry, rules)
        put(os.path.join(o.out, ".skipped.json"), json.dumps({"ids": r["ids"], **({"folders": r["folders"]} if r["folders"] else {}), "sessions": r["sessions"], "rows": sum(r["rows"].values()), "readings": r["readings"]}))   # for the hub: no ids
        with open(__file__, encoding="utf-8") as f:
            put(os.path.join(o.out, ".keep.in"), json.dumps(ask) + "\n" + f.read())
        readings = os.path.join(os.path.dirname(os.path.dirname(o.target)), "readings")
        put(os.path.join(o.out, ".keep.sh"), command(o.target, readings, "dry" if o.dry else "go", o.hub_python))
    except Exception as e:
        print(f"skip list: {why(e)}", file=sys.stderr)
        return 3
    for i in r["noted"]:
        print(f"skip list: only notes here name {i}, and they stay. There is no session with that id. When relic-scan reads one, it stays too, at that very push; until then nobody can say what a fork has of it (docs/IMPORT.md)", file=sys.stderr)
    for i in (i for i in r["unmatched"] if i not in r["noted"]):
        print(f"skip list: {i} names no session on this machine. If that is no typing error, all of it is gone here, and nobody can say what a fork has of it (docs/IMPORT.md)", file=sys.stderr)
    for sid, n in r["copies"].items():
        print(f"skip list: session {sid[:8]} has messages of a listed one (a fork?). They stay here too ({n} rows), and its title. List it as well if nothing of it may leave", file=sys.stderr)
    for sid in r["plans"]:
        print(f"skip list: session {sid[:8]} carries out what a listed one planned (its first message has the plan). It is sent. List it as well if it should stay", file=sys.stderr)
    for w in r["warn"]:
        print(f"skip list: {w}", file=sys.stderr)
    for w in r["idle"]:
        print(f"skip list: the folder {w} names nothing on this machine: no session and no folder. A typing error?", file=sys.stderr)
    for w in r["tell"] if o.dry else ():
        print(w)
    print(f"skip list      ids={r['ids']} " + (f"folders={r['folders']} " if r["folders"] else "") + f"unmatched={len(r['unmatched']) + len(r['idle'])} sessions={r['sessions']} forks={len(r['copies'])} "
          + " ".join(f"{s}={n}" for s, n in r["rows"].items()) + f" notes={r['notes']} readings={r['readings']}"
          + (f" plans={len(r['plans'])}" if r["plans"] else "") + (f" unclear={r['unclear']}" if r["unclear"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
