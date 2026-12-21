"""context.py: where the last sessions in one project left off, short enough to hand a new session at its start (#352).

A SessionStart hook (bin/relic5-session-start) runs `relic5 context` and the agent reads what it prints: at most `limit`
sessions from the last `days` days, newest first, each as its age, machine, title, relic5://session/<sid> link, the
human's last ask and the start of the agent's last reply. Pointers, not transcripts: the whole block stays under
MAX_BYTES (about 2 KB), and an empty project prints nothing. Modelled on Wake's session_start_context
(iAmCorey/Wake crates/wake-core/src/mcp/tools.rs). Projections of stored rows; nothing here asks a model.

Which sessions are the project's: every session whose cwd is the repo or a folder under it, so the worktrees under
<repo>/wt/ and <repo>/.claude/worktrees/ count as the repo. A path under github.com/<org>/<repo> also matches the same
repo on other machines (/opt/Code on m5, ~/Code on the MBA). A machine whose meta has no cwd yet is matched by the
Claude project folder (proj: -opt-Code-github-com-org-repo, -...-wt-<slug>).
"""
import re
from datetime import datetime
from typing import TYPE_CHECKING

from .types_ import Json

if TYPE_CHECKING:
    from .query import Relic5

DAYS, LIMIT = 14, 5
MAX_BYTES = 2000
TITLE_W, ASK_W, REPLY_W = 70, 160, 120
WORKTREE_IN_REPO = re.compile(r"^(.*?/[^/]+\.[^/]+/[^/]+/[^/]+)/(?:wt|\.claude/worktrees)(?:/|$)")
"""A worktree folder inside a ghq repo (<host>/<org>/<repo>/wt/..., /.claude/worktrees/...): group 1 is the repo."""
WORKTREE_AT_END = re.compile(r"/(?:wt|\.claude/worktrees)(?:/[^/]+)?$")
"""Elsewhere only a worktree root at the end of the path (<repo>/wt/<slug>): a /srv/wt/repos/x is a folder, not one."""
GHQ = re.compile(r"(?:^|/)([^/]+\.[^/]+/[^/]+/[^/]+)$")
"""The host/org/repo tail of a ghq path (github.com/Soul-Brews-Studio/relic5): the same repo on every machine."""
NOISE_RE = r"^\s*(?:<[a-z_-]+>|\[Request interrupted|Caveat: The messages below)"
NOISE = re.compile(NOISE_RE, re.I)
"""A user row that is not something the human asked: a command's output tag, an interrupt marker, a caveat block.
The same pattern runs in SQL (_exchanges), so a session ending in many such rows still shows the ask before them."""


def project_of(path: str) -> str:
    """The repo a folder belongs to: a worktree under <repo>/wt/ or <repo>/.claude/worktrees/ is its repo. Under a ghq
    path the cut is the first worktree folder after host/org/repo, so a ghq root or home under a folder named wt
    (/srv/wt/..., /Users/wt/...) stays whole; outside one, only a worktree root that ends the path is cut."""
    p = path.strip().rstrip("/") or "/"
    m = WORKTREE_IN_REPO.match(p)
    if m:
        return m.group(1)
    return WORKTREE_AT_END.sub("", p) or "/"


