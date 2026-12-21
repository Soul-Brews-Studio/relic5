//! The hub over HTTP: the same URL, token file and errors as the Python CLI's call().
use crate::{core, py};
use serde_json::{Value, json};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

// The hub moved from white to m5 on 2026-11-13 (#322); src/relic5/client.py keeps the same rules
pub const DEFAULT_URL: &str = "http://m5.follow-rankine.ts.net:8795";

pub fn hub_url_file() -> String {
    expand(&std::env::var("RELIC5_HUB_URL_FILE").unwrap_or_else(|_| "~/.config/relic5/hub-url".into()))
}

/// The hub when RELIC5_URL is not set: the hub-url file's first line, else DEFAULT_URL
pub fn default_url() -> String {
    std::fs::read_to_string(hub_url_file())
        .ok()
        .and_then(|t| t.lines().next().map(|l| l.trim().to_string()))
        .filter(|l| !l.is_empty())
        .unwrap_or_else(|| DEFAULT_URL.to_string())
}

/// The hub's ssh target: RELIC5_HUB_SSH, else the first line of ~/.config/relic5/hub-ssh (RELIC5_HUB_SSH_FILE).
/// `user@host`, or `local` on the hub itself. No built-in hub (bin/relic5-push and src/relic5/hubssh.py: same rules).
pub fn hub_ssh_file() -> String {
    expand(&std::env::var("RELIC5_HUB_SSH_FILE").unwrap_or_else(|_| "~/.config/relic5/hub-ssh".into()))
}

pub fn hub_ssh() -> Option<String> {
    std::env::var("RELIC5_HUB_SSH").ok().map(|v| v.trim().to_string()).filter(|v| !v.is_empty()).or_else(|| {
        std::fs::read_to_string(hub_ssh_file()).ok().and_then(|t| t.lines().next().map(|l| l.trim().to_string())).filter(|l| !l.is_empty())
    })
}

/// Does an ssh target name this machine: `local`, or a host whose short name is the machine name or the hostname.
pub fn ssh_is_here(target: &str, machine: &str, hostname: &str) -> bool {
    if target == "local" {
        return true;
    }
    let short = target.rsplit('@').next().unwrap_or("").split('.').next().unwrap_or("").to_lowercase();
    !short.is_empty() && (short == machine.to_lowercase() || short == hostname.split('.').next().unwrap_or("").to_lowercase())
}

pub fn url() -> String {
    std::env::var("RELIC5_URL").ok().filter(|u| !u.is_empty()).unwrap_or_else(default_url)
}

/// scheme://host:port, lower case, with the scheme's port filled in: what a token is bound to (#324)
pub fn origin(u: &str) -> String {
    let u = u.trim();
    let (scheme, rest) = u.split_once("://").unwrap_or(("http", u));
    let scheme = scheme.to_lowercase();
    let auth = rest.split(['/', '?', '#']).next().unwrap_or("");
    let auth = auth.rsplit_once('@').map(|(_, h)| h).unwrap_or(auth);
    let (host, port) = match auth.rsplit_once(':') {
        Some((h, p)) if !p.is_empty() && p.chars().all(|c| c.is_ascii_digit()) => (h.to_string(), p.parse::<u32>().unwrap_or(0)),
        _ => (auth.to_string(), if scheme == "https" { 443 } else { 80 }),
    };
    format!("{scheme}://{}:{port}", host.to_lowercase())
}

/// The token for the hub at u, or None (then nothing is sent): `<origin> <token>` lines, or one bare token that
/// belongs to the default hub only (#323, #324)
pub fn token_for(u: &str) -> Option<String> {
    let text = std::fs::read_to_string(token_file()).ok()?;
    let want = origin(u);
    let mut bare: Option<String> = None;
    for line in text.lines() {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.is_empty() || parts[0].starts_with('#') {
            continue;
        }
        if parts.len() == 1 {
            bare = bare.or_else(|| Some(parts[0].to_string()));
        } else if origin(parts[0]) == want {
            return Some(parts[1].to_string());
        }
    }
    bare.filter(|_| want == origin(&default_url()))
}

/// Whether an error body is relic5's own (a JSON object with error/detail), not a proxy's or a stub's (#326)
pub fn hub_json(body: &str) -> bool {
    serde_json::from_str::<Value>(body).ok().and_then(|v| v.as_object().map(|o| o.contains_key("error") || o.contains_key("detail"))).unwrap_or(false)
}

