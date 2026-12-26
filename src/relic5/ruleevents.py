"""ruleevents.py: a rule's own chain, and what the chain says to do (issue #270; relic_rule_event, relic_rule {rule}).

rules.py reads a rule back from what the hub holds: every answer is a search. Here the chain accumulates:

  event     one line of <root>/logs/rules.jsonl, append-only: the rule's id ("net/tailscale-only"), its wording at that
            moment, what changed and why (goal / how / found, as a found note), the event it supersedes (by default the
            rule's newest: every event names its ancestor), the notes or sections it IS (binds, relic5:// links), and
            why: a link to the thinking or the session that produced it. No why given: the bound note's
            originSessionId is tried, and kept only if that session's thinking is on the hub. Otherwise the event is
            reported unexplained, every time it is read. Nothing is rewritten: an old wording stays readable with its date.
  chain     the events of one rule, oldest first, with the phrase, forbids and retirement dates the newest event gave.
  judge     the state of a rule over a window (default 90 days), from four inputs: re-issued N, dug for M,
            contradicted K, and relevance (does the rule's subject still appear in recent work: commits, memory notes
            and searches of the window). One state, named with its evidence:
              contradicted   K > 0: something written after the rule asserts the opposite. Flag, never fix.
              unreachable    restated or dug for often, and no config file loading where it was restated carries it:
                             propose promotion to the nearest file that loads at all those places.
              not-landing    restated often WHILE a loading file already carried it: no promotion; the wording or
                             the placement is the problem, and the answer says so.
              active         some restatement or dig in the window, below the thresholds: nothing to propose.
              working        quiet (N = M = K = 0 in the window) and the subject is still in the work: the rule is
                             doing its job. A state of its own: a rule that silently succeeds must be visible.
              dormant        quiet and the subject is gone from the work: propose fading it to history.
  gaps      said and done, side by side: the date a thing was retired, the date work named it as in use, and where.

Every proposal is text for a person. Nothing here opens a CLAUDE.md, a memory note or a repo file for writing; the
only file this module writes is logs/rules.jsonl. The chain selects and detects; the rule itself still lives in
CLAUDE.md, hooks and lints.
"""
import json, os, re, threading, time
from datetime import timedelta
from typing import Any, Callable

from . import store as rfs
from .types_ import Json

RULE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{1,63}$")
WINDOW = 90          # days
MANY = 3             # restatements in the window that count as "restated often"
DUG_MANY = 2         # search chains in the window that count as "dug for often"
LOCK = threading.Lock()   # held around event(): it reads the chain, then adds to it, and MCP calls run in threads (#529)
_LINK = re.compile(r"^relic5://[\w-]+/[\w:.-]+(#\d+)?$")


def _log(root: str) -> str:
    return os.path.join(root, "logs", "rules.jsonl")


def _rows(root: str) -> list[Json]:
    p = _log(root)
    if not rfs.exists(p):
        return []
    out: list[Json] = []
    for line in rfs.read_text(p).splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def _strs(v: object, name: str) -> list[str]:
    from .query import UsageError
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise UsageError(f"{name}: a list of strings")
    return [x.strip() for x in v if x.strip()]


def chain(root: str, rule: str) -> Json:
    """One rule's events, oldest first. Each carries its ancestor (supersedes), the event that replaced it
    (superseded_by) and unexplained (no why). phrase / forbids / retired_at: the newest event that gave one."""
    evs = [dict(r) for r in _rows(root) if r.get("rule") == rule]
    by = {e["id"]: e for e in evs}
    for e in evs:
        e["unexplained"] = not e.get("why")
        e["superseded_by"] = None
    for e in evs:
        if e.get("supersedes") in by:
            by[e["supersedes"]]["superseded_by"] = e["id"]
    def last(k: str) -> Any:
        return next((e[k] for e in reversed(evs) if e.get(k)), None)
    retired: dict[str, str] = {}
    for e in evs:
        retired |= e.get("retired_at") or {}
    return {"rule": rule, "events": evs, "current": evs[-1] if evs else None, "phrase": last("phrase"), "forbids": last("forbids") or [],
            "retired_at": retired, "bound": {b: e["id"] for e in evs for b in e.get("binds") or []},
            "unexplained": [e["id"] for e in evs if e["unexplained"]]}


