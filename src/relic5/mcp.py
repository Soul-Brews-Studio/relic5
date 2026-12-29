"""mcp.py: the five relic tools and the MCP JSON-RPC handler.

Tool names and input schemas are agent-relic-v3's (src/mcp/tools.ts @9f0bdb5), so a client switches from relic3 to
relic5 without changing its prompts. The JSON-RPC handling follows v3 src/mcp/server.ts: initialize, ping,
tools/list, tools/call; a notification gets no reply; a tool failure is a result with isError, not a protocol error.
Unknown arguments are errors (a typo must not silently mean "no filter").

Accepted but not served yet, each with a clear error: semantic (embed milestone), via / chat / from_user / cwd
(relic-extract's parts do not carry them).
"""
import json, os
from collections.abc import Callable, Iterable
from typing import Any

from . import __version__
from .query import DEFAULT_LIMIT, NotFound, Relic5, UsageError
from .status import status
from .types_ import Json

SERVER_INFO: Json = {"name": "relic5", "title": "relic5", "version": __version__}
_PUB = os.environ.get("RELIC5_PUBLIC_URL", "").split(",")[0].strip().rstrip("/")
if _PUB:   # the icon a client such as claude.ai shows beside the connector (MCP Implementation.icons)
    SERVER_INFO |= {"websiteUrl": "https://soul-brews-studio.github.io/relic5/", "icons": [
        {"src": f"{_PUB}/icon-512.png", "mimeType": "image/png", "sizes": ["512x512"]},
        {"src": f"{_PUB}/favicon.svg", "mimeType": "image/svg+xml", "sizes": ["any"]}]}
SUPPORTED = ["2025-06-18", "2025-03-26", "2024-11-05"]

STR = {"type": "string"}
INT = {"type": "integer", "minimum": 0}
SEARCH_PROPS = {
    "query": {**STR, "description": "BM25 (ICU tokens: Thai is split into words by a dictionary): ANY term matches and hits are ranked, so "
              "every extra word widens the result. BM25 finds TOPICS, not facts: for 'did I already do X' search the most unique "
              "literal string (an id, a filename, an error), not topic words (relic3's measured advice). With semantic: meaning."},
    "recency": {"type": "number", "minimum": 0, "maximum": 10, "description": "recency weight: score x (1 + w * 0.5^(age/30d)); 0 (default) is off"},
    "sort": {**STR, "enum": ["relevant", "newest"], "description": "relevant (default) | newest: the most relevant 600, newest first"},
    "horizon": {**STR, "description": "7d | 15d | 1m | 3m | archive: search only that window. Default (none): widen 7d -> 15d -> 1m -> 3m -> archive until 10 hits, then add the best older hits after them (older_hits, note), so every month is searched; exclusive with since/until"},
    "since": {**STR, "description": "YYYY-MM-DD (from 00:00 of that day in Bangkok, +07), an ISO time, or Nd/Nh/Nm before now (1m = one minute)"},
    "until": {**STR, "description": "YYYY-MM-DD (through 23:59:59 of that day in Bangkok, +07), an ISO time, or Nd/Nh/Nm before now"},
    "repo": STR, "session": {**STR, "description": "session uuid prefix"}, "role": STR, "tier": STR,
    "via": {**STR, "description": "channel the session came in by, substring, case-blind (discord matches plugin:discord:discord)"},
    "chat": {**STR, "description": "the chat / room / thread id, substring"},
    "from_user": {**STR, "description": "who sent the session's first channel message, substring, case-blind"},
    "cwd": {**STR, "description": "sessions that began in this folder or below it (relic-scan meta cwd)"},
    "branch": {**STR, "description": "sessions on this git branch"},
    "home": {**STR, "description": "whose .claude (or .codex) the message was written in, a substring of its folder, case-blind: "
             "/Users/nat/.claude, beta/.claude, .claude1, a project's own .../.claude-hello/.claude. relic_homes lists them"},
    "title": {**STR, "description": "sessions whose host title contains this (case-blind)"},
    "with": {**STR, "enum": ["tools", "self", "thinking", "vault", "memory", "config", "git", "discord", "all"], "description": "also search tool calls, thinking, ψ notes, or all; self = also relic's own earlier calls (relic_search, relic_found ...), which tools and all leave out; memory = only the agents' memory notes (rules, decisions, references; role memory-feedback / memory-project / memory-reference / memory-user); config = only the config files that load into sessions, one row per ## section: every CLAUDE.md / AGENTS.md of the ghq tree and ~/.claude*, every skill's SKILL.md (role config-claudemd / config-agentsmd / config-skill; ts = the rule's own date when its heading has one; secrets are never indexed); git = only git commits of every ghq repo, back to 2025 when no transcript survives (role commit-claude = Claude co-wrote it, commit-codex, commit); discord = only messages of our Discord servers (maw atlas backups; role discord / discord-bot; cat = the server, title = #channel › thread; not part of all)"},
    "limit": {"type": "integer", "minimum": 1, "description": f"default {DEFAULT_LIMIT}"},
    "cursor": {**STR, "description": "next_cursor from a previous result"},
    "semantic": {"type": "boolean", "description": "route to semantic search (errors if unavailable)"},
    "model": {"type": "string", "description": "with semantic: which vector table (its model or slug), when the root holds more than one"},
    "min_chars": {"type": "integer", "minimum": 0, "description": "with semantic: skip texts shorter than this (default 80: tiny chatter sits near every short query)"},
    "hybrid": {"type": "boolean", "description": "with semantic + vector: fuse BM25 and vector ranks (reciprocal-rank fusion)"},
    "vector": {"type": "array", "items": {"type": "number"}, "description": "with semantic: the query embedded by the client "
               "(same model@hash, unit length); `relic5 mcp` on a Mac adds it. Without it semantic answers by keyword and says so"},
}
PARENT = {**STR, "description": "trace.id of the call this one follows from (a search you are narrowing, the search whose hit you "
          "open): the hub links them into one trace chain, read back with relic_trace. Every result carries trace {id, root, parent}"}
