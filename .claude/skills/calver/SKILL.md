---
name: calver
description: Show or bump relic5's CalVer version (v{yy}.{m}.{d}-alpha.{HMM}, Asia/Bangkok). Use inside the relic5 repo when the user says "calver", "/calver", "bump version", "what version", or asks for a release bump. This project copy replaces the global /calver here, whose script only versions arra-oracle-skills-cli. It never commits, pushes or opens a PR on its own.
---

# /calver (relic5)

The global `/calver` computes versions for arra-oracle-skills-cli and its `package.json` only. relic5 keeps its
version in three files, so inside this repo `/calver` runs relic5's own command, with the same scheme:
`v{yy}.{m}.{d}-alpha.{HMM}`, the Bangkok wall clock, HMM = `H*100 + M` with no leading zero (09:37 is `937`).

## Check (default)

```bash
just calver
```

Prints the current version (`pyproject.toml`), the newest tag and the target. Nothing is written.

## Apply

```bash
just calver --apply
```

Writes the target into `pyproject.toml` (as `{yy}.{m}.{d}a{HMM}`), `uv.lock` and `site/public/index.html`, then stops.
It checks all three files before writing any, and refuses a target that is not after the current version.

## After apply

Stop there unless the user asked for a release. A bump is its own PR to `alpha`, never mixed with code:

```bash
V=$(rg -o '^version = "(.*)"' -r '$1' pyproject.toml | sed 's/a/-alpha./')
git switch -c "bump-$V" && git commit -am "bump: v$V" && git push -u origin HEAD
gh pr create -B alpha -t "bump: v$V" -b "CalVer bump."
```

Merging it and `gh release create v$V --prerelease --target <merge commit>` need the owner's word. A running hub
takes a new build only when its owner updates and restarts it.

## Notes

- `bin/relic5-calver` is the authority; do not compute a version by hand. `tests/test_calver.py` covers it.
- `RELIC5_NOW=<ISO time>` sets the clock, for tests.
