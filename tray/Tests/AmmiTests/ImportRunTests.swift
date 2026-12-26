import SwiftUI
import XCTest
@testable import Ammi
@testable import AmmiCore

/// The import of this Mac while it runs: what a person reads of what `relic5 import` prints.
@MainActor
final class ImportRunTests: XCTestCase {
    private func states(_ r: ImportRun) -> [String] { r.steps.map { "\($0.name) \($0.state)" } }

    func testItsStepsFollowTheLines() {
        var r = ImportRun(since: Snapshot.now)
        XCTAssertEqual(states(r), ["Reading running", "Sorting waiting", "Sending waiting"])
        XCTAssertEqual(r.doing, "Looking for what is new.")
        func hear(_ s: String, _ at: Double) { r.hear(s, at: Snapshot.now.addingTimeInterval(at)) }
        hear("  scan ⠹ 14,920 entries walked · 61 homes · 0 .jsonl listed · 2s", 2)
        XCTAssertEqual(r.steps[0].detail, "14,920 files looked at")
        hear("run: scan 7.1s · new 14 · grown 6 · rewritten 1 · unchanged 30,857 · gone 0 · 1.80 GB to read", 7)
        XCTAssertEqual(r.steps[0].detail, "14 new and 7 longer, 1.80 GB")
        hear("run: done in 22.4s · 61,480 rows", 23)
        XCTAssertEqual(r.steps[0].seconds, 22.4)
        hear("  extract ⠋ 0.0s", 24)
        XCTAssertEqual(states(r), ["Reading done", "Sorting running", "Sending waiting"])
        hear("\u{1b}[2K  extract \u{1b}[32m✓\u{1b}[0m 8.1s", 31)
        hear("  push    ⠋ 0.0s", 31)
        XCTAssertEqual(r.steps[1].seconds, 8.1)
        XCTAssertEqual(r.doing, "Sending it to the hub.")
        XCTAssertEqual(r.steps[2].took(now: Snapshot.now.addingTimeInterval(41)), 10)
        hear("  push    ✓ 38.9s", 70)
        hear("│ 3 part(s) cut in 8.0s · 61,480 chunks · pushed 3 month files, 1.9 MB │", 70)
        hear("│ the hub indexes it now │", 70)
        XCTAssertEqual(states(r), ["Reading done", "Sorting done", "Sending done"])
        r.finish(.done("Sent."), at: Snapshot.now.addingTimeInterval(71))
        XCTAssertEqual(r.end, .done("14 new and 7 longer transcripts sent, in 1 min 11 s. The hub indexes them now."))
        XCTAssertEqual(r.times, ["scan": 22.4, "extract": 8.1, "push": 38.9])
    }

    func testALineThatOnlyCountsIsReplacedAsInATerminal() {
        var r = ImportRun(since: Snapshot.now)
        for l in ["first", "  extract ⠋ 0.0s", "  extract ⠙ 0.1s", "  extract ⠹ 0.2s", "  extract ✓ 0.3s", "\u{1b}[?25l", "", "╭─ ▓▒░ RELIC5·IMPORT ░▒▓ ───╮", "│ the hub indexes it now │", "╰──╯", "last"] { r.hear(l, at: Snapshot.now) }
        XCTAssertEqual(r.lines, ["first", "  extract ✓ 0.3s", "RELIC5·IMPORT", "the hub indexes it now", "last"])
        for i in 0..<900 { r.hear("line \(i)", at: Snapshot.now) }
        XCTAssertEqual(r.lines.count, ImportRun.most)
        XCTAssertEqual(r.lines.last, "line 899")
    }

