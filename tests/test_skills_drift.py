"""skills_drift.py (#374): the skills whose SKILL.md differs between machines, from the config layer's parquet."""
import duckdb
import pytest
from conftest import write_parquet
from fastapi.testclient import TestClient

from relic5 import mcp
from relic5.api import make_app
from relic5.doors import Doors
from relic5.query import Relic5
from relic5.skills import skills
from relic5.skills_drift import _name

COLS = ["role", "path", "text", "ts", "msgkey"]   # + paths: "user@machine:rel", as config.rows writes it
T = {"section": "BIGINT", "current": "BOOLEAN", "paths": "VARCHAR[]"}
HOME = "parts/{}/config/beta/home/claude/skills/{}/SKILL.md"
PLUGIN = "parts/{}/config/beta/home/claude/plugins/cache/openai-codex/codex/{}/skills/rescue/SKILL.md"


def sec(path, text, i=0, current=True, role="config-skill"):
    seg = path.split("/")
    return {"role": role, "path": path, "text": text, "ts": "2026-12-01T00:00:00+07:00", "msgkey": f"{path}#{i}{text}",
            "section": i, "current": current, "paths": [f"{seg[3]}@{seg[1]}:{'/'.join(seg[4:])}"]}


@pytest.fixture
def hub(tmp_path):
    rows = [
        sec(HOME.format("m5", "rrr"), "# rrr\n\nretro v2"), sec(HOME.format("white", "rrr"), "# rrr\n\nretro v2"),
        sec(HOME.format("m6", "rrr"), "# rrr\n\nretro v1"),                                  # the odd one out
        sec(HOME.format("m5", "same"), "# same\n\nidentical"), sec(HOME.format("white", "same"), "# same\n\nidentical"),
        sec(HOME.format("m5", "solo"), "# solo\n\nonly here"),                                # one machine: no drift
        sec(HOME.format("m5", "multi"), "# multi", 0), sec(HOME.format("m5", "multi"), "second", 1),   # two sections
        sec(HOME.format("white", "multi"), "# multi", 0), sec(HOME.format("white", "multi"), "second EDITED", 1),
        sec(HOME.format("m6", "old"), "# old\n\nnew text"), sec(HOME.format("m6", "old"), "# old\n\nold text", 0, current=False),   # history
        sec(HOME.format("white", "old"), "# old\n\nnew text"),
        sec(PLUGIN.format("m5", "1.0.4"), "# rescue a"), sec(PLUGIN.format("white", "1.0.5"), "# rescue b"),
        sec("parts/m5/config/beta/home/claude/CLAUDE.md", "not a skill", role="config-claudemd"),
    ]
    write_parquet(str(tmp_path / "index/_config/sections.parquet"), COLS + list(T), rows, types=T)
    return Relic5(str(tmp_path), duckdb.connect())


def by_name(out):
    return {x["skill"]: x for x in out["skills"]}


def test_a_skill_with_two_versions_names_the_machines_of_each(hub):
    out = skills(hub, drift=True)
    s = by_name(out)
    assert set(s) == {"rrr", "multi", "codex:rescue"}            # same, solo and old are not drift; CLAUDE.md is not a skill
    v = s["rrr"]["versions"]
    assert [x["machines"] for x in v] == [["m5", "white"], ["m6"]] and v[0]["hash"] != v[1]["hash"]
    assert len(v[0]["hash"]) == 12 and s["rrr"]["copies"] == 2 and s["rrr"]["drifted"]
    assert (out["drifted"], out["total_skills"], out["machines"]) == (3, 6, ["m5", "m6", "white"])


def test_one_edited_section_of_a_file_is_a_new_version_and_history_is_ignored(hub):
    s = by_name(skills(hub, drift=True))
    assert sorted(m for v in s["multi"]["versions"] for m in v["machines"]) == ["m5", "white"] and s["multi"]["copies"] == 2
    assert "old" not in s                                          # m6's old text is current = false: m6 and white agree
    assert by_name(skills(hub, drift=True, contains="old")) == {}


