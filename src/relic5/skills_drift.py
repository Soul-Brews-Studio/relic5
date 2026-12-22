"""skills_drift.py: skills whose SKILL.md differs between machines (issue #374; MCP relic_skills drift=true,
`relic5 skills --drift`, the Skills page).

The same skill (say ~/.claude/skills/rrr) can be edited on one machine and not on another, and nothing showed it. The
config layer (index/_config/sections.parquet, config.py) holds every SKILL.md of every machine as one row per "## "
section. Here each file's current sections are joined in order and hashed (sha256, first 12 hex shown), so a skill is
one name with one or more versions, and a version is a hash with the machines that hold it. A skill drifts when machines hold different versions. Read-only: nothing is written, no file text leaves the hub (hashes and counts only).

Name: the same as skills.catalogue: a home skill by folder name, a plugin skill as `plugin:name`. Machine: from the
`paths` column ("user@machine:rel"), because the layer folds identical sections of several machines into one row. Drift is per machine: each machine's set of hashes is compared, so a machine
holding two copies (two ~/.claude* homes) is not drift when every machine holds the same two, and a plugin's older cached version
folders are ignored (only the newest per machine/home counts). --machine M keeps the drifted skills M holds, compared with all.
Limits (the layer, not this file): frontmatter keys other than name and description are not in the layer, and sections that
swap places keep the first file's order, so copies differing only there hash the same.
"""
import hashlib
import os
import re
from typing import Any

from .types_ import Json

TABLE = ("index", "_config", "sections.parquet")
SHORT = 12


def drift(relic: Any, machine: str | None = None, contains: str | None = None, top: int = 30, all_skills: bool = False) -> Json:
    """{skills: [{skill, copies, versions: [{hash, machines, paths, sections, chars}], machines_missing}], total_skills,
    drifted, machines}. Only drifted skills unless all_skills=true; most versions first."""
    p = os.path.join(relic.parts.root, *TABLE)
    base: Json = {"note": "version = sha256 of a SKILL.md's current sections joined in order; drifted = more than one "
                          "version across the config layer; machines_missing = machines that hold other skills but not this one"}
    if not os.path.exists(p):
        return base | {"skills": [], "total_skills": 0, "drifted": 0, "machines": []}
    q = p.replace("'", "''")
    # The layer is folded: a section identical on two machines is ONE row whose `paths` ("user@machine:rel") lists every
    # file holding it, while `path` is only the first. So each file is rebuilt from the unnested `paths`.
    rows = relic._rows(f"""SELECT fp, string_agg(text, chr(10) ORDER BY section, ts) AS body, count(*) AS sections
        FROM (SELECT unnest(paths) AS fp, text, section, ts FROM read_parquet('{q}') WHERE role = 'config-skill' AND current)
        GROUP BY fp""")
    # one copy per file; a plugin's old cached version folders are not copies a machine runs, so only the newest stays
    copies: dict[tuple[str, str, str, str], tuple[tuple[Any, ...], Json]] = {}
    all_machines: set[str] = set()
    for r in rows:
        acct, _, rel = r["fp"].partition(":")
        m = acct.rpartition("@")[2]
        name = _name(rel)
        if not m or not name:
            continue
        all_machines.add(m)
        segs = rel.split("/")
        home = segs[1] if len(segs) > 1 else ""
        ver: tuple[Any, ...] = ()
        grp = ""
        if "cache" in segs and "plugins" in segs:
            i = segs.index("cache")
            if len(segs) > i + 3:
                grp = "/".join(segs[i + 1:i + 3])
                ver = (tuple(int(x) for x in re.findall(r"\d+", segs[i + 3])), segs[i + 3])
        body = r["body"] or ""
        h = hashlib.sha256(body.encode()).hexdigest()
        c = {"hash": h, "machine": m, "home": home, "rel": rel, "name": name, "sections": r["sections"], "chars": len(body)}
        k = (acct, name, home, grp)
        if k not in copies or ver > copies[k][0]:
            copies[k] = (ver, c)
    by_skill: dict[str, list[Json]] = {}
    for _, c in copies.values():
        by_skill.setdefault(c["name"], []).append(c)
    out: list[Json] = []
    n_drifted = 0
    for name, cs in by_skill.items():
        per_machine: dict[str, set[str]] = {}
        for c in cs:
            per_machine.setdefault(c["machine"], set()).add(c["hash"])
        drifted = len({frozenset(v) for v in per_machine.values()}) > 1   # machines hold different sets
        n_drifted += drifted
        if contains and contains.lower() not in name:
            continue
        if (not drifted and not all_skills) or (machine and machine not in per_machine):
            continue
        versions: dict[str, Json] = {}
        for c in cs:
            v = versions.setdefault(c["hash"], {"hash": c["hash"][:SHORT], "machines": set(), "homes": set(), "paths": set(),
                                                "sections": c["sections"], "chars": c["chars"]})
            v["machines"].add(c["machine"])
            v["homes"].add(f"{c['machine']}/{c['home']}")
            v["paths"].add(c["rel"])
        vs = sorted(({**v, "machines": sorted(v["machines"]), "homes": sorted(v["homes"]), "paths": sorted(v["paths"])}
                     for v in versions.values()), key=lambda v: (-len(v["machines"]), v["hash"]))
        out.append({"skill": name, "copies": len(vs), "versions": vs, "drifted": drifted,
                    "machines_missing": sorted(all_machines - set(per_machine))})
    out.sort(key=lambda e: (-e["copies"], e["skill"]))
    top = max(1, min(int(top), 1000))
    return base | {"skills": out[:top], "total_skills": len(by_skill), "drifted": n_drifted,
                   "machines": sorted(all_machines), "contains": contains, "machine": machine}


def render(r: Json) -> list[str]:
    """The lines `relic5 skills --drift` prints."""
    lines = [f"skills that differ between machines: {r['drifted']} of {r['total_skills']} skills (machines: {', '.join(r['machines']) or 'none'})"]
    for x in r["skills"]:
        lines.append(f"  /{x['skill']}  {x['copies']} versions")
        for v in x["versions"]:
            lines.append(f"      {v['hash']}  {', '.join(v['machines'])}  ({v['chars']:,} chars)")
    return lines


def _name(path: str) -> str:
    """parts/m5/config/beta/home/claude/skills/rrr/SKILL.md -> rrr; .../plugins/cache/openai-codex/codex/1.0.4/skills/rescue/SKILL.md -> codex:rescue."""
    segs = path.split("/")
    if len(segs) < 3 or segs[-1] != "SKILL.md" or segs[-3] != "skills":
        return ""
    name = segs[-2].lower()
    if "plugins/cache" in path:
        i = segs.index("cache")
        if len(segs) > i + 2:
            return f"{segs[i + 2].lower()}:{name}"
    return name
