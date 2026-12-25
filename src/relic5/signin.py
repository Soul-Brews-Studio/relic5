"""signin.py: the page a browser gets instead of a bare JSON 401 (Nat, 2026-12-22). One self-contained HTML page, no
external assets: a token box (POST /login) and "Sign in with passkey" (passkeys.py, /passkey/login/*). Served with
no-store and a strict CSP: the one inline script and style carry a fresh nonce."""
import html, re, secrets
from urllib.parse import urlparse

_SAFE = re.compile(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/?-]*$")


def safe_next(nxt: str | None) -> str:
    """A same-origin path to land on after sign-in, else "/": never another host (//x, /\\x, a scheme), never /login."""
    n = (nxt or "").strip()
    if not n or not _SAFE.match(n) or n.startswith(("//", "/\\")) or "\\" in n:
        return "/"
    u = urlparse(n)
    if u.scheme or u.netloc or u.path.startswith(("/login", "/passkey/")):
        return "/"
    return n


def csp(nonce: str) -> str:
    return (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; img-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")


def headers(nonce: str) -> dict[str, str]:
    """same-origin, not no-referrer: with that one a browser posts the form with `Origin: null`, also to its own site, and
    /login refuses it (#464). Other sites still learn nothing."""
    return {"cache-control": "no-store", "content-security-policy": csp(nonce), "x-frame-options": "DENY",
            "x-content-type-options": "nosniff", "referrer-policy": "same-origin"}


SCRIPT = r"""
(function () {
  var btn = document.getElementById("pk"), why = document.getElementById("pkwhy"), err = document.getElementById("pkerr");
  var next = document.body.getAttribute("data-next") || "/";
  if (!window.PublicKeyCredential || !window.isSecureContext) {
    why.textContent = !window.isSecureContext
      ? "Passkeys need a secure page: open the hub at its https:// tailnet address."
      : "This browser has no passkey support.";
    return;
  }
  btn.hidden = false;
  function b2u(s) { s = s.replace(/-/g, "+").replace(/_/g, "/"); while (s.length % 4) s += "=";
    var b = atob(s), a = new Uint8Array(b.length); for (var i = 0; i < b.length; i++) a[i] = b.charCodeAt(i); return a.buffer; }
  function u2b(buf) { var a = new Uint8Array(buf), s = ""; for (var i = 0; i < a.length; i++) s += String.fromCharCode(a[i]);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function post(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); });
  }
  btn.addEventListener("click", function () {
    err.textContent = ""; btn.disabled = true;
    post("/passkey/login/options", {}).then(function (o) {
      var pk = o.publicKey; pk.challenge = b2u(pk.challenge);
      (pk.allowCredentials || []).forEach(function (c) { c.id = b2u(c.id); });
      return navigator.credentials.get({ publicKey: pk }).then(function (c) {
        var r = c.response;
        return post("/passkey/login/verify", { ceremony: o.ceremony, credential: { id: c.id, rawId: u2b(c.rawId), type: c.type,
          response: { clientDataJSON: u2b(r.clientDataJSON), authenticatorData: u2b(r.authenticatorData), signature: u2b(r.signature),
                      userHandle: r.userHandle ? u2b(r.userHandle) : null },
          clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {},
          authenticatorAttachment: c.authenticatorAttachment || null } });
      });
    }).then(function () { location.replace(next); }, function (e) {
      btn.disabled = false;
      err.textContent = e && e.name === "NotAllowedError" ? "Passkey sign-in was cancelled." : "Passkey sign-in failed: " + (e && e.message || e);
    });
  });
})();
"""

STYLE = """
body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#0a0a0f;color:#e8e8ef;font:15px/1.55 system-ui,-apple-system,sans-serif}
main{width:min(420px,calc(100vw - 32px));background:#12121a;border:1px solid #23232f;border-radius:16px;padding:28px}
h1{margin:0 0 6px;font-size:20px} p{margin:0 0 14px;color:#a8a8b8}
label{display:block;margin:18px 0 6px;font-weight:600}
input[type=password]{box-sizing:border-box;width:100%;min-height:44px;padding:10px 12px;border-radius:10px;border:1px solid #2e2e3c;background:#0a0a0f;color:#e8e8ef;font:14px ui-monospace,monospace}
input[type=password]:focus{outline:2px solid #64b5f6;outline-offset:1px}
button{margin-top:14px;width:100%;min-height:44px;border:0;border-radius:10px;background:#64b5f6;color:#0a0a0f;font-weight:700;font-size:15px;cursor:pointer}
button.alt{background:transparent;color:#64b5f6;border:1px solid #64b5f6} button:disabled{opacity:.6;cursor:default}
.or{display:flex;align-items:center;gap:10px;margin:22px 0 4px;color:#77778a;font-size:13px}
.or::before,.or::after{content:"";flex:1;height:1px;background:#23232f}
.err{color:#ff8a80;margin:12px 0 0} small{display:block;margin-top:10px;color:#77778a}
"""


def page(nonce: str, nxt: str = "/", error: str = "") -> str:
    e = html.escape
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="same-origin"><title>Sign in to relic5</title><link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style nonce="{nonce}">{STYLE}</style></head><body data-next="{e(nxt)}"><main>
<h1>Sign in to relic5</h1>
<p>This hub holds every machine's Claude Code and Codex history. Sign in with one of its tokens or a passkey.</p>
<form method="post" action="/login"><input type="hidden" name="next" value="{e(nxt)}">
<label for="t">A relic5 token</label><input id="t" name="t" type="password" autocomplete="current-password" required autofocus placeholder="relic5 token new &lt;name&gt; on the hub">
{f'<p class="err" role="alert">{e(error)}</p>' if error else ''}
<button type="submit">Sign in</button></form>
<div class="or">or</div>
<button id="pk" class="alt" type="button" hidden>Sign in with passkey</button>
<small id="pkwhy"></small><p id="pkerr" class="err" role="alert"></p>
<small>Add a passkey in Settings, Passkeys, after you sign in with a token.</small>
</main><script nonce="{nonce}">{SCRIPT}</script></body></html>"""


def nonce() -> str:
    return secrets.token_urlsafe(16)


def reads_html(accept: str) -> bool:
    """A browser going to a page or posting a form names text/html; fetch(), curl and API clients do not."""
    return "text/html" in accept.lower()


def wants_html(method: str, path: str, accept: str) -> bool:
    """A browser opening a page: GET, Accept names text/html, and not the API or MCP (they keep the JSON 401)."""
    return method == "GET" and reads_html(accept) and not path.startswith("/api/") and path != "/mcp" \
        and not path.startswith("/mcp/")