/// The lines that fix an HTTP error from the hub (client.py's error_hint, word for word)
pub fn error_hint(code: u16, body: &str, u: &str) -> String {
    let o = origin(u);
    if let Some(i) = body.find("switched to ") {
        let name: String = body[i + 12..].chars().take_while(|c| c.is_ascii_alphanumeric() || *c == '-').collect();
        if !name.is_empty() {
            let host = origin(u).split("://").nth(1).unwrap_or("").rsplit_once(':').map(|(h, _)| h.to_string()).unwrap_or_default();
            // white.follow-rankine.ts.net -> m5.follow-rankine.ts.net; an address (127.0.0.1) keeps no part of itself
            let new = match host.find('.') {
                Some(d) if !host[..d].chars().all(|c| c.is_ascii_digit()) => format!("{name}{}", &host[d..]),
                _ => name,
            };
            let explicit_port = u.split("://").nth(1).unwrap_or(u).split(['/', '?', '#']).next().unwrap_or("")
                .rsplit_once(':').and_then(|(_, p)| p.parse::<u32>().ok()).unwrap_or(8795);
            return format!("  the hub moved: export RELIC5_URL=http://{new}:{explicit_port}   (or put that URL in {})", hub_url_file());
        }
    }
    if !hub_json(body) {
        return format!("  that answer is not relic5's: check RELIC5_URL (now {u}), or read this machine's store with --local");
    }
    if code == 401 {
        return format!(
            "  the hub at {o} wants a token: put the line `{o} <token>` in {} (0600;\n  `relic5 token add <name>` on the hub prints one)",
            token_file()
        );
    }
    String::new()
}

pub fn expand(p: &str) -> String {
    match p.strip_prefix("~/") {
        Some(rest) => format!("{}/{rest}", std::env::var("HOME").unwrap_or_default()),
        None => p.to_string(),
    }
}

/// What can go wrong, with the exit code the Python CLI uses (0 ok · 1 error · 2 usage · 75 locked · 130 cancelled)
pub enum Fail {
    Http(u16, String),  // relic5: <code> <body[:300]>   exit 2 for 400/404, else 1
    Unreachable(String), // relic5: hub unreachable (<url>): <reason>   exit 1
    Other(String, i32),
    Exit(i32),           // the core already printed its error (embedded mode): exit with its code
}

impl Fail {
    pub fn exit(self) -> ! {
        let (msg, code) = match self {
            Fail::Http(c, body) => {
                let hint = error_hint(c, &body, &url());
                let msg = format!("relic5: {c} {}", py::head(&body, 300));
                (if hint.is_empty() { msg } else { format!("{msg}\n{hint}") }, if c == 400 || c == 404 { 2 } else { 1 })
            }
            Fail::Unreachable(r) => (format!("relic5: hub unreachable ({}): {r}\n{}", url(), fix_hint()), 1),
            Fail::Other(m, c) => (m, c),
            Fail::Exit(c) => std::process::exit(c),
        };
        eprintln!("{msg}");
        std::process::exit(code)
    }
}

fn token_file() -> String {
    expand(&std::env::var("RELIC5_TOKEN_FILE").unwrap_or_else(|_| "~/.config/relic5/token".into()))
}


// ---- embedded mode (#311): no hub needed for this machine's own reads; the same rules as src/relic5/local.py ----

static MODE: Mutex<Option<Value>> = Mutex::new(None);

/// How the last call() was answered, for `relic5 status`: {"used": "hub" | "local", "why": .., "url" | "root": ..}
pub fn mode() -> Value {
    MODE.lock().ok().and_then(|m| m.clone()).unwrap_or_else(|| json!({}))
}

fn set_mode(v: Value) {
    if let Ok(mut m) = MODE.lock() {
        *m = Some(v);
    }
}

pub fn local_forced() -> bool {
    matches!(std::env::var("RELIC5_LOCAL").unwrap_or_default().trim().to_lowercase().as_str(), "1" | "true" | "yes" | "on")
}

pub fn hub_forced() -> bool {
    matches!(std::env::var("RELIC5_HUB").unwrap_or_default().trim().to_lowercase().as_str(), "1" | "true" | "yes" | "on")
}

const DEFAULT_WHY: &str = "the default: a store is here, no hub needed (--hub or RELIC5_HUB=1 asks the hub)";

/// The default (#311, local.py's local_first): this machine's store when one is here, unless the hub was asked for
/// (--hub, RELIC5_HUB=1, an explicit RELIC5_URL). The HUB_FIRST routes ask the hub first.
fn local_first(path: &str) -> bool {
    !hub_forced() && std::env::var("RELIC5_URL").is_err() && !HUB_FIRST.contains(&path) && has_store()
}

