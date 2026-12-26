"""Whole folders that stay at home, or the only ones that go (src/relic5/folders.py, #528): real pushes with bin/relic5-push of a made-up machine to a
made-up hub, after which every file on that hub is read and searched. Whatever is of a folder has the folder's word in it, and whatever is of no folder too."""
import json, os, re, subprocess, sys

import duckdb
import pytest

from relic5 import folders, pushpaths, skiplist
from relic5.folders import Folders, encoded
from test_skiplist import COLS, PUSH, REPO, TABLE, everything, pq, push, row, scanned

FAKE_SSH = '#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done\nshift\nexport HOME="$FAKE_HUB_HOME"\ncd "$HOME" && exec sh -c "$*"\n'
D = "2026-10-15T"


def sid(n):
    return f"{n:08x}-1111-4222-8333-444455556666"


# who there is. BELOW began in a folder of WIDGET that Claude Code calls like TOOLS, its neighbour
WIDGET, WIDGET2, TOOLS, BELOW, SECRET, FORK, LINK, CODEX, CODEX2, LOST = map(sid, range(0xA1, 0xAB))
WORDS = {"WIDGET", "TWO", "TOOLS", "BELOW", "SECRET", "FORK", "LINKED", "CODEX", "CODSEC", "LOSTONE", "NOBODYS", "ACCOUNT", "ORG", "DISCORD", "GONEVAULT", "QUARTER"}


class Machine:
    def __init__(self, tmp):
        self.tmp, self.home, self.hub, self.src, self.scan = tmp, tmp / "home", tmp / "hubhome", tmp / "extract", tmp / "scan"
        self.root = tmp / "Code"
        self.acme = self.root / "github.com/acme"
        self.lists = self.home / ".config/relic5"
        for d in (self.home, self.hub, self.lists, tmp / "bin"):
            d.mkdir(parents=True)

    def folder(self, name):
        return str(self.acme / name)

    def transcript(self, folder, s):
        return f"{self.home}/.claude/projects/{encoded(self.folder(folder))}/{s}.jsonl"

    def list(self, name, *lines):
        (self.lists / name).write_text("".join(f"{x}\n" for x in lines))

    def push(self, *a, **more):
        return push(self.e | more, *a)

    def there(self, hub=None):
        """Which words are on the hub, and in what."""
        out = {}
        for p, text in everything(hub or self.hub).items():
            for w in re.findall(r"[A-Z]{3,}", text):
                if w in WORDS:
                    out.setdefault(w, set()).add(p.split("/")[3] if p.startswith("relic5/parts/m5/") else p)
        return out


