# IMPORT: feeding the hub by hand

Nat, 2026-10-26: "remove all auto run", then "we just do manual", then "go fully manual, no auto import".
No machine feeds the relic5 hub by itself any more: m5's LaunchAgent is retired, white's `relic-chain.timer` is
disabled and mba's `studio.soulbrews.relic-chain` is booted out (relic4-scan, `docs/MANUAL.md` there). An import runs
when someone runs it, so the hub does not warn about an old push: `push_age_s` just says how old it is.

## Run one

```sh
relic5 import                      # the Rust CLI (docs/CLI.md); `relic5-import` still works and calls it
```

Once per machine: `echo m5 > ~/.config/relic5/machine` (the same file `relic5-push` reads), and `just cli` (docs/CLI.md). `RELIC5_MACHINE=…` still overrides the file.

`relic5 import` is part of the Rust CLI (`cli/src/import.rs`). Until 2026-10-26 it was `bin/relic5-import`, a Bun
script; that name is now a two-line shim to `relic5 import`.
The machine name is required (no hostname fallback): it is the name the hub files the rows under. A wrong name puts the rows under
another machine (that happened once, see `m5-nat` in docs/RETIRED.md). `RELIC5_HUB_URL` defaults to white
(`http://white.follow-rankine.ts.net:8795`).

## What it does

relic-chain's steps, once, with one push:

