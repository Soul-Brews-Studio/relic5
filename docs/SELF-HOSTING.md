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
it, and without a store at the root, a client asks the hub you name; none is built in, and with none it stops and says so.
Set `RELIC5_URL=http://127.0.0.1:8795`, or write that line to `~/.config/relic5/hub-url`, once.

## A hub that launchd starts (macOS)

Its LaunchAgent needs `<key>ProcessType</key><string>Interactive</string>`. Without that line launchd starts a job as a background
daemon, and on a busy Mac every other program goes first: beside 40 busy programs a search on the main hub took 19 to 23 s, and
with the line 0.3 to 0.5 s (#482).

The embedder can do without it. Its work is on the Neural Engine: a search took 0.45 s beside those programs without the line and
0.44 s with it, and a bulk embedding slowed other work by 12 % either way.

- `bin/relic5-mirror serve` writes the line. On the main hub it is added by hand.
- The hub's own note about a high load says when the line is missing.
- `launchctl kickstart` goes on with the old settings. After a change of the file:

```sh
launchctl bootout gui/$(id -u)/<label>
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist   # "error 5": the old one is not gone yet, once more
```

## A hub in an account of its own (macOS)

On a Mac where people and agents work, a macOS account that does nothing but run the hub (`relic5` below, a Standard one) keeps the store
away from everybody else's programs. Its home and its store have mode 700.

- **Every `hub-ssh` names that account,** on the hub's own Mac too: `relic5@mini.example.ts.net`. `local` means this machine *and* this
  account, so it is right in the hub's account only. A target without an account in it is the caller's own, as ssh takes it. (#500: before, any
  target that named this machine was `local`, and an import went into the store that lay in the person's own home.)
- **`hub-ssh` is also how a machine knows whose store it is.** A web address does not name an account. With the line above every read asks the
  hub, although an old `~/relic5` lies in the person's home. That one still answers when the hub is away, and says so; move it aside when the
  new hub has proven itself.
- **An import that finds `local`,** while the hub's store belongs to another account, stops before it sends anything (exit 2) and names the
  file to change.
- **launchd starts it as a LaunchDaemon:** `/Library/LaunchDaemons/<label>.plist` with `UserName`. `ProcessType` as above, `HOME` in its
  `EnvironmentVariables`, and as program `<checkout>/.venv/bin/relic5 serve`, so that no start needs `uv` or the network. Its label is in the
  domain `system/`, not in `gui/<uid>/`.
- **`tailscale` has to be in that `PATH`.** The hub asks it for its own name; without the answer it refuses every passkey (403), and tokens
  still work. It asks again every 30 seconds, so it may start before Tailscale does.
- **Tailscale's app and the embedder stay with the person who signs in at the Mac.** The app does not run before somebody has signed in
  ([its table](https://tailscale.com/docs/concepts/macos-variants)), and until then only the Mac itself reaches the hub. For the Neural Engine
  [Apple's engineers](https://developer.apple.com/forums/thread/820379) do not promise that it works for a daemon. The hub talks to the
  embedder at its loopback address, whoever runs it, and takes up what waited when it comes back.
- **Start it with `RELIC5_DOORS=token`** ([below](#who-gets-in-without-a-token)): loopback does not say which account is calling.
- **Take the sign-in files along** from the folder of the old account's `tokens.json`: beside it lie `passkeys.json` with the browsers that are
  signed in, `links.json`, `oauth.json` and `seen.json`. A passkey belongs to the host name: under a new one it has to be added again.
- **Passkeys that the new hub has already stay.** Somebody who tried it at its new address may have added theirs there. Then leave its
  `passkeys.json` as it is and take the other files only: the old one would replace it, and its keys do not work at the new address.
- **An ordinary key that may push may do everything as that account,** for a push is rsync and a shell. So give each machine a key of its
  own, and limit it to that machine's part: one line in `~/.ssh/authorized_keys` ([docs/LIMITED-KEYS.md](LIMITED-KEYS.md), #502).

## A store on a Mac: a volume that tells upper from lower case

**Start a new hub on a Mac on such a volume.** A Mac's own disk takes `DustBoy.md` and `Dustboy.md` for one file. A Linux machine can
have both, and then the hub keeps only one of them (#469).

- A push that brings such names says how many (`one name ...`). `relic5 status` has the number under `versions`, as `one-name`, and warns
  when some of them say something else than the one that was kept: those are not on the hub.
- `bin/relic5-fetch` brings the newest of each pair, and says how many stay where they are.
- Two ways to write an accent (`é` as one sign, or as `e` and its accent) are one name on every Mac volume, on this one too. Only a hub on
  Linux keeps both. They are counted as well.

The volume has to be mounted **at** `~/relic5` of the hub's account. A link there does not do: a push refuses a folder that is really
somewhere else. Two kinds:

| | an APFS volume | a disk image in the home folder |
|---|---|---|
| made with | `diskutil apfs addVolume <container> "Case-sensitive APFS" relic5` (the container: `diskutil apfs list`) | `bin/relic5-backup-volume`, as for the backups |
| space | shares the free space of the disk | grows as needed, up to `RELIC5_BACKUP_SIZE` |
| at boot | macOS mounts it, at `~/relic5` with a line in `/etc/fstab` (`sudo vifs`): `UUID=<volume> /Users/<account>/relic5 apfs rw,nobrowse` | the hub's start line attaches it |
| FileVault | does not cover it: it needs a passphrase of its own (`-passphrase`), and then somebody who unlocks it at boot | covers it, like all of the home folder |
| tried | not yet: only its manual was read | the steps below, on 2026-12-26 with a small made-up store on macOS 27 |

### Moving a store there

As the hub's account, here with an image. Steps 1 to 3 change nothing for the hub, which goes on.

1. Make the volume and attach it beside the store:

   ```sh
   export RELIC5_BACKUP_IMAGE=~/relic5-store.sparsebundle RELIC5_BACKUP_SIZE=1t
   RELIC5_BACKUP_MOUNT=~/relic5-new bin/relic5-backup-volume
   ```

2. Copy, and compare every file byte by byte, with the number of files and of rows on both sides. While the hub runs, some differ:

   ```sh
   bin/relic5-store-copy ~/relic5 ~/relic5-new
   ```

3. Ask the copy something: `relic5 search --root ~/relic5-new --local "the words you remember"`.
4. Stop the hub and see that no import runs. Then step 2 once more: it takes only what changed, and has to end with `all of it is there,
   byte for byte`.
5. Switch. The empty folder below the volume gets mode 500: a push that comes when the volume is not mounted is refused then, and does not
   begin a second store on the disk below.

   ```sh
   hdiutil detach ~/relic5-new && rmdir ~/relic5-new
   mv ~/relic5 ~/relic5-before && mkdir ~/relic5 && chmod 500 ~/relic5
   RELIC5_BACKUP_MOUNT=~/relic5 bin/relic5-backup-volume       # not a bin/ below ~/relic5: that one has just moved away
   ```

6. Let the hub wait for the volume (below) and start it.
7. Push from the Linux machine: now the missing files come, and `one name` is gone from what it says. Files that once came into the folder of the
   other spelling stay there too.

**The way back:** stop the hub, `hdiutil detach ~/relic5 && rmdir ~/relic5 && mv ~/relic5-before ~/relic5`, take the start line back,
start. What machines pushed meanwhile comes again with their next push. What else the hub got since (artifacts, logs) is only on the
volume, so keep that too. `~/relic5-before` can go when a backup of the new store has been restored once (docs/RESTORE.md).

**At boot** the volume has to be there before the hub. launchd does not wait for one, so the program in the hub's plist does:

```xml
<key>ProgramArguments</key><array>
  <string>/bin/sh</string><string>-c</string>
  <string>until mount | grep -q " on $HOME/relic5 ("; do hdiutil attach -quiet -nobrowse -owners on -mountpoint "$HOME/relic5" "$HOME/relic5-store.sparsebundle"; sleep 2; done; exec "$HOME/relic5/app/.venv/bin/relic5" serve</string>
</array>
```

For an APFS volume leave the `hdiutil` command out. `WorkingDirectory` and the log files of the plist must not lie in `~/relic5`: launchd
opens them before the volume is there. Restart the Mac once while somebody is beside it: that a LaunchDaemon attaches the image before
anybody has signed in is not tried yet.

## Settings whose default is the owner's

Each is an environment variable; set the ones for the pieces you use. A default that names another host only matters
when that code path runs.

| setting | used by | default | set it to |
|---|---|---|---|
| `RELIC5_URL`, or the first line of `~/.config/relic5/hub-url` | every client command, `relic5 mcp`, `just status` | none: a store on this machine answers, else the command stops and says so | `http://127.0.0.1:8795` or your hub's URL |
| `RELIC5_HOST` | `relic5 serve`, the Docker image, `compose.yaml`, the systemd unit | `127.0.0.1` (compose and the unit add the owner's tailnet address) | the addresses to listen on, comma-separated |
| `RELIC5_HUB_SSH`, or the first line of `~/.config/relic5/hub-ssh` | `bin/relic5-push`, `relic5 import` (push and index), `bin/relic5-backup`, `bin/relic5-month-recap`, `relic5 embed` (shipping shards) | none: with neither set these stop and say so | `you@your-hub`; `local` on the hub itself (a target that names this machine and this account is treated as `local`: no ssh, index here; another account of this machine is reached over ssh) |
| `RELIC5_HUB_ROOT` | `relic5 import relic3` | the owner's store path | the store's path on the hub |
| `RELIC5_S3_ENDPOINT`, `RELIC5_S3_REGION`, `RELIC5_S3_KEY` | S3 roots, `bin/relic5-offsite`, `bin/relic5-push` to an `s3://` hub | the owner's object store | your endpoint; unused on a disk-only hub |
| `RELIC5_ROOT` | the hub and embedded reads | `~/relic5` | where your store is |
| `RELIC5_TOKENS` | `relic5 serve` | `~/.config/relic5/tokens` | a 0600 file of `<machine> <token>` lines |
| `RELIC5_DOORS` | `relic5 serve` | `open` | `token` when other people use the machine or the tailnet: nobody comes in without a token or a passkey |

Fleet-specific on purpose, and safe to ignore: `attic/` (retired scripts, docs/RETIRED.md), `deploy/launchd/`, `embed/hindsight-*`, `bin/relic5-month-recap`,
`bin/relic5-discord-export`, and `relic5 import relic3` (an older system's data).

## Who gets in without a token

`relic5 serve` opens two tokenless doors (`src/relic5/doors.py`): loopback, and nodes of the tailnet that belong to
the same login as the hub itself. Everyone else sends `Authorization: Bearer <token>`. Do not put a reverse proxy on
the same box in front of the hub: every caller would arrive as 127.0.0.1 and walk in through the loopback door.

**Do other people use this machine or this tailnet?** Then close both doors: start the hub with `RELIC5_DOORS=token`.
Loopback does not say which account is calling, and the tailnet names the login a device is signed in with, not the
person at it. With the doors closed:

- Every machine needs a token, the hub's own included. On the hub: `relic5 token new <name>`; on the machine: a line
  `<hub url> <token>` in `~/.config/relic5/token` (0600). `bin/relic5-offsite` and `bin/relic5-mirror` ask the hub on its
  own loopback, so the hub needs a line for `http://127.0.0.1:8795` too, and so does a mirror with closed doors.
- A token starts with `r5t_`: by that the check of a push knows one that got into a message (`bin/relic5-push`,
  `RELIC5_PUSH_SECRETS`). One from before has no such mark and works on; `relic5 token rotate <name>` gives a new one.
- A browser signs in once with a token, then adds a passkey (Settings, Passkeys).
- Tokens, OAuth clients and the memory limit are changed on the hub's command line only (`relic5 token …`): their pages
  refuse a caller who came in with a token or a passkey.
- The store itself is only as private as its folder: `chmod 700 ~/relic5`.

## A mirror hub on a second machine

A mirror is a second machine that holds a copy of the hub's store and serves it read-only. Nothing pushes to it; it
is refreshed from the hub. Run these on the hub, with `host` an ssh name of the mirror (macOS, with `uv` and `git`):

```
just mirror-sync mini      # rsync the store to mini:relic5/
just mirror-serve mini     # same code version as the hub, then `relic5 serve` under launchd
just mirror-status mini    # row and month counts of both hubs, side by side; fails when they differ
just mirror-stop mini
```

- **Sealed months move once.** A sealed month's files no longer change, so rsync's size and time check skips them.
  The open month and the search index are sent again as they change. Run `mirror-sync` as often as you like;
  `just mirror-sync mini prune` also removes files the hub has dropped (old index generations).
- **Order.** The search index is a set of generation folders and pointer files. The pointers are read when the sync
  begins and sent last, so the mirror never points at a generation it does not hold, even when the hub builds a new
  one during the copy. A sync taken while a hub job is running says so; run it
  again when the job ends.
- **Not copied:** `app/` (the mirror's code checkout, `~/relic5/app`), `fetch/`, `logs/`, `switch/`, `backups/`. The mirror
  makes no backups and no offsite copies. It is rebuilt by running `mirror-sync` again.
- **Code version.** `mirror-serve` reads the version the hub runs (`/api/status`), checks out that release tag (made by `.github/workflows/release.yml` when a bump lands; it never replaces a tag) on the
  mirror and runs `uv sync --no-dev --frozen`. Pass a commit as the second word (`just mirror-serve mini <commit>`) when the hub runs an unreleased commit.
- **Who gets in.** The mirror opens loopback and its own tailnet address. The tokenless doors are the mirror's own:
  its loopback and the tailnet nodes of the mirror's own login. Every other machine needs a token made on the
  mirror, including the hub when it is shared in from another tailnet. `mirror-sync` copies no tokens (they live
  outside the store). `mirror-status` asks each hub on its own loopback, with the token that machine's own token file has
  for `http://127.0.0.1:8795`: none is needed while the doors are open, and none goes from one machine to the other.
  To let the hub's own tokens work on the mirror, start it with
  `RELIC5_MIRROR_TOKENS=<folder with the hub's tokens.json> just mirror-serve mini`: the token files are copied
  (0600, never shown) and the mirror reads them.
- Searching by meaning needs an embedding service the mirror can reach; without one a search is by words only.

## Moving the hub

First the store. Copy it while the old hub runs, stop the pushes, copy once more, and compare both sides by content.

- To a Mac: onto [a volume that tells upper from lower case](#a-store-on-a-mac-a-volume-that-tells-upper-from-lower-case), from the first copy on.
- `rsync -a` brings the rights of the old folder along. `chmod 700 <root>` on the new hub, or every account of that
  machine reads the parts past the sign-in (2026-12-25: the copy arrived with mode 775).
- The search index can stay behind. `relic5-core index --root <root> --wait` and then
  `relic5-core index --root <root> --vectors --wait` build it from the parts, both before the hub starts (four minutes
  for 1.6 million messages on an M6). Texts without a vector are embedded by the hub after its start.
- Three things are nowhere else and come along (2026-12-26): the [sign-in files](#a-hub-in-an-account-of-its-own-macos), so that
  every machine keeps its token; `index/_seals/days/` and `index/_seals/retired.json`, the history of the sealed months, in
  place before that index run; and `logs/*.jsonl`, joined by time with what the new hub has written meanwhile.
- A passkey belongs to the old address: `relic5 open` signs a browser in at the new hub with the machine's token, and there, under
  Settings, Passkeys, a new one is added.
- Keep what a file replaces: `rsync --backup --backup-dir=<root>/fetch/before/<day>`, never `--delete`.
- One machine may send to the new hub already before the last copy. Leave its `parts/<machine>` out of that copy then, for the
  newer one is there. Everything else stands still until the old hub is off.

Then the machines. Two files on each machine say where the hub is: `~/.config/relic5/hub-url` (reading) and `~/.config/relic5/hub-ssh`
(pushing, importing, indexing). To move a machine to another hub, on that machine:

```
just hub-switch you@new-hub          # dry: what the new hub answers, whether it holds this machine's parts, old -> new
just hub-switch you@new-hub apply    # write both files; the old ones are kept as hub-url.prev and hub-ssh.prev
```

It refuses to apply while the new hub does not answer, holds no `parts/<this machine>`, or turns this machine away.
When the new hub holds the old one's tokens, a bare token keeps working, and a line `<old hub url> <token>` needs a second
line with the new address first. Run it on every machine that pushes; on the new hub itself `hub-ssh` becomes `local`, unless
the hub has [an account of its own](#a-hub-in-an-account-of-its-own-macos) there.

A session that has the hub's own address in its MCP entry keeps it until it reconnects (`/mcp`); `relic5 mcp` reads `hub-url`
for every call and follows by itself (#484). A bare token goes to the hub in `hub-url` only. So `apply` also adds the line
`<old hub url> <the bare token>` to the token file, unless the old address has one (2026-12-25: without it every open session
got a 401 from the old hub). The dry run says when it would.

## Not done yet

Some defaults above are still the owner's (the object store, `RELIC5_HUB_ROOT`). Changing them moves every machine the
owner runs, so it is his decision, tracked in #286. The hub's address is no longer one of them (#466).