def test_a_plugin_skill_is_plugin_colon_name_and_machines_missing_it_are_listed(hub):
    s = by_name(skills(hub, drift=True))
    assert {v["paths"][0].split("/")[-4] for v in s["codex:rescue"]["versions"]} == {"1.0.4", "1.0.5"}
    assert s["codex:rescue"]["machines_missing"] == ["m6"] and s["rrr"]["machines_missing"] == []
    assert _name(PLUGIN.format("m5", "1.0.4")) == "codex:rescue" and _name(HOME.format("m5", "RRR")) == "rrr"
    assert _name("parts/m5/config/b/home/claude/CLAUDE.md") == ""


def test_filters_and_the_top_cut(hub):
    assert list(by_name(skills(hub, drift=True, contains="rr"))) == ["rrr"]
    only = by_name(skills(hub, drift=True, machine="m6"))
    assert list(only) == ["rrr"]                                   # M's skills that differ from the others, compared with all machines
    assert [x["machines"] for x in only["rrr"]["versions"]] == [["m5", "white"], ["m6"]]
    assert by_name(skills(hub, drift=True, machine="m5")).keys() == {"rrr", "multi", "codex:rescue"}
    assert len(skills(hub, drift=True, top=1)["skills"]) == 1
    assert skills(hub, drift=True, top=1)["drifted"] == 3


def test_no_config_layer_is_an_empty_answer(tmp_path):
    out = skills(Relic5(str(tmp_path), duckdb.connect()), drift=True)
    assert out["skills"] == [] and out["drifted"] == 0 and out["machines"] == []


def test_mcp_and_http_and_the_hash_never_carry_the_text(hub):
    ok, r = mcp.call_tool(hub, "relic_skills", {"drift": True, "contains": "rrr"})
    assert ok and [x["skill"] for x in r["skills"]] == ["rrr"]
    assert "retro v1" not in str(r) and "retro v2" not in str(r)   # hashes and counts only
    ok, r = mcp.call_tool(hub, "relic_skills", {"drift": "yes"})
    assert not ok
    tokens = {"m5": "tok-m5"}
    c = TestClient(make_app(hub.parts.root, tokens, Doors(tokens, enabled=False)))
    r = c.get("/api/skills", params={"drift": "1"}, headers={"Authorization": "Bearer tok-m5"})
    assert r.status_code == 200 and [x["skill"] for x in r.json()["skills"]] == ["codex:rescue", "multi", "rrr"]


def test_the_cli_prints_the_versions(hub, capsys, monkeypatch):
    from relic5 import cli
    monkeypatch.setattr(cli, "call", lambda path, p: skills(hub, drift=True, contains=p.get("contains")))
    cli.main(["skills", "--drift", "--contains", "rrr"])
    out = capsys.readouterr().out
    assert "skills that differ between machines: 3 of 6" in out and "/rrr  2 versions" in out and "m5, white" in out


def test_real_folded_layer_keeps_every_machine_and_whole_files(tmp_path):
    """config.build folds identical sections of several machines into ONE row (path = the first machine's file; machines
    and paths list all). Written by the real build, not by hand: this is what a hub holds."""
    import os
    from relic5 import config

    def put(m, skill, text):
        f = tmp_path / "parts" / m / "config" / "nat" / "home" / "claude" / "skills" / skill / "SKILL.md"
        os.makedirs(f.parent, exist_ok=True)
        f.write_text(text)

    put("m5", "rrr", "# rrr\n\nintro\n\n## Steps\n\nstep a\n")
    put("white", "rrr", "# rrr\n\nintro\n\n## Steps\n\nstep a\n")
    put("m6", "rrr", "# rrr\n\nintro EDITED\n\n## Steps\n\nstep a\n")       # section 1 folds under m5's path
    put("m5", "same", "# same\n\nidentical\n")
    put("white", "same", "# same\n\nidentical\n")
    assert config.build(str(tmp_path))
    r = Relic5(str(tmp_path), duckdb.connect())
    s = by_name(drift_all(r))
    v = s["rrr"]["versions"]
    assert [x["machines"] for x in v] == [["m5", "white"], ["m6"]]
    assert [x["sections"] for x in v] == [2, 2] and v[1]["chars"] == v[0]["chars"] + len(" EDITED")
    assert s["rrr"]["machines_missing"] == [] and s["same"]["versions"][0]["machines"] == ["m5", "white"]
    assert s["same"]["machines_missing"] == ["m6"] and s["same"]["drifted"] is False


