# SYNC: have machines import from the hub

```sh
relic5 links              # who is registered, who is here, how the last call ended
relic5 sync m5            # m5 imports now, and this follows it to its end
relic5 sync --all         # every machine that is here, and the hub's own
```

A machine that runs `relic5 link` keeps one request open at the hub. When somebody says `relic5 sync`, that request comes back
with "import". The machine then runs its own `relic5 import`, as if by hand (docs/IMPORT.md), and says how it goes. Nothing
listens on the machine: no port, no ssh from the hub, and it may sit behind any router. There is no timer either: an import
happens because a person asked for it.

## Set up a machine

1. It can import by hand: `~/.config/relic5/machine`, `hub-url` and `hub-ssh` are there (docs/MACHINES.md). Its `relic5` is
   v26.12.26-alpha.144 or newer: an older one waits for macOS' questions (docs/IMPORT.md). In its checkout, for both parts of it:
   `bin/relic5-install-cli --core --engine rs`.
2. It has a token of its own. On the hub: `relic5 token new m5-link`; on m5: the line `<hub url> <token>` in
   `~/.config/relic5/token` (0600). A hub has one line in that file, and the first one counts: replace an old one. The name of the
   token decides: m5 registers with one called `m5`, `m5-cli` or `m5-link`. It needs none on the owner's tailnet when it is called
   m5 there too and the hub's doors are open (docs/SELF-HOSTING.md).
3. `relic5 link` says `online`. Ctrl-C ends it. An import that runs goes on.

To keep it running on a Mac: the menu bar app does it by itself, on every Mac that is not the hub (docs/TRAY.md). Without the app
there is a LaunchAgent, `deploy/launchd/studio.soulbrews.relic5-link.plist`: its first lines say how to start it, how to switch it
off for good, and where its log is. With both, one of the two holds the line and the other one keeps out.

On Linux, `~/.config/systemd/user/relic5-link.service`:

```ini
[Unit]
Description=relic5 link: import when the hub calls

[Service]
ExecStart=%h/.local/bin/relic5 link
Restart=on-failure
RestartSec=60
# 75: another one of this account runs. 2: this machine has no name yet
RestartPreventExitStatus=2 75
# an import that runs is not stopped with it
KillMode=process

[Install]
WantedBy=default.target
```

`systemctl --user enable --now relic5-link`, and `loginctl enable-linger` if it shall also run while nobody is logged in.

## What a call can do, and what not

- **"import" is the only word.** No path, no command and no argument goes over the line, in either direction: the hub refuses a
  call with anything else in it, and so does the machine. The machine decides what it sends, and its skip list holds as always.
- **It asks nothing on the machine's screen.** A folder that macOS guards, and that nobody has decided about, is left out of that
  import (docs/IMPORT.md).
- **Who may call:** the hub's own machine, a node of the owner's tailnet, or somebody signed in with a passkey. The token of
  another machine may not. The hub's own machine is the one that tailscale names there; where that is not what the hub's
  `~/.config/relic5/machine` says, start the hub with `RELIC5_HUB_MACHINE=<that name>`.
- **Who may register as m5:** only m5, see above. And m5 takes a call only from the hub that its own `hub-url` names.
- **A call is never kept for later.** A machine that is not here is not called. One that does not take the call within 60
  seconds, such as a laptop that has just gone to sleep, does not import when it wakes up. When the hub starts anew in that time,
  the 60 seconds begin again, and 2 minutes after the call it is over in any case.
- **One call at a time.** Who calls a machine that already works gets the same call. One that says nothing for 15 minutes
  counts as failed; the hub believes it again when it does speak. The hub does not know of an import that somebody began by hand
  there, nor of one whose `relic5 link` was ended meanwhile. Two that meet do no harm: they share a lock, and the one that finds
  it taken ends with "another import runs there".
- **An import that hangs keeps its call open,** and so its machine busy. End `relic5 import` on that machine, and the call is over.

## A machine that imports into a store of its own

When `hub-ssh` there is `local` and `hub-url` names another machine, its import does not reach this hub. `relic5 links` says
"own store". The hub can fetch it afterwards with `bin/relic5-fetch` (#468). From where, only a file on the hub says, never the
machine: `~/.config/relic5/fetch-from`, a line for each.

```
white you@white
old   /mnt/old-store
```

`relic5 sync white` has white import, and then fetches it. A machine in this file that never registered is only fetched.

## What the hub keeps

- `~/.config/relic5/links.json` (0600; `RELIC5_LINKS_JSON`): for each machine since when it is here, when it was last seen,
  its relic5 version and system, whether it has its own store, the name of its token (not the token), and its last call. At
  most 64 machines. To forget one, stop the hub, take it out of the file, and start the hub.
- A job for each call in `logs/jobs.jsonl` (verb `sync`), which `relic5 log` and the Jobs page show. One that nobody took ends as
  `missed`, which is no failure. One that failed is over when that machine has synced or pushed since.
- A machine is "here" while its request is open, for 40 seconds after it, and for 2 minutes after a word about an import that runs.

On the machine: `~/.local/state/relic5/link-import.log`, what the last such import printed, and `relic-chain.log`, all that its steps said
(docs/IMPORT.md). The hub gets none of those words, because it keeps what it gets and shows it to every reader, and an error can name a
file or an entry of the skip list. It gets the step, the exit code, and a reason out of a short list ("no ssh connection to the hub", "the
skip list there stopped it").

## For a program

`relic5 link --json` writes one JSON object a line, `{"event", "at", "hub", "call"?, "step"?, "line"?}`. With `--stdin-alive` it
ends when its stdin closes, so it never outlives the program that started it.

| event | what happened |
|---|---|
| `online`, `offline` | the hub answers, or it does not: asked again after 2, 5, 10, 30 and then every 60 seconds |
| `refused` | it says no, and `line` says why: asked again every 5 minutes, and in the first 5 of them every minute when it wants a token |
| `old-hub` | it is older than `link`: asked again every 10 minutes |
| `call`, `step`, `done`, `failed` | an import on a call: who called, where it is, and its end in one line |

A new address in `~/.config/relic5/hub-url`, or a token file that was written anew, ends each of these pauses within 3 seconds: a
machine follows a hub that has moved by itself (#520).

It ends with 0 on SIGTERM, 130 on Ctrl-C, 75 when another link of this account or of this machine runs, and 2 on wrong use.

`relic5 sync … --json` writes `{"machine", "state", "step"?, "line"?}` with the state `called`, `importing`, `fetching`, `done`,
`failed` or `away`, and at the end `{"machine": null, "state": "end", "ok", "failed", "away"}`. It ends with 1 when something
failed; a machine that is away is a failure only when it was named. `--no-wait` returns after the call and fetches nothing.
