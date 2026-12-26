# CLI: `relic5` in Rust, the core in Python

Nat, 2026-10-26: "make relic5 cli using rust? … (just the cli) but the core same!". `relic5` on a machine is now a
Rust binary (`cli/`, about 2 MB). It owns the commands that talk to the hub, and it hands every other command, with
the same arguments, to the Python CLI under its second name, `relic5-core`. The hub, the index, the seals, the
embedder and the MCP server stay in Python, unchanged.

## Who does what

| command | where it runs | done by |
|---|---|---|
| `search`, `show`, `recap`, `conversation`, `readings`, `handoff`, `tail [-f] [--full]`, `pending`, `status`, `--version` | any machine, over the tailnet | **Rust** (`cli/src/cmds.rs`, line for line from `src/relic5/cli.py`) |
| `searched <words>`, `searched --link relic5://…`, `trace [<id>]` | any machine | **Rust** (`cli/src/searched.rs`): search what was already searched (past queries, found notes, tags), the way back from a message to the searches that found it, a trace chain. Hub: `/api/searched`, MCP `relic_searched` |
| `context [--repo PATH] [--days 14] [--limit 5]` | any machine, at a session's start | **Rust** (`cli/src/cmds.rs`; the Python CLI has it too): where the last sessions of this repo left off, as short plain text for a `SessionStart` hook (#352, below). Hub: `/api/context`; MCP `relic_context`; the core: `src/relic5/context.py` |
| `open [<path> \| <words>] [--print]` | any machine with a browser | **Rust** (`cli/src/open.rs`, #475): the page in the browser, signed in with this machine's token ("Signing in from a browser", below). A path of the hub (`/r/2026-12/…`, `/#tab=perf`), or words to search for. `--print`, an ssh session or a machine with nothing to open a browser with: the link is printed, "works once, for 2 minutes" |
| `memory status \| list \| search` | any machine | **Rust** (`cli/src/notes.rs`): relic5's memory notes on the hub |
| `hindsight …` | m5 | **Rust** (`cli/src/memory.rs`, `top.rs`): the Hindsight bank, its dispatcher workers, the live TUI (docs/HINDSIGHT.md) |
| `import [--wait \| --lazy]` (no subcommand) | each machine, by hand; `--lazy` for a timer | **Rust** (`cli/src/import.rs`, docs/IMPORT.md); `bin/relic5-import` now calls it. Ends after the push when the hub indexes by itself; `--wait` stays until it has |
| `link`, `links`, `sync <machine>... \| --all` | each machine; the hub | **Rust** (`cli/src/link.rs`, #473, docs/SYNC.md): a machine keeps one request open at the hub, and `sync` on the hub has it import. Hub: `/api/link`, `/api/links`, `/api/sync` (`src/relic5/machinelinks.py`) |
| `embedders add \| ls \| check \| rm` | the hub | Python core (`src/relic5/embedders.py`, #444): the embedders that the hub may call by itself (docs/EMBED-ENGINES.md) |
| `index`, `serve`, `seals`, `seal-day`, `gc`, `log`, `token`, `import repair-meta / relic3 / relic3-links / jsonl-truth` | the hub | Python core |
| `archive [--dry-run \| --apply] [YYYY-MM]`, `unarchive <session>` | this machine, no hub | Python core (`src/relic5/archive.py`, #367, docs/ARCHIVE.md): sealed and reconciled months of `~/.claude/projects` packed to `~/.relic5-archive/<YYYY-MM>.tar.zst`, verified, originals moved to a holding dir. Dry run by default; `--apply` only on a machine that opted in |
| `chain <session>`, `at <moment>`, `arc <words>` | any machine, over the tailnet | Python core (`src/relic5/timetravel.py`): time travel. `chain` = the sessions before and after one in the same worktree (relic3's `session --tree` / `chain`), `at` = everything around one hit or Bangkok time, `arc` = how a topic began and changed. Hub: `/api/chain`, `/api/at`, `/api/arc`; MCP `relic_chain`, `relic_at`, `relic_arc` (and `relic_recap`) |
| `skills [--since D] [--contains S] [--top N]`, `skills --sessions`, `skills --session <S>`, `skills --ai`, `skills --drift` | any machine, over the tailnet | Python core (`src/relic5/skills.py`, #299, #302): the skills a human typed (`/name`, Codex `$name`) in main-session prompts, once per session, relays and scheduled runs left out, checked against every indexed SKILL.md. Per skill: prompts, sessions, first/last, machines, launched (Skill tool calls), launched by an AI on its own, and months; per session; or one session's prompts. `--drift` (#374): the skills whose SKILL.md differs between machines, from a hash of each file's current config-layer sections (`src/relic5/skills_drift.py`): per skill its versions and which machines hold each; read-only; drift is per machine (a machine with two `~/.claude*` homes, or old plugin cache versions, is not drift when the others match; only the newest plugin version counts), `--machine M` lists the drifted skills M holds, compared with all machines; limits: frontmatter other than name/description and a swap of titled sections are not in the config layer, so copies differing only there hash the same; the web Skills page shows the same. `--ai`: the skills an AI launched with no human `/name` typed before them in that session, by skill, model and project. Hub: `/api/skills`; MCP `relic_skills` |
| `duck-mem [8GB] [--no-save]`, `serve --duck-mem 8GB` | the hub, or Nat's tailnet | Python core (`src/relic5/hubmem.py`, #306): the hub's DuckDB memory cap (default 6GB). Read it, or set it on the running hub (DuckDB `SET memory_limit`, no restart), saved in `~/.config/relic5/hub.json` for the next start. A change needs a tokenless door (the hub itself or Nat's tailnet); `duck-mem SIZE` sends no token on purpose. Start order: `--duck-mem`, `RELIC5_DUCK_MEM`, hub.json, 6GB. Hub: `GET`/`POST /api/duck-mem`; MCP `relic_hub_memory` |
| `occasional [--not] [machine ...]` | the hub | Python core (`src/relic5/machines.py`, #405): the machines that come and go, kept in `~/.config/relic5/hub.json`. One that has not pushed for a week is "away", never a problem (docs/MACHINES.md) |
| `streams-off [--not] [machine:stream ...]` | the hub | Python core (`src/relic5/machines.py`, #467): the streams a machine leaves out on purpose, kept beside them. `relic5 doctor` does not ask for these (docs/MACHINES.md, "Add one") |
| `embed`, `mcp`, `tui`, `eval`, `--help`, `<command> --help`, no arguments, an unknown command | Mac clients / anywhere | Python core |

A command for the core replaces the Rust process (`exec`), so its output, exit code and signals are the core's own.
The core is found in this order: `$RELIC5_CORE`, `relic5-core` on `PATH`, beside the Rust binary,
`~/.local/share/uv/tools/relic5/bin/relic5-core`, `~/relic5/app/.venv/bin/relic5-core`. The Rust binary never runs
itself again.

`relic5 <command> --help` (or `-h`, anywhere before a bare `--`) prints the lines of that command and does nothing else: no hub is
asked and nothing is written (#497). The lines are those of `relic5 --help`, the text at the top of `src/relic5/cli.py`, so a new
command gets its help by being named there. `import` and `link` have a longer one of their own in Rust. After a bare `--` it is a
word: `relic5 search -- --help`.

## When you need `serve`, and when you don't (#311)

`relic5 serve` keeps the whole store warm: the DuckDB buffer (up to its `--duck-mem` cap), the open search tables, the
Map and Knowledge map, the page caches. Most of its memory goes to that warm state, mostly the Map (measured on a copy
of a full store before #415: ~0.7 GB after searches, sessions and status, then ~8.9 GB once the Map was built, most of
it every vector and every text). One machine's own searches do not need any of it.

Semantic search and the Map read every vector. Since #415 a table with 1 GB of vectors or more (325,000 chunks) is not
held in memory: on first use the server writes its vectors to a `.f32` file beside the table and maps it, and the system
drops those pages when it needs the memory. A search that finds pages missing, after a start or when
something else needed the memory, reads the file in order (4 GB: a second and a half). The file is as big as the vectors,
it is only written when twice that is free on the disk, and it goes away with its index generation.
`RELIC5_VEC_FILE_MIN` (bytes, default 1000000000) moves the line; a very large number keeps all of them in memory. `ps`
counts the mapped pages in RSS: on a Mac, `footprint <pid>` shows what the server really holds.

| you want | you need |
|---|---|
| the web pages, the Map, other machines searching this one, claude.ai's connector, saved searches, tags, found notes, artifacts | `relic5 serve` |
| semantic search (`semantic: true`: the vector matrices are the hub's warm memory) | `relic5 serve` (embedded answers by keyword and says so) |
| `search`, `show`, `recap`, `conversation`, `handoff`, `readings`, `tail`, `pending`, `status`, `searched`, `trace`, `chain`, `at`, `arc`, `skills` on this machine, and `relic5 mcp`'s read tools | nothing: a store on disk is enough |

How the client picks:

- `RELIC5_LOCAL=1` or `--local`: always embedded, reading the store at `--root` / `RELIC5_ROOT` / storage.json's root / `~/relic5`.
- **The default: a store is here, so it is read.** No `relic5 serve`, no hub. `status` is the one exception: it asks
  the hub first (a local status reads the readings, the git log and the query log in full: tens of seconds cold) and
  says `"reads": "local"` for the rest.
- **`~/.config/relic5/hub-url` names a hub on another machine: the hub is asked** (#386), because a store here is
  then a copy at best (a former hub keeps its old store). "Another machine": not loopback, not this machine's name
  (`RELIC5_MACHINE`, `~/.config/relic5/machine`), not its hostname. The same goes for a hub on this machine when
  `~/.config/relic5/hub-ssh` names another account (#500): the store in there is the hub's, not the one here. The store answers when the hub's port accepts no
  connection in 3 s (`RELIC5_HUB_CONNECT_S`), or when the hub refuses that one request (401/403); `--local` still
  reads the store.
- **Every read the store answers says so on stderr**: the store's path, its newest row and how old that is, and why
  the store answered. After a 401/403 a second line names the token line to add. stdout is unchanged.
- `--hub`, `RELIC5_HUB=1`, or an explicit `RELIC5_URL`: the hub. No store here: the hub too. If it cannot be reached
  (refused, no route, connect timeout, or no token file) **and** a store exists at the root, the same command is
  answered embedded. A hub that answers with an error is never re-asked locally.
- `relic5 mcp` keeps the hub first: semantic search and the trace records (`relic_found`, tags) are the hub's. When the
  store answers instead, the reply itself says so: its `note` begins with that same line (#484), because an agent never
  sees stderr. The hub's address is read for every call, so after a move no session needs to be reconnected.
- The local store is only as fresh as this machine's last `relic5 index`; the hub has every machine's pushes as they
  land. `--hub` when you need the newest.
- **No hub is set** (no `RELIC5_URL`, no `hub-url` file, #466): a store here answers, also for `status`, `context` and
  `--hub`, and stderr says `no hub is set`. No store either: exit 1, with the file to write and an example line.
  `relic5 context` stays at exit 0 with one line, as for a hub that is down.
- Neither: the hub's error, followed by the commands that fix it (`relic5 serve --root …`, `export RELIC5_LOCAL=1`,
  `export RELIC5_URL=…`).
- `relic5 status` starts with `"mode": {"used": "hub" | "local", "why": …, "url" | "root": …, "engine": "rs" | "py"}`.

Embedded answers come from the same code as the hub's (`mcp.call_tool` and `src/relic5/routes.py`), so the output,
the error text and the exit codes match; tests/test_local.py compares them route by route, and test_rust_cli.py
compares the Rust and Python clients in embedded mode. Differences, on purpose:

- **Nothing is written.** No query log, no trace records, so results carry no `trace` and `relic_found`, `relic_tag`,
  `relic_saved add/remove`, `relic_artifact_put` and `relic_hub_memory set` answer "needs the hub". `you` is `local`.
- **Safe beside a writer.** DuckDB is an in-memory connection reading parquet (no database file, no lock); the index
  publishes a new Lance generation and renames `current.json` last. It keeps the newest 3 generations, and of older ones
  the published tables, so a reader holds one whole generation. `relic5 index`, `import` and the cycle write as before.
- **Opened per call, let go after.** The Rust client runs `relic5-core local-call <path> <params>` once per command.
  `relic5 mcp` opens the store on a call and closes it after `RELIC5_LOCAL_IDLE` seconds idle (default 60). Settings:
  `RELIC5_LOCAL_MEM` (DuckDB cap per reader, default 1GB), `RELIC5_LOCAL_THREADS` (4), `RELIC5_LOCAL_STICKY` (60:
  after the hub was unreachable, `relic5 mcp` answers embedded this long before trying it again).
- **Two engines: Python, and Rust for `search`, picked at install.** One command, `relic5`, either way.
  `just cli --engine py` answers every embedded read through the Python core. `just cli` (engine rs, the default;
  `cargo install --path cli --profile native --features native`) is the same CLI with `cli/src/native.rs`: `search` read in-process with lancedb 0.40.0 / lance 13.0.0, the versions the
  core's Python packages run, so the BM25 scores are the same and no Python is needed. Anything the port does not
  carry (a cursor, `--repo` and the other session filters, semantic, discord, a vault hit, an FTS error, a window it
  cannot read) goes to the core, so the answer is still the core's. `relic5 engine py` (or `RELIC5_LOCAL_ENGINE=py` for one command) sends
  search to the core too. test_rust_cli.py checks both engines print the same bytes over 18 queries (phrase, Thai, layers, windows,
  filters, errors).
- **Slow cold `status`.** `status` reads the readings, the git log and the query log in full. On a large store that
  takes tens of seconds in a fresh process (the hub keeps the answer cached).

## Hub address and tokens (#322, #323, #324, #326)

One rule set, `src/relic5/client.py`, mirrored in `cli/src/hub.rs`.

| | |
|---|---|
| **Which hub** | `RELIC5_URL`, else the first line of `~/.config/relic5/hub-url` (`RELIC5_HUB_URL_FILE`). **No other hub is built in** (#466): with neither, a store here answers or the command stops and says what to write. Until 2026-12-25 it was m5's address, whose old store answered without a word about its age. The main hub is **m6** since 2026-12-25: `https://m6.follow-rankine.ts.net:8796`, HTTPS through `tailscale serve`, a token on every request (it runs with `RELIC5_DOORS=token`); `just hub-switch nat@m6.follow-rankine.ts.net apply` writes `hub-url` and `hub-ssh`. Before that: white until 2026-11-13 (its old port answers 403 "switched to m5", and the client prints the `export RELIC5_URL=…` that fixes it), then m5, and from 2026-12-18 ARRA's Mac mini, which notes of that week call m6 |
| **Which token** | `~/.config/relic5/token` holds `<origin> <token>` lines and/or one bare token. A bare token goes to the default hub only (the one in `hub-url`; no file: to nobody); any other hub gets only its own line. No line: the request goes out with **no** `Authorization`, which the tokenless doors (loopback, the owner's tailnet) accept. A 401 prints the line to add |
| **An answer that is not relic5's** | a proxy, a captive portal, the moved hub's stub (not a JSON `error`/`detail` body): read the local store when one is here (`mode.why`: `hub answered 403 (not relic5): read the local store`), else the hint. `status` asked first by default and refused with 401/403 reads the store too. A real hub error (400, 404, a JSON 401) is never re-asked locally |

`bin/relic5-mcp-headers` follows the same file: the bare token, or the line for `RELIC5_MCP_ORIGIN`, or no header.

The shell scripts and the justfile ask the hub through **`bin/relic5-hub-get`** (#465): curl with this machine's token, by
the rule above. The header goes in on stdin, since every account of a machine can read a command line in `ps`.
`relic5-rule-check`, `relic5-offsite`, `relic5-mirror`, `relic5-backup`, `relic5-month-recap`, `relic5-hub-to`, `just status`
and `just web-dev` use it; copy it along when you copy one of them out of `bin/`. By hand: `bin/relic5-hub-get -fsS /api/status`. The menu
bar app (Swift, `tray/`), `relic5 eval` and `relic5 tui` keep the same rule.

### Signing in from a browser

- Opening the hub in a browser without a door shows a **sign-in page** (not a JSON error). Scripts, `/api/*` and `/mcp`
  still get the JSON 401.
- **Token box**: paste one of the hub's tokens (`relic5 token new <name>` on the hub). The browser keeps it as an
  HttpOnly, SameSite=Strict cookie for 90 days (Secure on the https address).
  The form must come from that page: with no `Origin`, with `null` or with another site's it is refused (403). A browser
  then gets the page again with the reason, a script the JSON error.
- **One click** (#475): the relic5 app on a Mac ("Sign in with this Mac") and `relic5 open` open a link that signs the
  browser in, `https://<hub>/login#c=<code>&next=<path>`. The code works once and for two minutes, and the hub keeps it in
  memory only. It is no token: it opens nothing but this page's form. But whoever opens the link first is signed in with
  this machine's token, so do not send it to anybody.
  - Who can make one: a program that sends one of the hub's tokens (`POST /api/signin` with `Authorization: Bearer …` and
    `X-Relic5-Request: 1`). Who is let in without sending one (a cookie, a passkey, a tokenless door) gets `"code": null`.
  - The browser then has the same cookie as with that token pasted, so revoking the token signs it out. A browser that is
    let in already keeps what it has.
  - `relic5 open` never puts the link on a command line, which `ps` shows to every account of the machine. The browser gets
    it in a file, `~/.local/state/relic5/open.html` (0600 in a 0700 folder). For a hub at `http://127.0.0.1` it takes the
    https name that `tailscale serve` gives that hub, because passkeys work only there.
- `GET /login?t=<token>` stays for old bookmarks. Do not hand it out: a token in an address stays in the browser's history
  and goes along with every copy of that address. Anybody can write such a link, so a browser that is let in as somebody else
  keeps that, and from another site only the sign-in page opens (browsers say where a click came from to https and localhost
  only, not to a plain `http://` name).
- **Passkey**: once signed in, open Settings, Passkeys, "Add a passkey on this device" (Touch ID, a phone). From then on
  the sign-in page's "Sign in with passkey" button does it. Passkeys work only on the hub's https:// tailnet address
  (`tailscale serve`), never on `http://` or an IP.
- A passkey sign-in gives a 90-day session; the hub keeps only its sha256. Revoking a passkey signs its browsers out
  at once.
- On the hub: `relic5 passkey list` and `relic5 passkey revoke <name>`. The store is `~/.config/relic5/passkeys.json`
  (0600, beside `tokens.json`; `RELIC5_PASSKEYS_JSON` moves it).

## Text output and days (#325)

- Text output shows Bangkok time (`+07`, the fleet's clock) everywhere: `search`, `recap`, `conversation` now as `show`,
  `tail` and `at` already did. `--json` keeps the UTC `ts` (and `ts_th` where a row has it).
- A bare `YYYY-MM-DD` in `--since` / `--until` (and MCP `since` / `until`) is a Bangkok day: 00:00 +07 through
  23:59:59.999 +07. An ISO time with `Z` or an offset is read as written; `Nd` / `Nh` / `Nm` count back from now.

## Search options (#316, #317, #319)

`relic5 search <words>` takes `--with --limit --role --since --until --repo --session --horizon --cursor --sort --cwd
--branch --home --title --tier --recency` (the relic_search arguments) plus `--semantic --json --local --hub --root`. Any other `--word` is
refused (exit 2); a literal `--word` is searched after a bare `--`. With more hits than `--limit`, the text view ends
with the next page as a command: `N hits (more: relic5 search … --cursor …)`. Each hit's `text_snippet` is cut about 40 characters before the earliest query term and 80 after it, and
`snippet_marks` lists `[start, end)` offsets of every term inside it: the Search page draws them, `relic5 search` bolds
them on a terminal and prints plain text when piped. `--recency W` (0-10, default 0 = off) multiplies each BM25 score by
`1 + W * 0.5^(age / 30 days)` inside a layer; measured on `tests/eval/recency.py` it helps "what was I just working on"
and leaves known-item search where it was, so it stays opt-in (#354). It re-ranks the best 600 hits whatever the page, so paging stays stable (and, as with `--sort newest`, ends at 600); a substring match
(no index) cannot be re-ranked and answers `recency_applied: false`. Offsets count code points; Latin terms mark whole
words only, Thai matches inside text, and the snippet is anchored on the window holding the most (then longest) terms.
A channel message (Discord, …) is shown as `name: words` in names, asks, snippets and handoffs, without the tag of ids it is
stored in (`src/relic5/channel.py`); a search for one of the ids still finds it, and its snippet then shows the tag.
The Rust `relic5` takes `--recency` and bolds the marks the same way; its `--local` search (native.rs) still cuts a plain 240-character snippet with no marks.
A command called without what it needs
(`relic5 show`, `relic5 recap`, an empty `search`) prints its usage line, exit 2.

`--with tools` and `--with all` leave out relic's own MCP calls (`relic_search`, `relic_found`, ...), so a search does not
find earlier searches (#357). `--with self` searches them. An index built before this is rebuilt for the tools layer once,
by the next `relic5 index`. A `relic5 search` typed in a shell is an ordinary command and stays in `tools`.

**By meaning: `relic5 search "how do we keep a session at home" --semantic`** (#541). The embedder that runs on this Mac already
(ANEEmbedBar, `ane-embed`) makes the query's vector and the hub searches with it. relic5 loads no model for it, and it asks only an
embedder whose `/health` names the vector space of the stored vectors. When none answers you get hits by words, and the last line
says why. Search this way for what something was about; for an id, a file name or an error leave it out. Every Mac needs its own
embedder: one that is not at port 11435 or 11445 is named by `ane_url` under `[embed]` in `~/.config/relic5/config.toml`.

## Start every session where the last one left off (#352)

A new Claude Code or Codex session knows nothing of the work before it. `relic5 context` prints, for the repo you are
in, where the last sessions left off: at most 5 top-level sessions from the last 14 days, newest first, each with its
age, machine, title, `relic5://session/<sid>` link, the human's last ask and the start of the agent's last reply, all
clipped. The block stays under 2 KB (pointers, not transcripts); a repo with no sessions prints nothing.

```
relic5: where the last sessions in this project left off (2 of 7, the last 14 days, newest first):

- 3h ago · m5 · "Build relic5 context" · relic5://session/0a1b2c3d-0000-4000-8000-000000000001
  asked: "open the PR against alpha"
  reply: "The PR is open: relic5 context, the hook script and the docs …"
- 1d ago · mba codex · "Vector reads fit a small hub" · relic5://session/0a1b2c3d-0000-4000-8000-000000000002
  asked: "why does the hub run out of memory on a small box?"

Read one: relic5 recap <id> (relic_recap tool); paste-ready: relic5 handoff <id>.
```

`relic5 conversation <id> [--max-chars N] [--max-message-chars N] [--no-fold]` caps a page (relic_conversation: max_chars 30000 and max_message_chars 4000 by default, tool calls one line each; relic_handoff is the paste-ready block over MCP). Every page ends `next: --offset N` or `End of transcript.`; `--max-chars N` (N above 0) is one page; 0 is no limit. Offsets count turns of the filtered list, not the message seq of `relic5 show`.

- **Which repo:** `--repo PATH` (also `--project`), else the git repo of the current folder. A folder on this machine (`.`, a
  subfolder, a worktree) is sent as the git repo it is in; `github.com/<org>/<repo>` is sent as typed. A linked
  worktree counts as its main checkout (git's common dir), and the hub also folds `<repo>/wt/<slug>` and
  `<repo>/.claude/worktrees/<slug>` into the repo, so a session in any worktree shows up (only a worktree folder
  inside the repo: a ghq root under a folder named `wt` stays whole). A path under `github.com/<org>/<repo>` matches that repo on every
  machine (`/opt/Code/...` on m5, `~/Code/...` on the MBA); a machine whose meta has no `cwd` yet is matched by its
  Claude project folder (`-opt-Code-github-com-<org>-<repo>`, `...-wt-<slug>`).
- **The hub first:** context asks the hub even when this machine has a store (unlike search and the other reads),
  since this machine's copy may be days behind the other machines' sessions. The store answers when the hub cannot
  be reached or refuses this machine's token; `--local` reads only the store.
- **Never in the way:** a hub that is down, slow (`RELIC5_CONTEXT_TIMEOUT`, default 5 s) or refusing, with no store
  here, prints one line on stderr and nothing on stdout, exit 0. Only a bad `--days` / `--limit` exits 2. `--days 0` is all time; `--json`
  gives the same sessions as data.
- **Same thing elsewhere:** `GET /api/context?project=<path>&days=14&limit=5` on the hub, and the MCP tool
  `relic_context {project, days, limit}`, whose `project` may also be `github.com/<org>/<repo>`.

### The SessionStart hook

`bin/relic5-session-start` runs `relic5 context` in the session's project folder (`$CLAUDE_PROJECT_DIR`) and prints
what it printed. It is quiet and exits 0 when relic5 is not installed, the hub is unreachable, the run is cut (the
timeout plus 3 s, by `timeout(1)` or, on a stock Mac, a perl watchdog that ends the whole process group), or the
project has no sessions. Add it to `~/.claude/settings.json` (merge with the hooks you already have):

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|clear",
        "hooks": [
          {"type": "command", "command": "/opt/Code/github.com/Soul-Brews-Studio/relic5/bin/relic5-session-start", "timeout": 30}
        ]
      }
    ]
  }
}
```

Use your own checkout's path (`ghq root` differs per machine), or let relic5 write it (the hook script ships inside the installed package, so no checkout is needed): `relic5 context install-hook` prints this JSON, and `relic5 context install-hook --settings ~/.claude/settings.json` merges it into that file (other hooks kept, a second run adds nothing (an entry under a matcher that is not startup and clear does not count), a file that is not JSON or has the wrong shape is left alone; an older entry with a timeout under 30 is raised to 30; a symlinked settings file is followed and its mode kept; the Rust client hands this command to `relic5-core`). `startup|clear` gives a fresh session the block;
`resume` and `compact` already carry their history. Settings for the script: `RELIC5_CONTEXT_TIMEOUT` (seconds for
the hub, default 5), `RELIC5_CONTEXT_ARGS` (e.g. `--days 7 --limit 3`), `RELIC5_BIN` (the relic5 to run). Try it by
hand: `CLAUDE_PROJECT_DIR=$PWD bin/relic5-session-start`.

**With relite on the same machine.** `relite hook --last` (Soul-Brews-Studio/relite) already runs on `startup|clear`
on some machines: it reads the previous session in this folder straight from its JSONL, word for word, with no hub.
The two do different jobs. relite gives one local session's last turns and works offline; `relic5 context` gives
short pointers to sessions from every machine and needs the hub. Where relite's hook is installed, prefer calling the
MCP tool `relic_context` when you need other machines' sessions, rather than adding a second `startup|clear` hook. If
you do run both, the relic5 block starts with `relic5:` so the two lists are not mixed up.

## What needs you: `relic5 doctor`

The Home page's "N things need you" list, in a terminal: one `GET /api/status`, the same checks as the page plus
the hub's own warnings, each with the command that fixes it and where that command runs. It also says what the page does not
know: a machine that sends only text, or whose `relic-extract` has a stream off (`relic5 streams-off` when that is on purpose),
and, for this machine, the homes its history came from that are not directly below `~` (`GET /api/homes`; docs/MACHINES.md).

```sh
relic5 doctor          # the list; exit 1 when something needs you
relic5 doctor --fix    # run this machine's own fixes, then ask the hub again
relic5 doctor --json
```

`--fix` runs only what this machine may run: its own `relic5 import` (push, index, embed; also the fix for a stale
index on a machine that pushes), an index on the hub over `hub-ssh` otherwise, `relic5 embed`, and
`bin/relic5-backup` then `bin/relic5-restore-test` (from a relic5 checkout: `RELIC5_REPO` or ghq). Another
machine's import (mba, white), a month recap (it starts an AI run) and version updates are printed, never run:
the agent on that machine runs them.

## Same as before, on purpose

- **Settings:** `RELIC5_URL` (default: `~/.config/relic5/hub-url`; no other), `RELIC5_TOKEN_FILE` (default
  `~/.config/relic5/token`), and for `import` `~/.config/relic5/machine` or `RELIC5_MACHINE`, and the sessions that stay
  at home, `~/.config/relic5/skip-sessions` (docs/IMPORT.md). See "Hub address and tokens" below.
- **Flags:** parsed the way `cli.py`'s `_opt` does (first occurrence, value after it; `--json` anywhere).
- **Requests:** the same routes and the same query strings, in the same order (`urlencode`, `+` for a space).
- **Output:** `--json` is `json.dumps(indent=1, ensure_ascii=False)` byte for byte (serde_json with `preserve_order`
  and `arbitrary_precision`, so numbers print as the hub wrote them). Text output slices, pads and splits by code
  point and by Python's whitespace rules (`cli/src/py.rs`).
- **Exit codes:** 0 ok · 1 error · 2 usage, or a 400/404 from the hub · 130 cancelled. A closed pipe
  (`relic5 search … | head`) ends quietly.
- **Version:** `relic5 --version` prints pyproject's version as CalVer, the same string as the Python CLI.

`tests/test_rust_cli.py` runs both CLIs against one test hub and compares stdout, stderr and exit code for each
command (19 cases; skipped when the binary is not built). Against the live hub on 2026-10-26 every command matched
except `recap`. That was the hub giving a different order on each call for tools and files with equal counts, also
between two Python calls; `recap.py` now breaks ties by name.

## Install

```sh
just cli         # a client: uv tool install (relic5-core), then the Rust binary at ~/.local/bin/relic5, engine rs
                 #   (~200 MB; relic5 --version ends "(engine rs)"). An Apple-silicon Mac downloads it, see below
just cli --build       # never download it (first build ~25 min)
just cli --engine py   # the same with the small binary (~2.6 MB): every no-hub read through relic5-core
just cli-bin     # the hub (white): the Rust binary only; its core is the hub venv's relic5-core
just cli-test    # cargo test, then the Rust-vs-Python comparison
```

### Choosing (#311)

| | at install | at run time |
|---|---|---|
| **engine** for a no-hub `search` | `just cli` (rs, default) · `just cli --engine py` | `relic5 engine` shows it; `relic5 engine py` / `rs` / `default` switches it (kept in `~/.config/relic5/engine`, no rebuild: the rs build holds both). `RELIC5_LOCAL_ENGINE=py` for one command. A py build refuses `rs` and prints the install command |
| **store or hub** | nothing | default: this machine's store when one is here. `--hub` / `RELIC5_HUB=1` / an explicit `RELIC5_URL`: the hub. `--local` / `RELIC5_LOCAL=1`: always the store. `--root DIR`: another store |

Which to pick:

- **A machine with a store, searching often**: `just cli` (rs) and the defaults. 0.3–0.4 s a search, no serve.
- **Always online to a hub, and no Apple-silicon Mac or no time for a 25 min build**: `just cli --engine py`. Through the
  hub it is the same speed; only a no-hub search is slower (~1 s, Python's start).
- **Need what another machine pushed a minute ago**: `--hub` (the store is as fresh as this machine's last index).

### The binary of a release (#425)

At a release, `just cli` on an Apple-silicon Mac takes the release's own `relic5_<version>_macos-arm64.tar.gz` and runs no
rustc. It takes it only when all of this holds, and otherwise says why and builds:

- `cli/` in this checkout is the one of the release tag. After a later change to it the release's binary is too old.
- The file's sha256 is the one in the release's `SHA256SUMS`. That finds a broken download. It is no signature: both files
  come from the same release.
- `relic5 --version` of the unpacked binary names this version and the rs engine.

A release has no such file for its first half hour. `.github/workflows/release.yml` makes the release, and then somebody runs
this on an Apple-silicon Mac with `cargo` and `uv`, in a checkout whose `gh` may write to the repo:

```sh
bin/relic5-release-cli v26.12.24-alpha.1112             # build the tag, try it, attach the file and SHA256SUMS
bin/relic5-release-cli v26.12.24-alpha.1112 --dry-run   # the same, and attach nothing
```

It builds for the M1 and macOS 11, so that the file runs on every Apple-silicon Mac whatever machine built it. It attaches
nothing when the binary names the machine it was built on, or when the tag's own comparison of the two engines
(`tests/test_rust_cli.py`) fails: CI builds no Rust, so this is where that test runs. It never replaces or deletes a file of
a release. It builds in `~/.cache/relic5-release-cli` (several GB, deleted at the end); `RELIC5_RELEASE_DIR=/Volumes/Big` puts
that folder on another disk.

### How it is put in place

`just cli` and `just cli-bin` get the new binary first and put it in place in one step at the end
(`bin/relic5-install-cli`, #408): until then the old `relic5` is there, so MCP servers and hooks can start it, and it stays
when a step fails. The replaced file is kept as `relic5.bak-<version>`. `uv tool install` writes a Python `relic5` into
`~/.local/bin` as well; the Rust one goes over it. After a plain `uv tool upgrade relic5` the Python one is back,
which still works (it is the full CLI); run `just cli` again. `just cli-bin` leaves the Python part as it is, and MCP servers
and hooks run in that one: when it is another version, the installer says so and names the command for both. On white the hub's own venv (`~/relic5/app/.venv/bin/
relic5`, used by `relic5 index --wait` over ssh and inside Docker) is untouched; white builds its own Linux binary.
