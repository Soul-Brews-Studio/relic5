"""rules.py: relic_rule over the memory, config and trace data relic5 already holds (issue #269 acceptance 3-7).

The fixtures are the real notes of the tailscale rule (names, repos and dates as relic5 holds them on 2026-10-29,
texts cut to the sentences that matter), so a later edit of a live note cannot break the test. The live check is
bin/relic5-rule-check."""
import hashlib, json, os

from relic5 import config, memory, rules

from test_config import GLOBAL, TREE, put as put_config

FORBIDS = ["netbird", "wireguard", "wg0", "black.local", "192.168.", "10.10.0."]


def note(root, repo, name, ts, body, typ="feedback", machine="m5", origin=None, project=None):
    project = project or "-opt-Code-github-com-" + repo.replace("/", "-")
    d = os.path.join(root, "parts", machine, "memory", "claude", project, "memory")
    os.makedirs(d, exist_ok=True)
    o = f"\n  originSessionId: {origin}" if origin else ""
    with open(os.path.join(d, name + ".md"), "w") as f:
        f.write(f"---\nname: {name}\ndescription: \"{body.splitlines()[0]}\"\nmetadata:\n  type: {typ}{o}\n  modified: {ts}\n---\n\n{body}\n")


EIGHT = [   # the #269 table: date, repo, note
    ("2026-04-02T03:00:00Z", "laris-co/homelab", "tailscale-ips-not-wireguard", "Use Tailscale IPs, not WireGuard 10.10.0.x."),
    ("2026-09-17T03:00:00Z", "dryoungdo-wellness-clinic/mycelium-oracle", "no-more-black", "No more black: now we are in tailscale vpn."),
    ("2026-09-26T03:00:00Z", "laris-co/sandbox", "netbird-deprecated", "NetBird is deprecated; reach every box over tailscale."),
    ("2026-10-05T03:00:00Z", "Soul-Brews-Studio/kvmbox-oracle", "netbird-retired-tailscale-only",
     "Nat: \"we dont use netbird anymore we go tailscale\". Tailscale only."),
    ("2026-10-21T03:00:00Z", "laris-co/laris-meshtastic", "serve-on-tailscale-not-netbird", "Serve on tailscale, not netbird."),
    ("2026-10-22T03:00:00Z", "dryoungdo-wellness-clinic/mycelium-oracle", "no-more-black-or-wireguard",
     "No more black, no WireGuard: tailscale only."),
    ("2026-10-23T03:00:00Z", "laris-co/nexus-oracle", "network-tailscale-only", "Fleet networking is Tailscale only (no WireGuard, no NetBird)."),
    ("2026-10-23T04:00:00Z", "laris-co/neo-oracle", "feedback-fleet-network-tailscale", "The fleet network is tailscale; never NetBird."),
    ("2026-10-24T02:14:52Z", "laris-co/neo-oracle", "tailscale-only-vpn",
     "Tailscale is the only VPN. Older memories that name NetBird routes describe history, not current routes."),
]
SERVE = """relic serve + relic-ui run under pm2 as nat@white.local on LAN, because m5 and white are on DIFFERENT NetBird networks

**m5 and white are on two different NetBird networks** (m5 profile commu, white profile default).
m5 reaches white **only over LAN `192.168.1.179`** — both overlays are unroutable from m5.

**Superseded 2026-10-24:** NetBird is retired; tailscale is the only VPN ([[tailscale-only-vpn]]). Keep this as history; route via the tailnet."""
ATS = """iOS ATS blocks plain HTTP to a NetBird 100.x IP even with NSAllowsLocalNetworking

An app pairing over plain HTTP with a server on the Mac's NetBird address `100.111.101.21` failed before any byte left the device.

**Superseded 2026-10-24:** NetBird is retired; tailscale is the only VPN. The ATS finding still holds for ANY 100.x address."""