| step | command | what it does |
|---|---|---|
| scan | `relic-scan run` | finds every agent home, parses new and grown transcripts, writes `~/.relic-scan/meta` and the map. Draws its own RELIC·SCAN box on the terminal; the import reads the run's summary from the last `job: "index"` line of `~/.relic-scan/_scans.jsonl` |
| extract | `relic-extract run` | cuts the new rows into chunks. Its `after` hook is not used: on m5 it is commented out in `~/.arra/relic.toml` (old line kept there, backup `relic.toml.bak-20261026-after`) |
| push | `bin/relic5-push` | sends this machine's parts to white (only changed months move), without the sessions on its skip list (below) |
| index | on the hub: `relic5 index --wait` | the hub takes the push into its index, so the sync below sees it at once. The hub is named in one place, `RELIC5_HUB_SSH` or `~/.config/relic5/hub-ssh` (no built-in hub: without it the import stops). When that names this machine (or the hub's `/api/status` says `hub_machine` is this machine), push and index run here, no ssh; otherwise over ssh with the hub's checkout, or the command in `RELIC5_HUB_INDEX` when set |
| embed | `relic5 embed --limit 20000` | vectors for chunks that have none, on the ANE. AC power only; skipped on battery |
| sync | `relic-extract status --json` against `/api/status` | waits (up to 3 minutes) until, for each of text, thinking and tools, the hub holds at least what this run pushed and at most what this machine holds now (another pass may cut more beside this one). A stream that reports `error` never matches |

Every stage shows a spinner and its time, then `✓` or `✗ rc=N` with its last line. The run ends with one
RELIC5·IMPORT box: the hub's counts for this machine, the scan and cut figures, when it pushed, the newest row and
how far behind it is, and SYNC OK or MISMATCH. The border is amber when a stage failed or the counts disagree.
Every stage's output is appended to `~/Library/Logs/relic-chain.log` (or `RELIC_CHAIN_LOG`) in relic-chain's line format
(`chain start (m5)`, `run: scan …`, `run: done in Ns`, `… part(s) cut …`, `chain end`, `SYNC OK …`), so
`relic-scan ops` shows a manual import as a pass. The SYNC verdict is also written straight to the hub
(`parts/<machine>/_sync.json`, the file `relic5-push` fills from the log): it comes after the push, and with no loop
there is no next pass to carry it.

On m5, run a pass as `relic5 import`, not `~/.local/bin/relic-chain`. m5's relic-extract `after` hook is off, so
relic-chain there pushes without indexing, and the hub warns "parts newer than its manifest" until `relic5 index`
runs on white (seen 2026-10-26 08:19).

Exit code: 0 when every stage ran and the sync agreed; 1 when a stage failed; otherwise the sync result.

## Keep a session at home: the skip list

Some sessions should not leave the machine they were written on. Name them on that machine, one a line, in
`~/.config/relic5/skip-sessions` (`RELIC5_SKIP_FILE`): the session's id, or its first 8 or more characters. A `#` begins a
remark. There is no such file by default. Then ask before you send:

```sh
echo '1234abcd   # a remark for yourself' >> ~/.config/relic5/skip-sessions
bin/relic5-push -n | grep -A1 'skip list'
```

```
skip list      ids=1 unmatched=0 sessions=14 text=310 thinking=22 tools=871 notes=2 readings=0
hub keeps      text=280 tools=800 sessions=12 (from before they were listed, in m5-kept-import)
```

That is what stays here, and what the hub has of it from earlier. From now on `relic5-push`, and so `relic5 import`, sends
nothing of that session and of every session under it (subagents, and theirs):

- its rows in `text`, `thinking` and `tools`, and exact copies of them in other sessions: a fork takes its parent's messages
  along. The push names such a session. What is new in a fork is its own: list the fork too if that should stay;
- its rows in the session table: title, folder, times;
- its session readings, and the readings of each stretch of time in which it wrote something;
- the memory notes it wrote (`originSessionId`), and a `MEMORY.md` that has a line about one.

`relic5-push` sees to it (`src/relic5/skiplist.py`), so it does not matter which `relic-scan` and `relic-extract` made the
parts, or that they were cut before you listed the session. On this machine everything stays as it is. The import box says
how many sessions and rows stayed here, `relic5 status` too (`versions.<machine>.skipped`: numbers, no ids). The ids do go to
the hub inside the question what it has of them; it keeps no list of them.

**What the hub has already stays there.** A month is one file, and the push replaces it by one without these rows. Before
that the hub puts the rows it has of them into a folder of its own, `parts/<machine>-kept-import/`. It makes that folder
from its own copy; nothing is sent for it. So a search finds what it found before, and nothing newer of the session arrives.
Whether those rows go too is a decision for you. If they should, on the hub:

```sh
cd ~/relic5 && mkdir -p attic && mv parts/m5-kept-import attic/     # its readings, if there are any: readings/m5-kept-import.jsonl, readings/sessions/...
relic5 index --wait
```

Its memory notes are single files there (`parts/<machine>/memory/`). The vectors, older generations of the index, the logs of
searches, and every backup, mirror and offsite copy from before still hold what they held.

**When it is not sure, it sends nothing at all.** A list that cannot be read, or that `RELIC5_SKIP_FILE` names and that is not
there, a line that is no session id, an id that names more than 20 sessions, no python with DuckDB here or on the hub, no
session table, an `s3://` hub: the push stops and says why. An id that names nothing here is no such case: its transcript may
be gone, or the same list serves several machines. The push and the import box say it every time, since it may also be a
typing error.

**What the list does not cover:**

- Another machine or login with a copy of the transcript: each one that pushes needs the list too.
- A session that a listed one started or prompted by a command (`claude -p`, `codex exec`, an agent in another pane). It has an
  id of its own, and nothing in it says who began it. List it as well.
- What others wrote about it: a session that read it, or searched for it, has that text in its own rows. So do commit
  messages, vault notes and memory notes of other sessions, and a memory note that does not say which session wrote it.
- The other ways out of a machine: `relic-scan`'s S3 export, and relic-extract's readings, which give sessions to a model on
  another computer. Neither reads this list.
- `relic-chain`. Its SYNC check does not know the list and will say MISMATCH: use `relic5 import` on a machine that has one.

To send a session after all, take its line out. The next push sends its months whole again.

## Is the hub current?

```sh
curl -s http://white.follow-rankine.ts.net:8795/api/status \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['freshness']['machines']['m5'])"
```

`pushed_at` is the last import; `newest_ts` is the newest row the hub holds; `lag_s` is the gap between them. `state` is
what the hub makes of it: a fresh MISMATCH is red, an old one is `stale`, and a machine marked as occasional is `away`, not
late (docs/MACHINES.md, also: how to add, mark and retire a machine).
The MCP tool `relic_status` shows the same per machine.

## After an m5 reboot

1. Log in, open herdr.
2. `~/relic5-reboot-test/m5-start.sh`: brings back the herdr sessions (neo, laris-co, arkkra, phd). It does not
   import.
3. `relic5 import` when the hub should catch up.

The autostarts that used to do this, and everything else that started by itself on m5, are recorded in
docs/RETIRED.md (2026-10-26).

## Who owns what

The import only calls the other two tools; changes to them go to their repos (relic4-scan `docs/TALK.md`):

- `relic-scan run` and `_scans.jsonl`: relic4-scan.
- `relic-extract run` and `status --json` (relic-extract#45): relic-extract.
- `relic5 import` (`cli/`), `bin/relic5-push` and the hub's `/api/status`: relic5.
