//! The hub-client commands, line for line from src/relic5/cli.py (search, show, conversation, readings, recap,
//! handoff, pending, tail, status). Same flags, same requests, same output.
use crate::hub::{self, Fail};
use crate::py::{self, commas, dumps, head, ljust, or, rstrip, s, squash};
use serde_json::Value;

/// The arguments after the command, consumed the way cli.py's _opt does
pub struct Args(pub Vec<String>);

impl Args {
    /// _opt(args, name): the value after the first `name`, both removed
    pub fn opt(&mut self, name: &str) -> Result<Option<String>, Fail> {
        match self.0.iter().position(|a| a == name) {
            Some(i) if i + 1 < self.0.len() => {
                let v = self.0[i + 1].clone();
                self.0.drain(i..i + 2);
                Ok(Some(v))
            }
            Some(_) => Err(Fail::Other(format!("relic5: {name} needs a value"), 2)),
            None => Ok(None),
        }
    }
    pub fn opt_or(&mut self, name: &str, default: &str) -> Result<String, Fail> {
        Ok(self.opt(name)?.unwrap_or_else(|| default.to_string()))
    }
    pub fn has(&self, flag: &str) -> bool {
        self.0.iter().any(|a| a == flag)
    }
}

type P = Vec<(String, String)>;
fn kv(k: &str, v: impl Into<String>) -> (String, String) {
    (k.to_string(), v.into())
}
fn set(p: &mut P, k: &str, v: String) {
    match p.iter_mut().find(|(x, _)| x == k) {
        Some(e) => e.1 = v,
        None => p.push(kv(k, v)),
    }
}
fn missing(k: &str) -> Fail {
    Fail::Other(format!("relic5: the hub's answer has no '{k}'"), 1)
}
fn g<'a>(v: &'a Value, k: &str) -> Result<&'a Value, Fail> {
    v.get(k).ok_or_else(|| missing(k))
}
fn gs(v: &Value, k: &str) -> Result<String, Fail> {
    Ok(s(g(v, k)?))
}
fn arr(v: Option<&Value>) -> Vec<Value> {
    v.and_then(Value::as_array).cloned().unwrap_or_default()
}
fn text(v: Option<&Value>) -> String {
    or(v, "")
}
/// x['ts_th'][:16].replace('T', ' ')
fn when(x: &Value) -> Result<String, Fail> {
    Ok(head(&gs(x, "ts_th")?, 16).replace('T', " "))
}

fn flags(a: &mut Args, names: &[&str]) -> Result<P, Fail> {
    let mut p = P::new();
    for k in names {
        if let Some(o) = a.opt(&format!("--{k}"))? {
            if !o.is_empty() {
                p.push(kv(k, o));
            }
        }
    }
    Ok(p)
}

/// _marked(txt, marks, on): the snippet with its query terms in bold yellow on a terminal (#354); plain text otherwise.
/// Offsets are code points, as the hub counts them. Not compiled here (no cargo); built at merge.
fn marked(txt: &str, marks: &[(usize, usize)], on: bool) -> String {
    if !on {
        return txt.to_string();
    }
    let chars: Vec<char> = txt.chars().collect();
    let mut out = String::new();
    let mut at = 0;
    for &(a, b) in marks {
        if a >= chars.len() {
            break;
        }
        let b = b.min(chars.len());
        out.extend(&chars[at..a]);
        out.push_str("\x1b[1;33m");
        out.extend(&chars[a..b]);
        out.push_str("\x1b[0m");
        at = b;
    }
    out.extend(&chars[at..]);
    out
}

/// _line(h): one search hit on one line
fn line(h: &Value, width: usize) -> String {
    use std::io::IsTerminal;
    let src = if py::truthy(h.get("text_snippet")) { h.get("text_snippet") } else { h.get("text") };
    let raw = text(src);
    let flat = squash(&raw);
    // snippet_marks index the snippet as sent: dropped when the whitespace squash changed the text
    let marks: Vec<(usize, usize)> = if flat == raw {
        arr(h.get("snippet_marks"))
            .iter()
            .filter_map(|m| {
                let p = m.as_array()?;
                let (a, b) = (p.first()?.as_u64()? as usize, p.get(1)?.as_u64()? as usize);
                if a < width { Some((a, b.min(width))) } else { None }
            })
            .collect()
    } else {
        vec![]
    };
    let txt = marked(&head(&flat, width), &marks, std::io::stdout().is_terminal());
    let who = arr(h.get("machines")).iter().map(s).collect::<Vec<_>>().join(",");
    format!(
        "{}  {} {} {}  {txt}",
        py::th(&text(h.get("ts"))),
        ljust(&who, 7),
        ljust(&text(h.get("role")), 9),
        head(&text(h.get("session_uuid")), 8)
    )
}

