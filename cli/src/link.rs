//! `relic5 link`, `links` and `sync`: somebody on the hub says "sync", and a machine imports as if by hand (#473, docs/SYNC.md).
//!
//! link    keeps one request open at the hub; nothing listens here. When it comes back with a call, this binary runs its own `import` and
//!         says how that goes. "import" is the only word it takes: nothing that a hub sends is run, opened or handed on.
//! links   the machines that are registered at the hub
//! sync    calls them, and follows until they are done
use crate::hub::{self, Fail};
use crate::{import, py};
use serde_json::{Value, json};
use std::fs::{DirBuilder, File, OpenOptions, TryLockError};
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, FileExt, OpenOptionsExt};
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const STAGES: [&str; 5] = ["extract", "push", "index", "embed", "sync"];   // of an import, after its scan (import.rs stage)
const AWAY: [u64; 5] = [2, 5, 10, 30, 60];   // seconds until a hub that does not answer is asked again
const FETCH_FROM: &str = "~/.config/relic5/fetch-from";
const LINK_USAGE: &str = "usage: relic5 link [--json] [--stdin-alive]   stay in touch with the hub, and import when it calls (docs/SYNC.md)";
const SYNC_USAGE: &str = "usage: relic5 sync <machine>... | --all  [--no-wait] [--json]   have machines import now (docs/SYNC.md)";

fn clock() -> Duration {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default()
}

fn took(t: Instant) -> String {
    let s = t.elapsed().as_secs_f64().round() as u64;
    if s < 120 { format!("{s} s") } else { format!("{} min {} s", s / 60, s % 60) }
}

/// One line without control characters: what somebody else says must not draw on this terminal
fn tidy(s: &str, most: usize) -> String {
    py::head(&py::squash(&s.replace(|c: char| c.is_control(), " ")), most)
}

/// A machine's name, by the rule of relic5-push: never an option of the command that it is given to
fn is_name(s: &str) -> bool {
    !s.is_empty() && s.len() <= 40 && !s.starts_with('-') && s.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

// ---- the hub ----

/// Its address. There may be none: a relic5 without a built-in hub (#466) says "" then
fn address() -> Result<String, Fail> {
    Some(hub::url()).filter(|u| !u.is_empty()).ok_or(Fail::NoHub)
}

fn hub_name() -> String {
    address().map(|u| hub::origin(&u)).unwrap_or_default()
}

/// An older hub has none of these routes: that in one line, and no puzzle
fn old(e: Fail) -> Fail {
    match e {
        Fail::Http(404, _) => Fail::Other(format!("relic5: this hub does not know `link` yet ({} is older than this command)", hub_name()), 1),
        e => e,
    }
}

/// The registered machines (GET /api/links)
fn registered() -> Result<Value, Fail> {
    address()?;
    hub::ask("/api/links", 20).map_err(old)
}

/// POST. No redirect is followed: a machine takes a call from the hub that its own config names, and from no other.
pub fn post(path: &str, body: &Value, timeout_s: u64) -> Result<Value, Fail> {
    let u = address()?;
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .http_status_as_error(false)
        .max_redirects(0)
        .timeout_connect(Some(Duration::from_secs(10)))
        .timeout_global(Some(Duration::from_secs(timeout_s)))
        .build()
        .into();
    let req = agent.post(u.trim_end_matches('/').to_string() + path).header("Content-Type", "application/json").header("X-Relic5-Request", "1");
    let req = match hub::token_for(&u) {
        Some(t) => req.header("Authorization", &format!("Bearer {t}")),
        None => req.header("Origin", &page(&u)),   // through a tokenless door the hub asks whose page this comes from
    };
    let mut resp = req.send(body.to_string()).map_err(|e| Fail::Unreachable(e.to_string()))?;
    let said = resp.body_mut().read_to_string().map_err(|e| Fail::Unreachable(e.to_string()))?;
    match resp.status().as_u16() {
        200..=299 => serde_json::from_str(&said).map_err(|e| Fail::Other(format!("relic5: the hub sent no JSON ({e})"), 1)),
        code => Err(Fail::Http(code, said)),   // also a redirect
    }
}

/// The origin as a browser on the hub's own page says it: without the scheme's port
fn page(u: &str) -> String {
    let o = hub::origin(u);
    let port = if o.starts_with("https:") { ":443" } else { ":80" };
    o.strip_suffix(port).map(str::to_string).unwrap_or(o)
}

// ---- an import (or a fetch) with its output in a file ----

/// A file in ~/.local/state/relic5, a folder of this account alone
pub fn state(name: &str) -> std::io::Result<String> {
    let dir = hub::expand("~/.local/state/relic5");
    DirBuilder::new().recursive(true).mode(0o700).create(&dir)?;
    Ok(format!("{dir}/{name}"))
}

/// Begin a command. What it prints goes straight into a log of its own, the last run only, so it can outlive this process.
fn begin(mut c: Command, log: &str) -> std::io::Result<(Child, File)> {
    let path = state(log)?;
    let _ = std::fs::remove_file(&path);
    let out = OpenOptions::new().read(true).append(true).create_new(true).mode(0o600).open(&path)?;
    Ok((c.stdin(Stdio::null()).stdout(out.try_clone()?).stderr(out.try_clone()?).spawn()?, out))
}

/// Why a command failed, in one line: its own words, or ours when it left none
#[derive(Debug, PartialEq)]
enum Why {
    Its(String),
    Ours(String),
}

/// Run it to its end; `look` gets the end of what it said three times a second. -> (exit code, why it failed)
fn run(c: Command, log: &str, mut look: impl FnMut(&[String])) -> (i32, Why) {
    let (mut child, out) = match begin(c, log) {
        Ok(x) => x,
        Err(e) => return (127, Why::Ours(format!("it could not be started: {e}"))),
    };
    let mut bad = None;   // the first stage that failed; the end of a long log does not show it any more
    loop {
        let ended = child.try_wait();
        let said = tail(&out);
        bad = bad.or_else(|| said.iter().find(|l| stage(l).is_some_and(|(_, mark)| mark == '✗')).cloned());
        match ended {
            Ok(None) => look(&said),
            Ok(Some(st)) => {
                let rc = st.code().unwrap_or_else(|| 128 + st.signal().unwrap_or(0));
                return (rc, why(bad, &said, rc));
            }
            Err(e) => return (127, Why::Ours(e.to_string())),
        }
        std::thread::sleep(Duration::from_millis(300));
    }
}

/// The last lines of a log. One that has grown over a megabyte is cut to these.
fn tail(mut f: &File) -> Vec<String> {
    let len = f.metadata().map_or(0, |m| m.len());
    let from = len.saturating_sub(1 << 16);
    let mut end = vec![0; (len - from) as usize];
    let n = f.read_at(&mut end, from).unwrap_or(0);
    end.truncate(n);
    if len > 1_000_000 && f.set_len(0).is_ok() {
        let _ = f.write_all(&end);
    }
    lines(&String::from_utf8_lossy(&end))
}

/// The lines as a terminal shows them, without colours; one that was drawn over and over is as many lines.
fn lines(text: &str) -> Vec<String> {
    let (mut out, mut escape) = (vec![String::new()], false);
    for c in text.chars() {
        match c {
            _ if escape => escape = !c.is_ascii_alphabetic(),   // ESC [ 38;2;0;214;255 m
            '\x1b' => escape = true,
            '\r' | '\n' => out.push(String::new()),
            _ => out.last_mut().unwrap().push(c),
        }
    }
    out.retain(|l| !l.trim().is_empty());
    out
}

/// "  push    ⠋ 1.2s": the stage that a line of an import is about, and how it stands: a spinner, ✓ or ✗
fn stage(line: &str) -> Option<(&'static str, char)> {
    let mut words = line.split_whitespace();
    let (name, mark) = (words.next()?, words.next()?.chars().next()?);
    STAGES.into_iter().find(|s| *s == name).filter(|_| matches!(mark, '⠀'..='⣿' | '✓' | '✗')).map(|s| (s, mark))
}

fn step(said: &[String]) -> &'static str {
    said.iter().rev().find_map(|l| stage(l)).map_or("scan", |(s, _)| s)
}