/// Routes that ask the hub first even with a store here (local.py HUB_FIRST): status, and context (#352: every
/// machine's latest sessions, not this machine's copy). The store still answers them when the hub is down or refuses.
const HUB_FIRST: [&str; 2] = ["/api/status", "/api/context"];

/// --root (set as RELIC5_ROOT by main), else RELIC5_ROOT, else storage.json's root (the hub's own choice), else ~/relic5
pub fn root() -> String {
    if let Ok(r) = std::env::var("RELIC5_ROOT") {
        if !r.is_empty() {
            return expand(&r);
        }
    }
    let cfg = expand(&std::env::var("RELIC5_STORAGE").unwrap_or_else(|_| "~/.config/relic5/storage.json".into()));
    let from_cfg = std::fs::read_to_string(cfg)
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(&t).ok())
        .and_then(|v| v.get("root").and_then(Value::as_str).map(str::to_string))
        .filter(|r| !r.is_empty());
    expand(&from_cfg.unwrap_or_else(|| "~/relic5".into()))
}

/// A store a reader can answer from: the published search index, or at least the parts (an S3 root is the core's to judge)
pub fn has_store() -> bool {
    let r = root();
    if r.starts_with("s3://") {
        return true;
    }
    let p = std::path::Path::new(&r);
    p.join("index/_search/current.json").is_file() || p.join("parts").is_dir()
}

/// The commands that fix "no hub" (fleet rule: every error prints the fixing command)
pub fn fix_hint() -> String {
    let r = root();
    format!(
        "  start the hub here:        relic5 serve --root {r}\n  \
         or read a store directly:  export RELIC5_LOCAL=1   (with --root DIR or RELIC5_ROOT if it is not {r})\n  \
         or use another hub:        export RELIC5_URL=http://<host>:8795   (now {})",
        url()
    )
}

/// The engine a no-hub `search` uses: RELIC5_LOCAL_ENGINE, else `relic5 engine`'s file, else the build's own
/// (rs on a native build, py otherwise). A py-only build answers py whatever is asked. (engine, why)
pub fn engine_file() -> String {
    expand(&std::env::var("RELIC5_ENGINE_FILE").unwrap_or_else(|_| "~/.config/relic5/engine".into()))
}

pub fn engine() -> (&'static str, String) {
    let built = if cfg!(feature = "native") { "rs" } else { "py" };
    let (want, why) = match std::env::var("RELIC5_LOCAL_ENGINE") {
        Ok(e) => (if e.trim() == "py" { "py" } else { "rs" }, "RELIC5_LOCAL_ENGINE".to_string()),
        Err(_) => match std::fs::read_to_string(engine_file()).map(|t| t.trim().to_string()) {
            Ok(t) if t == "py" || t == "rs" => (if t == "py" { "py" } else { "rs" }, engine_file()),
            _ => (built, "this build's default".to_string()),
        },
    };
    if want == "rs" && built == "py" {
        return ("py", format!("{why} asks for rs, but this build has only py (just cli --engine rs)"));
    }
    (want, why)
}

/// The route answered by the Python core from this machine's store (relic5-core local-call): the same JSON, and on an
/// error the same message and exit code as the hub's, printed by the core itself
fn local(path: &str, params: &[(String, String)], why: String) -> Result<Value, Fail> {
    // --engine rs build: search answered in Rust when it can (native.rs); engine py (RELIC5_LOCAL_ENGINE=py, or
    // `relic5 engine py`) always asks the core
    #[cfg(feature = "native")]
    if path == "/api/search" && engine().0 == "rs" {
        if let Some(v) = crate::native::search(&root(), params) {
            set_mode(json!({"used": "local", "why": why, "root": root(), "engine": "rs"}));
            return Ok(v);
        }
    }
    let Some(core) = core::find() else {
        return Err(Fail::Other(
            "relic5: embedded mode runs in the Python core, and relic5-core is not installed here\n  \
             (uv tool install <relic5 checkout>, or set RELIC5_CORE)"
                .into(),
            1,
        ));
    };
    let pairs = Value::Array(params.iter().map(|(k, v)| json!([k, v])).collect());
    let out = Command::new(&core)
        .args(["local-call", path, &pairs.to_string()])
        .env("RELIC5_ROOT", root())
        .stdin(Stdio::null())
        .stderr(Stdio::piped())
        .output()
        .map_err(|e| Fail::Other(format!("relic5: cannot run {}: {e}", core.display()), 1))?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        if err.contains("unknown command 'local-call'") {   // a core from before #311
            return Err(Fail::Other(format!(
                "relic5: embedded mode needs a newer relic5-core than {} (it has no local-call)\n  \
                 upgrade it: just cli (in a relic5 checkout), or set RELIC5_CORE to a newer one",
                core.display()), 1));
        }
        eprint!("{err}");
        return Err(Fail::Exit(out.status.code().unwrap_or(1)));
    }
    set_mode(json!({"used": "local", "why": why, "root": root()}));
    serde_json::from_slice(&out.stdout).map_err(|e| Fail::Other(format!("relic5: the core sent no JSON ({e})"), 1))
}

