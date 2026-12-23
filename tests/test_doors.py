import json, socket, subprocess, time

import pytest

from relic5 import status as S
from relic5.doors import Doors

OWNER = "nat.wrw@gmail.com"
NODES = {"100.111.101.21": {"node": "m5.follow-rankine.ts.net", "login": OWNER},
         "100.99.9.9": {"node": "shared-node.other-tailnet.ts.net", "login": "someone-else@example.com"}}


def doors():
    return Doors({"m5": "tok"}, owner=OWNER, names={"white.follow-rankine.ts.net", "white", "100.103.52.67"}, whois=NODES.get)


def test_loopback():
    d = doors()
    assert d.door("127.0.0.1", "127.0.0.1", "localhost", "") == "loopback"
    assert d.door("127.0.0.1", "127.0.0.1", "evil.example", "") is None             # DNS rebinding: Host must name the hub


def test_own_tailnet_node_needs_no_token():
    d = doors()
    assert d.door("100.103.52.67", "100.111.101.21", "white.follow-rankine.ts.net", "") == "tailnet:m5"
    assert d.door("100.103.52.67", "100.111.101.21", "evil.example", "") is None


def test_shared_in_node_and_strangers_need_a_token():
    d = doors()
    assert d.door("100.103.52.67", "100.99.9.9", "white", "") is None             # the clinic's node: another owner
    assert d.door("100.103.52.67", "100.99.1.1", "white", "") is None                # whois knows nothing
    assert d.door("100.103.52.67", "192.168.1.5", "white", "") is None               # not a tailnet address
    assert d.door("100.103.52.67", "100.99.9.9", "white", "tok") == "token:m5"
    assert d.door("100.103.52.67", "100.111.101.21", "white", "wrong") is None       # a bad token is refused, not ignored


def test_whois_is_cached():
    calls = []
    d = Doors({}, owner=OWNER, names={"white"}, whois=lambda ip: calls.append(ip) or NODES.get(ip))
    for _ in range(3):
        d.door("100.103.52.67", "100.111.101.21", "white", "")
    assert calls == ["100.111.101.21"]


def status(monkeypatch, *answers):
    """What `tailscale status --json` says, one answer after the other (the last one stays), and how often it is asked."""
    asked = []

    def run(cmd, **kw):
        assert cmd == ["tailscale", "status", "--json"]
        a = answers[min(len(asked), len(answers) - 1)]
        asked.append(a)
        if isinstance(a, Exception):
            raise a
        return subprocess.CompletedProcess(cmd, 0, stdout=a if isinstance(a, str) else json.dumps(a), stderr="")
    monkeypatch.setattr(subprocess, "run", run)
    return asked


UP = {"Self": {"DNSName": "White.follow-rankine.ts.net.", "UserID": 7, "TailscaleIPs": ["100.103.52.67"]}, "User": {"7": {"LoginName": OWNER}}}
STARTING = {"Self": {"DNSName": "", "HostName": "White", "UserID": 0, "TailscaleIPs": None}, "User": None}   # after a boot, or signed out
NOT_YET = [STARTING, "", FileNotFoundError("tailscale"), subprocess.TimeoutExpired("tailscale", 3), {**UP, "User": None}, {**UP, "User": {"7": {"LoginName": ""}}}]


@pytest.mark.parametrize("first", NOT_YET, ids=lambda a: type(a).__name__)
def test_a_hub_that_starts_before_tailscale_gets_to_know_its_owner(monkeypatch, first):
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    asked = status(monkeypatch, first, first, UP)
    d = Doors({"m5": "tok"}, whois=NODES.get)
    of_owner = lambda: d.door("100.103.52.67", "100.111.101.21", "white", "")
    served = lambda: d.served("100.111.101.21", OWNER, "white.follow-rankine.ts.net")
    assert (d.owner, "" in d.names, len(asked)) == (None, False, 1)
    assert d.door("127.0.0.1", "127.0.0.1", "localhost", "") == "loopback" and d.door("100.103.52.67", "100.111.101.21", "white", "tok") == "token:m5"
    assert (of_owner(), served(), d.door("100.103.52.67", "100.111.101.21", "", ""), len(asked)) == (None, None, None, 1), "not asked again at once"
    now[0] += 30
    assert (served(), of_owner(), len(asked)) == (None, None, 2)
    now[0] += 30
    assert (of_owner(), served(), len(asked)) == ("tailnet:m5", "tailnet:m5", 3)
    assert d.door("100.103.52.67", "100.99.9.9", "white", "") is None and d.door("100.103.52.67", "100.111.101.21", "evil.example", "") is None
    now[0] += 3000
    assert (of_owner(), len(asked)) == ("tailnet:m5", 3), "it is known now"


def test_a_whois_without_an_answer_is_asked_again_soon(monkeypatch):
    now, calls = [1000.0], []
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = Doors({}, owner=OWNER, names={"white"}, whois=lambda ip: calls.append(ip) or (NODES.get(ip) if len(calls) > 1 else None))
    come = lambda: d.door("100.103.52.67", "100.111.101.21", "white", "")
    assert (come(), come(), len(calls)) == (None, None, 1)
    now[0] += 30
    assert (come(), len(calls)) == ("tailnet:m5", 2)
    now[0] += 299
    assert (come(), len(calls)) == ("tailnet:m5", 2)


@pytest.mark.parametrize("first", NOT_YET[:4], ids=lambda a: type(a).__name__)
def test_the_name_of_the_hub_is_not_guessed_for_good(monkeypatch, first):
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(socket, "gethostname", lambda: "Whites-Mac.local")
    monkeypatch.setattr(S, "_HUB_MACHINE", [])
    monkeypatch.setattr(S, "_ASK_AT", [0.0])
    monkeypatch.delenv("RELIC5_HUB_MACHINE", raising=False)
    asked = status(monkeypatch, first, UP)
    assert (S.hub_machine(), S.hub_machine(), len(asked)) == ("Whites-Mac", "Whites-Mac", 1)
    now[0] += 30
    assert (S.hub_machine(), S.hub_machine(), len(asked)) == ("White", "White", 2)
