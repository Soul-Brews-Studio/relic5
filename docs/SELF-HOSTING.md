# SELF-HOSTING: relic5 on your own machines

relic5 was built for one owner's machines, and many defaults still name them. This page lists what a hub needs, what
you bring yourself, and every setting whose default points at the owner's hosts (issue #286). Nothing here needs a
tailnet: one Mac or Linux box on loopback is a complete hub.

## What you bring

| piece | needed | notes |
|---|---|---|
| Parts | yes | The parquet files the hub reads. Schema, layout and a 20-line extractor: [PARTS.md](PARTS.md). `relic-scan` and `relic-extract`, which write them on the owner's machines, are separate tools and not required. |
| Python 3.12 + `uv` | yes | `uv sync`, then `uv run relic5 ...` |
| A token | only for other machines | Loopback needs none. `relic5 token new <name>` prints one for a remote client. |
| An embedder | no | Without vectors, search is keyword (BM25) only; everything else works. [EMBED-ENGINES.md](EMBED-ENGINES.md). |
| S3 | no | A hub can live on a disk. Backups to a bucket are optional (`RELIC5_S3_ENDPOINT`). |
| Tailscale | no | It adds a second tokenless door for the tailnet's owner (`doors.py`). Without the `tailscale` CLI that door stays shut. |

## One machine, loopback only

```sh
git clone https://github.com/Soul-Brews-Studio/relic5 && cd relic5 && uv sync
mkdir -p ~/relic5/parts/mymac/text            # then write your part files there (PARTS.md)
uv run relic5 index  --root ~/relic5          # month manifests and the keyword tables
uv run relic5 search --root ~/relic5 --local "the words you remember"
uv run relic5 serve  --root ~/relic5          # optional: web pages and MCP on http://127.0.0.1:8795
```

`--local` (or `RELIC5_LOCAL=1`) reads the store directly and never calls a hub, so nothing leaves the machine. Without
it, and without a store at the root, a client asks the default hub URL below, which is the owner's and will refuse you.
Set `RELIC5_URL=http://127.0.0.1:8795`, or write that line to `~/.config/relic5/hub-url`, once.

## Settings whose default is the owner's

Each is an environment variable; set the ones for the pieces you use. A default that names another host only matters
when that code path runs.

| setting | used by | default | set it to |
|---|---|---|---|
| `RELIC5_URL`, or the first line of `~/.config/relic5/hub-url` | every client command, `relic5 mcp`, `just status` | the owner's hub | `http://127.0.0.1:8795` or your hub's URL |
| `RELIC5_HOST` | `relic5 serve`, the Docker image, `compose.yaml`, the systemd unit | `127.0.0.1` (compose and the unit add the owner's tailnet address) | the addresses to listen on, comma-separated |
| `RELIC5_HUB_SSH` | `bin/relic5-push`, `relic5 import`, `bin/relic5-backup`, `relic5 embed` (shipping shards) | the owner's hub login | `you@your-hub`; `RELIC5_HUB=local` in `relic5-push` when the machine is its own hub |
| `RELIC5_HUB_USER` | `bin/relic5-push`, when `RELIC5_HUB` is an http URL | `nat` | your login on the hub |
| `RELIC5_HUB_ROOT` | `relic5 import relic3` | the owner's store path | the store's path on the hub |
| `RELIC5_S3_ENDPOINT`, `RELIC5_S3_REGION`, `RELIC5_S3_KEY` | S3 roots, `bin/relic5-offsite`, `bin/relic5-push` to an `s3://` hub | the owner's object store | your endpoint; unused on a disk-only hub |
| `RELIC5_ROOT` | the hub and embedded reads | `~/relic5` | where your store is |
| `RELIC5_TOKENS` | `relic5 serve` | `~/.config/relic5/tokens` | a 0600 file of `<machine> <token>` lines |

Fleet-specific on purpose, and safe to ignore: `deploy/hub-switch/` (moving the owner's hub between two of his
machines), `deploy/launchd/`, `feeder/` (a macOS menu-bar app), `embed/hindsight-*`, `bin/relic5-month-recap`,
`bin/relic5-discord-export`, and `relic5 import relic3` (an older system's data).

## Who gets in without a token

`relic5 serve` opens two tokenless doors (`src/relic5/doors.py`): loopback, and nodes of the tailnet that belong to
the same login as the hub itself. Everyone else sends `Authorization: Bearer <token>`. Do not put a reverse proxy on
the same box in front of the hub: every caller would arrive as 127.0.0.1 and walk in through the loopback door.

## Not done yet

The defaults above are not neutral: a fresh clone that runs a client with no settings calls the owner's hub and gets
a 403. Changing the defaults moves every machine the owner runs, so it is his decision, tracked in #286.
