# relic5

**Everything you and your AI agents said, on all your machines, in one place that you can search.**

Claude Code and Codex write every session to a file on the computer where it ran. relic5 collects those files from all your
machines into one hub that you run yourself. You search it from the command line, a web page or the Mac menu bar. Your agents search it
over MCP, so a new session can find what an old one decided.

![The search page of a hub with made-up sessions](docs/images/search.png)

- **Yours:** the hub is a program on your own computer. No cloud, no account, no telemetry. [What leaves a machine](#privacy-what-leaves-a-machine-and-who-can-read-it)
- **By word or by meaning,** in English, Thai and other languages, over years of sessions.
- **Open source,** AGPL-3.0. Alpha: it is in daily use, and it changes often.

## Let an agent install it

Open Claude Code, Codex, Antigravity or any agent with a shell, and say:

```text
Clone https://github.com/Soul-Brews-Studio/relic5 and follow .agents/skills/relic5-setup/SKILL.md in it.
Test first, then ask me before you install.
```

[The skill](.agents/skills/relic5-setup/SKILL.md) tests all of relic5 in a throw-away home with made-up sessions, installs the programs,
asks you before anything of yours is read, and proves each step with real output.

## Talk to this repo

The repo has a vault of its own, [`vault/`](vault/README.md): answers, decisions and lessons, for people and for their AI. Clone it, and ask:

```sh
claude -p "What is relic5, and what leaves my machine?"      # or codex exec, agy -p
```

It knows the program and why it is so. It knows nobody's sessions: those are on your own hub.

## Try it yourself in two minutes

Needs `git` and [`uv`](https://docs.astral.sh/uv/), on macOS or Linux. This touches nothing of yours:

```sh
git clone https://github.com/Soul-Brews-Studio/relic5 && cd relic5
uv sync --frozen
uv run --frozen python .agents/skills/relic5-setup/scripts/check.py
```

It starts a hub of its own on a free port, tries the commands, the web page, every MCP tool, search by words and by meaning, tokens
and a second machine, prints one line for each, and clears up. The last line must say `0 failed`.

## Install

```sh
S=.agents/skills/relic5-setup/scripts/setup.sh
sh $S look                       # what is here already; changes nothing
sh $S tools --go                 # the programs, into ~/.local/bin (without --go it only says what it would do)
sh $S one mymac --go             # this machine is the hub and sends to itself
.venv/bin/relic5 serve           # the hub: http://127.0.0.1:8795
```

The programs take about 3 GB; most of it is PyTorch, for search by meaning on a Mac.

Then the first import. **It sends your whole conversations to the hub,** so first name the sessions that must stay at home in
`~/.config/relic5/skip-sessions`, one id a line ([docs/IMPORT.md](docs/IMPORT.md)):

```sh
RELIC5_NEW_MACHINE=1 relic5 import --wait      # the first time; later just: relic5 import
relic5 search "a word you remember"
```

A second machine joins with `sh $S join NAME you@hub https://hub.example:8796 --go`. Tokens, a hub in an account of its own, moving a hub:
[docs/SELF-HOSTING.md](docs/SELF-HOSTING.md).

| | macOS, Apple silicon | macOS, Intel | Linux |
|---|---|---|---|
| hub, search, MCP, web page | yes | yes, built on the machine | yes, built on the machine |
| `relic5` and `relic-scan` ready to download | yes | build | build |
| Ammi, the menu bar app | yes, built with Xcode's tools | not tried | no |

## How it works

```text
 laptop, desktop, build box, …                               the hub (one of your machines)
 relic-scan ─► relic-extract ─► relic5-push ──ssh──►  ~/relic5/parts/<machine>/   one file per month
 finds the       cuts them         sends only                     │
 sessions        into texts        what changed                   ▼
                                                      index: words (BM25) and meaning (vectors)
 you:     relic5 search · web page · Ammi  ◄──────────────────────┤
 agents:  34 MCP tools                     ◄──────────────────────┘  relic5 serve
```

- `relic5 import` runs the three steps on a machine. Nothing is sent by itself unless you set that up.
- The same message from two machines is stored once and names both.
- A month that is over is sealed: its files do not change any more, and `relic5 seals --verify` proves it.
- [`relic-scan`](https://github.com/Soul-Brews-Studio/relic4-scan) and [`relic-extract`](https://github.com/Soul-Brews-Studio/relic-extract) are
  programs of their own. Any program that writes [these files](docs/PARTS.md) can feed a hub.

## What it can do

### Find

| you want | command |
|---|---|
| words, the rarest first: an id, a file name, an error | `relic5 search "kettle-timer"` |
| the idea, when you forgot the words | `relic5 search "why did the clock stop early" --semantic` |
| also in tool calls, or in memory notes | `relic5 search "sleep(90)" --with tools` · `--with memory` |
| only one repo, only this week | `--repo tea-shop --since 7d` |
| one hit in its conversation | `relic5 show relic5://… --after 3` |
| what was searched before, and what came of it | `relic5 searched "kettle"` |

### Go on where you stopped

| you want | command |
|---|---|
| what a session did: asked, tools, files, end | `relic5 recap <session>` |
| the whole conversation | `relic5 conversation <session>` |
| a block to paste into a new session | `relic5 handoff <session>` |
| where the last sessions of this repo left off | `relic5 context` ([at every session's start](docs/CLI.md)) |
| the sessions before and after one | `relic5 chain <session>` |
| everything around one moment | `relic5 at "2026-12-26 14:00"` |
| how a topic began and changed | `relic5 arc "backup"` |

### Look after it

| you want | command |
|---|---|
| is all well, and what to do if not | `relic5 doctor` · `relic5 status` |
| what is not searchable yet | `relic5 pending` |
| a token for a machine or a person | `relic5 token new laptop` |
| a key that can send and nothing else | [docs/LIMITED-KEYS.md](docs/LIMITED-KEYS.md) |
| have a machine send now | `relic5 sync laptop` ([docs/SYNC.md](docs/SYNC.md)) |

All commands: `relic5 --help`, and [docs/CLI.md](docs/CLI.md).

### The web page

`relic5 open` opens it, signed in. Search with filters and a reader, sessions, a map of sessions by meaning, a live view, memory notes,
machines, usage, and settings with tokens and passkeys.

### For agents: MCP

```sh
claude mcp add -s user relic5 -- ~/.local/bin/relic5 mcp       # Claude Code, also with GLM from z.ai
codex mcp add relic5 -- ~/.local/bin/relic5 mcp                # Codex
agy mcp add relic5 ~/.local/bin/relic5 mcp                     # Antigravity
```

How to see that it works, and others: [agents.md](.agents/skills/relic5-setup/references/agents.md). Begin with `relic_search`, `relic_show`,
`relic_recap`, `relic_handoff`, `relic_context` and `relic_status`. Results carry a trace id. An agent that passes it on, and ends with
`relic_found`, leaves the next one the question together with its answer ([docs/HUB.md](docs/HUB.md)).

### Ammi, the Mac menu bar app

<img src="docs/ammi/panel-linked.png" width="230" alt="Ammi: how the hub is, a search, the machines"> <img src="docs/ammi/panel-search.png" width="230" alt="A search in Ammi"> <img src="docs/ammi/panel-import.png" width="230" alt="An import in Ammi, step by step">

⌥⌘K searches from any app. One line says how the hub is, a button sends what is new. `just tray` builds and opens it.
[docs/TRAY.md](docs/TRAY.md)

### In Oracle Desk

[`desk/`](desk/README.md) is an app for Oracle Desk: a tile with the messages kept, the searches of a day, and how old the backup is.

## Good to know

- **Search by meaning needs an embedder,** a program that turns texts into vectors ([docs/EMBED-ENGINES.md](docs/EMBED-ENGINES.md)).
  Without one, search is by words, and everything else but the map works. It leaves out texts shorter than 80 characters.
- **Thai is split into words by a dictionary.** `ชามะลิ` is one word there, so `มะลิ` alone does not find it.
- **The store is `~/relic5`** and has to be a real folder, not a link.
- **Transcripts are not redacted.** Read the next section before the first import.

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

## Docs

| page | what is in it |
|---|---|
| [CLI](docs/CLI.md) | every command, the two engines, a session's start |
| [IMPORT](docs/IMPORT.md) | what an import does; keep sessions and folders at home |
| [SELF-HOSTING](docs/SELF-HOSTING.md) | a hub of your own, its settings, moving it |
| [MACHINES](docs/MACHINES.md) · [SYNC](docs/SYNC.md) · [LIMITED-KEYS](docs/LIMITED-KEYS.md) | add a machine, ask it to send, a key that can only send |
| [TRAY](docs/TRAY.md) | Ammi |
| [EMBED-ENGINES](docs/EMBED-ENGINES.md) | search by meaning: engines, measured |
| [PARTS](docs/PARTS.md) | the files a hub reads, for your own extractor |
| [RESTORE](docs/RESTORE.md) · [ARCHIVE](docs/ARCHIVE.md) | backup and restore; clear old transcripts |
| [HUB](docs/HUB.md) | how the hub is built, storage on S3, traces, the owner's own hub |
| [HINDSIGHT](docs/HINDSIGHT.md) · [TIME-TRAVEL](docs/TIME-TRAVEL.md) · [APPS](docs/APPS.md) · [RETIRED](docs/RETIRED.md) | side projects and the record |

The [wiki](https://github.com/Soul-Brews-Studio/relic5/wiki) has short guides in English and Thai, the
[website](https://relic5.buildwithoracle.com/) a tour.

## Work on it

```sh
uv run pytest -q                      # the hub
cd cli && cargo test                  # the command
cd web && bun install && bun test     # the page
cd tray && swift test                 # Ammi
```

A weakness? [SECURITY.md](SECURITY.md), in private. `pet-studio/`, a designer for a desk pet, lives here too:
[its walkthrough](pet-studio/docs/neo-pet.md).

## License

GNU AGPL v3 or later (`LICENSE`), the same as Relic Scan (relic4-scan). If you run a changed hub as a service for others, share the changes.