def fleet(root):
    for ts, repo, name, body in EIGHT:
        note(root, repo, name, ts, body, origin="e6eaf465" if name == "tailscale-only-vpn" else None)
    note(root, "laris-co/neo-oracle", "white-relic-serve-and-mesh", "2026-10-24T02:06:01Z", SERVE, typ="reference")
    note(root, "laris-co/neo-oracle", "ats-netbird-ip-literal", "2026-10-07T20:15:35Z", ATS, typ="reference")
    # acceptance 7, the false positive: a fact ABOUT the retired thing, after its retirement
    note(root, "laris-co/neo-oracle", "oracle-netbird-gone", "2026-10-25T01:00:00Z",
         "`*.oracle.netbird` no longer resolves; it was the old mesh name.", typ="reference")
    # written while NetBird was still the mesh (before 2026-09-26): history, not a contradiction
    note(root, "nat-build-with-oracle/4sep-fri2026-oracle", "netbird-urls-not-localhost", "2026-09-03T07:45:13Z",
         "Hand back netbird URLs (http://m5.oracle.netbird:PORT) for anything served here.")
    # a live contradiction nobody marked: after the rule, names the retired route as the way in
    note(root, "laris-co/ops-oracle", "white-over-lan", "2026-10-26T01:00:00Z", "Reach white over 192.168.1.179:8795 for the hub.", typ="project")
    # repo config files, so the project folders above resolve to their repos (the config layer knows those dirs)
    for repo in ("laris-co/homelab", "dryoungdo-wellness-clinic/mycelium-oracle", "laris-co/sandbox", "Soul-Brews-Studio/kvmbox-oracle",
                 "laris-co/laris-meshtastic", "laris-co/nexus-oracle", "laris-co/neo-oracle", "laris-co/ops-oracle"):
        put_config(root, "m5", "beta", f"ghq/github.com/{repo}/CLAUDE.md", f"# {repo}\n\nrepo rules")
    put_config(root, "m5", "beta", "ghq/github.com/CLAUDE.md", TREE)
    put_config(root, "m5", "beta", "home/claude/CLAUDE.md", GLOBAL)          # the 2026-10-22 global entry
    memory.build(root)
    config.build(root)
    commit(root, "github.com/Soul-Brews-Studio/oracle-app-kit", "fc416ce", "2026-10-08T03:00:00Z", "pairing: HTTP + JSON server",
           "The Mac app serves the pairing API over HTTP + JSON on 127.0.0.1 and its NetBird address only.")
    commit(root, "github.com/laris-co/homelab", "1a2b3c4", "2026-08-01T03:00:00Z", "mesh: peers",
           "Peers reach each other over NetBird; m5 at m5.oracle.netbird.")        # before NetBird was retired: history


def commit(root, repo, h, ts, title, body):
    """One row of gitlog.py's table (index/_git/commits.parquet), appended."""
    import pyarrow as pa, pyarrow.parquet as pq
    p = os.path.join(root, "index", "_git", "commits.parquet")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    rows = pq.read_table(p).to_pylist() if os.path.exists(p) else []
    rows.append({"msgkey": hashlib.md5(h.encode()).hexdigest(), "month": ts[:7], "ts": ts, "repo": repo, "hash": h,
                 "title": title, "text": f"{title}\n\n{body}", "role": "commit-claude"})
    pq.write_table(pa.Table.from_pylist(rows), p)