SEARCH_PROPS["parent"] = PARENT
CONV_CHARS, CONV_MESSAGE_CHARS = 30000, 4000   # relic_conversation page budget (#371); 0 = no limit
TOOLS = [
    {"name": "relic_search", "description": "Search every machine's history on the relic5 hub: BM25 over ICU tokens (Thai-aware), widening "
     "7d → 15d → 1m → 3m → archive until 10 hits; semantic=true is a separate mode (never blended unless hybrid=true). "
     "Hits flag `ephemeral` paths (/tmp, scratchpad, claude-<pid>) that may be gone. Relic's own earlier calls are the "
     "layer `self`: with=tools and with=all leave them out, with=self searches them.",
     "inputSchema": {"type": "object", "properties": SEARCH_PROPS, "required": ["query"], "additionalProperties": False}},
    {"name": "relic_show", "description": "Show one message (msgkey | relic5:// link | relic5://session/<sid>#<seq> | session id + seq) "
     "with its neighbours in the session. Search hits and show results carry seq_link, the relic5://session/<sid>#<seq> of each message, "
     "and at_link, the same place on the month link: relic5://<YYYY-MM>/<msgkey>#<seq> (the msgkey is exact, the seq a hint). nearest: a seq "
     "past the session's last message opens the last one instead of failing. On the hub, /r/<link> opens a link in the page.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "seq": INT, "before": INT, "after": INT, "nearest": {"type": "boolean"}, "parent": PARENT}, "required": ["id"],
                     "additionalProperties": False}},
    {"name": "relic_sessions", "description": "List top-level sessions, newest first. Subagent and workflow-agent sessions are not listed: each folds "
                    "into its parent's `children` count, so `total` is smaller than relic-scan's session count (it counts every tier). "
                    "Sessions of automatic checks (tenant 'probe (automated)') are left out of the list and its counts; `hidden` says how many.",
     "inputSchema": {"type": "object", "properties": {"repo": STR, "since": STR, "until": STR, "limit": INT,
                     "via": SEARCH_PROPS["via"], "chat": SEARCH_PROPS["chat"], "from_user": SEARCH_PROPS["from_user"], "parent": PARENT,
                     "home": SEARCH_PROPS["home"],
                     "engine": {"type": "string", "description": "claude | codex"}, "machine": {"type": "string", "description": "the machine the session was pushed from, exact name (m5, white); of several, the one where it goes furthest"},
                     "automatic": {"type": "boolean", "description": "list and count the sessions of automatic checks too"},
                     "with_children": {"type": "boolean", "description": "put each session's sub-agents under it as `subagents` (the Sessions page)"},
                     "by_repo": {"type": "boolean", "description": "also return repos: sessions and events per repo for the same window and filters, most first (a session with no repo counts as '(no repo) <tenant>')"}},
                     "additionalProperties": False}},
    {"name": "relic_session", "description": "Resolve a session id prefix to its session record and subagent tree.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "parent": PARENT}, "required": ["id"], "additionalProperties": False}},
    {"name": "relic_conversation", "description": "One session's conversation in order: the human's "
     "turns and the agent's replies (a prompt Claude Code stored twice shows once); tools=true also puts each tool call between "
     "them (name, what the agent said it was doing, the command or file; results are not on the hub). Long sessions page: "
     "pass next_offset back as offset. role: user | assistant | tool; since/until: Bangkok time 'YYYY-MM-DDTHH:MM'. "
     "A page stops at max_chars (default 30000) of text and each message is cut at max_message_chars (default 4000, marked "
     "[…+N chars]; every turn has n, its offset: read a cut one whole with max_message_chars=0, limit=1, offset=n, plus fold_tools=false for a tool call); tool "
     "calls are one line each unless fold_tools=false. Every page ends with hint: `next: offset=N` (pass N as offset) or "
     "`End of transcript.` Offsets count turns of this filtered list, not the message seq of relic_show. Pass 0 to a budget for no limit.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "offset": INT, "limit": INT, "role": STR, "since": STR, "until": STR,
                     "tools": {"type": "boolean"}, "max_chars": INT, "max_message_chars": INT, "fold_tools": {"type": "boolean"},
                     "parent": PARENT}, "required": ["id"], "additionalProperties": False}},
    {"name": "relic_handoff", "description": "A paste-ready block for a new session's first prompt: the human's turns of one "
     "session in order (with the agent's reply before each, shortened) under a header with the turn count, span and gaps. "
     "user_only=true leaves the agent's lines out. Same text as `relic5 handoff`.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "user_only": {"type": "boolean"}, "parent": PARENT},
                     "required": ["id"], "additionalProperties": False}},
    {"name": "relic_recap", "description": "What happened in one session, short: the human's last turns (limit, default 20; "
     "0 = all), the tools that ran (counts), the files edited, how it ended (the agent's last reply), and when relic-extract "
     "has read it, the model's reading of the whole session (focus, work, how it ended, open items) and a display_title "
     "for sessions whose own title says nothing ('hello'). Cheaper than relic_conversation; open that for the full text.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "limit": INT, "parent": PARENT}, "required": ["id"],
                     "additionalProperties": False}},
    {"name": "relic_chain", "description": "Time travel along one worktree: the sessions before and after one session, "
     "oldest first, each with when (Bangkok), machine, the first ask and the last reply in one line, the files edited and, "
     "when read, the session reading. Gaps longer than gap_hours (default 6) and sessions that ran in parallel are "
     "marked. scope: auto (worktree when it holds 2+ sessions, else repo) | worktree (same cwd) | repo | branch; "
     "before/after: how many each side (default 3). Use it for 'what happened around this session' and /time-travel --chain.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "before": INT, "after": INT, "scope": STR,
                     "gap_hours": {"type": "number", "minimum": 0}, "parent": PARENT}, "required": ["id"], "additionalProperties": False}},
    {"name": "relic_context", "description": "Where the last sessions in one project left off, for the start of a new "
     "session (the SessionStart hook prints the same block): at most limit (default 5) top-level sessions from the last "
     "days (default 14; 0 = all time), newest first, each with its age, machine, title, relic5://session/<sid> link, the "
     "human's last ask and the start of the agent's last reply, clipped; text is that block in plain text under 2 KB "
     "('' when the project has none). project: an absolute folder (the repo; a worktree under <repo>/wt/ or "
     "<repo>/.claude/worktrees/ counts as the repo; the same github.com/<org>/<repo> on other machines matches too), "
     "or github.com/<org>/<repo>. Open one with relic_recap or relic_conversation.",
     "inputSchema": {"type": "object", "properties": {"project": STR, "days": INT,
                     "limit": {"type": "integer", "minimum": 1, "maximum": 20}, "parent": PARENT},
                     "required": ["project"], "additionalProperties": False}},
    {"name": "relic_at", "description": "Time travel to one moment: give a hit (relic5:// link, relic5://session/<sid>#<seq> or uid) or a Bangkok time "
     "'YYYY-MM-DD HH:MM'. Returns, for span either side (default 30m; 2h, 1d): the readings whose windows hold the moment "
     "(15m, 1h, 3h, day, each model), every session running then with what it last said, the commits, the searches made of "
     "the hub and the found notes, and for a hit its neighbouring turns. Every line has a link to open next.",
     "inputSchema": {"type": "object", "properties": {"moment": STR, "span": STR, "limit": INT, "parent": PARENT},
                     "required": ["moment"], "additionalProperties": False}},
    {"name": "relic_arc", "description": "How a topic began and changed, in one call: the best hits for the words (BM25; "
     "all words kept when enough hits hold them all), counted per month with sessions, top projects and machines; the "
     "first and the last hit; turning points (the month's top project changed, or its hits doubled) each with its best "
     "hit; the day readings and session readings that name it; and earlier found notes on it. since/until narrow it. "
     "Use it for /time-travel --back and 'when did we start X / how did X evolve'.",
     "inputSchema": {"type": "object", "properties": {"words": STR, "since": STR, "until": STR, "cap": INT, "parent": PARENT},
                     "required": ["words"], "additionalProperties": False}},
    {"name": "relic_readings", "description": "What relic-extract's models (gb300 qwen3:14b, z.ai glm-5.3, and the trial models) made of "
     "each stretch of time: per window (day, 3h, 1h, 15m, across every session in it) type, focus, distraction, work, agents, "
     "pattern, en and th summaries, and for deep readings friction and lesson. Newest first. since/until: 'YYYY-MM-DD' or "
     "'YYYY-MM-DD HH:MM' Bangkok time, on the window's start; grain: day | 3h | 1h | 15m; model: substring (gb300, zai); "
     "q: words that must all appear. Answers are a model's reading, not the transcript: open the window with relic_search "
     "or relic_conversation for what was said. kind sessions: one reading per whole session instead (focus, work, how it "
     "ended, open items), newest first, q filters them.",
     "inputSchema": {"type": "object", "properties": {"since": STR, "until": STR, "grain": STR, "model": STR, "q": STR,
                     "limit": INT, "offset": INT, "kind": {**STR, "enum": ["windows", "sessions"]}}, "additionalProperties": False}},
    {"name": "relic_hours", "description": "What happened on a day (Bangkok time), hour by hour: odin-oracle's Huginn "
     "hourly flights (who typed what, commits, which oracles worked, the hour's theme) and its daily roll-up, Munin's searches, "
     "and what z.ai / gb300 made of each hour (relic_readings). Start here for 'what happened today / yesterday'. date: "
     "YYYY-MM-DD (default today); hour: 'HH' for that hour in full.",
     "inputSchema": {"type": "object", "properties": {"date": STR, "hour": STR}, "additionalProperties": False}},
    {"name": "relic_month", "description": "The long view. Without month: every month, with how many days the models read "
     "(relic_readings), how many Huginn daily roll-ups, what kind of days (build / fix / ops / mixed counts) and whether a "
     "sealed month recap exists. With month 'YYYY-MM': its recap and each day as Huginn's daily opening lines plus each "
     "model's day focus. Then relic_hours {date} for one day hour by hour.",
     "inputSchema": {"type": "object", "properties": {"month": STR}, "additionalProperties": False}},
    {"name": "relic_activity", "description": "How much happened when, ready to chart: message counts (each message once) "
     "by a time bucket and optionally split by one dimension. by: day | week | month | hour | hour_of_day | weekday (1 = Mon) | weekday_hour ('1-09' = Mon 09h, a heatmap in one call); "
     "group: none | role (user = the human typed it) | project | machine | engine | tool | file (edited files; more in relic_files); stream: text (messages, default) | "
     "tools (tool calls; group tool = which tool) | thinking | git (commits; role commit-claude = Claude co-wrote it); filters since/until ('YYYY-MM-DD', "
     "Bangkok time), role, project (substring), machine; top: how many groups before 'other' (default 12). "
     "Use it for activity charts, heatmaps, busiest hours, which projects took the time.",
     "inputSchema": {"type": "object", "properties": {"by": STR, "group": STR, "since": STR, "until": STR, "role": STR,
                     "project": STR, "machine": STR, "top": INT, "stream": STR}, "additionalProperties": False}},
    {"name": "relic_usage", "description": "AI usage over time from the session table: per period (day | week | month | "
     "year) and group (engine: claude / codex / omp / thclaws | tier | project | via | version | model | none) the sessions "
     "and subagent sessions with any activity, empty_sessions (placeholders with no message or tool call, kept apart), "
     "messages typed by the human and written by the agent, thinking blocks, tool calls, tool results and tool_errors "
     "(results flagged is_error: a failed command, a refused edit), back to the first month (Sep 2025). When relic-scan "
     "carries them: group model (each session's main model) and in_tokens / out_tokens / cache_read_tokens / "
     "cache_write_tokens, summed over the tokens_known sessions (the others have none in their transcript, or were indexed before relic-scan read them).",
     "inputSchema": {"type": "object", "properties": {"by": STR, "group": STR, "since": STR, "until": STR}, "additionalProperties": False}},
    {"name": "relic_files", "description": "The files the agents changed most: Edit / Write / MultiEdit / NotebookEdit "
     "calls by file path, with calls, sessions, days, first and last time (Bangkok), the tools and the projects. Filters "
     "since/until, project (substring), contains (a path substring, e.g. 'relic5/src' or '.md'); top (default 30).",
     "inputSchema": {"type": "object", "properties": {"since": STR, "until": STR, "project": STR, "contains": STR, "top": INT},
                     "additionalProperties": False}},
    {"name": "relic_skills", "description": "The skills a human TYPED (/name, or $name in Codex) in the prompts of main "
     "sessions, each prompt once per session, relays and scheduled runs left out, checked against every SKILL.md relic5 "
     "indexes (plus built-in commands, kind builtin): per skill prompts, sessions, days, first and last (Bangkok), machines, "
     "projects, launched (the agents' Skill tool calls) and months {YYYY-MM: prompts} for its evolution. sessions=true: one "
     "row per session, newest first, with the skills typed in it; session=<uuid prefix>: that session's prompts that typed "
     "a skill, in order. ai=true: the skills an AI launched ON ITS OWN (a Skill tool call with no human /name typed "
     "before it in that session), per skill launched / ai / share / never_typed / before_typed, plus by_model, "
     "by_project and by_month. Filters since/until, project, machine, contains (a substring of the skill name, e.g. "
     "'book'); top (default 30); all=true keeps unknown /words; auto=true keeps scheduled runs. drift=true: skills whose SKILL.md differs between machines (hash of the config layer), per skill its versions and which machines hold each; read-only.",
     "inputSchema": {"type": "object", "properties": {"since": STR, "until": STR, "project": STR, "machine": STR, "contains": STR,
                                                      "top": INT, "sessions": {"type": "boolean"}, "session": STR,
                                                      "all": {"type": "boolean"}, "auto": {"type": "boolean"},
                                                      "ai": {"type": "boolean"}, "drift": {"type": "boolean"}},
                     "additionalProperties": False}},
    {"name": "relic_team", "description": "Sessions started per project per Bangkok day over the last N days (default 90), "
     "and which projects ran on the same days (pairs): who worked with whom, for a timeline or a co-activity chart.",
     "inputSchema": {"type": "object", "properties": {"days": INT}, "additionalProperties": False}},
    {"name": "relic_oracles", "description": "The oracles (agents with a ψ vault). Without name: every oracle with its notes "
     "count, sections and machines. With name: that oracle's portrait: who it says it is, what it learned, its sessions, "
     "its rules, and character / enlightenment prompts built from its notes.",
     "inputSchema": {"type": "object", "properties": {"name": STR}, "additionalProperties": False}},
    {"name": "relic_trace", "description": "The trace log. With id (a trace.id from any result): the whole chain it belongs to, oldest "
     "first: each search with its first 10 hits as links, each message or session opened from it, the narrower searches after "
     "it and the saved-search runs made from it, with depth by parent. Without id: the newest chains.",
     "inputSchema": {"type": "object", "properties": {"id": STR, "limit": INT}, "additionalProperties": False}},
    {"name": "relic_saved", "description": "Saved searches: a search kept as a job that the hub re-runs (default every 60 minutes) and "
     "links into the chain of the search it came from; each run says how many hits are new (Jobs page, relic_trace). action list "
     "(default) | add (from: a search's trace.id, or query and the search's filters in args; every: minutes; name) | remove (id).",
     "inputSchema": {"type": "object", "properties": {"action": {**STR, "enum": ["list", "add", "remove"]}, "id": STR, "from": STR,
                                                      "query": STR, "args": {"type": "object"}, "every": {"type": "integer", "minimum": 5},
                                                      "name": STR}, "additionalProperties": False}},
    {"name": "relic_asked", "description": "What was asked of the hub in a period, to pick up later what a person or an agent was "
     "looking into: every distinct search (how often, hits, when, who), the ones that found nothing, the found notes (an "
     "agent's relic_found, or Nat's \"Keep this hit\" on the Search page) with their links, and the chains. since/until: "
     "YYYY-MM-DD (a Bangkok day), an ISO time, or Nd/Nh before now; default the last 24 hours.",
     "inputSchema": {"type": "object", "properties": {"since": STR, "until": STR, "limit": INT}, "additionalProperties": False}},
    {"name": "relic_rule", "description": "One rule's chain, from what relic5 already holds (memory notes, config files, "
     "search chains): the memory notes that restate it, oldest first (candidates until a rule event binds them), the "
     "CLAUDE.md / AGENTS.md / SKILL.md sections that carry every word of the phrase (dated by their heading, or seen since "
     "the first push), whether each restatement was reachable: the config files that load at its cwd, walked up the real "
     "parent chain, then and now; with forbids (the retired things: netbird, 192.168., black.local), every note or config "
     "section after the term's retirement that names one as a place in use, with its reason, and whether it is marked "
     "superseded; the search chains that dug for it. triple: re-issued (bound) · candidates · dug for · contradicted live "
     "(of flagged). rule: an id that has a chain (relic_rule_event): its events come back, each restatement says which "
     "event bound it, and phrase and forbids default to the chain's. Every answer ends with state over the last window "
     "days (default 90): contradicted | unreachable (propose promotion, with the target file) | not-landing (loaded and "
     "still re-argued: wording or placement) | active | working (quiet, and its subject is still in the work) | dormant "
     "(quiet and the subject is gone: propose history), with its evidence, the proposals, and gaps (said on, done on). "
     "Read-only: it never edits a file. The rule still lives in CLAUDE.md, not here.",
     "inputSchema": {"type": "object", "properties": {"phrase": STR, "rule": STR, "window": {"type": "integer", "minimum": 1},
                     "forbids": {"type": "array", "items": STR}, "since": STR,
                     "until": STR, "retired_at": {"type": "object", "additionalProperties": STR, "description":
                     "a retired thing's date when the data cannot tell it ({\"wireguard\": \"2026-10-22\"}); otherwise each "
                     "term's date is its first negated restatement or the config section that names it"}},
                     "additionalProperties": False}},
    {"name": "relic_rule_event", "description": "Write one event of a rule's chain (append-only; the hub's record, never a "
     "CLAUDE.md): the rule was issued, restated, widened or reworded. rule: its id (net/tailscale-only). text: the "
     "wording as it stands now. goal / how / found: what changed and why, as in relic_found. binds: the relic5:// links of "
     "the memory notes or sections this event is (a relic_rule candidate becomes re-issued once bound). why: a link to "
     "the thinking or session that produced it; without one, a bound note's originSessionId is used when that "
     "session's thinking is on the hub, else the event is reported unexplained. supersedes: an earlier event's id "
     "(default: the rule's newest; the old wording stays readable). phrase, forbids, retired_at: what relic_rule "
     "{rule} should search with. With no text: the rule's chain, or every rule that has one.",
     "inputSchema": {"type": "object", "properties": {"rule": STR, "text": STR, "goal": STR, "how": STR, "found": STR,
                     "supersedes": STR, "binds": {"type": "array", "items": STR}, "why": STR, "phrase": STR,
                     "forbids": {"type": "array", "items": STR}, "retired_at": {"type": "object", "additionalProperties": STR}},
                     "additionalProperties": False}},
    {"name": "relic_searched", "description": "Search what was already searched, before searching again: with query, the past "
     "searches, found notes (goal, how, found) and tags whose words match, grouped by chain, the ones that found something "
     "first, each with its queries, best hit count, first links and found notes. With link (a relic5:// link or a msgkey): "
     "the way back from that message to every search that returned it, every call that opened it and every found note that "
     "cites it, plus its tags. since/until as relic_asked.",
     "inputSchema": {"type": "object", "properties": {"query": STR, "link": STR, "since": STR, "until": STR, "limit": INT},
                     "additionalProperties": False}},
    {"name": "relic_tag", "description": "Put labels on something found, like digger's node tags: a message (its relic5:// link), "
     "a session (its id) or a search (its trace.id). add and remove are lists of tags (letters, digits, Thai, - . / _); a "
     "note says why. Read them back with relic_tags.",
     "inputSchema": {"type": "object", "properties": {"target": STR, "add": {"type": "array", "items": STR},
                                                      "remove": {"type": "array", "items": STR}, "note": STR},
                     "required": ["target"], "additionalProperties": False}},
    {"name": "relic_tags", "description": "Tags on the hub: with tag, everything carrying it (newest first, with notes); with "
     "target, that thing's tags; with neither, every tag and its count. since/until as relic_asked.",
     "inputSchema": {"type": "object", "properties": {"tag": STR, "target": STR, "since": STR, "until": STR}, "additionalProperties": False}},
    {"name": "relic_found", "description": "Close a search with what came of it, so the next agent (and Nat, on the Asked page) can "
     "see it: what you were looking for (goal), how you searched (how: the words, layers and windows you tried, what did not "
     "work), and what you found (found; links: the relic5:// links or session ids that answer it). parent is the trace.id of "
     "the call that found it. The hub adds the chain's own count of searches and opened hits. found: \"nothing\" is worth "
     "noting too.",
     "inputSchema": {"type": "object", "properties": {"parent": {**STR, "description": "trace.id of the call that answered (or the last one tried)"},
                                                      "goal": STR, "how": STR, "found": STR,
                                                      "links": {"type": "array", "items": {"type": "string"}}},
                     "required": ["parent", "goal", "found"], "additionalProperties": False}},
    {"name": "relic_homes", "description": "Where the history comes from: every .claude (or .codex) folder, per machine, with "
     "relic-scan's user@host, sessions, messages and first/last time: nat's ~/.claude, beta's, ~/.claude1, a project's own "
     ".claude. Use a home with relic_search or relic_sessions (home=).",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "relic_hub_memory", "description": "The hub's DuckDB memory cap (default 6GB): with no arguments, the live "
     "value, the saved one (~/.config/relic5/hub.json) and the default. set='8GB' changes it on the running hub (no restart) "
     "and saves it for the next start unless persist=false; a change is only accepted from the hub itself or Nat's "
     "tailnet (a tokenless door), never with a client token.",
     "inputSchema": {"type": "object", "properties": {"set": STR, "persist": {"type": "boolean"}}, "additionalProperties": False}},
    {"name": "relic_status", "description": "Months, per-machine watermarks, totals, jobs and warnings (StatusReport).",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "relic_artifact_put", "description": "Keep something you made for an oracle on the hub: an image (png jpg webp gif svg), "
     "a video (mp4 webm mov), a 3D model (glb gltf) or a small web piece (html). It shows on the oracle's page in the hub "
     "(Oracles tab). Send the file as base64 in data with filename, or an HTML/SVG piece as text with ext. Add the prompt "
     "that made it, so the record says how. The same bytes again return the first record. Up to 60 MB.",
     "inputSchema": {"type": "object", "properties": {"oracle": STR, "title": STR, "filename": STR, "ext": STR, "data": STR, "text": STR,
                                                      "note": STR, "prompt": STR, "session": STR},
                     "required": ["oracle"], "additionalProperties": False}},
    {"name": "relic_artifacts", "description": "List the artifacts kept on the hub, newest first: one oracle's, or every oracle's with a count each.",
     "inputSchema": {"type": "object", "properties": {"oracle": STR, "limit": INT}, "additionalProperties": False}},
]
INSTRUCTIONS = (
    "relic5 holds every machine's Claude Code and Codex history. Search the rarest literal first (an id, a filename, an "
    "error), not topic words. Every search, show and session result carries trace {id, root, parent}: pass parent=<the "
    "trace.id you are following> on your next call (opening a hit, a narrower search, another try), so the hub keeps one "
    "trace chain per question. When you have the answer, or are giving up, call relic_found {parent, goal, how, found, "
    "links} once: what you looked for, how you searched, and what you found. relic_trace {id} reads a chain back; "
    "relic_asked {since, until} tells what was looked into in a period and what was found; relic_searched {query} finds "
    "earlier searches, found notes and tags on the same question (ask it first), and relic_searched {link} goes from a "
    "message back to the searches that found it.")
