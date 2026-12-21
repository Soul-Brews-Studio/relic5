"""Passkey sign-in (passkeys.py) end to end through the FastAPI app, with a software authenticator: an EC P-256 key from
`cryptography`, attestation "none", authData / clientDataJSON / CBOR built here the way a browser and Touch ID do."""
import base64, hashlib, json, os, stat, struct

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from relic5.api import make_app
from relic5.doors import Doors
from relic5.passkeys import Passkeys

HUB = "hub.example.ts.net"
ORIGIN = f"https://{HUB}"
TOK = {"m5": "tok-m5"}
B = {"Authorization": "Bearer tok-m5"}
O = {"Origin": ORIGIN}


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Authenticator:
    """One passkey on a pretend device: makes the create() and get() answers a browser would send."""
    def __init__(self, rp_id: str = HUB, origin: str = ORIGIN) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(32)
        self.rp_id, self.origin, self.count, self.user = rp_id, origin, 0, b""

    def _cdj(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def create(self, pk: dict) -> dict:
        self.user = unb64u(pk["user"]["id"])
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        auth = (hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x45]) + struct.pack(">I", self.count)
                + bytes(16) + struct.pack(">H", len(self.cred_id)) + self.cred_id + cose)
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})
        return {"id": b64u(self.cred_id), "rawId": b64u(self.cred_id), "type": "public-key", "clientExtensionResults": {},
                "response": {"clientDataJSON": b64u(self._cdj("webauthn.create", pk["challenge"])),
                             "attestationObject": b64u(att), "transports": ["internal"]}}

    def get(self, pk: dict, count: int | None = None) -> dict:
        self.count = self.count + 1 if count is None else count
        auth = hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x05]) + struct.pack(">I", self.count)
        cdj = self._cdj("webauthn.get", pk["challenge"])
        sig = self.key.sign(auth + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64u(self.cred_id), "rawId": b64u(self.cred_id), "type": "public-key", "clientExtensionResults": {},
                "response": {"clientDataJSON": b64u(cdj), "authenticatorData": b64u(auth), "signature": b64u(sig),
                             "userHandle": b64u(self.user)}}


@pytest.fixture
def pk(tmp_path):
    return Passkeys(str(tmp_path / "cfg" / "passkeys.json"))


@pytest.fixture
def hub(root, pk):
    app = make_app(root, TOK, Doors(TOK, enabled=False, names={HUB}), passkeys=pk)
    return TestClient(app, base_url=ORIGIN)


