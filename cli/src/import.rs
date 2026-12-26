//! `relic5 import`: push this machine's history to the hub ONCE, by hand (Nat, 2026-10-26: "we just do manual").
//! relic-chain's steps, once, with one push: relic-scan run (draws itself), relic-extract run, relic5-push, relic5
//! index --wait on the hub, relic5 embed (AC power only), then the SYNC check, then one RELIC5·IMPORT box in
//! relic-scan's palette. Exit 0 = every stage ran and the hub agrees. docs/IMPORT.md.
//! A hub that indexes and embeds by itself (`queue.auto` of its /api/status, #442) takes over after the push, and the import
//! ends there; --wait stays until it is done, and --lazy is for a timer (#527): nobody looks on, and nobody waits.
use crate::{guarded, hub, link};
use crate::py::{commas, head};
use serde_json::Value;
use std::fs::{File, TryLockError};
use std::io::Write;
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, mpsc};
use std::time::{Duration, Instant};

const STREAMS: [&str; 3] = ["text", "thinking", "tools"];

fn rgb(r: u8, g: u8, b: u8, s: &str) -> String {
    format!("\x1b[38;2;{r};{g};{b}m{s}\x1b[0m")
}
fn pink(s: &str) -> String { rgb(255, 60, 172, s) }
fn cyan(s: &str) -> String { rgb(0, 214, 255, s) }
fn grey(s: &str) -> String { rgb(128, 136, 156, s) }
fn amber(s: &str) -> String { rgb(245, 183, 59, s) }
fn red(s: &str) -> String { rgb(255, 90, 90, s) }
fn bold(s: &str) -> String { format!("\x1b[1m{s}\x1b[0m") }
fn secs(t: Instant) -> String { format!("{:.1}s", t.elapsed().as_secs_f64()) }

fn stamp() -> String {
    let o = Command::new("date").arg("+%F %T").output().ok();
    o.map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()).unwrap_or_default()
}

struct Ctx {
    machine: String,
    log: String,
    fails: u32,
    path: String,
    hub_ssh: String,   // what the push is told (RELIC5_HUB_SSH): the resolved target, `local` when it is this machine
    lazy: bool,        // nobody looks on: nothing is drawn
    failed: Vec<String>,   // and one line at the end says these
}

impl Ctx {
    fn log(&self, line: &str) {
        if line.is_empty() {
            return;
        }
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&self.log) {
            let _ = if line.ends_with('\n') { write!(f, "{line}") } else { writeln!(f, "{line}") };
        }
    }
    fn cmd(&self, prog: &str) -> Command {
        let mut c = Command::new(prog);
        c.env("PATH", &self.path).env("RELIC5_MACHINE", &self.machine).env("RELIC5_HUB_URL", hub::url()).env_remove("RELIC5_HUB");
        if !self.hub_ssh.is_empty() {
            c.env("RELIC5_HUB_SSH", &self.hub_ssh);   // the push goes where the index goes
        }
        c
    }
    /// Run a program to its end, or for an hour when nobody looks on: a timer starts no second import while one stands still, so it would be
    /// the last one, and nobody would be told.
    fn run(&self, c: Command) -> (i32, String) {
        if self.lazy { run_for(Duration::from_secs(3600), c) } else { run(c) }
    }
    /// run one stage under a spinner; its output goes to the log, its last line shows on failure
    fn stage(&mut self, name: &str, run: impl FnOnce(&Ctx) -> (i32, String)) -> (i32, String) {
        if self.lazy {
            let (rc, out) = run(self);
            self.log(&out);
            if rc != 0 {
                self.fails += 1;
                self.failed.push(format!("{name} FAILED rc={rc}: {}", out.trim().lines().last().unwrap_or("")));
            }
            return (rc, out);
        }
        let t = Instant::now();
        let done = Arc::new(AtomicBool::new(false));
        let d = done.clone();
        let label = pink(&format!("{name:<7}"));
        let l2 = label.clone();
        print!("\x1b[?25l");
        let spin = std::thread::spawn(move || {
            let frames = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'];
            let mut i = 0;
            while !d.load(Ordering::Relaxed) {
                print!("\r\x1b[2K  {l2} {} {}", cyan(&frames[i % 10].to_string()), grey(&secs(t)));
                let _ = std::io::stdout().flush();
                i += 1;
                std::thread::sleep(Duration::from_millis(100));
            }
        });
        let (rc, out) = run(self);
        done.store(true, Ordering::Relaxed);
        let _ = spin.join();
        self.log(&out);
        if rc == 0 {
            println!("\r\x1b[2K  {label} {} {}", cyan("✓"), grey(&secs(t)));
        } else {
            self.fails += 1;
            let last = out.trim().lines().last().unwrap_or("");
            println!("\r\x1b[2K  {label} {} {}  {last}", red(&format!("✗ rc={rc}")), grey(&secs(t)));
        }
        print!("\x1b[?25h");
        (rc, out)
    }
}

/// How the index stage runs: on this machine with the core, or over ssh on the hub.
#[derive(Debug, PartialEq)]
enum IndexPlan {
    Local(String, String),   // core binary, store root
    Ssh(String),             // command line for the hub's shell
}

const HUB_INDEX_DEFAULT: &str = "~/relic5/app/.venv/bin/relic5 index --wait";

/// RELIC5_HUB_INDEX first; then local when the hub names this machine as itself and both the store root and the
/// core are known; else the hub's default checkout over ssh.
fn index_plan(env_cmd: Option<String>, hub_machine: Option<&str>, machine: &str, root: Option<&str>, core: Option<&str>) -> IndexPlan {
    if let Some(cmd) = env_cmd.filter(|c| !c.trim().is_empty()) {
        return IndexPlan::Ssh(cmd);
    }
    match (hub_machine, root, core) {
        (Some(h), Some(r), Some(c)) if h == machine && !r.is_empty() && !r.contains("://") => IndexPlan::Local(c.into(), r.into()),
        _ => IndexPlan::Ssh(HUB_INDEX_DEFAULT.into()),
    }
}

fn run(mut c: Command) -> (i32, String) {
    match c.stdin(Stdio::null()).output() {
        Ok(o) => (o.status.code().unwrap_or(1), String::from_utf8_lossy(&o.stdout).into_owned() + &String::from_utf8_lossy(&o.stderr)),
        Err(e) => (127, e.to_string()),
    }
}

/// The same with a limit: what has not ended by then is stopped, with all that it began.
fn run_for(limit: Duration, mut c: Command) -> (i32, String) {
    let child = match c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).process_group(0).spawn() {
        Ok(child) => child,
        Err(e) => return (127, e.to_string()),
    };
    let group = child.id() as i32;
    let (tell, ended) = mpsc::channel();
    std::thread::spawn(move || tell.send(child.wait_with_output()));
    let words = |o: std::io::Result<std::process::Output>| match o {
        Ok(o) => (o.status.code().unwrap_or(1), String::from_utf8_lossy(&o.stdout).into_owned() + &String::from_utf8_lossy(&o.stderr)),
        Err(e) => (127, e.to_string()),
    };
    if let Ok(o) = ended.recv_timeout(limit) {
        return words(o);
    }
    let last = [libc::SIGTERM, libc::SIGKILL].into_iter().find_map(|signal| {
        // SAFETY: a signal to the process group that was made for this command alone
        unsafe { libc::kill(-group, signal) };
        ended.recv_timeout(Duration::from_secs(5)).ok()
    });
    let out = last.map_or(String::new(), |o| words(o).1);
    (124, format!("{}\nit had not ended after {} minutes and was stopped", out.trim_end(), limit.as_secs() / 60).trim_start().to_string())
}

/// An ssh that gives up: when there is no connection after 10 s, and when the other side has said nothing for a minute, as after a lid that
/// was closed. What runs there may be silent for longer. bin/relic5-push has the same.
fn ssh(target: &str, cmd: &str) -> Command {
    let mut c = Command::new("ssh");
    c.args(["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4", target, cmd]);
    c
}

/// Did a stage only fail because somebody else's is at work? relic-scan and relic-extract say so in words, relic5-push with 75.
fn at_work(rc: i32, out: &str) -> bool {
    rc == 75 || rc != 0 && ["another relic-scan is writing", "another relic-extract run holds"].iter().any(|w| out.contains(w))
}

/// this machine's chunks per stream: relic-extract status --json (relic-extract#45); an unreadable stream ("error")
/// is left out, so it never matches the hub
fn mine(c: &Ctx) -> Vec<Option<i64>> {
    let (_, out) = c.run({
        let mut x = c.cmd("relic-extract");
        x.args(["status", "--json"]);
        x
    });
    let j: Value = serde_json::from_str(out.trim()).unwrap_or(Value::Null);
    STREAMS
        .iter()
        .map(|s| {
            let x = &j["streams"][s];
            if x.get("error").is_some() { None } else { x["chunks"].as_i64() }
        })
        .collect()
}

/// The box's words on the vectors, from what `relic5 embed` said; a step that failed is never "nothing new".
fn embedded(rc: i32, out: &str) -> String {
    if rc != 0 {
        return format!("embed FAILED rc={rc}");
    }
    out.lines().filter(|l| l.starts_with("embed: ")).last()
        .map(|l| format!("embedded {}", l.trim_start_matches("embed: ").split(" -> ").next().unwrap_or("").trim()))
        .unwrap_or_else(|| "embed: nothing new".into())
}

/// The sessions that stay on this machine (docs/IMPORT.md, "Keep a session at home"), as relic5-push counted them in its
/// "skip list" line; None when there is no list.
#[derive(Debug, PartialEq)]
struct Skipped {
    sessions: i64,
    rows: Vec<i64>,   // of STREAMS
    unmatched: i64,   // lines of the lists that name nothing here
    forks: i64,       // other sessions that took messages of theirs along
    plans: i64,       // other sessions that were begun with a plan of theirs, and are sent
    unclear: i64,     // Codex sessions that are sent, and nobody can say whose they are
}

