"""status.py: relic_status, in the shape of agent-relic-v3's StatusReport (src/contracts/status.ts @9f0bdb5).

Fields are additive, as there. Months take the place of weeks: `months` is the real list, and `weeks` repeats its
counts so a relic3 consumer that reads weeks.total still gets a number. Watermarks:
  index     the newest manifest (`relic5 index`) and the rows it counted, after the fold
  machines  per machine and stream: the newest ts it pushed (its watermark: every row at or before it is here)
  vectors   nothing embedded yet (embed milestone): pending = every folded text row
`queue` is what the hub still has to index and embed by itself (queuestate.py, #442).
"""
import json, os, time
from datetime import datetime as _datetime

from . import __version__
from .parts import MONTH_STREAMS, Parts, this_month
from .types_ import JobEvent, Json
from . import queuestate as QS
from . import store as rfs


_HUB_MACHINE: list[str] = []
_ASK_AT = [0.0]   # when to ask tailscale for it again, while it does not say


def hub_machine() -> str:
    """The machine this hub runs on, by its tailnet short name (white, m5): the page names it instead of a fixed
    "white", since the hub can move (2026-11-13: run on m5 behind white's door, switched back any time)."""
    import socket, subprocess
    if not _HUB_MACHINE and os.environ.get("RELIC5_HUB_MACHINE"):
        _HUB_MACHINE.append(os.environ["RELIC5_HUB_MACHINE"])
    if not _HUB_MACHINE and time.monotonic() >= _ASK_AT[0]:
        _ASK_AT[0] = time.monotonic() + 30
        try:
            d = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=3).stdout)
            if name := d["Self"]["DNSName"].split(".")[0]:   # empty while tailscale starts, as after a boot, or is signed out
                _HUB_MACHINE.append(name)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            pass
    return _HUB_MACHINE[0] if _HUB_MACHINE else socket.gethostname().split(".")[0]


BACKUP_STALE_S = 36 * 3600   # the offsite copy runs nightly; a backup is made by hand since 2026-10-26, and 36 h without one is worth a line


def last_backup(evs: list[JobEvent], now: _datetime | None = None, verb: str = "backup") -> Json:
    """The newest finished backup (bin/relic5-backup writes a JobEvent "backup"; bin/relic5-offsite one "offsite"):
    when, how big, how old."""
    from datetime import datetime
    from .window import utcnow
    b = next((e for e in evs if e.get("verb") == verb and e.get("state") == "done"), None)
    if not b:
        return {"at": None, "bytes": None, "message": None, "age_s": None, "host": None}
    try:
        age = round(((now or utcnow()) - datetime.fromisoformat(b["at"].replace("Z", "+00:00"))).total_seconds())
    except ValueError:
        age = None
    return {"at": b["at"], "bytes": b.get("done"), "message": b.get("message"), "age_s": age, "host": b.get("host")}


def copy_of(root: str) -> Json | None:
    """A hub restored from a backup snapshot to look at locally (COPY.json, written when it was copied: of, snapshot,
    at). It is not live: nothing pushes to it, so freshness, backup and seal-day checks are off and the UI says so."""
    p = os.path.join(root, "COPY.json")
    try:
        c: Json = rfs.read_json(p)
        return c
    except (OSError, ValueError):
        return None


def _sessions(root: str) -> int | None:
    """Sessions on the hub: the rows of the index's names.parquet (one per session), from the file's footer; None before
    the first index (2026-10-25: claude.ai asked relic_status for it and got null)."""
    import pyarrow.parquet as pq
    from .fts import search_dir
    p = os.path.join(search_dir(root), "names.parquet")
    try:
        if rfs.is_s3(p):
            with rfs.open_input(p) as f:
                return int(pq.ParquetFile(f).metadata.num_rows)
        return int(pq.ParquetFile(p).metadata.num_rows) if os.path.exists(p) else None
    except Exception:
        return None


