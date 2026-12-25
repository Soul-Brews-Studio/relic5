//! `relic5 open [<path> | <words>] [--print]`: relic5 in the browser, signed in (#475). The hub trades this machine's token for a
//! code that works once and for two minutes (POST /api/signin, src/relic5/signin.py), and the browser gets a link with that code.
//! The token stays here. Whoever holds the link first is in, so it is on no command line either: `ps` shows those to every
//! account of the machine. It goes to the browser in a file that only this account can read.
use crate::cmds::Args;
use crate::hub::{self, Fail};
use crate::py::squash;
use serde_json::Value;
use std::ffi::OsStr;
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

pub fn main(mut a: Args) -> Result<(), Fail> {
    let print = a.has("--print");
    a.0.retain(|w| w != "--print");
    if let Some(bad) = a.0.iter().find(|w| w.starts_with('-') && w.len() > 1) {
        return Err(Fail::Other(format!("relic5: unknown option {bad} for open\nusage: relic5 open [<path> | <words>] [--print]"), 2));
    }
    let (page, code, base) = (page(&a.0.join(" ")), code()?, base());
    let plain = format!("{base}{page}");
    let link = code.as_ref().map(|c| format!("{base}/login#c={}&next={}", enc(c, b""), enc(&page, b"")));
    let ssh = std::env::var_os("SSH_CONNECTION").is_some_and(|v| !v.is_empty());   // the person's browser is on another machine
    let done = !print && !ssh && match &link {
        Some(l) => by_file(l),
        // no secret in it, so not by way of a file: from there a browser does not send the cookie that it may have
        None => opened(OsStr::new(&plain)),
    };
    if done {
        println!("opened {plain} in the browser (nothing there? relic5 open --print gives the link)");
        return Ok(());
    }
    println!("{}", link.as_ref().unwrap_or(&plain));
    if link.is_some() {
        eprintln!("works once, for 2 minutes");
    }
    Ok(())
}

/// A code for this machine's token. None: the hub lets this machine in without one, and its browser too; or the hub is from before
/// #475, and its page asks for the token as it always did
fn code() -> Result<Option<String>, Fail> {
    let u = hub::url();
    let mut req = agent(15).post(u.trim_end_matches('/').to_string() + "/api/signin").header("X-Relic5-Request", "1");
    if let Some(t) = hub::token_for(&u) {
        req = req.header("Authorization", &format!("Bearer {t}"));
    }
    let mut r = req.send_empty().map_err(|e| Fail::Unreachable(e.to_string()))?;
    let (status, body) = (r.status().as_u16(), r.body_mut().read_to_string().unwrap_or_default());
    match status {
        200 => serde_json::from_str::<Value>(&body)
            .map(|v| v["code"].as_str().map(str::to_string))
            .map_err(|e| Fail::Other(format!("relic5: the hub sent no JSON ({e})"), 1)),
        404 if hub::hub_json(&body) => Ok(None),
        _ => Err(Fail::Http(status, body)),
    }
}

/// No redirect is followed: what answers has to be the hub itself
fn agent(timeout_s: u64) -> ureq::Agent {
    ureq::Agent::config_builder().http_status_as_error(false).max_redirects(0).timeout_global(Some(Duration::from_secs(timeout_s))).build().into()
}

/// What to open: nothing is the start page, /... a page of the hub, anything else words to search for
fn page(what: &str) -> String {
    let what = squash(what);
    if !what.starts_with('/') {
        return if what.is_empty() { "/".into() } else { format!("/#tab=search&q={}", enc(&what, b"")) };
    }
    // one # and the characters that the hub lets through (signin.py safe_next) stay as they are
    let ok = b"!$&'()*+,;=:@%/?";
    match what.split_once('#') {
        Some((path, fragment)) => format!("{}#{}", enc(path, ok), enc(fragment, ok)),
        None => enc(&what, ok),
    }
}

/// %XX for every byte but the plain ones and those in `keep`
fn enc(s: &str, keep: &[u8]) -> String {
    let one = |b: u8| if b.is_ascii_alphanumeric() || b"-._~".contains(&b) || keep.contains(&b) { char::from(b).to_string() } else { format!("%{b:02X}") };
    s.bytes().map(one).collect()
}

