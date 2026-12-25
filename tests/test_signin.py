"""One click opens relic5 signed in (#475): whoever has a token trades it for a code (POST /api/signin), the link carries the code
behind a #, and the sign-in page posts it. Who gets a code, what it opens and how often, and what the page does with a link."""
import hashlib, json, os, re, shutil, subprocess, time
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from relic5 import signin
from relic5.api import make_app
from relic5.doors import Doors
from relic5.tokens import Tokens
from test_passkeys import HUB, ORIGIN, Authenticator, login, pk, register   # noqa: F401  (pk is a fixture)

O = {"Origin": ORIGIN}
R = {"X-Relic5-Request": "1"}
HTML = {"Accept": "text/html,application/xhtml+xml"}
USED = "That link was used already or is older than 2 minutes. Open relic5 again from the app or with `relic5 open`."


@pytest.fixture
def T(tmp_path):
    t = Tokens(str(tmp_path / "cfg" / "tokens.json"), str(tmp_path / "cfg" / "tokens"))
    t.secret = t.new("mba")
    (tmp_path / "cfg" / "tokens").write_text("m5 tok-m5\n")   # a line of the legacy file is a token too
    return t


@pytest.fixture
def app(root, T, pk):   # noqa: F811
    return make_app(root, T, Doors(T, enabled=False, names={HUB}), passkeys=pk)


def browser(app, base=ORIGIN):
    return TestClient(app, base_url=base, follow_redirects=False)


def ask(c, secret=None, **headers):
    return c.post("/api/signin", headers=R | ({"Authorization": f"Bearer {secret}"} if secret else {}) | headers)


def code_of(c, secret):
    r = ask(c, secret)
    assert r.status_code == 200, r.text
    return r.json()["code"]


def enter(c, code, nxt="/", headers=O):
    return c.post("/login", data={"t": code, "next": nxt}, headers=HTML | headers)


def test_who_gets_a_code(app, T, monkeypatch):
    c = browser(app)
    for secret, name in ((T.secret, "mba"), ("tok-m5", "m5")):
        r = ask(c, secret)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert re.fullmatch(r"r5c_[\w-]{43}", r.json().pop("code")) and r.json() | {"code": 0} == {"code": 0, "expires_s": 120, "name": name}
    # nobody without a token of this hub, and no page of another site: that one cannot send the header
    assert ask(c).status_code == ask(c, "nope").status_code == 401
    monkeypatch.setattr("relic5.oauth.check", lambda t: "claude.ai")
    assert ask(c, "r5o_x").status_code == 401   # an OAuth token is good for /mcp only
    for bad in ({}, {"X-Relic5-Request": "0"}, {"X-Relic5-Request": "true"}):
        r = c.post("/api/signin", headers={"Authorization": f"Bearer {T.secret}"} | bad)
        assert r.status_code == 400 and "r5c_" not in r.text
    assert c.get("/api/signin", headers={"Authorization": f"Bearer {T.secret}"}).status_code == 405


def test_a_caller_without_a_token_of_its_own_gets_none(app, root, T):
    none = {"code": None, "expires_s": 0}
    c = browser(app)
    c.post("/login", data={"t": T.secret}, headers=O)
    assert c.get("/api/status").json()["you"] == "token:mba"
    assert ask(c).json() == ask(c, Authorization="Basic x").json() == none   # the cookie is the browser's, not to be handed on
    assert ask(c, "nope").status_code == 401   # and it does not vouch for a wrong token beside it
    dev, p = Authenticator(), browser(app)
    register(p, dev)
    assert login(p, dev).status_code == 200 and ask(p).json() == none
    assert ask(browser(app), p.cookies["relic5_t"]).json() == none   # nor when the passkey's session is sent as if it were a token
    r = ask(p, T.secret).json()   # but a token that is sent counts, and the code is for that one, whatever cookie is there too
    assert r["name"] == "mba" and enter(browser(app), r["code"]).cookies["relic5_t"] == T.secret
    assert ask(p, "").json() == none

    class Local(Doors):   # the test client is not 127.0.0.1: no bearer = the loopback door
        def door(self, server, client, host, bearer):
            return super().door(server, client, host, bearer) if bearer else "loopback"
    r = ask(browser(make_app(root, T, Local(T, enabled=False))))
    assert r.json() == none and r.headers["cache-control"] == "no-store"