def unindexed(queue: Json, now: float) -> list[str]:
    """One warning for each month whose new parts the hub will not index by itself soon, with the reason (#447). A month
    that only waits its turn is no warning: a lazy push may wait every() seconds, so twice that is too long, and never
    less than 10 minutes, for a run needs its time too. A month that the loop has not looked at yet has no `since`.
    An index writes the manifests before the search tables: one that failed in between leaves no month, and is said too."""
    lane, why = queue["index"], None
    if not queue["auto"]:
        why = "the hub's index loop is " + ("not running" if QS.on() else "off (RELIC5_AUTO_INDEX=0)")
    elif lane["error"]:
        why = f"the hub's last index failed: {str(lane['error'])[:200]}"
    elif lane["since"]:
        try:
            waits = now - _datetime.fromisoformat(lane["since"].replace("Z", "+00:00")).timestamp()
        except (AttributeError, ValueError):   # a file that somebody wrote by hand
            waits = float("inf")
        if waits >= 2 * max(QS.every(), 300):
            why = f"it waits since {lane['since']}, longer than the hub's index loop should take"
    if lane["error"] and not lane["months"]:
        return [f"{why} (run relic5 index)"]
    return [f"month {m}: parts newer than its manifest; {why} (run relic5 index)" for m in lane["months"]] if why else []


