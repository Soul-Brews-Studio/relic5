# MACHINES: add one, mark one that comes and goes, retire one

To the hub a machine is a folder, `parts/<name>/`, that one computer pushes to. The hub never calls a machine. It knows
two things: when the machine pushed last, and what the sync check of its last import said (`_sync.json`).

## What the hub makes of them

The hub judges each machine once (`src/relic5/machines.py`): `relic5 status`, `freshness.machines.<name>.state`. The Home
page, `relic5 doctor` and the hub's own warnings all follow that one word.

| state | when | Home | needs you? |
|---|---|---|---|
| `ok` | it pushed within a week | green | no |
| `mismatch` | its last check found other counts on the hub than on the machine, less than a week ago, and no push came after it | red | yes: import there again, then compare |
| `late` | no push for a week | amber | yes: import there |
| `away` | no push for a week, and it is an occasional machine | grey, "away 13 d" | no |
| `stale` | its last check said MISMATCH, but that is older than a week, or a push came after it | grey, "check stale" | no: its next import compares again |
| `unknown` | no push seen | grey | look why |

- `relic5 import` sends its check at once. `relic-chain` checks after its push, and the result reaches the hub with the
  *next* push. A MISMATCH from relic-chain is therefore always older than the last push, and shows as stale: read the
  machine's own log (`relic-chain.log`), or run `relic5 import` there.
- A push to the hub is manual (docs/IMPORT.md), so a push some days old is normal for every machine.

## Add one

On the new machine, with `relic-scan`, `relic-extract` and `relic5` installed (docs/CLI.md, "Install"):

```sh
mkdir -p ~/.config/relic5
echo mini > ~/.config/relic5/machine                     # its name: a-z, 0-9 and "-". The hub files its rows under it
echo you@your-hub > ~/.config/relic5/hub-ssh             # where to push ("local" on the hub itself)
echo http://your-hub:8795 > ~/.config/relic5/hub-url     # where to read
RELIC5_NEW_MACHINE=1 relic5 import                       # the first time only
```

Without `RELIC5_NEW_MACHINE=1` the push of a name the hub has never seen is refused. That is on purpose: once a push by
hand took the computer's own name and opened a second folder beside the real one. From the second time on it is just
`relic5 import`. Outside the owner's tailnet the machine also needs a token (`relic5 token new mini` on the hub).

## One that comes and goes

A laptop, or a box that is off most of the time. On the hub:

```sh
relic5 occasional                  # which ones are marked
relic5 occasional mba white        # mark them
relic5 occasional --not white      # white is always there again
```

It is one line in the hub's own settings, `~/.config/relic5/hub.json` (`{"occasional": ["mba", "white"]}`,
`RELIC5_HUB_CONFIG`). Nothing changes on the machine, the hub needs no restart, and a backup of the hub carries it.

An occasional machine that has not pushed for a week is `away`. While it is away:

- it is no problem on Home and in `relic5 doctor`, and it is in no warning, whatever its last check said;
- its older `relic-scan`, `relic-extract` and `relic5-push` are not held against the other machines;
- a month that waits only for its seal is no warning. The month itself stays "sealing" until the machine is back.

When it is back it imports like any other (`relic5 import`), and from then on, for a week, it is judged like any other.
On the machine itself `relic5 doctor` does say how old its last push is: it is there now, and its newest history is not
on the hub yet.

## Retire one

Only when its history should leave the search. The rows that no other machine holds are not found any more, so a
computer that is gone but whose history you still want is an occasional machine, not a retired one.

The three steps of docs/RETIRED.md, on the hub, with `old` as the machine:

```sh
# 1. stop it: on the machine, remove whatever starts an import there (launchctl bootout …, systemctl --user disable --now …)
# 2. keep it: move the folder, never delete it
mkdir -p ~/relic5/attic && mv ~/relic5/parts/old ~/relic5/attic/old-$(date +%Y%m%d)
# 3. name what took its place: another machine, or 'nothing: <reason>'
relic5 seals --retire old --succeeded-by m5 --why "its homes moved to m5"
relic5 index --wait                # the months are built again without it
relic5 seals --verify              # nothing misses its parts
```

Before step 2, check that the successor holds its rows. Step 3 keeps its seals in `index/_seals/retired.json` and takes
the occasional mark away. Then add one row to the ledger in docs/RETIRED.md.

The way back: `mv ~/relic5/attic/old-<date> ~/relic5/parts/old`, then `relic5 index --wait`. A push from a retired machine
is refused like that of a new one.
