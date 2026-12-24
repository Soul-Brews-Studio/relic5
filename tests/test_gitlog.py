"""gitlog.py: git commits as the "git" layer: parse, fold across machines and clones, role, index, search, show, status."""
import fnmatch, hashlib, json, os, random
from datetime import timedelta

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from relic5 import fts, gitlog
from relic5.parts import Parts
from relic5.query import Relic5
from relic5.status import status

H1, H2, H3 = "a" * 40, "b" * 40, "c" * 40
CLAUDE = "🤖 Generated with [Claude Code](https://claude.ai/code)\n\nCo-Authored-By: Claude <noreply@anthropic.com>"


def rec(h, when, subject, body="", name="Nat"):
    return "\x1f".join([h, when, when, name, "n@x", subject, body]) + "\x1e\n"


def put(root, machine, repo, *recs):
    p = os.path.join(root, "parts", machine, "git", repo + ".log")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("".join(recs))


def table(root):
    assert gitlog.build(root) == gitlog.table(root)
    return pq.read_table(gitlog.table(root)).to_pylist() + pq.read_table(gitlog.open_table(root)).to_pylist()


def test_parse_fold_role(tmp_path):
    root = str(tmp_path)
    first = rec(H1, "2025-03-25T16:28:00+07:00", "Fix template paths for ESPHome builds", CLAUDE)
    put(root, "m5", "github.com/laris-co/esphome-fw", first, rec(H2, "2025-04-02T09:00:00+07:00", "plain change"))
    put(root, "white", "github.com/laris-co/esphome-fw", first)                   # the same commit on two machines
    put(root, "white", "github.com/nazt/esphome-fw", first,                       # and in a fork
        rec(H3, "2025-05-01T10:00:00Z", "codex did it", "Co-authored-by: Codex <noreply@openai.com>"), "garbage\x1fonly\x1e")
    rows = table(root)
    assert [r["hash"] for r in rows] == [H1, H2, H3]
    one = rows[0]
    assert one["machines"] == ["m5", "white"] and one["repos"] == ["github.com/laris-co/esphome-fw", "github.com/nazt/esphome-fw"]
    assert one["role"] == "commit-claude" and one["ts"] == "2025-03-25T09:28:00.000Z" and one["month"] == "2025-03"
    assert one["sid"] == "git:github.com/laris-co/esphome-fw" and one["cat"] == "laris-co/esphome-fw" and one["engine"] == "git"
    assert one["text"].startswith("Fix template paths for ESPHome builds\n\n") and one["text"].endswith(f"laris-co/esphome-fw {H1[:12]} by Nat")
    assert [r["role"] for r in rows[1:]] == ["commit", "commit-codex"]