def test_a_code_signs_a_browser_in_once(app, T):
    code, one, two = code_of(browser(app), T.secret), browser(app), browser(app)
    r = enter(one, code, "/#tab=search&q=coral%20budget")
    assert r.status_code == 303 and r.headers["location"] == "/#tab=search&q=coral%20budget"
    pasted = browser(app).post("/login", data={"t": T.secret, "next": "/"}, headers=O)
    assert r.headers["set-cookie"] == pasted.headers["set-cookie"]   # the same session as with the token itself
    assert one.get("/api/status").json()["you"] == "token:mba"
    r = enter(two, code, "/settings")
    assert r.status_code == 401 and USED in r.text and "set-cookie" not in r.headers and code not in r.text
    assert 'name="next" value="/settings"' in r.text and 'id="mac"' not in r.text   # not once more by the same way
    r = enter(one, code, "/settings")   # who is in already just goes there, also by an old link
    assert (r.status_code, r.headers["location"]) == (303, "/settings") and "set-cookie" not in r.headers
    assert two.get("/api/status").status_code == 401
    assert enter(two, code_of(two, T.secret), "//evil.example").headers["location"] == "/"   # the page only passes next on
    T.revoke("mba")
    assert one.get("/api/status").status_code == 401   # it ends with the token


def test_a_code_dies_after_two_minutes_with_its_token_and_with_its_hub(app, root, T, monkeypatch):
    c = browser(app)
    old, older = code_of(c, T.secret), code_of(c, T.secret)
    monkeypatch.setattr(signin, "time", SimpleNamespace(time=lambda: time.time() + 119))
    assert enter(browser(app), old).status_code == 303
    monkeypatch.setattr(signin, "time", SimpleNamespace(time=lambda: time.time() + 121))
    r = enter(browser(app), older)
    assert r.status_code == 401 and USED in r.text and "set-cookie" not in r.headers
    monkeypatch.undo()

    code = code_of(c, T.secret)
    other = make_app(root, T, Doors(T, enabled=False, names={HUB}))   # the hub after a restart: no code of the one before
    assert enter(browser(other), code).status_code == 401
    T.revoke("mba")
    r = enter(browser(app), code)
    assert r.status_code == 401 and "not one of this hub" in r.text and "set-cookie" not in r.headers


def test_a_bad_code_is_a_failed_sign_in_and_the_limit_comes_first(app, T, pk):   # noqa: F811
    good, c = code_of(browser(app), T.secret), browser(app)
    for _ in range(10):
        r = enter(c, "r5c_nope")
        assert r.status_code == 401 and USED in r.text
    r = enter(c, good)
    assert r.status_code == 429 and 'id="mac"' not in r.text and 'id="mac"' in enter(c, T.secret).text   # the app would make one more link
    pk._fails.clear()   # a minute later
    assert enter(c, good).status_code == 303   # it was not looked at, so it was not spent


def test_a_code_opens_nothing_by_itself(app, T, tmp_path, monkeypatch):
    from relic5 import oauth
    from test_oauth import CB, pkce
    monkeypatch.setattr(oauth, "PATH", str(tmp_path / "oauth.json"))
    c, code = browser(app), code_of(browser(app), T.secret)
    B = {"Authorization": f"Bearer {code}"}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert c.post("/mcp", json=ping, headers=B).status_code == 401
    for path in ("/", "/api/status", "/api/tokens", "/health"):
        assert c.get(path, headers=B).status_code == 401, path
        assert c.get(path, headers={"Cookie": f"relic5_t={code}"}).status_code == 401, path
    assert ask(c, code).status_code == 401
    q = {"response_type": "code", "client_id": oauth.register({"redirect_uris": [CB]})["client_id"], "redirect_uri": CB,
         "code_challenge": pkce()[1], "code_challenge_method": "S256"}
    assert c.post("/oauth/authorize", data=q | {"token": code}).status_code == 401
    r = c.get("/login", params={"t": code}, headers=HTML)   # also not in an address
    assert r.status_code == 401 and "set-cookie" not in r.headers
    assert enter(c, code).status_code == 303   # and none of this spent it


