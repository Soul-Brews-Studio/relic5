//! The hub over HTTP: the same URL, token file and errors as the Python CLI's call().
use crate::{core, py};
use serde_json::{Value, json};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

// Which hub, and which token goes with it (#322): src/relic5/client.py keeps the same rules. No hub is built in (#466)
pub fn hub_url_file() -> String {
    expand(&std::env::var("RELIC5_HUB_URL_FILE").unwrap_or_else(|_| "~/.config/relic5/hub-url".into()))
}

/// The hub when RELIC5_URL is not set: the hub-url file's first line. "" when there is none
pub fn default_url() -> String {
    std::fs::read_to_string(hub_url_file())
        .ok()
        .and_then(|t| t.lines().next().map(|l| l.trim().to_string()))
        .unwrap_or_default()
}

/// What to do when no hub is set (client.py NoHub, word for word)
pub fn no_hub() -> String {
    let f = hub_url_file();
    let dir = f.rsplit_once('/').map_or("", |(d, _)| d);
    format!(
        "no hub is set: RELIC5_URL is empty and {f} names none\n  write its address there, one line, for example:  mkdir -p {dir} && echo http://hub.example:8795 > {f}"
    )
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

/// Does an ssh target name this machine: a host whose short name is the machine name or the hostname. In whichever account.
pub fn ssh_names(target: &str, machine: &str, hostname: &str) -> bool {
    let short = target.rsplit('@').next().unwrap_or("").split('.').next().unwrap_or("").to_lowercase();
    !short.is_empty() && (short == machine.to_lowercase() || short == hostname.split('.').next().unwrap_or("").to_lowercase())
}

/// Is an ssh target this very place: `local`, or this machine and this account (`me`)? A hub in an account of its own on this machine is
/// reached over ssh, as on any other one: its store is there, and what lies in ours is an old one, or nobody's (#500).
pub fn ssh_is_here(target: &str, machine: &str, hostname: &str, me: &str) -> bool {
    target == "local" || target.rsplit_once('@').is_none_or(|(user, _)| user == me) && ssh_names(target, machine, hostname)
}

/// This account's name, by its number: USER is what somebody wrote there (sudo, a cron line)
pub fn account() -> String {
    let mut buf = vec![0 as libc::c_char; 16384];
    let mut found = std::ptr::null_mut();
    // SAFETY: getpwuid_r writes into entry, buf and found, which are ours and outlive the name read from them
    unsafe {
        let mut entry: libc::passwd = std::mem::zeroed();
        if libc::getpwuid_r(libc::geteuid(), &mut entry, buf.as_mut_ptr(), buf.len(), &mut found) == 0 && !found.is_null() {
            return std::ffi::CStr::from_ptr(entry.pw_name).to_string_lossy().into_owned();
        }
    }
    std::env::var("USER").unwrap_or_default()   // a number without a name, as in a container
}

/// Do this machine's parts go into another place than this account's own store? `hub-ssh` says so
fn sent_away() -> bool {
    hub_ssh().is_some_and(|t| !ssh_is_here(&t, &this_machine(), &hostname(), &account()))
}

/// Is the store that a hub names another account's of this machine? No store at that place says nothing: a hub in a container names a
/// folder in there (`/data`), and here that may be anything, or not be there
pub fn of_another(store: &str) -> bool {
    use std::os::unix::fs::MetadataExt;
    // SAFETY: geteuid has no arguments and cannot fail
    let me = unsafe { libc::geteuid() };
    match std::fs::metadata(format!("{}/parts", expand(store))) {
        Ok(m) => me != 0 && m.uid() != me,
        Err(e) => e.kind() == std::io::ErrorKind::PermissionDenied,
    }
}

/// The hub this machine reads, or "" when none is set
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
    let home = default_url();
    bare.filter(|_| !home.is_empty() && want == origin(&home))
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
    NoHub,               // relic5: no hub is set: ...   exit 1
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
            Fail::NoHub => (format!("relic5: {}", no_hub()), 1),
            Fail::Unreachable(r) => (format!("relic5: hub unreachable ({}): {r}\n{}", url(), fix_hint()), 1),
            Fail::Other(m, c) => (m, c),
            Fail::Exit(c) => std::process::exit(c),
        };
        eprintln!("{msg}");
        std::process::exit(code)
    }
}