/// Why it failed: the first stage that did, else the scan (it draws itself, and only the box at the end says it), else its last words.
fn why(bad: Option<String>, said: &[String], rc: i32) -> Why {
    if rc > 128 {
        return Why::Ours(format!("it was stopped by signal {}", rc - 128));
    }
    let scan = || said.iter().find(|l| l.contains("scan rc=")).cloned();
    let last = || said.iter().rev().find(|l| stage(l).is_none() && !l.contains(" relic5 import (") && !l.trim_start().starts_with(['╭', '│', '╰'])).cloned();
    let line = bad.map(|l| l.replacen('✗', "failed:", 1)).or_else(scan).or_else(last).unwrap_or_default();
    let line = tidy(line.trim_matches(|c: char| c == '│' || c.is_whitespace()), 160);
    if line.is_empty() { Why::Ours(format!("it ended with exit code {rc}")) } else { Why::Its(line) }
}

impl Why {
    fn text(&self) -> &str {
        let (Why::Its(line) | Why::Ours(line)) = self;
        line
    }
}

/// The same for the hub. It keeps that for good and shows it to every reader there, and a program's own words can name a file, or an entry of
/// the skip list. So: the step, its exit code, and one of these reasons. The words themselves are in the logs here, and in what `link` says
fn public(why: &Why) -> String {
    let low = match why {
        Why::Ours(line) => return line.clone(),
        Why::Its(line) => line.to_lowercase(),
    };
    let step = ["scan"].into_iter().chain(STAGES).find(|s| low.starts_with(&format!("{s} "))).unwrap_or("the import");
    let rc: String = low.split_once("rc=").map_or(String::new(), |(_, r)| r.chars().take_while(char::is_ascii_digit).take(3).collect());
    let rc = if rc.is_empty() { rc } else { format!(" (exit code {rc})") };
    let known = [("skip list", "the skip list there stopped it"), ("push later", "another import runs there"), ("another relic-extract run", "another import runs there"),
        ("permission denied (", "the hub does not take its ssh key"), ("host key", "its ssh does not know the hub"), ("ssh: ", "no ssh connection to the hub"),
        ("unexplained error (code 255)", "its ssh connection to the hub broke off"), ("unexpected end of file", "its ssh connection to the hub broke off"),   // GNU rsync, and a Mac's own
        ("no hub ssh target", "it does not know where to send (hub-ssh)"), ("no space left", "a disk is full")];
    let reason = known.into_iter().find(|(words, _)| low.contains(words)).map_or("link-import.log and relic-chain.log there say why", |(_, r)| r);
    format!("{step} failed{rc}: {reason}")
}

