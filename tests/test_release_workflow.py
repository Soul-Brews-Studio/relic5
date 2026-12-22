"""release.yml (#375): the release comes from the bump and never replaces a tag or an asset. Workflow text checks (pyyaml is not in the venv) plus bin/relic5-release run for real."""
import os, re, subprocess

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "bin/relic5-release")
WF = open(os.path.join(REPO, ".github/workflows/release.yml")).read()
CODE = "\n".join(l for l in WF.splitlines() if not l.lstrip().startswith("#"))


def test_triggers_only_on_a_pyproject_change_on_alpha_or_main():
    assert re.search(r"^on:\n  push:\n    branches: \[alpha, main\]\n    paths: \[pyproject\.toml\]\n", CODE, re.M)
    assert "pull_request" not in CODE and "workflow_dispatch" not in CODE and "schedule" not in CODE


def test_tag_and_release_are_checked_before_anything_is_made():
    guard = CODE.index("git ls-remote --exit-code --tags origin")
    assert guard < CODE.index("gh release view")
    assert CODE.index("gh release view") < CODE.index("gh release create")
    assert re.search(r"already exists.*\n\s*\S.*exit 1|already exists[^\n]*exit 1", CODE)


def test_nothing_can_replace_a_tag_or_an_asset():
    for bad in ("--clobber", "--force", " -f ", "git tag -f", "git push", "gh release upload", "gh release edit", "gh release delete", "--admin"):
        assert bad not in CODE, bad
    assert "set -euo pipefail" in CODE


def test_workflow_calls_the_script_for_tag_and_notes():
    assert "bin/relic5-release plan" in CODE and "bin/relic5-release notes" in CODE
    assert "--target \"$GITHUB_SHA\"" in CODE and "contents: write" in CODE and "--prerelease" in CODE


def _plan(tmp_path, now, before=None):
    f = tmp_path / "now.toml"; f.write_text(f'[project]\nversion = "{now}"\n')
    args = [SCRIPT, "plan", str(f)]
    if before:
        g = tmp_path / "before.toml"; g.write_text(f'[project]\nversion = "{before}"\n'); args.append(str(g))
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    return dict(l.split("=", 1) for l in out.split())


def test_plan_alpha_is_prerelease_with_the_calver_tag(tmp_path):
    assert _plan(tmp_path, "26.12.22a753", "26.12.22a704") == {"bump": "yes", "tag": "v26.12.22-alpha.753", "pre": "true"}


def test_plan_stable_and_rc_and_unchanged(tmp_path):
    assert _plan(tmp_path, "26.12.22") == {"bump": "yes", "tag": "v26.12.22", "pre": "false"}
    assert _plan(tmp_path, "1.2.0rc1")["pre"] == "true"
    assert _plan(tmp_path, "26.12.22a753", "26.12.22a753") == {"bump": "no"}


def _git(d, *a, **kw):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
               HOME=str(d), GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=alpha", *a], cwd=d, env=env,
                          capture_output=True, text=True, check=True).stdout


def test_notes_list_squash_and_merge_commit_prs_not_branch_commits(tmp_path):
    d = tmp_path / "r"; d.mkdir()
    _git(d, "init", "-q"); _git(d, "commit", "-q", "--allow-empty", "-m", "start"); _git(d, "tag", "v1")
    _git(d, "commit", "-q", "--allow-empty", "-m", "web: squash change (#357)")
    _git(d, "checkout", "-q", "-b", "feat"); _git(d, "commit", "-q", "--allow-empty", "-m", "branch commit (#353)")
    _git(d, "checkout", "-q", "alpha")
    _git(d, "merge", "-q", "--no-ff", "feat", "-m", "Merge pull request #360 from org/feat", "-m", "Links that open at the message")
    _git(d, "commit", "-q", "--allow-empty", "-m", "bump: v26.12.22a1 (#361)")
    env = dict(os.environ, HOME=str(d))
    out = subprocess.run([SCRIPT, "notes", "v26.12.22-alpha.1", "v1"], cwd=d, env=env, capture_output=True, text=True, check=True).stdout
    items = [l for l in out.splitlines() if l.startswith("- ")]
    assert items == ["- Links that open at the message (#360)", "- web: squash change (#357)"]
    assert "(#353)" not in out and "bump:" not in out and "Changes since v1" in out


def test_notes_with_no_prs_says_so(tmp_path):
    d = tmp_path / "r"; d.mkdir()
    _git(d, "init", "-q"); _git(d, "commit", "-q", "--allow-empty", "-m", "plain")
    out = subprocess.run([SCRIPT, "notes", "v1"], cwd=d, capture_output=True, text=True, check=True).stdout
    assert "- no merged PRs" in out


def test_deploy_still_checks_out_a_tag_never_an_untagged_commit():
    mirror = open(os.path.join(REPO, "bin/relic5-mirror")).read()
    assert "rev=${arg:-v$(echo \"$ver\" | sed -E 's/a([0-9]+)$/-alpha.\\1/')}" in mirror and "checkout -q --detach '$rev'" in mirror
    docs = open(os.path.join(REPO, "docs/SELF-HOSTING.md")).read()
    assert "checks out that release tag" in docs and ".github/workflows/release.yml" in docs
