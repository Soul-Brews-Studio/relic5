# PARTS: what the hub reads

The hub does not read transcripts. It reads **parts**: parquet files of text already cut into chunks, one folder per
machine. On the owner's machines `relic-scan` and `relic-extract` write them; neither is needed by the hub itself.
Any program that writes the files below feeds a hub (issues #277, #286). `tests/test_parts_contract.py` builds a hub
from exactly these columns and searches it, so this page cannot drift from the code without a failing test.

## Layout

```
<root>/parts/<machine>/text/YYYY-MM.parquet       what the user and the assistant wrote
<root>/parts/<machine>/thinking/YYYY-MM.parquet   the assistant's reasoning blocks
<root>/parts/<machine>/tools/YYYY-MM.parquet      tool calls and tool results
<root>/parts/<machine>/meta/sessions.parquet      one row per session (optional, see below)
<root>/parts/<machine>/vault/notes.parquet        markdown notes (optional; the three streams' columns plus `title`)
```

- `<machine>` matches `^[a-z0-9-]+$`. A name ending in `-import` is treated as an import, not a live machine
  (`<machine>-kept-import`: what the hub had of a session that stays at home now, docs/IMPORT.md).
- A file name is a month, `YYYY-MM`, or `undated` for rows with no time. The month is the **Bangkok** month
  (UTC+7) of the row's `ts`; `relic5 index` seals every month before the current Bangkok month.
- Write a file under a temporary name and rename it. Names starting with `.` and names not ending in `.parquet` are ignored.
- Only `text` is required. A hub with no `thinking` or `tools` files simply has nothing in those layers.

## Columns of a stream file

All three streams share one schema. Every column must exist; the ones marked "may be null" can hold nulls.

| column | type | meaning |
|---|---|---|
| `msgkey` | VARCHAR | The message's id. The same message must get the same `msgkey` on every machine that holds it: the hub folds rows on (`msgkey`, `chunk`) and lists the machines that sent each one. `relic-extract` uses the md5 of the transcript record's raw JSON; any stable hash of the source record works. |
| `chunk` | BIGINT | 0 for the first chunk of a message, then 1, 2, ... A message that fits one chunk has only chunk 0. The hub does not cut text; choose a size your search results read well at (the owner's extractor cuts at about 2,000 characters). |
| `key` | VARCHAR | A hash of this chunk's **text**. Vectors are stored by `key`, so two chunks with the same text share one vector. `relic-extract` uses blake2b-128 as hex. May be null if you never embed. |
| `month` | VARCHAR | `YYYY-MM` (Bangkok) or `undated`. May be null: the hub then takes the first 7 characters of `ts_th`. |
| `sid` | VARCHAR | The session id (Claude Code's or Codex's own). Search results group and open by it. |
| `ts` | VARCHAR | UTC time, `YYYY-MM-DDTHH:MM:SS.mmmZ`. Rows are ordered by this string. May be null in `undated`. |
| `ts_th` | VARCHAR | The same instant in Bangkok time, `YYYY-MM-DDTHH:MM:SS.mmm+07:00`. Day and hour views read it. |
| `engine` | VARCHAR | `claude` or `codex`: which agent wrote the transcript. |
| `role` | VARCHAR | `user` or `assistant` in `text`; `assistant` in `thinking`; your own label in `tools`. Session names and counters read `user` and `assistant`. |
| `type` | VARCHAR | The record type in the transcript. Shown, not searched. May be null. |
| `kind` | VARCHAR | In `tools`: `call` or `result`. May be null elsewhere. |
| `name` | VARCHAR | In `tools`: the tool's name. May be null elsewhere. |
| `cat` | VARCHAR | A category for the session's folder (the owner's extractor writes the oracle or project name). Shown as the tenant. May be null. |
| `text` | VARCHAR | The chunk. Rows with null or empty text are dropped by the index. |

Two optional columns, read only when present: `src_path` (the transcript's path, from which the hub derives the
agent home it was written in) and `src_agent`.

Secrets: the hub indexes what it is given. Redact tokens and keys **before** writing a part; nothing downstream does (`bin/relic5-push` only warns, or with `RELIC5_PUSH_SECRETS=refuse` stops; README, Privacy).

## `meta/sessions.parquet` (optional)

Without it, search and show still work; the Sessions pages, `repo` and `tier` filters, and resume commands do not.

| column | type | meaning |
|---|---|---|
| `sid` | VARCHAR | session id, as in the streams |
| `base` | VARCHAR | the transcript's file name |
| `tier` | VARCHAR | `main`, or `subagent` for a session another one started |
| `parent_sid` | VARCHAR | the starting session of a subagent, else null |
| `engine` | VARCHAR | `claude` or `codex` |
| `proj` | VARCHAR | the project folder name (`-opt-Code-github-com-org-repo`); the `repo` filter matches it |
| `cat` | VARCHAR | category, as in the streams |
| `first_ts`, `last_ts` | VARCHAR | UTC times of the first and last row |
| `n_rows` | BIGINT | rows in the session |
| `months` | VARCHAR[] | the months the session has rows in |
| `text_rows`, `text_msgs`, `user_text`, `assistant_text`, `thinking`, `tool_calls`, `tool_results`, `tool_errors` | BIGINT | counters; may be absent |

Read when present: `cwd`, `title`, `branch`, `version` (the resume command and titles use them).

Several machines may have the same session. The hub then shows one of the rows, everywhere: `main` before `subagent`, a
machine's own before an import's (`*-import`), one that still has the transcript before one that does not (`copies` = 0),
then the one that goes furthest (`last_ts`, then `n_rows`); the machine's name decides only between equal ones. That
machine is the session's `home`, so a session that moved is listed where it goes on. Search reads the messages of every copy.

## A minimal extractor

```python
import duckdb, hashlib, json

rows = []
for line in open("session.jsonl"):                      # one Claude Code transcript
    r = json.loads(line)
    msg = r.get("message") or {}
    if r.get("type") not in ("user", "assistant") or not isinstance(msg.get("content"), str):
        continue
    text, ts = msg["content"], r["timestamp"]           # redact secrets here
    rows.append((hashlib.blake2b(text.encode(), digest_size=16).hexdigest(), hashlib.md5(line.encode()).hexdigest(),
                 0, r["sessionId"], ts, "claude", r["type"], r["type"], None, None, "myproject", text))
con = duckdb.connect()
con.execute("CREATE TABLE t(key VARCHAR, msgkey VARCHAR, chunk BIGINT, sid VARCHAR, ts VARCHAR, engine VARCHAR,"
            " role VARCHAR, type VARCHAR, kind VARCHAR, name VARCHAR, cat VARCHAR, text VARCHAR)")
con.executemany("INSERT INTO t VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
con.execute("""COPY (SELECT *, strftime(ts::TIMESTAMPTZ AT TIME ZONE 'Asia/Bangkok', '%Y-%m-%dT%H:%M:%S.%g+07:00') AS ts_th,
               strftime(ts::TIMESTAMPTZ AT TIME ZONE 'Asia/Bangkok', '%Y-%m') AS month FROM t)
               TO 'parts/mymac/text/2026-12.parquet' (FORMAT parquet)""")
```

One file holds one month: split the rows by `month` before writing. Then `relic5 index --root <root>` and
`relic5 search <words> --root <root>`. [SELF-HOSTING.md](SELF-HOSTING.md) has the rest.