UNAVAILABLE = {
    "relic_now": "relic_now is not available in relic5; use relic_sessions with since=1h",
    "relic_pending": "relic_pending is not available in relic5; relic_status reports pending/warnings",
}
# (True, the tool's reply) or (False, (kind, error)); Any because mypy cannot narrow the second item by the first
ToolReply = tuple[bool, Any]
ToolCall = Callable[[Relic5, str, Json, str | None], ToolReply]


def _check(args: Iterable[str], allowed: list[str]) -> None:
    for k in args:
        if k not in allowed:
            raise UsageError(f"unknown argument {json.dumps(k)} (allowed: {', '.join(allowed) or 'none'})")


def _num(a: Json, k: str) -> float:
    v = a.get(k, 0)
    try:   # the HTTP route hands query-string values over as text
        if isinstance(v, bool):
            raise ValueError
        return float(v)
    except (TypeError, ValueError):
        raise UsageError(f"{k} must be a number")


def _str(a: Json, k: str) -> str | None:
    v = a.get(k)
    if v is not None and not isinstance(v, str):
        raise UsageError(f"{k} must be a string")
    return v


def _int(a: Json, k: str, minimum: int = 0) -> int | None:
    v = a.get(k)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or v < minimum:
        raise UsageError(f"{k} must be a whole number >= {minimum}")
    return v


