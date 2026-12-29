---
name: relic5-setup
description: Install relic5 on this machine, test every part of it, and connect it to an AI agent. relic5 is one searchable history of all Claude Code and Codex sessions on your own machines (command line, web page, MCP server, Mac menu bar app). Use when somebody says "install relic5", "set up relic5", "test relic5", "does relic5 work here", "add this machine to the hub", "connect relic5 to Codex / Claude / Antigravity / GLM", or "ติดตั้ง relic5", "ทดสอบ relic5". Works for any agent with a shell. Not for searching the history once it runs (that is `relic5 search`).
---

# relic5-setup: install it, test it, connect it

You are an agent with a shell. Work through the steps in order. Every step has a command and what you must see. **Show the person
real output. Never write "should work".**

## Rules

1. **Nothing leaves this machine before the person has said yes** to the first import (step 4). It sends whole conversations.
2. **Ask before** you start a service that stays, change a hub address that is already set, or put a program over another one.
3. **Never print a token,** never put one into a command, a chat or a file in a repository.
4. **One hub.** If `look` (step 1) shows a `hub-url`, this machine belongs to a hub. Join that one (step 3 b), never start a second.
5. No `sudo`, no `--force`, no `rm -rf`. If a step fails, read "When it fails" below, then report what you saw.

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
uv run --frozen python .agents/skills/relic5-setup/scripts/check.py --json /tmp/relic5-check.json
```

It makes a throw-away home with made-up sessions, runs a hub of its own on a free port, and tries the commands, the web page, all MCP
tools, search by words and by meaning, tokens, the skip list and a second machine. Then it stops the hub and removes the home. About a
minute. **You must see `0 failed`** as the last line and exit code 0.

- `SKIP` is not a failure: the line says which program is missing. After step 3 run it again, and those run too.
- On a Mac, `--app` also builds and tests Ammi, the menu bar app (needs Xcode or its command line tools; some minutes).
- `--keep` leaves the throw-away home to look around in; `--only web,mcp` tries some groups.

Only a test was asked for? Report the table now, and stop here.

## 3. Install

The programs. Without `--go` it only says what it would do. Show that to the person first:

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh tools
sh .agents/skills/relic5-setup/scripts/setup.sh tools --go
```

On an Apple-silicon Mac two of them are downloads, checked by sha256. The rest is built with `cargo` (some minutes; Rust: https://rustup.rs).

Then **one** of these. `NAME` is what the hub calls this machine: a-z, 0-9 and `-`.

**a) This machine alone:** it is the hub and sends to itself.

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh one NAME --go
.venv/bin/relic5 serve --root ~/relic5 --port 8795        # leave it running, in a pane or in the background
```

To start it at every login (ask first): `setup.sh service --go`. It prints how to turn that off.

**b) A hub runs elsewhere:** the person gives you its ssh name and address.

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh join NAME you@hub https://hub.example:8796 --go
```

On the hub, its owner makes a token (`relic5 token new NAME`) and lets this machine's ssh key in, best as a
[key that can only push](../../../docs/LIMITED-KEYS.md). **The person** puts the token into `~/.config/relic5/token`, one line
`https://hub.example:8796 <token>`, then `chmod 600` on it.

See that it answers:

```sh
relic5 status | head -20        # "used": "hub"  (or "local" on the hub itself)
```

## 4. The first import: ask first

Say this to the person, with the real numbers, and wait for a yes:

> relic5 will read N session files from ~/.claude and ~/.codex and send the whole conversations, with thinking and tool calls, to HUB.
> Texts are not redacted. Is there a session or a folder that must stay here?

What must stay goes into a file **before** the import, one a line: session ids into `~/.config/relic5/skip-sessions`, folders into
`~/.config/relic5/skip-folders`. `relic-scan` also looks in other places (`/opt/Code`, copies from old computers);
`relic-scan scan` lists what it finds and stores nothing.

```sh
RELIC5_NEW_MACHINE=1 relic5 import --wait       # RELIC5_NEW_MACHINE=1 only this first time
```

**You must see `sync OK`** in the box at the end. A hub without an embedder also says "the hub has no embedder: N texts wait for a
vector" and ends with exit code 1. With `sync OK` that is fine: search by words works, search by meaning waits for one. Later, after new sessions: `relic5 import`.

## 5. Prove it

Pick a rare word that the person really said in a recent session:

```sh
relic5 search "that word" --limit 3
relic5 recap <the session id of a hit>
relic5 open                                     # the web page, signed in
```

## 6. Connect the agents

[references/agents.md](references/agents.md) has the lines for Claude Code (also with GLM from z.ai), Codex and Antigravity. In all of
them the server is the command `relic5 mcp`. **Prove it:** a new session of that agent calls `relic_status` and shows the answer.

## 7. The Mac app (only on a Mac, only if wanted)

```sh
zsh tray/make_app.sh ~/Applications && open ~/Applications/Ammi.app
```

An ammonite appears in the menu bar. ⌥⌘K opens the search from any app. [docs/TRAY.md](../../../docs/TRAY.md)

## Report

End with this, filled in from real output:

```
relic5 <version> on <system>
check:    <n> passed, <n> failed, <n> skipped (<why>)
mode:     one machine | joined <hub>
import:   <n> sessions, sync OK | not done: <why>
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
| `--semantic` finds nothing | it leaves out texts under 80 characters, and needs vectors | search by words; [docs/EMBED-ENGINES.md](../../../docs/EMBED-ENGINES.md) |
| `relic5-core not found` | only the small half is installed | `setup.sh tools --go` |

More: [docs/IMPORT.md](../../../docs/IMPORT.md), [docs/SELF-HOSTING.md](../../../docs/SELF-HOSTING.md), [docs/MACHINES.md](../../../docs/MACHINES.md).
To take it away again: [references/remove.md](references/remove.md).
