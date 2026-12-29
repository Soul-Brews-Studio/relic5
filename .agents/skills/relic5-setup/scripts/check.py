#!/usr/bin/env python3
"""check.py: try all of relic5 on this machine without touching anything of yours.

    uv run python .agents/skills/relic5-setup/scripts/check.py            # in a relic5 checkout, after `uv sync`
    ... check.py --app            # also Ammi, the menu bar app (macOS with Xcode's tools; a few minutes the first time)
    ... check.py --only mcp,web   # some groups (what they need runs too)
    ... check.py --json out.json  # the same table for a program
    ... check.py --keep           # leave the throw-away home, to look around in it

It makes a throw-away home with made-up sessions, starts a hub of its own on a free port of 127.0.0.1, asks it everything, and
stops it. It never reads your ~/.claude, never writes ~/.config/relic5 and never talks to your hub. Standard library only.
Exit code: 0 all good, 1 something failed, 2 it could not begin.
"""
import argparse, hashlib, http.server, json, math, os, platform, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.request, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

GROUPS = ["tools", "data", "push", "index", "cli", "web", "meaning", "mcp", "rust", "tokens", "care", "app", "safe"]
rows, facts = [], {}


def say(group, name, state, note=""):
    rows.append({"group": group, "check": name, "result": state, "note": note})
    print(f"{ {'PASS': '✓', 'FAIL': '✗', 'SKIP': '–'}[state]} {state}  {group:<7} {name}" + (f"   ({note})" if note else ""), flush=True)


class Skip(Exception):
    pass


def check(group, name):
    """Run the function at once and write down how it went. A string it returns is the note."""
    def deco(f):
        if group not in WANT:
            return f
        try:
            say(group, name, "PASS", f() or "")
        except Skip as e:
            say(group, name, "SKIP", str(e))
        except Exception as e:
            say(group, name, "FAIL", re.sub(r"\s+", " ", f"{type(e).__name__}: {e}")[:400])
        return f
    return deco


def need(ok, why):
    if not ok:
        raise AssertionError(why)


def find_checkout(given):
    for d in ([Path(given)] if given else [Path.cwd(), *Path.cwd().parents, *Path(__file__).resolve().parents]):
        if (d / "src/relic5").is_dir() and (d / "bin/relic5-push").is_file():
            return d.resolve()
    sys.exit("check.py: no relic5 checkout here. Run it inside one, or name it with --checkout DIR.")


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--checkout"), ap.add_argument("--only", default=""), ap.add_argument("--json")
ap.add_argument("--app", action="store_true"), ap.add_argument("--bare", action="store_true", help="as on a machine without relic-scan, relic-extract and the Rust relic5"), ap.add_argument("--keep", action="store_true")
opt = ap.parse_args()
only = [g for g in opt.only.split(",") if g]
if set(only) - set(GROUPS):
    sys.exit(f"check.py: the groups are {', '.join(GROUPS)}")
WANT = set(only) | {"tools", "data", "push", "index", "safe"} if only else set(GROUPS) - (set() if opt.app else {"app"})
if opt.app:
    WANT.add("app")
if "rust" in WANT:   # its search by meaning needs the vectors
    WANT.add("meaning")
REPO = find_checkout(opt.checkout)
CORE = REPO / ".venv/bin/relic5"
if not CORE.exists():
    print(f"check.py: {CORE} is not there. Run `uv sync` in {REPO} first.", file=sys.stderr)
    sys.exit(2)

REAL = Path.home()


def mine():
    """What must not change: name, size and time of everything below ~/.config/relic5 and in ~/.relic-scan and ~/.relic-extract."""
    seen = {}
    for d in (REAL / ".config/relic5", REAL / ".arra"):
        for p in (sorted(d.rglob("*")) if d.is_dir() else []):
            try:
                s = p.stat()
                seen[str(p)] = (s.st_size, s.st_mtime_ns)
            except OSError:
                pass
    return seen


before = mine()
# the real path: on a Mac /tmp and $TMPDIR are links, and a push refuses a folder that is really somewhere else
BOX = Path(tempfile.mkdtemp(prefix="relic5-check-")).resolve()
os.chmod(BOX, 0o700)
BIN = BOX / "bin"
BIN.mkdir()
(BIN / "relic5-core").symlink_to(CORE)


def tools(name):
    dirs = (*os.environ.get("PATH", "").split(os.pathsep), str(REAL / ".local/bin"), str(REAL / ".cargo/bin"))
    return [str(Path(d) / name) for d in dict.fromkeys(filter(None, dirs)) if os.access(Path(d) / name, os.X_OK)]


def tool(name):
    return next(iter(tools(name)), None)


def rust():
    for p in (REPO / "cli/target/native/relic5", REPO / "cli/target/release/relic5", *tools("relic5")):   # `uv run` puts the core first on the PATH
        if Path(p).exists() and open(p, "rb").read(2) != b"#!":   # the core is a script of Python's; a small build does not say "(engine rs)"
            return str(p)