def put(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def box(tmp_path):
    m = Machine(tmp_path)
    codex = f"{m.home}/.codex/sessions/2026/10/15/rollout-2026-10-15T10-00-00-"

    def says(word, s, at, path, **more):
        return {**row(f"{word} says", s, f"{D}{at}.000Z", path), **more}
    text = [says("WIDGET", WIDGET, "10:00:00", m.transcript("widget", WIDGET)),
            says("WIDGET by a subagent", WIDGET, "10:00:10", m.transcript("widget", WIDGET)[:-6] + "/subagents/agent-a1.jsonl"),
            says("WIDGET by one with an id of its own", "a1b2c3d4e5f6a7b8c", "10:00:20", m.transcript("widget", WIDGET)[:-6] + "/subagents/workflows/w/agent-a2.jsonl"),
            says("TWO", WIDGET2, "10:20:00", m.transcript("widget", WIDGET2)),
            says("TOOLS", TOOLS, "11:00:00", m.transcript("widget-tools", TOOLS)),
            says("BELOW", BELOW, "11:20:00", m.transcript("widget/tools", BELOW)),
            says("SECRET", SECRET, "12:00:00", m.transcript("secret", SECRET)),
            says("SECRET", FORK, "12:00:00", m.transcript("secret", FORK)), says("FORK", FORK, "12:20:00", m.transcript("secret", FORK)),
            says("LINKED", LINK, "13:00:00", m.transcript("widget", LINK)),      # it began in secret, and a link to it lies here
            says("CODEX", CODEX, "13:20:00", f"{codex}{CODEX}.jsonl", engine="codex"), says("CODSEC", CODEX2, "13:40:00", f"{codex}{CODEX2}.jsonl", engine="codex"),
            says("LOSTONE", LOST, "14:00:00", f"{codex}{LOST}.jsonl", engine="codex"),      # it does not say where it began
            says("NOBODYS", None, "14:20:00", f"{m.home}/.claude/transcripts/ses_x.jsonl")]
    pq(f"{m.src}/text/2026-10.parquet", COLS, text)
    pq(f"{m.src}/tools/2026-10.parquet", COLS, [says("WIDGET", WIDGET, "10:00:30", m.transcript("widget", WIDGET)), says("SECRET", SECRET, "12:00:30", m.transcript("secret", SECRET))])
    pq(f"{m.src}/text/2026-09.parquet", COLS, [{**row("SECRET in september", SECRET, "2026-09-20T10:00:00.000Z", m.transcript("secret", SECRET)), "engine": "claude"}])
    scanned(m.scan, [r for r in text if r["sid"]] + [says("SECRET", SECRET, "12:00:30", m.transcript("secret", SECRET))])
    scanned(m.scan, [row("SECRET in september", SECRET, "2026-09-20T10:00:00.000Z", m.transcript("secret", SECRET))], "2026-09")

    def one(s, word, folder, parent=None, lies=None, **more):
        return {"sid": s, "base": f"{s}.jsonl", "parent_sid": parent, "tier": "subagent" if parent else "main", "engine": "claude", "proj": encoded(m.folder(lies or folder)) if folder else None,
                "title": f"{word} title", "cwd": m.folder(folder) if folder else None, "copies": 1, "n_rows": 1, "text_rows": 1, "text_msgs": 1, "first_ts": D + "10:00:00.000Z", "last_ts": D + "15:00:00.000Z", **more}
    pq(f"{m.scan}/meta/sessions.parquet", TABLE, [
        one(WIDGET, "WIDGET", "widget"), one("a9c4830000000001", "WIDGET", "widget-wt-x", WIDGET), one(WIDGET2, "TWO", "widget"), one(TOOLS, "TOOLS", "widget-tools"), one(BELOW, "BELOW", "widget/tools"),
        one(SECRET, "SECRET", "secret"), one(FORK, "FORK", "secret"), one("a9c4830000000002", "SECRET", "widget", SECRET), one(LINK, "LINKED", "secret", lies="widget"),
        one(CODEX, "CODEX", "widget", engine="codex", proj="widget"), one(CODEX2, "CODSEC", "secret", engine="codex", proj="secret"), one(LOST, "LOSTONE", None, engine="codex")])
    put(m.scan / "meta/months.json", json.dumps({"months": []}))
    # notes: of a vault in each repo, one of a vault that is gone, and Claude Code's own
    pq(f"{m.src}/vault/notes.parquet", COLS.replace("src_path, src_line BIGINT", "path, section, title"),
       [{**row(f"{w} in a vault", f"vault:{i}", D + "09:00:00.000Z"), "cat": c, "path": f"memory/{c}.md"} for i, (w, c) in enumerate((("WIDGET", "widget"), ("TOOLS", "widget-tools"), ("SECRET", "secret"), ("GONEVAULT", "gone")))])
    put(m.scan / "meta/vaults.json", json.dumps({"vaults": [{"id": i, "name": n, "path": m.folder(n) + "/ψ", "links": []} for i, n in enumerate(("widget", "widget-tools", "secret"))]}))
    for name, word in (("widget", "WIDGET"), ("widget-tools", "TOOLS"), ("secret", "SECRET")):
        put(m.home / ".claude/projects" / encoded(m.folder(name)) / "memory/a.md", f"---\nname: a\n---\n{word} note\n")
        put(m.acme / name / "CLAUDE.md", f"{word} rules\n")
        put(m.acme / name / "web/AGENTS.md", f"{word} rules of a part\n")
        git = ["git", "-C", str(m.acme / name), "-c", "user.name=x", "-c", "user.email=x@example.com"]
        for c in (["init", "-q"], ["add", "."], ["commit", "-qm", f"{word} commit"]):
            subprocess.run([*git, *c], check=True, capture_output=True)
    put(m.acme / "CLAUDE.md", "ORG rules\n")
    put(m.home / ".claude/CLAUDE.md", "ACCOUNT rules\n")
    put(m.home / ".claude/skills/own/SKILL.md", "ACCOUNT skill\n")
    put(m.acme / "secret/skills/s/SKILL.md", "SECRET skill\n")
    os.symlink(m.acme / "secret/skills/s", m.home / ".claude/skills/linked")
    put(m.tmp / "disc/g.jsonl.gz", "DISCORD")
    put(m.tmp / "atlas/manifest.json", "{}")
    # what the models made of a quarter hour, in Bangkok's time, and of a session
    put(m.src / "report/readings.jsonl", "".join(json.dumps({"at": "x", "unit": f"2026-10-15 {u} 15m", "model": "m", "answer": {"focus": f"{w} QUARTER"}}) + "\n"
                                                for u, w in (("17:00-17:15", "WIDGET"), ("19:00-19:15", "SECRET"), ("21:00-21:15", "LOSTONE"))))
    put(m.src / "report/session-readings.jsonl", "".join(json.dumps({"sid": s, "model": "m", "at": "x", "answer": {"focus": f"{w} reading"}}) + "\n" for s, w in ((WIDGET, "WIDGET"), (SECRET, "SECRET"), (sid(1), "NOBODYS"))))
    put(m.tmp / "bin/ssh", FAKE_SSH)
    names = "\\n".join(f"github.com/acme/{n}" for n in ("widget", "widget-tools", "secret"))
    put(m.tmp / "bin/ghq", f'#!/bin/sh\n[ "$1" = root ] && echo {m.root} && exit 0\n[ "$2" = -p ] && printf "{names}\\n" | sed "s#^#{m.root}/#" && exit 0\nprintf "{names}\\n"\n')
    for f in ("ssh", "ghq"):
        (m.tmp / "bin" / f).chmod(0o755)
    m.e = dict(os.environ, HOME=str(m.home), PATH=f"{m.tmp}/bin:{os.environ['PATH']}", FAKE_HUB_HOME=str(m.hub), RELIC5_SRC=str(m.src), RELIC5_SCAN=str(m.scan),
               RELIC5_HUB="hub", RELIC5_MACHINE="m5", RELIC5_NEW_MACHINE="1", RELIC5_GIT_CACHE=str(m.tmp / "gitc"), RELIC5_CONFIG_STAGE=str(m.tmp / "stage"), RELIC5_DISCORD_CACHE=str(m.tmp / "disc"),
               ATLAS_BLOBS=str(m.tmp / "atlas"), RELIC5_PUSH_SECRETS="off", RELIC5_MACHINE_FILE=str(tmp_path / "none"), RELIC5_HUB_SSH_FILE=str(tmp_path / "none"), RELIC5_CHAIN_LOG="",
               RELIC5_PYTHON=sys.executable, RELIC5_HUB_PYTHON=sys.executable)
    for k in ("RELIC5_HUB_SSH", "RELIC5_LOCKED", "RELIC5_SKIP_FILE", "RELIC5_SKIP_FOLDERS", "RELIC5_ONLY_FOLDERS", "RELIC5_READINGS", "RELIC5_MEMORY_ROOTS", "RELIC5_STREAMS"):
        m.e.pop(k, None)
    return m


def sent(m, *a, **more):
    r = m.push(*a, **more)
    assert r.returncode == 0, (r.stdout, r.stderr)
    return r


EVERYWHERE = {"text", "tools", "vault", "memory", "config", "git", "meta"}


def test_without_a_list_everything_goes(box):
    """So that the other tests here look in the right places."""
    sent(box)
    there = box.there()
    assert set(there) == WORDS
    assert EVERYWHERE <= there["WIDGET"] and EVERYWHERE <= there["SECRET"] and there["DISCORD"] == {"discord"} and there["ACCOUNT"] == there["ORG"] == {"config"}


@pytest.mark.parametrize("how", ["path", "name", "a transcript's folder", "a star", "a link"])
def test_only_what_a_listed_folder_has_goes(box, how):
    """#528. widget: the path as somebody writes it, or its name below ~/.claude/projects."""
    path = box.folder("widget")
    os.symlink(path, box.home / "short")
    box.list("only-folders", "# what black may send", {"path": path + "/   # all of it", "name": encoded(path), "a transcript's folder": f"~/.claude/projects/{encoded(path)}", "a star": path[:-2] + "*t",
                                                       "a link": "~/short"}[how], "")
    r = sent(box)
    there = box.there()
    assert set(there) == {"WIDGET", "TWO"}, there
    assert there["WIDGET"] == EVERYWHERE | {"relic5/readings/sessions/m5.jsonl"} and there["TWO"] == {"text", "meta"}
    base = box.hub / "relic5/parts/m5"
    assert {x for x, in duckdb.sql(f"SELECT sid FROM '{base}/meta/sessions.parquet'").fetchall()} == {WIDGET, WIDGET2, "a9c4830000000001"}
    assert sorted(x for x, in duckdb.sql(f"SELECT text FROM '{base}/text/2026-10.parquet'").fetchall()) == ["TWO says", "WIDGET by a subagent says", "WIDGET by one with an id of its own says", "WIDGET says"]
    assert [v["name"] for v in json.loads((base / "meta/vaults.json").read_text())["vaults"]] == ["widget"]
    assert json.loads(next(base.glob("config/*/_files.json")).read_text())["files"] == ["ghq/github.com/acme/widget/CLAUDE.md", "ghq/github.com/acme/widget/web/AGENTS.md"]
    assert r.stdout.splitlines()[0] == "lists          skip-sessions: none · skip-folders: none · only-folders: 1 line"
    assert not [p for p in everything(box.hub) if not pushpaths.allowed(p.removeprefix("relic5/"), "m5")]
    assert json.loads((base / "_versions.json").read_text())["skipped"] == {"ids": 0, "folders": 1, "sessions": 9, "rows": 15, "readings": 5}


def test_a_name_can_be_two_folders(box):
    """widget-tools and widget/tools have the same name below ~/.claude/projects. The path lets one of them go: the notes there are of both, so they stay. The name lets both go."""
    box.list("only-folders", box.folder("widget-tools"))
    sent(box)
    assert box.there()["TOOLS"] == EVERYWHERE - {"tools", "memory"} and set(box.there()) == {"TOOLS"}
    box.list("only-folders", encoded(box.folder("widget-tools")))
    sent(box)
    assert set(box.there()) == {"TOOLS", "BELOW"} and "memory" in box.there()["TOOLS"]


@pytest.mark.parametrize("how", ["path", "name", "in other letters", "from above"])
def test_a_folder_that_stays(box, how):
    path = box.folder("secret")
    above = str(box.acme)[:-4] + "ac*"
    box.list("skip-folders", {"path": path, "name": encoded(path), "in other letters": path.replace("secret", "Secret"), "from above": above}[how])
    sent(box)
    there = box.there()
    if how == "from above":      # an org: with all that lies below it, and its own rules
        assert set(there) == {"ACCOUNT", "DISCORD"}, there
        return
    assert set(there) == WORDS - {"SECRET", "FORK", "LINKED", "CODSEC", "LOSTONE", "NOBODYS", "GONEVAULT"}, there
    assert there["WIDGET"] >= EVERYWHERE and there["TOOLS"] >= EVERYWHERE - {"tools"} and there["CODEX"] == {"text", "meta"}
    # a model that made something of a stretch of time has read all of it
    assert [json.loads(x)["unit"][11:16] for x in open(box.hub / "relic5/readings/m5.jsonl")] == ["17:00"]
    assert {x for x, in duckdb.sql(f"SELECT sid FROM '{box.hub}/relic5/parts/m5/meta/sessions.parquet'").fetchall()} == {WIDGET, "a9c4830000000001", WIDGET2, TOOLS, BELOW, CODEX}


def test_with_what_lies_below(box):
    """widget stays with widget/tools, and widget-tools goes. Its notes stay: they lie together with those of widget/tools."""
    box.list("skip-folders", box.folder("widget"))
    sent(box)
    there = box.there()
    assert not {"WIDGET", "TWO", "BELOW", "CODEX"} & set(there) and there["TOOLS"] == EVERYWHERE - {"tools", "memory"}
    assert "LINKED" not in there      # it lies there


def test_all_lists_together(box):
    """A thing goes only when every list lets it."""
    box.list("only-folders", box.folder("widget"), box.folder("secret"))
    box.list("skip-folders", box.folder("secret"))
    box.list("skip-sessions", WIDGET2[:8])
    r = sent(box, "-n")
    assert r.stdout.splitlines()[0] == "lists          skip-sessions: 1 id · skip-folders: 1 line · only-folders: 2 lines"
    assert f"goes           {box.folder('widget')}: 1 session, and 1 more by another list not" in r.stdout and not (box.hub / "relic5/parts/m5/text").exists()
    sent(box)
    assert set(box.there()) == {"WIDGET"}


def test_what_the_hub_had_before_stays_there(box):
    """A month is replaced by one without them. Nothing is lost: what the hub had goes aside, and is still found."""
    sent(box)
    before = box.there()
    texts = sorted(duckdb.sql(f"SELECT sid, text FROM read_parquet('{box.hub}/relic5/parts/m5/text/*.parquet')").fetchall(), key=str)
    box.list("only-folders", box.folder("widget"))
    sent(box)
    assert set(box.there()) == set(before)
    assert sorted(duckdb.sql(f"SELECT sid, text FROM read_parquet('{box.hub}/relic5/parts/m5*/text/*.parquet')").fetchall(), key=str) == texts
    assert {x for x, in duckdb.sql(f"SELECT text FROM read_parquet('{box.hub}/relic5/parts/m5/text/*.parquet')").fetchall()} == {"TWO says", "WIDGET by a subagent says", "WIDGET by one with an id of its own says", "WIDGET says"}
    n, = duckdb.sql(f"SELECT count(*) FROM read_parquet('{box.hub}/relic5/parts/m5-kept-import/vault/notes.parquet')").fetchone()
    assert n == 3
    again = everything(box.hub)
    sent(box)
    assert {p: t for p, t in everything(box.hub).items() if "logs/" not in p and "_versions" not in p and "receipts" not in p} == {p: t for p, t in again.items() if "logs/" not in p and "_versions" not in p and "receipts" not in p}


def test_a_new_folder_stays_until_somebody_has_looked(box):
    box.list("only-folders", box.folder("widget"))
    sent(box)
    new = sid(0xC1)
    pq(f"{box.src}/text/2026-11.parquet", COLS, [row("ORG news", new, "2026-11-15T10:00:00.000Z", box.transcript("brand-new", new)), row("WIDGET news", WIDGET, "2026-11-15T10:00:00.000Z", box.transcript("widget", WIDGET))])
    scanned(box.scan, [row("ORG news", new, "2026-11-15T10:00:00.000Z", box.transcript("brand-new", new))], "2026-11")
    sent(box)      # the table does not know it yet
    assert "ORG" not in box.there() and "news" in str(duckdb.sql(f"SELECT text FROM '{box.hub}/relic5/parts/m5/text/2026-11.parquet'").fetchall())


def test_who_was_held_because_of_a_folder_stays_so(box):
    """Claude Code deletes a transcript after 30 days, and the table forgets where the session began. While the line stands, it stays, and so does what a fork elsewhere has of it."""
    box.list("skip-folders", box.folder("secret"))
    sent(box)
    known = json.loads((box.lists / "skip-sessions.known").read_text())
    assert set(known["held"]) == {f"folder:{box.folder('secret')}"} and {SECRET, FORK, LINK, CODEX2} <= set(known["held"][f"folder:{box.folder('secret')}"]["sessions"])
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT * FROM '{box.scan}/meta/sessions.parquet'")
    con.execute(f"DELETE FROM t WHERE sid IN ('{SECRET}', '{LINK}')")
    con.execute(f"COPY t TO '{box.scan}/meta/sessions.parquet' (FORMAT parquet)")
    # the part says now that the one that was linked lies in widget, and nothing more
    sent(box)
    assert not {"SECRET", "LINKED"} & set(box.there())


def test_a_message_that_another_session_took_along_stays_too(box):
    """A fork in another folder has the lines of the first one. Its own go."""
    other = sid(0xC2)
    rows = [row("SECRET says", other, D + "12:00:00.000Z", box.transcript("widget", other)), row("TWO goes on", other, D + "12:40:00.000Z", box.transcript("widget", other))]
    con = duckdb.connect()
    for f, new in ((f"{box.src}/text/2026-10.parquet", rows),):
        con.execute(f"CREATE TABLE t AS SELECT * FROM '{f}'")
        for r in new:
            con.execute(f"INSERT INTO t BY NAME SELECT {', '.join(f'? AS {k}' for k in r)}", list(r.values()))
        con.execute(f"COPY t TO '{f}' (FORMAT parquet)")
    old = [dict(zip(("sid", "ts", "text", "engine"), r)) for r in duckdb.sql(f"SELECT sid, ts, text, engine FROM '{box.scan}/2026-10.parquet'").fetchall()]
    scanned(box.scan, [*({**r, "src_path": box.transcript("x", r["sid"]), "src_line": 1} for r in old), *rows])
    con.execute(f"CREATE TABLE s AS SELECT * FROM '{box.scan}/meta/sessions.parquet'")
    con.execute(f"INSERT INTO s SELECT * REPLACE ('{other}' AS sid, 'SECRET says' AS title, '{other}.jsonl' AS base) FROM s WHERE sid = '{WIDGET2}'")
    con.execute(f"COPY s TO '{box.scan}/meta/sessions.parquet' (FORMAT parquet)")
    box.list("skip-folders", box.folder("secret"))
    r = sent(box)
    assert "SECRET" not in box.there(), box.there()["SECRET"]
    assert ("TWO goes on",) in duckdb.sql(f"SELECT text FROM '{box.hub}/relic5/parts/m5/text/2026-10.parquet'").fetchall() and f"session {other[:8]} has messages of a listed one" in r.stderr


def test_a_dry_run_says_what_goes(box):
    """For whoever wrote the list, before anything leaves."""
    box.list("only-folders", box.folder("widget"), box.folder("wigdet"), "-x-y-z")
    r = sent(box, "-n")
    words = [x for x in r.stdout.splitlines() if x.startswith(("goes ", "stays ", "names ", "needs "))]
    assert words == [f"goes           {box.folder('widget')}: 2 sessions",
                     "stays          6 sessions of 3 other folders",       # with the one of Codex, and the one that is a link
                     f"needs a line   {box.home}/.codex/sessions: 1 session that began in a folder on the list has its transcript there",
                     "stays          1 session of which nobody can tell the folder",
                     f"names nothing  {box.folder('wigdet')}", "names nothing  -x-y-z",
                     "goes           memory notes: 1 of 3", "goes           vault notes: 1 of 4", "goes           rule files: 2 of 10", "goes           commit lists: 1 of 3",
                     "goes           Discord: nothing, it belongs to no folder"], r.stdout
    assert f"the folder {box.folder('wigdet')} names nothing on this machine" in r.stderr
    assert not box.there() and "folders=3 unmatched=2 sessions=9 " in r.stdout      # what relic5 import reads (Rust: `skipped`)
    # Codex keeps its transcripts by day, in one place: that place is a line of its own
    box.list("only-folders", box.folder("widget"), "~/.codex/sessions")
    sent(box)
    assert set(box.there()) == {"WIDGET", "TWO", "CODEX"}
    (box.lists / "only-folders").unlink()
    box.list("skip-folders", box.folder("secret"), "~/nowhere")
    words = [x for x in sent(box, "-n").stdout.splitlines() if x.startswith(("goes ", "stays ", "names "))]
    assert words == [f"stays          {box.folder('secret')}: 4 sessions", f"stays          {box.home}/nowhere: 0 sessions", "stays          1 session of which nobody can tell the folder",
                     f"names nothing  {box.home}/nowhere", "goes           memory notes: 2 of 3", "goes           vault notes: 2 of 4", "goes           rule files: 7 of 10", "goes           commit lists: 2 of 3"]


def test_the_account_itself_is_a_folder(box):
    """~/.claude on a line: its own rules and skills go. A skill that is a link into a repo is of that repo."""
    box.list("only-folders", "~/.claude")
    sent(box)
    assert box.there() == {"ACCOUNT": {"config"}}
    box.list("only-folders", "~/.claude", box.folder("secret"))
    sent(box)
    assert "config" in box.there()["SECRET"] and json.loads(next((box.hub / "relic5/parts/m5/config").glob("*/_files.json")).read_text())["files"].count("home/claude/skills/linked/SKILL.md") == 1


def test_rule_files_that_an_older_push_collected(box):
    """It did not write down whose they are: they are collected again, also within the hour."""
    sent(box)
    side = next((box.tmp / "stage").glob("*.folders.json"))
    side.unlink()
    box.list("only-folders", box.folder("widget"))
    sent(box, FAKE_HUB_HOME=str(box.tmp / "second"), RELIC5_CONFIG_EVERY="99999") if (box.tmp / "second").mkdir() is None else None
    assert side.exists() and set(box.there(box.tmp / "second")) == {"WIDGET", "TWO"}


@pytest.mark.parametrize("name", ["only-folders", "skip-folders"])
@pytest.mark.parametrize("what", ["a word", "two dots", "a stray byte", "no permission", "a dead link", "a folder", "nothing"])
def test_a_list_that_is_unclear_sends_nothing(box, name, what):
    f = box.lists / name
    if what == "a dead link":
        os.symlink(box.tmp / "gone", f)
    elif what == "a folder":
        f.mkdir()
    else:
        f.write_bytes({"a word": b"widget\n", "two dots": b"/x/../y\n", "a stray byte": b"/x/\xff\n", "no permission": b"/x\n", "nothing": b"\n# nothing\n"}[what])
    if what == "no permission":
        if os.geteuid() == 0:
            pytest.skip("root reads it")
        f.chmod(0)
    r = box.push()
    if (name, what) == ("skip-folders", "nothing"):
        assert r.returncode == 0 and set(box.there()) == WORDS      # no line, so nothing stays
        return
    assert r.returncode == 2 and r.stderr.strip().splitlines()[-1].endswith("; nothing was sent") and str(f) in r.stderr and not (box.hub / "relic5").exists(), r.stderr


def test_a_list_that_a_variable_names_must_be_there(box):
    for var in ("RELIC5_ONLY_FOLDERS", "RELIC5_SKIP_FOLDERS"):
        r = box.push(**{var: str(box.tmp / "none")})
        assert r.returncode == 2 and f"{var} names {box.tmp}/none, and there is no such file" in r.stderr
    assert not (box.hub / "relic5").exists()


def test_what_relic_scan_has_to_read(box):
    """bin/relic5-push --folders, for relic5 import: no list, nothing. It needs no parts yet: on a new machine there are none."""
    ask = lambda: subprocess.run([PUSH, "--folders"], env=box.e | {"RELIC5_SRC": str(box.tmp / "no parts yet")}, capture_output=True, text=True)
    assert (ask().returncode, ask().stdout) == (0, "")
    box.list("skip-folders", box.folder("secret"))
    assert (ask().returncode, ask().stdout) == (0, "")
    top = box.home / ".claude/projects"
    box.list("only-folders", box.folder("widget"))
    assert ask().stdout == f"{top}/{encoded(box.folder('widget'))}\n"
    (box.home / ".codex/sessions").mkdir(parents=True)
    box.list("only-folders", box.folder("widget/tools"), "~/.codex/sessions", "~/.claude")      # the name can be two folders, and the push asks again. ~/.claude is no folder of transcripts
    assert ask().stdout == f"{top}/{encoded(box.folder('widget-tools'))}\n{box.home}/.codex/sessions\n"
    box.list("only-folders", "/x/nowhere")
    assert ask().returncode == 2 and "so there is nothing to read" in ask().stderr and ask().stdout == ""


def test_an_s3_hub_and_a_list_do_not_go_together(box):
    box.list("only-folders", box.folder("widget"))
    r = box.push(RELIC5_HUB="s3://b/p", RELIC5_S3_KEY=str(box.lists / "only-folders"), PATH=f"{box.tmp}/bin:{os.path.dirname(fake_aws(box))}:{os.environ['PATH']}")
    assert r.returncode == 2 and "an s3:// hub cannot keep the rows it already has of what stays here" in r.stderr


def fake_aws(box):
    put(box.tmp / "aws/aws", "#!/bin/sh\nexit 1\n")
    (box.tmp / "aws/aws").chmod(0o755)
    return str(box.tmp / "aws/aws")


# ---- the rules alone ----

def rules(tmp_path, only=None, skip=None):
    for name, lines in (("only", only), ("skip", skip)):
        if lines is not None:
            (tmp_path / name).write_text("\n".join(lines))
    return folders.load(str(tmp_path / "only"), str(tmp_path / "skip"))


@pytest.mark.parametrize("line,yes,no", [
    ("/x/acme/widget", ["/x/acme/widget", "/x/acme//widget/"], ["/x/acme/widget-tools", "/x/acme/widget/web", "/x/acme/Widget", "/x/acme", "/y/x/acme/widget"]),
    ("/x/acme/widget*", ["/x/acme/widget", "/x/acme/widget-tools"], ["/x/acme/widget/web", "/x/acme/a-widget"]),
    ("/x/*/widget", ["/x/acme/widget"], ["/x/widget", "/x/a/b/widget"]),
    ("*/acme/widget", ["/x/acme/widget", "/acme/widget", "/y/z/acme/widget"], ["/x/lacme/widget", "/x/acme/widget/web"]),
    ("-x-acme-widget", ["/x/acme/widget", "/x/acme-widget"], ["/x/acme/widget/web", "/x/acme/widget-tools"]),
    ("/x/a.b/c d", ["/x/a.b/c d"], ["/x/axb/c d", "/x/a.b/c-d"]),
])
def test_only_is_exact(tmp_path, line, yes, no):
    f = rules(tmp_path, only=[line])
    assert [f.goes(p) for p in yes] == [True] * len(yes) and [p for p in no if f.goes(p)] == [] and not f.goes("")


@pytest.mark.parametrize("line,stay,go", [
    ("/x/acme/widget", ["/x/acme/widget", "/x/acme/widget/web/a", "/X/Acme/WIDGET/web"], ["/x/acme/widget-tools", "/x/acme", "/x/acme/a/widget"]),
    ("/x/acme*", ["/x/acme/widget", "/x/acme-2/a/b"], ["/x/b/acme", "/x"]),
    ("*/acme", ["/x/acme/widget", "/acme", "/y/z/acme/a"], ["/x/lacme/widget"]),
    ("-x-acme", ["/x/acme/widget", "/x/acme"], ["/x/acme-2"]),
    ("~", [os.path.expanduser("~/a/b")], ["/x/acme"]),
])
def test_skip_is_with_all_below(tmp_path, line, stay, go):
    f = rules(tmp_path, skip=[line])
    assert [p for p in stay if f.goes(p)] == [] and [p for p in go if not f.goes(p)] == []


def test_a_name_below_projects(tmp_path):
    """It has lost what was a / in it. Who knows what it stands for is asked, and in doubt it stays."""
    f = rules(tmp_path, skip=["/x/acme/widget"])
    assert not f.name_goes("-x-acme-widget", []) and not f.name_goes("-x-acme-widget-tools", []) and f.name_goes("-x-acme-widgets", [])
    assert f.name_goes("-x-acme-widget-tools", ["/x/acme/widget-tools"]) and not f.name_goes("-x-acme-widget-tools", ["/x/acme/widget-tools", "/x/acme/widget/tools"])
    (tmp_path / "skip").unlink()
    f = rules(tmp_path, only=["/x/acme/widget-tools"])
    assert not f.name_goes("-x-acme-widget-tools", []) and f.name_goes("-x-acme-widget-tools", ["/x/acme/widget-tools"])
    assert not f.name_goes("-x-acme-widget-tools", ["/x/acme/widget-tools", "/x/acme/widget/tools"])
    f = rules(tmp_path, only=["-x-acme-widget-tools"])
    assert f.name_goes("-x-acme-widget-tools", []) and f.name_goes("-x-acme-widget-tools", ["/x/acme/widget/tools"]) and not f.name_goes("-x-acme-widget", [])


@pytest.mark.parametrize("text", ["widget", "acme/widget", "./x", "/", "~/", "*", "*/", "*/*", "-", "/x/../y", "/x/./y", "~x/y", "C:\\x"])
def test_what_is_no_folder(tmp_path, text):
    with pytest.raises(skiplist.Stop, match="line 2: .* is no folder"):
        rules(tmp_path, skip=["# a remark", text])


def test_a_list_from_any_editor(tmp_path):
    (tmp_path / "skip").write_bytes("\ufeff/x/a b   # mine\r\n\r\n#/x/c\r\n/x/d#e\r\n~/f/\r\n".encode())
    assert [x.path for x in folders.load(str(tmp_path / "only"), str(tmp_path / "skip")).skip] == ["/x/a b", "/x/d#e", os.path.expanduser("~/f")]
    assert not folders.load(str(tmp_path / "only"), "/dev/null") and Folders(None, None).said() == "" and Folders(None, None).goes("/x")


def test_the_name_is_the_one_that_claude_code_gives():
    """As its own function does it: each character that is no plain letter or digit is a dash, and an emoji is two of JavaScript's."""
    assert encoded("/opt/Code/github.com/acme/my_widget.v2 b") == "-opt-Code-github-com-acme-my-widget-v2-b" and encoded("/x/ψ/ก😀") == "-x------"


def test_the_words_of_the_documents():
    """The push says where to read more, and it is there."""
    doc = open(os.path.join(REPO, "docs/IMPORT.md")).read()
    assert "## Whole folders" in doc and all(f"~/.config/relic5/{n}" in doc for n in ("skip-folders", "only-folders", "skip-sessions"))