def drift_all(r):
    from relic5.skills_drift import drift
    return drift(r, all_skills=True)


def test_identical_caches_and_homes_on_two_machines_are_not_drift_and_a_machine_filter_compares_all(tmp_path):
    """Plugin cache leftovers (old version folders) and a second ~/.claude-* home must not read as drift (real build)."""
    import os
    from relic5 import config

    def put(m, rel, text):
        f = tmp_path / "parts" / m / "config" / "nat" / rel
        os.makedirs(f.parent, exist_ok=True)
        f.write_text(text)

    for m in ("m5", "white"):
        put(m, "home/claude/plugins/cache/mk/codex/1.0.4/skills/rescue/SKILL.md", "# rescue\n\nold\n")
        put(m, "home/claude/plugins/cache/mk/codex/1.0.10/skills/rescue/SKILL.md", "# rescue\n\nnew\n")
        put(m, "home/claude/skills/twin/SKILL.md", "# twin\n\na\n")
        put(m, "home/claude-beta/skills/twin/SKILL.md", "# twin\n\nb\n")
    put("m6", "home/claude/plugins/cache/mk/codex/1.0.4/skills/rescue/SKILL.md", "# rescue\n\nold\n")   # stale: 1.0.10 not yet there
    put("m6", "home/claude/skills/twin/SKILL.md", "# twin\n\na\n")                                    # no beta copy
    assert config.build(str(tmp_path))
    r = Relic5(str(tmp_path), duckdb.connect())
    both = by_name(drift_all(r))
    assert [(s, both[s]["drifted"]) for s in sorted(both)] == [("codex:rescue", True), ("twin", True)]     # m6 differs from m5/white
    from relic5.skills_drift import drift
    only = drift(r, machine="m5")
    assert {x["skill"] for x in only["skills"]} == {"codex:rescue", "twin"} and only["drifted"] == 2
    r2 = by_name(drift(r, all_skills=True))
    assert [v["machines"] for v in r2["codex:rescue"]["versions"]] == [["m5", "white"], ["m6"]]   # newest per machine only
    assert any("claude-beta" in h for v in r2["twin"]["versions"] for h in v["homes"])


def test_two_machines_holding_the_same_cache_and_homes_do_not_drift(tmp_path):
    import os
    from relic5 import config
    from relic5.skills_drift import drift
    for m in ("m5", "white"):
        for rel, text in (("home/claude/plugins/cache/mk/codex/1.0.4/skills/rescue/SKILL.md", "# rescue\n\nold\n"),
                          ("home/claude/plugins/cache/mk/codex/1.0.5/skills/rescue/SKILL.md", "# rescue\n\nnew\n"),
                          ("home/claude/skills/twin/SKILL.md", "# twin\n\na\n"),
                          ("home/claude-beta/skills/twin/SKILL.md", "# twin\n\nb\n")):
            f = tmp_path / "parts" / m / "config" / "nat" / rel
            os.makedirs(f.parent, exist_ok=True)
            f.write_text(text)
    assert config.build(str(tmp_path))
    r = drift(Relic5(str(tmp_path), duckdb.connect()))
    assert r["skills"] == [] and r["drifted"] == 0 and r["total_skills"] == 2


def test_the_cli_render_lines(hub):
    from relic5.skills_drift import render
    assert render(skills(hub, drift=True, contains="rrr"))[1] == "  /rrr  2 versions"