/// GET <url><path>?<params> with the bearer token; the JSON body. Embedded instead when RELIC5_LOCAL=1, or when no hub
/// can be reached (no token, refused, no route) and a store is here
pub fn call(path: &str, params: &[(String, String)]) -> Result<Value, Fail> {
    call_within(path, params, 60)
}

/// call() with the hub's answer awaited at most timeout_s seconds (`relic5 context` at a session's start: a few)
pub fn call_within(path: &str, params: &[(String, String)], timeout_s: u64) -> Result<Value, Fail> {
    if local_forced() {
        if !has_store() {   // #318: a wrong --root is an error, not 0 hits
            let r = root();
            return Err(Fail::Other(format!(
                "relic5: no store at {r} (no index/_search/current.json, no parts/): check --root / RELIC5_ROOT, or relic5 index --root {r}"), 1));
        }
        return local(path, params, "RELIC5_LOCAL=1".into());
    }
    if local_first(path) {
        match local(path, params, DEFAULT_WHY.into()) {
            Err(Fail::Other(m, _)) => eprintln!("{m}\n  asking the hub instead"),   // no core, or one too old: the hub
            r => return r,
        }
    }
    // only this hub's own token (#324); none: the hub's tokenless doors decide (#323)
    match get(path, params, token_for(&url()), timeout_s) {
        Err(Fail::Unreachable(r)) if has_store() => local(path, params, format!("hub unreachable ({}): {r}", url())),
        // #326: something that is not relic5 answered (a proxy, the moved hub's stub) ...
        Err(Fail::Http(c, b)) if has_store() && !hub_json(&b) => local(path, params, format!("hub answered {c} (not relic5): read the local store")),
        // ... or status / context, asked first by default, was refused: the store answers it as well
        Err(Fail::Http(c, _))
            if has_store() && (c == 401 || c == 403) && HUB_FIRST.contains(&path) && !hub_forced() && std::env::var("RELIC5_URL").is_err() =>
        {
            local(path, params, format!("hub answered {c}: read the local store"))
        }
        Ok(v) => {
            let why = if hub_forced() {
                "RELIC5_HUB=1"
            } else if std::env::var("RELIC5_URL").is_ok() {
                "RELIC5_URL"
            } else {
                "the default hub answered"
            };
            let mut m = json!({"used": "hub", "why": why, "url": url()});
            if path == "/api/status" && local_first("/api/search") {
                m["reads"] = json!("local");   // status asked the hub; the other reads answer from the store
            }
            set_mode(m);
            Ok(v)
        }
        other => other,
    }
}

/// The same without a token (the tailnet door needs none), shorter timeout: for the import's checks
pub fn peek(path: &str, timeout_s: u64) -> Option<Value> {
    get(path, &[], token_for(&url()), timeout_s).ok()
}

fn get(path: &str, params: &[(String, String)], tok: Option<String>, timeout_s: u64) -> Result<Value, Fail> {
    let mut u = url().trim_end_matches('/').to_string() + path;
    if !params.is_empty() {
        u = u + "?" + &py::urlencode(params);
    }
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .http_status_as_error(false)
        .timeout_global(Some(Duration::from_secs(timeout_s)))
        .build()
        .into();
    let mut req = agent.get(&u);
    if let Some(t) = tok {
        req = req.header("Authorization", &format!("Bearer {t}"));
    }
    let mut resp = req.call().map_err(|e| Fail::Unreachable(e.to_string()))?;
    let code = resp.status().as_u16();
    let body = resp
        .body_mut()
        .with_config()
        .limit(u64::MAX)
        .read_to_string()
        .map_err(|e| Fail::Other(format!("relic5: hub unreachable ({}): {e}", url()), 1))?;   // reached it: never re-run locally
    if code >= 400 {
        return Err(Fail::Http(code, body));
    }
    serde_json::from_str(&body).map_err(|e| Fail::Other(format!("relic5: the hub sent no JSON ({e})"), 1))
}
