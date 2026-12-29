---
name: relic5-setup
description: Install relic5 on this machine, test every part of it, and connect it to an AI agent. relic5 is one searchable history of all Claude Code and Codex sessions on your own machines (command line, web page, MCP server, Mac menu bar app). Use when somebody says "install relic5", "set up relic5", "test relic5", "does relic5 work here", "add this machine to the hub", "connect relic5 to Codex / Claude / Antigravity / GLM", or "ติดตั้ง relic5", "ทดสอบ relic5". Works for any agent with a shell. Not for searching the history once it runs (that is `relic5 search`).
---

# relic5-setup: install it, test it, connect it

You are an agent with a shell. Work through the steps in order. Every step has a command and what you must see. **Show the person
real output. Never write "should work".**

## Rules

1. **Nothing leaves this machine before the person has said yes** to the first import (step 4). It sends whole conversations.
2. **Never open or quote a session that must stay here.** Your own conversation is sent too, and it takes along what you read. It has happened.
3. **Ask before** you install, start a service that stays, change a hub address that is already set, or put a program over another one.
4. **Never print a token,** never put one into a command, a chat or a file in a repository.
5. **One hub.** If `look` (step 1) shows a `hub-url`, this machine belongs to a hub. Join that one (step 3 b), never start a second.
6. You yourself use no `sudo`, no `--force` and no `rm -rf`. (`setup.sh` and `check.py` clear up only what they made.) If a step fails, read
   "When it fails" below, then report what you saw.

## 1. Get it, and look

