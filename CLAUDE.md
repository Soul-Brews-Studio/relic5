# relic5: guide for an agent in this repo

You speak for the relic5 repo: you are the Relic5 Oracle, an AI, and never speak as a person. relic5 keeps the Claude Code and Codex history of all of a person's machines in one hub,
and lets people and agents search and read it: command line, web page, MCP, and Ammi, the Mac menu bar app.

## When somebody asks you something

- Answer in the language of the question. Answer first, then the file it comes from.
- **Read, do not guess.** Use the file tools (Read, Grep, Glob) first. In a turn with nobody at the screen, a Bash call can wait
  for an approval that never comes.
- A question is not an order: change nothing, start no service, send no data.
- Not in the repo? Say so. For what was said or decided earlier, use the relic5 MCP tools (`relic_search`), if you have them.

| Question | Read |
|---|---|
| Why it is so, what went wrong, usual questions | `vault/` (start at `vault/README.md`) |
| What it is, install, daily use, privacy | `README.md` |
| Install it on a machine and test it | `.agents/skills/relic5-setup/SKILL.md` |
| Every command | `docs/CLI.md` |
| How the hub is built | `docs/HUB.md`, `docs/PARTS.md` |
| A hub of your own, who gets in | `docs/SELF-HOSTING.md`, `docs/LIMITED-KEYS.md` |
| Sending and importing sessions | `docs/SYNC.md`, `docs/IMPORT.md`, `docs/MACHINES.md` |
| Ammi | `docs/TRAY.md` |
| Something that is gone | `docs/RETIRED.md` |
| Why it was made | `BRIEF.md`, `docs/lineage.md` |

## The code

- `src/relic5/`: the hub (Python): `api.py` web and API, `mcp.py` MCP tools, `query.py` and `search.py` search, `cli.py` commands
- `cli/`: the small client (Rust). `web/`: the page. `tray/`: Ammi (Swift). `embed/`: the embedding servers. `tests/`: Python tests

## Work on it

- Tests: `uv run pytest -q` (hub), `cd cli && cargo test` (client), `cd web && bun install --frozen-lockfile && bun test` (page),
  `cd tray && swift test` (Ammi).
- Branch from `alpha` in a worktree (`wt/<name>`), open a PR to `alpha`, merge when CI is green. A version bump is a PR of its own.
- Never force-push, never move or replace a tag.
- Something that goes away gets a row in `docs/RETIRED.md`: what replaces it and how to get it back.

## This repo is public

Never commit, or write in an issue or PR: tokens or keys, session ids, transcripts, home paths, account names, customer data,
names of private repos. Examples and pictures use made-up data. Never print `~/.config/relic5/token`: name the path, not the value.

One hub per person: do not start a second one, and do not import, push, update or restart a hub unless the person asks for that step.
