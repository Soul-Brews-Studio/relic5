"""passkeys.py: sign in to the hub's page with a passkey (WebAuthn: Touch ID, a phone, a security key), Nat 2026-12-22.
The hub runs behind `tailscale serve` HTTPS, so a browser gives the page a secure context and passkeys work.

  ~/.config/relic5/passkeys.json (0600, beside tokens.json; RELIC5_PASSKEYS_JSON):
    {"user_id": b64url, "keys": {name: {"credential_id", "public_key", "sign_count", "created", "last_used", "rp_id"}},
     "sessions": {sha256(secret): {"name", "exp", "created"}}}

  relic5 passkey list            names, created, last used, rp_id (never a key or a session)
  relic5 passkey revoke <name>   the passkey and every session it opened are gone at once

Adding a passkey needs a door already (a token, loopback, the tailnet, another passkey; never an OAuth connector):
Settings > Passkeys. Signing in with one gives the browser a session cookie `r5s_...` that lasts 90 days; only its
sha256 is kept, and api.py's who() maps it to the door "passkey:<name>".

The signatures, attestation and authenticator data are checked by py_webauthn (`webauthn`), never by hand here. This
module keeps the ceremonies (a challenge used once, within 5 minutes, by the same caller on the same rp_id and origin),
the sign counter and a small limit on failed sign-ins.
"""
import hashlib, hmac, json, os, secrets, threading, time
from collections import deque
from typing import Any

import webauthn
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, options_to_json_dict
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement,
                                      UserVerificationRequirement)

from .tokens import NAME
from .types_ import Json

SESSION_S = 90 * 86400
CHALLENGE_S = 300
FAILS, FAIL_WINDOW_S = 10, 60.0
MAX_CEREMONIES = 1000
PREFIX = "r5s_"


def default_path() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_PASSKEYS_JSON") or os.path.join(
        os.path.dirname(os.path.expanduser(os.environ.get("RELIC5_TOKENS_JSON", "~/.config/relic5/tokens.json"))), "passkeys.json"))


def _iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class PasskeyError(Exception):
    """A refusal with a plain message that names no secret, and the HTTP status to answer with."""
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