def test_a_browser_that_is_let_in_keeps_its_session(app, root, T):
    dev, c = Authenticator(), browser(app)
    register(c, dev)
    login(c, dev)
    code = code_of(browser(app), T.secret)
    r = enter(c, code, "/#tab=perf")
    assert r.status_code == 303 and r.headers["location"] == "/#tab=perf" and "set-cookie" not in r.headers
    assert c.get("/api/status").json()["you"] == "passkey:mac"
    assert enter(browser(app), code).status_code == 401   # spent all the same
    assert enter(c, T.secret).cookies["relic5_t"] == T.secret   # a token that somebody pastes is meant, and does replace it
    c = browser(app)
    c.cookies.set("relic5_t", "r5s_ended", domain=HUB)
    assert "relic5_t" in enter(c, code_of(browser(app), T.secret)).headers["set-cookie"]   # a dead session is no session

    class Local(Doors):   # a tokenless door may do more than a token (Settings, Access tokens): no cookie takes that away
        def door(self, server, client, host, bearer):
            return super().door(server, client, host, bearer) if bearer else "loopback"
    c = browser(make_app(root, T, Local(T, enabled=False)))
    r = enter(c, code_of(c, T.secret), "/#tab=perf")
    assert r.status_code == 303 and "set-cookie" not in r.headers and c.get("/api/status").json()["you"] == "loopback"


def test_a_page_of_another_site_cannot_post_a_code(app, T):
    c, code = browser(app), code_of(browser(app), T.secret)
    for origin in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://" + HUB + ":81"}, {}):
        r = enter(c, code, headers=origin)
        assert r.status_code == 403 and "set-cookie" not in r.headers, origin
    assert enter(c, code).status_code == 303   # it was not even looked at


def test_a_link_on_another_site_cannot_bring_a_token(app, T):
    """The old address with a token in it: from there it would put its owner's session over the one of whoever clicks. A bookmark still works."""
    for site, status in ((None, 303), ("none", 303), ("same-origin", 303), ("same-site", 403), ("cross-site", 403)):
        r = browser(app).get("/login", params={"t": T.secret}, headers=HTML | ({"Sec-Fetch-Site": site} if site else {}))
        assert (r.status_code, "set-cookie" in r.headers) == (status, status == 303), site
    assert browser(app).get("/login", headers=HTML | {"Sec-Fetch-Site": "cross-site"}).status_code == 401   # the page itself, for the link of `relic5 open`


def test_a_token_in_an_address_does_not_replace_a_session(app, T):
    """Such a link in a chat, a mail or behind ammi://open looks to a browser like a bookmark, and it sends its cookie along."""
    old, dev, c = {"t": T.secret}, Authenticator(), browser(app)
    register(c, dev)
    login(c, dev)
    r = c.get("/login", params=old, headers=HTML | {"Sec-Fetch-Site": "none"})
    assert r.status_code == 303 and "set-cookie" not in r.headers and c.get("/api/status").json()["you"] == "passkey:mac"
    c = browser(app)
    for _ in "ab":   # one's own bookmark: the second time it only starts the 90 days again
        assert "relic5_t" in c.get("/login", params=old, headers=HTML).headers["set-cookie"]


@pytest.mark.parametrize("path", ["/", "/#tab=search&q=coral%20budget", "/#/search?q=hub", "/r/2026-12/abc?at=3", "/r/relic5://2026-12/abc%233",
                                  "/#", "/#tab=search&q=%E0%B9%84%E0%B8%97%E0%B8%A2", "/" + "a" * 1999])
def test_next_may_carry_a_fragment(path):
    assert signin.safe_next(path) == path


@pytest.mark.parametrize("path", [
    None, "", "//evil", "/\\evil", "https://evil", "//evil#x", "/x\\y", "javascript:", "javascript:alert(1)", "#tab=search", "/a#b#c", "/#tab=<b>", "/<b>",
    "/#a b", '/#"', "/login", "/login?t=x", "/login#c=r5c_x", "/./login", "/x/../login", "/%2e%2e/login", "/%6cogin", "/%6cogin//..", "/passkey/login/options", "/x/../passkey/",
    "%0d%0a", "/%0d%0aSet-Cookie:x", "/#%0D%0A", "/a\r\nb", "/#a\nb", "/%00", "/%7f", "/" + "a" * 2000, "/#" + "a" * 1999])
def test_next_never_leaves_the_hub(path):
    assert signin.safe_next(path) == "/"


