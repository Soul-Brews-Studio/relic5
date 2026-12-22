"""The declared list of what bin/relic5-push may send (src/relic5/pushpaths.py) against what it really sends (#356)."""
import os, re, subprocess

import pytest

from relic5 import pushpaths

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH = os.path.join(REPO, "bin/relic5-push")
FAKE_SSH = '#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-l" ]; do shift 2; done\nshift\nexport HOME="$FAKE_HUB_HOME"\ncd "$HOME" && exec sh -c "$*"\n'
M = "m5"


def w(p, text="x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def world(tmp_path):
    """A machine whose HOME is full of things push must NOT send, beside the things it may. Never touches the real home."""
    home, hub, fb = tmp_path / "home", tmp_path / "hubhome", tmp_path / "fakebin"
    src, scan, gitc, disc, atlas = (tmp_path / n for n in ("extract", "scan", "gitc", "disc", "atlas"))
    for d in (home, hub, fb):
        d.mkdir()
    for s in pushpaths.STREAMS:
        w(src / s / "2026-10.parquet")
        w(src / s / "secrets.env"); w(src / s / ".hidden.parquet"); w(src / s / "sub/deep.parquet"); w(src / s / "notes.txt")
    w(src / "report/readings.jsonl"); w(src / "report/session-readings.jsonl"); w(src / "report/other.json"); w(src / ".lock")
    for n in ("sessions.parquet", "months.json", "vaults.json", "other.parquet", "token.json"):
        w(scan / "meta" / n)
    w(home / ".claude/projects/p/memory/note.md"); w(home / ".claude/projects/p/memory/note.txt")
    w(home / ".claude/projects/p/x/memory/deep.md"); w(home / ".claude/projects/p/memory/sub/n.md")
    w(home / ".claude/projects/p/abc.jsonl"); w(home / ".claude/.credentials.json"); w(home / ".claude/settings.json")
    w(home / ".claude/CLAUDE.md", "# rules\n"); w(home / ".ssh/id_ed25519", "PRIVATE"); w(home / ".env")
    w(gitc / "github.com/o/r.log"); w(gitc / "github.com/o/r.log.refs"); w(gitc / "github.com/o/leak.txt"); w(gitc / "x.tmp")
    w(disc / "g.jsonl.gz"); w(disc / "g.stamp"); w(disc / "secret.json")
    w(atlas / "manifest.json", "{}")
    (fb / "ssh").write_text(FAKE_SSH); (fb / "ssh").chmod(0o755)
    (fb / "ghq").write_text(f"#!/bin/sh\n[ \"$1\" = root ] && echo {tmp_path}/ghq && exit 0\nexit 0\n"); (fb / "ghq").chmod(0o755)
    e = dict(os.environ, HOME=str(home), PATH=f"{fb}:{os.environ['PATH']}", FAKE_HUB_HOME=str(hub), RELIC5_SRC=str(src),
             RELIC5_HUB="hub", RELIC5_MACHINE=M, RELIC5_NEW_MACHINE="1", RELIC5_SCAN=str(scan), RELIC5_GIT="1",
             RELIC5_GIT_CACHE=str(gitc), RELIC5_DISCORD_CACHE=str(disc), ATLAS_BLOBS=str(atlas), RELIC5_PUSH_SECRETS="off",
             RELIC5_CONFIG_STAGE=str(tmp_path / "stage"), RELIC5_MACHINE_FILE=str(tmp_path / "none"),
             RELIC5_HUB_SSH_FILE=str(tmp_path / "none"), RELIC5_CHAIN_LOG="")
    return hub, e


def run(e, *a):
    return subprocess.run([PUSH, *a], env=e, capture_output=True, text=True)


def test_every_file_a_push_creates_is_declared(world):
    hub, e = world
    r = run(e)
    assert r.returncode == 0, r.stderr
    root = hub / "relic5"
    sent = sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)
    assert any(s.startswith("parts/m5/text/") for s in sent) and any(s.startswith("readings/") for s in sent)
    assert any("/memory/" in s for s in sent) and any("/git/" in s for s in sent) and any("/discord/" in s for s in sent)
    assert any("/config/" in s for s in sent) and any("/meta/" in s for s in sent)
    outside = [s for s in sent if not pushpaths.allowed(s, M)]
    assert "logs/jobs.jsonl" in sent
    assert outside == [], f"push sent paths no declared pattern covers: {outside}"
    for bad in ("secrets.env", "notes.txt", "deep.parquet", ".hidden", "credentials", "settings.json", "id_ed25519", "abc.jsonl",
                "note.txt", "deep.md", "n.md", "other.parquet", "token.json", "other.json", ".refs", "leak.txt", "g.stamp", "secret.json", ".env"):
        assert not [s for s in sent if bad in s], (bad, sent)


