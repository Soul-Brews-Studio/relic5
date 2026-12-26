# IMPORT: feeding the hub by hand

Nat, 2026-10-26: "remove all auto run", then "we just do manual", then "go fully manual, no auto import".
No machine feeds the relic5 hub by itself any more: m5's LaunchAgent is retired, white's `relic-chain.timer` is
disabled and mba's `studio.soulbrews.relic-chain` is booted out (relic4-scan, `docs/MANUAL.md` there). An import runs
when someone runs it, so the hub does not warn about an old push: `push_age_s` just says how old it is.
That is still so. What the hub does by itself since #442 (2026-12-24) comes after a push: it indexes and embeds what arrived
("After the push" below). One machine is an exception since 2026-12-26, by Nat's decision: the MacBook Air sends every 10 minutes
("A machine that sends by itself").

## Run one

```sh
relic5 import                      # the Rust CLI (docs/CLI.md); `relic5-import` still works and calls it
```

Once per machine: `echo m5 > ~/.config/relic5/machine` (the same file `relic5-push` reads), and `just cli` (docs/CLI.md). `RELIC5_MACHINE=…` still overrides the file.

`relic5 import` is part of the Rust CLI (`cli/src/import.rs`). Until 2026-10-26 it was `bin/relic5-import`, a Bun
script; that name is now a two-line shim to `relic5 import`.
The machine name is required (no hostname fallback): it is the name the hub files the rows under. A wrong name puts the rows under
another machine (that happened once, see `m5-nat` in docs/RETIRED.md). The hub it asks what it holds is the one
in `~/.config/relic5/hub-url` (or `RELIC5_URL`), the one it pushes to is in `~/.config/relic5/hub-ssh`. Neither is built in:
without one of them an import stops at once, exit 2, and names the file to write.

## What it does

relic-chain's steps, once, with one push. With a hub that indexes by itself (`queue.auto` in its `/api/status`) an import
is over after the push, and the last three steps are the hub's; with an older hub, or one where that is turned off, the
import does all of them:

| step | command | what it does |
|---|---|---|
| scan | `relic-scan run` | finds every agent home, parses new and grown transcripts, writes `~/.relic-scan/meta` and the map. Draws its own RELIC·SCAN box on the terminal; the import reads the run's summary from the last `job: "index"` line of `~/.relic-scan/_scans.jsonl` |
| extract | `relic-extract run` | cuts the new rows into chunks. Its `after` hook is not used: on m5 it is commented out in `~/.arra/relic.toml` (old line kept there, backup `relic.toml.bak-20261026-after`) |
| push | `bin/relic5-push` | sends this machine's parts to white (only changed months move), without the sessions on its skip list (below) |
| index | on the hub: `relic5 index --wait` | the hub takes the push into its index, so the sync below sees it at once. The hub is named in one place, `RELIC5_HUB_SSH` or `~/.config/relic5/hub-ssh` (no built-in hub: without it the import stops). When that names this machine and this account (or the hub's `/api/status` says `hub_machine` is this machine, and its store is not another account's), push and index run here, no ssh; otherwise over ssh with the hub's checkout, or the command in `RELIC5_HUB_INDEX` when set |
| embed | `relic5 embed --limit 20000` | vectors for chunks that have none, on the ANE. AC power only; skipped on battery |
| sync | `relic-extract status --json` against `/api/status` | waits (up to 3 minutes) until, for each of text, thinking and tools, the hub holds at least what this run pushed and at most what this machine holds now (another pass may cut more beside this one). A stream that reports `error` never matches |

`relic5 import --wait` stays until the hub has indexed and embedded this push, at most 10 minutes, and ends with the sync
check. Use it before you search for what was written a minute ago, or in a script that needs the result.

`relic5 import --lazy` is for a timer, and nobody waits for it ("A machine that sends by itself").

Every stage shows a spinner and its time, then `✓` or `✗ rc=N` with its last line. The run ends with one
RELIC5·IMPORT box: the hub's counts for this machine, the scan and cut figures, when it pushed, the newest row and
how far behind it is, and SYNC OK or MISMATCH. The border is amber when a stage failed or the counts disagree.
Every stage's output is appended to `~/Library/Logs/relic-chain.log` (or `RELIC_CHAIN_LOG`) in relic-chain's line format
(`chain start (m5)`, `run: scan …`, `run: done in Ns`, `… part(s) cut …`, `chain end`, `SYNC OK …`), so
`relic-scan ops` shows a manual import as a pass. The SYNC verdict is also written straight to the hub
(`parts/<machine>/_sync.json`, the file `relic5-push` fills from the log): it comes after the push, and with no loop
there is no next pass to carry it.