def test_the_public_host_shows_neither(root, T, monkeypatch):
    monkeypatch.setenv("RELIC5_PUBLIC_URL", "https://relic5.example.com")
    app = make_app(root, T, Doors(T, enabled=False))
    code, c = code_of(browser(app, "http://testserver"), T.secret), browser(app, "https://relic5.example.com")
    assert ask(c, T.secret).status_code == c.get("/login", headers=HTML).status_code == 404
    assert enter(c, code, headers={"Origin": "https://relic5.example.com"}).status_code == 404


def test_no_log_and_no_file_holds_the_code_or_the_token(app, root, T, capfd):
    from relic5 import perf, seen
    perf.RING.clear(); perf._PENDING.clear()
    c = browser(app)
    code, left = code_of(c, T.secret), code_of(c, T.secret)
    assert enter(c, code).status_code == 303 and enter(browser(app), code).status_code == 401 and c.get("/api/status").status_code == 200
    assert [r["path"] for r in perf.RING] == ["/api/signin", "/api/signin", "/api/status"] and perf.flush(root) == 3
    said = json.dumps(list(perf.RING)) + "".join(capfd.readouterr())
    files = [os.path.join(d, f) for top in (root, os.path.dirname(seen.PATH)) for d, _, fs in os.walk(top) for f in fs]
    assert any("logs/requests/" in f for f in files)
    said += "".join(open(f, "rb").read().decode("latin-1") for f in files)
    for secret in (code, left, hashlib.sha256(left.encode()).hexdigest(), T.secret):
        assert secret not in said


def test_at_most_64_codes_wait(monkeypatch):
    codes = signin.Codes()
    made = [codes.new(f"secret-{i}", "m5") for i in range(65)]
    assert len(set(made)) == 65 and codes.take(made[0]) is None   # the oldest went first
    assert [codes.take(c) for c in made[1:]] == [(f"secret-{i}", "m5") for i in range(1, 65)] and codes.take(made[1]) is None
    codes.new("old", "m5")
    monkeypatch.setattr(signin, "time", SimpleNamespace(time=lambda: time.time() + 121))
    codes.new("new", "m5")
    assert [c[1] for c in codes._codes.values()] == ["new"]   # a dead code takes its token along


def test_one_token_cannot_push_out_the_links_of_the_others():
    codes = signin.Codes()
    mine = codes.new("secret-m5", "m5")
    many = [codes.new("secret-mba", "mba") for _ in range(1000)]
    assert len(codes._codes) == 64 and codes.take(mine) == ("secret-m5", "m5")
    assert codes.take(many[-1]) and codes.take(many[-63]) and not codes.take(many[-64])


# ---- the page: its scripts run against a small stand-in for the browser, no real one ----

STANDIN = r"""
const a = JSON.parse(process.argv[2]), said = [], ready = [];
const el = (more) => ({ hidden: true, on: {}, addEventListener(k, f) { this.on[k] = f; }, ...more });
const els = { t: el({ type: "password", value: "", replaceWith(n) { els[n.id] = n; } }), pk: el(), pkwhy: el(), pkerr: el() }, button = el();
if (a.mac) els.mac = el({ querySelector: () => button });
const form = { elements: { next: { value: a.next } }, submit() { said.push(["posts", { [els.t.name]: els.t.value, next: form.elements.next.value }, els.t.type]); } };
const document = { documentElement: { className: "" }, body: { getAttribute: () => a.next }, forms: [form], getElementById: (id) => els[id] ?? null,
                   readyState: "loading", createElement: () => ({}), addEventListener: (k, f) => { if (k === "DOMContentLoaded") ready.push(f); } };
const location = { hash: a.hash, href: "" }, history = { replaceState: (s, t, u) => { said.push(["address", u]); location.hash = ""; } };
const navigator = { platform: a.platform, userAgent: a.agent, maxTouchPoints: a.touch }, window = { ...el(), isSecureContext: false };
for (const s of a.scripts) new Function("document", "location", "history", "navigator", "window", s)(document, location, history, navigator, window);
document.readyState = "complete"; ready.forEach((f) => f());
if (a.pasted) { location.hash = a.pasted; window.on.hashchange(); }
if (els.mac && !els.mac.hidden) button.on.click();
console.log(JSON.stringify({ said, busy: document.documentElement.className, went: location.href }));
"""
MAC = {"platform": "MacIntel", "agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", "touch": 0}