/// The hub's address for the browser. For a hub on this machine it is the https name that `tailscale serve` gives it, if there is
/// one: a passkey works only there, and a sign-in on http://127.0.0.1 would not count there.
fn base() -> String {
    let u = hub::url().trim_end_matches('/').to_string();
    let Some(port) = loopback(&u) else { return u };
    names(&served().unwrap_or_default(), port).into_iter().find(|(p, _)| is_relic5(*p)).map_or(u, |(_, name)| name)
}

/// The port of an http address on this machine's loopback
fn loopback(u: &str) -> Option<u16> {
    let o = hub::origin(u);
    let (host, port) = o.strip_prefix("http://")?.rsplit_once(':')?;
    let ip = host.trim_matches(['[', ']']).parse::<std::net::IpAddr>();
    if host == "localhost" || ip.is_ok_and(|i| i.is_loopback()) { port.parse().ok() } else { None }
}

fn served() -> Option<Value> {
    let mut c = Command::new("tailscale");
    c.args(["serve", "status", "--json"]).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    let mut ch = c.spawn().ok()?;
    if ended(&mut ch, 2000) != Some(true) {
        let _ = ch.kill();
        return None;
    }
    serde_json::from_reader(ch.stdout.take()?).ok()
}

/// The https names on the tailnet, with the port behind each, that `tailscale serve` gives the hub's port or one of the five above
/// it: the hub's serve port (RELIC5_SERVE_PORT) is up there, and comes first. Not a name that is open to the internet (funnel).
fn names(serve: &Value, hub: u16) -> Vec<(u16, String)> {
    let mut out = vec![];
    for (host, web) in serve["Web"].as_object().into_iter().flatten() {
        let proxy = web["Handlers"]["/"]["Proxy"].as_str().unwrap_or("").trim_end_matches('/');
        let port = proxy.strip_prefix("http://127.0.0.1:").or(proxy.strip_prefix("http://localhost:")).and_then(|p| p.parse::<u16>().ok());
        let (Some(port), Some((_, at))) = (port, host.rsplit_once(':')) else { continue };
        if (hub..=hub.saturating_add(5)).contains(&port) && serve["TCP"][at]["HTTPS"] == true && serve["AllowFunnel"][host] != true {
            out.push((port, format!("https://{}", host.strip_suffix(":443").unwrap_or(host))));
        }
    }
    out.sort_by_key(|(p, _)| (*p == hub, *p));
    out
}

/// Does a relic5 hub answer there? A port near the hub's may be any program's, and that one would get the code.
fn is_relic5(port: u16) -> bool {
    let got = agent(2).get(format!("http://127.0.0.1:{port}/login")).header("Accept", "text/html").call();
    got.ok().and_then(|mut r| r.body_mut().read_to_string().ok()).is_some_and(|b| b.contains("<title>Sign in to relic5</title>"))
}

/// Open the link by way of the file. The file stays, for the browser may read it after this command has ended: its code is spent then,
/// or it dies within two minutes. With no browser to read it, it goes.
fn by_file(link: &str) -> bool {
    match file(link) {
        Ok(f) => opened(f.as_os_str()) || {
            let _ = std::fs::remove_file(&f);
            false
        },
        Err(e) => {
            eprintln!("relic5: cannot write the page for the browser: {e}");
            false
        }
    }
}

/// The link as a page that goes there by itself: ~/.local/state/relic5/open.html, 0600 in a 0700 folder. Written beside and renamed,
/// so nobody finds half of it.
fn file(link: &str) -> std::io::Result<PathBuf> {
    let dir = PathBuf::from(hub::expand("~/.local/state/relic5"));
    std::fs::DirBuilder::new().recursive(true).mode(0o700).create(&dir)?;
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))?;   // one that was there before
    let (to, new) = (dir.join("open.html"), dir.join(format!("open.html.{}", std::process::id())));
    let _ = std::fs::remove_file(&new);
    std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&new)?.write_all(html(link).as_bytes())?;
    std::fs::rename(&new, &to)?;
    Ok(to)
}

fn html(link: &str) -> String {
    let l = link.replace('&', "&amp;").replace('"', "&quot;").replace('<', "&lt;");
    format!("<!doctype html><meta charset=\"utf-8\"><title>relic5</title><meta http-equiv=\"refresh\" content=\"0;url={l}\">\n<a href=\"{l}\">Open relic5</a>\n")
}

