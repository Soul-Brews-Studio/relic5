# MACHINES: add one, mark one that comes and goes, retire one

To the hub a machine is a folder, `parts/<name>/`, that one computer pushes to. The hub opens no connection to a machine; one
that runs `relic5 link` holds a line to the hub, and the hub can ask it to import (docs/SYNC.md). It knows two things: when the
machine pushed last, and what the sync check of its last import said (`_sync.json`).

A folder `parts/<name>-import/` is no machine: it came once, and nobody waits for more. `parts/<name>-kept-import/` is one of
these. The hub makes it itself when `<name>` puts a session on its skip list, and it holds what the hub had of that session
(docs/IMPORT.md, "Keep a session at home").

## What the hub makes of them

The hub judges each machine once (`src/relic5/machines.py`): `relic5 status`, `freshness.machines.<name>.state`. The Home
page, `relic5 doctor` and the hub's own warnings all follow that one word.

| state | when | Home | needs you? |
|---|---|---|---|
| `ok` | it pushed within a week | green | no |
| `mismatch` | its last check found other counts on the hub than on the machine, less than a week ago, and no push came after it | red | yes: import there again, then compare |
| `late` | no push for a week, or none that arrived whole | amber | yes: import there |
| `away` | no push and no check for a week, and it is an occasional machine | grey, "away 13 d" | no |
| `stale` | its last check said MISMATCH, but that is older than a week, or a push came after it | grey, "check stale" | no: its next import compares again |
| `unknown` | no push seen, or none that arrived whole yet: a folder without the file every whole push writes | grey | not counted; look why |

- `relic5 import` sends its check at once. `relic-chain` checks after its push, and the result reaches the hub with the
  *next* push. A MISMATCH from relic-chain is therefore always older than the last push, and shows as stale: read the
  machine's own log (`relic-chain.log`), or run `relic5 import` there.
- "Pushed" is the last push that brought every part file. One that lost some does not count, so it makes no MISMATCH
  stale; the hub says "last push failed" until that machine's next good one. A machine whose checks arrive and whose pushes
  do not is there, so it is `late` and not `away`: its own import says what fails.
- A push to the hub is manual (docs/IMPORT.md), so a push some days old is normal for every machine.

## Add one

It needs four programs in `~/.local/bin`:

- `relic-scan`, `relic-extract` and `relic5-push`: from a machine that has them, with the same system and CPU, in one go:
  `bin/relic5-install you@mini` in a relic5 checkout there. For another system build the first two on the new machine;
  `bin/relic5-push` is a script, copy it.
- `relic5`: `just cli` in a relic5 checkout on the new machine (docs/CLI.md, "Install").

Two files decide what goes out. Write both before the first import, because nothing fails without them. These lines write
over a file that is already there: on a machine that has one, add to it instead.

```sh
mkdir -p ~/.arra ~/.relic-scan
cat > ~/.arra/relic.toml <<'EOF'
[extract.streams.thinking]
enabled = true

[extract.streams.tools]
enabled = true
EOF
echo '{"exclude": ["/from-old-laptop/"]}' > ~/.relic-scan/_config.json
```

- `~/.arra/relic.toml`: without it `relic-extract` cuts the text alone. The sync check still says OK, because what was not
  cut is not missed. `relic-extract config` shows what is in effect. Turned on later, the next import sends the old months of
  that stream too. Of the tools only the calls go out; `kinds = ["call", "result"]` below `[extract.streams.tools]` adds
  the results.
- `~/.relic-scan/_config.json`: `relic-scan` reads every agent home (`.claude`, `.codex`, ...) it finds below `~` and
  `/opt/Code`, also in a folder copied from another computer, and those sessions are filed under the new machine. `exclude`
  skips a path that holds one of these texts. Write the folder's name between slashes, not `~/...`: a `~` is not expanded.
  `relic-scan scan` lists the homes and reads none into the index; it does not read this file, so try a text with
  `relic-scan scan --exclude /from-old-laptop/`.
  No such folder: leave the file out. What an index has already read stays in it, so this must be there before the first import.