def listing(root: str) -> list[Json]:
    """Every rule that has a chain: its id, events, first and last time, current wording."""
    out: dict[str, Json] = {}
    for r in _rows(root):
        d = out.setdefault(str(r.get("rule")), {"rule": r.get("rule"), "events": 0, "first": r.get("at"), "unexplained": 0})
        d["events"] += 1
        d["last"], d["text"] = r.get("at"), r.get("text")
        d["unexplained"] += 0 if r.get("why") else 1
    return sorted(out.values(), key=lambda d: str(d["rule"]))


def _origin(root: str, links: list[str]) -> tuple[str, str] | None:
    """(session id, note name) of the first bound memory note that records the session it was written in."""
    p = os.path.join(root, "index", "_memory", "notes.parquet")
    if not links or not rfs.exists(p):
        return None
    want = {x.rsplit("/", 1)[-1] for x in links}
    for n in rfs.read_parquet(p).to_pylist():
        if n["msgkey"] in want and n.get("origin"):
            return str(n["origin"]), str(n.get("title") or n["msgkey"])
    return None


def event(root: str, rule: str, text: str, goal: str | None = None, how: str | None = None, found: str | None = None,
          supersedes: str | None = None, binds: object = None, why: str | None = None, phrase: str | None = None,
          forbids: object = None, retired_at: object = None, by: str | None = None,
          thinking: Callable[[str], int | None] | None = None) -> Json:
    """Append one event to a rule's chain. thinking(sid) -> the session's thinking rows on the hub, or None when the
    hub does not hold that session: how an event with no why of its own finds one through the note's originSessionId."""
    from .query import UsageError
    from .trace import new_id
    rule, text = (rule or "").strip().lower(), (text or "").strip()
    if not RULE_RE.match(rule):
        raise UsageError("rule: an id like net/tailscale-only (lower case letters, digits, - . / _, 2 to 64 characters)")
    if not text:
        raise UsageError("relic_rule_event needs text: the rule's wording as it stands after this event")
    b = _strs(binds, "binds")
    for x in b:
        if not _LINK.match(x):
            raise UsageError(f"binds: {x!r} is not a relic5:// link (take it from a restatement of relic_rule)")
    fb = _strs(forbids, "forbids")
    if retired_at is not None and (not isinstance(retired_at, dict) or not all(isinstance(v, str) for v in retired_at.values())):
        raise UsageError("retired_at: {term: date}")
    ch = chain(root, rule)
    ids = [e["id"] for e in ch["events"]]
    if supersedes and supersedes not in ids:
        raise UsageError(f"supersedes {supersedes!r} is not an event of {rule} (its events: {', '.join(ids) or 'none yet'})")
    again = [x for x in b if x in ch["bound"]]
    if again:
        raise UsageError(f"already bound to {rule} by event {ch['bound'][again[0]]}: {again[0]}")
    why_from = "given" if why else None
    if not why:
        o = _origin(root, b)
        if o and thinking is not None and (thinking(o[0]) or 0) > 0:
            why, why_from = f"relic5://session/{o[0]}", f"originSessionId of {o[1]}"
    e = {"id": new_id(), "rule": rule, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "text": text[:4000],
         "goal": goal, "how": how, "found": found, "supersedes": supersedes or (ids[-1] if ids else None), "binds": b,
         "why": why, "why_from": why_from, "phrase": (phrase or "").strip() or None, "forbids": fb or None,
         "retired_at": retired_at or None, "by": by}
    from .window import utcnow, iso
    if os.environ.get("RELIC5_NOW"):
        e["at"] = iso(utcnow())[:19] + "Z"
    rfs.append_line(_log(root), json.dumps(e, ensure_ascii=False))
    return {"noted": True, "id": e["id"], "rule": rule, "supersedes": e["supersedes"], "events": len(ids) + 1,
            "why": why, "why_from": why_from, "unexplained": not why,
            **({"note": "unexplained: no why link was given, and no bound note names a session whose thinking is on the hub"} if not why else {})}