/// This machine's own import, by this very binary
fn own_import(exe: &PathBuf) -> Command {
    let mut c = Command::new(exe);
    c.arg("import");
    c
}

// ---- relic5 link ----

struct Link {
    json: bool,
    name: String,
    os: String,
    exe: PathBuf,   // asked for once: an update puts a new binary in its place, and that one shall run then
    was: (&'static str, String),
}

impl Link {
    /// One event: JSON for the app that started this, or words for a person
    fn say(&self, event: &str, call: &str, step: &str, line: &str) {
        let (at, hub) = (py::utc(clock().as_secs() as i64), hub_name());
        if self.json {
            let mut e = json!({"event": event, "at": at, "hub": hub});
            for (k, v) in [("call", call), ("step", step), ("line", line)] {
                if !v.is_empty() {
                    e[k] = v.into();
                }
            }
            println!("{e}");
        } else {
            println!("{at}  {event:<8} {}", [line, step, &hub].into_iter().find(|x| !x.is_empty()).unwrap_or(""));
        }
    }

    /// How it stands with the hub: said when that changes, and for a refusal also when its reason does
    fn stands(&mut self, event: &'static str, line: &str) {
        if event != self.was.0 || (event == "refused" && line != self.was.1) {
            self.say(event, "", "", line);
            self.was = (event, line.into());
        }
    }

    fn ask(&self, wait: u64, now: Option<&Value>) -> Result<Value, Fail> {
        let mut q = json!({"machine": self.name, "app": env!("RELIC5_VERSION"), "os": self.os, "sends": if hub::own_store() { "own" } else { "hub" }, "wait": wait});
        if let Some(n) = now {
            q["now"] = n.clone();
        }
        post("/api/link", &q, wait + 10)
    }

    /// A call: the import, and what became of it. The hub hears every new step, and at least twice a minute that it still runs.
    fn called(&self, call: &Value) -> Value {
        let id = tidy(call["id"].as_str().unwrap_or(""), 100);
        // "import" is the only word: a call that brings anything else, such as a path, is refused and not half done
        let plain = call.as_object().is_some_and(|c| c.keys().all(|k| ["id", "do", "by", "at"].contains(&k.as_str())));
        if id.is_empty() || call["do"] != "import" || !plain {
            let line = "this app does not know what to do with that call";
            self.say("failed", &id, "", line);
            return json!({"call": id, "state": "failed", "line": line});
        }
        self.say("call", &id, "", &format!("by {}", tidy(call["by"].as_str().unwrap_or("somebody"), 40)));
        let (began, mut at, mut told) = (Instant::now(), "", Instant::now());
        let mut import = own_import(&self.exe);
        import.process_group(0);   // the end of this link, by Ctrl-C too, is not the end of an import that runs
        let (rc, why) = run(import, "link-import.log", |said| {
            let s = step(said);
            if s != at || told.elapsed() > Duration::from_secs(30) {
                if s != at {
                    self.say("step", &id, s, "");
                }
                (at, told) = (s, Instant::now());
                let _ = self.ask(0, Some(&json!({"call": id, "state": "running", "step": s})));
            }
        });
        let (state, why) = if rc == 0 { ("done", Why::Ours(format!("imported in {}", took(began)))) } else { ("failed", why) };
        self.say(state, &id, at, why.text());
        json!({"call": id, "state": state, "step": at, "rc": rc, "line": public(&why)})
    }
}

/// "macOS 27.3 arm64", "Debian GNU/Linux 13 (trixie) x86_64"
fn os() -> String {
    let name = if cfg!(target_os = "macos") {
        let v = Command::new("/usr/bin/sw_vers").arg("-productVersion").output().map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string());
        format!("macOS {}", v.unwrap_or_default())
    } else {
        let t = std::fs::read_to_string("/etc/os-release").unwrap_or_default();
        t.lines().find_map(|l| l.strip_prefix("PRETTY_NAME=")).map_or("Linux".into(), |n| n.trim_matches('"').to_string())
    };
    format!("{name} {}", std::env::consts::ARCH.replace("aarch64", "arm64"))
}

/// What stands between this machine and a call: the event, one line on it, and the seconds until the hub is asked again; `misses` is how
/// often it was so already
fn trouble(e: Fail, misses: usize) -> (&'static str, String, u64) {
    let again = AWAY[misses.min(AWAY.len() - 1)];
    match e {
        // a hub that has just started, before its tailscale: it does not know yet who asks. Every minute, and later like any other no
        Fail::Http(401, _) => ("refused", "the hub wants a token of this machine, or its tailscale does not say who this is (docs/SYNC.md)".into(), if misses < 5 { 60 } else { 300 }),
        Fail::Http(404, _) => ("old-hub", "this hub does not know `link` yet".into(), 600),
        Fail::Http(c, body) if c < 500 => {
            let said = serde_json::from_str::<Value>(&body).ok().and_then(|v| v["error"].as_str().map(|s| tidy(s, 200)));
            ("refused", said.unwrap_or_else(|| format!("the hub answers {c}")), 300)
        }
        Fail::Http(c, _) => ("offline", format!("the hub answers {c}"), again),
        Fail::Unreachable(why) if why.starts_with("timeout: ") => ("offline", "no answer from the hub".into(), again),
        Fail::Unreachable(why) | Fail::Other(why, _) => ("offline", tidy(why.trim_start_matches("relic5: "), 200), again),
        Fail::NoHub => ("offline", tidy(hub::no_hub().lines().next().unwrap_or(""), 200), again),
        Fail::Exit(code) => ("offline", format!("exit code {code}"), again),
    }
}

