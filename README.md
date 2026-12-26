# relic5

One hub for every machine's extracted history: push, month store, MCP. Semantic and hybrid search run over the
`vec_*` tables once vectors are built. See
[BRIEF.md](BRIEF.md) for the why. The main hub is **m5** (M5 Max) since 2026-12-26, in a macOS account of its own, `relic5`:
`https://m5.follow-rankine.ts.net:8796`. Everybody signs in there with a token or a passkey, machines of the owner's own
tailnet too (`RELIC5_DOORS=token`, [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md#who-gets-in-without-a-token)).
It ran on white until 2026-11-13, then on m5, from 2026-12-18 on ARRA's Mac mini (`mac-mini--arra.tail29c2c7.ts.net`), and from
2026-12-25 on Nat's Mac mini M6 (`m6.follow-rankine.ts.net`). **In notes from before 2026-12-25 "m6" is ARRA's Mac**; its
sessions are the machine `arram6`. A machine finds the hub in `~/.config/relic5/hub-url` (reads) and `~/.config/relic5/hub-ssh`
(push, index): `just hub-switch relic5@m5.follow-rankine.ts.net apply` writes both, on m5 itself too. No hub is built in (#466): with no
hub-url file a store on the machine answers, or the command stops and says what to write.

```
 m5 / m6 / black / …                                  relic5@m5 (m5.follow-rankine.ts.net, tailscale)
 relic-scan ─► relic-extract ─► bin/relic5-push ─ssh─►  ~/relic5/parts/<machine>/{text,thinking,tools,vault,meta}
                                                        relic5 index ─► ~/relic5/index/YYYY-MM/manifest.json
 any machine ◄──── MCP POST /mcp · GET /api/* (token) ── relic5 serve :8795
```

Not on the owner's tailnet? Start at [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md); the hub's input is in
[docs/PARTS.md](docs/PARTS.md).

## Pieces

| file | what | came from |
|---|---|---|
| `bin/relic5-push` | rsync `~/.relic-extract/{text,thinking,tools,vault}` and relic-scan's `meta/sessions.parquet` to `parts/<machine>/` | agent-relic-v3 `hub/push.sh` @6a6d9d8 |
| `bin/relic5-fetch` | the other direction, run on the hub: one machine's `parts/<machine>/` from another relic5 store, for a machine that cannot log in to this hub (docs/MACHINES.md) | `src/relic5/fetch.py` |
| `src/relic5/parts.py` | one partition per Bangkok month (relic3's week made a month), per-month manifest, sealed vs open | agent-relic-v3 `hub/indexer.sh` idea |
| `src/relic5/query.py` | search / show / sessions / session over the parts, folded by `msgkey` across machines | result shapes from agent-relic-v3 `src/search/query.ts` @9f0bdb5 |
| `src/relic5/mcp.py` | the MCP tools (33 today; the first five carry the v3 names and input schemas), JSON-RPC | agent-relic-v3 `src/mcp/tools.ts`, `server.ts` @9f0bdb5 |
| `src/relic5/api.py` | `POST /mcp`, `GET /api/*`, `/health`; a bearer token on every request | agent-relic-v4 `api.py`, PR #5 @febfdb7 and PR #6 @b399119 |
| `src/relic5/gitlog.py` | git commits of every ghq repo as the `git` search layer (`relic_search with: "git"`): the record from 2025-03-25, the first Claude commit, back to before the oldest surviving transcript (2025-09-19). Our identities in the hub's `git-own` file; open-source clones keep only our commits. This month's commits have a file and a table of their own, so new ones do not build the older ones again (#456). A machine without git or ghq sends none, and the hub needs neither | new |
| `src/relic5/config.py` | the config files that load into sessions as the `config` layer (`relic_search with: "config"`, issue #269): every CLAUDE.md / AGENTS.md of the ghq tree (its root, hosts and orgs too, in no repo) and of `~/.claude*`, every SKILL.md of `~/.claude*/skills` and installed plugins, one row per `## ` section, ts = the rule's own date. Memory says where a rule is remembered, config where it is enforced. An edited section stays as history (`current = false`). Only those three names are read; a file holding anything key-shaped is refused whole, by `relic5-push` before it leaves the machine and again at index (`config.key_shaped`, `relic_status` counts the refused) | new |
| `src/relic5/rules.py` | `relic_rule {phrase, forbids}` (issue #269): one rule's chain from what the hub holds. The memory notes about it (key word in title or first paragraph), oldest first, as candidates until #270 binds them. The config sections that carry it, dated by heading or seen since. Whether each restatement was reachable then and now, over the config files that load at its cwd, walked up the real parent chain. With `forbids`, every memory note, config section of the fleet's own repos and git commit that names a retired thing as a place in use after that term's own retirement date, each with its reason, and acknowledged when the note marks itself superseded. The search chains that dug for it. Read-only. Live: `bin/relic5-rule-check` | new |
| `src/relic5/ruleevents.py` | `relic_rule_event` and `relic_rule {rule}` (issue #270): a rule's own chain in `logs/rules.jsonl`, append-only. Each event carries the wording, what changed and why, the event it supersedes, the notes it binds (a candidate becomes re-issued) and a why link (given, else the bound note's originSessionId when that session's thinking is on the hub, else reported unexplained). `judge` names the rule's state over a window from four inputs (re-issued, dug for, contradicted, and relevance: is the subject still in the work): contradicted, unreachable (propose promotion, with the target file), not-landing (loaded and still re-argued), active, working, dormant (propose history). Proposals and the said/done gaps are text for a person; nothing is edited. Live check: `RULE=<id> bin/relic5-rule-check` | new |
| `src/relic5/discord.py` | our Discord servers (neo's maw atlas backups on m5, the servers its manifest marks verified; text and file names only, via `bin/relic5-discord-export` in `relic5-push`) as the `discord` layer: `relic_search with: "discord"` alone, never mixed with talk nor part of `all`. **Never through the public MCP** (Nat, 2026-10-26): the public host and OAuth connectors get no `discord` in the tool list and a usage error if they ask | new |
| `tray/` | Ammi, the Mac menu bar app ([docs/TRAY.md](docs/TRAY.md)): how the hub is, a search from anywhere with ⌥⌘K, an import or a sync with one click | new; the popup's idea from ane-oracle's Chippy |
| `deploy/systemd/relic5-serve.service` | the serve unit on white | agent-relic-v3 `hub/systemd/relic3-serve.service` |

Changed on purpose from the ports:
- Who needs no token (`doors.py`, Nat 2026-10-23): loopback, and Nat's own follow-rankine nodes. The second is
  checked with `tailscale whois` on the socket address (never X-Forwarded-For), and the Host must name the hub.
  A node shared in from another tailnet, or anything else, needs a token: one per machine, also used by scripts.
  `relic_status` says which door a request used (`you`). Honestly: **no password inside follow-rankine; anyone who
  joins that tailnet can read everything.** No proxy may sit in front of the hub, because it would make every
  client look local.
- Ids are the `msgkey`, the same on every machine, with `:<chunk>` for later chunks. Links are
  `relic5://<YYYY-MM>/<msgkey>`.
- The same message pushed by two machines is one hit. Its `machines` field lists every machine that sent it, and the
  first by name supplies the row.
- `relic_show` answers a `relic3://` id or a v3 uid with "a relic3 id: search relic5 again", never with "not found".

## Use

On a Linux hub with systemd (the way white ran it):

```sh
git clone -b main https://github.com/Soul-Brews-Studio/relic5 ~/relic5/app && cd ~/relic5/app && uv sync --no-dev
.venv/bin/relic5 token add m5            # prints the token once; ~/.config/relic5/tokens is 0600
cp deploy/systemd/relic5-serve.service ~/.config/systemd/user/ && systemctl --user enable --now relic5-serve
```

On a machine that pushes and reads:

```sh
# on the owner's tailnet no token is needed; elsewhere, one line `<hub url> <token>` (`relic5 token add <name>` on the hub)
(umask 077; echo "https://relic5.example <token>" >> ~/.config/relic5/token)
bin/relic5-push                          # waits out relic-extract's lock (exit 75 while it runs)
h=$(head -1 ~/.config/relic5/hub-ssh)  # `local` on the hub itself
if [ "$h" = local ]; then ~/relic5/app/.venv/bin/relic5 index; else ssh "$h" '~/relic5/app/.venv/bin/relic5 index'; fi
uv run relic5 search ภาษาไทย --limit 5   # RELIC5_URL, else ~/.config/relic5/hub-url (no other hub is built in)
```

### Install the CLI, and pick how it reads

Needs `git`, `just`, `uv`, and Rust (`cargo`) where it has to build. From a checkout:

```sh
just cli                 # relic5 + relic5-core; engine rs (default), ~200 MB: an Apple-silicon Mac downloads it from the
                         #   release, any other machine builds it (~25 min the first time)
just cli --engine py     # the small binary (~2.6 MB): a no-hub search goes through Python
relic5 --version         # "... (engine rs)" on the rs build
relic5 open              # the page in the browser, signed in with this machine's token; relic5 open <words> searches
git pull && just cli     # update
```

Two choices, both changeable later:

| choice | when | how |
|---|---|---|
| **engine** (how a no-hub `search` runs) | at install; switch any time | `rs`: Rust, ~0.3 s, no Python needed. `py`: the Python core, ~1 s. `relic5 engine` shows it, `relic5 engine py\|rs\|default` switches it (rs needs the rs build) |
| **store or hub** (where reads come from) | per command | a store on this machine (`~/relic5`, or `--root DIR`) is read by default, no `relic5 serve`, and stderr says so with the store's newest row. If `~/.config/relic5/hub-url` names a hub on another machine, that hub is asked instead. `--hub` asks the hub (every machine's newest pushes), `--local` never does. `export RELIC5_HUB=1` / `RELIC5_LOCAL=1` makes either the default |

No store on the machine: every read goes to the hub that `RELIC5_URL` or `~/.config/relic5/hub-url` names (token in `~/.config/relic5/token`). `relic5 status` says which
was used (`mode`). The details: [docs/CLI.md](docs/CLI.md#install).

MCP is the easy way: an agent calls `relic_search`, `relic_show`, `relic_sessions`, `relic_session`, `relic_trace`,
`relic_saved`, `relic_asked`, `relic_tag`, `relic_tags`, `relic_found` and `relic_status` directly. Register it once per machine. `bin/relic5-mcp-headers` reads the 0600 token file, so the token
never sits in `~/.claude.json`:

```sh
claude mcp add-json -s user relic5 '{"type":"http","url":"https://m5.follow-rankine.ts.net:8796/mcp",
  "headersHelper":"'"$PWD"'/bin/relic5-mcp-headers"}'
claude mcp get relic5        # Status: ✔ Connected (m5, 2026-10-23)
```

### Trace chains and saved searches

Every tool call is a record in the hub's query log (`logs/queries.jsonl`, 0600, never in git). A search's record keeps
its first 10 hits as links. Each `relic_search`, `relic_show`, `relic_session` and `relic_sessions` result carries
`trace: {id, root, parent}`. Pass `parent: <trace.id>` with the next call (opening a hit, or a narrower search) and
the hub links the two calls into one **chain**:

```text
search "rustfs backup"      #a1  ── relic_show hit 3   parent=#a1
                                 └─ search "rustfs backup white"  parent=#a1 ── relic_show hit 1
                                 └─ saved-search run (hourly): 12 hits, 2 new
```

- `relic_trace {"id": "<trace.id>"}` returns the whole chain, oldest first, each step with its depth, args and top hits.
  With no id it lists the newest chains.
- `relic_saved {"action": "add", "from": "<trace.id>", "every": 60}` keeps that search as a job. The hub re-runs it,
  puts each run in the chain of the search it came from, and writes a `saved-search` event to the Jobs log saying how
  many hits are new.
- `relic_found {"parent": "<trace.id>", "goal", "how", "found", "links"}` closes a chain: what the agent looked
  for, how it searched, and what it found ("nothing" counts). The hub adds the chain's own count of searches and
  opened hits. The MCP server's `initialize` answer carries instructions that ask every agent to pass `parent` and
  to call `relic_found` once at the end.
- `relic_asked {"since": "2026-10-24"}` tells what was looked into in a period (a Bangkok day, an ISO time, or `7d`):
  each distinct search and how often, the ones that found nothing, the found notes, the chains and the tags.
- `relic_tag {"target": "<relic5:// link | session id | trace.id>", "add": ["rustfs"], "note": "…"}` labels what was
  found, like digger's node tags; `relic_tags {"tag": "rustfs"}` lists what carries a tag. Append-only in
  `logs/tags.jsonl`. On the Search page, "Keep this hit" writes a found note and tags for the message being read.
- The Search page passes `parent` for you. The Asked page shows the charts, the full paged log, the chains and the saved
  searches. Over HTTP: `GET /api/trace`, `/api/access`, `/api/asked`, `/api/saved`, and `POST /api/saved`.

Tests: `uv run pytest` (33 tests: push against a fake hub, month manifests, fold, Thai, cursor, MCP, token).

## Measured (milestone 1, m5 to white, 2026-10-23 21:05–21:10 +07)

| step | result |
|---|---|
| push, first run | 10.1 s, rc 0; sent text 186.6 MB, thinking 18.0 MB, tools 304.7 MB, vault 318.8 MB, meta 2.9 MB |
| verify (m5 vs white) | text 15 files 810,444 rows 725,165 keys · thinking 15 / 101,945 / 99,975 · tools 15 / 1,811,069 / 1,621,838 · vault 1 / 252,555: all equal |
| `relic5 index` | 0.9 s, 15 month manifests (2025-09 … 2026-10 sealed, 2026-10 open, undated empty) |
| `/health` without a token or with a bad one | 401 |
| search "ภาษาไทย", limit 20, from m5 | 200, 1.02 s |
| search "watermark embed" | 200, 0.90 s |
| search "relic5" with tools | 200, 1.11 s |
| MCP `tools/call relic_search` | 0.89 s |
| `relic_show` of a link, before/after 1 | 0.18 s |
| `relic_sessions` | 0.08 s, 11,613 main sessions |
| `relic_status` | 0.01 s |

These search timings are milestone 1's substring search (ILIKE over the parquet), measured before the BM25 index
landed the same evening (df4b316). Search now goes through that index (`src/relic5/fts.py`, `src/relic5/search.py`):
LanceDB full-text tables per layer (prose, tools, thinking, memory, config, git, discord), ICU tokens so Thai
splits into words, no stemming, no stop words. Any word may match; a query of two or more words also runs as an exact
phrase, and those hits come first. Hits are ranked by BM25 score, prose before tools and thinking, and folded (a repeat of the
same time, role and text is dropped). With no window given, the search widens 7d, 15d, 1m, 3m, archive until it holds
min(10, limit) hits, and the best older hits follow. With a query vector, search is semantic (cosine) or hybrid
(reciprocal-rank fusion of BM25 and vector), over one window, archive by default, with no widening. The ILIKE path
(every word must occur) is only the fallback: with no index built yet it answers silently; when the FTS query fails
(a parse error or any other engine error), the answer carries `fallback: "substring match (<error>)"`.

`with: "tools"` (and `all`) also searches tool-call inputs, relic5's own lookups among them (MCP `relic_*` calls,
and `relic5 search` / `show` / `session` run through Bash): a `relic_search` or `relic_found` call's query and goal
text, or a `relic5 search …` command line, can come back as a hit. relic-extract writes tool calls only (no `result`
rows in m5's store, 2026-12-21), so earlier search results do not. Default search (prose) holds neither.

## Docs

- `docs/CLI.md`: the `relic5` command line, and "Start every session where the last one left off": `relic5 context`
  and the `SessionStart` hook `bin/relic5-session-start` (#352).
- `docs/MACHINES.md`: add a machine, mark one that comes and goes (`relic5 occasional`), retire one; and what the hub says
  about each (#405).
- `docs/SYNC.md`: `relic5 link` and `relic5 sync`: machines register with the hub, and the hub has them import (#473).
- `docs/RETIRED.md`: the trinity rule (cease as active, keep as record, name what succeeded it) and the ledger of
  everything relic5 retired. Read it before you unload, remove or move anything.
- `docs/APPS.md`: every session-history app, with its verdict (keep, merge, retire).
- `docs/LIMITED-KEYS.md`: an ssh key that can push one machine and open no shell on the hub (`relic5 receive`).
- `docs/SELF-HOSTING.md`: running relic5 on your own machines: what you bring, and every setting whose default names
  the owner's hosts (#286).
- `docs/PARTS.md`: the parquet files the hub reads (layout, columns, a minimal extractor), kept honest by
  `tests/test_parts_contract.py` (#277).
- `docs/RESTORE.md`: the backup, made by hand, and how to restore the hub.

## Next

1. mba (`nat@mba.follow-rankine.ts.net`): its own token, then `parts/mba/`.
2. Run push and index after every extract: a launchd/systemd timer, or relic-extract's offered `[extract] after` hook.
3. Import the old data: relic3 week parquet (`~/.relic3-hub/index`) and jsonl-truth.
4. Embed by watermark. Each machine and stream has a watermark (the newest `ts` embedded): a run embeds only rows after
   it, then moves it. The key cache (blake2b-128 of the chunk, seeded from m5's `~/relic4-scratch/vec/_cache`) catches
   the rare late-arriving old chunk. gb300 first, on demand only (its GPU is shared). After that, semantic `relic_search`.

## Pet Studio

`pet-studio/` makes things for the desk pet and puts them on it: a designer canvas any agent can draw on live
(Claude, Codex, omx), sprites, WebAssembly pet apps and firmware bundles. It runs on the Mac that holds the pets
(`just pet-studio`). Walkthrough with pictures: [pet-studio/docs/neo-pet.md](pet-studio/docs/neo-pet.md).

<img src="pet-studio/docs/images/neo-codex-idle.png" width="140"> <img src="pet-studio/docs/images/neo-idle.gif"> <img src="pet-studio/docs/images/neo-busy.gif"> <img src="pet-studio/docs/images/neo-heart.gif"> <img src="pet-studio/docs/images/neo-sleep.gif">

## License

GNU AGPL v3 or later (`LICENSE`), the same as Relic Scan (relic4-scan). If you run a changed hub as a service for others, share the changes.


## Storage: a disk or S3

The hub's data can live in a folder or in an S3 bucket, with the same code (`src/relic5/store.py`). Parts stay
parquet, the index stays LanceDB, DuckDB reads both from either place.

```sh
RELIC5_ROOT=s3://relic5-live/hub relic5 serve        # or: relic5 serve --root s3://relic5-live/hub
RELIC5_ROOT=s3://relic5-live/hub relic5 index
RELIC5_HUB=s3://relic5-live/hub bin/relic5-push       # a machine pushes into the bucket (aws CLI, push-only key)
```

- **Keys:** the hub reads `RELIC5_S3_KEY` (default `~/.config/relic5/s3-live`: line 1 the key, line 2 the secret),
  endpoint `RELIC5_S3_ENDPOINT` (default black's RustFS, `http://black.follow-rankine.ts.net:9200`). Machines push with
  a key that can put, list and get, never delete (`~/.config/relic5/s3-push`).
- **Logs on S3:** S3 has no append, so each log line is one small object under `<log>.d/`; the hub rolls them into a
  chunk every 10 minutes. Readers see the same lines either way.
- **Indexing:** every hub indexes and embeds by itself what a push brought (`RELIC5_AUTO_INDEX=0` turns it off;
  docs/IMPORT.md, "After the push"). Nothing sees a push land on S3, so an S3 hub looks every 2 minutes, one on a disk every 10 s.
- **Mirror and switch** (Disk page, or `GET/POST /api/storage`): a mirror copies the data to the other kind of home on
  a clock, only what changed, never deleting there. Verify compares the data file by file (logs and the index are
  counted as behind, not failed). After a clean verify, "Switch at next start" moves the hub there when it restarts,
  and the old home becomes the mirror. The choice is kept in `storage.json` (`/config` in the container).
- **Tests:** `RELIC5_TEST_S3=s3://relic5-live/test uv run pytest tests/test_s3.py` runs a whole hub on the bucket.

## Whose .claude: homes

Every message carries the folder it was written in (relic-scan's `src_path`), so the hub can tell `nat`'s
`~/.claude` from `beta`'s, an extra home like `~/.claude1`, or a project's own `.claude`
(`…/exp/.claude-hello/.claude`). The home is the last `.claude*` / `.codex*` folder before `projects*`, `sessions`
or `backups` in that path.

- `relic_homes` / `GET /api/homes`: every home per machine, with relic-scan's `user@host`, sessions, messages, first
  and last. A session that two machines hold counts for both.
- `home=` on `relic_search` and `relic_sessions` (and the Search page's "from" picker): a substring of the home,
  case-blind (`beta/.claude`, `.claude1`, `.claude-hello`). A message copied into several homes (a mirror, an
  export) is found from any of them; a hit shows its home and how many others hold it.
- The search index carries `home`, `homes` and `agent` from the first `relic5 index --force` after this change.
  Parts pushed before relic-scan wrote `src_path` (white's, today) show home unknown.

## Privacy: what leaves a machine, and who can read it

This is the one statement; PRODUCT.md and docs/PARTS.md point here.

- **What leaves a machine.** Only what `bin/relic5-push` sends, and only to the one hub that machine names
  (`~/.config/relic5/hub-ssh`, or `RELIC5_HUB_SSH`; there is no built-in hub). The declared list is
  `src/relic5/pushpaths.py`, and `tests/test_pushpaths.py` fails when a push creates a file outside it. In words:
  the whole of every session transcript as parquet parts (`text`: what you and the assistant wrote; `thinking`:
  the assistant's reasoning; `tools`: tool calls **and their results**, file contents and command output included;
  `vault`: your psi notes), session and month tables, Claude Code memory notes, CLAUDE.md / AGENTS.md / SKILL.md
  files, commit metadata and messages of the repos in `ghq list`, text of verified Discord backups, readings, and
  version and sync stamps. Never sent: `settings.json`, `.env*`, keys, `~/.ssh`, credentials, browser data, any
  database. Anything else under `~/.claude` is not read. A session named in `~/.config/relic5/skip-sessions` stays on the
  machine, with its subagents and its memory notes (docs/IMPORT.md, "Keep a session at home": what that covers, and what not).
  Whole folders stay with `skip-folders` beside it, and with `only-folders` nothing else goes (there, "Whole folders").
  A machine that runs `relic5 link` also tells the hub its name, relic5 version and system, and how its imports go (docs/SYNC.md).
- **Filtering.** Config files are refused whole when anything in them is key-shaped (`config.key_shaped`).
  Transcripts are **not redacted**: before a push, every part's text goes through the same check
  (`src/relic5/secretscan.py`). Default `RELIC5_PUSH_SECRETS=warn` prints how many rows are flagged, by which rule and in
  which part (never the value) and still sends; `refuse` sends nothing and exits 3 while any row is flagged (or the
  check cannot run); `off` skips it. The check needs python with pyarrow and a relic5 checkout beside the script: point
  `RELIC5_PYTHON` at the relic5 venv's python (a checkout's own `.venv` is found by default; installed copies of the script alone report "could not run"). A push also
  appends its job events (machine, state, counts) to the hub's `logs/jobs.jsonl`. Flags in `tools` are often false alarms (hashes, blobs), which is why warn is the default.
  A secret that reached a transcript is on the hub until you remove it there.
- **Where it goes, who can read it.** To the hub's disk (or S3 bucket), then its search index and vectors. On the hub,
  **anyone who can reach it over the owner's tailnet (follow-rankine) reads everything, with no token** (doors.py);
  from any other network a bearer token is needed, one per machine or client (`relic5 token new`). Nothing here is
  encrypted at rest, and the hub's owner and operator read all of it.
- **The public route.** The hub is not public, with one exception: a Cloudflare tunnel host
  (`RELIC5_PUBLIC_URL`, `https://relic5-mcp.buildwithoracle.com`) answers `/mcp`, `/.well-known/oauth-*` and `/oauth/*`
  to the internet. `/mcp` takes a hub token or OAuth 2.1 (claude.ai connectors; a hub token is pasted on the hub's
  approve page). Whoever holds either can search and read transcripts, tool output and notes through all 34 MCP tools
  (search, sessions, files, hub memory, status, and `relic_artifact_put`, which writes). Only the `discord` layer is never served there. The page and the rest of `/api` answer on the tailnet only.
- **Nothing else leaves**: no telemetry, no external requests from the web page, no hosted model reads the parts.
  Chunks go to another machine only if you run an embedding engine there (docs/EMBED-ENGINES.md).

## Reaching the hub from outside: tunnel, tokens, claude.ai

On the tailnet and on the hub itself no token is needed (doors.py). From anywhere else the hub answers at
`https://relic5-mcp.buildwithoracle.com` (a route on white's Cloudflare tunnel `white4` to `http://127.0.0.1:8795`,
`RELIC5_PUBLIC_URL` in `~/relic5/app/.env` on white; as of 2026-11-13 this route still names white, not re-checked
since the hub moved to m5 and then arra, see #357). On that host only `/mcp`, `/.well-known/oauth-*` and
`/oauth/*` answer; the page and the rest of the API stay on the tailnet.

`/mcp` there takes either:

- **a hub token** (`Authorization: Bearer …`, Settings > Access tokens or `relic5 token new <name>`): Claude Code
  (`claude mcp add --transport http relic5 https://relic5-mcp.buildwithoracle.com/mcp --header "Authorization: Bearer …"`),
  scripts, or claude.ai with "No sign-in" and that header;
- **OAuth 2.1** (oauth.py): claude.ai > Customize > Connectors > Add custom connector, URL `…/mcp`. claude.ai registers
  itself and opens the hub's approve page; paste a hub token there to let it in. Settings > Connectors lists and revokes
  them. Access tokens last 7 days, refresh tokens 90 and rotate.

## Speed: what is measured and kept

- Performance page (`#tab=perf`, `/api/perf`): every request timed (route, status, ms, bytes, door), every query timed
  under the code that ran it (`Relic5._rows`, `Index.query`, `Index.vector`), memory, load and rate every 10 s; the
  log in `logs/requests/<day>.jsonl`.
- swr.py: the heavy GET answers (status, sessions, memory, map, oracles, homes, tail, ...) come from memory and refresh
  behind the reader; a start asks them once (`RELIC5_WARM=0` turns it off).
  - The header `Age` on these answers says how old one is, in seconds; 0 is new. A page asks again and gets the newer one;
    **a script that asks once should look at `Age`**, and ask again a little later when it is too old for it:
    `curl -sD - -o clients.json <hub>/api/clients | grep -i '^age:'`.
  - An answer of an hour or more is not given: it is computed first, and that request waits for it.
    `RELIC5_SWR_MAX_AGE=<seconds>` sets another limit.
- A question over `/mcp` runs in a thread, as a `GET` does: other requests are answered meanwhile.
- DuckDB has a memory limit (`RELIC5_DUCK_MEM`; without it 6 GB for serve, 8 GB for index and at most a quarter of the machine's memory); the image sets `MALLOC_ARENA_MAX=2`.
