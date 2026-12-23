import json, os

import duckdb

from conftest import COLS, row, write_parquet
from relic5 import fts, vaults
from relic5.parts import Parts
from relic5.query import Relic5

ODIN = "/opt/Code/github.com/Soul-Brews-Studio/odin-oracle/ψ"


def test_repo_key_reads_like_a_project_folder():
    assert vaults.repo_key(ODIN) == "-opt-Code-github-com-Soul-Brews-Studio-odin-oracle"
    assert vaults.repo_key("/x/y") == "-x-y"


def test_load_and_of_per_machine(tmp_path):
    root = str(tmp_path)
    os.makedirs(f"{root}/parts/m5/meta")
    os.makedirs(f"{root}/parts/mba/meta")
    json.dump({"vaults": [{"id": "3", "name": "odin-oracle", "path": ODIN}]}, open(f"{root}/parts/m5/meta/vaults.json", "w"))
    open(f"{root}/parts/mba/meta/vaults.json", "w").write("{broken")              # a broken file is no vaults
    vs = vaults.load(root)
    assert set(vs) == {("m5", "vault:3")}
    assert vaults.of(vs, "vault:3", ["mba", "m5"])["name"] == "odin-oracle"     # first machine that knows it
    assert vaults.of(vs, "vault:3", ["mba"]) is None                             # ids are per machine
    assert vaults.of(vs, "s1-aaaa", ["m5"]) is None


def test_an_id_counts_only_for_a_vault_of_the_notes_own_name(tmp_path):
    """relic4-scan before #153 gave vault 3 of one day to another oracle on the next."""
    root = str(tmp_path)
    for m, vs in {"m5": [("3", "neo-oracle", "/x/neo-oracle/ψ"), ("7", "odin-oracle", ODIN), ("8", "twin", "/a/twin/ψ"), ("9", "twin", "/b/twin/ψ")],
                  "mba": [("3", "odin-oracle", "/mba/odin-oracle/ψ")]}.items():
        os.makedirs(f"{root}/parts/{m}/meta")
        json.dump({"vaults": [{"id": i, "name": n, "path": p} for i, n, p in vs]}, open(f"{root}/parts/{m}/meta/vaults.json", "w"))
    vs = vaults.load(root)
    of = lambda name, *ms: vaults.of(vs, "vault:3", list(ms), name)
    assert of("neo-oracle", "m5")["path"] == "/x/neo-oracle/ψ"                                  # the id and the name agree
    assert of("odin-oracle", "m5")["path"] == ODIN                                              # the id moved: found by its name
    assert of("odin-oracle", "m5", "mba")["path"] == "/mba/odin-oracle/ψ"                       # the machine where both agree
    assert of("twin", "m5") == {"name": "twin", "path": "", "repo_key": None}                   # two of that name: no guess
    assert of("gone-oracle", "m5") == {"name": "gone-oracle", "path": "", "repo_key": None}     # the vault is not there any more
    assert of(None, "m5")["name"] == "neo-oracle"                                               # a note without a name: its id


def test_vault_hit_gets_its_oracle(root, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-10-23T14:00:00Z")
    note = row("garage keeps the backups on odin", "2026-10-20T00:00:00.000Z", sid="vault:3", role="note")
    write_parquet(os.path.join(root, "parts/m5/vault/notes.parquet"), COLS + ["title", "path"],
                  [note | {"title": "Garage plan", "path": "memory/learnings/garage.md", "cat": "odin-oracle"}])
    os.makedirs(os.path.join(root, "parts/m5/meta"), exist_ok=True)
    json.dump({"vaults": [{"id": "3", "name": "neo-oracle", "path": "/x/neo-oracle/ψ"}, {"id": "4", "name": "odin-oracle", "path": ODIN}]},
              open(os.path.join(root, "parts/m5/meta/vaults.json"), "w"))
    con = duckdb.connect()
    Parts(root).index(con, log=lambda s: None)
    fts.build(root, con, log=lambda s: None)
    hits = Relic5(root, duckdb.connect()).search("garage backups", with_="vault")["hits"]
    hit = next(h for h in hits if h["session_uuid"] == "vault:3")
    assert hit["repo_key"] == "-opt-Code-github-com-Soul-Brews-Studio-odin-oracle" and hit["session_name"] == "odin-oracle"