pub fn token_file() -> String {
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
/// (--hub, RELIC5_HUB=1, an explicit RELIC5_URL) or lives on another machine (hub_elsewhere, #386). The HUB_FIRST
/// routes ask the hub first.
fn local_first(path: &str) -> bool {
    !hub_forced() && std::env::var("RELIC5_URL").is_err() && !HUB_FIRST.contains(&path) && !hub_elsewhere() && has_store()
}

/// This machine's name for the hub: RELIC5_MACHINE, else ~/.config/relic5/machine, else the short hostname
pub fn this_machine() -> String {
    let file = expand(&std::env::var("RELIC5_MACHINE_FILE").unwrap_or_else(|_| "~/.config/relic5/machine".into()));
    std::env::var("RELIC5_MACHINE")
        .ok()
        .map(|m| m.trim().to_string())
        .filter(|m| !m.is_empty())
        .or_else(|| std::fs::read_to_string(file).ok().and_then(|t| t.lines().next().map(|l| l.trim().to_string())).filter(|m| !m.is_empty()))
        .unwrap_or_else(hostname)
        .to_lowercase()
}

fn hostname() -> String {
    let mut buf = [0u8; 256];
    // SAFETY: gethostname writes at most buf.len() bytes into buf
    let ok = unsafe { libc::gethostname(buf.as_mut_ptr().cast(), buf.len()) } == 0;
    let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
    let name = if ok { String::from_utf8_lossy(&buf[..end]).to_string() } else { String::new() };
    name.split('.').next().unwrap_or("").to_lowercase()
}

/// Does a hub-url line name a hub on another machine than this one (local.py hub_elsewhere): not loopback, not this
/// machine's name, not the hostname
pub fn names_another(line: &str, machine: &str, hostname: &str) -> bool {
    let o = origin(line);
    let host = o.split_once("://").map(|(_, h)| h).unwrap_or("");
    let host = host.rsplit_once(':').map(|(h, _)| h).unwrap_or(host).trim_matches(['[', ']']);
    if host.is_empty() || host == "localhost" || host == "::1" || host.starts_with("127.") {
        return false;
    }
    let short = host.split('.').next().unwrap_or("");
    short != machine.to_lowercase() && short != hostname.split('.').next().unwrap_or("").to_lowercase()
}

/// Is the hub that this machine asks (RELIC5_URL or the hub-url file) this machine itself?
pub fn is_here() -> bool {
    !names_another(&url(), &this_machine(), &hostname())
}

/// Does this machine's import go to a store of its own, while the hub it asks is another machine? Then that hub has to fetch it (#473)
pub fn own_store() -> bool {
    !is_here() && hub_ssh().is_some() && !sent_away()
}

/// #386: the hub-url file names a hub on another machine (and RELIC5_URL does not overrule it). Then a store on this
/// machine is a copy at best (m5 kept the old hub's store after the hub moved), so reads ask the hub. So they do when the
/// hub is on this machine and hub-ssh names another account, or another place: a web address says nothing of that (#500).
pub fn hub_elsewhere() -> bool {
    if std::env::var("RELIC5_URL").is_ok_and(|u| !u.is_empty()) {
        return false;
    }
    let Some(line) = std::fs::read_to_string(hub_url_file()).ok().and_then(|t| t.lines().next().map(|l| l.trim().to_string())) else {
        return false;
    };
    !line.is_empty() && (names_another(&line, &this_machine(), &hostname()) || sent_away())
}

/// None when the hub's port accepts a connection within RELIC5_HUB_CONNECT_S (3 s), else why not
fn hub_connects(u: &str) -> Option<String> {
    use std::net::ToSocketAddrs;
    let secs = std::env::var("RELIC5_HUB_CONNECT_S").ok().and_then(|v| v.parse::<f64>().ok()).filter(|v| *v > 0.0).unwrap_or(3.0);
    let o = origin(u);
    let auth = o.split_once("://").map(|(_, h)| h).unwrap_or("").to_string();
    let addrs = match auth.to_socket_addrs() {
        Ok(a) => a.collect::<Vec<_>>(),
        Err(e) => return Some(e.to_string()),
    };
    let mut why = "no address".to_string();
    for a in addrs {
        match std::net::TcpStream::connect_timeout(&a, Duration::from_secs_f64(secs)) {
            Ok(_) => return None,
            Err(e) => why = e.to_string(),
        }
    }
    Some(why)
}

/// The newest text row the store's month manifests record (local.py newest): a few small JSON files, no query
pub fn newest() -> Option<String> {
    let mut best: Option<String> = None;
    for e in std::fs::read_dir(std::path::Path::new(&root()).join("index")).ok()?.flatten() {
        let Some(man) = std::fs::read_to_string(e.path().join("manifest.json")).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()) else {
            continue;
        };
        let Some(ms) = man.pointer("/streams/text/machines").and_then(Value::as_object) else { continue };
        for v in ms.values() {
            if let Some(ts) = v.get("newest_ts").and_then(Value::as_str) {
                if best.as_deref().is_none_or(|b| ts > b) {
                    best = Some(ts.to_string());
                }
            }
        }
    }
    best
}