/// Where this machine asks, and since when its token file is as it is
fn place() -> (String, Option<std::time::SystemTime>) {
    (hub::url(), std::fs::metadata(hub::token_file()).and_then(|m| m.modified()).ok())
}

/// Waits for `pause`, and looks every so often whether that place has `changed`: a hub that moved is not left waiting for the end of a
/// pause that its old address earned (#520). Did it?
fn rest(pause: Duration, every: Duration, mut changed: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    loop {
        let left = pause.saturating_sub(t.elapsed());
        if left.is_zero() {
            return false;
        }
        std::thread::sleep(left.min(every));
        if changed() {
            return true;
        }
    }
}

/// Did an answer come later than any hub gives it? Then this machine slept and woke up to it (the clock of a timeout stands still while it
/// sleeps, this one does not), and nobody expects that import any more. A call that still stands is given again.
fn overslept(asked: Duration, read: Duration, wait: u64) -> bool {
    read.saturating_sub(asked).as_secs() > wait + 12
}

extern "C" fn leave(signal: i32) {
    // SAFETY: _exit may be called from a handler. Nothing is left half done: an import that runs is a process of its own.
    unsafe { libc::_exit(if signal == libc::SIGINT { 130 } else { 0 }) }
}

pub fn link(args: &[String], json: bool) -> i32 {
    if args.iter().any(|a| a != "--stdin-alive") {
        let help = args.iter().any(|a| a == "-h" || a == "--help");
        if help { println!("{LINK_USAGE}") } else { eprintln!("{LINK_USAGE}") }
        return if help { 0 } else { 2 };
    }
    let name = match import::machine() {
        Ok(m) => m,
        Err(how) => {
            eprintln!("relic5 link: {how}");
            return 2;
        }
    };
    // flock: held as long as this process lives, whatever ends it
    let lock = state("link.lock").and_then(|p| OpenOptions::new().append(true).create(true).mode(0o600).open(p));
    match lock.as_ref().map(File::try_lock) {
        Ok(Err(TryLockError::WouldBlock)) => {
            eprintln!("relic5 link: another one of this account runs already");
            return 75;
        }
        Err(e) => {
            eprintln!("relic5 link: ~/.local/state/relic5/link.lock: {e}");
            return 1;
        }
        Ok(_) => {}
    }
    let quiet = leave as extern "C" fn(i32) as *const () as libc::sighandler_t;
    // SAFETY: see leave()
    unsafe {
        libc::signal(libc::SIGTERM, quiet);
        libc::signal(libc::SIGINT, quiet);
    }
    if !args.is_empty() {
        std::thread::spawn(|| {
            let _ = std::io::copy(&mut std::io::stdin(), &mut std::io::sink());
            std::process::exit(0)   // who started this is gone, and with this process the question that it holds
        });
    }
    let mut me = Link { json, name, os: os(), exe: std::env::current_exe().unwrap_or_else(|_| "relic5".into()), was: ("", String::new()) };
    let (mut now, mut last) = (None, Value::Null);   // a word that the hub has not heard yet; the last call and what became of it
    let (mut wait, mut misses, mut denied) = (0, 0, false);   // the first question is not held: so it is known at once whether the hub is there
    loop {
        let (asked, at, here) = (Instant::now(), clock(), place());
        let pause = match me.ask(wait, now.as_ref()) {
            Ok(_) if overslept(at, clock(), wait) => Duration::ZERO,
            Ok(a) => {
                me.stands("online", "");
                (now, misses) = (None, 0);
                if a["again"] == false {
                    eprintln!("relic5 link: another link of {} asks this hub now, so this one ends", me.name);
                    return 75;
                }
                if a["call"].is_object() {
                    if last["call"] != a["call"]["id"] {   // given a second time it is not done a second time
                        last = me.called(&a["call"]);
                    }
                    now = Some(last.clone());
                }
                wait = a["wait"].as_u64().unwrap_or(25).clamp(5, 55);
                Duration::from_secs(1).saturating_sub(asked.elapsed())   // a hub that answers at once is no reason to run in circles
            }
            Err(e) => {
                if denied != matches!(e, Fail::Http(401, _)) {
                    (denied, misses) = (!denied, 0);
                }
                let (event, line, s) = trouble(e, misses);
                me.stands(event, &line);
                (wait, misses) = (0, misses + 1);
                Duration::from_millis(s * (800 + u64::from(clock().subsec_millis()) * 2 / 5))   // not all machines in the same moment
            }
        };
        if rest(pause, Duration::from_secs(3), || place() != here) {
            (wait, misses, denied) = (0, 0, false);
        }
    }
}

