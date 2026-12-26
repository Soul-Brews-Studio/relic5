import XCTest
@testable import AmmiCore

/// What the buttons say at the end, from what `relic5` really prints.
final class ResultsTests: XCTestCase {
    private func say(_ arguments: [String], _ code: Int32, _ lines: [String]) -> Outcome { Results.of(arguments, code: code, lines: lines, seconds: 34) }
    private func row(_ machine: String, _ state: String, _ line: String? = nil) -> String {
        #"{"machine":"\#(machine)","state":"\#(state)"\#(line.map { #","line":"\#($0)""# } ?? "")}"#
    }
    private let end = #"{"away":0,"failed":0,"machine":null,"ok":1,"state":"end"}"#

    func testAnImport() {
        XCTAssertEqual(say(["import"], 0, ["  push    ✓ 3.1s"]), .done("Sent in 34 s. The hub does the rest."))
        let red = "\u{1b}[38;2;255;90;90m", off = "\u{1b}[0m"
        let said = ["\u{1b}[?25l", "\u{1b}[2K  scan   \u{1b}[32m✓\(off) 1.2s", "\u{1b}[2K  push   \(red)✗ rc=255\(off) 3.2s  ssh: connect to host reef port 22: Operation timed out",
                    "╭─ ▓▒░ RELIC5·IMPORT ░▒▓ ─────╮", "│ push FAILED rc=255          │", "╰─────────────────────────────╯"]
        XCTAssertEqual(say(["import"], 1, said), .failed("Sending failed: ssh: connect to host reef port 22: Operation timed out"))
        XCTAssertEqual(say(["import"], 1, ["  extract ✗ rc=3 0.2s"]), .failed("Sorting failed: rc=3"))      // as the step is called in the panel
        XCTAssertEqual(say(["import"], 1, ["╭─ ▓▒░ RELIC5·IMPORT ░▒▓ ─────╮", "│ scan rc=1: no summary line from this run │", "╰──╯"]), .failed("Reading failed: scan rc=1: no summary line from this run"))
        // the scan says why at once, and what comes after it is no reason
        XCTAssertEqual(say(["import"], 1, ["relic-scan: another relic-scan is writing /x (wait for it, or use another --out)", "  extract ✗ rc=3 0.2s", "│ scan rc=1: no summary line from this run │"]),
                       .failed("Reading failed: another relic-scan is writing /x (wait for it, or use another --out)"))
        XCTAssertEqual(say(["import"], 2, ["relic5 import: no hub ssh target."]), .failed("This Mac is not set up to send: relic5 import: no hub ssh target."))
        XCTAssertEqual(say(["import"], 137, []), .failed("It ended with error 137"))
    }

    func testASync() {
        XCTAssertEqual(say(["sync", "tide", "--json"], 0, [row("tide", "called"), row("tide", "importing"), row("tide", "done", "imported in 31 s"), end]), .done("tide has sent, in 34 s. The hub does the rest."))
        XCTAssertEqual(say(["sync", "--all", "--json"], 0, [row("tide", "done"), row("harbor", "done"), row("reef", "called"), row("lagoon", "away"), end]),
                       .done("tide, harbor and reef have sent, in 34 s. Not there: lagoon."))
        XCTAssertEqual(say(["sync", "--all", "--json"], 0, [row("tide", "away"), row("harbor", "away"), end]), .note("tide and harbor are not there now."))
        XCTAssertEqual(say(["sync", "tide", "--json"], 1, [row("tide", "away", "not here"), end]), .note("tide is not there now."))
        XCTAssertEqual(say(["sync", "--all", "--json"], 1, [row("tide", "called"), row("harbor", "done"), row("tide", "failed", "push failed: rc=255"), row("lagoon", "failed", "x"), end]),
                       .failed("tide failed: push failed: rc=255. lagoon failed too. harbor has sent."))
        XCTAssertEqual(say(["sync", "--all", "--json"], 2, ["usage: relic5 sync <machine>… | --all"]), .failed("This Mac is not set up to send: usage: relic5 sync <machine>… | --all"))
    }
}