On m5, run a pass as `relic5 import`, not `~/.local/bin/relic-chain`. m5's relic-extract `after` hook is off, so
relic-chain there pushes without indexing, and a hub without the queue warns "parts newer than its manifest" until
`relic5 index` runs on it (seen 2026-10-26 08:19).

Exit code: 0 when every stage ran and the sync agreed; 1 when a stage failed; otherwise the sync result.

## After the push: what the hub does by itself

| lane | when | what |
|---|---|---|
| index | at once after an import (the hub looks every 10 s, and waits while a push runs); after lazy pushes at most once an hour | `relic5 index --wait` as a process of its own: search by words has the new rows when it ends |
| embed | after each index, when texts or memory notes have no vector | the first good embedder of the hub's list that answers (docs/EMBED-ENGINES.md), 2,000 texts at a time, then the vector tables once: search by meaning |

- **A lazy push** is one that nobody waits for, such as a send every 5 minutes: `relic5 import --lazy`, or `RELIC5_PUSH_LAZY=1 relic5-push`. One index
  writes the whole open month anew (0.9 GB, and 0.8 GB for its vectors, on a store of 1.6 million texts), so an automatic
  push without that mark costs that much every time. The hour is `RELIC5_AUTO_INDEX_EVERY`, in seconds, in the hub's
  environment. The Live page needs no index: it has the rows as soon as they are pushed.