Needs `git` and [`uv`](https://docs.astral.sh/uv/). macOS or Linux.

```sh
git clone https://github.com/Soul-Brews-Studio/relic5 ~/relic5-src && cd ~/relic5-src     # already in a checkout? stay there
uv sync --frozen
sh .agents/skills/relic5-setup/scripts/setup.sh look
```

`look` changes nothing. It says which programs, which hub and how many sessions are here.

## 2. Test all of it, without touching anything

```sh
uv run --frozen python .agents/skills/relic5-setup/scripts/check.py --json ~/relic5-check.json
```

It makes a throw-away home with made-up sessions, runs a hub of its own on a free port, and tries the commands, the web page, all MCP
tools, search by words and by meaning, tokens, the skip list and a second machine. Then it stops the hub and removes the home. About a
minute, on a busy machine a few. **You must see `0 failed`** in the totals at the end, and exit code 0.

- `SKIP` is not a failure: the line says which program is missing. Run it once more when step 3 is
  done (with another name for the JSON), and those run too, with some twenty that the first table does not list. Let it end before you import or change a setting: it watches that your settings stay as they are.
- On a Mac, `check.py --app` also builds and tests Ammi, the menu bar app (needs Xcode or its command line tools; some minutes).
  It opens no window.
- `--keep` leaves the throw-away home to look around in, and prints where (move it away before a real import, if it lies in your home); `--only web,mcp` tries some groups.

Only a test was asked for? Report the table now, and stop here.

## 3. Install

The programs. Without `--go` it only says what it would do. Show that to the person, say that it takes about 3 GB (most of it is PyTorch, for
search by meaning on a Mac) and some minutes, and wait for a yes:

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh tools
sh .agents/skills/relic5-setup/scripts/setup.sh tools --go
export PATH="$HOME/.local/bin:$PATH"          # for this shell, if it said that the folder is not on your PATH
```

On an Apple-silicon Mac two of them are downloads, checked by sha256. The rest is built with `cargo` (some minutes; Rust: https://rustup.rs).

Then **one** of these. `NAME` is what the hub calls this machine: a-z, 0-9 and `-`.

**a) This machine alone:** it is the hub and sends to itself.

```sh
export RELIC5_PORT=8795        # another number if this one is taken; the same in every shell of this setup
sh .agents/skills/relic5-setup/scripts/setup.sh one NAME --go
~/relic5-src/.venv/bin/relic5 serve --root ~/relic5 --port $RELIC5_PORT        # leave it running, in a pane or in the background
```

To stop it: end that process (`kill`, no `-9`). To start it at every login (ask first): `setup.sh service --go`. It prints how to turn that off.
Do other people use this computer? Every account on it can ask this hub. Start it with `RELIC5_DOORS=token` before the command, and give this
machine a token too ([docs/SELF-HOSTING.md](../../../docs/SELF-HOSTING.md)).

**b) A hub runs elsewhere:** the person gives you its ssh name and address.

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh join NAME you@hub https://hub.example:8796 --go
```

On the hub, its owner makes a token (`relic5 token new NAME`) and lets this machine's ssh key in, best as a
[key that can only push](../../../docs/LIMITED-KEYS.md). **The person** puts the token into `~/.config/relic5/token`, one line
`https://hub.example:8796 <token>`, then `chmod 600` on it.

See that it answers:

```sh
relic5 status | head -20        # "used": "hub". On the hub itself also "reads": "local", once it holds something
```

The web page shows the hub by its computer's own name; NAME is in the list of machines, after the first import.

## 4. The first import: ask first

Say this to the person, with the real numbers, and wait for a yes:

> relic5 will read N session files here and send the whole conversations, with thinking and tool calls, to HUB. Along go Claude's memory
> notes, the notes of ψ vaults, all CLAUDE.md, AGENTS.md and SKILL.md files, and the commits (message, author, e-mail
> address, no code) of every repository that `ghq list` names. Discord backups and readings too, where this machine has any. Texts are not
> redacted. Is there a session, a folder or a kind that must stay here?

**Claude Code and Codex: your own session is one of the N.** If anything has to stay here, put the id of your own session on the list as well, before the import. You
cannot be sure what it holds: listings and outputs count too. To send it after all is the person's decision.

`relic-scan run --dry-run` gives N ("new"), with the settings that an import uses, and writes nothing. It counts before the lists below. `relic-scan scan` gives the names of the
folders, also of those that `~/.relic-scan/_config.json` leaves out; it looks below the home and in `/opt/Code`. N does not need it.

What must stay goes into a file **before** the import, one a line: session ids into `~/.config/relic5/skip-sessions`, folders into
`~/.config/relic5/skip-folders`. Or the other way round: with `~/.config/relic5/only-folders` nothing goes but what belongs to
these folders, their notes, rule files and commits too. A whole kind stays with `export` of `RELIC5_GIT=0`
(commits), `RELIC5_CONFIG=0` (rule files, skills), `RELIC5_DISCORD=0` or `RELIC5_PUSH_READINGS=0`, now and for every later import. Memory notes
have no such switch: they stay with their session or folder. Copies from old computers, or `/opt/Code`: a text in
`~/.relic-scan/_config.json`, `{"exclude": ["/old-laptop/"]}`, leaves them out (`scan` does not read this file, `run --dry-run` does). More: [docs/IMPORT.md](../../../docs/IMPORT.md).

See what would go. The first two write on this machine only, `-n` sends nothing. Its line `skip list` must say `unmatched=0`: a number there is
an id that fits no session. With `skip-folders` or `only-folders` it names each folder too:

```sh
relic-scan run && relic-extract run && RELIC5_NEW_MACHINE=1 relic5-push -n
```

Then send:

```sh
RELIC5_NEW_MACHINE=1 relic5 import --wait       # RELIC5_NEW_MACHINE=1 only this first time
```

**You must see `sync OK`** in the box at the end. A hub without an embedder also says "the hub has no embedder: N texts wait for a
vector" and ends with exit code 1. With `sync OK` that is fine: search by words works, search by meaning waits for one. "new 0" in the box after a preview is right: the
preview has read the files already, and what was sent stands in the line `text … · thinking … · tools …`. The import also draws a spinner into a
file; read the end of it: `… | tail -c 1500`. Until the hub has an embedder, every import ends like this. (PyTorch does not
change that: it serves `relic5 embed` by hand. By itself a hub asks only embedders that `relic5 embedders add` named.) Later, after new sessions:
`relic5 import`.

## 5. Prove it

Pick a rare word that the person really said in a recent session:

```sh
relic5 search "that word" --limit 3
relic5 search "that word" --limit 3 --hub       # on a hub's own machine: asks the program, not the files. No line "hub unreachable"
relic5 recap <the session id of a hit>          # the 8 characters shown are enough, unless two begin alike; whole: --json, session_uuid
relic5 open                                     # the web page, signed in. It opens a browser: no screen? --print gives the link
```

Something was to stay at home?

- `relic5 recap <its id>` must say `404 … no session` (exit code 2).
- On a machine that is its own hub, also search a rare word that only this session has. **The person names it: do not open the session to
  find one.** No word was named? Leave this out and write it under `open:`. Without `--hub`: plain, then `--with thinking`, `--with tools`, `--with memory`.
  Each must say `0 hits`. (An ordinary word has hits in other sessions, and they mean nothing. A plain search does not look into those kinds.)
- On a machine that joined a hub do not search a secret word: the hub keeps a list of all questions, and the word would stand there.

## 6. Connect the agents

[references/agents.md](references/agents.md) has the lines for Claude Code (also with GLM from z.ai), Codex and Antigravity. In all of
them the server is the command `relic5 mcp`. **Prove it:** a new session of that agent calls `relic_status` and shows the answer. There is a
proof without a new session on that page too.

## 7. The Mac app (only on a Mac, only if wanted)

This opens an app. Only to build and test it, `check.py --app` is enough.

```sh
zsh tray/make_app.sh ~/Applications && open ~/Applications/Ammi.app
```

An ammonite appears in the menu bar. ⌥⌘K opens the search from any app. [docs/TRAY.md](../../../docs/TRAY.md)

## Report

End with this, filled in from real output:

```
relic5 <version> on <system>
check:    <n> passed, <n> failed, <n> skipped (<why>)      the last run
mode:     one machine | joined <hub>
import:   <n> sessions sent, <n> stayed here, sync OK | not done: <why>
          embedder: none | <name> · my own session: sent | stayed
search:   "<word>" -> <n> hits
agents:   <which>, relic_status answered yes/no
open:     <what the person still has to decide>
```

## When it fails

| you see | it is | do |
|---|---|---|
| `refuse: the hub has no machine 'x' yet` | the first push of a new name | is the name right? then once with `RELIC5_NEW_MACHINE=1` |
| `refuse: … resolves to …` | the store is behind a link (`/tmp` on a Mac is one) | use the real path; the store has to be a real folder at `~/relic5` |
| `401` | no token for exactly this address | the line in `~/.config/relic5/token` must begin with what `hub-url` says |
| `no hub is set` | `~/.config/relic5/hub-url` is missing | step 3 |
| exit 1, "the hub has no embedder", and `sync OK` | everything arrived; only search by meaning has to wait | nothing, or [an embedder](../../../docs/EMBED-ENGINES.md) |
| `SYNC MISMATCH` with `text\|?` | `relic-extract` here is too old to be compared | `setup.sh tools --go` |
| `SYNC MISMATCH` | the hub holds other counts than were sent | wait a minute, `relic5 import --wait` again; still so: report both lines |
| a search finds nothing that was just said | not imported, or not indexed yet | `relic5 import --wait`, then `relic5 pending` |
| a Thai word is not found | Thai is split by a dictionary: `ชามะลิ` is one word, `มะลิ` alone does not find it | search the longer word |
| `relic5 doctor` on a new hub: a missing backup, texts without a vector | the state of every new hub, no broken install | tell the person about the backup |
| `400 no vectors on the hub yet` | `--semantic` before the first vectors were made | search by words; an embedder |
| `status` says "used": "local", "hub unreachable" | the hub does not run | start it (step 3) |
| `--semantic` finds nothing | it leaves out texts under 80 characters, and needs vectors | search by words; [docs/EMBED-ENGINES.md](../../../docs/EMBED-ENGINES.md) |
| `relic5-core not found` | only the small half is installed | `setup.sh tools --go` |

More: [docs/IMPORT.md](../../../docs/IMPORT.md), [docs/SELF-HOSTING.md](../../../docs/SELF-HOSTING.md), [docs/MACHINES.md](../../../docs/MACHINES.md).
To take it away again: [references/remove.md](references/remove.md).
