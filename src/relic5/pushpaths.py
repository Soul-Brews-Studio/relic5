"""pushpaths.py: the paths `bin/relic5-push` may put on a hub, declared (issue #356).

Wake keeps a declared table of what may leave each machine; this is relic5's. Everything a push sends lands under the
hub's data dir at one of these patterns, and `tests/test_pushpaths.py` fails when a push produces a file that matches
none, or when the script names a destination that is not declared here. Add a line here, in the same change that
teaches the script a new thing to send, and say so in the README's Privacy section.

Patterns are relative to the hub's data dir (`~/relic5` by default; the push's DEST is its `parts` folder). `*` is one
path segment's characters, `**` any number of segments, `{machine}` the machine's name. Nothing outside this list is
sent: not settings.json, .env*, *.pem, ~/.ssh, ~/.claude/.credentials*, the browser or any database. Of what the list
allows, the sessions named in ~/.config/relic5/skip-sessions stay behind (skiplist.py), and with skip-folders or
only-folders beside it whole folders, with all that is of them (folders.py).
"""
import re

# (pattern, what it is, where it comes from)
PUSH_PATHS: "tuple[tuple[str, str, str], ...]" = (
    ("parts/{machine}/text/*.parquet", "what the user and the assistant wrote, in chunks", "~/.relic-extract/text"),
    ("parts/{machine}/thinking/*.parquet", "the assistant's reasoning blocks", "~/.relic-extract/thinking"),
    ("parts/{machine}/tools/*.parquet", "tool calls and tool results", "~/.relic-extract/tools"),
    ("parts/{machine}/vault/*.parquet", "markdown notes of the machine's psi vaults", "~/.relic-extract/vault"),
    ("parts/{machine}/meta/sessions.parquet", "one row per session", "~/.relic-scan/meta"),
    ("parts/{machine}/meta/months.json", "per-month manifest", "~/.relic-scan/meta"),
    ("parts/{machine}/meta/vaults.json", "what each vault id means", "~/.relic-scan/meta"),
    ("parts/{machine}/meta/lineage.json", "the oracle family's lineage scan (mother-oracle machine only)", "ghq mother-oracle"),
    ("parts/{machine}/meta/receipts.json", "sha256 and size of each sealed part", "computed"),
    ("parts/{machine}/memory/*/*/memory/*.md", "Claude Code memory notes", "~/.claude*/projects/*/memory"),
    ("parts/{machine}/config/**", "CLAUDE.md, AGENTS.md, SKILL.md that pass the key-shaped check, and _files.json", "staged copy"),
    ("parts/{machine}/git/**/*.log", "commit metadata and messages of the repos in `ghq list`", "~/.cache/relic5/git"),
    ("parts/{machine}/discord/*.jsonl.gz", "text of verified Discord backups (never on the public MCP)", "~/.cache/relic5/discord"),
    ("parts/{machine}/_versions.json", "tool versions on this machine", "computed"),
    ("parts/{machine}/_sync.json", "the newest SYNC line of the relic-chain log", "relic-chain log"),
    ("logs/jobs.jsonl", "push job events: machine, state, counts, no content", "computed"),
    ("logs/jobs.jsonl.d/*", "the same job events, one object each (S3 hubs)", "computed"),
    ("readings/{machine}.jsonl", "what the models made of each window", "~/.relic-extract/report"),
    ("readings/sessions/{machine}.jsonl", "one reading per session", "~/.relic-extract/report"),
    # made on the hub from what it already had, when a session is put on the skip list (skiplist.py): nothing of it is sent
    ("parts/{machine}-kept-import/**", "rows of a skipped session from before it was listed", "the hub's own copy"),
    ("readings/{machine}-kept-import.jsonl", "readings of the same", "the hub's own copy"),
    ("readings/sessions/{machine}-kept-import.jsonl", "readings of the same", "the hub's own copy"),
)

STREAMS = ("text", "thinking", "tools", "vault")   # the folders of ~/.relic-extract push may read


def _rx(pattern: str, machine: str) -> "re.Pattern[str]":
    out = ""
    for tok in re.split(r"(\*\*|\*)", pattern.replace("{machine}", machine)):
        out += ".+" if tok == "**" else "[^/]+" if tok == "*" else re.escape(tok)
    return re.compile(out + r"\Z")


def allowed(rel: str, machine: str) -> bool:
    """Is this path (relative to the hub's data dir) one a push may create?"""
    return any(_rx(p, machine).match(rel) for p, _, _ in PUSH_PATHS)