- **Git commits** are cut like the messages, this month and before (#456): new ones cost about 4 s among 1.3 million. An older
  one that comes late, and the turn of the month (two weeks after it), build the whole history once: about 40 s and 1.4 GB.
- **To see it:** the Queue card on Home, `relic5 pending`, or `queue` in `/api/status`. The file behind it is `logs/queue.json`.
- **When it stands still**, the card and the hub's warnings say why. A run that failed is tried again after 1, 5, 15 and then
  every 60 minutes (an embedder that is off: 1, 5 and then every 10), also after a restart. `relic5 index` by hand works at any time, and so does
  `relic5 embed`; the hub sees that it was done.
  A text that the embedder fails on in three runs is passed over (`logs/embed-failed.json`; without that file all are tried again).
- **On a machine that does other work too,** let the hub begin only when enough memory is free: `"index_free": "6GB"` in the
  hub's `~/.config/relic5/hub.json` (or `RELIC5_AUTO_INDEX_FREE`; read at every start of a run). An index takes 5 GB on a store
  of 1.6 million texts. The Queue card says so while it waits, and after an hour it begins all the same.
- **To turn it off:** `RELIC5_AUTO_INDEX=0` in the environment of the hub's server, and a restart. Imports do all steps by
  themselves again from that moment. A mirror (`bin/relic5-mirror serve`) and a copy of a hub have it off: their index comes
  with the store.
- **Before a hub gets a version with this,** mark the automatic pushes to it as lazy, and register an embedder on it.
  Without one the index goes on by itself, and texts wait for a `relic5 embed` as before.

## A machine that sends by itself

Whether a machine does that is its owner's decision. Then a timer runs `relic5 import --lazy`, every few minutes (#527):

- **It is scan, extract and push,** with the skip list and without the folders that macOS would first ask about, as by hand.
- **The push says that it is lazy,** so the hub indexes at most once an hour for it (above). An import without `--lazy` makes the hub index at
  once: every 10 minutes that would be 144 times a day, and some 2 GB written each time.
- **It asks the hub nothing.** The machine needs its name (`~/.config/relic5/machine`), `hub-ssh` and an ssh key that the hub takes, and no token.
  The hub has to index by itself: one where that is turned off gets the push, and nobody indexes it.
- **It meets another import?** Then it ends, exit 0, and the next one sends. An import by hand waits until the one that runs is through.
- **It cannot stand still for good.** An ssh gives up when the hub has said nothing for a minute, as after a lid that was closed, and a step that
  has not ended after an hour is stopped. That matters because launchd starts no second one while the first runs.
- **It says one line:** what it sent, or which step failed and why, and which folders were not read. The rest is in `relic-chain.log`.

A sample for a Mac is `deploy/launchd/studio.soulbrews.relic5-import.plist`; how to start it and how to stop it stands in it. Do the first
import by hand, and look at what goes (`relic5-push -n`). An older timer (`relic-chain`) goes in the same step.

## Keep a session at home: the skip list

Some sessions should not leave the machine they were written on. Name them on that machine, one a line, in
`~/.config/relic5/skip-sessions` (`RELIC5_SKIP_FILE`): the session's id, or its first 8 or more characters with a digit among
them (of a Codex session the whole id: it begins with the time, and all sessions of the same minute begin alike). A `#`
begins a remark. There is no such file by default.

**First bring every `relic5-push` of that machine up to date**: one that does not know the list sends everything. This prints
the old ones, and `relic5 import` does not start while there is one. (relic-extract's `after` hook, where it is in use, may name
one in another place: renew that too.) The hub needs no new version to keep a session at home, but an older hub counts what it
has put aside twice once the session is off the list again. (With a [limited key](LIMITED-KEYS.md) the hub uses its own copy of the program for
this, and a push stops when that one has another rule than the machine's.)

```sh
grep -sL skip-sessions bin/relic5-push $(which -a relic5-push)
cp bin/relic5-push ~/.local/bin/ && just cli      # renews the installed copy, from an updated checkout
```

Then name the session, and ask before you send:

```sh
printf '\n%s\n' '1234abcd   # a remark for yourself' >> ~/.config/relic5/skip-sessions
bin/relic5-push -n | grep -E '^(skip list|hub) '
```

```
skip list      ids=1 unmatched=0 sessions=14 forks=0 text=310 thinking=22 tools=871 notes=2 readings=0
hub keeps      text=280 tools=800 sessions=12 (from before they were listed, in m5-kept-import)
```

That is what stays here, and what the hub has of it from earlier. From now on `relic5-push`, and so `relic5 import`, sends
nothing of that session and of every session under it (subagents, and theirs; also one that worked in its scratchpad):

- its rows in `text`, `thinking` and `tools`, and the same messages in another session: a fork takes its parent's messages
  along. The push names such a session (`forks=`). (Two sessions that have only got the same short answers of tools, each in the
  same millisecond, are none.) What is new in a fork is its own, except its title: list the fork too if
  that should stay. Claude Code also writes down what it sends to the model (`api-request-blob`), and the first request of a
  fork has the whole conversation again: of a session with messages of a listed one, these copies stay here, all of them. So
  does what came while the model was at work (`queued_command`): relic-scan has that in the listed session only as a part of
  a request, so nobody can say of which of the two it is. A fork of a compacted session has only the summary of what was
  before; it is known by that, for it names the transcript. A Codex fork and a Codex sub-agent stay whole, because their
  copies have a time of their own. An older Claude Code began the file of a resumed session with the lines of the old one:
  when the resumed one is listed, these lines stay here too, and the push names the old one like a fork;
- its rows in the session table: title, folder, times;
- its session readings, those of a fork, and the readings of each stretch of time in which it wrote something, or in which a
  fork sent it to the model again;
- the memory notes and vault notes that have its id, or the first 8 characters of it, in them (`originSessionId` says who
  wrote a memory note, and a retrospective names its session), in their name or path, or in the name of their project; and the
  `MEMORY.md` of a folder with one.

**Who was held back is written down** beside the list, in `skip-sessions.known`: ids, times, where their transcripts lay and
how long they were, and a hash of each message, no words. Claude Code deletes a transcript after 30 days, Codex archives one, and a new index of relic-scan begins without them.
Then nothing else says that a fork or a sub-agent was of it. So this file belongs to the list: the push must be able to write in
that folder, and it does not start when it cannot read the file, or when the file is gone. To begin anew, from what is still
there, move the file away and remove `~/.relic-extract/.push`.

`relic5-push` sees to it (`src/relic5/skiplist.py`), so it does not matter which `relic-scan` and `relic-extract` made the
parts, or that they were cut before you listed the session. On this machine everything stays as it is. The import box says
how many sessions and rows stayed here, `relic5 status` too (`versions.<machine>.skipped`: numbers, no ids). The hub is asked
what it has of them. That question has the ids, those of the sessions under them and of their forks, the keys (hashes) of the
messages, and the stretches of time of the readings. The hub keeps no list.
The first push with a list takes some minutes longer: it looks for secrets in every month it had to write again.
Later ones read the whole open month too, because its file is a new one after every import, but the check for keys tests only
the texts that did not pass it before: `.secrets-clean/` beside the parts has a hash of each that did, made with the rules in
force. A row that changed, another rule or a damaged file there means that the text is tested again. The skip list takes nothing
over: a new fork or subagent can change whose an old row is.

**What the hub has already stays there.** A month is one file, and the push replaces it by one without these rows (the index
run after it says `parts re-cut under an unchanged seal`). Before that the hub puts the rows it has of them into a folder of
its own, `parts/<machine>-kept-import/`. It makes that folder from its own copy; nothing is sent for it. So a search finds
what it found before, and nothing newer of the session arrives. A month of which this machine has no file any more is not
replaced, so it stays as it is, and the push counts what it has of them (`hub also has`).
What a store still has of the sessions on the list, `bin/relic5-where-rows ~/relic5 ~/relic5-backup` counts, for each snapshot
of a backup too (`--ids 1234abcd` on a machine without that list). It only reads, and prints no id and no text.
Whether those rows go too is a decision for you. If they should, on the hub:

```sh
cd ~/relic5 && a=attic/kept-$(date +%Y%m%d-%H%M%S) && mkdir -p "$a"
mv parts/m5-kept-import "$a/parts"
[ -e readings/m5-kept-import.jsonl ] && mv readings/m5-kept-import.jsonl "$a/readings.jsonl"
[ -e readings/sessions/m5-kept-import.jsonl ] && mv readings/sessions/m5-kept-import.jsonl "$a/session-readings.jsonl"
relic5 index --wait
relic5 index --vectors --wait
```

That does not take what `hub also has` counts: those rows are in the files of `parts/<machine>/` itself. Its memory notes are
single files there (`parts/<machine>/memory/`). Older generations of the index, the logs of searches, and every backup, mirror
and offsite copy from before still hold what they held.

**When it is not sure, it sends nothing at all**, and its last line says why:

- the list cannot be read, or its folder cannot be entered; it is a pipe; `RELIC5_SKIP_FILE` names a file that is not there;
- a line is no session id, or the word is in the names of more than 20 sessions;
- there is no session table, or relic-scan wrote a month after it: its last run died before it came to its end (or one is going
  on), and the table does not know yet who is new under a listed session. Run `relic-scan run`;
- `~/.relic-scan` lacks a month in which a listed session wrote, or has no row of it there any more, or only what its
  subagents wrote: the index is a new one, and the transcript is gone. The parts, or the hub, still have such rows. Only
  relic-scan's month says which fork took messages along. No run makes it again. Put the file back, and then `relic-scan
  run`; or begin a new index and bring the rows of the old ones in: move `~/.relic-scan` away, `relic-scan run`, and
  `relic-scan carry` with the one that you moved and with the older one that has the month. (Do not carry into an index that
  goes on without the month: it would have less of the other sessions there, and the push would take those rows off the
  hub.) If they are gone for good, say so once with `RELIC5_SKIP_LOST="2026-10"` before the command, and list the forks of
  the session as well: nobody can find them any more. The word is remembered for that month of those sessions (one that you
  give to a dry run is not, here and below).
  (Has relic-scan no month at all, then no word helps: move `~/.relic-scan` away and run `relic-scan run`);
- a transcript of a listed session is gone, and somebody went on in a fork of it. That fork can have messages from after the
  last `relic-scan run`, which look like its own. The push names the fork: list it too. If you know that it has none of
  those, `RELIC5_SKIP_LOST` with its id lets it go, without the messages that are known to be of the listed one. (It can
  also be the session from which the listed one was forked: let that go.) A Mac knows when a file was made, and a fork's is
  made after the lines that it takes along. So there the push asks only about a fork with a line that is older than its file
  and that nobody knows, or whose own file is gone or was moved here from another machine. No question is a fork that a push
  has seen while every transcript of the listed session was there, nor one that has a message which somebody wrote in such a
  fork: it was made from that one, and has no more of the listed session.
  A copy of the listed transcript does not help, however new it is: in another home, or put in its place out of a backup or by
  `bin/claude-sync`. (Only a Mac can tell such a one from the first, and only until somebody goes on in it.) A transcript that was
  moved within its home is not gone;
- the hub knows sessions under a listed one that this machine has lost sight of. It names them: list them too;
- relic-scan wrote its index while the push was reading it: run it again;
- it cannot write down who is held back, or what it wrote down is gone;
- no python with DuckDB here or on the hub, or the hub is an `s3://` address.

An id that names no session here is no such case: the same list may serve several machines. The push and the import box say it
every time (`unmatched=`), since it may be a typing error, or a session of which nothing at all is left here, or only a note
that names it. Does its transcript come later, then it stays here from that very push on: every push looks for all of them anew,
and takes nothing over from a dry run.

**What the list does not cover:**

- Another machine or login with a copy of the transcript: each one that pushes needs the list too.
- A session that a listed one started or prompted by a command (`claude -p`, `codex exec`, an agent in another pane). It has an
  id of its own, and relic-scan does not write down who began it. List it as well.
- The session that carries out its plan ("Yes, clear context and ..."): it begins with the whole plan. The push names it
  (`plans=`) and sends it. List it as well.
- A Codex fork or sub-agent whose transcript was deleted before the first push with the list: only its first lines said whose
  it is. The push counts such transcripts (`unclear=`). A fork that names no other session there is sent, and not counted.
- The forks of a session that you list when everything of it is gone, here and on the hub, or when a new index of relic-scan has
  found only a part of it, like an older copy in another home: nothing says any more what they have of it. List them as well.
- What others wrote about it: a session that read it, or searched for it, has that text in its own rows. So do commit
  messages, the vault notes and memory notes that do not have its id in them, and the backup of the Discord channel in which a
  bot's session talked.
- The other ways out of a machine: `relic-scan`'s S3 export, and relic-extract's readings, which give sessions to a model on
  another computer. Neither reads this list.
- `relic-chain`. Its SYNC check does not know the list and will say MISMATCH: use `relic5 import` on a machine that has one.

To send a session after all, take its line out. The next push sends its months whole again; what the hub had put aside is then
there twice and counts once, so that folder can stay. Move it away only when no session is on the list any more and this
machine still has those months: it holds the rows of every session that was ever listed.

## Whole folders

Two more lists beside the skip list say it for whole folders, and for **everything** that a push sends: sessions, Claude Code's
memory notes, CLAUDE.md, AGENTS.md and skills, the commit lists of repos, the notes of vaults (#528).

- `~/.config/relic5/skip-folders` (`RELIC5_SKIP_FOLDERS`): what lies in one of these, or below it, stays. The rest goes.
- `~/.config/relic5/only-folders` (`RELIC5_ONLY_FOLDERS`): **only** what lies in one of these goes, a new folder never by itself.
  An empty list, or one that cannot be read, sends nothing.

With more than one list, a thing goes only when all of them let it. One folder a line, `#` begins a remark:

```
/opt/Code/github.com/acme/widget           # its path; ~/Code/widget too
-opt-Code-github-com-acme-widget           # or its name below ~/.claude/projects
/opt/Code/github.com/acme/widget-*         # a star: any characters of one folder's name. */acme/widget: wherever it lies
```

It is the whole name: `widget` is not `widget-tools`, and in only-folders not `widget/web` either.

**Then look at what goes, before you send:** `bin/relic5-push -n` names each folder with its number of sessions, the lines that
name nothing here (a typing error), and how much of the notes, rule files and commit lists goes. The first line of every push
says which lists were in force.

- **A session** belongs to the folder where it began. Its transcript has to lie in that project too: a link to a session of
  another folder does not go. Its subagents go and stay with it.
- **A session in skip-folders counts like one on the skip list:** what a fork elsewhere took along of it stays, and so does a note
  that names it. It is remembered while the line stands.
- **What nobody can place stays,** with either list: a session that does not say where it began, a note of a vault that is gone, the
  notes of a project whose name can be two folders (`widget-tools` and `widget/tools` are called alike below
  `~/.claude/projects`; the name itself on a line lets both go).
- **With only-folders** the account's own CLAUDE.md and skills go only with a line `~/.claude`, and Codex sessions only with
  `~/.codex/sessions` as well: Codex keeps its transcripts by day. Discord and the readings of whole hours stay.
  `relic5 import` lets relic-scan read nothing but these folders (it still notes which vaults there are).
- **What the hub has already stays there,** as with the skip list. Rule files and commit lists that it has are not taken away either.
- **Every `relic5-push` of the machine has to know the lists.** `relic5 import` does not start while there is an older one.

## Folders that macOS guards: Desktop, Documents, Downloads

macOS lets a program into these only after a person has said yes. It asks on the screen when an app's first program opens one, and
that program waits for the answer. Nobody may be there, so an import never makes macOS ask (#490): a folder that nobody has decided
about is left out of the scan, and the import says `not read: ~/Documents, …`. What is known from there stays, and what is new there
waits for an import that may read it. Few machines have anything there: an agent keeps its sessions in `~/.claude`, `~/.codex` and
the like, whatever folder it works in.

To have them read, say yes once in the terminal you import from: `ls ~/Desktop ~/Documents ~/Downloads`. Or give that terminal Full
Disk Access (System Settings, Privacy & Security). What counts is the app an import is started from: the terminal, Ammi, or for
`relic5 link` as a LaunchAgent the shell that launchd starts.

## Is the hub current?

```sh
bin/relic5-hub-get -fsS /api/status \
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