def queries(root, rows):
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    with open(os.path.join(root, "logs", "queries.jsonl"), "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def link_of(root, name):
    import pyarrow.parquet as pq
    r = next(r for r in pq.read_table(os.path.join(root, "index/_memory/notes.parquet")).to_pylist() if r["title"] == name)
    return f"relic5://{r['month']}/{r['msgkey']}"


def test_restatement_timeline_in_date_order(tmp_path):
    """Acceptance 3: the restatements come back in date order with repo and note name, and the global CLAUDE.md entry
    dated 2026-10-22. They are candidates (unbound) until #270 binds them: the count sits next to the triple."""
    root = str(tmp_path)
    fleet(root)
    r = rules.rule(root, "tailscale only", forbids=FORBIDS)
    got = [(x["ts"][:10], x["repo"], x["name"]) for x in r["restatements"]]
    assert got == [(ts[:10], repo.replace("/", "-"), name) for ts, repo, name, _ in EIGHT]
    assert r["triple"]["reissued"] == 0 and r["triple"]["candidates"] == 9
    g = r["reachability"]["global"]
    assert g == [{"scope": "beta:home/claude/CLAUDE.md", "since": "dated 2026-10-22 by its heading", "basis": "heading date"}]
    assert "white-relic-serve-and-mesh" not in [x["name"] for x in r["restatements"]]   # it contradicts, it does not restate


def test_reachability_is_computed_over_the_real_parent_chain(tmp_path):
    """Acceptance 4: before 2026-10-22 no loading CLAUDE.md carried the rule; from then on the global one does, and the
    answer says it rests on the heading's date. The chain is walked from the cwd: a worktree reaches its repo's file."""
    root = str(tmp_path)
    fleet(root)
    note(root, "laris-co/neo-oracle", "wt-restatement", "2026-10-25T00:00:00Z", "Tailscale only, again.",
         project="-opt-Code-github-com-laris-co-neo-oracle-wt-proof-book-neo-28oct")
    put_config(root, "m5", "beta", "ghq/github.com/laris-co/neo-oracle/CLAUDE.md", "# neo\n\n## Network (Nat, 2026-10-24)\n\nTailscale is the only VPN.")
    memory.build(root)
    config.build(root)
    r = rules.rule(root, "tailscale only", forbids=FORBIDS)
    by = {x["name"]: x for x in r["restatements"]}
    assert by["tailscale-ips-not-wireguard"]["reachable_then"] is False and by["tailscale-ips-not-wireguard"]["cwd"] == "github.com/laris-co/homelab"
    assert by["network-tailscale-only"]["carried_then"] == ["beta:home/claude/CLAUDE.md"]
    wt = by["wt-restatement"]
    assert wt["cwd"] == "github.com/laris-co/neo-oracle"
    assert wt["loading"] == ["beta:home/claude/CLAUDE.md", "ghq/github.com/CLAUDE.md", "ghq/github.com/laris-co/neo-oracle/CLAUDE.md"]
    assert wt["carried_by"] == ["beta:home/claude/CLAUDE.md", "ghq/github.com/laris-co/neo-oracle/CLAUDE.md"]
    assert sorted(r["reachability"]["carried_now"]) == ["beta:home/claude/CLAUDE.md", "ghq/github.com/laris-co/neo-oracle/CLAUDE.md"]
    neo = next(c for c in r["config"] if c["scope"] == "ghq/github.com/laris-co/neo-oracle/CLAUDE.md")
    assert neo["since"] == "dated 2026-10-24 by its heading"


def test_contradictions_are_flagged_with_reasons_and_nothing_is_edited(tmp_path):
    """Acceptance 5 + 7: the two neo-oracle notes are flagged against the rule with their dates and a reason; both
    already carry "Superseded 2026-10-24", so they are acknowledged, not live. The unmarked one is live. A fact about
    the retired thing is not flagged, nor a note written before NetBird was retired. No file changes."""
    root = str(tmp_path)
    fleet(root)
    before = {os.path.join(d, f): hashlib.md5(open(os.path.join(d, f), "rb").read()).hexdigest()
              for d, _, fs in os.walk(os.path.join(root, "parts")) for f in fs}
    r = rules.rule(root, "tailscale only", forbids=FORBIDS)
    fl = {x["name"]: x for x in r["contradictions"]}
    assert set(fl) == {"white-relic-serve-and-mesh", "ats-netbird-ip-literal", "white-over-lan", "fc416ce pairing: HTTP + JSON server"}
    serve, ats, lan = fl["white-relic-serve-and-mesh"], fl["ats-netbird-ip-literal"], fl["white-over-lan"]
    assert serve["ts"][:10] == "2026-10-24" and any("192.168.1.179" in x["sentence"] for x in serve["sentences"])
    assert ats["ts"][:10] == "2026-10-07" and ats["term"] == "netbird" and ats["cue"] == "an IP address"
    assert serve["acknowledged"] == "marked superseded 2026-10-24" and ats["acknowledged"] == "marked superseded 2026-10-24"
    assert lan["acknowledged"] is None and "with no retirement word" in lan["reason"]
    assert all(x["reason"] for x in r["contradictions"])
    assert "oracle-netbird-gone" not in fl and "netbird-urls-not-localhost" not in fl
    assert r["retired"]["netbird"][:10] == "2026-09-26" and r["retired"]["192.168."] is None
    app = fl["fc416ce pairing: HTTP + JSON server"]
    assert app["kind"] == "commit" and app["repo"] == "github.com/Soul-Brews-Studio/oracle-app-kit" and app["acknowledged"] is None
    assert app["ts"][:10] == "2026-10-08" and "NetBird address only" in app["sentence"]   # the one real positive (nexus, 2026-10-29)
    assert r["retired_by"]["netbird"] == "memory laris-co-sandbox/netbird-deprecated"
    assert r["triple"]["contradicted"] == 2 and r["triple"]["flagged"] == 4
    after = {p: hashlib.md5(open(p, "rb").read()).hexdigest() for p in before}
    assert after == before


def test_the_triple_counts_digs_from_recorded_chains(tmp_path):
    """Acceptance 6: dug-for comes from the stored search chains: c15b98d7c4 (2026-10-29, 9 searches and a found note)
    is one, and a chain that never touched the rule is not."""
    root = str(tmp_path)
    fleet(root)
    vpn = link_of(root, "tailscale-only-vpn")
    queries(root, [
        {"id": "c15b98d7c4", "root": "c15b98d7c4", "parent": None, "at": "2026-10-29T03:10:00Z", "tool": "relic_search",
         "query": "netbird retired", "args": {}, "hits": 10, "top": [{"link": vpn}], "client": "claude"},
        {"id": "af14bff20e", "root": "c15b98d7c4", "parent": "c15b98d7c4", "at": "2026-10-29T03:40:00Z", "tool": "relic_found",
         "query": "how often was the tailscale rule restated", "args": {"goal": "how often was the tailscale rule restated",
         "how": "9 searches", "found": "eight restatements", "links": [vpn]}, "client": "claude"},
        {"id": "aaaaaaaaaa", "root": "aaaaaaaaaa", "parent": None, "at": "2026-10-29T04:00:00Z", "tool": "relic_search",
         "query": "gb300 power cap", "args": {}, "hits": 3, "top": [], "client": "claude"},
    ])
    r = rules.rule(root, "tailscale only", forbids=FORBIDS)
    assert [d["root"] for d in r["digs"]] == ["c15b98d7c4"] and r["digs"][0]["found"]
    assert {k: r["triple"][k] for k in ("reissued", "candidates", "dug", "contradicted", "flagged")} == \
        {"reissued": 0, "candidates": 9, "dug": 1, "contradicted": 2, "flagged": 4}
    assert r["triple"]["live_by"] == {"memory": 1, "config": 0, "commit": 1}
    assert r["line"].startswith("re-issued 0 bound · candidates 9 · dug for 1 · contradicted 2 live (4 flagged) of ")
    assert "1 of 2 commits" in r["line"] and "retirement dates: 0 given (none), 6 derived" in r["line"]
    given = rules.rule(root, "tailscale only", forbids=FORBIDS, retired_at={"netbird": "2026-10-22"})
    assert given["retired"]["netbird"] == "2026-10-22" and given["retired_by"]["netbird"] == "given"
    assert "retirement dates: 1 given (netbird), 5 derived" in given["line"]
    assert "ats-netbird-ip-literal" not in [x["name"] for x in given["contradictions"]]   # 10-07: before the given date
    other = rules.rule(root, "gb300 power cap")
    assert other["triple"]["dug"] == 1 and other["triple"]["contradicted"] is None   # no forbids: K is not computed


def test_enforcement_flags_come_first_with_their_account(tmp_path):
    """A global CLAUDE.md that still names the retired route loads into every session: it leads the list, labeled with
    the account and home it lives in (nexus, 2026-10-29: nat@white's host table)."""
    root = str(tmp_path)
    fleet(root)
    put_config(root, "white", "nat", "home/claude/CLAUDE.md", "# nat\n\n## Fleet — SSH Hosts\n\n| mba | 192.168.1.187 | mba.local | LAN |\n")
    put_config(root, "white", "nat", "home/claude/skills/hey/SKILL.md", "# hey\n\n## Fleet machine names\n\n| mba | mba.wg / 10.20.0.3 | WireGuard |\n")
    config.build(root)
    r = rules.rule(root, "tailscale only", forbids=FORBIDS + ["10.20.0."], retired_at={"10.20.0.": "2026-10-22"})
    top = r["contradictions"][:2]
    assert [x["loads"] for x in top] == ["loads into every session of nat@white", "a skill of nat@white"]
    assert top[0]["where"] == ["nat@white:~/.claude/CLAUDE.md"] and top[1]["where"] == ["nat@white:~/.claude/skills/hey/SKILL.md"]
    assert r["triple"]["live_by"]["config"] == 2 and r["contradictions"][-1]["kind"] == "commit"


def test_cwd_of_needs_a_known_directory():
    dirs = {"github.com/laris-co/neo-oracle", "github.com/laris-co/neo", "github.com", ""}
    assert rules.cwd_of("-opt-Code-github-com-laris-co-neo-oracle", dirs) == "github.com/laris-co/neo-oracle"
    assert rules.cwd_of("-Users-nat-Code-github-com-laris-co-neo-oracle-wt-x", dirs) == "github.com/laris-co/neo-oracle"
    assert rules.cwd_of("-opt-Code-github-com-laris-co-neon", dirs) == "github.com"
    assert rules.cwd_of("-tmp-scratch", dirs) is None


def test_rule_through_mcp_and_api(root, monkeypatch):
    from fastapi.testclient import TestClient
    from relic5.api import make_app
    from relic5.doors import Doors
    monkeypatch.setenv("RELIC5_WARM", "0")
    fleet(root)
    c = TestClient(make_app(root, {"m5": "t"}, Doors({"m5": "t"}, enabled=False)))
    h = {"Authorization": "Bearer t"}
    a = c.get("/api/rule", params={"phrase": "tailscale only", "forbids": ",".join(FORBIDS)}, headers=h).json()
    assert a["triple"]["candidates"] == 9 and a["triple"]["flagged"] == 4
    assert c.get("/api/rule", headers=h).status_code in (400, 422)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "relic_rule", "arguments": {"phrase": "tailscale only", "forbids": FORBIDS}}}
    res = c.post("/mcp", json=body, headers=h).json()["result"]
    assert not res.get("isError") and "candidates 9" in res["content"][0]["text"]