/// The link that opens at this message (#372), under a search hit or show's header, `indent` spaces in; None without one
fn at_line(v: &Value, indent: usize) -> Option<String> {
    py::truthy(v.get("at_link")).then(|| format!("{}{}", " ".repeat(indent), s(&v["at_link"])))
}

/// `relic5 search`'s options, as relic_search takes them (cli.py SEARCH_FLAGS, #316, #317)
const SEARCH_FLAGS: [&str; 16] = [
    "with", "limit", "role", "since", "until", "repo", "session", "horizon", "cursor", "sort", "cwd", "branch", "home", "title", "tier", "recency",
];

/// shlex.quote: as is when only [A-Za-z0-9_@%+=:,./-], else in single quotes
fn shell_quote(s: &str) -> String {
    if !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || "_@%+=:,./-".contains(c)) {
        s.to_string()
    } else {
        format!("'{}'", s.replace('\'', "'\"'\"'"))
    }
}

pub fn search(mut a: Args, json: bool) -> Result<(), Fail> {
    // after a bare --, every word is searched as is
    let lit: Vec<String> = match a.0.iter().position(|w| w == "--") {
        Some(i) => {
            let l = a.0[i + 1..].to_vec();
            a.0.truncate(i);
            l
        }
        None => vec![],
    };
    let params = flags(&mut a, &SEARCH_FLAGS)?;
    if let Some(bad) = a.0.iter().find(|w| w.starts_with("--") && w.len() > 2) {   // #316: never search a flag as a word
        let known: Vec<String> = SEARCH_FLAGS.iter().map(|k| format!("--{k}")).collect();
        return Err(Fail::Other(
            format!("relic5: unknown option {bad} for search (known: {} --semantic --json --local --hub --root; search a literal --word after --)", known.join(" ")),
            2,
        ));
    }
    let mut words = a.0.clone();
    words.extend(lit);
    if words.join(" ").trim().is_empty() {   // #319
        return Err(Fail::Other(
            "usage: relic5 search <words> [--with tools] [--limit 20] [--since 7d] [--repo R] [--sort newest] [--cursor C] [--semantic] [--json]".into(),
            2,
        ));
    }
    let mut p = vec![kv("q", words.join(" "))];
    p.extend(params.clone());
    let r = hub::call("/api/search", &p)?;
    if json {
        println!("{}", dumps(&r));
        return Ok(());
    }
    let hits = arr(r.get("hits"));
    for h in &hits {
        println!("{}", line(h, 110));
        if let Some(l) = at_line(h, 9) {
            println!("{l}");
        }
    }
    let mut more = String::new();
    if py::truthy(r.get("next_cursor")) {   // #317: the next page, as a command to run
        let mut again = words.clone();
        for (k, v) in params.iter().filter(|(k, _)| k != "cursor") {
            again.push(format!("--{k}"));
            again.push(v.clone());
        }
        again.push("--cursor".into());
        again.push(s(&r["next_cursor"]));
        more = format!(" (more: relic5 search {})", again.iter().map(|x| shell_quote(x)).collect::<Vec<_>>().join(" "));
    }
    println!("{} hits{more}", hits.len());
    if py::truthy(r.get("note")) {
        println!("note: {}", s(&r["note"]));
    }
    Ok(())
}