/// Hand a file or an address to this machine's own opener. false: there is none, or it could not
fn opened(what: &OsStr) -> bool {
    let mut c = Command::new(if cfg!(target_os = "macos") { "open" } else { "xdg-open" });
    c.arg(what).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).process_group(0);   // a Ctrl-C here is not the browser's
    // still running is good: xdg-open may stay as long as the browser does
    c.spawn().is_ok_and(|mut ch| ended(&mut ch, 1000) != Some(false))
}

/// Did it end well within that time; None: it still runs
fn ended(ch: &mut Child, ms: u64) -> Option<bool> {
    let t = Instant::now();
    loop {
        match ch.try_wait() {
            Ok(Some(st)) => return Some(st.success()),
            Ok(None) if t.elapsed() < Duration::from_millis(ms) => std::thread::sleep(Duration::from_millis(10)),
            _ => return None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_path_words_or_nothing() {
        for (what, want) in [
            ("", "/"),
            ("  ", "/"),
            ("coral budget", "/#tab=search&q=coral%20budget"),
            ("coral\n  budget", "/#tab=search&q=coral%20budget"),
            ("a&b=c#d 100%", "/#tab=search&q=a%26b%3Dc%23d%20100%25"),
            ("ไทย", "/#tab=search&q=%E0%B9%84%E0%B8%97%E0%B8%A2"),
            ("/r/2026-12/abc?at=3", "/r/2026-12/abc?at=3"),
            ("/#tab=search&q=x", "/#tab=search&q=x"),
            ("/#tab=search&q=coral budget%20x#3", "/#tab=search&q=coral%20budget%20x%233"),   // one # is the page's, a second is a character
            ("/#tab=search&q=ไ\"<", "/#tab=search&q=%E0%B9%84%22%3C"),
        ] {
            assert_eq!(page(what), want, "{what}");
        }
    }

    #[test]
    fn only_a_plain_loopback_address_gets_another_name() {
        for (u, want) in [
            ("http://127.0.0.1:8795", Some(8795)),
            ("http://localhost:8795/", Some(8795)),
            ("http://[::1]:8795", Some(8795)),
            ("https://127.0.0.1:8796", None),
            ("https://m6.example.ts.net:8796", None),
            ("http://m5.example.ts.net:8795", None),
            ("http://127.example.com:8795", None),
        ] {
            assert_eq!(loopback(u), want, "{u}");
        }
    }

    #[test]
    fn the_https_name_of_a_hub_on_this_machine() {
        let to = |p: &str| json!({"Handlers": {"/": {"Proxy": p}}});
        let at = |serve: Value| names(&serve, 8795);
        let tcp = json!({"443": {"HTTPS": true}, "8796": {"HTTPS": true}, "8800": {"HTTPS": true}, "80": {"HTTP": true}});
        // the serve port before the hub's own, and :443 goes without saying
        assert_eq!(
            at(json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": to("http://127.0.0.1:8795"), "m6.example.ts.net:8796": to("http://127.0.0.1:8797")}})),
            [(8797, "https://m6.example.ts.net:8796".to_string()), (8795, "https://m6.example.ts.net".to_string())]
        );
        assert_eq!(at(json!({"TCP": tcp, "Web": {"m6.example.ts.net:8800": to("http://localhost:8800/")}})), [(8800, "https://m6.example.ts.net:8800".to_string())]);
        for (why, serve) in [
            ("nothing is served", json!({})),
            ("another program's port", json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": to("http://127.0.0.1:8801")}})),
            ("a port below the hub's", json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": to("http://127.0.0.1:8794")}})),
            ("another machine", json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": to("http://192.0.2.7:8795")}})),
            ("not https", json!({"TCP": tcp, "Web": {"m6.example.ts.net:80": to("http://127.0.0.1:8795")}})),
            ("below a path", json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": {"Handlers": {"/relic5": {"Proxy": "http://127.0.0.1:8795"}}}}})),
            ("open to the internet", json!({"TCP": tcp, "Web": {"m6.example.ts.net:443": to("http://127.0.0.1:8795")}, "AllowFunnel": {"m6.example.ts.net:443": true}})),
        ] {
            assert_eq!(at(serve), [], "{why}");
        }
        assert_eq!(names(&Value::Null, 65535), []);
    }

    #[test]
    fn the_page_goes_to_the_link() {
        let h = html("https://m6.example.ts.net:8796/login#c=r5c_a-_&next=%2F\"<");
        assert_eq!(h.matches("https://m6.example.ts.net:8796/login#c=r5c_a-_&amp;next=%2F&quot;&lt;\"").count(), 2);
    }
}