# ---- #270: the rule's own chain (ruleevents.py), its state, its proposals ----

NOW = "2026-10-30T00:00:00Z"
RID = "net/tailscale-only"


def tree(root):
    """md5 of every file under root except the rule log: what a read, a proposal or an event must leave alone."""
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if not p.endswith(os.path.join("logs", "rules.jsonl")):
                out[p] = hashlib.md5(open(p, "rb").read()).hexdigest()
    return out


def test_a_chain_accumulates_and_supersession_keeps_the_old_wording(tmp_path, monkeypatch):
    """Acceptance 1 + 7: three events of one rule are one chain in order, each naming its ancestor, none lost or
    rewritten; the superseded wording is still there with its date."""
    from relic5 import ruleevents as E
    root = str(tmp_path)
    fleet(root)
    texts = ["No more black: tailscale.", "NetBird is retired too: tailscale only.", "Tailscale is the only VPN: no NetBird, no WireGuard, no black."]
    ids = []
    for i, t in enumerate(texts):
        monkeypatch.setenv("RELIC5_NOW", f"2026-10-2{i}T03:00:00Z")
        ids.append(E.event(root, RID, t, goal="one rule, one identity", found="widened", phrase="tailscale only", forbids=FORBIDS if i == 2 else None)["id"])
    ch = E.chain(root, RID)
    assert [e["text"] for e in ch["events"]] == texts and [e["supersedes"] for e in ch["events"]] == [None, ids[0], ids[1]]
    assert [e["superseded_by"] for e in ch["events"]] == [ids[1], ids[2], None]
    assert [e["at"][:10] for e in ch["events"]] == ["2026-10-20", "2026-10-21", "2026-10-22"]
    assert ch["phrase"] == "tailscale only" and ch["forbids"] == FORBIDS and ch["current"]["text"] == texts[2]
    assert len(open(os.path.join(root, "logs/rules.jsonl")).read().splitlines()) == 3
    assert E.listing(root) == [{"rule": RID, "events": 3, "first": "2026-10-20T03:00:00Z", "unexplained": 3, "last": "2026-10-22T03:00:00Z", "text": texts[2]}]
    import pytest
    from relic5.query import UsageError
    with pytest.raises(UsageError, match="not an event of"):
        E.event(root, RID, "x", supersedes="deadbeef00")
    with pytest.raises(UsageError, match="an id like"):
        E.event(root, "Not A Rule", "x")