pub fn show(mut a: Args, json: bool) -> Result<(), Fail> {
    let id = a.0[0].clone();
    let before = a.opt_or("--before", "2")?;
    let after = a.opt_or("--after", "2")?;
    let r = hub::call("/api/show", &[kv("id", id), kv("before", before), kv("after", after)])?;
    if json {
        println!("{}", dumps(&r));
        return Ok(());
    }
    let t = g(&r, "target")?;
    let near = |x: &Value| -> Result<String, Fail> {
        Ok(format!("   {} {}: {}", when(x)?, gs(x, "role")?, head(&squash(&text(x.get("text"))), 200)))
    };
    for x in arr(r.get("before")) {
        println!("{}", near(&x)?);
    }
    println!("── {} {}  {}  {}:{}", when(t)?, gs(t, "role")?, text(t.get("sid")), text(t.get("src_path")), text(t.get("src_line")));
    if let Some(l) = at_line(&r, 3) {
        println!("{l}");
    }
    let parts = if py::truthy(r.get("parts")) { arr(r.get("parts")) } else { vec![t.clone()] };
    let body: String = parts.iter().map(|x| text(x.get("text"))).collect();
    println!("{}\n", rstrip(&body));
    for x in arr(r.get("after")) {
        println!("{}", near(&x)?);
    }
    Ok(())
}

pub fn conversation(mut a: Args, json: bool) -> Result<(), Fail> {
    let id = a.0[0].clone();
    let offset = a.opt_or("--offset", "0")?;
    let limit = a.opt_or("--limit", "0")?;
    let limit = if limit.is_empty() { "0".to_string() } else { limit };
    let mut p: P = vec![kv("id", id), kv("offset", offset.clone()), kv("limit", limit.clone())];
    if a.has("--tools") {
        p.push(kv("tools", "1"));
    }
    if let Some(who) = a.opt("--role")? {
        if !who.is_empty() {
            p.push(kv("role", who));
        }
    }
    let mut budget = false;
    for (flag, key) in [("--max-chars", "max_chars"), ("--max-message-chars", "max_message_chars")] {
        if let Some(v) = a.opt(flag)? {
            if !v.is_empty() {
                budget = budget || (key == "max_chars" && v.parse::<i64>().map_or(false, |n| n > 0));
                p.push(kv(key, v));
            }
        }
    }
    if a.has("--no-fold") {
        p.push(kv("fold", "0"));
    }
    let mut off: i64 = offset.parse().map_err(|_| Fail::Other("relic5: --offset must be a number".into(), 2))?;
    let mut total: Option<Value> = None;
    loop {
        let mut q = p.clone();
        set(&mut q, "offset", off.to_string());
        set(&mut q, "limit", if limit != "0" { limit.clone() } else { "1000".into() });
        let r = hub::call("/api/conversation", &q)?;
        if json {
            println!("{}", dumps(&r));
            break;
        }
        if total.is_none() {
            total = Some(g(&r, "total")?.clone());
            println!(
                "{}  {}\n{}  {} .. {} +07  {} turns\n",
                gs(&r, "uuid")?,
                text(r.get("name")),
                text(r.get("repo")),
                py::th(&gs(&r, "startedAt")?),
                py::th(&gs(&r, "endedAt")?),
                s(total.as_ref().unwrap())
            );
        }
        for t in arr(r.get("turns")) {
            if gs(&t, "role")? == "tool" {
                println!("   {} {}: {}", py::mid(&gs(&t, "ts_th")?, 11, 16), gs(&t, "name")?, gs(&t, "text")?);
            } else {
                println!("── {} {}\n{}\n", when(&t)?, gs(&t, "role")?, rstrip(&text(t.get("text"))));
            }
        }
        let next = g(&r, "next_offset")?;
        // a --max-chars budget is one page, not a total to page through (python: cli.py)
        if limit != "0" || budget || next.is_null() {
            match next.as_i64() {
                Some(n) => println!("next: --offset {n}"),
                None => println!("{}", text(r.get("hint"))),
            }
            break;
        }
        off = next.as_i64().ok_or_else(|| missing("next_offset"))?;
    }
    Ok(())
}

