"""relic5 context (#352): where the last sessions in a project left off, for a SessionStart hook. Project matching (the
repo, its worktrees, the same repo on another machine, a meta with no cwd), clipping under 2 KB, the empty project,
the hub down (CLI and hook script exit 0 and print nothing), and the route, the MCP tool and the CLIs on top."""
import json, os, subprocess, sys

import duckdb
import pytest
from fastapi.testclient import TestClient

from conftest import COLS, META_COLS, row, write_parquet
from relic5 import context as C, mcp
from relic5.query import Relic5, UsageError

REPO = "/opt/Code/github.com/laris-co/book-library"
PROJ = "-opt-Code-github-com-laris-co-book-library"
COLS_M = META_COLS + ["cwd", "title"]
TYPES = {"n_rows": "BIGINT", "months": "VARCHAR[]", **{k: "BIGINT" for k in META_COLS[11:]}}
NOW = "2026-10-30T12:00:00Z"
HOOK = os.path.join(os.path.dirname(__file__), "..", "bin", "relic5-session-start")


def m(sid, last, cwd=REPO, proj=PROJ, title=None, tier="main", parent=None, engine="claude"):
    return {"base": sid + ".jsonl", "tier": tier, "sid": sid, "parent_sid": parent, "engine": engine, "proj": proj,
            "cat": "book-library", "first_ts": last[:11] + "00:00:00.000Z", "last_ts": last, "n_rows": 4, "months": [last[:7]],
            **{k: 1 for k in META_COLS[11:]}, "cwd": cwd, "title": title}


def talk(sid, ts, asked, said):
    return [row(asked, ts, sid=sid), row(said, ts[:-5] + "9.000Z", sid=sid, role="assistant")]


@pytest.fixture
def hub(tmp_path):
    return build(str(tmp_path))


def build(root):
    """The test store: one repo with its worktrees, a Codex run, the same repo on the mba, and what must not count."""
    text = (talk("r1-main", "2026-10-30T10:00:00.000Z", "add the books MCP", "books MCP done: 7 tools")
            + talk("w1-wt", "2026-10-30T09:00:00.000Z", "covers in the worktree", "covers drawn")
            + talk("c1-claude-wt", "2026-10-29T09:00:00.000Z", "a claude worktree run", "ran it")
            + talk("mba-1", "2026-10-28T09:00:00.000Z", "the same repo on the mba", "seen from the mba")
            + talk("old-1", "2026-09-01T09:00:00.000Z", "too old for 14 days", "old reply")
            + talk("two-1", "2026-10-30T11:00:00.000Z", "another repo with a longer name", "not this one")
            + talk("cx-1", "2026-10-30T08:00:00.000Z", "a codex session", "codex reply")
            + [row("<local-command-stdout>ok</local-command-stdout>", "2026-10-30T10:30:00.000Z", sid="r1-main"),
               row("only the agent spoke", "2026-10-30T07:00:00.000Z", sid="quiet-1", role="assistant"),
               row("a subagent's prompt", "2026-10-30T10:10:00.000Z", sid="agent-1")])
    for mon in ("2026-09", "2026-10"):
        write_parquet(f"{root}/parts/m5/text/{mon}.parquet", COLS, [r for r in text if r["month"] == mon])
    write_parquet(f"{root}/parts/m5/meta/sessions.parquet", COLS_M, [
        m("r1-main", "2026-10-30T10:30:00.000Z", title="Books MCP"),
        m("w1-wt", "2026-10-30T09:00:09.000Z", cwd=REPO + "/wt/covers-neo-2026-10-30", proj=PROJ + "-wt-covers-neo-2026-10-30"),
        m("c1-claude-wt", "2026-10-29T09:00:09.000Z", cwd=REPO + "/.claude/worktrees/x1", proj=PROJ + "--claude-worktrees-x1"),
        m("old-1", "2026-09-01T09:00:09.000Z"),
        m("two-1", "2026-10-30T11:00:09.000Z", cwd=REPO + "-two", proj=PROJ + "-two"),
        m("cx-1", "2026-10-30T08:00:09.000Z", cwd=REPO, proj=None, engine="codex"),
        m("quiet-1", "2026-10-30T07:00:09.000Z"),
        m("agent-1", "2026-10-30T10:10:00.000Z", tier="subagent", parent="r1-main"),
    ], types=TYPES)
    # the mba: the same repo under ~/Code, and a meta from before cwd (the Claude project folder only)
    write_parquet(f"{root}/parts/mba/meta/sessions.parquet", META_COLS, [
        m("mba-1", "2026-10-28T09:00:09.000Z", proj="-Users-nat-Code-github-com-laris-co-book-library")], types=TYPES)
    return root