// ---- relic5 links ----

fn linked(list: &Value) -> impl Iterator<Item = &Value> {
    list["links"].as_array().into_iter().flatten()
}

pub fn links(args: &[String], json: bool) -> Result<(), Fail> {
    if !args.is_empty() {
        return Err(Fail::Other("usage: relic5 links [--json]   the machines that are registered at the hub, and their last call".into(), 2));
    }
    let list = registered()?;
    if json {
        println!("{}", py::dumps(&list));
        return Ok(());
    }
    let ago = |t: &Value| hub::age(t.as_str().unwrap_or(""), clock().as_secs() as i64).replace(" old", " ago");
    let text = |v: &Value| tidy(v.as_str().unwrap_or(""), 60);
    let rows: Vec<[String; 4]> = linked(&list).map(|x| {
        let c = &x["call"];
        let call = match c["state"].as_str() {
            None => "never called".into(),
            Some("waiting") => format!("called {}", ago(&c["at"])),
            Some("running") => format!("importing ({}), called {}", text(&c["step"]), ago(&c["at"])),
            Some(_) => format!("{} {}: {}", text(&c["state"]), ago(&c["ended_at"]), text(&c["line"])),
        };
        let own = if x["sends"] == "own" { "own store, " } else { "" };
        [text(&x["machine"]), if x["online"] == true { "here".into() } else { format!("last seen {}", ago(&x["last_seen"])) }, call,
            format!("{own}{}, {}", text(&x["app"]), text(&x["os"]))]
    }).collect();
    let wide = |i: usize| rows.iter().map(|r| r[i].chars().count()).max().unwrap_or(0);
    for r in &rows {
        println!("{}  {}  {}  {}", py::ljust(&r[0], wide(0)), py::ljust(&r[1], wide(1)), py::ljust(&r[2], wide(2)), r[3]);
    }
    if rows.is_empty() {
        println!("no machine is registered at {}: `relic5 link` on a machine does that (docs/SYNC.md)", hub_name());
    }
    Ok(())
}

// ---- relic5 sync ----

#[derive(Debug, PartialEq)]
enum Todo {
    Nothing,
    Follow,          // it was called
    Import,          // it is this machine
    Fetch(String),   // its rows are in the store named here
}

struct Row {
    machine: String,
    id: String,
    own: bool,
    store: Option<String>,
    state: &'static str,
    step: String,
    todo: Todo,
}

struct Sync {
    json: bool,
    rows: Vec<Row>,
    looked: Instant,
    deaf: Option<Instant>,   // since when the hub does not answer
}

impl Sync {
    fn say(&mut self, i: usize, state: &'static str, step: &str, line: &str) {
        let wide = self.rows.iter().map(|r| r.machine.len()).max().unwrap_or(0);
        let r = &mut self.rows[i];
        (r.state, r.step) = (state, step.into());
        if self.json {
            let mut e = json!({"machine": r.machine, "state": state});
            for (k, v) in [("step", step), ("line", line)] {
                if !v.is_empty() {
                    e[k] = v.into();
                }
            }
            println!("{e}");
        } else {
            let (step, line) = (if step.is_empty() { String::new() } else { format!(" ({step})") }, if line.is_empty() { String::new() } else { format!(": {line}") });
            println!("{}  {state}{step}{line}", py::ljust(&r.machine, wide));
        }
    }

    fn end(&mut self, i: usize, state: &'static str, line: &str) {
        self.rows[i].todo = Todo::Nothing;
        self.say(i, state, "", line);
    }

    /// Ask the hub how the calls go, every 2 seconds. One that is started anew just then answers again in a while.
    fn look(&mut self) {
        if self.looked.elapsed() < Duration::from_secs(2) || !self.rows.iter().any(|r| r.todo == Todo::Follow) {
            return;
        }
        let list = registered().ok();
        self.looked = Instant::now();
        let lost = list.is_none() && self.deaf.get_or_insert_with(Instant::now).elapsed() > Duration::from_secs(120);
        if list.is_some() {
            self.deaf = None;
        }
        for i in 0..self.rows.len() {
            let r = &self.rows[i];
            if r.todo != Todo::Follow {
                continue;
            }
            let Some(list) = &list else {
                if lost {
                    self.end(i, "failed", "the hub does not answer any more");
                }
                continue;
            };
            let c = linked(list).find(|x| x["machine"] == *r.machine).map_or(&Value::Null, |x| &x["call"]);
            let (step, line) = (tidy(c["step"].as_str().unwrap_or(""), 20), tidy(c["line"].as_str().unwrap_or(""), 200));
            match c["state"].as_str() {
                _ if c.is_null() => self.end(i, "failed", "the hub has lost this call, and how it ended is not known"),
                _ if c["id"] != *r.id => self.end(i, "failed", "somebody called it again meanwhile, and how this call ended is not known"),
                Some("waiting") => {}
                Some("running") if r.state == "importing" && r.step == step => {}
                Some("running") => self.say(i, "importing", &step, ""),
                Some("missed") => self.end(i, "away", &line),
                Some("done") if !r.own => self.end(i, "done", &line),
                Some("done") => match r.store.clone() {
                    Some(store) => self.rows[i].todo = Todo::Fetch(store),
                    None => {
                        let line = format!("its import went to a store of its own. A line `{} <that store>` in {FETCH_FROM} on the hub has it fetched from there (docs/SYNC.md)", r.machine);
                        self.end(i, "done", &line)
                    }
                },
                _ => self.end(i, "failed", &line),
            }
        }
    }