def _dash(path: str) -> str:
    """A path as Claude Code names its project folder: every character that is not a letter or digit becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def _esc(s: str) -> str:
    return re.sub(r"([%_\\])", r"\\\1", s)


def match(project: str, has_cwd: bool) -> tuple[str, list[object]]:
    """SQL over the session meta for one project -> (condition, params). project: an absolute path (the repo, or
    any worktree of it), or a host/org/repo tail (github.com/org/repo) that names the repo on every machine."""
    repo = project_of(project) if project.startswith("/") else project.strip().strip("/")
    tail = GHQ.search(repo)
    tail_s = tail.group(1) if tail else None if repo.startswith("/") else repo
    by_cwd: list[str] = []
    cp: list[object] = []
    if repo.startswith("/"):
        by_cwd += ["cwd = ?", "starts_with(cwd, ?)"]
        cp += [repo, repo.rstrip("/") + "/"]
    if tail_s:
        by_cwd += ["cwd LIKE ? ESCAPE '\\'", "cwd LIKE ? ESCAPE '\\'"]
        cp += ["%/" + _esc(tail_s), "%/" + _esc(tail_s) + "/%"]
    by_proj: list[str] = []
    pp: list[object] = []
    for d, lead in ((_dash(repo) if repo.startswith("/") else None, ""), (_dash(tail_s) if tail_s else None, "%-")):
        if not d:
            continue
        for suffix in ("", "-wt-%", "--claude-worktrees-%"):
            by_proj.append("proj LIKE ? ESCAPE '\\'")
            pp.append(lead + _esc(d) + suffix)
    proj = "(" + " OR ".join(by_proj) + ")"
    if not has_cwd:
        return proj, pp
    return f"(({' OR '.join(by_cwd)}) OR (cwd IS NULL AND {proj}))", cp + pp


def clip(text: str | None, width: int) -> str:
    """One line, at most width characters: no mid-turn wrapper, no paste tags, whitespace collapsed."""
    from .timetravel import one_line
    return one_line(text, max(width, 8))


def ago(now: datetime, iso: str | None) -> str:
    from .timetravel import _dt
    t = _dt(iso)
    if not t:
        return "?"
    mins = max(int((now - t).total_seconds()) // 60, 0)
    if mins == 0:
        return "just now"
    if mins < 60:
        return f"{mins}m ago"
    if mins < 24 * 60:
        return f"{mins // 60}h ago"
    return f"{mins // (24 * 60)}d ago"


def _exchanges(relic: "Relic5", sids: list[str], months: set[str]) -> dict[str, Json]:
    """Per session: the human's last real ask and the agent's last reply (first chunk of each), from the months it spans."""
    src = relic.parts.source("text", months=months or None)
    if not src or not sids:
        return {}
    out: dict[str, Json] = {}
    # the noise is left out before the window, not after it: a session that ends in ten task notifications still has
    # the real ask that came before them
    rows = relic._rows(f"""SELECT sid, role, ts, text FROM (SELECT sid, role, ts, text, row_number() OVER
                               (PARTITION BY sid, role ORDER BY ts DESC, msgkey DESC) AS rn
                           FROM {src} WHERE chunk = 0 AND role IN ('user', 'assistant') AND sid IN (SELECT unnest(?))
                             AND regexp_matches(coalesce(text, ''), '\\S')
                             AND NOT (role = 'user' AND regexp_matches(text, ?, 'i')))
                           WHERE rn <= 1 ORDER BY sid, ts DESC""", [sids, NOISE_RE])
    for r in rows:
        e = out.setdefault(r["sid"], {"asked": None, "reply": None})
        t = r["text"] or ""
        if r["role"] == "user" and e["asked"] is None and t.strip() and not NOISE.match(t):
            e["asked"] = t
        elif r["role"] == "assistant" and e["reply"] is None and t.strip():
            e["reply"] = t
    return out


def _entry(s: Json, w: tuple[int, int, int]) -> str:
    who = s["machine"] + ("" if (s.get("engine") or "claude") == "claude" else f" {s['engine']}")
    line = f"- {s['age']} · {who} · \"{clip(s['title'], w[0])}\" · {s['link']}\n  asked: \"{clip(s['asked'], w[1])}\"\n"
    if s.get("reply"):
        line += f"  reply: \"{clip(s['reply'], w[2])}\"\n"
    return line


def render(sessions: list[Json], total: int, days: int, max_bytes: int = MAX_BYTES) -> str:
    """The block the hook prints: a head line, one entry per session, how to read more; under max_bytes (UTF-8),
    by narrowing the clipped fields first and dropping the oldest entries last. No sessions: empty."""
    if not sessions:
        return ""
    foot = "\nRead one: relic5 recap <id> (relic_recap tool); paste-ready: relic5 handoff <id>.\n"
    width = (TITLE_W, ASK_W, REPLY_W)
    shown = list(sessions)
    while True:
        span = f"the last {days} days" if days else "all time"
        n = f"{len(shown)} of {total}" if total > len(shown) else f"{len(shown)}"
        head = f"relic5: where the last sessions in this project left off ({n}, {span}, newest first):\n\n"
        text = head + "".join(_entry(s, width) for s in shown) + foot
        if len(text.encode()) <= max_bytes:
            return text
        if width[1] > 60:
            width = (max(width[0] * 3 // 4, 40), width[1] * 3 // 4, max(width[2] * 3 // 4, 50))
        elif len(shown) > 1:
            shown.pop()
        else:
            return text.encode()[:max_bytes].decode(errors="ignore")


def context(relic: "Relic5", project: str, days: int = DAYS, limit: int = LIMIT) -> Json:
    """The newest `limit` top-level sessions of a project with an ask in them, from the last `days` days (0 = all),
    and the plain-text block for a new session (text, '' when there are none)."""
    from .query import UsageError
    from .window import iso, utcnow
    from datetime import timedelta
    if not project or not project.strip():
        raise UsageError("context needs project (a folder path, or github.com/<org>/<repo>)")
    repo = project_of(project) if project.startswith("/") else project.strip().strip("/")
    out: Json = {"project": repo, "days": days, "limit": limit, "total": 0, "sessions": [], "text": ""}
    meta = relic._meta()
    if not meta:
        out["note"] = "no sessions on the hub yet"
        return out
    has = {c: relic.meta_has(c) for c in ("cwd", "title")}
    cond, params = match(project, has["cwd"])
    where = f"parent_sid IS NULL AND sid IS NOT NULL AND {cond}"
    now = utcnow()
    if days:
        where += " AND last_ts >= ?"
        params = params + [iso(now - timedelta(days=days))]
    out["total"] = relic._rows(f"SELECT count(*) AS n FROM {meta} WHERE {where}", params)[0]["n"]
    if not out["total"]:
        return out
    extra = ", ".join(c for c in ("cwd", "title") if has[c])
    cand = relic._rows(f"""SELECT sid, machine, engine, first_ts, last_ts, months{', ' + extra if extra else ''} FROM {meta}
                           WHERE {where} ORDER BY last_ts DESC NULLS LAST, sid LIMIT ?""", params + [min(limit * 4, 100)])
    sids = [c["sid"] for c in cand]
    months = {m for c in cand for m in (c.get("months") or [])}
    ex, names = _exchanges(relic, sids, months), relic._names(sids)
    from . import session_readings as SR
    reads = SR.newest(relic.parts.root, sids)
    for c in cand:
        e = ex.get(c["sid"]) or {}
        if not e.get("asked"):   # a session with nothing asked in it (a placeholder, a scheduled run's shell) is no pointer
            continue
        out["sessions"].append({
            "uuid": c["sid"], "link": f"relic5://session/{c['sid']}", "machine": c["machine"], "engine": c["engine"],
            "endedAt": c["last_ts"], "age": ago(now, c["last_ts"]), "cwd": c.get("cwd"),
            "title": SR.display_title(names.get(c["sid"]), c.get("title"), reads.get(c["sid"]), e.get("asked")) or "(untitled)",
            "asked": e["asked"], "reply": e.get("reply")})
        if len(out["sessions"]) == limit:
            break
    out["text"] = render(out["sessions"], int(out["total"]), days)
    for s in out["sessions"]:   # the JSON carries the same clipped lines the text shows, not whole turns
        s["asked"], s["reply"] = clip(s["asked"], ASK_W), clip(s["reply"], REPLY_W) if s["reply"] else None
    return out