def env(home, **more):
    """A new environment, not a copy: nothing of the caller's RELIC5_* or tokens comes along."""
    keep = {k: os.environ[k] for k in ("LANG", "LC_ALL", "USER", "LOGNAME", "SHELL", "TERM", "SSL_CERT_FILE") if k in os.environ}
    path = [str(BIN), str(REPO / ".venv/bin"), *os.environ.get("PATH", "").split(os.pathsep), str(REAL / ".local/bin"), str(REAL / ".cargo/bin")]
    return {**keep, "HOME": str(home), "PATH": os.pathsep.join(path), "TMPDIR": str(BOX), "RELIC5_PYTHON": str(REPO / ".venv/bin/python"),
            "XDG_CONFIG_HOME": str(Path(home) / ".config"), "GHQ_ROOT": str(Path(home) / "no-repos"), "RELIC5_GUARDED": "Documents,Desktop,Downloads", **more}


def run(cmd, e, rc=0, timeout=120, stdin=None):
    p = subprocess.run([str(c) for c in cmd], env=e, cwd=e["HOME"], capture_output=True, text=True, timeout=timeout, input=stdin)
    if rc is not None and p.returncode != rc:
        raise AssertionError(f"`{Path(str(cmd[0])).name} {' '.join(map(str, cmd[1:]))}` ended with {p.returncode}, not {rc}: {(p.stderr or p.stdout)[-300:]}")
    return p


# ---- the made-up sessions -------------------------------------------------------------------------------------------
# A search by meaning leaves out texts shorter than 80 characters, so one answer here is longer
NOW = datetime.now(timezone.utc)
stamp = lambda minutes: (NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
name_id = lambda s: str(uuid.uuid5(uuid.NAMESPACE_URL, "relic5-check/" + s))
TEA, GARDEN, OLD, HOMEONLY, ROBOT = (name_id(n) for n in ("tea", "garden", "old", "stays", "robot"))
TALK = {
    "tea": (TEA, "tea-shop", 90, ["Why does the kettle-timer stop at 90 seconds?", "The kettle-timer loop counts to 90, so the kettle stops early. I changed it to 180 seconds and tried it twice with a full pot.",
                                  "ช่วยจดสูตรชามะลิไว้ด้วยครับ", "จดสูตรชามะลิแล้วครับ ใช้น้ำ 80 องศา แช่ 3 นาที"]),
    "garden": (GARDEN, "garden-bot", 60, ["Water the tomatoes when the soil is dry.", "The moisture-probe now opens the valve below 30 percent."]),
    "old": (OLD, "tea-shop", 60 * 24 * 45, ["Which oolong did we order last time?", "The order was two boxes of high-mountain-oolong."]),
    "stays": (HOMEONLY, "diary", 50, ["The word is blue-heron-stays-home.", "Noted: blue-heron-stays-home."]),
}


def write_claude(home, key):
    sid, proj, age, texts = TALK[key]
    d = Path(home) / ".claude/projects" / f"-work-{proj}"
    d.mkdir(parents=True, exist_ok=True)
    last, out = None, []

    def add(who, content, i):
        nonlocal last
        u, m = name_id(f"{key}{i}"), {"role": who, "content": content}
        if who == "assistant":
            m.update(id=f"msg_{key}{i}", type="message", model="claude-example", usage={"input_tokens": 10, "output_tokens": 20})
        out.append({"parentUuid": last, "isSidechain": False, "userType": "external", "cwd": f"/work/{proj}", "sessionId": sid, "version": "2.0.0",
                    "gitBranch": "main", "type": who, "message": m, "uuid": u, "timestamp": stamp(age - i)})
        last = u
    n = 0
    for i, t in enumerate(texts):
        add("user" if i % 2 == 0 else "assistant", t if i % 2 == 0 else [{"type": "text", "text": t}], n)
        n += 1
    if key == "tea":
        add("assistant", [{"type": "tool_use", "id": "toolu_tea1", "name": "Bash", "input": {"command": "grep -n sleep kettle.py", "description": "Find the loop"}}], n)
        add("user", [{"type": "tool_result", "tool_use_id": "toolu_tea1", "content": "12: sleep(90)"}], n + 1)
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))


