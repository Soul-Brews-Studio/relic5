# Backup and restore

The hub's data lives on one machine (`~/relic5`). m5 pulls a snapshot of it when somebody runs `bin/relic5-backup` there: the
nightly job is off since 2026-10-26, like every other autostart. The hub warns when the newest snapshot is older than 36 hours.

## What a snapshot holds

Every folder of the store, except three that can be made again: `index/` (the month manifests and BM25 tables, from `parts/` by
`relic5 index`), `app/` (git) and `fetch/` (what `bin/relic5-fetch` keeps as its way back, docs/MACHINES.md). A folder that comes
later is in from its first day. Until 26 December 2026 the list was written by hand, and four folders were in no snapshot (#501).

| kept | why |
|---|---|
| `parts/` | every machine's pushed history; the source of everything else |
| `vectors/` | about 1.1M embeddings; hours of ANE or gb300 time to redo |
| `resolve/` | the relic3 link table (old `relic3://` links) |
| `logs/` | jobs, queries, eval runs |
| `artifacts/` | pages and files that agents gave the hub to keep; it has the only collection of them |
| `readings/`, `recaps/` | what models wrote about the history: hours of their time |
| `archive/`, `attic/` | old data kept on purpose |
| `config/`, `config-hub/` | the hub's `~/.config/relic5`, and a `~/.config/relic5-hub` beside it: a hub may keep its sign-in files there (`tokens.json`, `passkeys.json`, `links.json`, `oauth.json`) |
| `hub-status.json` | what the hub counted at backup time; the restore test compares against it |

A hub restored without its tokens locks every client out. So the backup looks whether the token it came in with is in what it copied.
If not, it says `WITHOUT the tokens of the hub`, on the terminal and in the job that `relic_status` shows.

Run it on another machine than the hub's, or one disk takes both with it. When the hub has an account of its own on this machine
(docs/SELF-HOSTING.md), a snapshot made here says `ON THE MACHINE OF THE HUB`.

Snapshots are `~/relic5-backup/white/<UTC yyyymmdd-hhmmss>/` on m5, `latest` points at the newest. Each one
hardlinks the files that did not change since the previous one, so a snapshot costs only what changed. The newest 14
are kept (`RELIC5_BACKUP_KEEP`). The directories are 700.

## The offsite copy (black RustFS)

`bin/relic5-offsite` runs on white every night at 03:45 (`deploy/systemd/relic5-offsite.timer`) and copies the same
folders and `hub-status.json`, never the settings and tokens, into relic5's own bucket, `s3://relic5-hub` on
`http://black.follow-rankine.ts.net:9200` (region `black-ssd-rustfs`). It runs `aws s3 sync` without `--delete`; the
bucket keeps versions. (black's nightly `mirror-to-odin` to odin's Garage was retired 2026-10-27, docs/RETIRED.md: RustFS only.) Key: user `relic5`, read/write on
`relic5-hub` only, kept in `pass rustfs-black/relic5-key` and in white's `~/.config/relic5/s3-black` (0600). Each run is a
JobEvent `offsite`; `relic_status` shows it as `offsite` and warns when the newest is older than 36 h.

Install on white: `cp deploy/systemd/relic5-offsite.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now relic5-offsite.timer`.
Restore from it: `aws --endpoint-url http://black.follow-rankine.ts.net:9200 --region black-ssd-rustfs s3 sync s3://relic5-hub/ ~/relic5/`, then `just index`.

## Schedule and the hub's view

- `deploy/launchd/studio.soulbrews.relic5-backup.plist`: 03:30 every night, backup then restore test.
  Install on m5: `cp deploy/launchd/studio.soulbrews.relic5-backup.plist ~/Library/LaunchAgents/ && launchctl load -w ~/Library/LaunchAgents/studio.soulbrews.relic5-backup.plist`
- Log: `~/Library/Logs/relic5-backup.log`.
- Each run writes a `backup` job (start, done or error) into white's `logs/jobs.jsonl`. `relic_status` shows it as
  `backup: {at, bytes, message, age_s}` and warns when there is none, or the newest is older than 36 h. The web UI
  shows it in the status strip and the Hub panel.

## Restore test

```sh
bin/relic5-restore-test                 # newest snapshot
bin/relic5-restore-test <snapshot>      # a given one
RELIC5_RESTORE_KEEP=1 bin/relic5-restore-test   # keep the scratch hub to look at
```

It clones `parts/` and `resolve/` into a scratch directory (APFS clone: no extra space), runs `relic5 index` there,
and compares the folded rows, every machine's rows per stream and the month count with `hub-status.json`. Exit 0
and `restore test PASSED` = the snapshot rebuilds the hub exactly. The snapshot itself is never written.

## Restoring white for real

1. Stop the hub: on white, `cd ~/relic5/app && docker compose down`.
2. Keep what is there: `mv ~/relic5 ~/relic5.broken-<date>` (nothing is deleted).
3. From m5, copy the snapshot back (`h` is the hub's ssh target, `user@host`: the snapshots' folder is still called `white`):
   ```sh
   h=$(head -1 ~/.config/relic5/hub-ssh); cd ~/relic5-backup/white/latest
   rsync -a --exclude='/config*' --exclude=/hub-status.json ./ "$h":relic5/
   for c in config*; do rsync -a "$c/" "$h:.config/relic5${c#config}/"; done   # settings and tokens
   ```
   On another machine than before, look at `machine`, `hub-ssh` and `hub-url` in its `~/.config/relic5` afterwards: they are the old one's.
   Keep a `passkeys.json` that is there already: the old one's keys work only at the old address (docs/SELF-HOSTING.md).
4. Code: `git clone git@github.com:Soul-Brews-Studio/relic5 ~/relic5/app` (or move `app/` back from the broken copy).
5. Rebuild the index: `cd ~/relic5/app && just index` (then `relic5 index --vectors` for the vector tables).
6. Start it: `just up`; check `relic_status` (rows equal `hub-status.json`, no warnings).
7. Pushes since the snapshot come back by themselves: every machine's next relic-chain pass re-sends what the hub
   lacks (rsync compares sizes and mtimes).

## Sealed months

A month relic-scan has sealed (seals.py) never changes on the hub unless it is resealed, so after its first snapshot
every later snapshot hardlinks its parts: a sealed month costs its size once, whatever the number of nights.