Then:

```sh
mkdir -p ~/.config/relic5
echo mini > ~/.config/relic5/machine
echo you@your-hub > ~/.config/relic5/hub-ssh
echo http://your-hub:8795 > ~/.config/relic5/hub-url
RELIC5_NEW_MACHINE=1 relic5 import
```

`machine` is its name: a-z, 0-9 and `-`; the hub files its rows under it. `hub-ssh` is where it pushes to (`local` on the
hub itself; `relic5@this-machine` when the hub has an account of its own there, docs/SELF-HOSTING.md), and `hub-url` where it reads.

Without `RELIC5_NEW_MACHINE=1` the push of a name the hub has never seen is refused. That is on purpose: once a push by
hand took the computer's own name and opened a second folder beside the real one. From the second time on it is just
`relic5 import`. Outside the owner's tailnet the machine also needs a token: `relic5 token new mini` on the hub makes it,
and on the machine it is the line `http://your-hub:8795 <token>` in `~/.config/relic5/token` (mode 0600; docs/CLI.md).

When the hub has indexed the first import (`relic5 import --wait` stays for that, at most 10 minutes), run `relic5 doctor`
there. It warns when a stream is off in that machine's settings, and names the homes its history came from that are not
directly below `~` (under "cannot tell": it may be a copy, or a project's own `.claude`). Without `relic-extract` on that
machine it says nothing about streams. Run anywhere else, it warns of a machine that has text on the hub and no row of the
other two, once a push of it arrived whole; one that only has no thinking is no problem.

A stream that is off on purpose is said once, on the hub, and then no doctor asks for it:

```sh
relic5 streams-off mini:thinking mini:tools
relic5 streams-off
relic5 streams-off --not mini:tools
```

The first marks two streams, the second lists the marks, and the third takes one away. Like the occasional machines below it
is kept in the hub's `~/.config/relic5/hub.json` (`{"streams-off": ["mini:thinking", "mini:tools"]}`). It only quiets the
doctor: what is sent is decided on the machine.

## One that comes and goes

A laptop, or a box that is off most of the time. On the hub:

```sh
relic5 occasional
relic5 occasional mba white
relic5 occasional --not white
```

The first says which ones are marked, the second marks two, and the third takes the mark from one that is always there again.
It is one line in the hub's own settings, `~/.config/relic5/hub.json` (`{"occasional": ["mba", "white"]}`,
`RELIC5_HUB_CONFIG`). Nothing changes on the machine, the hub needs no restart, and a backup of the hub carries it. A
mirror hub (docs/SELF-HOSTING.md) has settings of its own: mark them there too.

An occasional machine that has neither pushed nor checked for a week is `away`. While it is away:

- Ammi, the menu bar app, calls it "occasional" (docs/TRAY.md);
- it is no problem on Home and in `relic5 doctor`, whatever its last check said, and the hub warns about nothing that only
  an import there could put right. Damage to what the hub itself holds of it is still said: an unreadable file, a sealed
  month that lost rows;
- its older `relic-scan`, `relic-extract` and `relic5-push` are not held against the other machines;
- a month that waits only for its seal is no warning. The month itself stays "sealing" until the machine is back.

When it is back it imports like any other (`relic5 import`), and from then on, for a week, it is judged like any other.
On the machine itself `relic5 doctor` does say how old its last push is: it is there now, and its newest history is not
on the hub yet.

## Retire one

Only when its history should leave the search. The rows that no other machine holds are not found any more, so a
computer that is gone but whose history you still want is an occasional machine, not a retired one.

The three steps of docs/RETIRED.md, with `old` as the machine:

1. **Stop it**: on the machine, remove whatever starts an import there (`launchctl bootout …`, `systemctl --user disable --now …`).
2. **Keep it**: on the hub, move its folder, its readings if it sent any, and what a skip list put aside. Never delete them.
3. **Name what took its place**: another machine, or `"nothing: <reason>"`.

Steps 2 and 3, on the hub:

```sh
a=~/relic5/attic/old-$(date +%Y%m%d); mkdir -p "$a"
mv ~/relic5/parts/old "$a/parts"
[ -e ~/relic5/readings/old.jsonl ] && mv ~/relic5/readings/old.jsonl "$a/readings.jsonl"
[ -e ~/relic5/readings/sessions/old.jsonl ] && mv ~/relic5/readings/sessions/old.jsonl "$a/session-readings.jsonl"
[ -e ~/relic5/parts/old-kept-import ] && mv ~/relic5/parts/old-kept-import "$a/kept-parts"
[ -e ~/relic5/readings/old-kept-import.jsonl ] && mv ~/relic5/readings/old-kept-import.jsonl "$a/kept-readings.jsonl"
[ -e ~/relic5/readings/sessions/old-kept-import.jsonl ] && mv ~/relic5/readings/sessions/old-kept-import.jsonl "$a/kept-session-readings.jsonl"
relic5 seals --retire old --succeeded-by m5 --why "its homes moved to m5"
relic5 index --wait
relic5 index --vectors --wait
relic5 seals --verify
```

The two `index` commands build the months and the vectors again without it (without the second its rows are still found by
meaning), and the last line says that nothing misses its parts.

Before step 2, check that the successor holds its rows. Step 3 keeps its seals in `index/_seals/retired.json` and takes
the occasional mark and the streams-off marks away; a machine that never sealed a month says "no seal records" there, then
it is `relic5 occasional --not old` (and `relic5 streams-off --not old:<stream>`). Then add one row to the ledger in docs/RETIRED.md.

The way back: move the same files back, then both `relic5 index` commands. A push from a retired machine is refused like
that of a new one.

## One that cannot log in to the hub

A push needs a login on the hub. Where only the hub can log in to the other side, it fetches: from another relic5 store that
the machine does push to, such as an old hub. On the hub, in a relic5 checkout:

```sh
bin/relic5-fetch -n you@old-hub mba     # dry run: what would come, and whether it may
bin/relic5-fetch you@old-hub mba        # and in it goes; the hub indexes by itself
```

The store there is `~/relic5`; `you@old-hub:data` names another folder of that login, and `/mnt/old-store` one on this machine.
More machines go behind the first (`mba white`). One that this hub does not know yet needs `RELIC5_NEW_MACHINE=1`.

- **Only that machine's folder changes, and nothing is deleted.** The other store is only read. What differs is first copied
  beside the store (`~/relic5/fetch/`) and checked there; a copy that broke off never reaches `parts/`. A dry run copies too,
  and throws it away.
- **It is refused when this hub has rows that the other store lacks**: a message that is only here, or more rows here in one
  stream. That store is behind then, or the machine has cut its months anew into fewer rows. If the other store is the right one,
  move `parts/<machine>` away as under "Retire one", step 2, and fetch it as a new machine.
- **It is refused when the machine pushed here after its last push there**, or that store does not say when that was. The rows may
  be the same, but its notes, settings and vault would go back to older ones.
- **The sealed months are compared** with the machine's own `receipts.json`, byte for byte. The open month has no receipt: its
  parts must open, and have the size they have there. A link is not followed: where a stream's folder is one, the fetch stops.
- **A push there in the meantime** is waited for, and the copy made again. After three tries it stops with exit 75, as it does
  when another fetch of that machine runs, or the machine pushes to this hub itself: run it again later.
- **The way back** is printed at the end, one command. The folder as it was stays in `~/relic5/fetch/before/`. It is made of hard
  links, so it takes only the space of the files that were replaced since. Nobody clears it away: do so when the new rows are
  good. It is in no backup.
- In the job log it is a push of that machine, with `fetched_from`. One that failed is a failed push on Home until the next good
  one.
- **Not fetched:** the machine's readings (`readings/<machine>.jsonl`), and what a skip list put aside there
  (`parts/<machine>-kept-import`, a folder that can be fetched by its own name).

Nothing runs this by itself: there is no timer.
