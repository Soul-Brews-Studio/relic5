//! `relic5 import`: push this machine's history to the hub ONCE, by hand (Nat, 2026-10-26: "we just do manual").
//! relic-chain's steps, once, with one push: relic-scan run (draws itself), relic-extract run, relic5-push, relic5
//! index --wait on the hub, relic5 embed (AC power only), then the SYNC check, then one RELIC5·IMPORT box in
//! relic-scan's palette. Exit 0 = every stage ran and the hub agrees. docs/IMPORT.md.
use crate::hub;
use crate::py::{commas, head};
use serde_json::Value;
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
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
}

impl Ctx {
    fn log(&self, line: &str) {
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
    /// run one stage under a spinner; its output goes to the log, its last line shows on failure
    fn stage(&mut self, name: &str, run: impl FnOnce(&Ctx) -> (i32, String)) -> (i32, String) {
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
        if !out.is_empty() {
            self.log(&out);
        }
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

/// this machine's chunks per stream: relic-extract status --json (relic-extract#45); an unreadable stream ("error")
/// is left out, so it never matches the hub
fn mine(c: &Ctx) -> Vec<Option<i64>> {
    let (_, out) = run({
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
    unmatched: i64,   // ids of the list that name nothing here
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
        (s.unmatched, "of its ids names nothing here", "of its ids name nothing here"),
    ] {
        if n > 0 {
            line += &format!(" · {n} {}", if n == 1 { one } else { more });
        }
    }
    line
}

/// Does this machine have a skip list? So does one whose list cannot be looked at (a link to nothing, a folder nobody may
/// enter): relic5-push stops then and says why.
fn has_skip_list(file: &str) -> bool {
    match std::fs::symlink_metadata(file) {
        Ok(m) => m.len() > 0 || !m.is_file(),
        Err(e) => e.kind() != std::io::ErrorKind::NotFound,
    }
}

/// A relic5-push from before the skip list, which would send the very sessions it names: the one that this import runs, or
/// one on PATH. relic-extract may start that one itself, when it is done (its `after` hook).
fn too_old(push: &str, path: &str) -> Option<String> {
    std::iter::once(push.to_string())
        .chain(path.split(':').map(|d| format!("{d}/relic5-push")))
        .find(|p| std::fs::read(p).is_ok_and(|s| !String::from_utf8_lossy(&s).contains("skip-sessions")))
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
    let sent = Command::new("ssh")
        .args(["-o", "BatchMode=yes", hub_ssh, &format!("cat > {rel}")])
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

pub fn main(args: &[String]) -> i32 {
    let home = std::env::var("HOME").unwrap_or_default();
    let machine_file = format!("{home}/.config/relic5/machine");
    let machine = std::env::var("RELIC5_MACHINE").ok().filter(|m| !m.is_empty()).or_else(|| {
        std::fs::read_to_string(&machine_file).ok().map(|s| s.trim().to_string()).filter(|m| !m.is_empty())
    });
    let Some(machine) = machine else {
        eprintln!("name this machine once: echo m5 > {machine_file}   (or set RELIC5_MACHINE)");
        return 2;
    };
    if args.iter().any(|a| a == "-h" || a == "--help") {
        println!("relic5 import: one manual import to the hub (scan, extract, push, index, embed, sync). docs/IMPORT.md");
        return 0;
    }
    let path = [format!("{home}/.local/bin"), format!("{home}/.cargo/bin"), "/opt/homebrew/bin".into(), "/usr/local/bin".into(),
        "/usr/bin".into(), "/bin".into(), std::env::var("PATH").unwrap_or_default()]
    .join(":");
    let log = std::env::var("RELIC_CHAIN_LOG").unwrap_or_else(|_| {
        if cfg!(target_os = "macos") { format!("{home}/Library/Logs/relic-chain.log") } else { format!("{home}/.local/state/relic-chain.log") }
    });
    let mut c = Ctx { machine: machine.clone(), log, fails: 0, path, hub_ssh: String::new() };
    // relic5-push: beside the core's checkout (bin/), else on PATH
    let push = [std::env::var("RELIC5_PUSH_BIN").unwrap_or_default(), "/opt/Code/github.com/Soul-Brews-Studio/relic5/bin/relic5-push".into(),
        format!("{home}/relic5/app/bin/relic5-push"), format!("{home}/.local/bin/relic5-push")]
    .into_iter()
    .find(|p| !p.is_empty() && std::path::Path::new(p).is_file())
    .unwrap_or_else(|| "relic5-push".into());
    let hub_url = hub::url();
    // one place names the hub for the push and the index: RELIC5_HUB_SSH or ~/.config/relic5/hub-ssh. No default.
    let Some(hub_ssh) = hub::hub_ssh() else {
        eprintln!("relic5 import: no hub ssh target. Write it (user@host, or 'local' on the hub itself) to {}", hub::hub_ssh_file());
        return 2;
    };
    let hostname = run({ let mut x = Command::new("hostname"); x.arg("-s"); x }).1.trim().to_string();
    let hub_here = hub::ssh_is_here(&hub_ssh, &machine, &hostname);
    c.hub_ssh = if hub_here { "local".into() } else { hub_ssh.clone() };
    let named = std::env::var("RELIC5_SKIP_FILE").ok().filter(|f| !f.is_empty());
    let list = named.clone().unwrap_or_else(|| format!("{home}/.config/relic5/skip-sessions"));
    if named.is_some() || has_skip_list(&list) {
        if let Some(p) = too_old(&push, &c.path) {
            eprintln!("relic5 import: {p} is too old to know the skip list {list}: it would send what is on it. Update it (docs/IMPORT.md) or take it away; nothing was sent");
            return 2;
        }
    }
    let t0 = Instant::now();
    let start_epoch = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);

    println!("{}", grey(&format!("{} relic5 import ({machine} -> {hub_url})", stamp())));
    // the log keeps relic-chain's line format, so `relic-scan ops` reads a manual import as a pass (relic4-scan)
    c.log(&format!("{} chain start ({machine})", stamp()));

    // 1. relic-scan draws itself on the terminal
    let scan_rc = c.cmd("relic-scan").arg("run").status().map(|s| s.code().unwrap_or(1)).unwrap_or(127);
    if scan_rc != 0 {
        c.fails += 1;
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
    println!();

    // 2. extract, 3. push once and have the hub index it, 4. embed what has no vector yet (AC power only)
    let (_, ex) = c.stage("extract", |c| run({ let mut x = c.cmd("relic-extract"); x.arg("run"); x }));
    let cut = ex.lines().filter_map(|l| l.find(" part(s) cut").map(|i| (l, i))).last().map(|(l, _)| {
        // "3 part(s) cut in 4.7s · 338,865 chunks"
        let start = l.find(|ch: char| ch.is_ascii_digit()).unwrap_or(0);
        let l = &l[start..];
        let mut parts = l.split(" · ");
        format!("{} · {}", parts.next().unwrap_or(""), parts.next().unwrap_or("")).trim_end_matches(" · ").to_string()
    }).unwrap_or_else(|| "0 parts cut".into());
    // what this push carries: the sync below waits for the hub to hold at least this much
    let cut_here = mine(&c);
    let (_, push_out) = c.stage("push", |c| run(c.cmd(&push)));
    let sk = skipped(&push_out);
    let pushed = without(cut_here, sk.as_ref());
    // the hub's index command. RELIC5_HUB_INDEX wins (run over ssh, as before). Without it: when this machine IS the
    // hub (hub-ssh names it, or the hub's /api/status names it as hub_machine), index here with the core, no ssh
    // (root: RELIC5_ROOT, else the hub's own answer, else ~/relic5); otherwise the
    // hub's own checkout over ssh. (2026-12-18: the hub on m5 imported itself and the ssh default ran
    // /Users/nat/relic5/app/.venv/bin/relic5 on m5: rc=127.)
    let st = hub::peek("/api/status", 20);
    let local_root = format!("{home}/relic5");
    let plan = index_plan(
        std::env::var("RELIC5_HUB_INDEX").ok(),
        if hub_here { Some(machine.as_str()) } else { st.as_ref().and_then(|s| s["hub_machine"].as_str()) },
        &machine,
        std::env::var("RELIC5_ROOT").ok().as_deref().or(st.as_ref().and_then(|s| s["home"].as_str())).or(if hub_here { Some(local_root.as_str()) } else { None }),
        crate::core::find().as_deref().and_then(|p| p.to_str()),
    );
    let index_where = match &plan { IndexPlan::Local(..) => "here".to_string(), IndexPlan::Ssh(_) => hub_ssh.clone() };
    let (index_rc, index_out) = c.stage("index", |c| run(match &plan {
        IndexPlan::Local(core, root) => { let mut x = c.cmd(core); x.args(["index", "--root", root, "--wait"]); x }
        IndexPlan::Ssh(cmd) => { let mut x = Command::new("ssh"); x.args(["-o", "BatchMode=yes", &hub_ssh, cmd]); x }
    }));
    if index_rc != 0 {
        c.log(&format!("{} index FAILED rc={index_rc} on {index_where}: {}", stamp(), index_out.lines().last().unwrap_or("").trim()));
    }
    let on_ac = run({ let mut x = Command::new("pmset"); x.args(["-g", "batt"]); x }).1.contains("AC Power");
    let mut emb = "embed skipped (battery)".to_string();
    if on_ac && crate::core::find().is_some() {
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
    let (sync_rc, _) = c.stage("sync", |c| {
        for _ in 0..18 {
            want = without(mine(c), sk.as_ref());
            status = hub::peek("/api/status", 20);
            got = STREAMS.iter().map(|s| status.as_ref().and_then(|st| st["machines"][&m2][s]["rows"].as_i64())).collect();
            let ok = (0..3).all(|i| matches!((pushed[i], got[i], want[i]), (Some(p), Some(g), Some(w)) if p <= g && g <= w));
            if ok {
                return (0, String::new());
            }
            std::thread::sleep(Duration::from_secs(10));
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
    // the hub by its own name (hub_machine), else the host in its url: the label said this machine's name before
    let hub_name = last.as_ref().and_then(|s| s["hub_machine"].as_str().map(String::from)).unwrap_or_else(|| {
        hub_url.split("://").nth(1).unwrap_or(&hub_url).split([':', '/']).next().unwrap_or("").split('.').next().unwrap_or("").to_string()
    });
    let ok = c.fails == 0 && sync_rc == 0;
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
    let title = " ▓▒░ RELIC5·IMPORT ░▒▓ ";
    let width = |s: &str| s.chars().count();
    let w = lines.iter().map(|l| width(l)).max().unwrap_or(0);
    let b = |s: &str| if ok { cyan(s) } else { amber(s) };
    println!("{}{}{}", b("╭─"), bold(&pink(title)), b(&format!("{}╮", "─".repeat(w + 1 - width(title).min(w + 1)))));
    for l in &lines {
        println!("{} {l}{} {}", b("│"), " ".repeat(w - width(l)), b("│"));
    }
    println!("{}", b(&format!("╰{}╯", "─".repeat(w + 2))));
    if c.fails > 0 { 1 } else { sync_rc }
}

#[cfg(test)]
mod tests {
    use super::*;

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
    fn a_target_that_names_this_machine_is_here() {
        assert!(hub::ssh_is_here("local", "m5", "m5"));
        assert!(hub::ssh_is_here("beta@m5.example.ts.net", "m5", "Nats-Mac"));     // by machine name
        assert!(hub::ssh_is_here("beta@Nats-Mac", "m5", "nats-mac.local"));        // by hostname
        assert!(!hub::ssh_is_here("nat@white.example.ts.net", "m5", "m5"));
        assert!(!hub::ssh_is_here("", "m5", "m5"));
    }

    #[test]
    fn what_stays_here_is_not_expected_on_the_hub() {
        let out = "skip list      ids=2 unmatched=1 sessions=303 forks=0 text=3153 thinking=328 tools=15947 notes=10 readings=0\nstream text     files=1 sent=5\n";
        let mut sk = skipped(out).unwrap();
        assert_eq!(sk, Skipped { sessions: 303, rows: vec![3153, 328, 15947], unmatched: 1, forks: 0, plans: 0, unclear: 0 });
        assert_eq!(stays(&sk), "skip list: 303 sessions, 19,428 rows stay on this machine · 1 of its ids names nothing here");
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
        assert!(!has_skip_list(&f("list")));
        std::fs::write(f("list"), "").unwrap();
        assert!(!has_skip_list(&f("list")));
        std::fs::write(f("list"), "4c1d0e5f\n").unwrap();
        assert!(has_skip_list(&f("list")));
        std::os::unix::fs::symlink(f("gone"), f("link")).unwrap();
        assert!(has_skip_list(&f("link")) && has_skip_list(&f("list/in a file")) && has_skip_list("/dev/null"));   // nobody knows what it should have said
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
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn the_setting_wins() {
        let p = index_plan(Some("my index".into()), Some("m5"), "m5", Some("/r"), Some("/x/core"));
        assert_eq!(p, IndexPlan::Ssh("my index".into()));
        assert_eq!(index_plan(Some(" ".into()), Some("m5"), "m5", Some("/r"), Some("/x/core")), IndexPlan::Local("/x/core".into(), "/r".into()));
    }
}