fn skipped(push_out: &str) -> Option<Skipped> {
    let line = push_out.lines().find(|l| l.starts_with("skip list ") && l.contains(" ids="))?;
    let n = |key: &str| line.split_whitespace().find_map(|w| w.strip_prefix(key)?.strip_prefix('=')?.parse().ok()).unwrap_or(0);
    Some(Skipped { sessions: n("sessions"), rows: STREAMS.iter().map(|s| n(s)).collect(), unmatched: n("unmatched"), forks: n("forks"),
                   plans: n("plans"), unclear: n("unclear") })
}

/// this machine's chunks without the ones that stay here: what the hub should hold
fn without(all: Vec<Option<i64>>, sk: Option<&Skipped>) -> Vec<Option<i64>> {
    all.iter().enumerate().map(|(i, n)| n.map(|n| n - sk.map_or(0, |s| s.rows[i]))).collect()
}

/// The box's line about them.
fn stays(s: &Skipped) -> String {
    let mut line = format!("skip list: {} sessions, {} rows stay on this machine", commas(&s.sessions.into()), commas(&s.rows.iter().sum::<i64>().into()));
    for (n, one, more) in [
        (s.forks, "fork of one: relic5-push -n names it", "forks of one: relic5-push -n names them"),
        (s.plans, "other session has a plan of one and is sent: relic5-push -n names it", "other sessions have a plan of one and are sent: relic5-push -n names them"),
        (s.unclear, "Codex session is sent, and nobody can say whether it is of one", "Codex sessions are sent, and nobody can say whether they are of one"),
        (s.unmatched, "of its lines names nothing here", "of its lines name nothing here"),
    ] {
        if n > 0 {
            line += &format!(" · {n} {}", if n == 1 { one } else { more });
        }
    }
    line
}

/// The lists that say what stays on this machine: their names in ~/.config/relic5, and what can name them elsewhere (docs/IMPORT.md).
/// The last one says what alone may go, so it counts also when it is empty: then nothing may.
const LISTS: [(&str, &str); 3] = [("skip-sessions", "RELIC5_SKIP_FILE"), ("skip-folders", "RELIC5_SKIP_FOLDERS"), (ONLY, "RELIC5_ONLY_FOLDERS")];
const ONLY: &str = "only-folders";

/// Does this machine have this list? So does one whose list cannot be looked at (a link to nothing, a folder nobody may
/// enter): relic5-push stops then and says why.
fn has_list(name: &str, file: &str) -> bool {
    match std::fs::symlink_metadata(file) {
        Ok(m) => name == ONLY || m.len() > 0 || !m.is_file(),
        Err(e) => e.kind() != std::io::ErrorKind::NotFound,
    }
}

/// A relic5-push from before one of these lists, which would send what is to stay: the one that this import runs, or
/// one on PATH. relic-extract may start that one itself, when it is done (its `after` hook).
fn too_old(push: &str, path: &str, list: &str) -> Option<String> {
    std::iter::once(push.to_string())
        .chain(path.split(':').map(|d| format!("{d}/relic5-push")))
        .find(|p| std::fs::read(p).is_ok_and(|s| !String::from_utf8_lossy(&s).contains(list)))
}

/// With only-folders relic-scan reads nothing else: the folders with their transcripts, as relic5-push finds them. It says why when it cannot.
fn to_read(rc: i32, out: &str) -> Result<Vec<String>, String> {
    let there: Vec<String> = out.lines().filter(|l| l.starts_with('/')).map(String::from).collect();
    match (rc, there.is_empty()) {
        (0, false) => Ok(there),
        (0, true) => Err("only-folders names nothing to read".into()),
        _ => Err(out.trim().lines().last().unwrap_or("relic5-push --folders said nothing").to_string()),
    }
}

fn fmt(c: &[Option<i64>]) -> String {
    STREAMS.iter().zip(c).map(|(s, n)| format!("{s}|{}", n.map(|n| n.to_string()).unwrap_or("?".into()))).collect::<Vec<_>>().join(" ")
}

/// Put a check's verdict beside this machine's parts on the hub, in relic5-push's folder: over ssh, or as a plain file
/// when the hub is this machine (`here` = its home; its hub-ssh is `local`, a host ssh does not know).
fn send_verdict(here: Option<&str>, hub_ssh: &str, machine: &str, body: &str) -> Result<(), String> {
    let rel = format!("relic5/parts/{machine}/_sync.json");
    if let Some(home) = here {
        return std::fs::write(std::path::Path::new(home).join(rel), body).map_err(|e| e.to_string());
    }
    let sent = ssh(hub_ssh, &format!("cat > {rel}"))
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .and_then(|mut ch| {
            ch.stdin.take().map(|mut i| i.write_all(body.as_bytes()));
            ch.wait()
        });
    if matches!(sent, Ok(st) if st.success()) { Ok(()) } else { Err("ssh failed".into()) }
}

// ---- a hub that works off its own queue (#446) ----

/// How long a state of the hub's queue has to last before it means something. The hub looks for new parts every 10 s, and
/// its status is a remembered answer of up to 10 s; it tries a failed run again after 60 s at the earliest.
const SETTLE: f64 = 30.0;
/// How long --wait stays, for the index and the vectors together.
const LIMIT: f64 = 600.0;

/// Does this answer of /api/status say that the hub indexes by itself? An older hub has no `queue`.
fn auto(status: Option<&Value>) -> bool {
    status.is_some_and(|s| s["queue"]["auto"] == true)
}

/// Who does the rest after the push.
#[derive(Debug, PartialEq)]
enum Rest {
    Here,    // this import: index, embed, sync, as for every hub before #442
    Hub,     // the hub, and the import ends
    Watch,   // the hub, and --wait stays until it is done
}

/// `before` and `after`: the hub's status before the push and after it. Only a hub that says both times that it indexes by
/// itself is left alone with a push. There is nothing to wait for after a push that failed: the import ends with that error.
fn rest(before: Option<&Value>, after: Option<&Value>, same_hub: bool, push_rc: i32, wait: bool) -> Rest {
    if !(auto(before) && auto(after) && same_hub) {
        return Rest::Here;
    }
    if wait && push_rc == 0 { Rest::Watch } else { Rest::Hub }
}

/// Is the hub that was asked (by url) the one the push goes to (by ssh target)? They are two settings, and a push to one hub
/// must not be left to the queue of another. Not sure = no: then the import does all steps itself.
fn same_hub(url: &str, target: &str, here: bool, machine: &str, hostname: &str, hub_machine: &str) -> bool {
    if here {
        return !hub::names_another(url, machine, hostname) || hub::ssh_names(hub_machine, machine, hostname);
    }
    let origin = hub::origin(url);
    let asked = origin.split("://").nth(1).and_then(|h| h.rsplit_once(':')).map_or("", |(h, _)| h);
    let sent = target.rsplit('@').next().unwrap_or("").to_lowercase();
    // of two addresses the first number says nothing
    let address = |h: &str| h.contains(':') || h.chars().all(|c| c.is_ascii_digit() || c == '.');
    !sent.is_empty() && (sent == asked || !address(&sent) && hub::ssh_names(target, hub_machine, if address(asked) { "" } else { asked }))
}

/// What a push sends beside the month files that the hub makes tables of. Its "meta" is read as it is.
const BESIDE: [&str; 4] = ["vault", "memory", "config", "git"];

/// What went out, from relic5-push's "stream" lines.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
struct Sent {
    months: i64,   // month files
    bytes: i64,    // of these
    beside: i64,   // files of BESIDE
}

/// None when the push printed none of these lines.
fn sent(push_out: &str) -> Option<Sent> {
    let mut all: Option<Sent> = None;
    for line in push_out.lines() {
        let w: Vec<&str> = line.split_whitespace().collect();
        if let ["stream", s, files, bytes] = w[..] {
            let n = |x: &str, key: &str| x.strip_prefix(key).and_then(|v| v.parse::<i64>().ok());
            let (Some(f), Some(b)) = (n(files, "files="), n(bytes, "sent=")) else { continue };
            let a = all.get_or_insert_default();
            if STREAMS.contains(&s) {
                (a.months, a.bytes) = (a.months + f, a.bytes + b);
            } else if BESIDE.contains(&s) {
                a.beside += f;
            }
        }
    }
    all
}

/// The hub's rows of one machine, per stream.
fn rows(status: Option<&Value>, machine: &str) -> Vec<Option<i64>> {
    STREAMS.iter().map(|s| status.and_then(|st| st["machines"][machine][s]["rows"].as_i64())).collect()
}

/// pushed <= hub <= now, for every stream. `now` costs a run of relic-extract, so it is asked only when the rest is right.
fn agree(pushed: &[Option<i64>], hub: &[Option<i64>], now: impl FnOnce() -> Vec<Option<i64>>) -> bool {
    pushed.iter().zip(hub).all(|(p, g)| matches!((p, g), (Some(p), Some(g)) if p <= g))
        && hub.iter().zip(now()).all(|(g, w)| matches!((g, w), (Some(g), Some(w)) if *g <= w))
}

/// How many of this machine's texts have no vector. The hub counts them per machine at the end of every index and of every
/// vector table; `queue.embed.pending` is the sum over all machines, where another one's push may keep us waiting.
fn no_vector(status: &Value, machine: &str) -> Option<i64> {
    let all = status["queue"]["embed"]["pending"].as_i64();
    let mine: Vec<i64> = status["watermarks"]["vectors"]["models"].as_object()
        .map(|m| m.values().filter_map(|v| v[machine]["pending"].as_i64()).collect()).unwrap_or_default();
    if all == Some(0) || mine.is_empty() { all } else { Some(mine.iter().sum()) }
}

