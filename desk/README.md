# relic5 in Oracle Desk

A small app for [Oracle Desk and Oracle One](https://github.com/nat-build-with-oracle/oc-next): how many messages the hub keeps, how often it is asked, when each
machine sent last, and how old the backup is. A tile, and a page of its own, in Thai and English, and it asks for no permission.

```sh
desk plugin add desk/relic5        # then say yes to it in Apps; no command can do that for you
desk/relic5/feed.py                # brings the numbers once; --show prints them and brings nothing
```

The app itself reaches nothing: `feed.py` runs `relic5 status` and hands over counts, times and machine names, never a message or a search. Nothing runs it by itself. After
three hours without it the tile turns grey. After a change of `plugin.ts`: `desk plugin build desk/relic5`, then `check` and `try` (`desk plugin help`).