@pytest.fixture
def relic(hub, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", NOW)
    return Relic5(hub, duckdb.connect())


def sids(out):
    return [s["uuid"] for s in out["sessions"]]


def test_a_worktree_is_its_repo():
    assert C.project_of(REPO + "/wt/covers-neo-2026-10-30") == REPO
    assert C.project_of(REPO + "/wt/covers/src/deep/") == REPO
    assert C.project_of(REPO + "/.claude/worktrees/wf_1/") == REPO
    assert C.project_of(REPO + "/") == REPO
    assert C.project_of(REPO + "/web/wtx") == REPO + "/web/wtx"     # only a folder named wt is a worktree
    # a ghq root or a home under a folder named wt is not a worktree: only one inside the repo is
    assert C.project_of("/srv/wt/repos/relic5") == "/srv/wt/repos/relic5"
    assert C.project_of("/Users/wt/Code/github.com/o/r") == "/Users/wt/Code/github.com/o/r"
    assert C.project_of("/Users/wt/Code/github.com/o/r/wt/a/src") == "/Users/wt/Code/github.com/o/r"
    assert C.project_of("/srv/wt/repos/r/wt/slug") == "/srv/wt/repos/r"   # not a ghq path: a worktree root at the end
    cond, params = C.match("/srv/wt/repos/relic5", True)
    assert "/srv" not in params and "/srv/" not in params


def test_repo_and_its_worktrees_newest_first(relic):
    out = C.context(relic, REPO, days=14, limit=10)
    # the repo, its wt/ and .claude/worktrees/ runs, Codex in the repo, the same repo on the mba (no cwd: by proj);
    # not book-library-two, not the 2026-09 session, not the subagent, not the session where nobody asked anything
    assert sids(out) == ["r1-main", "w1-wt", "cx-1", "c1-claude-wt", "mba-1"]
    assert out["total"] == 6 and out["project"] == REPO   # quiet-1 counts in the window but has no ask to show
    assert out["sessions"][0]["link"] == "relic5://session/r1-main" and out["sessions"][0]["age"] == "1h ago"
    assert out["sessions"][0]["asked"] == "add the books MCP"   # the command output after it is not an ask
    assert out["sessions"][0]["reply"] == "books MCP done: 7 tools" and out["sessions"][0]["title"] == "Books MCP"
    assert {s["machine"] for s in out["sessions"]} == {"m5", "mba"}
    # asked from inside a worktree: the same answer
    assert sids(C.context(relic, REPO + "/wt/covers-neo-2026-10-30", 14, 10)) == sids(out)
    # the same repo named by its ghq tail, from anywhere
    assert sids(C.context(relic, "github.com/laris-co/book-library", 14, 10)) == sids(out)
    # days 0 = all time: the 2026-09 session too; limit cuts newest first
    assert "old-1" in sids(C.context(relic, REPO, 0, 10))
    assert sids(C.context(relic, REPO, 14, 2)) == ["r1-main", "w1-wt"]


def test_an_ask_before_many_notifications(hub, monkeypatch):
    """The noise is left out before the newest rows are picked: ten task notifications after the ask do not hide it."""
    monkeypatch.setenv("RELIC5_NOW", NOW)
    rows = talk("bg-1", "2026-10-30T11:00:00.000Z", "run the index in the background", "started it")
    rows += [row(f"<task-notification>job {i} done</task-notification>", f"2026-10-30T11:{10 + i:02d}:00.000Z", sid="bg-1")
             for i in range(10)]
    rows += [row("[Request interrupted by user]", "2026-10-30T11:30:00.000Z", sid="bg-1"),
             row("  \n ", "2026-10-30T11:31:00.000Z", sid="bg-1")]
    write_parquet(f"{hub}/parts/arra/text/2026-10.parquet", COLS, rows)
    write_parquet(f"{hub}/parts/arra/meta/sessions.parquet", COLS_M, [m("bg-1", "2026-10-30T11:31:00.000Z")], types=TYPES)
    out = C.context(Relic5(hub, duckdb.connect()), REPO, 14, 10)
    bg = next(s for s in out["sessions"] if s["uuid"] == "bg-1")
    assert bg["asked"] == "run the index in the background" and bg["reply"] == "started it"
    assert sids(out)[0] == "bg-1"


def test_text_block(relic):
    t = C.context(relic, REPO, 14, 3)["text"]
    assert t.startswith("relic5: where the last sessions in this project left off (3 of 6, the last 14 days, newest first):")
    assert '- 1h ago · m5 · "Books MCP" · relic5://session/r1-main\n  asked: "add the books MCP"\n  reply: "books MCP done: 7 tools"\n' in t
    assert "· m5 codex ·" in t and "relic5 recap <id>" in t


def test_clipped_under_two_kb(hub, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", NOW)
    long_th = "ภาษาไทยยาวมาก " * 200   # 3 bytes a character in UTF-8
    rows, metas = [], []
    for i in range(20):
        sid = f"l{i:02d}-long"
        ts = f"2026-10-30T{i % 10:02d}:{i:02d}:00.000Z"
        rows += talk(sid, ts, f"ask {i} " + long_th, "reply " + "x" * 3000)
        metas.append(m(sid, ts, title="T" * 300))
    write_parquet(f"{hub}/parts/m5/text/2026-10.parquet", COLS, rows)
    write_parquet(f"{hub}/parts/m5/meta/sessions.parquet", COLS_M, metas, types=TYPES)
    os.remove(f"{hub}/parts/mba/meta/sessions.parquet")
    out = C.context(Relic5(hub, duckdb.connect()), REPO, 14, 20)
    assert len(out["sessions"]) == 20
    assert 0 < len(out["text"].encode()) <= C.MAX_BYTES
    assert all(len(ln) <= 200 for ln in out["text"].splitlines())
    assert "…" in out["text"]                                    # clipped, and says so
    assert len(out["sessions"][0]["asked"]) <= C.ASK_W            # the JSON carries the clipped lines too


def test_render_drops_the_oldest_last():
    s = [{"age": "1h ago", "machine": "m5", "engine": "claude", "title": "t" * 70, "link": "relic5://session/" + "a" * 36,
          "asked": "q" * 160, "reply": "r" * 120}] * 10
    t = C.render(s, 10, 14, max_bytes=900)
    assert len(t.encode()) <= 900 and t.count("\n- ") + t.startswith("- ") < 10 and "of 10" in t


def test_empty_project(relic):
    out = C.context(relic, "/nowhere/at/all", 14, 5)
    assert out["sessions"] == [] and out["text"] == "" and out["total"] == 0
    with pytest.raises(UsageError):
        C.context(relic, "  ", 14, 5)


def test_no_meta_is_empty_not_an_error(tmp_path):
    out = C.context(Relic5(str(tmp_path), duckdb.connect()), REPO)
    assert out["text"] == "" and out["sessions"] == []


def test_route_and_mcp_tool(hub, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", NOW)
    monkeypatch.setenv("RELIC5_WARM", "0")   # no warm-up thread asking routes into the next test's perf counts
    from relic5.api import make_app
    from relic5.doors import Doors
    tokens = {"m5": "tok-m5"}
    c = TestClient(make_app(hub, tokens, Doors(tokens, enabled=False)))
    r = c.get("/api/context", params={"project": REPO + "/wt/x", "days": "14", "limit": "2"}, headers={"Authorization": "Bearer tok-m5"})
    assert r.status_code == 200 and [s["uuid"] for s in r.json()["sessions"]] == ["r1-main", "w1-wt"]
    assert c.get("/api/context", params={"limit": "0", "project": REPO}, headers={"Authorization": "Bearer tok-m5"}).status_code == 400
    ok, out = mcp.call_tool(Relic5(hub, duckdb.connect()), "relic_context", {"project": REPO, "limit": 1, "parent": "t1"})
    assert ok and sids(out) == ["r1-main"] and out["text"]
    ok, e = mcp.call_tool(Relic5(hub, duckdb.connect()), "relic_context", {"project": REPO, "colour": "red"})
    assert not ok and "unknown argument" in e[1]
    assert "relic_context" in {t["name"] for t in mcp.TOOLS}


def env_for(hub, **kw):
    e = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")}
    return e | {"RELIC5_NOW": NOW, "RELIC5_SWR": "0", "RELIC5_TOKEN_FILE": "/nonexistent", "RELIC5_HUB_URL_FILE": "/nonexistent",
                "RELIC5_STORAGE": "/nonexistent", "RELIC5_SEEN_JSON": os.environ["RELIC5_SEEN_JSON"]} | kw


def cli(args, env, cwd=None):
    return subprocess.run([sys.executable, "-m", "relic5.cli", "context", *args], env=env, cwd=cwd, capture_output=True, text=True, timeout=60)


def test_cli_reads_the_store_and_prints_the_block(hub):
    r = cli(["--project", REPO + "/wt/covers-neo-2026-10-30", "--limit", "2"], env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1"))
    assert r.returncode == 0 and r.stdout.startswith("relic5: where the last sessions") and "relic5://session/w1-wt" in r.stdout
    j = cli(["--project", REPO, "--json"], env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1"))
    assert json.loads(j.stdout)["project"] == REPO
    empty = cli(["--project", "/nowhere"], env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1"))
    assert empty.returncode == 0 and empty.stdout == ""
    bad = cli(["--days", "two"], env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1"))
    assert bad.returncode == 2 and "--days must be a whole number" in bad.stderr


def git_repo(path):
    """A git repo with one commit, a subfolder src/ and a linked worktree wt/a: its real path."""
    path.mkdir()
    g = lambda *a: subprocess.run(["git", *a], cwd=path, check=True, capture_output=True)
    g("init", "-q")
    g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    g("worktree", "add", "-q", str(path / "wt" / "a"), "-b", "a")
    (path / "src").mkdir()
    return os.path.realpath(path)


def test_cli_project_names_a_folder_as_its_repo(hub, tmp_path):
    """--project '.', a subfolder or a worktree is sent as the repo it is in; a host/org/repo tail and a folder that is
    not on this machine are sent as typed."""
    real = git_repo(tmp_path / "repo")
    env = env_for(hub, RELIC5_ROOT=hub, RELIC5_LOCAL="1")
    project = lambda *a, cwd=None: json.loads(cli([*a, "--json"], env, cwd=cwd).stdout)["project"]
    assert project("--project", ".", cwd=os.path.join(real, "src")) == real
    assert project("--project", os.path.join(real, "src")) == real
    assert project("--project", os.path.join(real, "wt", "a")) == real
    assert project(cwd=os.path.join(real, "src")) == real                       # no --project: the current folder's repo
    assert project("--project", "github.com/laris-co/book-library") == "github.com/laris-co/book-library"
    assert project("--project", REPO) == REPO                                    # not here: as typed


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A hub over HTTP whose store has a session this machine's store does not (arra, newer): (url, url file, token file)."""
    import socket, threading, time
    import uvicorn
    from relic5.api import make_app
    from relic5.doors import Doors
    monkeypatch.setenv("RELIC5_NOW", NOW)   # the hub runs in this process
    monkeypatch.setenv("RELIC5_WARM", "0")
    root = build(str(tmp_path / "hub-side"))
    write_parquet(f"{root}/parts/arra/text/2026-10.parquet", COLS, talk("arra-new", "2026-10-30T11:50:00.000Z", "only the hub has this", "yes"))
    write_parquet(f"{root}/parts/arra/meta/sessions.parquet", COLS_M, [m("arra-new", "2026-10-30T11:50:09.000Z")], types=TYPES)
    tokens = {"m5": "tok-m5"}
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(make_app(root, tokens, Doors(tokens, enabled=False)), host="127.0.0.1", port=port,
                                        log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}"
    (tmp_path / "hub-url").write_text(url + "\n")
    (tmp_path / "token").write_text(f"{url} tok-m5\n")
    yield url, str(tmp_path / "hub-url"), str(tmp_path / "token")
    srv.should_exit = True


def test_cli_asks_the_hub_first_with_a_store_here(hub, served, tmp_path):
    """#352: a store on this machine (days behind the hub) does not answer context while the default hub does; the
    store answers when the hub refuses this machine, and --local still reads it."""
    url, url_file, tok = served
    env = env_for(hub, RELIC5_ROOT=hub, RELIC5_HUB_URL_FILE=url_file, RELIC5_TOKEN_FILE=tok)
    r = cli(["--project", REPO, "--json"], env)
    assert r.returncode == 0 and sids(json.loads(r.stdout))[0] == "arra-new", r.stderr
    local_only = cli(["--project", REPO, "--json", "--local"], env)
    assert "arra-new" not in sids(json.loads(local_only.stdout))
    (tmp_path / "bad-token").write_text(f"{url} not-the-token\n")
    refused = cli(["--project", REPO, "--json"], env | {"RELIC5_TOKEN_FILE": str(tmp_path / "bad-token")})
    assert refused.returncode == 0 and sids(json.loads(refused.stdout))[0] == "r1-main", refused.stderr


def test_cli_hub_down_exits_0_and_prints_nothing(tmp_path):
    env = env_for(str(tmp_path), RELIC5_ROOT=str(tmp_path / "no-store"), RELIC5_URL="http://127.0.0.1:9", RELIC5_CONTEXT_TIMEOUT="2")
    r = cli(["--project", REPO], env)
    assert r.returncode == 0 and r.stdout == "" and "hub unreachable" in r.stderr


def test_git_project_of_a_worktree(tmp_path):
    from relic5.cli import git_project
    repo = tmp_path / "repo"
    repo.mkdir()
    g = lambda *a, cwd=repo: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
    g("init", "-q")
    g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    g("worktree", "add", "-q", str(repo / "wt" / "a"), "-b", "a")
    (repo / "sub").mkdir()
    real = os.path.realpath(repo)
    assert git_project(str(repo)) == real
    assert git_project(str(repo / "sub")) == real
    assert git_project(str(repo / "wt" / "a")) == real          # a linked worktree: its main checkout
    assert git_project(str(tmp_path)) == str(tmp_path)           # not a repo: the folder itself


def hook(env, cwd):
    return subprocess.run(["/bin/sh", HOOK], env=env, cwd=cwd, input='{"source": "startup"}', capture_output=True, text=True, timeout=60)


def stub(tmp_path, body):
    p = tmp_path / "relic5-stub"
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(0o755)
    return str(p)


def test_hook_prints_the_block(tmp_path):
    env = env_for(str(tmp_path), RELIC5_BIN=stub(tmp_path, 'echo "relic5: where the last sessions ($1 in $(pwd -P))"'),
                  CLAUDE_PROJECT_DIR=str(tmp_path))
    r = hook(env, "/")
    assert r.returncode == 0 and r.stdout == f"relic5: where the last sessions (context in {os.path.realpath(tmp_path)})\n"


def no_timeout_path(tmp_path):
    """A PATH with perl and sleep but no timeout(1), as on a stock Mac: the hook's perl watchdog."""
    import shutil
    d = tmp_path / "bin-perl"
    d.mkdir(exist_ok=True)
    for tool in ("perl", "sleep"):
        if not (d / tool).exists() and shutil.which(tool):
            (d / tool).symlink_to(shutil.which(tool))
    return str(d)


def test_hook_is_quiet_when_anything_is_wrong(tmp_path):
    import time
    for path in (os.environ["PATH"], no_timeout_path(tmp_path)):
        for body in ("echo half; exit 1", "sleep 30", "exit 0"):    # a failure, a hang (cut after timeout + 3 s), nothing
            env = env_for(str(tmp_path), RELIC5_BIN=stub(tmp_path, body), RELIC5_CONTEXT_TIMEOUT="0", PATH=path)
            t0 = time.monotonic()
            r = hook(env, str(tmp_path))
            assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (path, body)
            assert time.monotonic() - t0 < 15, (path, body)
    r = hook(env_for(str(tmp_path), RELIC5_BIN="/no/such/relic5"), str(tmp_path))     # not installed
    assert (r.returncode, r.stdout) == (0, "")
    r = hook(env_for(str(tmp_path), RELIC5_BIN=stub(tmp_path, "echo x"), CLAUDE_PROJECT_DIR="/no/such/dir"), str(tmp_path))
    assert (r.returncode, r.stdout) == (0, "")


def test_hook_with_the_real_cli_and_no_hub(tmp_path):
    core = stub(tmp_path, f'exec {sys.executable} -m relic5.cli "$@"')
    env = env_for(str(tmp_path), RELIC5_BIN=core, RELIC5_ROOT=str(tmp_path / "no-store"), RELIC5_URL="http://127.0.0.1:9",
                  RELIC5_CONTEXT_TIMEOUT="2", PYTHONPATH=os.path.join(os.path.dirname(__file__), "..", "src"))
    r = hook(env, str(tmp_path))
    assert (r.returncode, r.stdout) == (0, "")