/// Is there nothing that the hub still has to index? `also`: notes and the like, which have no month.
fn nothing_waits(q: &Value) -> bool {
    let none = |k: &str| q[k].as_array().is_none_or(|a| a.is_empty());
    q["months"].is_array() && none("months") && none("also")
}

/// Does an index run on the hub, by its own loop or by somebody's hand?
fn indexing(s: &Value) -> bool {
    s["queue"]["index"]["running"] == true || s["jobs"]["running"].as_array().is_some_and(|j| j.iter().any(|j| j["verb"] == "index"))
}

/// How waiting for the hub ends.
#[derive(Debug, PartialEq)]
enum End {
    Done,
    Lost,             // it runs, and works off no queue any more
    Failed(String),   // in the hub's own words where it has some
}

/// Seconds since something began to be so; 0 when it is not so now.
fn since(began: &mut Option<f64>, so: bool, t: f64) -> f64 {
    if !so {
        *began = None;
    }
    if so { t - *began.get_or_insert(t) } else { 0.0 }
}

/// What --wait remembers of the answers, for one lane of the queue. An answer may be older than the push, so what it says
/// counts once a later one differs, or once it has lasted for SETTLE seconds with nothing running.
struct Watch {
    last: Value,            // the lane's last run when the push was done
    first: Option<Value>,   // the first answer
    behind: bool,           // an answer lacked this push
    quiet: Option<f64>,     // since when nothing runs
}

impl Watch {
    fn new(lane: &str, status: Option<&Value>) -> Watch {
        Watch { last: status.map_or(Value::Null, |s| s["queue"][lane]["last"]["at"].clone()), first: None, behind: false, quiet: None }
    }

    /// Has the hub's index this push? The counts say so (`agree`), but the hub writes them at the beginning of a run and the
    /// search tables after it: so only when nothing runs. Counts that agree from the start prove nothing when files went out
    /// (`went`): rows may have changed and not their number, and nobody counts notes here.
    fn index(&mut self, t: f64, status: Option<&Value>, agree: bool, went: bool) -> Option<End> {
        let Some(s) = status else {
            self.quiet = None;
            return None;
        };
        let q = &s["queue"]["index"];
        self.behind |= !agree;
        let running = indexing(s);
        let settled = since(&mut self.quiet, !running, t) >= SETTLE;
        if running {
            return None;
        }
        if let Some(e) = q["error"].as_str() {   // maybe of a run before this push: the next one takes it back or says it again
            return settled.then(|| End::Failed(e.into()));
        }
        if agree {
            return (self.behind || !went || settled).then_some(End::Done);
        }
        // it has nothing left to do and still counts otherwise: waiting changes nothing, the sync says what is off. That it ran
        // is not enough: what came while it ran waits for the next run
        (settled && nothing_waits(q)).then_some(End::Done)
    }

    /// Have the texts of this push their vectors? Asked after the index, which counts anew what has none (no_vector): from the
    /// second answer on that count is from after it. The vector table is the last thing a run writes, so only when nothing runs.
    fn embed(&mut self, t: f64, status: Option<&Value>, machine: &str) -> Option<End> {
        let Some(s) = status else {
            self.quiet = None;
            return None;
        };
        let later = self.first.get_or_insert_with(|| s.clone()) != s;
        let q = &s["queue"]["embed"];
        let running = q["running"] == true || indexing(s);
        let settled = since(&mut self.quiet, !running, t) >= SETTLE;
        let left = no_vector(s, machine);
        if running || !settled && left != Some(0) {
            return None;
        }
        if left == Some(0) {   // an error that stands here is about somebody else's texts
            return (later || q["last"]["at"] != self.last).then_some(End::Done);
        }
        if let Some(e) = q["error"].as_str() {
            return Some(End::Failed(e.into()));
        }
        if q["last"]["at"] != self.last {   // it ran and is at rest: what it left it passed over, and the box says how many
            return Some(End::Done);
        }
        q["embedder"].is_null().then(|| End::Failed(format!("the hub has no embedder: {}", waiting(Some(s), "embed"))))
    }
}

/// What a lane still has to do, for a person.
fn waiting(status: Option<&Value>, lane: &str) -> String {
    let Some(s) = status else { return "it does not answer".into() };
    let q = &s["queue"][lane];
    if let Some(e) = q["error"].as_str().or(q["held"].as_str()) {   // held: too little memory is free
        return e.into();
    }
    if lane == "embed" {
        return format!("{} texts wait for a vector", commas(&q["pending"]));
    }
    let months: Vec<&str> = ["months", "also"].iter().filter_map(|k| q[k].as_array()).flatten().filter_map(|x| x.as_str()).collect();
    match q["running"] == true {
        true => "its index is still running".into(),
        false => format!("no index of {} yet", if months.is_empty() { "this push".into() } else { months.join(", ") }),
    }
}

/// Ask until `look` knows how it ends. `ask` gives the seconds since the push and the hub's answer, None when there was none.
fn follow(lane: &str, mut ask: impl FnMut() -> (f64, Option<Value>), mut look: impl FnMut(f64, Option<&Value>) -> Option<End>) -> End {
    let mut off = None;
    loop {
        let (t, status) = ask();
        let on = auto(status.as_ref());
        // a hub that has just started again says `auto` a little later, and one that starts does not answer
        if since(&mut off, status.is_some() && !on, t) >= SETTLE {
            return End::Lost;
        }
        if let Some(end) = look(t, status.as_ref().filter(|_| on)) {
            return end;
        }
        if t >= LIMIT {
            return End::Failed(format!("the hub is not done after {} minutes: {}", LIMIT / 60.0, waiting(status.as_ref(), lane)));
        }
    }
}

/// What a push took along, in words.
fn pushed_what(went: Option<Sent>) -> String {
    let files = |n: i64, of: &str| format!("{n} {of}file{}", if n == 1 { "" } else { "s" });
    match went {
        Some(Sent { months: 0, beside: 0, .. }) => "nothing new to push".to_string(),
        Some(Sent { months: 0, beside, .. }) => format!("pushed {} of notes, settings and git history", files(beside, "")),
        Some(Sent { months, bytes, .. }) => format!("pushed {}, {:.1} MB", files(months, "month "), bytes as f64 / 1e6),
        None => "pushed".into(),
    }
}

const OTHER: &str = "another import runs on this machine, and the next one sends";

/// All that a lazy import says, in its timer's log.
fn one_line(cut: &str, went: Option<Sent>, failed: &[String], sk: Option<&Skipped>, not_read: Option<&str>, total: &str) -> String {
    let mut parts = if failed.is_empty() { vec![cut.to_string(), pushed_what(went)] } else { failed.to_vec() };
    parts.extend(sk.map(stays));
    parts.extend(not_read.map(String::from));
    parts.push(format!("total {total}"));
    parts.join(" · ")
}

/// What the box says of an import that ends at the push. Its sync is never "OK": the counts can agree only after the index.
/// `rest`: nothing waits on the hub, from before either.
fn queued(cut: &str, went: Option<Sent>, rest: bool, push_rc: i32, total: &str) -> Vec<String> {
    let what = pushed_what(went);
    let (what, hub, sync) = match (push_rc, went) {
        (0, Some(Sent { months: 0, beside: 0, .. })) if rest => (what, "nothing new for the hub to index".to_string(), "queued"),
        (0, _) => (what, "the hub indexes it now".into(), "queued"),
        (rc, _) => (format!("push FAILED rc={rc}"), "the hub indexes only what arrived: run it again".into(), "not checked"),
    };
    vec![format!("{cut} · {what}"), hub, format!("sync {sync} · total {total}")]
}

/// The hub by its own name (hub_machine), else the host in its url.
fn hub_name(status: Option<&Value>, url: &str) -> String {
    status.and_then(|s| s["hub_machine"].as_str().map(String::from)).unwrap_or_else(|| {
        url.split("://").nth(1).unwrap_or(url).split([':', '/']).next().unwrap_or("").split('.').next().unwrap_or("").to_string()
    })
}

fn draw(lines: &[String], ok: bool) {
    let title = " ▓▒░ RELIC5·IMPORT ░▒▓ ";
    let width = |s: &str| s.chars().count();
    let w = lines.iter().map(|l| width(l)).max().unwrap_or(0);
    let b = |s: &str| if ok { cyan(s) } else { amber(s) };
    println!("{}{}{}", b("╭─"), bold(&pink(title)), b(&format!("{}╮", "─".repeat(w + 1 - width(title).min(w + 1)))));
    for l in lines {
        println!("{} {l}{} {}", b("│"), " ".repeat(w - width(l)), b("│"));
    }
    println!("{}", b(&format!("╰{}╯", "─".repeat(w + 2))));
}

/// This machine's name for the hub, or how to give it one. Never a guess: the hub files the rows under it.
pub fn machine() -> Result<String, String> {
    let file = format!("{}/.config/relic5/machine", std::env::var("HOME").unwrap_or_default());
    std::env::var("RELIC5_MACHINE").ok().filter(|m| !m.is_empty())
        .or_else(|| std::fs::read_to_string(&file).ok().map(|s| s.trim().to_string()).filter(|m| !m.is_empty()))
        .ok_or_else(|| format!("name this machine once: echo m5 > {file}   (or set RELIC5_MACHINE)"))
}

/// One of the hub's scripts, relic5-push or relic5-fetch: beside the core's checkout (bin/), else on PATH.
/// RELIC5_PUSH_BIN names the push, and the other is looked for beside that one first.
pub fn script(name: &str) -> String {
    let home = std::env::var("HOME").unwrap_or_default();
    let push = std::env::var("RELIC5_PUSH_BIN").unwrap_or_default();
    let beside = push.rfind('/').map(|i| format!("{}/{name}", &push[..i])).unwrap_or_default();
    [if name == "relic5-push" { push } else { beside }, format!("/opt/Code/github.com/Soul-Brews-Studio/relic5/bin/{name}"),
        format!("{home}/relic5/app/bin/{name}"), format!("{home}/.local/bin/{name}")]
    .into_iter()
    .find(|p| !p.is_empty() && std::path::Path::new(p).is_file())
    .unwrap_or_else(|| name.into())
}