def test_the_why_survives_or_the_event_is_unexplained(tmp_path, monkeypatch):
    """Acceptance 2: a why link comes back when the rule is read; an event without one takes the bound note's
    originSessionId when that session's thinking is on the hub, and is reported unexplained when it is not."""
    from relic5 import ruleevents as E
    root = str(tmp_path)
    fleet(root)
    note(root, "laris-co/neo-oracle", "tailscale-with-origin", "2026-10-25T00:00:00Z", "Tailscale only, decided in session.", origin="5e55-1")
    note(root, "laris-co/neo-oracle", "tailscale-origin-gone", "2026-10-26T00:00:00Z", "Tailscale only, session not on the hub.", origin="5e55-2")
    memory.build(root)
    monkeypatch.setenv("RELIC5_NOW", NOW)
    think = lambda sid: {"5e55-1": 12}.get(sid)
    a = E.event(root, RID, "Tailscale only.", why="relic5://2026-10/abc123", phrase="tailscale only")
    b = E.event(root, RID, "Tailscale only (neo).", binds=[link_of(root, "tailscale-with-origin")], thinking=think)
    c = E.event(root, RID, "Tailscale only (again).", binds=[link_of(root, "tailscale-origin-gone")], thinking=think)
    d = E.event(root, RID, "Tailscale only (bare).")
    assert (a["why"], a["why_from"], a["unexplained"]) == ("relic5://2026-10/abc123", "given", False)
    assert (b["why"], b["why_from"]) == ("relic5://session/5e55-1", "originSessionId of tailscale-with-origin")
    assert c["unexplained"] and c["why"] is None and "unexplained" in c["note"] and d["unexplained"]
    r = rules.rule(root, "", rule_id=RID)
    assert [e["why"] for e in r["chain"]] == ["relic5://2026-10/abc123", "relic5://session/5e55-1", None, None]
    assert r["unexplained"] == [c["id"], d["id"]]
    by = {x["name"]: x for x in r["restatements"]}
    assert by["tailscale-with-origin"]["bound"] == b["id"] and by["tailscale-only-vpn"]["bound"] is None
    assert r["triple"]["reissued"] == 4 and r["triple"]["candidates"] == len(r["restatements"]) - 2   # unbound ones stay visible
    import pytest
    from relic5.query import UsageError
    with pytest.raises(UsageError, match="already bound"):
        E.event(root, RID, "again", binds=[link_of(root, "tailscale-with-origin")])