def write_codex(home):
    day = NOW - timedelta(minutes=40)
    d = Path(home) / f".codex/sessions/{day:%Y/%m/%d}"
    d.mkdir(parents=True, exist_ok=True)
    msg = lambda who, text, i: {"timestamp": stamp(40 - i), "type": "response_item", "payload": {
        "type": "message", "role": who, "content": [{"type": "input_text" if who == "user" else "output_text", "text": text}]}}
    lines = [{"timestamp": stamp(40), "type": "session_meta", "payload": {"id": ROBOT, "timestamp": stamp(40), "cwd": "/work/robot-arm", "originator": "codex_cli_rs",
                                                                         "cli_version": "0.100.0", "source": "cli", "model_provider": "openai"}},
             msg("user", "Calibrate the gripper-servo please.", 1), msg("assistant", "The gripper-servo is centred at 1500 microseconds.", 2)]
    (d / f"rollout-{day:%Y-%m-%dT%H-%M-%S}-{ROBOT}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines))


def make_home(machine, keys, codex=False):
    home = BOX / machine
    (home / ".config/relic5").mkdir(parents=True)
    (home / ".arra").mkdir()
    (home / ".arra/relic.toml").write_text("[extract.streams.thinking]\nenabled = true\n\n[extract.streams.tools]\nenabled = true\n")
    (home / ".config/relic5/machine").write_text(machine + "\n")
    (home / ".relic-scan").mkdir()   # relic-scan looks below the home and in /opt/Code; here it shall not even list the names there
    (home / ".relic-scan/_config.json").write_text('{"exclude": ["/opt/Code/"]}\n')
    (home / ".claude").mkdir()
    (home / ".claude/CLAUDE.md").write_text("# House rules (2026-01-01)\n\n- Tea is made with the porcelain-pot rule.\n")
    for k in keys:
        write_claude(home, k)
    if codex:
        write_codex(home)
    (home / ".claude/projects/-work-tea-shop/memory").mkdir(parents=True, exist_ok=True)
    (home / ".claude/projects/-work-tea-shop/memory/tea.md").write_text(
        "---\nname: tea\ndescription: how the tea is made\nmetadata:\n  type: project\n---\n\nThe jasmine-note: 80 degrees, 3 minutes.\n")
    return home


LAPTOP = make_home("laptop", ["tea", "old", "stays"], codex=True)
DESK = make_home("desk", ["tea", "garden"])       # it holds a copy of the laptop's tea session
HUB = BOX / "hub"                                  # the account that the hub runs in
(HUB / ".config/relic5").mkdir(parents=True)
STORE = HUB / "relic5"
STORE.mkdir()
SCAN, EXTRACT, RUST = (None, None, None) if opt.bare else (tool("relic-scan"), tool("relic-extract"), rust())
hubenv = env(HUB, RELIC5_ROOT=str(STORE), RELIC5_LOCAL="1")
serve = None


# A push goes over ssh. This `ssh` is a stand-in: it runs the command here, in the hub's home, so nothing leaves this machine and no key is
# needed. The desk comes in as with a limited key (docs/LIMITED-KEYS.md): through `relic5 receive desk`, which opens no shell.
(BIN / "ssh").write_text(f"""#!/bin/sh
while [ $# -gt 0 ]; do case $1 in -[bcDEeFIiJLlmOopQRSWw]) shift 2 ;; -*) shift ;; *) break ;; esac; done
who=$1; shift
export HOME='{HUB}' RELIC5_LOCAL=1 RELIC5_ROOT='{STORE}'; unset RELIC5_HUB_SSH RELIC5_NEW_MACHINE XDG_CONFIG_HOME; cd "$HOME" || exit 255
case $who in desk@*) SSH_ORIGINAL_COMMAND="$*"; export SSH_ORIGINAL_COMMAND; exec '{CORE}' receive desk ;; esac
exec /bin/sh -c "$*"
""")
(BIN / "ssh").chmod(0o755)


def core(*a, **k):
    return run([CORE, *a], hubenv, **k)


# An embedder that only looks like one: a vector from the words, where a few words count as the same. Enough to see that vectors are made,
# stored and searched; it says nothing about how good a real model is.
SAME = {w: k for k, ws in {"tea": "kettle-timer kettle tea clock", "stop": "stop stops end early ends", "wet": "water tomatoes moisture-probe valve soil rain-barrel"}.items() for w in ws.split()}


class Embedder(http.server.BaseHTTPRequestHandler):
    calls = 0

    def log_message(self, *_):
        pass

    def answer(self, d):
        raw = json.dumps(d).encode()
        self.send_response(200), self.send_header("content-type", "application/json"), self.send_header("content-length", str(len(raw))), self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.answer({"status": "ok", "vector_space_identity": SPACE, "models": [EMBED_MODEL]})

    def do_POST(self):
        Embedder.calls += 1
        out = []
        for t in json.loads(self.rfile.read(int(self.headers["content-length"])))["input"]:
            v = [0.0] * 768
            for w in re.findall(r"[a-z0-9-]+|[^\x00-\x7f]+", re.sub(r"^(title: none \| text: |task: [^|]*\| query: )", "", t).lower()):
                v[int(hashlib.md5(SAME.get(w, w).encode()).hexdigest(), 16) % 768] += 3.0 if w in SAME else 0.5
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v] if any(v) else [1.0] + [0.0] * 767)
        self.answer({"model": EMBED_MODEL, "embeddings": out})


