# Connect an agent

The MCP server is a command: `relic5 mcp`. It reads `~/.config/relic5/hub-url` and the token by itself, so no secret stands in any
agent's settings. Take the full path, because an agent may start without your shell's `PATH`:

```sh
R=$HOME/.local/bin/relic5
```

| agent | add it | see it |
|---|---|---|
| Claude Code | `claude mcp add -s user relic5 -- "$R" mcp` | `claude mcp get relic5` says Connected. (The command starts. The hub may still be off. "Not checked": ask from a folder that Claude Code trusts) |
| Claude Code with GLM (z.ai) | the same line. With another `CLAUDE_CONFIG_DIR`, set that first | the same |
| Codex | `codex mcp add relic5 -- "$R" mcp` | `codex mcp get relic5`. (`codex mcp list` says Auth "Unsupported". That is right: the command signs in by itself) |
| Antigravity (`agy`) | `agy mcp add relic5 "$R" mcp`, or the file below | `agy mcp list`, or `/mcp` in a session |

Antigravity reads `~/.gemini/config/mcp_config.json`. (New, it may be an empty file.) Add this entry and leave the others in the file as they are:

```json
{ "mcpServers": { "relic5": { "command": "/Users/you/.local/bin/relic5", "args": ["mcp"] } } }
```

An entry named `relic5` is there already? Look where it points (`claude mcp get relic5`, `codex mcp get relic5`). Do not add a second.

Then start a **new** session of the agent and ask: "Call relic_status of the MCP server relic5 and tell me how many machines the hub has." An
old session does not see a server that was added later. The agent may ask the person whether it may call the tool. Started without a person
it cancels the call instead, and that says nothing about relic5. There is a way for two of them:

```sh
agy -p "Call relic_status of the MCP server relic5 and tell me how many machines the hub has." --dangerously-skip-permissions   # allows all tools: only for this question
claude -p "Call relic_status and tell me how many machines the hub has." --allowedTools mcp__relic5__relic_status
```

Without an agent, the same server and the same question:

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"try","version":"1"}}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"relic_status","arguments":{}}}' | "$R" mcp | tail -1 | cut -c1-300
```

It must begin with `{"jsonrpc": "2.0", "id": 2, "result"`.

## This skill, for each agent

A checkout has it where they look: `.agents/skills/` (Codex, Antigravity) and `.claude/skills/` (Claude Code, GLM). For every project of
one person, link it once, for the agents that are here:

```sh
mkdir -p ~/.agents/skills ~/.claude/skills ~/.gemini/config/skills
ln -s ~/relic5-src/.agents/skills/relic5-setup ~/.agents/skills/relic5-setup            # Codex
ln -s ~/relic5-src/.agents/skills/relic5-setup ~/.claude/skills/relic5-setup            # Claude Code, GLM
ln -s ~/relic5-src/.agents/skills/relic5-setup ~/.gemini/config/skills/relic5-setup     # Antigravity
```

An agent that knows no skills: "Read .agents/skills/relic5-setup/SKILL.md and do what it says."

## What an agent can ask

34 tools. The ones to begin with: `relic_search` (words, or `semantic: true`), `relic_show` (one hit in its conversation),
`relic_recap` (what a session did), `relic_handoff` (a block for a new session), `relic_context` (where the last sessions in this project
left off), `relic_status`. Search the rarest word first: an id, a file name, an error.
