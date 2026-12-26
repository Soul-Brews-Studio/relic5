# A key that can push one machine, and nothing else

A push is rsync over ssh. With an ordinary key that is also a shell on the hub: whoever holds the key of one machine reads and changes
the history of all of them, and the hub's tokens. `relic5 receive` makes it smaller (#502). It is the one command that sshd runs for that
key, whatever the machine asks for, and it takes files for that machine only.

```
restrict,command="/home/hub/relic5/app/.venv/bin/relic5 receive mini" ssh-ed25519 AAAA... mini
```

- **`mini`** is the machine's name (`~/.config/relic5/machine` there). It is read here and nowhere else: a push that calls itself something
  else is refused, and says which name the key has.
- **The path is written out,** to the Python `relic5` in the hub's own checkout. sshd starts it without a login, so `~/.local/bin` is not on
  its `PATH`.
- **`restrict`** takes away the rest: a terminal, and tunnels through the hub to other machines (OpenSSH 7.2 or later).
- A store that is not `~/relic5`: `relic5 receive mini --root /data/relic5`. It has to be a folder of a disk, not a bucket.

## Move one machine

Nothing has to change at the same time everywhere. A machine whose line you have not touched pushes as before, and a new `relic5-push` works
with both kinds of key.

1. **Both sides up to date.** The hub needs a relic5 with `receive`: `~/relic5/app/.venv/bin/relic5 receive` prints its usage. On the machine
   renew every `relic5-push` (`which -a relic5-push`); an older one is refused, and the reason says so.
2. **A key of its own,** made on the machine: `ssh-keygen -t ed25519 -N '' -f ~/.ssh/relic5-push`.
3. **On the hub,** put the line above with the new public key into `~/.ssh/authorized_keys`. The old key stays for now.
4. **On the machine,** let ssh use the new one for the hub, and only that one. An agent would offer the others first, and sshd takes the first
   that it knows:

   ```
   Host hub.example.ts.net
     IdentityFile ~/.ssh/relic5-push
     IdentitiesOnly yes
   ```

5. **Try it:** `ssh relic5@hub.example.ts.net` has to say "no shell with this key", `bin/relic5-push -n` lists what would go, and
   `relic5 import --wait` comes to its end.
6. **Then take the old key** out of the hub's `authorized_keys`. Until you do, whoever has it still has a shell.

**The way back** is the old line: take `restrict,command="..."` away from the key, or the `Host` lines out of the machine's `~/.ssh/config`
while the old key is still on the hub. The files on the hub are the same either way.

## What works with it, and what does not

| | |
|---|---|
| `bin/relic5-push`, `relic5 import` (also `--wait` and `--lazy`), the skip list | as before |
| an index after the push, for a hub that does not index by itself | as before; what it prints stays on the hub |
| `RELIC5_HUB_INDEX` with a command of your own, `RELIC5_HUB_PYTHON`, `RELIC5_DEST` | no: the hub decides |
| `relic5 embed`, when it sends vectors to the hub | no: they belong to all machines. Let the hub embed by itself (docs/EMBED-ENGINES.md) |
| `bin/relic5-backup`, `bin/relic5-month-recap`, `bin/relic5-mirror`, `just hub-switch` | no: they need an ordinary key. Give them one of their own, on the machine where they run |

Two small differences in the files. Their rights are the hub's own (its umask), not those of the machine. And a link among the memory notes
does not go; with an ordinary key it arrives as a link to nothing.

With a [skip list](IMPORT.md#keep-a-session-at-home-the-skip-list) the hub first puts aside what it has of the listed sessions. An ordinary key
sends the program for that along. With a limited one only the question goes, and the hub's own `skiplist.py` answers it. When the two have
different rules for it, the push stops before it sends anything and asks you to bring both up to date.

## What somebody with such a key can still do

- **Change this machine's own part:** other rows, false ones, empty files in place of good ones. Not delete, but overwrite. The way back is a
  backup (docs/RESTORE.md).
- **Write rows that name another session.** They are filed under this machine, so a search shows whose they are.
- **Fill the disk, and keep the hub busy** with indexes. While a push says that it runs, the hub waits with its index, ten minutes at most
  for each such line.
- **See that the hub is there:** its home folder, the version of relic5, and whether this machine's own folders exist. No file comes back.
- **Send whatever it likes to rsync** and to the programs that read parquet and JSON. A hole in one of those is a hole here: keep the hub's
  rsync up to date.

Reading is another door: a machine that searches does so with a token (docs/SELF-HOSTING.md), and that one sees the history of all machines.

## How it says no

Exit 3 and one line, `relic5 receive: refused: ...`, which is the last line of the push. What it knows is a short list at the top of
`src/relic5/receive.py`, with the options of rsync that are not on it and why. The request is taken apart as words and never given to a shell.