pub fn readings(mut a: Args, json: bool) -> Result<(), Fail> {
    let mut p = flags(&mut a, &["since", "until", "grain", "model", "q", "limit", "offset", "kind"])?;
    if !p.iter().any(|(k, _)| k == "limit") {
        p.push(kv("limit", "20"));
    }
    let r = hub::call("/api/readings", &p)?;
    if json {
        println!("{}", dumps(&r));
        return Ok(());
    }
    if r.get("kind").map(s).as_deref() == Some("sessions") {
        // one reading per whole session (session_readings.py, #280)
        let note = if py::truthy(r.get("note")) { format!("\n{}", s(&r["note"])) } else { String::new() };
        println!("{} session readings{note}", commas(g(&r, "total")?));
        for x in arr(r.get("rows")) {
            println!("\n── {} {}  {}  {}", head(&text(x.get("at")), 16), gs(&x, "sid")?, gs(&x, "model")?, text(x.get("type")));
            println!("focus: {}", x.get("focus").map(s).unwrap_or_else(|| "None".into()));
            for w in arr(x.get("work")) {
                println!("  - {}", s(&w));
            }
            if py::truthy(x.get("ended")) {
                println!("ended: {}", s(&x["ended"]));
            }
            for o in arr(x.get("open")) {
                println!("  open: {}", s(&o));
            }
            if py::truthy(x.get("th")) {
                println!("th: {}", s(&x["th"]));
            }
        }
        return Ok(());
    }
    let models = g(&r, "models")?.as_object().cloned().unwrap_or_default();
    let m = models.iter().map(|(k, n)| format!("{k} {}", commas(n))).collect::<Vec<_>>().join(", ");
    let note = if py::truthy(r.get("note")) { format!("\n{}", s(&r["note"])) } else { String::new() };
    println!("{} readings · {m}{note}", commas(g(&r, "total")?));
    for x in arr(r.get("rows")) {
        let deep = if py::truthy(x.get("deep")) { " deep" } else { "" };
        println!("\n── {} {}  {}{deep}  {}", gs(&x, "start")?, gs(&x, "grain")?, gs(&x, "model")?, text(x.get("type")));
        println!("focus: {}", x.get("focus").map(s).unwrap_or_else(|| "None".into()));
        for w in arr(x.get("work")) {
            println!("  - {}", s(&w));
        }
        for k in ["distraction", "friction", "lesson"] {
            if py::truthy(x.get(k)) && x[k] != Value::String("none".into()) {
                println!("{k}: {}", s(&x[k]));
            }
        }
        if py::truthy(x.get("th")) {
            println!("th: {}", s(&x["th"]));
        }
    }
    Ok(())
}

pub fn recap(mut a: Args, json: bool) -> Result<(), Fail> {
    let id = a.0[0].clone();
    let limit = a.opt_or("--limit", "20")?;
    let r = hub::call("/api/recap", &[kv("id", id), kv("limit", limit)])?;
    if json {
        println!("{}", dumps(&r));
        return Ok(());
    }
    let turns = g(&r, "turns")?;
    println!(
        "{}  {}\n{}  {} .. {} +07  {} turns asked, {} shown",
        gs(&r, "uuid")?,
        text(r.get("name")),
        text(r.get("repo")),
        py::th(&gs(&r, "startedAt")?),
        py::th(&gs(&r, "endedAt")?),
        gs(turns, "user")?,
        gs(turns, "shown")?
    );
    for t in arr(r.get("asked")) {
        println!("  {}  {}", py::th(&gs(&t, "ts")?), head(&squash(&crate::snip::plain(&gs(&t, "text")?)), 160));
    }
    let tools = g(&r, "tools")?.as_object().cloned().unwrap_or_default();
    println!("tools: {}", tools.iter().take(12).map(|(k, v)| format!("{k} {}", s(v))).collect::<Vec<_>>().join(", "));
    let files: Vec<String> = match g(&r, "files_edited")? {
        Value::Object(m) => m.keys().cloned().collect(),
        Value::Array(v) => v.iter().map(s).collect(),
        _ => vec![],
    };
    let f = files.into_iter().take(12).collect::<Vec<_>>().join(", ");
    println!("files edited: {}", if f.is_empty() { "none".to_string() } else { f });
    let ended = g(&r, "ended")?;
    if py::truthy(Some(ended)) {
        println!("ended {}: {}", py::th(&gs(ended, "ts")?), head(&squash(&gs(ended, "text")?), 300));
    }
    if let Some(rd) = r.get("reading").filter(|x| py::truthy(Some(x))) {
        println!("reading ({}): {}", text(rd.get("model")), rd.get("focus").map(s).unwrap_or_else(|| "None".into()));
        for o in arr(rd.get("open")) {
            println!("  open: {}", s(&o));
        }
    }
    if py::truthy(r.get("more")) {
        println!("{}", s(&r["more"]));
    }
    Ok(())
}