def test_a_path_outside_the_list_is_not_allowed():
    for rel in ("parts/m5/settings.json", "parts/m5/text/x.txt", "parts/m5/text/sub/x.parquet", "parts/m6/text/x.parquet",
                "parts/m5/ssh/id_ed25519", "readings/m6.jsonl", "parts/m5/memory/h/p/abc.jsonl", "parts/m5/git/x.refs"):
        assert not pushpaths.allowed(rel, M), rel
    for rel in ("parts/m5/text/2026-10.parquet", "parts/m5/memory/claude/p/memory/n.md", "parts/m5/git/github.com/o/r.log",
                "readings/sessions/m5.jsonl", "parts/m5/config/nat/ghq/CLAUDE.md"):
        assert pushpaths.allowed(rel, M), rel


def test_every_destination_in_the_script_is_declared():
    """Static half: a new rsync destination in bin/relic5-push fails here until pushpaths.py names it."""
    text = open(PUSH).read()
    dests = set(re.findall(r'"\$R\$(?:target|rroot)[^"]*"', text))
    assert len(dests) >= 12, dests
    segs = [p.replace("{machine}", M).split("/") for p, _, _ in pushpaths.PUSH_PATHS]

    def covered(dest: str) -> bool:
        d = dest.strip('"').replace("$R$target", "parts/" + M).replace("$R$rroot", "readings")
        d = d.replace("$s", "@S").replace("$MACHINE", M).strip("/").split("/")
        for decl in segs:
            if len(d) > len(decl) and decl[-1] != "**" and "**" not in decl:
                continue
            ok = True
            for i, seg in enumerate(d):
                if i >= len(decl):
                    ok = "**" in decl
                    break
                want = decl[i]
                if want == "**" or want == "*" and seg.startswith("$") or seg == "@S" and want in pushpaths.STREAMS or want == seg:
                    continue
                if "*" in want and re.fullmatch(want.replace(".", r"\.").replace("*", ".*"), seg):
                    continue
                ok = False
                break
            if ok:
                return True
        return False

    assert [d for d in sorted(dests) if not covered(d)] == []
    s3 = set(re.findall(r'"\$S3HUB/[^"]*"', text))
    assert len(s3) >= 2, s3
    for d in s3:   # parts/<machine>/$rel walks the staging tree the rsyncs above filled, so those are bounded by them
        rel = d.strip('"').replace("$S3HUB/", "")
        if rel.startswith("parts/$MACHINE"):   # includes the listing at the top of the script
            continue
        assert pushpaths.allowed(re.sub(r"[^/]*\$[^/]*$", "x.jsonl", rel).replace("$MACHINE", M), M), d
    assert re.search(r'^STREAMS="\$\{RELIC5_STREAMS:-' + " ".join(pushpaths.STREAMS) + r'\}"', text, re.M)


def test_a_stream_outside_the_list_is_refused(world):
    hub, e = world
    r = run(dict(e, RELIC5_STREAMS="text report"))
    assert r.returncode == 2 and "not one push may send" in r.stderr
    assert not (hub / "relic5").exists()


def test_the_readme_privacy_statement_and_product_agree_with_the_list():
    readme = open(os.path.join(REPO, "README.md")).read()
    priv = readme[readme.index("## Privacy"):]
    priv = priv[:priv.index("\n## ", 5)]
    for must in ("pushpaths.py", "RELIC5_PUSH_SECRETS", "/mcp", "OAuth", "tailnet", "not redacted", "never the value"):
        assert must in priv, must
    for stream in pushpaths.STREAMS:
        assert f"`{stream}`" in priv, stream
    product = open(os.path.join(REPO, "PRODUCT.md")).read()
    assert "no public exposure" not in product and "/mcp" in product and "Privacy" in product


def test_the_readme_states_the_real_size_of_the_public_mcp_surface():
    from relic5 import mcp
    readme = open(os.path.join(REPO, "README.md")).read()
    priv = readme[readme.index("## Privacy"):]
    priv = priv[:priv.index("\n## ", 5)]
    assert "five MCP tools" not in priv and "five tools" not in readme
    assert f"{len(mcp.TOOLS)} MCP tools" in priv and "relic_artifact_put" in priv and "writes" in priv
    assert "relic_artifact_put" in {t["name"] for t in mcp._public_tools()}


def test_the_push_finds_the_checkout_venv_python_when_none_is_given():
    script = open(os.path.join(REPO, "bin/relic5-push")).read()
    assert "RELIC5_PYTHON" in script and ".venv/bin/python" in script