/// Seconds since 1970 of `YYYY-MM-DDTHH:MM:SS...Z` (the stores' ts are UTC)
fn epoch(ts: &str) -> Option<i64> {
    let n = |a: usize, b: usize| ts.get(a..b)?.parse::<i64>().ok();
    let (y, m, d, h, mi, s) = (n(0, 4)?, n(5, 7)?, n(8, 10)?, n(11, 13)?, n(14, 16)?, n(17, 19)?);
    let y2 = if m <= 2 { y - 1 } else { y };
    let era = y2.div_euclid(400);
    let yoe = y2 - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let days = era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468;
    Some(days * 86400 + h * 3600 + mi * 60 + s)
}

pub fn age(ts: &str, now: i64) -> String {
    let Some(t) = epoch(ts) else { return "of unknown age".into() };
    let s = (now - t).max(0);
    let n = if s >= 86400 { format!("{} d", s / 86400) } else if s >= 3600 { format!("{} h", s / 3600) } else { format!("{} min", s / 60) };
    n + " old"
}

/// #386: the stderr line of every read the store answered (local.py notice: the same text)
fn notice(why: &str, refused: u16) -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    // the system's own words differ between the two CLIs: the line stops at the URL
    let why = match why.split_once("): ") {
        Some((head, _)) if why.starts_with("hub unreachable (") => format!("{head})"),
        _ => why.to_string(),
    };
    let row = newest().map(|ts| format!("{ts} ({})", age(&ts, now))).unwrap_or_else(|| "unknown".into());
    let mut out = format!("relic5: answered from this machine's store {}, newest row {row}: {why}", root());
    if refused != 0 {
        out += &format!(
            "\n  the hub refused this machine ({refused}). To have the hub answer, give this machine a token: a line `{} <token>` in {}",
            origin(&url()),
            token_file()
        );
    }
    out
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

/// Where the address in use comes from, when `hub-url` names another one: this session began before the hub moved
fn outdated() -> Option<String> {
    let used = std::env::var("RELIC5_URL").ok().filter(|u| !u.is_empty())?;
    let now = default_url();
    (!now.is_empty() && origin(&now) != origin(&used)).then_some(now)
}

/// The commands that fix "no hub" (fleet rule: every error prints the fixing command). A hub that runs on another machine, or in
/// another account, is not started here: that would be a second one, and the two would answer different things (#519).
pub fn fix_hint() -> String {
    let r = root();
    if names_another(&url(), &this_machine(), &hostname()) || sent_away() {
        let from = match outdated() {
            Some(now) => format!("RELIC5_URL, and {} names another hub now:\n    {now}   (start this session again, or unset RELIC5_URL)", hub_url_file()),
            None if std::env::var("RELIC5_URL").is_ok_and(|u| !u.is_empty()) => "RELIC5_URL".into(),
            None => hub_url_file(),
        };
        return format!(
            "  the hub does not run here: is its machine on, and in the tailnet? Do not start another one\n  \
             the address comes from {from}\n  \
             or read a store directly:  export RELIC5_LOCAL=1   (with --root DIR or RELIC5_ROOT if it is not {r})"
        );
    }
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
    local_after(path, params, why, 0)
}

