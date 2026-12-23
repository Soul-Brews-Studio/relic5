"""vaults.py: which oracle a ψ note belongs to.

relic-extract keys a vault note's session as "vault:<id>" and keeps only its path inside the vault, so a hit said
`session_uuid: "vault:3"`, `repo_key: null`. The id is relic-scan's, per machine, and relic-scan writes what it means
to OUT/meta/vaults.json (relic4-scan src/vault.rs: id, name, path, kind, links, notes). relic5-push sends that file
with the session table:

  <root>/parts/<machine>/meta/vaults.json

and a vault hit gets its repo_key (the vault's repo folder, encoded the way Claude Code names a project folder, so it
reads like every other hit's) and its session_name (the oracle's name), looked up on the first machine that holds it.

Until relic4-scan #153 an id was the vault's place in a list sorted by size: it moved whenever notes were added, and the
notes kept the number of the day they were cut. A note also carries its vault's name (`cat`), which stays right, so an id
counts only for a vault of that name.
"""
import json, os, re
from typing import TypedDict
from . import store as rfs


class Vault(TypedDict):
    name: str
    path: str
    repo_key: str | None


def repo_key(path: str) -> str:
    """'/opt/Code/github.com/Soul-Brews-Studio/odin-oracle/ψ' -> '-opt-Code-github-com-Soul-Brews-Studio-odin-oracle'."""
    p = path[:-2].rstrip("/") if path.endswith("/ψ") else path.rstrip("/")
    return re.sub(r"[^A-Za-z0-9]", "-", p)


def load(root: str) -> dict[tuple[str, str], Vault]:
    """{(machine, "vault:<id>"): Vault} over every machine's pushed vaults.json. A missing or broken file is no vaults."""
    out: dict[tuple[str, str], Vault] = {}
    pdir = os.path.join(root, "parts")
    for machine in sorted(rfs.listdir(pdir)) if rfs.isdir(pdir) else []:
        f = os.path.join(pdir, machine, "meta", "vaults.json")
        try:
            vs = rfs.read_json(f).get("vaults", [])
        except (OSError, ValueError, AttributeError):
            continue
        for v in vs:
            if isinstance(v, dict) and v.get("id") is not None and v.get("path"):
                out[(machine, f"vault:{v['id']}")] = {"name": str(v.get("name") or ""), "path": str(v["path"]),
                                                      "repo_key": repo_key(str(v["path"]))}
    return out


def of(vaults: dict[tuple[str, str], Vault], sid: str | None, machines: list[str] | None, name: str | None = None) -> Vault | None:
    """The vault of one hit: its sid on the first of its machines that knows it. When the note's own `name` says that this is
    another vault, the only vault of that name on those machines; when there is none, or more than one, just the name."""
    if not sid or not sid.startswith("vault:"):
        return None
    ms = machines or []
    v = next((v for m in ms if (v := vaults.get((m, sid))) and (not name or v["name"] == name)), None)
    if v or not name:
        return v
    named = {v["path"]: v for (m, _), v in vaults.items() if m in ms and v["name"] == name}
    return next(iter(named.values())) if len(named) == 1 else {"name": name, "path": "", "repo_key": None}