class Passkeys:
    def __init__(self, path: str | None = None) -> None:
        self.path = os.path.expanduser(path) if path else default_path()
        self._lock = threading.Lock()
        self._ceremonies: dict[str, Json] = {}
        self._fails: dict[str, deque[float]] = {}

    # ---- the file ----
    def load(self) -> Json:
        try:
            d: Json = json.load(open(self.path))
        except (OSError, ValueError):
            d = {}
        d.setdefault("keys", {})
        d.setdefault("sessions", {})
        return d

    def _save(self, d: Json) -> None:
        now = time.time()
        d["sessions"] = {h: v for h, v in d["sessions"].items() if v.get("exp", 0) > now and v.get("name") in d["keys"]}
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        tmp = f"{self.path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, json.dumps(d, indent=1).encode())
        finally:
            os.close(fd)
        os.replace(tmp, self.path)

    def _user_id(self, d: Json) -> bytes:
        if not d.get("user_id"):
            d["user_id"] = bytes_to_base64url(secrets.token_bytes(16))
        return base64url_to_bytes(str(d["user_id"]))

    # ---- management ----
    def list(self) -> list[Json]:
        return [{"name": n, "created": v.get("created"), "last_used": v.get("last_used"), "rp_id": v.get("rp_id")}
                for n, v in sorted(self.load()["keys"].items())]

    def revoke(self, name: str) -> bool:
        with self._lock:
            d = self.load()
            gone = d["keys"].pop(name, None) is not None
            if gone:
                self._save(d)   # its sessions go with it (_save keeps only sessions whose passkey is still there)
        return gone

    def check(self, secret: str) -> str | None:
        """A session cookie -> the passkey's name, or None (unknown, expired, or its passkey was revoked)."""
        if not secret.startswith(PREFIX):
            return None
        d = self.load()
        h, hit = sha(secret), None
        for k, v in d["sessions"].items():
            if hmac.compare_digest(h, k) and v.get("exp", 0) > time.time() and v.get("name") in d["keys"]:
                hit = str(v["name"])
        return hit

    # ---- the failed-sign-in limit ----
    def limited(self, addr: str) -> bool:
        with self._lock:
            q = self._fails.get(addr)
            now = time.monotonic()
            while q and now - q[0] > FAIL_WINDOW_S:
                q.popleft()
            return q is not None and len(q) >= FAILS

    def failed(self, addr: str) -> None:
        with self._lock:
            self._fails.setdefault(addr, deque()).append(time.monotonic())

    # ---- ceremonies ----
    def _put(self, kind: str, challenge: bytes, rp_id: str, origin: str, bind: str, name: str | None = None) -> str:
        cid = secrets.token_urlsafe(18)
        now = time.time()
        with self._lock:
            self._ceremonies = {k: v for k, v in self._ceremonies.items() if v["exp"] > now}
            while len(self._ceremonies) >= MAX_CEREMONIES:   # a flood of open requests cannot grow memory: oldest go
                self._ceremonies.pop(next(iter(self._ceremonies)))
            self._ceremonies[cid] = {"kind": kind, "challenge": challenge, "rp_id": rp_id, "origin": origin, "bind": bind,
                                     "name": name, "exp": now + CHALLENGE_S}
        return cid

    def _take(self, cid: str, kind: str, rp_id: str, origin: str, bind: str) -> Json:
        """A ceremony is spent the moment it is looked at, whether the rest passes or not."""
        with self._lock:
            c = self._ceremonies.pop(cid, None) if isinstance(cid, str) else None
        if not c or c["exp"] < time.time() or c["kind"] != kind:
            raise PasskeyError("this sign-in request is unknown, used or expired: start again")
        if c["rp_id"] != rp_id or c["origin"] != origin or c["bind"] != bind:
            raise PasskeyError("this request was started somewhere else: start again", 403)
        return c

    def register_options(self, rp_id: str, origin: str, bind: str, name: str) -> Json:
        if not NAME.match(name or ""):
            raise PasskeyError("a passkey name is a-z 0-9 - (up to 40)")
        with self._lock:
            d = self.load()
            if name in d["keys"]:
                raise PasskeyError(f"a passkey named {name} already exists: pick another name or revoke it first")
            fresh = not d.get("user_id")
            uid = self._user_id(d)
            if fresh:
                self._save(d)
        opts = webauthn.generate_registration_options(
            rp_id=rp_id, rp_name="relic5", user_name="relic5", user_id=uid, user_display_name=f"relic5 ({name})",
            authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED,
                                                                   user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(v["credential_id"]))
                                 for v in d["keys"].values() if v.get("rp_id") == rp_id])
        cid = self._put("register", opts.challenge, rp_id, origin, bind, name)
        return {"ceremony": cid, "publicKey": options_to_json_dict(opts)}

    def register_verify(self, cid: str, credential: Any, rp_id: str, origin: str, bind: str) -> Json:
        c = self._take(cid, "register", rp_id, origin, bind)
        if not isinstance(credential, dict):
            raise PasskeyError("credential must be a JSON object")
        try:
            v = webauthn.verify_registration_response(credential=credential, expected_challenge=c["challenge"],
                                                      expected_rp_id=rp_id, expected_origin=origin,
                                                      require_user_verification=True)
        except (WebAuthnException, ValueError, KeyError, TypeError) as ex:
            raise PasskeyError(f"the passkey was not accepted: {str(ex)[:200] or type(ex).__name__}") from None
        name = str(c["name"])
        cred_id = bytes_to_base64url(v.credential_id)
        with self._lock:
            d = self.load()
            if name in d["keys"]:
                raise PasskeyError(f"a passkey named {name} already exists")
            if any(k.get("credential_id") == cred_id for k in d["keys"].values()):
                raise PasskeyError("this passkey is already registered")
            d["keys"][name] = {"credential_id": cred_id, "public_key": bytes_to_base64url(v.credential_public_key),
                               "sign_count": v.sign_count, "created": _iso(), "last_used": None, "rp_id": rp_id}
            self._save(d)
        return {"name": name, "rp_id": rp_id, "created": d["keys"][name]["created"]}

    def login_options(self, rp_id: str, origin: str, bind: str) -> Json:
        # no allowCredentials: the passkeys are discoverable (resident), so the browser offers the ones it holds and
        # the page needs no user name, and an unsigned caller learns nothing about which passkeys exist
        opts = webauthn.generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
        cid = self._put("login", opts.challenge, rp_id, origin, bind)
        return {"ceremony": cid, "publicKey": options_to_json_dict(opts)}

    def login_verify(self, cid: str, credential: Any, rp_id: str, origin: str, bind: str, addr: str) -> tuple[str, str]:
        """-> (passkey name, a new session secret to set as the cookie). Each failure counts toward the limit."""
        if self.limited(addr):
            raise PasskeyError("too many failed sign-ins: wait a minute", 429)
        try:
            return self._login(cid, credential, rp_id, origin, bind)
        except PasskeyError:
            self.failed(addr)
            raise

    def _login(self, cid: str, credential: Any, rp_id: str, origin: str, bind: str) -> tuple[str, str]:
        c = self._take(cid, "login", rp_id, origin, bind)
        if not isinstance(credential, dict) or not isinstance(credential.get("rawId") or credential.get("id"), str):
            raise PasskeyError("credential must be a JSON object with an id")
        cred_id = str(credential.get("rawId") or credential.get("id"))
        d = self.load()
        hit = [(n, k) for n, k in d["keys"].items() if k.get("credential_id") == cred_id and k.get("rp_id") == rp_id]
        if not hit:
            raise PasskeyError("this passkey is not registered on this hub", 401)
        name, key = hit[0]
        handle = (credential.get("response") or {}).get("userHandle") if isinstance(credential.get("response"), dict) else None
        if handle and handle != d.get("user_id"):
            raise PasskeyError("this passkey belongs to another account", 401)
        old = int(key.get("sign_count") or 0)
        try:
            v = webauthn.verify_authentication_response(credential=credential, expected_challenge=c["challenge"],
                                                        expected_rp_id=rp_id, expected_origin=origin,
                                                        credential_public_key=base64url_to_bytes(key["public_key"]),
                                                        credential_current_sign_count=old, require_user_verification=True)
        except (WebAuthnException, ValueError, KeyError, TypeError) as ex:
            raise PasskeyError(f"the passkey was not accepted: {str(ex)[:200] or type(ex).__name__}", 401) from None
        if (v.new_sign_count or old) and v.new_sign_count <= old:   # a cloned authenticator; py_webauthn checks it too
            raise PasskeyError("the passkey's counter went backwards", 401)
        secret = PREFIX + secrets.token_urlsafe(32)
        with self._lock:
            d = self.load()
            if name not in d["keys"]:
                raise PasskeyError("this passkey was just revoked", 401)
            d["keys"][name] |= {"sign_count": v.new_sign_count, "last_used": _iso()}
            d["sessions"][sha(secret)] = {"name": name, "exp": time.time() + SESSION_S, "created": _iso()}
            self._save(d)
        return name, secret
