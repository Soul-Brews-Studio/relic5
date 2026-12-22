"""release.yml (#375): the release comes from the bump and never replaces a tag or an asset. Text checks: pyyaml is not in the venv."""
import os, re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


def test_alpha_is_prerelease_and_the_tag_is_the_calver_name():
    assert "a[0-9]*" in CODE and "--prerelease" in CODE
    assert "s/a([0-9]+)$/-alpha.\\1/" in CODE      # same mapping as bin/relic5-mirror
    assert "--target \"$GITHUB_SHA\"" in CODE and "contents: write" in CODE


def test_notes_come_from_the_prs_since_the_last_tag():
    assert "git describe --tags --abbrev=0" in CODE and "\\(#[0-9]+\\)$" in CODE and "--notes-file" in CODE


def test_deploy_still_checks_out_a_tag_never_an_untagged_commit():
    mirror = open(os.path.join(REPO, "bin/relic5-mirror")).read()
    assert "rev=${arg:-v$(echo \"$ver\" | sed -E 's/a([0-9]+)$/-alpha.\\1/')}" in mirror and "checkout -q --detach '$rev'" in mirror
    docs = open(os.path.join(REPO, "docs/SELF-HOSTING.md")).read()
    assert "checks out that release tag" in docs and ".github/workflows/release.yml" in docs