/// local(), after the hub answered `refused` (401/403; 0: it was not asked or did not answer)
fn local_after(path: &str, params: &[(String, String)], why: String, refused: u16) -> Result<Value, Fail> {
    eprintln!("{}", notice(&why, refused));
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
            // no core, or one too old: the hub, when there is one
            Err(Fail::Other(m, _)) if !url().is_empty() => eprintln!("{m}\n  asking the hub instead"),
            r => return r,
        }
    }
    // #466: nobody to ask, so a store here answers, also for status, context and --hub
    if url().is_empty() {
        return if has_store() { local(path, params, "no hub is set".into()) } else { Err(Fail::NoHub) };
    }
    // asked by default (no --hub, no RELIC5_URL), so a store here may answer when the hub does not
    let by_default = !hub_forced() && std::env::var("RELIC5_URL").is_err();
    let elsewhere = by_default && hub_elsewhere() && has_store();
    if elsewhere && !HUB_FIRST.contains(&path) {   // #386: do not wait a minute for a hub that is switched off
        if let Some(no) = hub_connects(&url()) {
            return local(path, params, format!("hub unreachable ({}): {no}", url()));
        }
    }
    // only this hub's own token (#324); none: the hub's tokenless doors decide (#323)
    match get(path, params, token_for(&url()), timeout_s) {
        Err(Fail::Unreachable(r)) if has_store() => local(path, params, format!("hub unreachable ({}): {r}", url())),
        // #326: something that is not relic5 answered (a proxy, the moved hub's stub) ...
        Err(Fail::Http(c, b)) if has_store() && !hub_json(&b) => local(path, params, format!("hub answered {c} (not relic5): read the local store")),
        // ... or status / context, asked first by default, was refused: the store answers it as well
        // (#386: so is any read sent to a hub on another machine; each request decides for itself)
        Err(Fail::Http(c, _)) if has_store() && (c == 401 || c == 403) && by_default && (HUB_FIRST.contains(&path) || elsewhere) => {
            local_after(path, params, format!("hub answered {c}: read the local store"), c)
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
    if url().is_empty() {
        return None;
    }
    get(path, &[], token_for(&url()), timeout_s).ok()
}

/// GET what only the hub itself knows: a store here never answers for it
pub fn ask(path: &str, timeout_s: u64) -> Result<Value, Fail> {
    get(path, &[], token_for(&url()), timeout_s)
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_hub_url_names_another_machine_or_this_one() {
        for (line, want) in [
            ("http://m6.example.ts.net:8795", true),
            ("https://M6.example.ts.net:8796/", true),
            ("m6:8795", true),
            ("http://127.0.0.1:8795", false),
            ("http://localhost:8795", false),
            ("http://[::1]:8795", false),
            ("http://m5.example.ts.net:8795", false),
            ("http://M5:8795", false),
            ("http://box.lan:8795", false),
            ("", false),
        ] {
            assert_eq!(names_another(line, "m5", "Box.local"), want, "{line}");
        }
    }

    #[test]
    fn age_of_a_row() {
        assert_eq!(epoch("1970-01-02T00:00:01.000Z"), Some(86401));
        assert_eq!(epoch("2026-12-18T00:00:00Z"), Some(1797552000));
        assert_eq!(age("2026-12-18T00:00:00Z", 1797552000 + 4 * 86400 + 5), "4 d old");
        assert_eq!(age("2026-12-18T00:00:00Z", 1797552000 + 7300), "2 h old");
        assert_eq!(age("2026-12-18T00:00:00Z", 1797552000 + 61), "1 min old");
        assert_eq!(age("soon", 0), "of unknown age");
    }
}