    /// The import of this machine, or a fetch: one after the other, with an eye on the machines that were called
    fn work(&mut self, i: usize) {
        let began = Instant::now();
        let (c, log, is) = match &self.rows[i].todo {
            Todo::Fetch(store) => {
                let mut c = Command::new(import::script("relic5-fetch"));
                c.args([store, &self.rows[i].machine]);
                (c, "sync-fetch.log", "fetching")
            }
            _ => (own_import(&std::env::current_exe().unwrap_or_else(|_| "relic5".into())), "sync-import.log", "importing"),
        };
        let (rc, why) = run(c, log, |said| {
            let s = if is == "importing" { step(said) } else { "" };
            if self.rows[i].state != is || self.rows[i].step != s {
                self.say(i, is, s, "");
            }
            self.look();
        });
        match rc {
            0 => self.end(i, "done", &format!("{} in {}", if is == "importing" { "imported" } else { "fetched" }, took(began))),
            _ => self.end(i, "failed", why.text()),
        }
    }
}

/// `<machine> <store>` lines in a file of the hub: from which store it fetches a machine that has its own. Nobody else says that,
/// neither the machine nor the hub's answer.
fn fetch_from(text: &str) -> Vec<(String, String)> {
    text.lines().filter_map(|l| match l.split_whitespace().collect::<Vec<_>>()[..] {
        [m, store] if is_name(m) => Some((m.to_string(), store.to_string())),
        _ => None,
    }).collect()
}

