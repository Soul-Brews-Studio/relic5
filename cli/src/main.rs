//! relic5: the command line. The hub client is here, in Rust: search, show, recap, conversation, readings, handoff,
//! context, tail, pending, status, searched, trace, --version, `import` (one manual import), `memory` (relic5's memory notes) and `hindsight` (the Hindsight bank). Every other command (index, serve, seals,
//! seal-day, token, embed, mcp, tui, eval, gc, log, import repair-meta|relic3|relic3-links|jsonl-truth, --help) is
//! handed, with the same arguments (chain, at and arc too), to the Python core `relic5-core`, which stays the one implementation of the hub.
//! `link`, `links` and `sync` (the hub has machines import, #473) are here only.
//! Output, flags and exit codes match the Python CLI (src/relic5/cli.py); tests/test_rust_cli.py compares the two.
//! `open` (the page in the browser, signed in) is only here.
mod cmds;
mod core;
mod guarded;
mod hub;
mod import;
mod link;
mod memory;
#[cfg(feature = "native")]
mod native;
mod notes;
mod open;
mod top;
mod py;
mod searched;
mod snip;

use cmds::Args;

fn main() {
    unsafe {
        // like Python: a closed pipe (relic5 search … | head) ends quietly, Ctrl-C exits 130
        libc::signal(libc::SIGPIPE, libc::SIG_DFL);
    }
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let Some(cmd) = argv.first().cloned() else { core::exec(&argv) };   // no arguments: the core prints the help
    if matches!(cmd.as_str(), "--version" | "-V" | "version") {
        // the engine a no-hub search uses (#311): only a native build says so, so the default line stays the core's
        if cfg!(feature = "native") {
            println!("relic5 {} (engine rs)", env!("RELIC5_VERSION"));
        } else {
            println!("relic5 {}", env!("RELIC5_VERSION"));
        }
        return;
    }
    // the help of one command (#497), before any code of its own: the core has the text, as for `relic5 --help`, and says so when
    // it knows no such command. `import` and `link` have a longer one here. After a bare -- it is a word to search for
    let own = cmd == "link" || cmd == "import" && argv[1..].first().is_none_or(|a| a.starts_with('-'));
    if !own && argv[1..].iter().take_while(|a| *a != "--").any(|a| a == "-h" || a == "--help") {
        core::exec(&argv)
    }
    // by meaning (#541): the core asks the embedder of this Mac, with the code that `relic5 mcp` uses. After a bare -- it is a word
    if cmd == "search" && argv.iter().take_while(|a| *a != "--").any(|a| a == "--semantic") {
        core::exec(&argv)
    }
    let mut rest: Vec<String> = argv[1..].to_vec();
    let json = rest.iter().any(|a| a == "--json");
    rest.retain(|a| a != "--json");
    if matches!(cmd.as_str(), "search" | "show" | "conversation" | "readings" | "recap" | "handoff" | "pending" | "tail" | "status" | "searched" | "trace" | "context") {
        // embedded mode (#311): --local reads this machine's store with no hub, --hub asks the hub; --root names the store
        let local = rest.iter().any(|a| a == "--local");
        let hub_ = rest.iter().any(|a| a == "--hub");
        rest.retain(|a| a != "--local" && a != "--hub");
        let root = rest.iter().position(|a| a == "--root").map(|i| {
            let v = rest.get(i + 1).cloned();
            rest.drain(i..(i + 2).min(rest.len()));
            v
        });
        unsafe {
            // single-threaded here, before any other work
            if local {
                std::env::set_var("RELIC5_LOCAL", "1");
            }
            if hub_ {
                std::env::set_var("RELIC5_HUB", "1");
            }
            if let Some(Some(r)) = root {
                std::env::set_var("RELIC5_ROOT", r);
            }
        }
    }
    let has_id = !rest.is_empty();
    let r = match cmd.as_str() {
        "search" => cmds::search(Args(rest), json),
        "show" if has_id => cmds::show(Args(rest), json),
        "conversation" if has_id => cmds::conversation(Args(rest), json),
        "readings" => cmds::readings(Args(rest), json),
        "recap" if has_id => cmds::recap(Args(rest), json),
        "handoff" if has_id => cmds::handoff(Args(rest)),
        "pending" => cmds::pending(),
        "tail" => cmds::tail(Args(rest)),
        "status" => cmds::status(),
        "engine" => cmds::engine(Args(rest)),
        // where the last sessions of this repo left off, for a SessionStart hook (#352)
        "context" => cmds::context(Args(rest), json),
        // search what was already searched, and read trace chains (Nat, 2026-10-27)
        "searched" => searched::searched(Args(rest), json),
        "trace" => searched::trace(Args(rest), json),
        // the page in the browser, signed in with this machine's token (#475)
        "open" => open::main(Args(rest)),
        // relic5's own memory notes (the hub); Hindsight is its own command (Nat, 2026-10-26)
        "memory" => notes::main(rest, json),
        "hindsight" => memory::main(rest, json),
        // `relic5 import` alone (or with flags) is the manual import; `import repair-meta|relic3|…` is the core's
        "import" if rest.first().is_none_or(|a| a.starts_with('-')) => std::process::exit(import::main(&rest)),
        // the hub calls a machine, and it imports (#473)
        "link" => std::process::exit(link::link(&rest, json)),
        "links" => link::links(&rest, json),
        "sync" => link::sync(rest, json).map(|rc| std::process::exit(rc)),
        _ => core::exec(&argv),
    };
    if let Err(e) = r {
        e.exit();
    }
}