def test_digs_are_counted_from_real_chains_for_a_rule_id(tmp_path, monkeypatch):
    """Acceptance 3: M comes from the stored search chains, c15b98d7c4 among them; a rule nobody searched for scores 0."""
    from relic5 import ruleevents as E
    root = str(tmp_path)
    fleet(root)
    monkeypatch.setenv("RELIC5_NOW", NOW)
    vpn = link_of(root, "tailscale-only-vpn")
    queries(root, [{"id": "c15b98d7c4", "root": "c15b98d7c4", "parent": None, "at": "2026-10-29T03:10:00Z", "tool": "relic_search",
                    "query": "netbird retired", "args": {}, "hits": 10, "top": [{"link": vpn}], "client": "claude"}])
    E.event(root, RID, "Tailscale is the only VPN.", binds=[vpn], phrase="tailscale only", forbids=FORBIDS)
    E.event(root, "ops/gb300-power-cap", "Cap gb300 at 240 W.", phrase="gb300 power cap")
    r = rules.rule(root, "", rule_id=RID)
    assert [d["root"] for d in r["digs"]] == ["c15b98d7c4"] and r["triple"]["dug"] == 1 and r["forbids"] == FORBIDS
    assert rules.rule(root, "", rule_id="ops/gb300-power-cap")["triple"]["dug"] == 0


