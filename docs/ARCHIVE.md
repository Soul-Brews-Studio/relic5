# Archiving sealed months of ~/.claude/projects (#367)

Claude Code never deletes its transcripts (`cleanupPeriodDays` is huge), so `~/.claude/projects` only grows and
relic-scan walks all of it on every run. Once a month is sealed and reconciled on the hub, the raw `.jsonl` files of that
month are a second copy of what the parts already hold. `relic5 archive` packs them and moves them out of the walk.
Opt in, per machine. Nothing is ever deleted by relic5.

## Commands

```
relic5 archive [--dry-run] [YYYY-MM ...]   what would move and how big (the default; changes nothing)
relic5 archive --apply [YYYY-MM ...]       pack, verify, move (only on a machine that opted in)
relic5 unarchive <session>                 put one session's file back
```

Opt in by writing `~/.config/relic5/archive.json`:

```json
{"apply": true}
```

Without it `--apply` refuses (exit 2) and changes nothing. It also refuses on an index that a relic-scan before v26.12.24-alpha.922
wrote: that one drops the row of a session (title, folder, branch) when its file moves away. Other keys, all optional: `projects`
(`~/.claude/projects`), `scan` (relic-scan's out dir, `~/.relic-scan`), `archive` (`~/.relic5-archive`), `reconciled`
(a directory of `<YYYY-MM>.json` seal-day records; default `<store root>/index/_seals/days`).

## What is eligible

A month, when relic-scan sealed it (`meta/months.json`) **and** its seal-day record holds this machine's seal: the
record (`index/_seals/days/<month>.json`, written by `relic5 seal-day` on the hub; a machine that is not the hub copies
that folder over and points `reconciled` at it) must have an entry for this machine (RELIC5_MACHINE, else
`~/.config/relic5/machine`, else the short hostname; or the `machine` key) whose `sealed_keys` equals the local
`months.json`, or whose latest amendment ends (`sealed_to`) at it. A record without this machine, or a month resealed
since, stays and the dry run says why. The
current month is never touched.

A file, when all hold: its last write (Bangkok month) is that month; relic-scan read all of it (`_state.tsv`: size and
offset equal the size now); its mtime is before the seal time. A file relic-scan never read, one that grew since, or one
written after the seal stays, and the dry run counts each reason. A session put back with `unarchive` is not archived
again (the manifest's `restored` list), and `unarchive` also finds held copies of a run that died mid-move.

## Order of work (per month)

1. Pack the files into `~/.relic5-archive/<YYYY-MM>.tar.zst.part`, hashing each member as it is read (a file that
   changes while read is left out). A second run for the same month writes `<YYYY-MM>-2.tar.zst`.
2. Verify the `.part`: list it, take its sha256, and test-extract every member against its sha256. A failure renames
   it `.failed`, moves nothing, exits 1.
3. Rename it to `.tar.zst` and write `<YYYY-MM>.json` (archive sha256, the seal time, every member's size, mtime and
   sha256).
4. Per file: check (size, mtime) again right now; unchanged: `rename` into `~/.relic5-archive/.held/<name>/<path>`.
   Changed (a session wrote to it): it stays. A move that cannot be a rename (another filesystem) stays too.
5. The manifest is rewritten with what moved.

The originals sit in `.held/` until you decide. Delete them yourself when you trust the archives; relic5 never does, so
until you do, the disk holds them **and** the archive: `--apply` alone frees no space.

`.held/` is hidden on purpose. relic-scan skips a hidden folder below `~`'s own children unless it is named like an
agent home; a visible folder there is walked, and the `<uuid>.jsonl` files in it make relic-scan take `.../<month>` for
a new claude home (checked with `relic-scan scan --root` on a made-up tree). Keep that in mind before renaming it or
copying files out of it to a visible folder.

A session that spans two months is archived on its last-write month alone, even when the earlier month holding some of
its rows is not reconciled yet. Nothing is deleted, and `unarchive` puts it back.

`archive` takes `--apply` or `--dry-run` and months as `YYYY-MM`. Anything else (a typo such as `2026-9`, an unknown
flag) exits 2 and changes nothing, so a mistyped month never widens `--apply` to every month. Two `--apply` runs at once
are refused (`_lock` in the archive dir).

## unarchive

`relic5 unarchive <session-id>` (the file's stem, or its path under projects) restores from `.held/` when the copy is
still there and matches its sha256, else extracts it from the `.tar.zst` and checks the sha256. The mtime is put back,
but relic-scan drops the `_state.tsv` row of a path that is gone (an unfiltered run), so a restored file is read again
from the start and its ledger (relic4-scan `ledger.rs`) is what recognises lines it has already read. The session's `<id>/subagents/*.jsonl` files come back with it. It never overwrites a file that
exists.

## What stops seeing an archived session

Anything that reads `~/.claude/projects/**/*.jsonl` directly:

- `claude --resume` and `claude --continue`: the session is not listed, and resuming its id fails. `relic5 unarchive`
  first.
- relite, Wake, and any script or hook that walks the projects folder.
- relic-scan on this machine: it no longer sees those files (that is the point). The archive dir is `~/.relic5-archive`
  on purpose: relic-scan treats any `~/.claude*` / `~/.codex*` ... folder as an agent home and would walk the held
  copies as new paths. `relic5` refuses a configured `archive` with such a name. Its month files, parts and the hub
  already hold their rows, so search, show, recap and the index are unchanged, and from v26.12.24-alpha.922 on `meta/sessions.parquet`
  keeps the sessions too (relic-scan's page says "its file is gone, its rows are kept").

What still works: everything that reads the hub or the parts.

A rebuild from the raw files does not: a fresh relic-scan index on this machine reads only what is under
`~/.claude/projects`, so archived sessions are missing from it. With the old index still there, `relic-scan carry <old>
--out <new>` brings their rows over; with it lost, they are missing until they are put back. Until the hub keeps the
archives (below), this machine's `.tar.zst` files and `.held/` are the only raw copy: back them up like the projects folder
itself.

## Not done here

- Sending the `.tar.zst` to the hub (so it keeps raw JSONL for a full rebuild) and recording the archive sha256 with the
  seal: both need the hub's side.
- relic-scan walking only open months, and its profiling fixes: relic4-scan.
- `.codex` and other homes: only `~/.claude/projects` (the `projects` key can point elsewhere).
