# Backup and restore

The hub's data lives on one machine (`~/relic5`). m5 pulls a snapshot of it when somebody runs `bin/relic5-backup` there: the
nightly job is off since 2026-10-26, like every other autostart. The hub warns when the newest snapshot is older than 36 hours.

## What a snapshot holds

| kept | why |
|---|---|
| `parts/` | every machine's pushed history; the source of everything else |
| `vectors/` | about 1.1M embeddings; hours of ANE or gb300 time to redo |
| `resolve/` | the relic3 link table (old `relic3://` links) |
| `logs/` | jobs, queries, eval runs |
| `attic/` | retired data kept on purpose |
| `config/tokens` | the hub's token file; a hub restored without it locks every client out |
| `hub-status.json` | what the hub counted at backup time; the restore test compares against it |

Not kept: `index/` (the month manifests and BM25 tables, rebuilt from `parts/` by `relic5 index`), `app/` (git) and `fetch/` (what
`bin/relic5-fetch` keeps as its way back, docs/MACHINES.md).

Snapshots are `~/relic5-backup/white/<UTC yyyymmdd-hhmmss>/` on m5, `latest` points at the newest. Each one
hardlinks the files that did not change since the previous one, so a snapshot costs only what changed. The newest 14
are kept (`RELIC5_BACKUP_KEEP`). The directories are 700.

## The offsite copy (black RustFS)

`bin/relic5-offsite` runs on white every night at 03:45 (`deploy/systemd/relic5-offsite.timer`) and copies `parts/`,
`vectors/`, `resolve/`, `logs/`, `attic/` and `hub-status.json` into relic5's own bucket, `s3://relic5-hub` on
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
   `h=$(head -1 ~/.config/relic5/hub-ssh); rsync -a ~/relic5-backup/white/latest/{parts,vectors,resolve,logs,attic} "$h":relic5/`
   and the token file: `rsync -a ~/relic5-backup/white/latest/config/ "$h":.config/relic5/`
4. Code: `git clone git@github.com:Soul-Brews-Studio/relic5 ~/relic5/app` (or move `app/` back from the broken copy).
5. Rebuild the index: `cd ~/relic5/app && just index` (then `relic5 index --vectors` for the vector tables).
6. Start it: `just up`; check `relic_status` (rows equal `hub-status.json`, no warnings).
7. Pushes since the snapshot come back by themselves: every machine's next relic-chain pass re-sends what the hub
   lacks (rsync compares sizes and mtimes).

## Sealed months

A month relic-scan has sealed (seals.py) never changes on the hub unless it is resealed, so after its first snapshot
every later snapshot hardlinks its parts: a sealed month costs its size once, whatever the number of nights.
