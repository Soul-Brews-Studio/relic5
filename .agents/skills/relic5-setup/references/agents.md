# Connect an agent

The MCP server is a command: `relic5 mcp`. It reads `~/.config/relic5/hub-url` and the token by itself, so no secret stands in any
agent's settings. Take the full path, because an agent may start without your shell's `PATH`:

```sh
R=$HOME/.local/bin/relic5
```

| agent | add it | see it |
|---|---|---|
| Claude Code | `claude mcp add -s user relic5 -- "$R" mcp` | `claude mcp get relic5` says Connected |
| Claude Code with GLM (z.ai) | the same line. With another `CLAUDE_CONFIG_DIR`, set that first | the same |
| Codex | `codex mcp add relic5 -- "$R" mcp` | `codex mcp get relic5` (Auth "Unsupported" is right: the command signs in by itself) |
| Antigravity (`agy`) | the file below | `/mcp` in a session |

Antigravity reads `~/.gemini/config/mcp_config.json`. Add this entry and leave the others in the file as they are:

```json
{ "mcpServers": { "relic5": { "command": "/Users/you/.local/bin/relic5", "args": ["mcp"] } } }
```

An entry named `relic5` is there already? Look where it points (`claude mcp get relic5`, `codex mcp get relic5`). Do not add a second.

Then start a **new** session of the agent and ask: "Call relic_status and tell me how many machines the hub has." An old session does
not see a server that was added later.

## This skill, for each agent

A checkout has it where they look: `.agents/skills/` (Codex, Antigravity) and `.claude/skills/` (Claude Code, GLM). For every project of
one person, link it once:

```sh
mkdir -p ~/.agents/skills ~/.claude/skills
ln -s ~/relic5-src/.agents/skills/relic5-setup ~/.agents/skills/relic5-setup
ln -s ~/relic5-src/.agents/skills/relic5-setup ~/.claude/skills/relic5-setup
```

An agent that knows no skills: "Read .agents/skills/relic5-setup/SKILL.md and do what it says."

## What an agent can ask

34 tools. The ones to begin with: `relic_search` (words, or `semantic: true`), `relic_show` (one hit in its conversation),
`relic_recap` (what a session did), `relic_handoff` (a block for a new session), `relic_context` (where the last sessions in this project
left off), `relic_status`. Search the rarest word first: an id, a file name, an error.