def run_tool(relic: Relic5, name: str, a: Json, door: str | None = None) -> Json:
    if name == "relic_tag":
        from . import trace
        _check(a, ["target", "add", "remove", "note"])
        for k in ("add", "remove"):
            if a.get(k) is not None and (not isinstance(a[k], list) or not all(isinstance(x, str) for x in a[k])):
                raise UsageError(f"{k} must be a list of strings")
        return trace.tag(relic.parts.root, _str(a, "target") or "", a.get("add"), a.get("remove"), door, _str(a, "note"))
    if name == "relic_tags":
        from . import trace
        _check(a, ["tag", "target", "since", "until"])
        if a.get("target"):
            t = trace.tags_of(relic.parts.root).get(str(a["target"]))
            return t or {"target": a["target"], "tags": [], "notes": []}
        return trace.tagged(relic.parts.root, _str(a, "tag"), _str(a, "since"), _str(a, "until"))
    if name == "relic_asked":
        from . import trace
        from .window import WindowError
        _check(a, ["since", "until", "limit"])
        try:
            return trace.asked(relic.parts.root, _str(a, "since") or ("1d" if not a.get("until") else None), _str(a, "until"), min(_int(a, "limit", 1) or 50, 500))
        except WindowError as ex:
            raise UsageError(str(ex))
    if name == "relic_rule":
        from . import rules
        _check(a, ["phrase", "rule", "window", "forbids", "since", "until", "retired_at"])
        fb = a.get("forbids") or []
        ra = a.get("retired_at") or {}
        if not isinstance(fb, list) or not all(isinstance(x, str) for x in fb):
            raise UsageError("forbids: a list of strings")
        if not isinstance(ra, dict) or not all(isinstance(v, str) for v in ra.values()):
            raise UsageError("retired_at: {term: date}")
        return rules.rule(relic.parts.root, _str(a, "phrase") or "", fb, _str(a, "since"), _str(a, "until"), retired_at=ra,
                          rule_id=_str(a, "rule"), window=_int(a, "window", 1) or 90)
    if name == "relic_rule_event":
        from . import ruleevents
        _check(a, ["rule", "text", "goal", "how", "found", "supersedes", "binds", "why", "phrase", "forbids", "retired_at"])
        root = relic.parts.root
        if not a.get("text"):   # read: one rule's chain, or the rules that have one
            return ruleevents.chain(root, (_str(a, "rule") or "").strip().lower()) if a.get("rule") else {"rules": ruleevents.listing(root)}
        def thinking(sid: str) -> int | None:
            try:
                return int(relic.session(sid)["counts"].get("thinking") or 0)
            except (NotFound, UsageError):
                return None
        with ruleevents.LOCK:   # two events at once would both follow the same one
            return ruleevents.event(root, _str(a, "rule") or "", _str(a, "text") or "", _str(a, "goal"), _str(a, "how"), _str(a, "found"),
                                    _str(a, "supersedes"), a.get("binds"), _str(a, "why"), _str(a, "phrase"), a.get("forbids"),
                                    a.get("retired_at"), door, thinking)
    if name == "relic_searched":
        from . import trace
        from .window import WindowError
        _check(a, ["query", "link", "since", "until", "limit"])
        try:
            return trace.searched(relic.parts.root, _str(a, "query"), _str(a, "link"), _str(a, "since"), _str(a, "until"),
                                  min(_int(a, "limit", 1) or 20, 200))
        except WindowError as ex:
            raise UsageError(str(ex))
    if name == "relic_found":
        from . import trace
        _check(a, ["parent", "goal", "how", "found", "links"])
        for k in ("parent", "goal", "how", "found"):
            _str(a, k)
        if not a.get("parent") or not a.get("goal") or not a.get("found"):
            raise UsageError("relic_found needs parent (a trace.id), goal and found")
        links = a.get("links") or []
        if not isinstance(links, list) or not all(isinstance(x, str) for x in links):
            raise UsageError("links must be a list of strings")
        ch = trace.chain(relic.parts.root, str(a["parent"]))
        if "error" in ch:
            raise NotFound(ch["error"])
        return {"noted": True, "root": ch["root"], "searches": ch["searches"], "opened": ch["opened"], "steps": len(ch["steps"]) + 1}
    if "parent" in a:   # the trace link is the hub's (api.logged), not the tool's
        _str(a, "parent")
        a = {k: v for k, v in a.items() if k != "parent"}
    if name == "relic_trace":
        from . import trace
        _check(a, ["id", "limit"])
        rid = _str(a, "id")
        if rid:
            out = trace.chain(relic.parts.root, rid)
            if "error" in out:
                raise NotFound(out["error"])
            return out
        return {"chains": trace.chains(relic.parts.root, min(_int(a, "limit", 1) or 30, 200))}
    if name == "relic_saved":
        from . import trace
        _check(a, ["action", "id", "from", "query", "args", "every", "name"])
        act = _str(a, "action") or "list"
        if act == "add":
            if a.get("args") is not None and not isinstance(a["args"], dict):
                raise UsageError("args must be an object")
            return trace.save(relic.parts.root, _str(a, "from"), _str(a, "query"), a.get("args"), _int(a, "every", 5) or 60, _str(a, "name"), door)
        if act == "remove":
            return trace.remove(relic.parts.root, _str(a, "id") or "")
        if act != "list":
            raise UsageError("action is list | add | remove")
        return {"saved": trace.public(trace.saved(relic.parts.root))}
    if name == "relic_search":
        _check(a, list(SEARCH_PROPS))
        vec = a.get("vector")
        if ("model" in a or vec is not None) and not a.get("semantic"):
            raise UsageError("model and vector only apply with semantic")
        if vec is not None and (not isinstance(vec, list) or not vec or not all(isinstance(x, (int, float)) for x in vec)):
            raise UsageError("vector must be a non-empty list of numbers")
        note = None
        if a.get("semantic") and vec is None:   # the hub embeds nothing: no vector, answer by keyword and say so
            note = "semantic needs the query embedded by the client (relic5 mcp on a Mac adds `vector`): these are keyword hits"
        r = relic.search(_str(a, "query"), since=_str(a, "since"), until=_str(a, "until"), horizon=_str(a, "horizon"),
                         repo=_str(a, "repo"), session=_str(a, "session"), role=_str(a, "role"), tier=_str(a, "tier"),
                         with_=_str(a, "with"), limit=min(_int(a, "limit", 1) or DEFAULT_LIMIT, 100), cursor=_str(a, "cursor"),
                         vector=vec, model=_str(a, "model") if vec is not None else None,
                         hybrid=bool(a.get("hybrid")) and vec is not None, sort=_str(a, "sort"), cwd=_str(a, "cwd"), branch=_str(a, "branch"), title=_str(a, "title"),
                         via=_str(a, "via"), chat=_str(a, "chat"), from_user=_str(a, "from_user"), home=_str(a, "home"),
                         recency=_num(a, "recency"),
                         min_chars=_int(a, "min_chars") if vec is not None else None)
        if note:   # keep the search's own note (older hits) after this one; never overwrite it (regression of #20)
            r = r | {"note": note + (f" · {r['note']}" if r.get("note") else "")}
        return r
    if name == "relic_show":
        _check(a, ["id", "seq", "before", "after", "nearest"])
        before, after = _int(a, "before"), _int(a, "after")
        return relic.show(_str(a, "id"), seq=_int(a, "seq"), before=min(2 if before is None else before, 50),
                          after=min(2 if after is None else after, 50), nearest=a.get("nearest") is True)
    if name == "relic_sessions":
        _check(a, ["repo", "since", "until", "limit", "via", "chat", "from_user", "by_repo", "home", "engine", "machine", "with_children", "automatic"])
        return relic.sessions(repo=_str(a, "repo"), since=_str(a, "since"), until=_str(a, "until"), limit=min(_int(a, "limit") or DEFAULT_LIMIT, 500),
                              via=_str(a, "via"), chat=_str(a, "chat"), from_user=_str(a, "from_user"), by_repo=a.get("by_repo") is True,
                              home=_str(a, "home"), engine=_str(a, "engine"), machine=_str(a, "machine"),
                              with_children=a.get("with_children") is True, automatic=a.get("automatic") is True)
    if name == "relic_session":
        _check(a, ["id"])
        return relic.session(_str(a, "id"))
    if name == "relic_conversation":
        from .recap import conversation
        _check(a, ["id", "offset", "limit", "role", "since", "until", "tools", "max_chars", "max_message_chars", "fold_tools"])
        lim, mc, mm = _int(a, "limit", 1), _int(a, "max_chars", 0), _int(a, "max_message_chars", 0)
        return conversation(relic, _str(a, "id") or "", offset=_int(a, "offset") or 0, limit=min(lim or 200, 1000),
                            tools=a.get("tools") is True, role=_str(a, "role"), since=_str(a, "since"), until=_str(a, "until"),
                            max_chars=(0 if mm == 0 and lim == 1 else CONV_CHARS) if mc is None else mc,   # default budget, except a whole re-read
                            max_message_chars=CONV_MESSAGE_CHARS if mm is None else mm,
                            fold_tools=a.get("fold_tools") is not False)
    if name == "relic_handoff":
        from .recap import handoff
        _check(a, ["id", "user_only"])
        return handoff(relic, _str(a, "id") or "", user_only=a.get("user_only") is True)
    if name == "relic_recap":
        from .recap import recap
        _check(a, ["id", "limit"])
        lim = _int(a, "limit")
        return recap(relic, _str(a, "id") or "", 20 if lim is None else min(lim, 2000))
    if name == "relic_chain":
        from . import timetravel
        _check(a, ["id", "before", "after", "scope", "gap_hours"])
        gh = a.get("gap_hours", 6)
        if isinstance(gh, str):   # a GET query string (/api/chain?gap_hours=12)
            try:
                gh = float(gh)
            except ValueError:
                raise UsageError("gap_hours must be a number >= 0")
        if isinstance(gh, bool) or not isinstance(gh, (int, float)) or gh < 0:
            raise UsageError("gap_hours must be a number >= 0")
        b, f = _int(a, "before"), _int(a, "after")
        return timetravel.chain(relic, _str(a, "id") or "", 3 if b is None else min(b, 50), 3 if f is None else min(f, 50),
                                _str(a, "scope") or "auto", float(gh))
    if name == "relic_context":
        from . import context
        _check(a, ["project", "days", "limit"])
        d, lim = _int(a, "days"), _int(a, "limit", 1)
        return context.context(relic, _str(a, "project") or "", context.DAYS if d is None else min(d, 3650),
                               context.LIMIT if lim is None else min(lim, 20))
    if name == "relic_at":
        from . import timetravel
        _check(a, ["moment", "span", "limit"])
        return timetravel.at(relic, _str(a, "moment") or "", _str(a, "span") or "30m", min(_int(a, "limit", 1) or 30, 200))
    if name == "relic_arc":
        from . import timetravel
        _check(a, ["words", "since", "until", "cap"])
        return timetravel.arc(relic, _str(a, "words") or "", _str(a, "since"), _str(a, "until"), min(_int(a, "cap", 10) or 3000, 20000))
    if name == "relic_hours":
        import time as _time
        from . import ravens
        _check(a, ["date", "hour"])
        try:
            return ravens.brief(relic, _str(a, "date") or _time.strftime("%Y-%m-%d", _time.gmtime(_time.time() + 7 * 3600)), _str(a, "hour"))
        except ValueError as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_month":
        from . import ravens
        _check(a, ["month"])
        try:
            return ravens.months(relic, _str(a, "month"))
        except ValueError as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_activity":
        from . import activity
        _check(a, ["by", "group", "since", "until", "role", "project", "machine", "top", "stream"])
        try:
            return activity.activity(relic, _str(a, "by") or "day", _str(a, "group") or "none", _str(a, "since"), _str(a, "until"),
                                     _str(a, "role"), _str(a, "project"), _str(a, "machine"), min(_int(a, "top", 1) or 12, 50),
                                     _str(a, "stream") or "text")
        except ValueError as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_usage":
        from . import activity
        _check(a, ["by", "group", "since", "until"])
        try:
            return activity.usage(relic, _str(a, "by") or "month", _str(a, "group") or "engine", _str(a, "since"), _str(a, "until"))
        except ValueError as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_files":
        from . import activity
        _check(a, ["since", "until", "project", "contains", "top"])
        return activity.files(relic, _str(a, "since"), _str(a, "until"), _str(a, "project"), _str(a, "contains"),
                              min(_int(a, "top", 1) or 30, 500))
    if name == "relic_skills":
        from . import skills
        _check(a, ["since", "until", "project", "machine", "contains", "top", "sessions", "session", "all", "auto", "ai", "drift"])
        for k in ("sessions", "all", "auto", "ai", "drift"):
            if a.get(k) is not None and not isinstance(a[k], bool):
                raise UsageError(f"{k} must be true or false")
        return skills.skills(relic, _str(a, "since"), _str(a, "until"), _str(a, "project"), _str(a, "machine"), _str(a, "contains"),
                             min(_int(a, "top", 1) or 30, 1000), bool(a.get("sessions")), _str(a, "session"),
                             bool(a.get("all")), bool(a.get("auto")), bool(a.get("ai")), bool(a.get("drift")))
    if name == "relic_team":
        from . import family
        _check(a, ["days"])
        return family.team(relic, max(7, min(_int(a, "days", 1) or 90, 400)))
    if name == "relic_oracles":
        from . import oracles
        _check(a, ["name"])
        nm = _str(a, "name")
        if not nm:
            return oracles.listing(relic)
        out = oracles.portrait(relic, nm)
        if "error" in out:
            raise NotFound(str(out["error"]))
        return out
    if name == "relic_readings":
        from . import readings
        _check(a, ["since", "until", "grain", "model", "q", "limit", "offset", "kind"])
        try:
            return readings.readings(relic.parts.root, since=_str(a, "since"), until=_str(a, "until"), grain=_str(a, "grain"),
                                     model=_str(a, "model"), q=_str(a, "q"), limit=min(_int(a, "limit", 1) or 50, 500),
                                     offset=_int(a, "offset") or 0, kind=_str(a, "kind"))
        except ValueError as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_artifact_put":
        from . import artifacts
        _check(a, ["oracle", "title", "filename", "ext", "data", "text", "note", "prompt", "session"])
        for k in ("oracle", "title", "filename", "ext", "data", "text", "note", "prompt", "session"):
            _str(a, k)
        return artifacts.put_b64(relic.parts.root, a, door)
    if name == "relic_artifacts":
        from . import artifacts
        _check(a, ["oracle", "limit"])
        return artifacts.listing(relic.parts.root, _str(a, "oracle"), min(_int(a, "limit", 1) or 100, 500))
    if name == "relic_homes":
        _check(a, [])
        return relic.homes()
    if name == "relic_hub_memory":
        from . import hubmem
        _check(a, ["set", "persist"])
        if a.get("persist") is not None and not isinstance(a["persist"], bool):
            raise UsageError("persist must be true or false")
        if not _str(a, "set"):
            return hubmem.status(relic.con)
        try:
            return hubmem.change(relic.con, _str(a, "set") or "", door, a.get("persist") is not False)
        except (PermissionError, ValueError) as ex:
            raise UsageError(str(ex)) from ex
    if name == "relic_status":
        _check(a, [])
        return {"you": door, **status(relic.parts.root)}
    raise UsageError(f"unknown tool {json.dumps(name)}")