pub fn handoff(a: Args) -> Result<(), Fail> {
    let r = hub::call("/api/handoff", &[kv("id", a.0[0].clone()), kv("user_only", if a.has("--role") { "1" } else { "0" })])?;
    println!("{}", gs(&r, "text")?);
    Ok(())
}

/// The repo a folder is in: the main checkout of its git repo (a linked worktree's common dir is <repo>/.git), else its
/// toplevel, else the folder itself (cli.py git_project, the same rule)
pub fn git_project(here: &std::path::Path) -> String {
    let fallback = here.to_string_lossy().to_string();
    let Ok(out) = std::process::Command::new("git")
        .args(["rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel"])
        .current_dir(here)
        .stdin(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .output()
    else {
        return fallback;
    };
    let text = String::from_utf8_lossy(&out.stdout).to_string();
    let lines: Vec<&str> = text.lines().collect();
    if !out.status.success() || lines.len() != 2 {
        return fallback;
    }
    let common = std::path::Path::new(lines[0]);
    match (common.file_name().and_then(|n| n.to_str()), common.parent()) {
        (Some(".git"), Some(repo)) => repo.to_string_lossy().to_string(),
        _ => lines[1].to_string(),
    }
}

/// relic5 context (#352): never fails a session start. Bad flags exit 2; a hub that is down, slow or refuses prints
/// one line on stderr and nothing on stdout, exit 0 (cli.py _context)
/// What --project names, as the hub reads it (cli.py context_project, the same rule): a host/org/repo tail
/// (github.com/org/repo) as typed; a folder on this machine ('.', a subfolder, a worktree) as its repo; anything else
/// as typed. None: the current folder's repo
pub fn context_project(value: Option<String>) -> String {
    let v = match value {
        Some(v) if !v.is_empty() => v,
        _ => return git_project(&std::env::current_dir().unwrap_or_else(|_| ".".into())),
    };
    let parts: Vec<&str> = v.trim().trim_matches('/').split('/').collect();
    let host = parts.first().copied().unwrap_or("");
    let tail = parts.len() == 3
        && parts.iter().all(|p| !p.is_empty())
        && host.char_indices().any(|(i, c)| c == '.' && i > 0 && i + 1 < host.len());
    if !tail {
        if let Ok(dir) = std::path::Path::new(&v).canonicalize() {
            if dir.is_dir() {
                return git_project(&dir);
            }
        }
    }
    v
}

pub fn context(mut a: Args, json: bool) -> Result<(), Fail> {
    if a.0.first().map(String::as_str) == Some("install-hook") {
        // the installer lives in the Python core (#370): hand the whole command over
        let mut argv = vec!["context".to_string()];
        argv.extend(a.0.iter().cloned());
        crate::core::exec(&argv);
    }
    let project = a.opt("--project")?;
    let repo = a.opt("--repo")?; // --repo is --project's other name (#370)
    let project = context_project(project.or(repo));
    let days = a.opt_or("--days", "14")?;
    let limit = a.opt_or("--limit", "5")?;
    for (k, v) in [("days", &days), ("limit", &limit)] {
        let ok = !v.is_empty() && v.chars().all(|c| c.is_ascii_digit()) && (k != "limit" || v.parse::<u64>().is_ok_and(|n| n >= 1));
        if !ok {
            return Err(Fail::Other(format!("relic5: --{k} must be a whole number{}", if k == "limit" { " >= 1" } else { "" }), 2));
        }
    }
    let secs = std::env::var("RELIC5_CONTEXT_TIMEOUT").ok().and_then(|t| t.trim().parse::<f64>().ok()).filter(|t| *t > 0.0).unwrap_or(5.0);
    let p = vec![kv("project", project), kv("days", days), kv("limit", limit)];
    let r = match hub::call_within("/api/context", &p, secs.ceil() as u64) {
        Ok(r) => r,
        Err(Fail::Http(c, _)) => {
            eprintln!("relic5 context: the hub answered {c}");
            return Ok(());
        }
        Err(Fail::NoHub) => {
            eprintln!("relic5 context: {}", hub::no_hub().lines().next().unwrap_or(""));
            return Ok(());
        }
        Err(Fail::Unreachable(why)) => {
            eprintln!("relic5 context: hub unreachable ({}): {why}", hub::url());
            return Ok(());
        }
        Err(Fail::Other(m, _)) => {
            eprintln!("relic5 context: {}", m.trim_start_matches("relic5: "));
            return Ok(());
        }
        Err(Fail::Exit(_)) => return Ok(()),   // the core printed its error (embedded mode)
    };
    if json {
        println!("{}", dumps(&r));
    } else if let Some(t) = r.get("text").and_then(Value::as_str) {
        print!("{t}");
    }
    Ok(())
}

pub fn pending() -> Result<(), Fail> {
    let st = hub::call("/api/status", &[])?;
    let empty = Value::Object(Default::default());
    let f = st.get("freshness").unwrap_or(&empty);
    let marks = g(&st, "watermarks")?;
    let v = g(marks, "vectors")?;
    let fts_age = f.get("fts").filter(|x| py::truthy(Some(x))).and_then(|x| x.get("age_s")).map(s).unwrap_or_else(|| "None".into());
    let stale: Vec<String> = match st.get("queue").and_then(|q| q.get("index")) {
        Some(q) => arr(q.get("months")).iter().map(s).collect(),
        None => arr(st.get("warnings")) // a hub before #447 only warns of them
            .iter()
            .map(s)
            .filter(|w| w.starts_with("month "))
            .filter_map(|w| w.split(py::is_space).filter(|x| !x.is_empty()).nth(1).map(|x| x.trim_end_matches(':').to_string()))
            .collect(),
    };
    println!(
        "BM25: index {} ({fts_age} s ago); stale months: {}",
        gs(g(marks, "fts")?, "at")?,
        if stale.is_empty() { "none".to_string() } else { stale.join(", ") }
    );
    if let Some(models) = v.get("models").filter(|x| py::truthy(Some(x))).and_then(Value::as_object) {
        for (model, per) in models {
            let mut per: Vec<(String, Value)> = per.as_object().cloned().unwrap_or_default().into_iter().collect();
            per.sort_by(|x, y| x.0.cmp(&y.0));
            let items = per
                .iter()
                .map(|(m, x)| Ok(format!("{m} {} pending (embedded to {})", commas(g(x, "pending")?), gs(x, "at")?)))
                .collect::<Result<Vec<_>, Fail>>()?;
            println!("vectors {model}: {}", items.join(", "));
        }
    }
    let mut machines: Vec<(String, Value)> = f.get("machines").and_then(Value::as_object).cloned().unwrap_or_default().into_iter().collect();
    machines.sort_by(|x, y| x.0.cmp(&y.0));
    for (m, x) in machines {
        println!("push {m}: newest row {}, pushed {}, {} s behind now", gs(&x, "newest_ts")?, gs(&x, "pushed_at")?, gs(&x, "lag_s")?);
    }
    // how far behind relic-extract's readings are (readings.freshness, #282)
    if let Some(rd) = st.get("readings").filter(|x| py::truthy(x.get("newest_day"))) {
        let missing = arr(rd.get("recap_missing")).iter().map(s).collect::<Vec<_>>();
        let tail = if missing.is_empty() { String::new() } else { format!("; month recap missing: {}", missing.join(", ")) };
        println!("readings: newest day {}, {} days behind{tail}", gs(rd, "newest_day")?, gs(rd, "lag_days")?);
    }
    Ok(())
}

pub fn tail(mut a: Args) -> Result<(), Fail> {
    let mut params = flags(&mut a, &["session", "machine", "n"])?;
    let full = a.has("--full");
    if full {
        params.push(kv("full", "1"));
    }
    let follow = a.has("-f");
    let mut seen = std::collections::HashSet::<String>::new();
    loop {
        let r = hub::call("/api/tail", &params)?;
        let mut rows = arr(r.get("rows"));
        rows.reverse();
        for x in rows {
            // one message is often written twice (a queued prompt, a re-sent assistant block): show it once
            let said_text = squash(&text(x.get("text")));
            let said = format!("said\u{0}{}\u{0}{}\u{0}{said_text}", s(x.get("sid").unwrap_or(&Value::Null)), gs(&x, "role")?);
            let key = format!("key\u{0}{}", s(g(&x, "msgkey")?));
            if seen.contains(&key) || seen.contains(&said) {
                continue;
            }
            seen.insert(key);
            seen.insert(said);
            let who = arr(x.get("machines")).iter().map(s).collect::<Vec<_>>().join(",");
            let name = if py::truthy(x.get("session_name")) { s(&x["session_name"]) } else { text(x.get("sid")) };
            let head_ = format!("{} {} {} {}", head(&gs(&x, "ts_th")?, 16), ljust(&who, 9), ljust(&gs(&x, "role")?, 9), ljust(&head(&name, 24), 24));
            if full {
                println!("── {}  {}\n{}\n", rstrip(&head_), head(&text(x.get("sid")), 8), rstrip(&text(x.get("text"))));
            } else {
                println!("{head_} {}", head(&said_text, 110));
            }
        }
        if !follow {
            break;
        }
        let _ = std::io::Write::flush(&mut std::io::stdout());   // #320: a pipe or a file sees each poll's rows now
        std::thread::sleep(std::time::Duration::from_secs(30));
    }
    Ok(())
}

pub fn status() -> Result<(), Fail> {
    let r = hub::call("/api/status", &[])?;
    let mut out = serde_json::Map::new();
    // hub or local, and why; the engine a no-hub search uses (#311, `relic5 engine` switches it)
    let mut mode = hub::mode();
    if let Value::Object(m) = &mut mode {
        m.insert("engine".into(), Value::String(hub::engine().0.into()));
    }
    out.insert("mode".into(), mode);
    if let Value::Object(m) = r {
        out.extend(m);
    }
    println!("{}", dumps(&Value::Object(out)));
    Ok(())
}


/// `relic5 engine [py|rs|default]` (#311): which engine a no-hub search uses, and switch it. Kept in
/// ~/.config/relic5/engine (RELIC5_LOCAL_ENGINE overrides it for one command); no rebuild, the rs build holds both
pub fn engine(a: Args) -> Result<(), Fail> {
    let built = if cfg!(feature = "native") { "rs, py" } else { "py" };
    let f = hub::engine_file();
    match a.0.first().map(String::as_str) {
        None => {}
        Some(e @ ("py" | "rs")) => {
            if e == "rs" && !cfg!(feature = "native") {
                return Err(Fail::Other(
                    "relic5: this relic5 has only the py engine\n  install the rs one: just cli --engine rs (in a relic5 checkout)".into(),
                    2,
                ));
            }
            if let Some(d) = std::path::Path::new(&f).parent() {
                let _ = std::fs::create_dir_all(d);
            }
            std::fs::write(&f, format!("{e}\n")).map_err(|x| Fail::Other(format!("relic5: cannot write {f}: {x}"), 1))?;
        }
        Some("default") => {
            if std::path::Path::new(&f).exists() {
                std::fs::remove_file(&f).map_err(|x| Fail::Other(format!("relic5: cannot remove {f}: {x}"), 1))?;
            }
        }
        Some(x) => return Err(Fail::Other(format!("relic5: engine {x}? one of: py, rs, default\n  relic5 engine rs"), 2)),
    }
    let (e, why) = hub::engine();
    println!("engine {e}   ({why})");
    println!("this build has: {built}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn the_address_line_like_python() {
        let h = json!({"at_link": "relic5://2026-10/0123456789abcdef0123456789abcdef#1"});
        assert_eq!(at_line(&h, 9).as_deref(), Some("         relic5://2026-10/0123456789abcdef0123456789abcdef#1"));
        assert_eq!(at_line(&h, 3).as_deref(), Some("   relic5://2026-10/0123456789abcdef0123456789abcdef#1"));
        for none in [json!({}), json!({"at_link": null}), json!({"at_link": ""})] {
            assert_eq!(at_line(&none, 9), None, "{none}");
        }
    }
}