/// The first word that this command does not know. It is refused before anything is done: `--dry-run` was once passed over in
/// silence, and the import it began was a real one (#518).
fn unknown(args: &[String]) -> Option<&String> { args.iter().find(|a| !["--wait", "--lazy"].contains(&a.as_str())) }

pub fn main(args: &[String]) -> i32 {
    let is = |word: &str| args.iter().any(|a| a == word);
    // first of all (#497): also on a machine that has no name yet, and beside a word that is unknown
    if is("-h") || is("--help") {
        println!("relic5 import: one manual import to the hub (scan, extract, push, index, embed, sync). docs/IMPORT.md\n\
                  A hub that indexes by itself does the rest after the push, and the import ends there.\n  \
                  --wait   stay until that hub has indexed and embedded this push, 10 minutes at most, then check the sync\n  \
                  --lazy   for a timer: scan, extract and push, one line at the end; the hub indexes it within the hour");
        return 0;
    }
    if let Some(word) = unknown(args) {
        eprintln!("relic5 import: unknown option {word} (known: --wait, --lazy). Nothing was read and nothing was sent");
        return 2;
    }
    let (wait, lazy) = (is("--wait"), is("--lazy"));
    if wait && lazy {
        eprintln!("relic5 import: --lazy waits for nothing, so not together with --wait. Nothing was read and nothing was sent");
        return 2;
    }
    let home = std::env::var("HOME").unwrap_or_default();
    let machine = match machine() {
        Ok(m) => m,
        Err(how) => {
            eprintln!("{how}");
            return 2;
        }
    };
    let path = [format!("{home}/.local/bin"), format!("{home}/.cargo/bin"), "/opt/homebrew/bin".into(), "/usr/local/bin".into(),
        "/usr/bin".into(), "/bin".into(), std::env::var("PATH").unwrap_or_default()]
    .join(":");
    let log = std::env::var("RELIC_CHAIN_LOG").unwrap_or_else(|_| {
        if cfg!(target_os = "macos") { format!("{home}/Library/Logs/relic-chain.log") } else { format!("{home}/.local/state/relic-chain.log") }
    });
    let mut c = Ctx { machine: machine.clone(), log, fails: 0, path, hub_ssh: String::new(), lazy, failed: vec![] };
    let push = script("relic5-push");
    let hub_url = hub::url();
    // one place names the hub for the push and the index: RELIC5_HUB_SSH or ~/.config/relic5/hub-ssh. No default.
    let Some(hub_ssh) = hub::hub_ssh() else {
        eprintln!("relic5 import: no hub ssh target. Write it (user@host, or 'local' on the hub itself) to {}", hub::hub_ssh_file());
        return 2;
    };
    if hub_url.is_empty() && !lazy {   // the sync check at the end asks the hub what it holds
        eprintln!("relic5 import: {}", hub::no_hub());
        return 2;
    }
    let hostname = run({ let mut x = Command::new("hostname"); x.arg("-s"); x }).1.trim().to_string();
    let hub_here = hub::ssh_is_here(&hub_ssh, &machine, &hostname, &hub::account());
    c.hub_ssh = if hub_here { "local".into() } else { hub_ssh.clone() };
    let mut only = false;
    for (name, var) in LISTS {
        let named = std::env::var(var).ok().filter(|f| !f.is_empty());
        let list = named.clone().unwrap_or_else(|| format!("{home}/.config/relic5/{name}"));
        if named.is_none() && !has_list(name, &list) {
            continue;
        }
        if let Some(p) = too_old(&push, &c.path, name) {
            eprintln!("relic5 import: {p} is too old to know the list {list}: it would send what is to stay. Update it (docs/IMPORT.md) or take it away; nothing was sent");
            return 2;
        }
        only |= name == ONLY;
    }
    let mut folders = vec![];
    if only {
        let (rc, out) = c.run({ let mut x = c.cmd(&push); x.arg("--folders"); x });
        match to_read(rc, &out) {
            Ok(there) => folders = there,
            Err(why) => {
                eprintln!("relic5 import: {why}");
                return 2;
            }
        }
    }
    // One import at a time, now that a timer may start one (#527): the next lazy one sends too, and a person's waits for the one that runs.
    // Where no lock can be made, the locks of the scan, the cut and the push do, as before
    let alone = link::state("import.lock").and_then(File::create).ok();
    if let Some(Err(TryLockError::WouldBlock)) = alone.as_ref().map(File::try_lock) {
        if lazy {
            println!("{} relic5 import --lazy: {OTHER}", stamp());
            return 0;
        }
        println!("{}", grey("another import runs on this machine: this one begins when it is through"));
        let _ = alone.as_ref().map(File::lock);
    }
    let t0 = Instant::now();
    let start_epoch = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);

    if !lazy {
        println!("{}", grey(&format!("{} relic5 import ({machine} -> {hub_url})", stamp())));
    }
    // the log keeps relic-chain's line format, so `relic-scan ops` reads a manual import as a pass (relic4-scan)
    c.log(&format!("{} chain start ({machine})", stamp()));

    // 1. relic-scan draws itself on the terminal. It does not go where macOS would first ask a person
    let (texts, not_read) = guarded::leave_out(&home, &guarded::unasked());
    let not_read = (!not_read.is_empty()).then(|| format!("not read: {}. macOS would first ask on the screen (docs/IMPORT.md)", not_read.join(", ")));
    let mut scan = c.cmd("relic-scan");
    scan.arg("run").args(texts.iter().flat_map(|t| ["--exclude", t.as_str()])).args(folders.iter().flat_map(|f| ["--only", f.as_str()]));
    let (scan_rc, scan_out) = if lazy { c.run(scan) } else { (scan.status().map(|s| s.code().unwrap_or(1)).unwrap_or(127), String::new()) };
    // what a lazy import does when somebody's relic-scan, relic-extract or relic5-push is at work: nothing is lost, the next one sends it
    let leave = |c: &Ctx| {
        c.log(&format!("{OTHER}\n{} chain end", stamp()));
        println!("{} relic5 import --lazy: {OTHER}", stamp());
        0
    };
    if lazy && at_work(scan_rc, &scan_out) {
        return leave(&c);
    }
    if scan_rc != 0 {
        c.fails += 1;
        c.failed.push(format!("scan FAILED rc={scan_rc}: {}", scan_out.trim().lines().last().unwrap_or("")));
    }
    // its summary: one JSON line per run in _scans.jsonl (job "index"; dry runs carry another job)
    let scan: Option<Value> = std::fs::read_to_string(format!("{home}/.relic-scan/_scans.jsonl")).ok().and_then(|t| {
        t.lines()
            .filter_map(|l| serde_json::from_str::<Value>(l).ok())
            .filter(|j| j["job"] == "index" && j["at"].as_u64().unwrap_or(0) + 1 >= start_epoch)
            .last()
    });
    let scan_line = match &scan {
        Some(j) => format!(
            "scan {:.1}s · new {} · grown {} · rewritten {} · gone {} · {} sessions · {} rows",
            j["scan_secs"].as_f64().unwrap_or(0.0), j["new"], j["grown"], j["rewritten"], j["gone"], commas(&j["sessions"]), commas(&j["rows"])
        ),
        None => format!("scan rc={scan_rc}: no summary line from this run"),
    };
    if let Some(j) = &scan {
        c.log(&format!("run: {scan_line}\nrun: done in {:.1}s", j["secs"].as_f64().unwrap_or(0.0)));
    }
    if let Some(l) = &not_read {
        c.log(l);
    }
    if !lazy {
        println!();
    }

    // 2. extract, 3. push once and have the hub index it, 4. embed what has no vector yet (AC power only)
    let (ex_rc, ex) = c.stage("extract", |c| c.run({ let mut x = c.cmd("relic-extract"); x.arg("run"); x }));
    if lazy && at_work(ex_rc, &ex) {
        return leave(&c);
    }
    let cut = ex.lines().filter_map(|l| l.find(" part(s) cut").map(|i| (l, i))).last().map(|(l, _)| {
        // "3 part(s) cut in 4.7s · 338,865 chunks"
        let start = l.find(|ch: char| ch.is_ascii_digit()).unwrap_or(0);
        let l = &l[start..];
        let mut parts = l.split(" · ");
        format!("{} · {}", parts.next().unwrap_or(""), parts.next().unwrap_or("")).trim_end_matches(" · ").to_string()
    }).unwrap_or_else(|| "0 parts cut".into());
    // what this push carries: the sync below waits for the hub to hold at least this much
    let cut_here = mine(&c);
    // Does the hub do the rest by itself? Asked before the push and after it, for its loop may be gone in between. The status
    // is a remembered answer: the first question makes the hub renew it, so the second gets one that is hardly older than the
    // push. The memory goes with the server, so one that came back without its loop does not say `auto` from before.
    // A lazy import asks nobody, so it needs no token: it has only to know that a hub on this very machine has not moved away.
    let before = if lazy && !hub_here { None } else { hub::peek("/api/status", 20) };
    // `local` was right until the hub moved into an account of its own on this machine: it does not read our store (#500)
    if let Some(theirs) = before.as_ref().filter(|_| hub_here && hub::is_here()).and_then(|s| s["home"].as_str()).filter(|r| hub::of_another(r)) {
        let why = format!("the hub at {hub_url} runs in another account of this machine (its store is {theirs}), and hub-ssh says {hub_ssh}. Write <that account>@{hostname} \
                           into {}; nothing was sent", hub::hub_ssh_file());
        c.log(&format!("{} push FAILED: {why}\n{} chain end", stamp(), stamp()));
        eprintln!("relic5 import: {why}");
        return 2;
    }
    // the hub may leave a lazy push for an hour. An import that a person started is never one
    let (push_rc, push_out) = c.stage("push", |c| c.run({
        let mut x = c.cmd(&push);
        if lazy { x.env("RELIC5_PUSH_LAZY", "1") } else { x.env_remove("RELIC5_PUSH_LAZY") };
        x
    }));
    drop(alone);   // the rest is about the hub
    if lazy && at_work(push_rc, &push_out) {
        return leave(&c);
    }
    let sk = skipped(&push_out);
    let pushed = without(cut_here, sk.as_ref());
    let went = sent(&push_out);
    if lazy {
        c.log(&format!("{} chain end\n{} SYNC {}  {}", stamp(), stamp(), if push_rc == 0 { "queued" } else { "not checked, the push failed" }, fmt(&pushed)));
        println!("{} relic5 import --lazy: {}", stamp(), one_line(&cut, went, &c.failed, sk.as_ref(), not_read.as_deref(), &secs(t0)));
        return if c.fails > 0 { 1 } else { 0 };
    }
    // the hub's index command. RELIC5_HUB_INDEX wins (run over ssh, as before). Without it: when this machine IS the
    // hub (hub-ssh names it, or the hub's /api/status names it as hub_machine), index here with the core, no ssh
    // (root: RELIC5_ROOT, else the hub's own answer, else ~/relic5); otherwise the
    // hub's own checkout over ssh. (2026-12-18: the hub on m5 imported itself, and the ssh default ran the path of
    // another Mac's checkout there: rc=127.) A store of another account here is not ours to index (#500).
    let st = hub::peek("/api/status", 20);
    let local_root = format!("{home}/relic5");
    let plan = index_plan(
        std::env::var("RELIC5_HUB_INDEX").ok(),
        if hub_here { Some(machine.as_str()) } else { st.as_ref().and_then(|s| s["hub_machine"].as_str()) },
        &machine,
        std::env::var("RELIC5_ROOT").ok().as_deref().or(st.as_ref().and_then(|s| s["home"].as_str()).filter(|r| !hub::of_another(r))).or(if hub_here { Some(local_root.as_str()) } else { None }),
        crate::core::find().as_deref().and_then(|p| p.to_str()),
    );
    let index_where = match &plan { IndexPlan::Local(..) => "here".to_string(), IndexPlan::Ssh(_) => hub_ssh.clone() };
    let index_myself = |c: &Ctx| run(match &plan {
        IndexPlan::Local(core, root) => { let mut x = c.cmd(core); x.args(["index", "--root", root, "--wait"]); x }
        IndexPlan::Ssh(cmd) => ssh(&hub_ssh, cmd),
    });
    let same = same_hub(&hub_url, &hub_ssh, hub_here, &machine, &hostname, st.as_ref().and_then(|s| s["hub_machine"].as_str()).unwrap_or(""));
    if !same && auto(st.as_ref()) {
        let why = format!("the hub at {hub_url} indexes by itself, but the push went to {hub_ssh}, which may be another one: all steps from here");
        println!("  {}", grey(&why));
        c.log(&why);
    }
    let next = rest(before.as_ref(), st.as_ref(), same, push_rc, wait);
    if next == Rest::Hub {
        // relic5-push sends the log's newest "SYNC OK" or "SYNC MISMATCH" to the hub: "queued" is no check, so it passes it over
        c.log(&format!("{} chain end\n{} SYNC {}  {}", stamp(), stamp(), if push_rc == 0 { "queued" } else { "not checked, the push failed" }, fmt(&pushed)));
        let n = |i: usize| pushed[i].map_or("?".into(), |n| commas(&n.into()));
        let to = hub_name(st.as_ref(), &hub_url);
        let mut lines = vec![format!("{machine} -> hub {to}: text {} · thinking {} · tools {}", n(0), n(1), n(2)), scan_line];
        lines.extend(queued(&cut, went, st.as_ref().is_some_and(|s| nothing_waits(&s["queue"]["index"])), push_rc, &secs(t0)));
        lines.push(format!("▸ relic5 search …   ▸ {hub_url}"));
        if let Some(s) = &sk {
            lines.insert(3, stays(s));
        }
        lines.splice(2..2, not_read);
        draw(&lines, c.fails == 0);
        return if c.fails > 0 { 1 } else { 0 };
    }
    // --wait: both stages ask the hub every 2 s
    let mut by_hub = next == Rest::Watch;
    let after_push = Instant::now();
    let mut asked: Option<Value> = None;
    let mut ask = || {
        std::thread::sleep(Duration::from_secs(2));
        asked = hub::peek("/api/status", 20);
        (after_push.elapsed().as_secs_f64(), asked.clone())
    };
    let (index_rc, index_out) = c.stage("index", |c| {
        if !by_hub {
            return index_myself(c);
        }
        let mut w = Watch::new("index", st.as_ref());
        match follow("index", &mut ask, |t, s| {
            w.index(t, s, agree(&pushed, &rows(s, &machine), || without(mine(c), sk.as_ref())), went.is_none_or(|s| s.months + s.beside > 0))
        }) {
            End::Done => (0, String::new()),
            End::Failed(why) => (1, why),
            End::Lost => {   // its loop is gone: this import has to index what it pushed
                by_hub = false;
                index_myself(c)
            }
        }
    });
    if index_rc != 0 {
        c.log(&format!("{} index FAILED rc={index_rc} on {}: {}", stamp(), if by_hub { &hub_url } else { &index_where }, index_out.lines().last().unwrap_or("").trim()));
    }
    let on_ac = !by_hub && run({ let mut x = Command::new("pmset"); x.args(["-g", "batt"]); x }).1.contains("AC Power");
    let mut emb = "embed skipped (battery)".to_string();
    let mut hub_said = (index_rc != 0 && by_hub).then_some(index_out);
    if by_hub && index_rc != 0 {
        emb = "embed not checked".into();
    } else if by_hub {
        let mut w = Watch::new("embed", st.as_ref());
        let (rc, out) = c.stage("embed", |_| match follow("embed", &mut ask, |t, s| w.embed(t, s, &machine)) {
            End::Done => (0, String::new()),
            End::Failed(why) => (1, why),
            End::Lost => (1, "the hub does not embed by itself any more".into()),
        });
        emb = match asked.as_ref().and_then(|s| no_vector(s, &machine)) {
            _ if rc != 0 => format!("embed FAILED rc={rc}"),
            Some(n) if n > 0 => format!("embedded by the hub, but {} texts still have no vector", commas(&n.into())),
            _ => "embedded by the hub".into(),
        };
        hub_said = (rc != 0).then_some(out);
    } else if on_ac && crate::core::find().is_some() {
        let core = crate::core::find().unwrap();
        let (rc, out) = c.stage("embed", |c| run({ let mut x = c.cmd(core.to_str().unwrap_or("relic5-core")); x.args(["embed", "--limit", "20000"]); x }));
        emb = embedded(rc, &out);
    } else if !on_ac && !cfg!(target_os = "macos") {
        emb = "embed skipped (not a Mac)".into();
    }
    c.log(&format!("{} chain end", stamp()));

    // 5. sync: the hub against this machine, until they agree (the hub may still be indexing). Another pass may run
    // beside this one and cut more after this push, so "agree" is a range per stream: pushed <= hub <= now.
    let mut want: Vec<Option<i64>> = vec![None; 3];
    let mut got: Vec<Option<i64>> = vec![None; 3];
    let mut status: Option<Value> = None;
    let m2 = machine.clone();
    let tries = if by_hub && index_rc != 0 { 1 } else { 18 };   // it was waited for already
    let (sync_rc, _) = c.stage("sync", |c| {
        for i in 0..tries {
            if i > 0 {
                std::thread::sleep(Duration::from_secs(10));
            }
            want = without(mine(c), sk.as_ref());
            status = hub::peek("/api/status", 20);
            got = rows(status.as_ref(), &m2);
            if agree(&pushed, &got, || want.clone()) {
                return (0, String::new());
            }
        }
        (1, format!("{m2}: {}  hub: {}", fmt(&want), if status.is_some() { fmt(&got) } else { "unreachable".into() }))
    });
    let verdict = if sync_rc == 0 {
        format!("{} SYNC OK  {}", stamp(), fmt(&got))
    } else {
        format!("{} SYNC MISMATCH  {machine}: {}  hub: {}", stamp(), fmt(&want), fmt(&got))
    };
    c.log(&verdict);
    // the hub's Sync card reads parts/<machine>/_sync.json, which relic5-push fills from the log's newest SYNC line.
    // This verdict comes after the push, and with no loop there is no next pass to carry it (2026-10-26: the hub
    // showed an 08:09 MISMATCH after the 08:17 OK), so send it now, in relic5-push's shape.
    let line: String = verdict.chars().filter(|ch| *ch != '"' && *ch != '\\').collect();
    let body = format!("{{\"line\": \"{line}\", \"log\": \"{}\"}}\n", c.log.replace(['"', '\\'], ""));
    if let Err(why) = send_verdict(hub_here.then_some(home.as_str()), &hub_ssh, &machine, &body) {
        c.log(&format!("sync verdict not sent to the hub ({why}); the next push carries it"));
    }

    // the box
    let last = hub::peek("/api/status", 10);
    let f = last.as_ref().map(|s| s["freshness"]["machines"][&machine].clone()).unwrap_or(Value::Null);
    let hub_name = hub_name(last.as_ref(), &hub_url);
    let n = |i: usize| commas(&Value::from(got[i].unwrap_or(0)));
    let sx = |v: &Value| v.as_str().map(String::from).unwrap_or_else(|| v.to_string());
    let mut lines = vec![
        format!("hub {hub_name} · {machine}: text {} · thinking {} · tools {}", n(0), n(1), n(2)),
        scan_line,
        format!("{cut} · {emb}"),
        format!(
            "pushed {} · newest {} UTC · lag {}s",
            crate::py::mid(&sx(&f["pushed_at"]), 11, 19),
            head(&sx(&f["newest_ts"]), 19).replace('T', " "),
            sx(&f["lag_s"])
        ),
        format!("{} · total {}", if sync_rc == 0 { "sync OK".to_string() } else { format!("sync MISMATCH: {machine} {}", fmt(&want)) }, secs(t0)),
        format!("▸ relic5 search …   ▸ {hub_url}"),
    ];
    if let Some(s) = &sk {
        lines.insert(3, stays(s));
    }
    if let Some(why) = &hub_said {
        lines.insert(3, format!("hub: {}", head(why.trim().lines().last().unwrap_or(""), 120)));
    }
    lines.splice(2..2, not_read);
    draw(&lines, c.fails == 0 && sync_rc == 0);
    if c.fails > 0 { 1 } else { sync_rc }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_word_it_does_not_know_is_refused() {   // before anything is read or sent
        let args = |s: &str| s.split_whitespace().map(String::from).collect::<Vec<_>>();
        for known in ["", "--wait", "--lazy"] {
            assert_eq!(unknown(&args(known)), None, "{known}");
        }
        for (typed, bad) in [("--dry-run", "--dry-run"), ("--wait -n", "-n"), ("--waits", "--waits"), ("--wait=5", "--wait=5"), ("--wait now", "now")] {
            assert_eq!(unknown(&args(typed)).map(String::as_str), Some(bad), "{typed}");
            assert_eq!(main(&args(typed)), 2, "{typed}");
        }
        assert_eq!(main(&args("--dry-run --help")), 0);   // the help, and nothing else
        assert_eq!(main(&args("--lazy --wait")), 2);   // one that nobody waits for, and one that waits
    }

    #[test]
    fn what_stands_still_is_stopped_with_all_that_it_began() {
        let sh = |line: &str| { let mut c = Command::new("sh"); c.args(["-c", line]); c };
        assert_eq!(run_for(Duration::from_secs(20), sh("echo out; echo err >&2; exit 3")), (3, "out\nerr\n".into()));
        let t = Instant::now();
        let (rc, out) = run_for(Duration::from_millis(700), sh("echo begun; sleep 60 & echo $!; wait"));
        assert!(rc == 124 && t.elapsed() < Duration::from_secs(4), "{rc} {out}");
        let l: Vec<&str> = out.lines().collect();
        assert!(l[0] == "begun" && l[2].starts_with("it had not ended after "), "{out}");
        assert!(!sh(&format!("kill -0 {}", l[1])).stderr(Stdio::null()).status().unwrap().success(), "{out}");   // the one it had begun is gone too
        let (rc, _) = run_for(Duration::from_millis(300), sh("trap '' TERM; while :; do sleep 0.1; done"));      // one that does not listen
        assert_eq!(rc, 124);
        assert_eq!(run_for(Duration::from_secs(1), Command::new("/no/such/program")).0, 127);
    }

    #[test]
    fn an_import_beside_ours_is_no_failure() {   // the words of relic-scan 26.12.24 and relic-extract
        for (rc, out, want) in [
            (1, "relic-scan: another relic-scan is writing /Users/x/.relic-scan (wait for it, or use another --out)", true),
            (1, "✗ another relic-extract run holds /Users/x/.relic-extract/.lock — wait for it", true),
            (75, "relic-extract is running; push later", true),
            (0, "another relic-scan is writing", false),
            (1, "relic-scan: no space left on device", false),
            (127, "No such file or directory (os error 2)", false),
        ] {
            assert_eq!(at_work(rc, out), want, "{out}");
        }
    }

    #[test]
    fn a_lazy_import_says_one_line() {
        let went = Some(Sent { months: 2, bytes: 1_300_000, beside: 1 });
        assert_eq!(one_line("2 part(s) cut in 0.4s", went, &[], None, None, "9.1s"), "2 part(s) cut in 0.4s · pushed 2 month files, 1.3 MB · total 9.1s");
        let sk = Skipped { sessions: 1, rows: vec![1, 0, 2], unmatched: 0, forks: 0, plans: 0, unclear: 0 };
        let said = one_line("0 parts cut", None, &["push FAILED rc=1: cannot reach me@hub: ssh: timed out".into()], Some(&sk), Some("not read: ~/Desktop"), "10.0s");
        assert_eq!(said, "push FAILED rc=1: cannot reach me@hub: ssh: timed out · skip list: 1 sessions, 3 rows stay on this machine · not read: ~/Desktop · total 10.0s");
    }

    #[test]
    fn a_failed_embed_is_not_nothing_new() {
        assert_eq!(embedded(0, "embed policy: increment 25: ane\nembed: 25 chunks on ane in 2s -> relic5/vectors/x.parquet\n"), "embedded 25 chunks on ane in 2s");
        assert_eq!(embedded(0, ""), "embed: nothing new");
        assert_eq!(embedded(1, "embed policy: increment 10: ane\nrelic5 embed: the ANE service does not answer\n"), "embed FAILED rc=1");
    }

    #[test]
    fn index_runs_here_when_this_machine_is_the_hub() {
        let p = index_plan(None, Some("m5"), "m5", Some("/Users/beta/relic5"), Some("/x/relic5-core"));
        assert_eq!(p, IndexPlan::Local("/x/relic5-core".into(), "/Users/beta/relic5".into()));
    }

    #[test]
    fn index_goes_over_ssh_otherwise() {
        let ssh = IndexPlan::Ssh(HUB_INDEX_DEFAULT.into());
        assert_eq!(index_plan(None, Some("white"), "m5", Some("/home/nat/relic5"), Some("/x/core")), ssh);   // another machine is the hub
        assert_eq!(index_plan(None, None, "m5", None, Some("/x/core")), ssh);                                // hub did not answer
        assert_eq!(index_plan(None, Some("m5"), "m5", Some("/r"), None), ssh);                               // no core here
        assert_eq!(index_plan(None, Some("m5"), "m5", Some("s3://bucket/relic5"), Some("/x/core")), ssh);    // a store this path cannot name
        assert_eq!(index_plan(None, Some("m5"), "m5", None, Some("/x/core")), ssh);                          // a store of another account (of_another)
    }

    #[test]
    fn on_the_hub_itself_the_verdict_is_written_not_sent_over_ssh() {
        let home = std::env::temp_dir().join(format!("relic5-verdict-{}", std::process::id())).to_string_lossy().to_string();
        let dir = std::path::Path::new(&home).join("relic5/parts/m5");
        assert!(send_verdict(Some(&home), "local", "m5", "x").is_err());   // no push made the folder: said, not hidden
        std::fs::create_dir_all(&dir).unwrap();
        assert_eq!(send_verdict(Some(&home), "local", "m5", "{\"line\": \"SYNC OK\"}\n"), Ok(()));
        assert_eq!(std::fs::read_to_string(dir.join("_sync.json")).unwrap(), "{\"line\": \"SYNC OK\"}\n");
        std::fs::remove_dir_all(&home).unwrap();
    }

    #[test]
    fn a_target_that_names_this_machine_and_this_account_is_here() {
        for (target, want) in [
            ("local", true),
            ("me@mini.example.ts.net", true),       // by machine name
            ("me@Big-Mac", true),                   // by hostname
            ("mini", true),                         // no account in it: ssh takes this one
            ("relic5@mini.example.ts.net", false),  // a hub in an account of its own (#500)
            ("relic5@big-mac", false),
            ("me@other.example.ts.net", false),
            ("", false),
        ] {
            assert_eq!(hub::ssh_is_here(target, "mini", "big-mac.local", "me"), want, "{target}");
        }
        assert!(hub::ssh_names("relic5@mini.example.ts.net", "mini", "big-mac") && !hub::ssh_names("", "mini", "big-mac"));
        let me = run({ let mut x = Command::new("id"); x.arg("-un"); x }).1;   // as relic5-push asks it
        assert_eq!(hub::account(), me.trim());
    }

    #[test]
    fn a_store_of_another_account() {
        let mine = std::env::temp_dir().join(format!("relic5-mine-{}", std::process::id()));
        std::fs::create_dir_all(mine.join("parts")).unwrap();
        assert!(!hub::of_another(&mine.to_string_lossy()));
        std::fs::remove_dir(mine.join("parts")).unwrap();
        // no store there says nothing: not in our folder, not in one of root's (a container's `/data` is often that here), not in a bucket
        for nobody in [&*mine.to_string_lossy(), "/", "/data-of-a-container", "s3://bucket/relic5", ""] {
            assert!(!hub::of_another(nobody), "{nobody}");
        }
        std::fs::remove_dir(&mine).unwrap();
        let me = run({ let mut x = Command::new("id"); x.arg("-u"); x }).1;
        let closed = if cfg!(target_os = "macos") { "/var/root" } else { "/root" };   // nobody but root may look into it
        assert_eq!(hub::of_another(closed), me.trim() != "0");
    }

    #[test]
    fn what_stays_here_is_not_expected_on_the_hub() {
        let out = "skip list      ids=2 unmatched=1 sessions=303 forks=0 text=3153 thinking=328 tools=15947 notes=10 readings=0\nstream text     files=1 sent=5\n";
        let mut sk = skipped(out).unwrap();
        assert_eq!(sk, Skipped { sessions: 303, rows: vec![3153, 328, 15947], unmatched: 1, forks: 0, plans: 0, unclear: 0 });
        assert_eq!(stays(&sk), "skip list: 303 sessions, 19,428 rows stay on this machine · 1 of its lines names nothing here");
        assert_eq!(without(vec![Some(4000), None, Some(15947)], Some(&sk)), vec![Some(847), None, Some(0)]);
        // no list, and an older push that says nothing of one: the counts as they are
        for none in ["skip list      none (/home/x/.config/relic5/skip-sessions)\nstream text     files=1 sent=5\n", "stream text     files=1 sent=5\n", ""] {
            assert_eq!(skipped(none), None, "{none}");
        }
        assert_eq!(without(vec![Some(1), None], None), vec![Some(1), None]);
        (sk.unmatched, sk.forks) = (0, skipped(&out.replace("forks=0", "forks=2")).unwrap().forks);
        assert_eq!(stays(&sk), "skip list: 303 sessions, 19,428 rows stay on this machine · 2 forks of one: relic5-push -n names them");
        // what goes out although it may be of one is said here too: nobody reads the push's own output after an import
        sk = skipped(&out.replace("readings=0", "readings=0 plans=1 unclear=3").replace("unmatched=1", "unmatched=0")).unwrap();
        assert_eq!(stays(&sk), "skip list: 303 sessions, 19,428 rows stay on this machine · 1 other session has a plan of one and is sent: relic5-push -n names it \
                                · 3 Codex sessions are sent, and nobody can say whether they are of one");
    }

    #[test]
    fn a_push_that_does_not_know_the_list_is_not_run() {
        let d = std::env::temp_dir().join(format!("relic5-skip-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        let f = |n: &str| d.join(n).to_string_lossy().to_string();
        let has_skip_list = |p: &str| has_list("skip-sessions", p);
        assert!(!has_skip_list(&f("list")) && !has_list(ONLY, &f("list")));
        std::fs::write(f("list"), "").unwrap();
        assert!(!has_skip_list(&f("list")) && has_list(ONLY, &f("list")));      // only what it names may go, and it names nothing
        std::fs::write(f("list"), "4c1d0e5f\n").unwrap();
        assert!(has_skip_list(&f("list")));
        std::os::unix::fs::symlink(f("gone"), f("link")).unwrap();
        assert!(has_skip_list(&f("link")) && has_skip_list(&f("list/in a file")) && has_skip_list("/dev/null"));   // nobody knows what it should have said
        for (list, _) in LISTS {
            a_push_knows(list, &d);
        }
        std::fs::remove_dir_all(&d).unwrap();
    }

    fn a_push_knows(list: &str, d: &std::path::Path) {
        let f = |n: &str| d.join(n).to_string_lossy().to_string();
        let too_old = |push: &str, path: &str| super::too_old(push, path, list);
        let _ = std::fs::remove_file(f("relic5-push"));
        // the one that is run knows it, and one on PATH does not
        let (path, old) = (format!("/nowhere:{}", d.display()), "#!/bin/sh\n# caf\u{e9}\nrsync ...\n");
        std::fs::write(f("mine"), include_str!("../../bin/relic5-push")).unwrap();
        assert_eq!((too_old(&f("mine"), "/nowhere"), too_old("relic5-push", &path)), (None, None));
        std::fs::write(f("relic5-push"), old).unwrap();
        assert_eq!((too_old(&f("mine"), &path), too_old("relic5-push", &path)), (Some(f("relic5-push")), Some(f("relic5-push"))));
        std::fs::write(f("relic5-push"), include_str!("../../bin/relic5-push")).unwrap();
        assert_eq!(too_old(&f("mine"), &path), None);
        std::fs::write(f("mine"), old).unwrap();
        assert_eq!(too_old(&f("mine"), &path), Some(f("mine")));
    }

    #[test]
    fn with_only_folders_nothing_else_is_read() {
        assert_eq!(to_read(0, "/home/x/.claude/projects/-a b\n/home/x/.codex/sessions\n"), Ok(vec!["/home/x/.claude/projects/-a b".into(), "/home/x/.codex/sessions".into()]));
        // never everything instead
        assert!(to_read(0, "").is_err() && to_read(0, "a warning\n").is_err());
        assert_eq!(to_read(2, "/home/x/y\nfolders: no folder; nothing was sent\n"), Err("folders: no folder; nothing was sent".into()));
    }

    #[test]
    fn the_setting_wins() {
        let p = index_plan(Some("my index".into()), Some("m5"), "m5", Some("/r"), Some("/x/core"));
        assert_eq!(p, IndexPlan::Ssh("my index".into()));
        assert_eq!(index_plan(Some(" ".into()), Some("m5"), "m5", Some("/r"), Some("/x/core")), IndexPlan::Local("/x/core".into(), "/r".into()));
    }

    /// An answer of /api/status: the hub's rows of m5 per stream, and m5's texts without a vector.
    fn status(rows: i64, no_vector: i64) -> Value {
        serde_json::json!({
            "hub_machine": "m6",
            "machines": {"m5": {"text": {"rows": rows}, "thinking": {"rows": 7}, "tools": {"rows": 9}}},
            "watermarks": {"vectors": {"models": {"gemma": {"m5": {"pending": no_vector}, "white": {"pending": 50}}}}},
            "queue": {"auto": true,
                      "index": {"months": ["2026-12"], "since": null, "running": false, "next_at": null,
                                "last": {"at": "2026-12-24T09:00:00Z", "seconds": 18.0, "rc": 0}, "error": null},
                      "embed": {"pending": no_vector + 50, "embedder": "m6-ane", "running": false, "next_at": null,
                                "last": {"at": "2026-12-24T09:01:00Z", "seconds": 2.0, "rc": 0, "texts": 25}, "error": null}}
        })
    }

    fn with(mut s: Value, set: &[(&str, Value)]) -> Value {
        for (at, v) in set {
            *s.pointer_mut(at).unwrap() = v.clone();
        }
        s
    }

    /// Answers 10 s apart, the last one again and again -> how it ended, and after how many seconds.
    fn play(answers: &[Option<Value>], mut look: impl FnMut(f64, Option<&Value>) -> Option<End>, lane: &str) -> (End, f64) {
        let (mut i, mut at) = (0, 0.0);
        let end = follow(lane, || {
            let a = answers[i.min(answers.len() - 1)].clone();
            (i, at) = (i + 1, i as f64 * 10.0);
            (at, a)
        }, |t, s| look(t, s));
        (end, at)
    }

    const PUSHED: [Option<i64>; 3] = [Some(105), Some(7), Some(9)];

    fn index(answers: &[Option<Value>], went: bool) -> (End, f64) {
        let mut w = Watch::new("index", answers[0].as_ref());
        play(answers, |t, s| w.index(t, s, agree(&PUSHED, &rows(s, "m5"), || PUSHED.to_vec()), went), "index")
    }

    fn embed(answers: &[Option<Value>]) -> (End, f64) {
        let mut w = Watch::new("embed", answers[0].as_ref());
        play(answers, |t, s| w.embed(t, s, "m5"), "embed")
    }

    #[test]
    fn only_a_hub_that_indexes_by_itself_is_left_alone_with_a_push() {
        let new = status(100, 0);
        let off = with(new.clone(), &[("/queue/auto", false.into())]);
        let old = serde_json::json!({"hub_machine": "m6", "machines": {}});
        let (new, off, old) = (Some(&new), Some(&off), Some(&old));
        assert_eq!(rest(new, new, true, 0, false), Rest::Hub);
        assert_eq!(rest(new, new, true, 0, true), Rest::Watch);
        for wait in [false, true] {
            // an older hub, one with RELIC5_AUTO_INDEX=0, no answer; and one that lost its loop, or only got it, during the push
            for (before, after) in [(old, old), (off, off), (None, None), (new, off), (new, old), (new, None), (off, new), (None, new)] {
                assert_eq!(rest(before, after, true, 0, wait), Rest::Here, "{before:?} {after:?}");
            }
            assert_eq!(rest(new, new, false, 0, wait), Rest::Here);   // the push went to another hub than the one that was asked
            assert_eq!(rest(new, new, true, 1, wait), Rest::Hub);     // a failed push: nothing to wait for
            assert_eq!(rest(old, old, true, 1, wait), Rest::Here);
        }
        assert!(!auto(Some(&serde_json::json!({"queue": {"auto": "false"}}))));
    }

    #[test]
    fn the_hub_that_was_asked_has_to_be_the_one_that_got_the_push() {
        let from_m5 = |url: &str, target: &str, hub_machine: &str| same_hub(url, target, false, "m5", "box", hub_machine);
        assert!(from_m5("http://m6.example.ts.net:8795", "x@m6.example.ts.net", "mini"));
        assert!(from_m5("http://127.0.0.1:18795", "x@m6", "m6"));               // a tunnel: the hub says its name
        assert!(from_m5("http://192.0.2.7:8795", "x@192.0.2.7", "mini"));
        assert!(!from_m5("http://192.0.2.7:8795", "x@192.0.2.9", "mini"));      // both begin with 192
        assert!(!from_m5("http://m6.example.ts.net:8795", "x@white.example.ts.net", "m6"));
        assert!(!from_m5("http://m6.example.ts.net:8795", "s3://bucket/relic5", "m6"));
        assert!(!from_m5("http://m6.example.ts.net:8795", "", ""));
        // the push stays on this machine
        assert!(same_hub("http://127.0.0.1:8795", "local", true, "m6", "box", "mini"));
        assert!(same_hub("http://mini.example.ts.net:8795", "local", true, "m6", "mini", "mini"));
        assert!(!same_hub("http://m5.example.ts.net:8795", "local", true, "m6", "mini", "m5"));
        // the hub in an account of its own, on the very machine that pushes: by its name, and by the address of the machine itself
        assert!(from_m5("https://m5.example.ts.net:8796", "relic5@m5.example.ts.net", "m5"));
        assert!(from_m5("http://127.0.0.1:8795", "relic5@m5.example.ts.net", "m5"));
        assert!(!from_m5("https://m5.example.ts.net:8796", "relic5@other.example.ts.net", "m5"));
    }

    #[test]
    fn what_was_pushed_is_read_from_the_push() {
        let out = "skip list      none (x)\nstream text     files=1 sent=1500000\nstream thinking files=0 sent=100\nstream tools    files=2 sent=400000\n\
                   stream meta     files=2 sent=97866\nstream git      files=9 sent=1346\n";
        assert_eq!(sent(out), Some(Sent { months: 3, bytes: 1900100, beside: 9 }));
        assert_eq!(sent("stream text     files=0 sent=80\nstream meta     files=1 sent=9\n"), Some(Sent { months: 0, bytes: 80, beside: 0 }));
        assert_eq!(sent("stream vault    files=1 sent=8\nstream memory   files=2 sent=9\nstream config   files=1 sent=9\n").map(|s| s.beside), Some(4));
        assert_eq!((sent(""), sent("cannot reach the hub\n")), (None, None));
    }

    #[test]
    fn the_short_box_says_queued_and_never_ok() {
        let some = |months, beside| Some(Sent { months, bytes: months * 633_367, beside });
        let b = |went, rc| queued("3 part(s) cut in 1.5s", went, true, rc, "7.8s").join("\n");
        let all = b(some(3, 9), 0);
        assert_eq!(all, "3 part(s) cut in 1.5s · pushed 3 month files, 1.9 MB\nthe hub indexes it now\nsync queued · total 7.8s");
        assert!(b(None, 0).contains("pushed\nthe hub indexes it now\nsync queued"));
        assert!(b(some(0, 0), 0).contains("nothing new to push\nnothing new for the hub to index\nsync queued"));
        // a month that an earlier lazy push brought is indexed now, and notes that came alone are too
        assert!(queued("0 parts cut", some(0, 0), false, 0, "2s").join("\n").contains("nothing new to push\nthe hub indexes it now"));
        assert!(b(some(0, 2), 0).contains("pushed 2 files of notes, settings and git history\nthe hub indexes it now"));
        let failed = b(some(1, 0), 23);
        assert!(failed.contains("push FAILED rc=23") && failed.contains("sync not checked") && !failed.contains("indexes it now"), "{failed}");
        for x in [all, failed, b(None, 0), b(some(0, 0), 0)] {
            assert!(!x.contains("OK"), "{x}");
        }
    }

    #[test]
    fn the_counts_agree_between_the_push_and_now() {
        let now = |n: i64| move || vec![Some(n), Some(7), Some(9)];
        assert!(agree(&PUSHED, &rows(Some(&status(105, 0)), "m5"), now(105)));
        assert!(agree(&PUSHED, &rows(Some(&status(106, 0)), "m5"), now(108)));     // another pass cut and pushed more
        assert!(!agree(&PUSHED, &rows(Some(&status(109, 0)), "m5"), now(108)));
        assert!(!agree(&PUSHED, &rows(Some(&status(105, 0)), "m5"), || vec![Some(105), None, Some(9)]));
        let unasked = || -> Vec<Option<i64>> { panic!("relic-extract was asked for nothing") };
        assert!(!agree(&PUSHED, &rows(Some(&status(104, 0)), "m5"), unasked));
        assert!(!agree(&PUSHED, &rows(Some(&status(105, 0)), "white"), unasked));  // a machine the index does not know yet
        assert!(!agree(&PUSHED, &rows(None, "m5"), unasked));
    }

    #[test]
    fn wait_stays_until_the_index_has_the_push_and_rests() {
        let run = ("/queue/index/running", Value::from(true));
        // the first answer is from before the push; the counts are there while the search tables are still being built
        let a = [Some(status(100, 0)), Some(with(status(100, 0), &[run.clone()])), Some(with(status(105, 0), &[run.clone()])), Some(status(105, 31))];
        assert_eq!(index(&a, true), (End::Done, 30.0));
        // rows changed and not their number: one answer that agrees proves nothing, 30 s without a run do
        assert_eq!(index(&[Some(status(105, 0))], true), (End::Done, 30.0));
        assert_eq!(index(&[Some(status(105, 0)), Some(with(status(105, 0), &[run.clone()])), Some(status(105, 0))], true), (End::Done, 50.0));
        // no month file went out: there is nothing to prove
        assert_eq!(index(&[Some(status(105, 0))], false), (End::Done, 0.0));
        // a hub that does not answer for a while says nothing, and its silence is no rest
        assert_eq!(index(&[Some(status(105, 0)), None, None, None, None, Some(status(105, 0))], true), (End::Done, 80.0));
    }

    #[test]
    fn counts_that_can_never_agree_are_for_the_sync_to_say() {
        let rest = ("/queue/index/months", serde_json::json!([]));
        assert_eq!(index(&[Some(with(status(300, 0), &[rest.clone()]))], true), (End::Done, 30.0));
        // an index ended, and the month still waits: it came while that one ran, and the next one has it
        let ran = ("/queue/index/last/at", Value::from("2026-12-24T09:30:00Z"));
        let a = [Some(status(100, 0)), Some(with(status(100, 0), &[ran.clone()])), Some(with(status(100, 0), &[ran.clone()])),
                 Some(with(status(100, 0), &[ran.clone()])), Some(with(status(100, 0), &[ran])), Some(status(105, 0))];
        assert_eq!(index(&a, true), (End::Done, 50.0));
        // so do notes, which nobody counts
        let mut notes = with(status(300, 0), &[rest]);
        notes["queue"]["index"]["also"] = serde_json::json!(["memory"]);
        assert_eq!(index(&[Some(notes)], true).0, End::Failed("the hub is not done after 10 minutes: no index of memory yet".into()));
    }

    #[test]
    fn an_index_that_somebody_started_by_hand_is_waited_for_too() {
        let mut by_hand = status(105, 0);
        by_hand["jobs"] = serde_json::json!({"running": [{"verb": "push"}, {"verb": "index"}]});
        assert_eq!(index(&[Some(status(100, 0)), Some(by_hand.clone()), Some(by_hand), Some(status(105, 0))], true), (End::Done, 30.0));
    }

    #[test]
    fn an_error_of_the_hub_ends_the_wait_in_its_own_words() {
        let bad = ("/queue/index/error", Value::from("no space left on the disk"));
        let failed = End::Failed("no space left on the disk".into());
        assert_eq!(index(&[Some(status(100, 0)), Some(with(status(100, 0), &[bad.clone()]))], true), (failed, 30.0));
        // also when the counts agree already: the manifests were written, and then the search tables failed
        assert!(matches!(index(&[Some(status(100, 0)), Some(with(status(105, 0), &[bad.clone()]))], true).0, End::Failed(_)));
        // the error of an earlier run is still there when the push comes, and goes away with the next run
        let run = with(status(100, 0), &[bad.clone(), ("/queue/index/running", true.into())]);
        assert_eq!(index(&[Some(with(status(100, 0), &[bad])), Some(run.clone()), Some(run.clone()), Some(run), Some(status(105, 0))], true), (End::Done, 40.0));
    }

    #[test]
    fn a_hub_that_takes_too_long_or_stops_its_loop_ends_the_wait() {
        let (end, at) = index(&[Some(status(100, 0))], true);
        assert_eq!((end, at), (End::Failed("the hub is not done after 10 minutes: no index of 2026-12 yet".into()), LIMIT));
        let mut held = status(100, 0);
        held["queue"]["index"]["held"] = "it waits for memory".into();
        assert_eq!(index(&[Some(held)], true).0, End::Failed("the hub is not done after 10 minutes: it waits for memory".into()));
        assert_eq!(index(&[None], true).0, End::Failed("the hub is not done after 10 minutes: it does not answer".into()));
        // a hub that was started again is not lost at once; one that stays without its loop, or is an older one now, is
        let off = with(status(100, 0), &[("/queue/auto", false.into())]);
        assert_eq!(index(&[Some(status(100, 0)), None, Some(off.clone()), Some(status(105, 0))], true), (End::Done, 30.0));
        assert_eq!(index(&[Some(status(100, 0)), Some(off)], true), (End::Lost, 40.0));
        assert_eq!(index(&[Some(status(100, 0)), Some(serde_json::json!({"machines": {}}))], true), (End::Lost, 40.0));
    }

    #[test]
    fn wait_stays_until_this_machines_texts_have_vectors() {
        let run = ("/queue/embed/running", Value::from(true));
        // white's 50 texts are not this push's; the vector table is built after the last text has its vector
        let a = [Some(status(105, 31)), Some(with(status(105, 31), &[run.clone()])), Some(with(status(105, 0), &[run])), Some(status(105, 0))];
        assert_eq!(embed(&a), (End::Done, 30.0));
        // one answer that says "none" may be from before the index counted
        assert_eq!(embed(&[Some(status(105, 0)), Some(status(105, 31)), Some(status(106, 0))]), (End::Done, 20.0));
        // the run left three over: it is done with them, and the box says so
        let ran = with(status(105, 3), &[("/queue/embed/last/at", "2026-12-24T09:30:00Z".into())]);
        assert_eq!(embed(&[Some(status(105, 31)), Some(ran.clone())]), (End::Done, 30.0));
        assert_eq!(no_vector(&ran, "m5"), Some(3));
        assert_eq!(no_vector(&ran, "gb300"), Some(53));   // not counted by machine: the sum
        assert_eq!(no_vector(&with(status(105, 3), &[("/queue/embed/pending", 0.into())]), "m5"), Some(0));
    }

    #[test]
    fn texts_that_nobody_embeds_are_an_error() {
        let bad = with(status(105, 31), &[("/queue/embed/error", "m6-ane does not answer".into())]);
        assert_eq!(embed(&[Some(bad)]), (End::Failed("m6-ane does not answer".into()), 30.0));
        let none = with(status(105, 31), &[("/queue/embed/embedder", Value::Null), ("/queue/embed/last", Value::Null)]);
        assert_eq!(embed(&[Some(none)]).0, End::Failed("the hub has no embedder: 81 texts wait for a vector".into()));
        assert_eq!(embed(&[Some(status(105, 31))]), (End::Failed("the hub is not done after 10 minutes: 81 texts wait for a vector".into()), LIMIT));
    }
}
