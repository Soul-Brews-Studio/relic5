"""The skill that has an agent install relic5 (.agents/skills/relic5-setup): its self-test passes, its installer loses nothing, its pages point somewhere."""
import json, os, re, subprocess, sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(REPO, ".agents/skills/relic5-setup")


def setup(home, *args):
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    return subprocess.run(["sh", f"{SKILL}/scripts/setup.sh", *args], env=env, cwd=REPO, capture_output=True, text=True, timeout=60)


def files(home):
    return sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file())


def test_without_go_nothing_is_written(tmp_path):
    for args in (["look"], ["one", "mymac"], ["join", "mymac", "you@hub", "https://hub.example"]):
        r = setup(tmp_path, *args)
        assert r.returncode == 0, r.stderr
    assert files(tmp_path) == []


def test_one_machine_is_its_own_hub(tmp_path):
    (tmp_path / "relic5").mkdir()
    r = setup(tmp_path, "one", "mymac", "--go")
    assert r.returncode == 0, r.stderr
    conf = tmp_path / ".config/relic5"
    assert [(conf / f).read_text() for f in ("machine", "hub-ssh", "hub-url")] == ["mymac\n", "local\n", "http://127.0.0.1:8795\n"]
    assert setup(tmp_path, "one", "mymac", "--go").returncode == 0   # again: nothing to do


def test_a_machine_that_has_a_hub_keeps_it(tmp_path):
    conf = tmp_path / ".config/relic5"
    conf.mkdir(parents=True)
    (conf / "hub-url").write_text("https://ours.example\n")
    for args in (["one", "mymac", "--go"], ["join", "mymac", "you@hub", "https://hub.example", "--go"]):
        r = setup(tmp_path, *args)
        assert r.returncode == 3 and "https://ours.example" in r.stderr
    assert files(tmp_path) == [".config/relic5/hub-url"]


def test_wrong_words_are_refused_before_anything_is_written(tmp_path):
    for args in (["one", "My Mac", "--go"], ["one", "--force"], ["join", "a", "hub", "https://x"], ["join", "a", "you@hub", "hub.example"], ["one"]):
        assert setup(tmp_path, *args).returncode == 2, args
    assert files(tmp_path) == []


def test_every_link_of_the_skill_and_the_readme_goes_somewhere():
    pages = [f"{SKILL}/SKILL.md", f"{SKILL}/references/agents.md", f"{SKILL}/references/remove.md", f"{REPO}/README.md", f"{REPO}/docs/HUB.md"]
    for page in pages:
        text = re.sub(r"```.*?```", "", open(page).read(), flags=re.S)
        for to in re.findall(r"\]\(([^)#\s]+)", text) + re.findall(r'<img src="([^"]+)"', text):
            assert to.startswith("http") or os.path.exists(os.path.join(os.path.dirname(page), to)), f"{page}: {to}"


def test_claude_finds_the_same_skill():
    assert os.path.realpath(os.path.join(REPO, ".claude/skills/relic5-setup")) == os.path.realpath(SKILL)


@pytest.mark.skipif(not os.path.exists(os.path.join(REPO, ".venv/bin/relic5")), reason="needs the checkout's own .venv")
def test_the_self_test_of_the_skill_passes(tmp_path):
    out = tmp_path / "check.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("RELIC5_")}
    r = subprocess.run([sys.executable, f"{SKILL}/scripts/check.py", "--bare", "--json", str(out)], env=env, cwd=REPO, capture_output=True, text=True, timeout=900)
    d = json.loads(out.read_text())
    assert r.returncode == 0, [c for c in d["checks"] if c["result"] == "FAIL"]
    assert d["count"]["PASS"] > 90