    func testHowItEnds() {
        func end(_ lines: [String], _ outcome: Outcome = .done("Sent in 34 s. The hub does the rest.")) -> (Outcome?, [String]) {
            var r = ImportRun(since: Snapshot.now)
            for l in lines { r.hear(l, at: Snapshot.now.addingTimeInterval(20)) }
            r.finish(outcome, at: Snapshot.now.addingTimeInterval(34))
            r.hear("too late", at: Snapshot.now)
            XCTAssertFalse(r.lines.contains("too late"))
            return (r.end, states(r))
        }
        let none = "run: scan 7.1s · new 0 · grown 0 · rewritten 0 · unchanged 30,857 · gone 0 · 0 B to read", one = none.replacing("new 0", with: "new 1")
        XCTAssertEqual(end([none, "  push    ✓ 3s", "│ nothing new to push │", "│ nothing new for the hub to index │"]).0, .done("Nothing new on this Mac. It took 34 s."))
        XCTAssertEqual(end([none, "│ pushed 2 files of notes, settings and git history │", "│ the hub indexes it now │"]).0, .done("No new session on this Mac; notes or settings were sent, in 34 s."))
        XCTAssertEqual(end([one, "│ pushed 1 month files, 2 KB │"]).0, .done("1 new transcript sent, in 34 s. The hub does the rest."))
        XCTAssertEqual(end([one, "  index   ⠋ 0.1s", "  index   ✓ 9.0s", "  sync    ✓ 1.0s"]).1, ["Reading done", "Sorting waiting", "Sending waiting", "Indexing done", "Comparing done"])
        XCTAssertEqual(end([one, "  index   ✓ 9.0s"]).0, .done("1 new transcript sent, in 34 s. It can be found now."))
        XCTAssertEqual(end(["something new that nobody here knows"]).0, .done("Sent in 34 s. The hub does the rest."))
        // what went is not what was read: an import whose push failed has read its files, and the next one sends them
        let hub = "│ the hub indexes it now │", grown = none.replacing("grown 0", with: "grown 1"), keeps = "│ skip list: 303 sessions, 19,428 rows stay on this machine │"
        XCTAssertEqual(end([none, "│ 3 part(s) cut in 1.5s · pushed 3 month files, 1.9 MB │", hub]).0, .done("Sent what was still waiting here, in 34 s. The hub indexes it now."))
        XCTAssertEqual(end([none, "│ 0 parts cut · nothing new to push │", hub]).0, .done("Nothing new on this Mac. It took 34 s."))      // it indexes another Mac's
        XCTAssertEqual(end([grown, "│ 1 part(s) cut in 0.4s · pushed 1 month file, 0.0 MB │", hub, keeps]).0,
                       .done("1 longer transcript sent, without what the skip list keeps here, in 34 s. The hub indexes it now."))
        XCTAssertEqual(end([grown, "│ 0 parts cut · pushed 2 files of notes, settings and git history │", hub, keeps]).0,
                       .done("1 longer transcript, and nothing in it for the hub; notes or settings were sent, in 34 s."))
        XCTAssertEqual(end([grown, "│ 0 parts cut · nothing new to push │", keeps]).0, .done("1 longer transcript, and nothing in it for the hub. It took 34 s."))
        XCTAssertEqual(end([none, "│ not read: ~/Desktop, ~/Documents. macOS would first ask on the screen (docs/IMPORT.md) │", "│ 0 parts cut · nothing new to push │"]).0,
                       .done("Nothing new on this Mac. It took 34 s. Not looked at: ~/Desktop, ~/Documents."))
        XCTAssertEqual(end(["  extract ✓ 1s", "  push    ✗ rc=255 3.2s  ssh: connect to host reef port 22: timed out"], .failed("Sending failed: x")).1, ["Reading done", "Sorting done", "Sending failed"])
        XCTAssertEqual(end(["│ scan rc=1: no summary line from this run │"], .failed("x")).1, ["Reading failed", "Sorting waiting", "Sending waiting"])
        // the reading says why it ends, and the import goes on all the same
        XCTAssertEqual(end(["relic-scan: another relic-scan is writing /x (wait for it, or use another --out)", "  extract ⠋ 0.0s", "  extract ✓ 1s", "  push    ✓ 2s"], .failed("x")).1,
                       ["Reading failed", "Sorting done", "Sending done"])
        XCTAssertEqual(end(["  extract ⠋ 1s"], .note("Stopped.")).1, ["Reading done", "Sorting waiting", "Sending waiting"])
        XCTAssertEqual(end([], .failed("The relic5 command is not on this Mac.")).1.first, "Reading failed")
    }