def target(cwds: list[str | None]) -> tuple[str, str]:
    """The nearest config file that loads at every one of these places: (scope, what it is). The real path decides,
    not a fixed ladder: a repo's own file, its org's, its host's, or the home file that loads everywhere."""
    if not cwds or any(not c for c in cwds):
        return "home/CLAUDE.md", "the home CLAUDE.md of each account (global): some of these were written outside the code tree"
    split = [str(c).split("/") for c in cwds]
    pre: list[str] = []
    for parts in zip(*split):
        if len(set(parts)) != 1:
            break
        pre.append(parts[0])
    if len(pre) >= 3:
        return f"ghq/{'/'.join(pre[:3])}/CLAUDE.md", "the repo's CLAUDE.md: every restatement was written in this repo"
    if len(pre) == 2:
        return f"ghq/{'/'.join(pre)}/CLAUDE.md", "the org's CLAUDE.md: the restatements span repos of one org"
    if len(pre) == 1:
        return f"ghq/{pre[0]}/CLAUDE.md", "the host-level CLAUDE.md above every org: the restatements span orgs"
    return "home/CLAUDE.md", "the home CLAUDE.md of each account (global): the restatements share no directory"


def relevance(root: str, terms: list[str], lo: str, notes: list[Json], searched: Any) -> Json:
    """Does the rule's subject still appear in the work of the window? Commits, memory notes and searches that name
    the key word or a retired term, since lo. The fourth input: it tells a rule that works from one nobody needs."""
    from .rules import commits
    low = [t.lower() for t in terms if t]
    cs = [c for c in commits(root, low) if str(c["ts"]) >= lo]
    ns = [n for n in notes if str(n["ts"]) >= lo and any(t in (n["text"] or "").lower() for t in low)]
    qs = 0
    try:
        qs = sum(len(c.get("queries") or []) for c in (searched(root, query=low[0], since=lo, limit=1000).get("chains") or [])) if low else 0
    except Exception:
        pass
    ex = [f"commit {str(c['hash'])[:7]} {c['repo']} {str(c['ts'])[:10]}" for c in cs[:2]] + [f"note {n['cat']}/{n['title']} {str(n['ts'])[:10]}" for n in ns[:2]]
    return {"commits": len(cs), "notes": len(ns), "searches": qs, "total": len(cs) + len(ns) + qs, "terms": low, "examples": ex,
            "rests_on": "commit messages, memory notes and hub searches of the window; session text is not read"}


