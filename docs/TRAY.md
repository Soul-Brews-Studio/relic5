# Ammi: relic5 in the menu bar

<img src="ammi/panel-linked.png" width="260" alt="The panel: how the hub is, the search, one row for each machine, the last 24 hours"> <img src="ammi/panel-search.png" width="260" alt="A search in the panel, the words that were found are marked"> <img src="ammi/panel-import.png" width="260" alt="An import of this Mac: its steps, a bar with the time left, and what it prints"> <img src="ammi/popup.png" width="120" alt="The small helper that shows up while the hub works">

A small Mac app (`tray/`). It says in one line how the hub is, finds anything from anywhere, and asks the machines for what
is new. Ammi is the ammonite in the menu bar; its shell has one chamber for each month in the store.

```sh
just tray        # builds it, puts it into /Applications and opens it (needs Xcode or its command line tools)
zsh tray/make_app.sh /Applications && open /Applications/Ammi.app        # the same without `just`
```

It reads the same files as the `relic5` command: `~/.config/relic5/hub-url`, `token` and `machine`. There is nothing to set up
in the app. The buttons run this Mac's own `relic5`, so that has to be there too (`just cli`).

**A Mac that has never sent anything** needs more than that: `just cli` brings neither `relic-scan` nor `relic-extract`, and the
first import of a machine that the hub does not know is made by hand. [MACHINES.md, "Add one"](MACHINES.md#add-one) has all of it.
After that the button does the rest.

## What it does

- **⌥⌘K** opens it from any app, with the cursor in the search. Arrows choose, return opens the message in the browser,
  ⌘return opens all results, esc clears and then closes. The same words said several times in one session are one row, with
  their number.
- **How the hub is**, in words. If something needs a person, it says what, and **Copy** puts a text on the clipboard that an
  agent can work with. What nobody has to act on is counted below ("5 warnings", or "5 more warnings" under what needs you), and a click shows it.
- **The machines:** when each one sent last, which one is the hub, and which one is this Mac. The button on a row asks that machine for what is new: it reads its own sessions and
  sends the rows; the index and the embeddings are made on the hub. A machine has a button when it stays in touch with the
  hub, which this app does by itself on every Mac that is not the hub (`relic5 link`, #473). "occasional" is a machine that may stay
  away as long as it likes, by its setting on the hub ([MACHINES.md](MACHINES.md#one-that-comes-and-goes)); "is not there" is one that does not answer a call now. Only the hub's own Mac may call,
  so elsewhere there is "Import this Mac" instead. **Stop** ends what the app started; a machine that was called goes on.
- **An import of this Mac shows what it does:** reading, sorting and sending, each with what came of it and how long it took, a
  bar with the time that is left (by the last import), and below them the lines that `relic5 import` prints, as in a terminal.
  Scrolling up stays where you read, **Copy** takes all of it. The panel can be closed meanwhile; the sign in the menu bar says
  how far it is. Afterwards one sentence is left ("82 new and 29 longer transcripts sent, in 2 min 18 s"), and a click shows
  the steps again. The sentence goes by what the push took along, not by what was read: an import whose push failed has read
  its files already, and the next one sends them. It says which folders were not looked at, and when the skip list keeps
  something here. Only a failure stays open by itself, with the reason of the first step that failed, until something of this
  Mac has reached the hub. While the hub has called this Mac there is no second import from here.
- **Quitting during an import** that you started here asks first: go on importing, or stop and quit. The next import goes on from
  there. A logout, a restart or a shutdown is not held up, and nobody is asked about an import that the app began by itself. One that
  the hub called is a process of its own and goes on without the app.
- **While the hub works**, Ammi comes out in the corner and says what it is doing. A push, its index and the embeddings are
  one piece of work: it stays until all of it is done, and says how long that took. After a push that failed or broke
  off it only leaves: "Everything is in" is said when the last push arrived. Clicks go through it to what is behind.
- **When the hub is asked something** (#543), by a person who searches or an agent on any machine, the sign in the menu bar glows
  for two seconds, and goes on while more questions come. The panel says whose the last one was and how many came in the last
  minute, never what was asked. The app keeps one request open for it (`GET /api/pulse`), which the hub answers when there is a
  question; it does not count what pages and Ammi ask by themselves. "Glow when the hub is asked" in the right-click menu turns it off
  ([picture](ammi/panel-asked.png)).
- **When nobody is at the hub's Mac** (#546, #548): with "Sync all when nobody is at this Mac" in the right-click menu there, it calls
  every linked machine and itself after 45 seconds without the mouse and the keyboard, and once an hour while that goes on; the hub
  indexes what comes. Not within 15 minutes of its last push, not in Low Power Mode. It is off until somebody turns it on. A Mac
  that is not the hub has no such switch, and its skip lists hold when it is called ([IMPORT.md](IMPORT.md)).
- **Pages open signed in** (#475). The app asks the hub for a code with this Mac's token. The code works once, for two
  minutes, and stands behind the `#` of the address, where no server or log sees it. The token itself is in no address and
  no page: the browser has it as a cookie that scripts cannot read, as after a sign-in by hand.
  "Sign in with this Mac" on the hub's sign-in page comes here too (`ammi://open?next=...`, which can only name a page of
  this Mac's own hub).

A right click has the settings: the popup, ⌥⌘K, whether the hub may ask this Mac to import, and "Open at login" (off until
you turn it on).

## What it does not do

- It never restarts, deploys, cleans up, or changes a token. For those it only writes the text for an agent.
- Nothing is imported on a timer. An import starts when a person clicks, here or on the hub, or when nobody is at the
  hub's Mac and somebody has turned that on.
- It does not keep the hub busy. Every 15 s it reads the end of the job log, a few milliseconds of work. The whole status,
  for which the hub reads its store, it asks for when a job began or ended, and every two minutes (every 15 s while the panel
  is open or something runs).
- It keeps nothing but how long the steps of the last import took: no cache, no cookies, no copy of a search. The token is
  read from its file for every question and sent to that hub only, also when the hub answers with a redirect.

## Another Mac

It is signed for the Mac that built it, not by an Apple developer account. Run `just tray` there, or copy
`/Applications/Ammi.app` over with `scp -r`. A copy that came through a browser is blocked by macOS.

## Working on it

```sh
cd tray && swift test                                   # AmmiCore, and the app without its windows
.build/debug/Ammi --snapshot /tmp/ammi                  # a picture of every state, with made-up data
/usr/bin/log stream --level debug --predicate 'subsystem == "studio.soulbrews.ammi"'
```

`AmmiCore` holds everything that needs no screen: which files are read, what a status means, every word on the panel. The
pictures above are from `--snapshot`; take new ones when the panel changes. Rules that came from use: text is 12 pt or
larger, a state is a colour **and** a word, nothing moves unless something works and somebody can see it.