def push(home, *a, rc=0, **more):
    e = env(home, RELIC5_HUB_SSH=f"{Path(home).name}@127.0.0.1", **more)
    p = run([REPO / "bin/relic5-push", *a], e, rc=None)
    need(p.returncode == rc, f"relic5-push {' '.join(a)} ended with {p.returncode}, not {rc}: {(p.stdout + p.stderr)[-300:]}")
    return p.stdout + p.stderr


def stop():
    if serve and serve.poll() is None:
        serve.send_signal(signal.SIGTERM)
        try:
            serve.wait(15)
        except subprocess.TimeoutExpired:
            serve.kill()


def end_it(*_):
    raise KeyboardInterrupt


for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):   # stopped from outside, the hub goes too and the home is cleared
    signal.signal(sig, end_it)
print(f"relic5 check · {REPO} · throw-away home {BOX}\n")
try:
    # ---- tools ------------------------------------------------------------------------------------------------------
    @check("tools", "relic5, the Python core")
    def _():
        facts["core"] = core("--version").stdout.strip()
        return facts["core"]

    @check("tools", "relic5, the Rust command")
    def _():
        if not RUST:
            raise Skip("not installed: `setup.sh tools --go`. The core alone does everything but import, link, searched and trace")
        return run([RUST, "--version"], hubenv).stdout.strip()

    @check("tools", "relic-scan and relic-extract")
    def _():
        if not (SCAN and EXTRACT):
            raise Skip("not installed: the check writes the hub's files itself, as docs/PARTS.md describes. To send real sessions you need both")
        need("--json" in run([EXTRACT, "status", "--help"], hubenv).stdout, "this relic-extract is too old: an import cannot compare its counts with the hub. `setup.sh tools --go` renews it")
        return "; ".join(run([t, "--version"], hubenv).stdout.strip() for t in (SCAN, EXTRACT))

    # ---- data -------------------------------------------------------------------------------------------------------
    def parts_by_hand(home, machine, keys):
        """docs/PARTS.md in short, for a machine without relic-scan: one parquet file for each month and stream."""
        rs = []
        for k in keys:
            sid, proj, age, texts = TALK[k]
            for i, t in enumerate(texts):
                who, ts = ("user", "assistant")[i % 2], stamp(age - i)
                rs.append([hashlib.blake2b(t.encode(), digest_size=16).hexdigest(), hashlib.md5(f"{sid}{i}".encode()).hexdigest(), 0, sid, ts, "claude", who, who, None, None, proj, t])
        code = '''import duckdb,json,os,sys
rows,out=json.load(sys.stdin),sys.argv[1]
c=duckdb.connect(); c.execute("CREATE TABLE t(key VARCHAR,msgkey VARCHAR,chunk BIGINT,sid VARCHAR,ts VARCHAR,engine VARCHAR,role VARCHAR,type VARCHAR,kind VARCHAR,name VARCHAR,cat VARCHAR,text VARCHAR)")
c.executemany("INSERT INTO t VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",rows)
c.execute("CREATE TABLE u AS SELECT *, strftime(ts::TIMESTAMPTZ AT TIME ZONE 'Asia/Bangkok','%Y-%m-%dT%H:%M:%S.%g+07:00') ts_th, strftime(ts::TIMESTAMPTZ AT TIME ZONE 'Asia/Bangkok','%Y-%m') AS month FROM t")
os.makedirs(out,exist_ok=True)
for (m,) in c.execute("SELECT DISTINCT month FROM u").fetchall(): c.execute(f"COPY (SELECT * FROM u WHERE month='{m}') TO '{out}/{m}.parquet' (FORMAT parquet)")
meta=sys.argv[2]; os.makedirs(meta,exist_ok=True)
c.execute(f"""COPY (SELECT sid, sid||'.jsonl' AS base, 'main' AS tier, NULL::VARCHAR AS parent_sid, engine, '-work-'||cat AS proj, cat, min(ts) AS first_ts, max(ts) AS last_ts,
  count(*) AS n_rows, list(DISTINCT month) AS months, count(*) AS text_rows, count(*) AS text_msgs, count(*) FILTER (role='user') AS user_text, count(*) FILTER (role='assistant') AS assistant_text,
  0::BIGINT AS thinking, 0::BIGINT AS tool_calls, 0::BIGINT AS tool_results, 0::BIGINT AS tool_errors, '/work/'||cat AS cwd, arg_min(text, ts) AS title
  FROM u GROUP BY sid, engine, cat) TO '{meta}/sessions.parquet' (FORMAT parquet)""")
'''
        run([REPO / ".venv/bin/python", "-c", code, Path(home) / ".relic-extract/text", Path(home) / ".relic-scan/meta"], env(home), stdin=json.dumps(rs))

    @check("data", "find and cut the made-up sessions")
    def _():
        if not (SCAN and EXTRACT):
            parts_by_hand(LAPTOP, "laptop", ["tea", "old"]), parts_by_hand(DESK, "desk", ["tea", "garden"])
            return "written by hand"
        for home in (LAPTOP, DESK):
            run([SCAN, "run", "--root", home], env(home))
            run([EXTRACT, "run"], env(home))
        n = len(list((LAPTOP / ".relic-extract").rglob("*.parquet")))
        need(n >= 3, f"only {n} files for the laptop: text of two months and tools were expected")
        return f"{n} month files for the laptop"

    # ---- push -------------------------------------------------------------------------------------------------------
    @check("push", "a machine that the hub does not know is refused")
    def _():
        out = push(LAPTOP, rc=2)
        need("RELIC5_NEW_MACHINE=1" in out, out[-200:])
        need(not (STORE / "parts/laptop").exists(), "something was sent all the same")

    @check("push", "a session on the skip list stays at home")
    def _():
        if not SCAN:   # a push with a skip list looks into relic-scan's own files, to find forks of the session
            push(LAPTOP, RELIC5_NEW_MACHINE="1")
            raise Skip("needs relic-scan. The laptop sent the rest")
        (LAPTOP / ".config/relic5/skip-sessions").write_text(f"{HOMEONLY}   # the diary\n")
        out = push(LAPTOP, RELIC5_NEW_MACHINE="1")
        need("skip list" in out, out[-300:])
        need(list((STORE / "parts/laptop/text").glob("*.parquet")), "no text arrived")

    @check("push", "a second machine, with a key that opens no shell")
    def _():
        push(DESK, RELIC5_NEW_MACHINE="1")

    @check("push", "a dry run sends nothing")
    def _():
        was = sorted(str(p) for p in STORE.rglob("*"))
        push(DESK, "-n")
        need(was == sorted(str(p) for p in STORE.rglob("*")), "the store changed")

    # ---- index ------------------------------------------------------------------------------------------------------
    @check("index", "index what came")
    def _():
        core("index", "--root", STORE, "--wait", timeout=300)

    def search(words, *a, via=None, e=None):
        p = run([via or CORE, "search", words, "--json", *a], e or hubenv, rc=None)
        need(p.returncode in (0, 1), p.stderr[-300:])
        return json.loads(p.stdout or "{}").get("hits", [])

    @check("index", "a message that two machines sent is one hit")
    def _():
        hits = search("kettle-timer")
        q = [h for h in hits if h.get("role") == "user"]
        need(len(q) == 1, f"{len(q)} hits")
        need(sorted(q[0].get("machines", [])) == ["desk", "laptop"], f"machines: {q[0].get('machines')}")
        facts["uid"] = q[0]["uid"]
        facts["link"] = f"relic5://{q[0].get('partition')}/{q[0]['uid']}"

    @check("index", "what stays at home is not on the hub")
    def _():
        if not SCAN:
            raise Skip("needs relic-scan")
        need(not search("blue-heron-stays-home"), "the hub has it")

    @check("index", "Thai")
    def _():
        need(search("สูตรชามะลิ"), "no hit for a phrase that is there")
        return "words are split by a dictionary: ชามะลิ is one word, so มะลิ alone does not find it"

    @check("index", "an older month")
    def _():
        need(search("high-mountain-oolong"), "no hit")

    # ---- cli --------------------------------------------------------------------------------------------------------
    def commands(group, prog, e):
        month = (NOW - timedelta(days=45)).strftime("%Y-%m")
        table = [("search in one repo", ["search", "kettle-timer", "--repo", "tea-shop"], "kettle-timer"), ("search in tool calls", ["search", "sleep", "--with", "tools"], "kettle.py"),
                 ("search notes of memory", ["search", "jasmine-note", "--with", "memory"], "jasmine-note"), ("show a hit in full", ["show", facts.get("link", ""), "--after", "1"], "180"),
                 ("recap", ["recap", TEA], "kettle"), ("conversation", ["conversation", TEA], "End of transcript"), ("handoff", ["handoff", TEA], "kettle"),
                 ("chain", ["chain", TEA], TEA[:8]), ("at a moment", ["at", facts.get("link", "")], ""), ("arc of a topic", ["arc", "kettle-timer"], "kettle"), ("skills", ["skills"], ""),
                 ("pending", ["pending"], "BM25"), ("tail", ["tail", "--n", "5"], ""), ("status", ["status"], "laptop"), ("readings", ["readings"], ""),
                 ("help of one command", ["search", "--help"], "--semantic")]
        for title, args, word in table:
            if "tool" in title and not (SCAN and EXTRACT):
                continue

            @check(group, title)
            def _(args=args, word=word):
                p = run([prog, *args], e, rc=None)
                out = p.stdout + p.stderr
                need(p.returncode == 0, f"ended with {p.returncode}: {out[-250:]}")
                need(word in out, f"no {word!r} in: {out[:250]}")

        @check(group, "a command it does not know is refused")
        def _():
            need(run([prog, "no-such-command"], e, rc=None).returncode != 0, "it ended with 0")

    commands("cli", CORE, hubenv)

    # ---- the hub -----------------------------------------------------------------------------------------------------
    TOKENS, EMB = {}, ""
    if WANT & {"web", "mcp", "meaning", "tokens", "rust", "care", "app"}:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            PORT = s.getsockname()[1]
        URL = f"http://127.0.0.1:{PORT}"
        made = core("token", "new", "laptop", rc=None)
        found = re.search(r"r5t_[A-Za-z0-9_-]+", made.stdout + made.stderr)
        TOKENS["laptop"] = found.group(0) if found else ""
        told = run([REPO / ".venv/bin/python", "-c", "from relic5 import encode as e, embedders as m; print(e.ANE_MODEL[m.MODEL]); print(e.ANE_SPACE[m.MODEL])"], hubenv)
        EMBED_MODEL, SPACE = told.stdout.split("\n")[:2]
        emb = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Embedder)
        emb.daemon_threads = True
        threading.Thread(target=emb.serve_forever, daemon=True).start()
        EMB = f"http://127.0.0.1:{emb.server_port}"
        log = open(BOX / "serve.log", "w")
        # RELIC5_DOORS=token: everybody signs in, this machine too. That is how a hub on a shared computer runs
        serve = subprocess.Popen([str(CORE), "serve", "--root", str(STORE), "--host", "127.0.0.1", "--port", str(PORT)], stdout=log, stderr=log,
                                 env={**hubenv, "RELIC5_DOORS": "token", "RELIC5_DUCK_MEM": "2GB"}, cwd=HUB, start_new_session=True)
        for h in (LAPTOP, DESK):
            (h / ".config/relic5/hub-url").write_text(URL + "\n")
            (h / ".config/relic5/hub-ssh").write_text(f"{h.name}@127.0.0.1\n")
            (h / ".config/relic5/config.toml").write_text(f'[embed]\nane_url = "{EMB}"\n')
            t = h / ".config/relic5/token"
            t.write_text(f"{URL} {TOKENS['laptop']}\n")
            t.chmod(0o600)

    def ask(path, body=None, token=True, method=None, headers=None):
        r = urllib.request.Request(URL + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                   headers={"content-type": "application/json", "accept": "application/json, text/event-stream", **(headers or {}),
                                            **({"authorization": f"Bearer {TOKENS['laptop']}"} if token else {})})
        try:
            with urllib.request.urlopen(r, timeout=60) as f:
                return f.status, f.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")

    if serve:
        up = False
        for _ in range(240):
            try:
                up = ask("/health")[0] == 200
            except OSError:
                pass
            if up or serve.poll() is not None:
                break
            time.sleep(0.25)
        say("web", "the hub starts", "PASS" if up else "FAIL", f"127.0.0.1:{PORT}" if up else (BOX / "serve.log").read_text()[-300:])
        if not up:
            WANT -= {"web", "meaning", "mcp", "tokens", "rust", "app"}

    @check("web", "nobody comes in without a token")
    def _():
        got = {p: ask(p, token=False)[0] for p in ("/api/status", "/api/sessions", "/api/search?q=kettle-timer")}
        need(set(got.values()) == {401}, f"{got}")
        need(ask("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=False)[0] == 401, "/mcp answered")

    @check("web", "the page and all its files")
    def _():
        code, page = ask("/")
        files = re.findall(r'(?:src|href)="(?:\./|/)?(assets/[^"]+)"', page)
        need(code == 200 and files, f"{code}, {len(files)} files")
        bad = [f for f in files if ask("/" + f)[0] != 200]
        need(not bad, f"missing: {bad}")
        return f"{len(files)} files"

    for path in ("status", "sessions", "tail", "log", "homes", "memory", "oracles", "team", "clients", "links", "queries", "access", "asked", "saved", "trace", "tags",
                 "searched?q=kettle-timer", "perf", "storage", "usage", "activity", "hours/months", "readings", "artifacts", "passkeys", "missing", "lineage", f"recap?id={TEA}", f"handoff?id={TEA}",
                 f"conversation?id={TEA}", "search?query=kettle-timer"):
        @check("web", f"/api/{path.split('?')[0]}")
        def _(path=path):
            code, body = ask("/api/" + path)
            need(code == 200, f"{code}: {body[:200]}")

    # ---- meaning -----------------------------------------------------------------------------------------------------
    def until(what, seconds, why):
        end = time.time() + seconds
        while time.time() < end:
            try:
                ok = what()
            except AssertionError:   # "no vectors on the hub yet"
                ok = False
            if ok:
                return round(seconds - (end - time.time()))
            time.sleep(1)
        raise AssertionError(f"not after {seconds} s: {why()}")

    queue = lambda: json.loads(ask("/api/status")[1]).get("queue")

    @check("meaning", "the hub takes an embedder")
    def _():
        core("embedders", "add", "stand-in", EMB, "--model", EMBED_MODEL)
        need("stand-in" in core("embedders", "ls").stdout, "not in the list")

    @check("meaning", "the hub makes the vectors by itself")
    def _():
        n = until(lambda: search("why does the tea clock end early", "--semantic", e=env(LAPTOP)) and list(STORE.glob("index/_search/*/vec_*")), 120, lambda: str(queue())[:300])
        return f"after {n} s"

    @check("meaning", "a question in other words finds it")
    def _():
        hits = search("why does the tea clock end early", "--semantic", e=env(LAPTOP))
        need("kettle-timer" in str(hits[0]), f"first hit: {str(hits[0])[:200]}")

    @check("meaning", "/api/map")
    def _():
        code, body = ask("/api/map?limit=50")
        need(code == 200, f"{code}: {body[:200]}")

    # ---- mcp --------------------------------------------------------------------------------------------------------
    n_call = 0

    def rpc(method, params=None):
        global n_call
        n_call += 1
        code, body = ask("/mcp", {"jsonrpc": "2.0", "id": n_call, "method": method, "params": params or {}})
        need(code == 200, f"{method}: {code} {body[:200]}")
        if body.startswith(("event:", "data:")):
            body = next(x[5:] for x in body.splitlines() if x.startswith("data:"))
        d = json.loads(body)
        need("error" not in d, f"{d.get('error')}")
        return d["result"]

    def call(name, **a):
        r = rpc("tools/call", {"name": name, "arguments": a})
        text = r["content"][0]["text"]
        need(not r.get("isError"), text[:250])
        return text

    @check("mcp", "an agent connects")
    def _():
        r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check", "version": "1"}})
        need(r["serverInfo"]["name"] == "relic5", str(r)[:200])
        facts["tools"] = [t["name"] for t in rpc("tools/list")["tools"]]
        return f"{len(facts['tools'])} tools"

    def try_tools():
        first = json.loads(call("relic_search", query="kettle-timer"))
        tr, uid = first["trace"]["id"], first["hits"][0]["uid"]
        how = {"relic_search": dict(query="moisture-probe", parent=tr), "relic_show": dict(id=uid, after=1, parent=tr), "relic_session": dict(id=TEA), "relic_conversation": dict(id=TEA),
               "relic_handoff": dict(id=TEA), "relic_recap": dict(id=TEA), "relic_chain": dict(id=TEA), "relic_context": dict(project="/work/tea-shop"),
               "relic_at": dict(moment=facts["link"]), "relic_arc": dict(words="kettle-timer"), "relic_files": dict(contains="kettle"), "relic_trace": dict(id=tr),
               "relic_rule": dict(phrase="porcelain-pot"), "relic_rule_event": dict(rule="tea/porcelain-pot", phrase="porcelain-pot", text="Tea is made in the porcelain-pot.", why="a check"),
               "relic_searched": dict(query="kettle-timer"), "relic_tag": dict(target=tr, add=["check"]), "relic_tags": dict(tag="check"),
               "relic_found": dict(parent=tr, goal="why the timer stops", how="one search", found="the loop counted to 90"),
               "relic_artifact_put": dict(oracle="check", title="a note", text="<p>made by check.py</p>", ext="html")}
        for name in facts["tools"]:
            @check("mcp", name)
            def _(name=name):
                text = call(name, **how.get(name, {}))
                if name in ("relic_search", "relic_show"):
                    need("moisture-probe" in text if name == "relic_search" else "180" in text, text[:200])

    if "mcp" in WANT and facts.get("tools"):
        try:
            try_tools()
        except Exception as e:
            say("mcp", "the first search", "FAIL", str(e)[:300])

    @check("mcp", "over stdin, as a Mac's agent starts it")
    def _():
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "relic_search", "arguments": {"query": "gripper-servo" if SCAN and EXTRACT else "moisture-probe"}}}]
        p = run([CORE, "mcp"], env(LAPTOP), rc=None, stdin="".join(json.dumps(m) + "\n" for m in msgs))
        got = {d.get("id"): d for d in map(json.loads, filter(None, p.stdout.splitlines()))}
        need(3 in got and "hits" in str(got[3]) and not got[3].get("error"), f"{p.stdout[-200:]} {p.stderr[-200:]}")
        need("gripper-servo is centred" in str(got[3]) or "valve" in str(got[3]), "the search found nothing")

    # ---- rust, asking the hub -----------------------------------------------------------------------------------------
    if RUST:
        commands("rust", RUST, env(LAPTOP))
        for title, args, word in (("what was searched before", ["searched", "kettle-timer"], ""), ("trace of searches", ["trace"], ""), ("the hub's machines", ["links"], ""),
                                  ("search by meaning", ["search", "why does the tea clock end early", "--semantic"], "")):
            @check("rust", title)
            def _(args=args, title=title):
                p = run([RUST, *args], env(LAPTOP), rc=None)
                need(p.returncode == 0, f"ended with {p.returncode}: {(p.stdout + p.stderr)[-250:]}")
                if title == "search by meaning":
                    need("kettle-timer" in p.stdout, f"not found: {p.stdout[:200]} {p.stderr[:200]}")

        @check("rust", "relic5 import: scan, cut, push, compare")
        def _():
            if not (SCAN and EXTRACT):
                raise Skip("needs relic-scan and relic-extract")
            local = DESK / ".local/bin"      # an import looks there first
            local.mkdir(parents=True)
            (local / "relic5-push").symlink_to(REPO / "bin/relic5-push"), (local / "ssh").symlink_to(BIN / "ssh")
            (DESK / ".config/relic5/only-folders").write_text(f"{DESK}/.claude\n/work/tea-shop\n/work/garden-bot\n")   # nothing outside this home
            TALK["garden"][3].append("Tell me when the rain-barrel is full.")
            write_claude(DESK, "garden")
            p = run([RUST, "import", "--wait"], env(DESK, RELIC_CHAIN_LOG=str(BOX / "chain.log")), rc=None, timeout=420)
            need(p.returncode == 0, f"ended with {p.returncode}: {' / '.join((BOX / 'chain.log').read_text().splitlines()[-3:])}")
            need(search("rain-barrel", via=RUST, e=env(LAPTOP)), "the new message is not found")

    # ---- tokens, care ------------------------------------------------------------------------------------------------
    @check("tokens", "a token: made, listed, changed, taken away")
    def _():
        core("token", "new", "guest")
        need("guest" in core("token", "list").stdout, "not in the list")
        core("token", "rotate", "guest")
        core("token", "revoke", "guest")

    @check("tokens", "a token that was taken away opens nothing")
    def _():
        t = re.search(r"r5t_[A-Za-z0-9_-]+", core("token", "new", "gone").stdout).group(0)
        see = lambda: ask("/api/status", token=False, headers={"authorization": f"Bearer {t}"})[0]
        need(see() == 200, "the new one did not work")
        core("token", "revoke", "gone")
        need(see() == 401, "it still works")

    for title, args, codes in (("seals of the closed months", ["seals", "--verify"], (0,)), ("what could be cleaned up", ["gc"], (0,)), ("jobs", ["log"], (0,)), ("doctor", ["doctor"], (0, 1)),
                               ("machines that come and go", ["occasional"], (0,)), ("streams left out", ["streams-off"], (0,)), ("archive, dry run", ["archive"], (0, 1, 2))):
        @check("care", title)
        def _(args=args, codes=codes):
            p = core(*args, rc=None)
            need(p.returncode in codes, f"ended with {p.returncode}: {(p.stdout + p.stderr)[-250:]}")

    # ---- app ---------------------------------------------------------------------------------------------------------
    @check("app", "Ammi builds, and its own tests pass")
    def _():
        if platform.system() != "Darwin":
            raise Skip("macOS only")
        if not shutil.which("swift"):
            raise Skip("needs Xcode or its command line tools")
        p = subprocess.run(["swift", "test"], cwd=REPO / "tray", capture_output=True, text=True, timeout=1500)
        need(p.returncode == 0, (p.stdout + p.stderr)[-350:])

    @check("app", "Ammi draws every state, with made-up data")
    def _():
        app = REPO / "tray/.build/debug/Ammi"
        if platform.system() != "Darwin" or not app.exists():
            raise Skip("not built")
        subprocess.run([str(app), "--snapshot", str(BOX / "ammi")], capture_output=True, timeout=240)
        n = len(list((BOX / "ammi").glob("*.png")))
        need(n >= 3, f"{n} pictures")
        return f"{n} pictures"
