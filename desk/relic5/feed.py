#!/usr/bin/env python3
"""Bring the hub's numbers to the relic5 app in Oracle Desk: `relic5 status` goes in, one `desk plugin call` comes out.

  feed.py            feeds once
  feed.py --show     prints what it would bring, and brings nothing

Only counts, times and machine names go along, never a message, a search or a token. Imports of old data (names that end with -import) are left out.
"""
import json, subprocess, sys, time
from datetime import datetime, timedelta, timezone


def seconds(at: "str | None") -> int:
    return int(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()) if at else 0


def numbers(status: dict, now: float) -> dict:
    hours = status["queries"]["per_hour"]
    this = datetime.fromtimestamp(now, timezone.utc)
    names = [(this - timedelta(hours=h)).strftime("%Y-%m-%dT%H") for h in range(23, -1, -1)]
    machines = [{"name": n, "sent": seconds(m.get("pushed_at"))} for n, m in status["freshness"]["machines"].items() if not n.endswith("-import")]
    return {"messages": status["rows"]["text"], "sessions": status["rows"]["sessions"], "searches": [hours.get(n, {}).get("n", 0) for n in names],
            "machines": sorted(machines, key=lambda m: -m["sent"])[:20], "backup": seconds((status.get("backup") or {}).get("at")),
            "waiting": status["queue"]["embed"]["pending"], "version": status["code"]["version"]}


def main() -> None:
    status = json.loads(subprocess.run(["relic5", "status"], capture_output=True, text=True, check=True, timeout=30).stdout)
    given = json.dumps(numbers(status, time.time()))
    if "--show" in sys.argv[1:]:
        print(given)
        return
    r = subprocess.run(["desk", "plugin", "call", "relic5", "set", given], capture_output=True, text=True, timeout=30)
    print((r.stdout or r.stderr).strip())
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