def call_tool(relic: Relic5, name: str, args: object, door: str | None = None) -> ToolReply:
    """-> (ok, data | (kind, error))."""
    if name in UNAVAILABLE:
        return False, ("unavailable", UNAVAILABLE[name])
    if not isinstance(args, dict):
        return False, ("usage", "arguments must be an object")
    try:
        return True, run_tool(relic, name, args, door)
    except UsageError as ex:
        return False, ("usage", str(ex))
    except NotFound as ex:
        return False, ("not_found", str(ex))
    except Exception as ex:   # the caller sees it as a failed tool, the server stays up
        return False, ("failed", f"{type(ex).__name__}: {ex}")


def _ok(i: object, result: Json) -> Json:
    return {"jsonrpc": "2.0", "id": i, "result": result}


def _err(i: object, code: int, message: str) -> Json:
    return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": message}}


def _public_tools() -> list[Json]:
    """TOOLS as the public door sees them: no "discord" in any `with` (discord.py; Nat, 2026-10-26)."""
    out: list[Json] = json.loads(json.dumps(TOOLS))
    for t in out:
        w = t.get("inputSchema", {}).get("properties", {}).get("with")
        if w:
            w["enum"] = [x for x in w.get("enum", []) if x != "discord"]
            w["description"] = w["description"].split("; discord = ")[0]
    return out


def handle(relic: Relic5, msg: object, door: str | None = None, call: ToolCall | None = None) -> Json | None:
    """One JSON-RPC message -> its reply, or None for a notification."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    note, i, method, params = "id" not in msg, msg.get("id"), msg["method"], msg.get("params") or {}
    if method == "initialize":
        want = params.get("protocolVersion")
        return _ok(i, {"protocolVersion": want if want in SUPPORTED else SUPPORTED[0],
                       "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if method == "ping":
        return None if note else _ok(i, {})
    if method == "tools/list":
        from .discord import PUBLIC
        return _ok(i, {"tools": _public_tools() if PUBLIC.get() else TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return _err(i, -32602, "tools/call needs params.name")
        if name not in {t["name"] for t in TOOLS} and name not in UNAVAILABLE:
            return _err(i, -32602, f"unknown tool {json.dumps(name)}")
        ok, r = (call or call_tool)(relic, name, params.get("arguments") or {}, door)
        if ok:
            return _ok(i, {"content": [{"type": "text", "text": json.dumps(r, ensure_ascii=False, default=str)}]})
        return _ok(i, {"isError": True, "content": [{"type": "text", "text": r[1]}]})
    return None if note else _err(i, -32601, f"method not found: {method}")