def status(root: str, now: _datetime | None = None) -> Json:
    p = Parts(root)
    mans = p.manifests()
    months = p.months()
    stale = p.stale()
    warnings: list[str] = []
    machines: dict[str, dict[str, Json]] = {}
    for mon, man in mans.items():
        for s, v in man["streams"].items():
            for m, mv in v["machines"].items():
                e = machines.setdefault(m, {}).setdefault(s, {"rows": 0, "bytes": 0, "newest_ts": None, "pushed_at": None})
                e["rows"] += mv.get("rows", 0)
                e["bytes"] += mv.get("bytes", 0)
                if mv.get("newest_ts") and (e["newest_ts"] is None or mv["newest_ts"] > e["newest_ts"]):
                    e["newest_ts"] = mv["newest_ts"]
                if mv.get("mtime"):
                    at = time.strftime("%FT%T%z", time.localtime(mv["mtime"]))
                    e["pushed_at"] = max(e["pushed_at"] or "", at)
    from .fts import current, search_dir
    for name, rel in current(p.root).items():   # a table the index names but lacks (a copy caught mid-publish)
        if not rfs.isdir(os.path.join(search_dir(p.root), rel)):
            warnings.append(f"index table {name} is missing ({rel}): run relic5 index")
    versions: dict[str, Json] = {}
    for m in p.machines():
        vp = os.path.join(p.dir, m, "_versions.json")
        if rfs.isfile(vp):
            try:
                versions[m] = rfs.read_json(vp)
            except ValueError:
                warnings.append(f"machine {m}: unreadable _versions.json")
    # what each machine's last push and last check say today (machines.py, #405); the other ages are under "freshness"
    from . import machines as MC
    fresh_machines = MC.freshness(p, {m: x.get("text", {}).get("newest_ts") for m, x in machines.items()}, versions,
                                  now.timestamp() if now else time.time())
    away = {m for m, f in fresh_machines.items() if f.get("state") == "away"}
    for m in p.machines():
        if m not in away and not m.endswith("-kept-import") and not rfs.isfile(os.path.join(p.dir, m, "meta", "sessions.parquet")):   # only its push brings it
            warnings.append(f"machine {m}: no meta/sessions.parquet (sessions and repo filters miss it)")
    for m, v in versions.items():   # counted by its push (relic5-push, "One name for two files"). Those that say the same are no loss: only under "versions"
        one = v.get("one-name")   # a machine wrote it, so it may be anything
        if isinstance(one, dict) and isinstance(one.get("differ"), int) and one["differ"] > 0:
            warnings.append(f"machine {m}: {one['differ']} file(s) are not here: this disk takes their names for those of others "
                            f"(upper and lower case, accents; {one.get('files')!s:.12} such names in all, docs/SELF-HOSTING.md)")
    # an import is a one-off push, not a machine with a chain; a machine that is away cannot be updated now
    chained = {m: v for m, v in versions.items() if not m.endswith("-import") and m not in away}
    # relic5-push is compared by its behaviour version (push-format), not its git hash; an old push without the field
    # counts as format 0, so a machine that never got the new script still shows
    for tool, key in (("relic-scan", "relic-scan"), ("relic-extract", "relic-extract"), ("relic5-push", "push-format")):
        seen = {v.get(key, 0 if key == "push-format" else None) for v in chained.values()}
        if len(seen) > 1:
            warnings.append(f"{tool} differs between machines: " + ", ".join(
                f"{m} {v.get(key, 0 if key == 'push-format' else None)}" + (f" ({v.get('relic5-push')})" if key == "push-format" else "")
                for m, v in sorted(chained.items())))
    rows = {s: sum(man["streams"].get(s, {}).get("rows", 0) for man in mans.values()) for s in MONTH_STREAMS}
    built = max((man["built"] for man in mans.values()), default=None)
    from .fts import current, search_dir
    import json as _json
    sp = os.path.join(search_dir(p.root), "state.json")
    fst = rfs.read_json(sp) if rfs.exists(sp) else {}
    live = current(p.root)
    fts = {"at": max((v["built"] for k, v in fst.items() if k in live), default=None),
           "rows": {k: v["rows"] for k, v in fst.items() if k in live}}
    from .fts import SEEDING
    if SEEDING.get(p.root.rstrip("/")) or SEEDING.get(p.root):
        warnings.append(f"copying the search index from the bucket to this machine since {SEEDING.get(p.root.rstrip('/')) or SEEDING.get(p.root)}: search answers by substring until it lands")
    elif not live:
        warnings.append("no BM25 index published: search answers by substring (run relic5 index)")
    from .jobs import read as read_jobs
    evs, running = read_jobs(p.root)
    errors = [e for e in evs if e.get("state") == "error"]   # the newest first
    last_error = errors[0] if errors else None
    # the newest failure of each machine's push, and of all else, until the same goes well: another machine's push says nothing
    # about this one's. One that is away cannot push now. A name without a folder (retired, or never arrived) counts as "else"
    names = {f"machine {m}": m for m in p.machines()}
    told: set[str | None] = set()
    for bad in errors:
        if bad["verb"] == "sync":   # a call to a machine (machinelinks.py): who called it was told, and an older failure of the hub's own work stands
            continue
        whose = names.get(bad.get("message") or "") if bad["verb"] == "push" else None
        if whose in told or whose in away:
            continue
        told.add(whose)
        if not any(x["verb"] == bad["verb"] and x.get("state") == "done" and x["at"] > bad["at"]
                   and (whose is None or x.get("message") == bad.get("message")) for x in evs):
            warnings.append(f"last {bad['verb']} failed at {bad['at']}: {(bad.get('message') or '')[:200]}")
    from . import seals as SL
    seal_info = SL.summary(p.root)
    vfy = seal_info["verify"]
    for prob in ((vfy.get("problems") if vfy else None) or [])[:3]:
        warnings.append(f"seal: {prob}")
    from . import sealday as SD
    seal_days = SD.summary(p.root)
    copy = copy_of(p.root)
    if not copy:   # a copy gets no pushes, backups or seals of its own: those checks belong to the live hub
        warnings += SD.overdue(seal_days, now, away)
    from . import config as C
    cref = C.refused(p.root)
    refused = [r for r in cref if r["machine"] not in away]   # of one that is away only its next import can bring another version
    if refused:   # a refused file loses every rule in it from the config layer: say which, so a climbing count is seen
        warnings.append(f"config: {len(refused)} file(s) refused as key-shaped, not indexed: " + ", ".join(
            f"{r['user']}@{r['machine']}:{r['rel']} ({r['why']})" for r in refused[:5]) + (" ..." if len(refused) > 5 else ""))
    from .jobs import last_done
    # the tail (evs) first; a nightly event older than the tail is still the last backup, not "no backup yet"
    backup = last_backup(evs, now) if any(e.get("verb") == "backup" and e.get("state") == "done" for e in evs) \
        else last_backup([e for e in [last_done(p.root, "backup")] if e], now)
    offsite = last_backup(evs, now, "offsite") if any(e.get("verb") == "offsite" and e.get("state") == "done" for e in evs) \
        else last_backup([e for e in [last_done(p.root, "offsite")] if e], now, "offsite")   # white -> black RustFS bucket relic5-hub (bin/relic5-offsite)
    if not copy and offsite["age_s"] is not None and offsite["age_s"] > BACKUP_STALE_S:
        warnings.append(f"last offsite copy {offsite['age_s'] // 3600} h ago, at {offsite['at']} (should run nightly)")
    if copy:
        pass
    elif backup["at"] is None:
        warnings.append("no backup yet (bin/relic5-backup on m5 pulls one; see docs/RESTORE.md)")
    elif backup["age_s"] is not None and backup["age_s"] > BACKUP_STALE_S:
        warnings.append(f"last backup {backup['age_s'] // 3600} h ago, at {backup['at']} (made by hand: bin/relic5-backup on m5)")
    vp = os.path.join(search_dir(p.root), "vectors.json")
    vs = rfs.read_json(vp) if rfs.exists(vp) else {"at": None, "models": {}}
    vectors = {"at": vs["at"], "pending": sum(v["pending"] for w in vs["models"].values() for v in w.values()) if vs["models"] else rows["text"],
               "models": vs["models"], "tables": {k: v["rows"] for k, v in fst.items() if k in live and k.startswith("vec_")}}
    queue = QS.view(p.root, stale, vectors["pending"])
    if stale or not any(w.startswith("last index failed") for w in warnings):   # the job log may have said it already
        warnings[:0] = unindexed(queue, now.timestamp() if now else time.time())
    # freshness: how far behind each machine and each index is (imports are manual since 2026-10-26)
    fresh: Json = {"machines": fresh_machines, "fts": {"at": fts["at"]}, "vectors": {"at": vectors["at"]}}
    warnings += [f"machine {m}: {f['sync']}" for m, f in fresh_machines.items() if f.get("state") == "mismatch"]
    ip = os.path.join(p.root, "index", "_search", "current.json")
    fresh["fts"]["age_s"] = round(time.time() - rfs.getmtime(ip)) if rfs.exists(ip) else None
    from . import selfknow
    store, res = selfknow.store(p.root), selfknow.resources()
    warnings += [w.replace("on the hub", "on this machine (a copy of the hub)") if copy else w for w in selfknow.warnings(store, res)]
    from . import readings as RD
    rfresh = RD.freshness(p.root, now, sum(int((v.get("skipped") or {}).get("readings") or 0) for v in versions.values()))
    if not copy:
        warnings += rfresh["warnings"]
    q = selfknow.queries(p.root)
    cur = this_month(now)
    sealed = [m for m in months if m != "undated" and m < cur]
    return {
        "api": 1, "home": p.root, "layout": {"version": 1, "unit": "month", "schema": 1} if months else None,
        "code": {"name": "relic5", "version": __version__},
        "watermarks": {"archive": {"at": None}, "index": {"at": built, "rows": rows["text"]}, "fts": fts,
                       "vectors": vectors},
        "queue": queue,
        "months": {"total": len(months), "sealed": len(sealed), "open": cur if cur in months else None,
                   "list": [{"month": m, "sealed": m in sealed, "rows": {s: v["rows"] for s, v in mans.get(m, {}).get("streams", {}).items()}}
                            for m in months]},
        "weeks": {"total": len(months), "sealed": len(sealed), "open": cur if cur in months else None, "quarantine_rows": 0},
        "freshness": fresh,
        "readings": rfresh,
        "store": store, "resources": res,
        "queries": {"running": q["running"], "last": q["last"], "per_hour": q["per_hour"], "top": q["top"][:10], "zero_hits": q["zero_hits"][:10]},
        "machines": machines,
        "versions": versions,
        "rows": {"events": rows["text"] + rows["thinking"], "text": rows["text"], "thinking": rows["thinking"],
                 "tools": rows["tools"], "sessions": _sessions(p.root), "files": sum(len(p.files(s)) for s in MONTH_STREAMS)},
        "jobs": {"running": running, "recent": evs[:10], "last_error": last_error},
        "backup": backup,
        "offsite": offsite,
        "copy": copy,
        "hub_machine": hub_machine(),
        "memory": __import__("relic5.memory", fromlist=["counts"]).counts(p.root),
        "config": __import__("relic5.config", fromlist=["counts"]).counts(p.root),
        "config_refused": cref,   # [{machine, user, rel, why}]: path and rule, never the text
        "git": __import__("relic5.gitlog", fromlist=["counts"]).counts(p.root),
        # server names are not for the public door (discord.py)
        "discord": None if __import__("relic5.discord", fromlist=["PUBLIC"]).PUBLIC.get() else __import__("relic5.discord", fromlist=["counts"]).counts(p.root),
        "seals": seal_info,
        "seal_days": seal_days,
        "warnings": warnings,
    }