def test_promotion_fires_when_unreachable_and_not_when_already_loaded(tmp_path, monkeypatch):
    """Acceptance 4: restated often where no loading CLAUDE.md carries it -> a promotion proposal naming the target
    scope (the nearest file that loads at all those places). Restated often where a loading file already carried it
    -> no promotion, and the answer says wording or placement."""
    root = str(tmp_path)
    for i, repo in enumerate(("laris-co/alpha-oracle", "laris-co/beta-oracle", "laris-co/gamma-oracle")):
        note(root, repo, f"pnpm-only-{i}", f"2026-10-2{i}T03:00:00Z", "Use pnpm only, never npm install.")
        put_config(root, "m5", "beta", f"ghq/github.com/{repo}/CLAUDE.md", f"# {repo}\n\nrepo rules")
    put_config(root, "m5", "beta", "home/claude/CLAUDE.md", "# global\n\n## Style\n\nBe brief.")
    memory.build(root)
    config.build(root)
    monkeypatch.setenv("RELIC5_NOW", NOW)
    before = tree(root)
    r = rules.rule(root, "pnpm only")
    assert r["state"]["name"] == "unreachable" and r["reachability"]["carried_now"] == []
    p = [x for x in r["proposals"] if x["kind"] == "promote"]
    assert len(p) == 1 and p[0]["target"] == "ghq/github.com/laris-co/CLAUDE.md" and "org" in p[0]["what"]
    assert len(p[0]["from"]) == 3 and p[0]["edits"].startswith("none")
    assert tree(root) == before                                         # acceptance 6: a proposal edits nothing

    # the same rule, now carried by the global file since before the notes: restating it is not a reach problem
    put_config(root, "m5", "beta", "home/claude/CLAUDE.md", "# global\n\n## Packages (Nat, 2026-10-01)\n\nUse pnpm only.")
    config.build(root)
    r = rules.rule(root, "pnpm only")
    assert r["state"]["name"] == "not-landing" and not [x for x in r["proposals"] if x["kind"] == "promote"]
    assert "wording or placement" in r["state"]["evidence"] and "beta:home/claude/CLAUDE.md" in r["state"]["evidence"]

    # all in one repo -> that repo's own file; spanning orgs -> the host's; one outside the code tree -> the home file
    from relic5 import ruleevents as E
    assert E.target(["github.com/laris-co/x", "github.com/laris-co/x/wt/y"])[0] == "ghq/github.com/laris-co/x/CLAUDE.md"
    assert E.target(["github.com/laris-co/x", "github.com/other/y"])[0] == "ghq/github.com/CLAUDE.md"
    assert E.target(["github.com/laris-co/x", None])[0] == "home/CLAUDE.md"