def test_indexed_searched_shown_counted(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-24T03:00:00Z")
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    assert fts.build(root, con, log=lambda s: None) == []                          # no logs pushed: no git table, no new generation
    put(root, "m5", "github.com/laris-co/esphome-fw", rec(H1, "2025-03-25T16:28:00+07:00", "Fix template paths for ESPHome builds", CLAUDE))
    assert fts.build(root, con, log=lambda s: None) == ["git_history"]
    assert fts.build(root, con, log=lambda s: None) == []                          # unchanged logs: nothing rebuilt
    r = Relic5(root, duckdb.connect())
    hits = r.search("ESPHome template", with_="git")["hits"]
    assert len(hits) == 1 and hits[0]["layer"] == "git" and hits[0]["role"] == "commit-claude"
    assert hits[0]["repo_key"] == "github.com/laris-co/esphome-fw" and hits[0]["partition"] == "2025-03"
    assert not [h for h in r.search("ESPHome")["hits"] if h["layer"] == "git"]     # talk and commits stay apart
    assert [h["layer"] for h in r.search("ESPHome", with_="all")["hits"]].count("git") == 1
    shown = r.show(hits[0]["link"])
    assert shown["layer"] == "git" and shown["target"]["hash"] == H1 and H1 in shown["notes"][0] and shown["before"] == []
    g = status(root)["git"]
    assert g["commits"] == 1 and g["claude"] == 1 and g["first_claude"] == "2025-03-25T16:28:00.000+07:00"
    assert g["months"] == {"2025-03": {"commits": 1, "claude": 1, "codex": 0}}


def test_our_orgs_whole_others_only_ours(tmp_path, monkeypatch):
    """With a git-own file: an org where we wrote >= 10% is kept whole (team included); elsewhere only our commits."""
    root = str(tmp_path)
    own = tmp_path / "git-own"
    own.write_text("# us\nn@x\n*@soulbrews.studio\n")
    monkeypatch.setenv("RELIC5_GIT_OWN", str(own))
    hx = lambda i: f"{i:040x}"
    team = [rec(hx(i), "2025-06-01T00:00:00Z", f"team {i}", name="Mate") for i in range(1, 9)]
    put(root, "m5", "github.com/laris-co/app", rec(hx(100), "2025-06-01T00:00:00Z", "ours"), *[t.replace("n@x", "mate@x") for t in team])
    oss = [rec(hx(200 + i), "2025-06-01T00:00:00Z", f"upstream {i}", CLAUDE).replace("n@x", f"dev{i}@x") for i in range(50)]
    put(root, "m5", "github.com/bigoss/lib", *oss, rec(hx(300), "2025-07-01T00:00:00Z", "my fix upstream").replace("n@x", "neo@soulbrews.studio"))
    rows = table(root)
    got = {r["title"]: r["ours"] for r in rows}
    assert got == {"ours": True, **{f"team {i}": False for i in range(1, 9)}, "my fix upstream": True}
    assert gitlog.sig(root)[-1] == ["git-own", "n@x", "*@soulbrews.studio"]   # a new identity rebuilds the table


def in_memory(root, own):
    """The fold as it was before #429: every log whole, every commit a dict, the list sorted. The yardstick below."""
    def ours(email):
        return any(fnmatch.fnmatchcase(email.lower(), p) for p in own)

    logs = []
    for machine, repo, path in gitlog.files(root):
        with open(path, "rb") as f:
            recs = [r.lstrip("\n").split("\x1f") for r in f.read().decode("utf-8", "replace").split("\x1e")]
        logs.append((machine, repo, path, [r for r in recs if len(r) == 7 and len(r[0]) == 40 and set(r[0]) <= set("0123456789abcdef")]))
    org = lambda repo: "/".join(repo.split("/")[:2])
    seen = {o: [c for _, repo, _, cs in logs if org(repo) == o for c in cs] for o in {org(repo) for _, repo, _, _ in logs}}
    our_orgs = {o for o, cs in seen.items() if not own or sum(ours(c[4]) for c in cs) >= 0.10 * len(cs) > 0}
    out = {}
    for machine, repo, path, cs in logs:
        for h, authored, committed, name, email, subject, body in cs:
            if org(repo) not in our_orgs and not ours(email):
                continue
            key = hashlib.md5(f"git\n{h}".encode()).hexdigest()
            if r := out.get(key):
                r["machines"], r["repos"] = sorted({*r["machines"], machine}), sorted({*r["repos"], repo})
                continue
            if not (ts := gitlog._when(authored) or gitlog._when(committed)):
                continue
            th, short, body = (ts + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%S.000+07:00"), repo.split("/", 1)[-1], body.strip()
            out[key] = dict(machine=machine, machines=[machine], msgkey=key, chunk=0, key=key, month=th[:7], sid=f"git:{repo}",
                            ts=ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"), ts_th=th, role=gitlog.role(subject, body), engine="git", cat=short, title=subject,
                            text="\n\n".join(x for x in (subject, body, f"{short} {h[:12]} by {name}") if x), path=os.path.relpath(path, root),
                            hash=h, repo=repo, repos=[repo], author=name, email=email, committed=committed, ours=ours(email))
    return sorted(out.values(), key=lambda r: (r["ts"], r["msgkey"]))


@pytest.mark.parametrize("now", ["2026-12-24T03:00:00Z", "2025-02-20T03:00:00Z", "2025-01-10T03:00:00Z"], ids=["all old", "cut in two", "few old"])
@pytest.mark.parametrize("own", [[], ["me@x", "*@us.dev"]], ids=["every commit", "ours only"])
def test_the_logs_read_in_pieces_fold_as_the_whole_logs_do(tmp_path, monkeypatch, own, now):
    """Machines, forks, the same commit in many logs and twice in one, equal times, no time, bytes that are no UTF-8,
    broken records, a log without its last mark, an empty one: the same table as the fold in memory, in the same order."""
    monkeypatch.setenv("RELIC5_NOW", now)
    monkeypatch.setenv("RELIC5_GIT_OWN", str(tmp_path / "git-own"))
    (tmp_path / "git-own").write_text("".join(f"{p}\n" for p in own))
    rnd = random.Random(429)
    mails = ["me@x", "Me@X", "neo@us.dev", *(f"dev{i}@y" for i in range(9))]
    whens = [f"2025-{m:02d}-{d:02d}T{h:02d}:30:00{z}" for m in (1, 2, 3) for d in (1, 2) for h in (0, 5, 23) for z in ("Z", "+07:00", "-03:30")] + ["", "no time"]
    words = ["fix", "สวัสดี", "🤖" * 5, CLAUDE, "a\n\nb ", "Co-authored-by: Codex <noreply@openai.com>", " ", "x" * 700, "", "\u3000", "\x1c"]
    def commit(i):
        w = rnd.choice(whens)
        return "\x1f".join([hashlib.sha1(b"%d" % i).hexdigest(), w, rnd.choice([w, rnd.choice(whens)]), rnd.choice(["Nat", "นัท"]), rnd.choice(mails),
                            f"{rnd.choice(words)} {i}", rnd.choice(words) + rnd.choice(words)]).encode() + b"\x1e"
    pool = [commit(i) for i in range(400)] + [b"b" * 40 + b"\x1f2024-12-31T00:00:00Z" * 2 + b"\x1fNat\x1fme@x\x1fbefore Claude\x1f\x1e"]
    odd = [b"\n", b"garbage\x1e", b"zz\x1f" * 6 + b"\x1e", b"\xff\xfe\x1e", b"A" * 40 + b"\x1f" * 6 + b"\x1e", b"1" * 40 + b"\x1f" * 5 + b"\x1e", b"2" * 40 + b"\x1f" * 7 + b"\x1e",
           b"0" * 40 + b"\x1f2025-01-01T00:00:00Z\x1f\x1fbad \xe0\xa4\x1fme@x\x1f\xf0\x9f\x98\x1fend \xc3\x1e"]
    for machine in ("m5", "white"):
        for repo in ("h/us/app", "h/us/lib", "h/big/oss", "h/big/oss2", "g/one"):
            p = tmp_path / "parts" / machine / "git" / f"{repo}.log"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\n".join(rnd.choice(pool) if rnd.random() < 0.95 else rnd.choice(odd) for _ in range(rnd.randrange(150, 400)))[:-1])
    (tmp_path / "parts/white/git/h/us/none.log").write_bytes(b"")
    monkeypatch.setattr(gitlog, "PIECE", 100)     # smaller than many a record
    monkeypatch.setattr(gitlog, "ROWS", 7)
    monkeypatch.setattr(fts, "SPAN", 20_000)
    (tmp_path / "index/_git/.tmp/sort").mkdir(parents=True)      # a run was killed here
    want, root = in_memory(str(tmp_path), own), str(tmp_path)
    spans = []
    def counted(*a, real=fts.spans):
        spans.extend(got := real(*a))
        return got
    monkeypatch.setattr(fts, "spans", counted)
    gitlog.build(root)
    older, newer = pq.read_table(gitlog.table(root)), pq.read_table(gitlog.open_table(root))
    cut = {"2026": "2026-12", "2025-02": "2025-02", "2025-01": "2024-12"}[now[:7] if now < "2026" else "2026"]
    assert older.to_pylist() == [r for r in want if r["month"] < cut] and newer.to_pylist() == [r for r in want if r["month"] >= cut]
    assert older.schema.equals(newer.schema) and older.schema.equals(pa.Table.from_pylist(want).schema)
    assert len(want) > (300 if not own else 100) and len(spans) > 5 and max(len(r["repos"]) for r in want) >= 4
    assert sorted(os.listdir(tmp_path / "index" / "_git")) == ["commits.parquet", "open.parquet", "sig.json"]
    c = gitlog.counts(root)
    by = lambda what: sum(r["role"] == what for r in want)
    assert (c["commits"], c["ours"], c["claude"], c["codex"], c["repos"]) == (
        len(want), sum(r["ours"] for r in want), by("commit-claude"), by("commit-codex"), len({r["repo"] for r in want}))
    assert c["first_claude"] == min(r["ts_th"] for r in want if r["role"] == "commit-claude")
    assert list(c["months"]) == sorted({r["month"] for r in want}) and sum(m["codex"] for m in c["months"].values()) == c["codex"]


def stamp(root):
    return {f: os.stat(os.path.join(root, "index/_git", f)).st_ino for f in ("commits.parquet", "open.parquet")}


def test_new_commits_do_not_make_the_old_ones_again(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-24T03:00:00Z")
    con, repo, said = duckdb.connect(), "github.com/org/app", []
    build = lambda: fts.build(root, con, log=said.append)
    Parts(root).index(con, log=lambda s: None)
    old, new, late = rec(H1, "2025-03-25T16:28:00+07:00", "an old pelican"), rec(H2, "2026-10-20T09:00:00Z", "a new heron"), rec(H3, "2026-08-02T09:00:00Z", "a late stork")
    put(root, "m5", repo, old)
    assert "git_history" in build() and "git_open" not in fts.current(root)
    assert fts.unseen(root) == []
    was, gen = stamp(root), fts.current(root)["git_history"]
    put(root, "m5", repo, old, new)
    assert fts.unseen(root) == ["git"] and build() == ["git_open"] and any("those before 2026-10 stay" in s for s in said)
    assert stamp(root)["commits.parquet"] == was["commits.parquet"] and fts.current(root)["git_history"] == gen and fts.unseen(root) == []
    r = Relic5(root, duckdb.connect())
    found = lambda q: [h["repo_key"] for h in r.search(q, with_="git")["hits"]]
    assert found("pelican") == found("heron") == [repo] and r.show(r.search("heron", with_="git")["hits"][0]["link"])["target"]["hash"] == H2
    assert gitlog.counts(root)["commits"] == 2
    put(root, "m5", repo, old, new, late)                                        # an old branch that is pushed now
    assert sorted(build()) == ["git_history", "git_open"] and found("stork") == [repo]
    put(root, "white", repo, old)                                                # an old commit on one more machine
    assert "git_history" in build() and table(root)[0]["machines"] == ["m5", "white"]
    put(root, "m5", repo, new, late)
    put(root, "white", repo)
    build()                                                                      # its branch is gone everywhere
    assert found("pelican") == [] and [x["hash"] for x in table(root)] == [H3, H2]
    monkeypatch.setenv("RELIC5_NOW", "2026-11-05T03:00:00Z")
    assert not {"git_history", "git_open"} & set(build())                        # last month is open for two more weeks
    monkeypatch.setenv("RELIC5_NOW", "2026-11-16T03:00:00Z")
    assert "git_history" in build() and found("heron") == [repo] and "git_open" not in fts.current(root)


def test_a_run_that_was_stopped_and_a_hub_from_before_are_made_whole(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-24T03:00:00Z")
    root, repo = str(tmp_path), "github.com/org/app"
    recs = [rec(H1, "2025-03-25T16:28:00+07:00", "old"), rec(H2, "2026-10-20T09:00:00Z", "new")]
    put(root, "m5", repo, *recs)
    real = gitlog.rfs.replace
    def stopped(a, b):
        if b.endswith("open.parquet"):
            raise KeyboardInterrupt
        real(a, b)
    monkeypatch.setattr(gitlog.rfs, "replace", stopped)
    with pytest.raises(KeyboardInterrupt):
        gitlog.build(root)
    monkeypatch.setattr(gitlog.rfs, "replace", real)
    assert [r["title"] for r in table(root)] == ["old", "new"]
    pq.write_table(pa.Table.from_pylist(table(root)), gitlog.table(root))        # as before #456: one file, and a list in sig.json
    os.remove(gitlog.open_table(root))
    with open(os.path.join(root, "index/_git/sig.json"), "w") as f:
        json.dump(gitlog.sig(root), f)
    assert gitlog.counts(root)["commits"] == 2                                   # what reads it reads the one file
    assert [r["title"] for r in table(root)] == ["old", "new"] and gitlog.counts(root)["commits"] == 2


def test_no_git_is_needed_here(root, monkeypatch):
    """A hub reads the pushed logs, and one without any has no git tables: neither runs git."""
    monkeypatch.setenv("PATH", "/no/such/folder")
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    assert not [k for k in fts.current(root) if k.startswith("git")] and gitlog.counts(root) is None and gitlog.source(root) is None
    assert Relic5(root, duckdb.connect()).search("pelican", with_="git")["hits"] == []
    put(root, "m5", "github.com/org/app", rec(H1, "2025-03-25T16:28:00+07:00", "an old pelican"))
    assert fts.build(root, con, log=lambda s: None) == ["git_history"]


def test_logs_that_change_while_they_are_read_and_logs_without_a_commit(tmp_path, monkeypatch):
    root, repo = str(tmp_path), "github.com/org/app"
    put(root, "m5", repo)
    assert table(root) == [] and gitlog.counts(root)["commits"] == 0 and gitlog.counts(root)["first_claude"] is None
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)                                       # an empty table stops nobody
    put(root, "m5", repo, rec(H1, "2025-03-25T16:28:00+07:00", "first"))
    real = gitlog.commits
    def pushed(path):   # a push comes between the two readings
        yield from real(path)
        put(root, "m5", repo, rec(H1, "2025-03-25T16:28:00+07:00", "first"), rec(H2, "2025-04-02T09:00:00+07:00", "second"))
    monkeypatch.setattr(gitlog, "commits", pushed)
    assert [r["title"] for r in table(root)] == ["first"]
    monkeypatch.setattr(gitlog, "commits", real)
    assert [r["title"] for r in table(root)] == ["first", "second"]                # the next run has it
