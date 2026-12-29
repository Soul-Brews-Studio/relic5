# Take relic5 away again

Ask first. **The store may hold sessions that exist nowhere else:** Claude Code deletes its own transcripts after 30 days.
Move, do not delete:

```sh
sh .agents/skills/relic5-setup/scripts/setup.sh look          # what is here
# a service: the line that `setup.sh service` printed. On a Mac:
launchctl bootout gui/$(id -u)/relic5.hub; mv ~/Library/LaunchAgents/relic5.hub.plist ~/Library/LaunchAgents/relic5.hub.plist.off
d=~/relic5-put-away-$(date +%Y%m%d); mkdir -m 700 "$d"
mv ~/.config/relic5 "$d/config"                               # settings and token
mv ~/relic5 "$d/store"                                        # only on a machine that was its own hub
for t in relic5 relic5-push relic-scan relic-extract; do [ ! -e ~/.local/bin/$t ] || mv ~/.local/bin/$t "$d/"; done
uv tool uninstall relic5
claude mcp remove -s user relic5; codex mcp remove relic5     # and the entry in Antigravity's file
```

Back again: the same `mv` lines the other way round. `~/.relic-scan` and `~/.relic-extract` are made anew by an import and may go.
What a hub elsewhere has from this machine stays there: its owner takes it away (docs/MACHINES.md, "retire").