def judge(root: str, r: Json, ch: Json | None, notes: list[Json], window: int = WINDOW, searched: Any = None) -> Json:
    """The state of one rule (rules.rule's result r, its chain ch or None) over the last `window` days, the proposals
    that follow, and the gaps between what was said and what was done. Reads only; returns text for a person."""
    from .window import utcnow, iso
    now = utcnow()
    lo = iso(now - timedelta(days=window))
    rest, digs = r["restatements"], r["digs"]
    evs = (ch or {}).get("events") or []
    rest_w = [x for x in rest if str(x["ts"]) >= lo]
    evs_w = [e for e in evs if str(e["at"]) >= lo and not e.get("binds")]   # a bound event is its note, counted once
    dug_w = [d for d in digs if str(d["first"]) >= lo]
    n, m = len(rest_w) + len(evs_w), len(dug_w)
    live = [g for g in r["contradictions"] if not g["acknowledged"]]
    forbids_given = bool(r["forbids"])
    rel = relevance(root, [r["key"]] + list(r["forbids"]), lo, notes, searched)
    carried = r["reachability"]["carried_now"]
    span = f"the last {window} days (since {lo[:10]})"
    proposals: list[Json] = []

    for g in live[:10]:
        proposals.append({"kind": "flag", "target": (g["where"] or [g["repo"]])[0], "name": g["name"], "link": g["link"],
                          "reason": g["reason"], "edits": "none: flag only, the owner of the file decides"})
    many = n >= MANY or m >= DUG_MANY
    unreached = [x for x in rest_w if x["reachable"] is False]
    landed = [x for x in rest_w if x["reachable_then"]]
    if live:
        state, evidence = "contradicted", (f"{len(live)} live contradiction(s) written after the rule: " + "; ".join(f"{g['kind']} {g['name']} ({str(g['ts'])[:10]})" for g in live[:3]))
    elif many and unreached:
        scope, what = target([x["cwd"] for x in unreached])
        state = "unreachable"
        evidence = (f"restated {n} time(s) and dug for {m} time(s) in {span}; {len(unreached)} of those restatements were written where no loading"
                    f" config file carries the rule")
        proposals.append({"kind": "promote", "target": scope, "what": what, "from": [f"{x['repo']}/{x['name']}" for x in unreached],
                          "reason": evidence + f". Carried now by: {', '.join(carried) or 'no config file at all'}.",
                          "edits": "none: a proposal for a person; relic5 never writes a CLAUDE.md"})
    elif many and len(landed) >= 2:
        state = "not-landing"
        evidence = (f"restated {n} time(s) in {span}, {len(landed)} of them where a loading config file already carried the rule"
                    f" ({', '.join(sorted({s for x in landed for s in x['carried_then']}))}): it is loaded and still re-argued, so this is a"
                    f" wording or placement problem, not a reach problem. No promotion is proposed.")
    elif many:
        state, evidence = "active", f"restated {n} time(s) and dug for {m} time(s) in {span}; every place it was restated loads a file that carries it now"
    elif n or m:
        state, evidence = "active", f"restated {n} time(s) and dug for {m} time(s) in {span}: below the thresholds ({MANY} restatements, {DUG_MANY} digs)"
    elif rel["total"]:
        state = "working"
        evidence = (f"quiet in {span}: no restatement, no dig" + (", no live contradiction" if forbids_given else ", contradictions not checked (no forbids)")
                    + f", and the subject is still in the work ({rel['commits']} commits, {rel['notes']} notes, {rel['searches']} searches name"
                    f" {', '.join(repr(t) for t in rel['terms'][:4])}). The rule is doing its job; keep it where it is.")
    else:
        state = "dormant"
        evidence = (f"quiet in {span}: no restatement, no dig" + (", no live contradiction" if forbids_given else ", contradictions not checked (no forbids)")
                    + f", and nothing in the work names {', '.join(repr(t) for t in rel['terms'][:4])} any more")
        proposals.append({"kind": "history", "target": ", ".join(carried) or "the memory notes that restate it",
                          "reason": evidence + ". It still loads into every session that reads those files.",
                          "edits": "none: a proposal to mark it as history; nothing is deleted, and the chain keeps every wording"})

    gaps = []
    for g in live:
        said, did = str(g.get("retired_since") or "")[:10], str(g["ts"])[:10]
        days = None
        try:
            from datetime import date
            days = (date.fromisoformat(did) - date.fromisoformat(said)).days
        except ValueError:
            pass
        gaps.append({"said": said, "said_by": r["retired_by"].get(g["term"]), "did": did, "days_after": days, "kind": g["kind"],
                     "where": (g["where"] or [g["repo"]])[0], "name": g["name"], "term": g["term"], "sentence": g["sentence"], "link": g["link"]})
    gaps.sort(key=lambda x: (x["did"], x["name"]))
    return {"state": {"name": state, "evidence": evidence, "window_days": window, "since": lo[:10], "now": iso(now)[:10],
                      "inputs": {"reissued": n, "dug": m, "contradicted": len(live) if forbids_given else None, "relevance": rel["total"]}},
            "relevance": rel, "proposals": proposals, "gaps": gaps}
