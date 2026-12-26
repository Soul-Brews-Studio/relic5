# Security

**Please report a weakness in private, not in an issue:**
[Report a vulnerability](https://github.com/Soul-Brews-Studio/relic5/security/advisories/new) (the repo's Security tab, GitHub login needed).
Only the maintainers and you can read it, and a patch can be worked on there. Thai or English, as you like.

What helps: the version (`relic5 --version`), how the hub is started, the steps, and what somebody could reach with it.
Leave out real tokens and other people's data; made-up ones will do.

## What is covered

The newest release and the branch `alpha`: the hub, the `relic5` command, the scripts in `bin/`, the web pages and the menu bar app.
relic-scan and relic-extract are repos of their own. If a weakness touches them too, say so in the same report.

## Known, and as intended

- By default a hub lets in its own machine and the devices of its owner's tailnet without a token. Do other people use either of
  them, start it with `RELIC5_DOORS=token` ([docs/SELF-HOSTING.md](docs/SELF-HOSTING.md#who-gets-in-without-a-token)).
- A machine that pushes over ssh has a shell on the hub (#502).