    /// The programs print one unit for everything, and relic-scan draws a bar once a second.
    func testWhatTheProgramsPrint() {
        var r = ImportRun(since: Snapshot.now)
        for i in 1...40 { r.hear("  parse \(String(repeating: "━", count: i % 8))╸── \(i)%  \(i)/40 files · 0.0/0.0 GB", at: Snapshot.now) }
        XCTAssertEqual(r.lines.count, 1)
        r.hear("run: scan 1.2s · new 2 · grown 3 · rewritten 0 · unchanged 30,857 · gone 0 · 0.00 GB to read", at: Snapshot.now)
        XCTAssertEqual(r.lines.count, 1)
        XCTAssertEqual(r.steps[0].detail, "2 new and 3 longer")
        r.hear("│ 1 part(s) cut in 0.4s · pushed 1 month file, 0.0 MB │", at: Snapshot.now)
        XCTAssertEqual(r.steps[2].detail, "1 file")
    }

    /// One that failed is out until something of this Mac has reached the hub, by whichever way.
    func testOutUntilALaterOneWentThrough() {
        var r = ImportRun(since: Snapshot.now)
        r.finish(.failed("Sending failed: x"), at: Snapshot.now.addingTimeInterval(60))
        func title(_ pushed: Double?) -> String {
            var s = Snapshot.base
            for i in s.status!.machines.indices where s.status!.machines[i].name == s.machine { s.status!.machines[i].pushedAt = pushed.map { Snapshot.now.addingTimeInterval($0) } }
            return HeaderView.words(s, now: Snapshot.now, run: r).0
        }
        for before in [nil, -600, 30] as [Double?] { XCTAssertEqual(title(before), "This Mac is not in yet.") }
        XCTAssertNotEqual(title(300), "This Mac is not in yet.")
    }