def test_quiet_is_working_or_dormant_by_relevance_and_never_dormant_when_contradicted(tmp_path, monkeypatch):
    """Acceptance 5, with relevance as the fourth input: quiet with the subject still in the work is `working`, a state
    of its own with its evidence; quiet with the subject gone is `dormant` (propose history); N = 0 with K > 0 is
    `contradicted`, never proposed for history."""
    root = str(tmp_path)
    fleet(root)
    monkeypatch.setenv("RELIC5_NOW", "2027-06-01T00:00:00Z")           # seven months after the last restatement
    before = tree(root)
    r = rules.rule(root, "tailscale only", forbids=FORBIDS)
    assert r["state"]["inputs"]["reissued"] == 0 and r["triple"]["contradicted"] == 2
    assert r["state"]["name"] == "contradicted" and not [x for x in r["proposals"] if x["kind"] == "history"]
    assert [x["kind"] for x in r["proposals"]] == ["flag", "flag"] and all(x["edits"].startswith("none") for x in r["proposals"])
    gap = next(g for g in r["gaps"] if g["kind"] == "commit")           # scope 5: said on, done on, both named
    assert (gap["said"], gap["did"], gap["days_after"], gap["term"]) == ("2026-09-26", "2026-10-08", 12, "netbird")

    quiet = rules.rule(root, "tailscale only")                          # no forbids: K is not computed
    assert quiet["state"]["name"] == "dormant" and quiet["state"]["inputs"]["relevance"] == 0
    h = [x for x in quiet["proposals"] if x["kind"] == "history"]
    assert len(h) == 1 and "beta:home/claude/CLAUDE.md" in h[0]["target"] and "nothing is deleted" in h[0]["edits"]

    commit(root, "github.com/laris-co/homelab", "9f8e7d6", "2027-05-20T03:00:00Z", "serve: bind the tailscale address", "Bind the tailscale address only.")
    work = rules.rule(root, "tailscale only")
    assert work["state"]["name"] == "working" and work["proposals"] == [] and work["relevance"]["commits"] == 1
    assert "doing its job" in work["state"]["evidence"] and work["line"].endswith("· state working")
    assert {p: v for p, v in tree(root).items() if "_git" not in p} == {p: v for p, v in before.items() if "_git" not in p}   # only the test's own commit row changed


def test_rule_events_through_mcp_edit_nothing_but_the_rule_log(root, monkeypatch):
    """Acceptance 6 end to end: an event written through the hub touches logs/rules.jsonl and no CLAUDE.md, memory
    note or index file; relic_rule {rule} reads it back; with no text the tool lists and reads."""
    from fastapi.testclient import TestClient
    from relic5.api import make_app
    from relic5.doors import Doors
    monkeypatch.setenv("RELIC5_WARM", "0")
    monkeypatch.setenv("RELIC5_NOW", NOW)
    fleet(root)
    c = TestClient(make_app(root, {"m5": "t"}, Doors({"m5": "t"}, enabled=False)))
    h = {"Authorization": "Bearer t"}
    def call(name, args):
        res = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, headers=h).json()["result"]
        return res.get("isError"), json.loads(res["content"][0]["text"]) if not res.get("isError") else res["content"][0]["text"]
    skip = lambda t: {p: v for p, v in t.items() if "/logs/" not in p and "/.cache" not in p}
    before = skip(tree(root))
    err, ev = call("relic_rule_event", {"rule": RID, "text": "Tailscale is the only VPN.", "goal": "bind the eight notes", "found": "one identity",
                                        "binds": [link_of(root, "tailscale-only-vpn")], "phrase": "tailscale only", "forbids": FORBIDS})
    assert not err and ev["noted"] and ev["events"] == 1 and ev["unexplained"] and ev["supersedes"] is None
    err, r = call("relic_rule", {"rule": RID})
    assert not err and r["rule"] == RID and r["triple"]["reissued"] == 1 and r["triple"]["candidates"] == 8 and r["chain"][0]["by"]
    assert r["state"]["name"] == "contradicted" and "re-issued 1 bound · candidates 8" in r["line"]
    err, ch = call("relic_rule_event", {"rule": RID})
    assert not err and len(ch["events"]) == 1
    err, ls = call("relic_rule_event", {})
    assert not err and [x["rule"] for x in ls["rules"]] == [RID]
    assert call("relic_rule_event", {"rule": "x", "text": "t"})[0]
    assert skip(tree(root)) == before
    api = c.get("/api/rule", params={"rule": RID, "window": 30}, headers=h).json()
    assert api["rule"] == RID and api["state"]["window_days"] == 30