def run_page(html, tmp_path, hash="", **machine):
    """What the page's scripts do, in the order in which they are in it, when it is opened with this hash on this machine."""
    js = shutil.which("node") or shutil.which("bun")
    if not js:
        pytest.skip("no JavaScript runtime here")
    (tmp_path / "standin.js").write_text(STANDIN)
    a = MAC | machine | {"scripts": re.findall(r"<script nonce=\"[^\"]+\">(.*?)</script>", html, re.S), "hash": hash, "mac": 'id="mac"' in html,
                         "next": re.search(r'data-next="([^"]*)"', html)[1]}
    r = subprocess.run([js, str(tmp_path / "standin.js"), json.dumps(a)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_page_follows_a_link(app, T, tmp_path):
    c, path = browser(app), "/#tab=search&q=coral%20budget"
    code = code_of(c, T.secret)
    page = c.get("/login", headers=HTML)
    got = run_page(page.text, tmp_path, f"#c={code}&next={quote(path, safe='')}")
    # the address is clean before anything is sent, the page says what it does, and no password box holds the code
    assert got == {"said": [["address", "/login"], ["posts", {"t": code, "next": path}, "hidden"]], "busy": "busy", "went": "ammi://open?next=%2F"}
    assert '<p id="busy" role="status">Signing in...</p>' in page.text and ".busy main>:not(#busy){display:none}" in page.text
    r = c.post("/login", data=got["said"][1][1], headers=HTML | O)
    assert r.status_code == 303 and r.headers["location"] == path and c.get("/api/status").json()["you"] == "token:mba"
    # pasted into a sign-in page that is open already, where only the part after the # changes: the browser loads nothing
    assert run_page(page.text, tmp_path, pasted="#c=r5c_x&next=%2Fsettings") | {"went": ""} == \
        {"said": [["address", "/login"], ["posts", {"t": "r5c_x", "next": "/settings"}, "hidden"]], "busy": "busy", "went": ""}
    # a link without a place to go to; and a page that no link opened does nothing by itself
    assert run_page(page.text, tmp_path, "#c=r5c_x")["said"][1] == ["posts", {"t": "r5c_x", "next": "/"}, "hidden"]
    for other in ("", "#tab=search&q=x", "#next=%2F&c=r5c_x"):
        assert run_page(page.text, tmp_path, other) | {"went": ""} == {"said": [], "busy": "", "went": ""}


def test_a_token_in_a_link_is_not_followed(app, T, tmp_path):
    """A code leaves the session of whoever clicks as it is, but a pasted token replaces it. If the page took a link's token for a pasted
    one, anybody with a token of this hub could put his session over somebody else's."""
    page = browser(app).get("/login", headers=HTML).text
    for t in (T.secret, "tok-m5", "r5C_x", "%725c_x", ""):
        assert run_page(page, tmp_path, f"#c={t}&next=%2F")["said"] == [], t


def test_the_page_runs_only_scripts_with_its_nonce(app):
    r = browser(app).get("/login", headers=HTML)
    nonce = re.search(r"script-src 'nonce-([^']+)'", r.headers["content-security-policy"])[1]
    assert re.findall(r"<script([^>]*)>", r.text) == [f' nonce="{nonce}"'] * 2 and not re.search(r"<[^>]+\son\w+=", r.text)
    assert '<form method="post" action="/login">' in r.text and 'name="t" type="password"' in r.text   # and without them it is a form


def test_the_app_is_offered_on_a_mac(app, tmp_path):
    c = browser(app)
    page = c.get("/r/2026-12/abc", headers=HTML).text
    assert "Sign in with this Mac</button>" in page and "signs you in with this Mac's own token." in page and "docs/TRAY.md" in page
    assert run_page(page, tmp_path)["went"] == "ammi://open?next=%2Fr%2F2026-12%2Fabc"
    assert run_page(page, tmp_path, platform="")["went"]   # a browser that hides the platform still names it here
    for other in ({"touch": 5}, {"platform": "iPhone", "agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", "touch": 5},
                  {"platform": "Win32", "agent": "Mozilla/5.0 (Windows NT 10.0)"}, {"platform": "Linux x86_64", "agent": "Mozilla/5.0 (X11; Linux x86_64)"}):
        assert run_page(page, tmp_path, **other)["went"] == "", other   # an iPad says it is a Mac, and has a touch screen
    assert 'id="mac"' in enter(c, "nope").text and 'id="mac"' not in enter(c, "r5c_nope").text   # after a mistyped token, not after a dead link