    /// The hub has called this Mac and it reads already: a second import would only be in its way.
    func testNoSecondOneWhileTheHubsRuns() throws {
        let m = Model(sample: Snapshot.base)
        func call(_ state: String) throws { m.scene.linked = LinkedMachine.list(try J(data: Data(#"{"links": [{"machine": "\#(m.scene.machine)", "online": true, "call": {"id": "1", "state": "\#(state)", "step": "scan"}}]}"#.utf8))) }
        XCTAssertFalse(m.busy)
        try call("running")
        XCTAssertTrue(m.busy)
        m.importHere()
        XCTAssertFalse(m.task.isRunning)
        try call("done")
        XCTAssertFalse(m.busy)
    }

    /// Like a terminal: at the end while lines come, and left alone while somebody reads further up.
    func testTheOutputStaysAtItsEnd() throws {
        let m = Model(sample: Snapshot.base)
        func show(_ n: Int) {
            var r = ImportRun(since: Snapshot.now)
            for i in 0..<n { r.hear("line \(i)", at: Snapshot.now) }
            m.importing = r
            RunLoop.main.run(until: Date().addingTimeInterval(0.15))
        }
        m.showRun = true
        show(30)                                                                          // all of it is there before anybody looks, as when a finished one is opened
        let host = NSHostingView(rootView: PanelView(model: m, still: true, now: Snapshot.now))
        let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 392, height: 900), styleMask: .borderless, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        func scrolls(_ v: NSView) -> [NSScrollView] { (v as? NSScrollView).map { [$0] } ?? v.subviews.flatMap(scrolls) }
        let s = try XCTUnwrap(scrolls(host).first { abs($0.frame.height - OutputBox.height) < 1 })
        func below() -> CGFloat { (s.documentView?.frame.height ?? 0) - s.contentView.bounds.maxY }
        XCTAssertGreaterThan(s.documentView!.frame.height, OutputBox.height * 2)
        XCTAssertEqual(below(), 0, accuracy: 1)
        show(31)
        XCTAssertEqual(below(), 0, accuracy: 1)
        show(60)
        XCTAssertEqual(below(), 0, accuracy: 1)
        s.contentView.scroll(to: CGPoint(x: 0, y: 40))
        s.reflectScrolledClipView(s.contentView)
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        show(80)
        XCTAssertEqual(s.contentView.bounds.minY, 40, accuracy: 1)
    }

    func testHowFarItIs() {
        let last = ["scan": 20.0, "extract": 10, "push": 70]
        var r = ImportRun(since: Snapshot.now)
        func at(_ s: Double) -> Date { Snapshot.now.addingTimeInterval(s) }
        XCTAssertNil(r.share(now: at(5), last: [:]))                                       // the first one: nobody knows
        XCTAssertEqual(r.share(now: at(10), last: last)!, 0.1, accuracy: 0.001)
        XCTAssertEqual(r.left(now: at(10), last: last)!, 90, accuracy: 0.001)
        XCTAssertEqual(r.share(now: at(300), last: last)!, 0.2, accuracy: 0.001)           // it takes longer than the last time: it waits at its own end
        r.hear("  extract ⠋ 0.0s", at: at(12))
        XCTAssertEqual(r.share(now: at(12), last: last)!, 0.2, accuracy: 0.001)            // it was faster: on to the next
        r.hear("  push    ⠋ 0.0s", at: at(20))
        XCTAssertEqual(r.share(now: at(900), last: last)!, 0.97, accuracy: 0.001)          // full is only the end
        r.finish(.done("x"), at: at(901))
        XCTAssertEqual(r.share(now: at(902), last: last), 1)
    }

    /// The whole way with a program in the place of relic5: what it prints is on the panel while it runs, and the end after it.
    func testAnImportFromTheClickToTheEnd() async throws {
        let bin = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: bin, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: bin) }
        let program = bin.appendingPathComponent("relic5"), go = bin.appendingPathComponent("go")
        try """
        #!/bin/sh
        printf '  scan ⠋ 12 entries walked · 1 homes · 0 .jsonl listed · 0s\\r'
        echo 'run: scan 0.1s · new 2 · grown 0 · rewritten 0 · unchanged 3 · gone 0 · 4 KB to read'
        while [ ! -e '\(go.path)' ]; do sleep 0.05; done
        printf '\\r\\033[2K  push    ⠋ 0.0s\\r\\033[2K  push    ✓ 0.2s\\n'
        echo '│ the hub indexes it now │'
        """.write(to: program, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: program.path)
        let places = Commands.places
        Commands.places = [bin.path, "/bin", "/usr/bin"]
        defer { Commands.places = places }
        let m = Model(sample: Snapshot.base)
        m.panelOpen = true
        m.importHere()
        XCTAssertTrue(m.task.isRunning)
        XCTAssertTrue(m.showRun)
        for _ in 0..<400 where m.importing?.steps[0].detail != "2 new, 4 KB" { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(m.importing?.steps[0].detail, "2 new, 4 KB")
        XCTAssertEqual(HeaderView.words(m.scene, now: Date(), run: m.importing).0, "Looking for what is new.")
        m.importHere()                                                                    // a second click while it runs is none
        m.closeImport()                                                                   // and it cannot be closed
        XCTAssertNotNil(m.importing)
        try Data().write(to: go)
        for _ in 0..<600 where m.task.isRunning { try await Task.sleep(for: .milliseconds(10)) }
        guard case .done(let said) = m.importing?.end else { return XCTFail("\(String(describing: m.importing?.end))") }
        XCTAssertTrue(said.hasPrefix("2 new transcripts sent, in ") && said.hasSuffix("The hub indexes them now."), said)
        XCTAssertFalse(m.showRun)                                                         // it went well: one line
        m.closeImport()
        XCTAssertNil(m.importing)
    }
}