def register(c, dev: Authenticator, name: str = "mac", headers: dict | None = None) -> dict:
    h = headers if headers is not None else B | O
    o = c.post("/passkey/register/options", json={"name": name}, headers=h)
    assert o.status_code == 200, o.text
    o = o.json()
    assert o["publicKey"]["rp"]["id"] == HUB and o["publicKey"]["authenticatorSelection"]["userVerification"] == "required"
    r = c.post("/passkey/register/verify", json={"ceremony": o["ceremony"], "credential": dev.create(o["publicKey"])}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def login(c, dev: Authenticator, count: int | None = None, headers: dict | None = None):
    o = c.post("/passkey/login/options", headers=headers or O).json()
    return c.post("/passkey/login/verify", json={"ceremony": o["ceremony"], "credential": dev.get(o["publicKey"], count)},
                  headers=headers or O)


def test_register_then_sign_in_then_revoke(hub, pk):
    dev = Authenticator()
    assert register(hub, dev)["name"] == "mac"
    rows = hub.get("/api/passkeys", headers=B).json()
    assert [r["name"] for r in rows] == ["mac"] and rows[0]["rp_id"] == HUB and "public_key" not in rows[0]
    assert "credential_id" not in json.dumps(rows)
    st = os.stat(pk.path)
    assert stat.S_IMODE(st.st_mode) == 0o600

    fresh = TestClient(hub.app, base_url=ORIGIN)
    assert fresh.get("/api/status").status_code == 401
    r = login(fresh, dev)
    assert r.status_code == 200 and r.json() == {"name": "mac"}
    sc = r.headers["set-cookie"].lower()
    assert "relic5_t=r5s_" in sc and "httponly" in sc and "samesite=strict" in sc and "secure" in sc
    secret = fresh.cookies.get("relic5_t")
    assert secret not in open(pk.path).read()                         # only its sha256 is kept
    assert fresh.get("/api/status").json()["you"] == "passkey:mac"
    assert pk.list()[0]["last_used"]

    # revoking the passkey ends its session at once
    assert hub.delete("/api/passkeys/mac", headers=B | O).json()["revoked"] is True
    assert fresh.get("/api/status").status_code == 401
    assert hub.delete("/api/passkeys/mac", headers=B | O).status_code == 404


def test_register_needs_a_door(hub):
    r = hub.post("/passkey/register/options", json={"name": "mac"}, headers=O)
    assert r.status_code == 401                                       # no door: the middleware refuses
    # an OAuth access token is no door here (it is good for /mcp only)
    r = hub.post("/passkey/register/options", json={"name": "mac"}, headers=O | {"Authorization": "Bearer r5o_whatever"})
    assert r.status_code == 401


def test_register_refuses_oauth_door(root, pk, monkeypatch):
    from relic5 import api
    app = make_app(root, TOK, Doors(TOK, enabled=False, names={HUB}), passkeys=pk)
    c = TestClient(app, base_url=ORIGIN)
    monkeypatch.setattr(api.oauth, "check", lambda b: "claude.ai")
    # even if an oauth door reached it (it cannot: who() gives oauth only on /mcp), the endpoint says no
    r = c.post("/passkey/register/options", json={"name": "mac"}, headers=O | {"Authorization": "Bearer r5o_x"})
    assert r.status_code in (401, 403)


def test_register_refuses_bad_name_and_csrf(hub):
    assert hub.post("/passkey/register/options", json={"name": "Bad Name"}, headers=B | O).status_code == 400
    # a cookie-only request from another site is refused (no Origin of ours, no Bearer)
    hub.get("/login", params={"t": "tok-m5"})
    r = hub.post("/passkey/register/options", json={"name": "mac"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert hub.post("/passkey/register/options", json={"name": "mac"}).status_code == 403


def test_rp_id_and_origin_must_be_the_hub(root, pk):
    dev = Authenticator()
    # a host that is not one of the hub's names
    other = TestClient(make_app(root, TOK, Doors(TOK, enabled=False, names={HUB}), passkeys=pk), base_url="https://elsewhere.test")
    r = other.post("/passkey/register/options", json={"name": "mac"}, headers=B | {"Origin": "https://elsewhere.test"})
    assert r.status_code == 403
    hub = TestClient(make_app(root, TOK, Doors(TOK, enabled=False, names={HUB}), passkeys=pk), base_url=ORIGIN)
    # http origin, or an origin on another host: refused
    assert hub.post("/passkey/register/options", json={"name": "mac"}, headers=B | {"Origin": f"http://{HUB}"}).status_code == 403
    assert hub.post("/passkey/login/options", headers={"Origin": "https://evil.example"}).status_code == 403
    # the authenticator signed for another origin: the ceremony fails
    register(hub, dev)
    bad = Authenticator(origin="https://evil.example")
    bad.key, bad.cred_id, bad.user = dev.key, dev.cred_id, dev.user
    assert login(hub, bad).status_code == 401
    # or for another rp_id
    bad2 = Authenticator(rp_id="evil.example")
    bad2.key, bad2.cred_id, bad2.user = dev.key, dev.cred_id, dev.user
    assert login(hub, bad2).status_code == 401
    assert login(hub, dev).status_code == 200


def test_challenge_is_single_use(hub):
    dev = Authenticator()
    register(hub, dev)
    o = hub.post("/passkey/login/options", headers=O).json()
    cred = dev.get(o["publicKey"])
    assert hub.post("/passkey/login/verify", json={"ceremony": o["ceremony"], "credential": cred}, headers=O).status_code == 200
    r = hub.post("/passkey/login/verify", json={"ceremony": o["ceremony"], "credential": cred}, headers=O)
    assert r.status_code == 400 and "used" in r.json()["error"]
    # a ceremony from register cannot be spent on login
    o = hub.post("/passkey/register/options", json={"name": "two"}, headers=B | O).json()
    assert hub.post("/passkey/login/verify", json={"ceremony": o["ceremony"], "credential": dev.get(o["publicKey"])},
                    headers=O).status_code == 400


def test_sign_count_rollback_refused(hub):
    dev = Authenticator()
    register(hub, dev)
    assert login(hub, dev, count=5).status_code == 200
    r = login(hub, dev, count=3)
    assert r.status_code == 401
    assert login(hub, dev, count=5).status_code == 401                 # equal is not more
    assert login(hub, dev, count=6).status_code == 200


def test_unknown_passkey_and_rate_limit(hub):
    stranger = Authenticator()
    for _ in range(10):
        assert login(hub, stranger).status_code == 401
    assert login(hub, stranger).status_code == 429


def test_no_secret_in_errors(hub):
    r = hub.post("/passkey/login/verify", json={"ceremony": "nope", "credential": {"id": "x"}}, headers=O)
    assert r.status_code == 400 and "tok-m5" not in r.text


def test_cli_list_and_revoke(hub, pk, monkeypatch, capsys):
    register(hub, Authenticator(), "phone")
    monkeypatch.setenv("RELIC5_PASSKEYS_JSON", pk.path)
    from relic5 import cli
    monkeypatch.setattr("sys.argv", ["relic5", "passkey", "list"])
    cli.main()
    assert "phone" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["relic5", "passkey", "revoke", "phone"])
    cli.main()
    assert "revoked phone" in capsys.readouterr().out and pk.list() == []