pub fn sync(args: Vec<String>, json: bool) -> Result<i32, Fail> {
    let (flags, mut names): (Vec<String>, Vec<String>) = args.into_iter().partition(|a| a.starts_with('-'));
    let has = |f: &str| flags.iter().any(|a| a == f);
    let (all, stay) = (has("--all"), !has("--no-wait"));
    if flags.iter().any(|a| a != "--all" && a != "--no-wait") || all != names.is_empty() || !names.iter().all(|n| is_name(n)) {
        return Err(Fail::Other(SYNC_USAGE.into(), 2));
    }
    let me = hub::this_machine();
    let only_me = !all && names.iter().all(|n| *n == me);
    if only_me && stay && !json {
        return Ok(import::main(&[]));   // as by hand, on this terminal
    }
    let list = if only_me { Value::Null } else { registered()? };
    let from = fetch_from(&std::fs::read_to_string(hub::expand(FETCH_FROM)).unwrap_or_default());
    if all {
        names = linked(&list).filter_map(|x| x["machine"].as_str()).filter(|m| is_name(m)).map(String::from).chain(from.iter().map(|(m, _)| m.clone())).collect();
        if import::machine().is_ok() && (hub::is_here() || list["hub"].as_str() == Some(&me)) {
            names.push(me.clone());   // the hub's own: it needs no call from here, and without a name it has nothing to import
        }
    }
    names.sort();
    names.dedup();
    let mut s = Sync { json, rows: vec![], looked: Instant::now(), deaf: None };
    let mut call = vec![];
    for machine in names {
        let there = linked(&list).find(|x| x["machine"] == *machine);
        let store = from.iter().find(|(m, _)| *m == machine).map(|(_, s)| s.clone());
        let todo = if machine == me {
            Todo::Import
        } else if there.is_some() {
            call.push(machine.clone());
            Todo::Follow
        } else {
            store.clone().map_or(Todo::Nothing, Todo::Fetch)
        };
        s.rows.push(Row { machine, id: String::new(), own: there.is_some_and(|x| x["sends"] == "own"), store, state: "", step: String::new(), todo });
    }
    let said = if call.is_empty() { Value::Null } else { post("/api/sync", &json!({"machines": call}), 20).map_err(old)? };
    for i in 0..s.rows.len() {
        let hit = |list: &str| said[list].as_array().into_iter().flatten().find(|x| x["machine"] == *s.rows[i].machine).cloned();
        match &s.rows[i].todo {
            Todo::Follow => match hit("called") {
                Some(c) => {
                    s.rows[i].id = c["id"].as_str().unwrap_or("").into();
                    s.say(i, "called", "", if s.rows[i].own && !stay { "its import goes to a store of its own, and is not fetched with --no-wait" } else { "" });
                }
                None => s.end(i, "away", &hit("not").map_or("the hub did not call it".into(), |n| tidy(n["why"].as_str().unwrap_or(""), 200))),
            },
            Todo::Nothing => s.end(i, "away", "not registered here: `relic5 link` never ran there (docs/SYNC.md)"),
            Todo::Import if !stay => {
                let mut c = own_import(&std::env::current_exe().unwrap_or_else(|_| "relic5".into()));
                c.process_group(0);
                match begin(c, "sync-import.log") {
                    Ok(_) => s.end(i, "called", "it imports by itself now: ~/.local/state/relic5/sync-import.log"),
                    Err(e) => s.end(i, "failed", &e.to_string()),
                }
            }
            Todo::Fetch(_) if !stay => s.end(i, "away", "it is only fetched, and --no-wait does not stay for that"),
            _ => {}
        }
    }
    while stay && s.rows.iter().any(|r| r.todo != Todo::Nothing) {
        match s.rows.iter().position(|r| matches!(r.todo, Todo::Import | Todo::Fetch(_))) {
            Some(i) => s.work(i),
            None => {
                s.look();
                std::thread::sleep(Duration::from_millis(300));
            }
        }
    }
    let n = |state: &str| s.rows.iter().filter(|r| r.state == state).count();
    let (ok, failed, away) = (n("done") + n("called"), n("failed"), n("away"));
    if json {
        println!("{}", json!({"machine": null, "state": "end", "ok": ok, "failed": failed, "away": away}));
    } else {
        println!("{ok} {}, {failed} failed, {away} away", if stay { "done" } else { "called" });
    }
    Ok((failed > 0 || (away > 0 && !all)) as i32)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn said(text: &str) -> Vec<String> {
        lines(text)
    }

    #[test]
    fn the_origin_of_the_hubs_own_page() {
        for (url, want) in [
            ("http://127.0.0.1:8795", "http://127.0.0.1:8795"),
            ("https://M6.example.ts.net:8796/", "https://m6.example.ts.net:8796"),
            ("http://hub.example:80/x", "http://hub.example"),
            ("https://hub.example", "https://hub.example"),
        ] {
            assert_eq!(page(url), want);
        }
    }

    #[test]
    fn a_name_is_never_an_option() {
        for (n, ok) in [("m5", true), ("5", true), ("white-2", true), ("", false), ("-n", false), ("M5", false), ("m5;x", false), ("../m5", false), ("ม5", false)] {
            assert_eq!(is_name(n), ok, "{n}");
        }
        assert!(is_name(&"m".repeat(40)) && !is_name(&"m".repeat(41)));
    }

    #[test]
    fn what_a_hub_says_does_not_draw() {
        assert_eq!(tidy("by \x1b]0;x\x07m6\r\n  now\u{9b}2J", 60), "by ]0;x m6 now 2J");
        assert_eq!(tidy("ไทยไทย", 3), "ไทย");
    }

    #[test]
    fn the_step_is_read_off_the_drawing() {
        let head = "2026-12-25 15:00:00 relic5 import (m5 -> http://127.0.0.1:1)\n\x1b[1mRELIC·SCAN\x1b[0m push it\n";
        assert_eq!(step(&said("")), "scan");
        assert_eq!(step(&said(head)), "scan");
        let extract = format!("{head}\x1b[?25l\r\x1b[2K  \x1b[38;2;255;60;172mextract\x1b[0m \x1b[38;2;0;214;255m⠹\x1b[0m \x1b[38;2;128;136;156m0.3s\x1b[0m");
        assert_eq!(step(&said(&extract)), "extract");
        let push = format!("{extract}\r\x1b[2K  extract ✓ 0.4s\n\x1b[?25h\x1b[?25l\r\x1b[2K  push    ⠋ 0.0s");
        assert_eq!(step(&said(&push)), "push");
        assert_eq!(step(&said(&format!("{push}\r\x1b[2K  push    ✓ 1.1s\n╭─ RELIC5·IMPORT ─╮\n│ sync queued │\n╰──╯\n"))), "push");
    }

    #[test]
    fn a_failure_in_one_line() {
        let red = said("  extract ✓ 0.4s\n  push    ✗ rc=255 3.2s  ssh: connect to host m6 port 22: timed out\n  sync    ✓ 1.0s\n│ sync OK │\n");
        let bad = red.iter().find(|l| stage(l).is_some_and(|(_, m)| m == '✗')).cloned();
        assert_eq!(why(bad, &red, 1), Why::Its("push failed: rc=255 3.2s ssh: connect to host m6 port 22: timed out".into()));
        assert_eq!(why(None, &said("  extract ✓ 0.4s\n╭─ X ─╮\n│ scan rc=3: no summary line from this run   │\n"), 1), Why::Its("scan rc=3: no summary line from this run".into()));
        assert_eq!(why(None, &said("relic5 import: no hub ssh target. Write it\n"), 2), Why::Its("relic5 import: no hub ssh target. Write it".into()));
        assert_eq!(why(None, &said("2026-12-25 15:00:00 relic5 import (m5 -> x)\n  push    ✓ 1s\n"), 1), Why::Ours("it ended with exit code 1".into()));
        assert_eq!(why(None, &said("half a li"), 137), Why::Ours("it was stopped by signal 9".into()));
    }

    #[test]
    fn the_hub_hears_no_word_of_a_program() {
        for (why, hub) in [
            ("push failed: rc=255 3.2s ssh: connect to host m6 port 22: timed out", "push failed (exit code 255): no ssh connection to the hub"),
            ("push failed: rc=2 0.2s skip list: /Users/x/.config/relic5/skip-sessions line 2: 'a-name' is no session id", "push failed (exit code 2): the skip list there stopped it"),
            ("push failed: rc=255 1.0s x@m6: Permission denied (publickey).", "push failed (exit code 255): the hub does not take its ssh key"),
            ("scan rc=3: /Users/x/.claude/projects/-Users-x-a-customer/1.jsonl: Permission denied", "scan failed (exit code 3): link-import.log and relic-chain.log there say why"),
            ("relic5 import: no hub ssh target. Write it to /Users/x/.config/relic5/hub-ssh", "the import failed: it does not know where to send (hub-ssh)"),
            ("push failed: rc=1 0.3s cannot reach x@m6: Host key verification failed.", "push failed (exit code 1): its ssh does not know the hub"),
            ("push failed: rc=12 9s rsync error: unexplained error (code 255) at io.c(232) [sender=3.4.1]", "push failed (exit code 12): its ssh connection to the hub broke off"),
            ("push failed: rc=1 0.7s rsync(57619): error: unexpected end of file", "push failed (exit code 1): its ssh connection to the hub broke off"),
            ("push failed: rc=75 0.1s relic-extract is running; push later", "push failed (exit code 75): another import runs there"),
            ("extract failed: rc=1 0.1s another relic-extract run holds /Users/x/.relic-extract/.lock", "extract failed (exit code 1): another import runs there"),
            ("thread 'main' panicked at /Users/x/a.rs", "the import failed: link-import.log and relic-chain.log there say why"),
            ("it could not be started: /Users/x/a-customer", "the import failed: link-import.log and relic-chain.log there say why"),   // a program can say what we say
        ] {
            assert_eq!(public(&Why::Its(why.into())), hub);
        }
        assert_eq!(public(&Why::Ours("it was stopped by signal 9".into())), "it was stopped by signal 9");
    }

    #[test]
    fn a_log_is_kept_small() {
        let path = std::env::temp_dir().join(format!("relic5-link-log-{}", std::process::id()));
        let f = OpenOptions::new().read(true).append(true).create_new(true).open(&path).unwrap();
        (&f).write_all(&b"first\n".repeat(10)).unwrap();
        assert_eq!(tail(&f).len(), 10);
        (&f).write_all(&b"a line that is drawn again\r".repeat(40_000)).unwrap();
        (&f).write_all(b"last\n").unwrap();
        assert_eq!(tail(&f).last().unwrap(), "last");
        assert_eq!(f.metadata().unwrap().len(), 1 << 16);
        (&f).write_all(b"and on\n").unwrap();   // whoever writes into it goes on at its new end
        assert_eq!(tail(&f)[tail(&f).len() - 2..], ["last", "and on"]);
        std::fs::remove_file(&path).unwrap();
    }

    #[test]
    fn when_the_hub_is_asked_again() {
        let after = |e: Fail, n: usize| { let (what, _, s) = trouble(e, n); (what, s) };
        let away: Vec<u64> = (0..7).map(|n| after(Fail::Unreachable("x".into()), n).1).collect();
        assert_eq!(away, [2, 5, 10, 30, 60, 60, 60]);
        assert_eq!(after(Fail::Http(502, "".into()), 0), ("offline", 2));
        assert_eq!(trouble(Fail::Other("relic5: x".into(), 1), 9), ("offline", "x".into(), 60));
        let (event, line, again) = trouble(Fail::NoHub, 9);
        assert!((event, again) == ("offline", 60) && line.starts_with("no hub is set: ") && !line.contains("mkdir"), "{line}");   // its first line
        assert_eq!([0, 4, 5].map(|n| after(Fail::Http(401, "".into()), n)), [("refused", 60), ("refused", 60), ("refused", 300)]);
        assert_eq!(trouble(Fail::Unreachable("timeout: global".into()), 0).1, "no answer from the hub");
        assert_eq!(after(Fail::Http(404, "{\"detail\":\"Not Found\"}".into()), 0), ("old-hub", 600));
        assert_eq!(trouble(Fail::Http(403, "{\"error\": \"only m5 itself\\n registers\"}".into()), 0).1, "only m5 itself registers");
        assert_eq!(trouble(Fail::Http(403, "<html>".into()), 0).1, "the hub answers 403");
    }

    #[test]
    fn a_new_address_ends_the_wait() {
        let (ms, long, mut looks) = (Duration::from_millis, Duration::from_secs(600), 0);
        let t = Instant::now();
        assert!(rest(long, ms(1), || { looks += 1; looks == 3 }));
        assert!(t.elapsed() < Duration::from_secs(60));
        assert!(!rest(ms(5), ms(1), || false));
        assert!(!rest(Duration::ZERO, ms(1), || true));   // nothing to wait for, so nothing to look at
    }

    #[test]
    fn an_answer_from_before_the_sleep_is_none() {
        let s = Duration::from_secs;
        assert!(!overslept(s(1000), s(1025), 25) && !overslept(s(1000), s(1037), 25) && overslept(s(1000), s(1038), 25));
        assert!(!overslept(s(1000), s(900), 0));   // the clock was set back
    }

    #[test]
    fn the_store_of_a_machine_comes_from_the_hubs_file() {
        let text = "# machine  store\nm5 you@old-hub\n mba   /srv/other/relic5 \n-n x\nwhite\nwhite a b\n";
        assert_eq!(fetch_from(text), [("m5".into(), "you@old-hub".into()), ("mba".into(), "/srv/other/relic5".into())]);
    }
}