except KeyboardInterrupt:
    say("safe", "the check ran to its end", "FAIL", "stopped by hand")
except Exception as e:
    say("safe", "the check ran to its end", "FAIL", f"{type(e).__name__}: {e}"[:400])
finally:
    stop()

    @check("safe", "the hub of this check has stopped")
    def _():
        need(not serve or serve.poll() is not None, "it still runs")

    @check("safe", "your own settings are as they were")
    def _():
        after = mine()
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        need(not changed, f"changed meanwhile (by this check, or by a relic5 of yours that works beside it): {changed[:5]}")

    count = {s: sum(r["result"] == s for r in rows) for s in ("PASS", "FAIL", "SKIP")}
    print(f"\n{count['PASS']} passed, {count['FAIL']} failed, {count['SKIP']} skipped")
    for r in rows:
        if r["result"] == "FAIL":
            print(f"  ✗ {r['group']}: {r['check']}: {r['note']}")
    if opt.json:
        Path(opt.json).write_text(json.dumps({"system": platform.platform(), "version": facts.get("core"), "count": count, "checks": rows}, indent=1, ensure_ascii=False) + "\n")
    if opt.keep:
        print(f"left for you: {BOX}")
    else:
        shutil.rmtree(BOX, ignore_errors=True)
sys.exit(1 if any(r["result"] == "FAIL" for r in rows) else 0)
