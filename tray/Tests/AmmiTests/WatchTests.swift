import AppKit
import XCTest
@testable import Ammi
@testable import AmmiCore

/// A hub as the app meets it: its log holds every line of a job and gives the last one (src/relic5/jobs.py, read), and its status
/// comes out of memory first and is made anew behind that (src/relic5/swr.py).
final class FakeHub {
    var now = When.parse("2026-12-25T15:00:00Z")!
    var knowsSince = true                                             // false: a hub from before #472
    var months: [String] = [], pending = 0, indexRuns = false, embedRuns = false, answers = true
    var warnings: [String]?                                           // nil: those of the sample
    var said: Int?                                                    // messages in the hour that runs; nil: a hub without the count
    private var lines: [[String: Any]] = [], kept: (Date, String)?, counted: (Date, String)?
    var gone = Set<String>()                                          // jobs that are over without a last line
    private(set) var asked: [String: Int] = [:]

    func say(_ job: String, _ state: String, _ message: String = "", done: Int? = nil, total: Int? = nil) {
        lines.append(["job": job, "verb": String(job.prefix { $0 != "-" }), "state": state, "at": When.stamp(now), "host": "reef", "message": message, "done": done as Any? ?? NSNull(), "total": total as Any? ?? NSNull(), "unit": "texts"])
    }
    private var jobs: [[String: Any]] {
        var last: [String: [String: Any]] = [:], began: [String: Any] = [:]
        for l in lines { let id = l["job"] as! String; if began[id] == nil { began[id] = l["at"] }; last[id] = knowsSince ? l.merging(["since": began[id]!]) { $1 } : l }
        return last.values.sorted { ($0["at"] as! String, $0["job"] as! String) > ($1["at"] as! String, $1["job"] as! String) }
    }
    private func text(_ v: Any) -> String { String(decoding: try! JSONSerialization.data(withJSONObject: v), as: UTF8.self) }
    private func status() -> String {
        var j = try! JSONSerialization.jsonObject(with: Data(StatusTests.answer.utf8)) as! [String: Any]
        j["jobs"] = ["running": jobs.filter { ["start", "progress"].contains($0["state"] as! String) && !gone.contains($0["job"] as! String) }, "recent": Array(jobs.prefix(10))]
        if let warnings { j["warnings"] = warnings }
        j["queue"] = ["auto": true, "index": ["months": months, "also": [], "running": indexRuns, "last": ["at": "2026-12-25T14:00:00Z", "seconds": 240]],
                      "embed": ["pending": pending, "running": embedRuns, "embedder": "reef-ane"]]
        return text(j)
    }
    func answer(_ r: URLRequest) -> (Int, [String: String], String) {
        let path = r.url!.path(), n = URLComponents(url: r.url!, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "n" }?.value ?? ""
        asked[path + n, default: 0] += 1
        guard answers else { return (0, [:], "") }
        switch path {
        case "/api/log": return (200, [:], text(Array(jobs.prefix(Int(n) ?? 100))))
        case "/api/status":
            let have = kept
            if have == nil || now.timeIntervalSince(have!.0) >= 10 { kept = (now, status()) }
            return (200, [:], (have ?? kept!).1)
        case "/api/activity" where said != nil:
            let have = counted
            if have == nil || now.timeIntervalSince(have!.0) >= 60 { counted = (now, text(["buckets": [hour], "series": [["counts": [hour: said!]]]])) }
            return (200, [:], (have ?? counted!).1)
        default: return (404, [:], "{}")
        }
    }
    private var hour: String { String(When.stamp(now.addingTimeInterval(7 * 3600)).prefix(13)) }   // Bangkok's
}

@MainActor
final class WatchTests: XCTestCase {
    private let hub = FakeHub()
    private var m: Model!

    override func setUp() async throws {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString), conf = home.appendingPathComponent(".config/relic5")
        try FileManager.default.createDirectory(at: conf, withIntermediateDirectories: true)
        for (name, text) in [("hub-url", "https://reef.example:8796\n"), ("token", "secret-1\n"), ("machine", "reef\n")] { try text.write(to: conf.appendingPathComponent(name), atomically: true, encoding: .utf8) }
        addTeardownBlock { try? FileManager.default.removeItem(at: home) }
        let hub = hub
        (Stub.answer, Stub.asked, Stub.delay) = ({ hub.answer($0) }, [], 0)
        m = Model(client: HubClient(files: HubFiles(env: [:], home: home.path), protocols: [Stub.self]))
    }

    /// The loop of the app without its waiting: asks, and asks again two seconds later for as long as the hub owes it an answer.
    private func look(after seconds: Double) async {
        hub.now += seconds
        await m.refresh(now: hub.now)
        while m.owed > 0 { hub.now += 2; await m.refresh(now: hub.now) }
    }
    private var popup: Bool { m.scene.busySince.map { m.popupOpen || hub.now.timeIntervalSince($0) > 8 } ?? false }

    func testAnIndexOfFourMinutesLastsFourMinutes() async throws {
        for knows in [true, false] {
            hub.knowsSince = knows
            await look(after: 60)
            let t0 = hub.now, id = "index-\(knows)"
            hub.indexRuns = true
            var out: [Bool] = [], next = 0.0
            for step in 0..<48 {                                      // four minutes, asked every five seconds; a line now and then
                if Double(step) * 5 >= next { hub.say(id, step == 0 ? "start" : "progress"); next += [5, 25, 40, 10, 15][step % 5] }
                await look(after: 5)
                XCTAssertEqual(m.scene.work?.since, t0, "\(knows) \(step)")
                out.append(popup)
                if popup { m.popupOpen = true }
            }
            XCTAssertEqual(out.firstIndex(of: true).map { out[$0...].contains(false) }, false, "the popup comes once and stays")
            hub.say(id, "done")
            hub.indexRuns = false
            await look(after: 5)
            XCTAssertNil(m.scene.work)
            XCTAssertTrue(m.scene.ended?.hasPrefix("Done in 4 min") ?? false, m.scene.ended ?? "-")
            XCTAssertEqual(HeaderView.words(m.scene, now: hub.now).0, "All caught up.")
            m.popupOpen = false
        }
    }

    func testAPushItsIndexAndTheEmbeddingAreOnePieceOfWork() async throws {
        await look(after: 60)
        XCTAssertEqual(m.scene.mood, .fine)
        let t0 = hub.now
        var titles: [String] = []
        func step(_ seconds: Double, _ change: () -> Void) async { change(); await look(after: seconds); titles.append(m.scene.work?.title ?? m.scene.mood.rawValue) }
        await step(5) { hub.say("push-1", "start", "machine harbor") }
        await step(5) { hub.say("push-1", "done", "machine harbor"); hub.months = ["2026-12"] }       // and the index has not begun
        await step(5) { hub.say("index-1", "start"); hub.indexRuns = true }
        await step(60) { hub.say("index-1", "progress", "fts") }
        await step(5) { hub.say("index-1", "done"); hub.indexRuns = false; hub.months = []; hub.pending = 187 }
        await step(5) { hub.say("embed-1", "start"); hub.embedRuns = true }
        await step(20) { hub.say("embed-1", "progress", done: 64, total: 187) }
        XCTAssertEqual(m.scene.work?.detail, "64 of 187 texts")
        XCTAssertEqual(m.scene.busySince, t0)
        XCTAssertNil(m.scene.happyUntil)
        await step(5) { hub.say("embed-1", "done"); hub.embedRuns = false; hub.pending = 0 }
        XCTAssertEqual(titles, ["harbor is sending", "harbor is sending", "Indexing what harbor sent", "Indexing what harbor sent", "Indexing what harbor sent", "Embedding what is new", "Embedding what is new", "fine"])
        XCTAssertEqual(m.scene.ended, "Done in \(When.duration(hub.now.timeIntervalSince(t0)))")
        XCTAssertNotNil(m.scene.happyUntil)
    }

    func testWhatWaitsIsNoEnd() async throws {
        hub.say("index-1", "start"); hub.indexRuns = true
        await look(after: 5)
        hub.say("index-1", "done"); hub.indexRuns = false; hub.pending = 300
        await look(after: 5)
        XCTAssertEqual(m.scene.mood, .working)                         // the embedding begins in a moment
        for _ in 0..<12 { await look(after: 5) }                        // it does not
        XCTAssertEqual(m.scene.mood, .fine)
        XCTAssertNil(m.scene.happyUntil)
        XCTAssertEqual(HeaderView.words(m.scene, now: hub.now).0, "Everything can be found by its words.")
    }

    /// A push that breaks off leaves no work, and what needs somebody may be the same as before: that is no "Everything is in" (#536).
    func testOnlyAPushThatArrivedIsCelebrated() async throws {
        await look(after: 60)
        hub.say("push-1", "start", "machine tide")
        await look(after: 10)
        m.popupOpen = true
        hub.gone = ["push-1"]                                          // its process is gone, and the log has no end of it
        hub.say("backup-1", "done")                                    // something else in the log, so that the status is asked for at once
        await look(after: 20)
        XCTAssertNil(m.scene.work)
        XCTAssertNil(m.scene.happyUntil, "it never ended")
        XCTAssertNil(m.scene.ended)
        for (id, end, well) in [("push-2", "error", false), ("push-3", "error", false), ("push-4", "done", true)] {       // the second failure is no new need
            hub.say(id, "start", "machine tide")
            await look(after: 10)
            XCTAssertEqual(m.scene.work?.title, "tide is sending")
            hub.say(id, end, "machine tide")
            await look(after: 5)
            XCTAssertNil(m.scene.work)
            XCTAssertEqual(m.scene.happyUntil != nil, well, id)
            XCTAssertEqual(m.scene.ended != nil, well, id)
        }
    }

    func testAtRestOnlyTheEndOfTheLogIsRead() async throws {
        hub.say("push-1", "done", "machine harbor")
        for _ in 0..<20 { await look(after: 15) }
        XCTAssertEqual(hub.asked["/api/status"], 1)
        XCTAssertEqual(hub.asked["/api/log20"], 19)
        hub.say("push-2", "done", "machine tide")                      // over before anybody saw it run
        await look(after: 15)
        XCTAssertEqual(hub.asked["/api/status"], 3)                    // the first answer was the one from before
        XCTAssertEqual(m.scene.status?.recent.first?.id, "push-2")
        for _ in 0..<5 { await look(after: 15) }
        XCTAssertEqual(hub.asked["/api/status"], 3)
    }

    /// 2026-12-26: the panel said 6,233 messages, and the hub had 6,830. It gives the count that it has ready and makes the new one behind it.
    func testTheCountIsTheOneFromNow() async throws {
        hub.said = 100
        await look(after: 5)
        XCTAssertEqual(m.scene.activity?.total, 100)                   // nobody had asked before
        hub.said = 160
        await look(after: 1000)
        await look(after: 1)
        XCTAssertEqual(m.scene.activity?.total, 160)
        let asked = hub.asked["/api/activity"]
        for _ in 0..<40 { await look(after: 15) }                       // ten minutes in which nobody looks
        XCTAssertEqual(hub.asked["/api/activity"], asked)
        hub.say("index-1", "start"); hub.indexRuns = true
        await look(after: 30)
        hub.say("index-1", "done"); hub.indexRuns = false; hub.said = 900
        await look(after: 5); await look(after: 1)
        XCTAssertEqual(m.scene.ended?.hasPrefix("Done in"), true)
        XCTAssertEqual(m.scene.activity?.total, 900)                   // what came in is counted when the work is done
    }

    func testAMacThatWakesUpHasTimeForItsNetwork() async throws {
        m.patience = .milliseconds(60)
        await look(after: 5)
        hub.answers = false
        await look(after: 3); await look(after: 3)
        XCTAssertEqual(m.scene.mood, .fine)
        try await Task.sleep(for: .milliseconds(80))
        await look(after: 3)
        XCTAssertEqual(m.scene.mood, .down)
        hub.answers = true
        await look(after: 3)
        XCTAssertEqual(m.scene.mood, .fine)
    }

    func testTheNewsDoesNotWaitForTheChart() async throws {
        let hub = hub, slow = DispatchSemaphore(value: 0)
        Stub.answer = { r in if r.url!.path().hasSuffix("/links") { slow.wait() }; return hub.answer(r) }
        let t = Task { await m.refresh(now: hub.now) }
        for _ in 0..<200 where m.scene.status == nil { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(m.scene.status?.hub, "reef")
        slow.signal()
        await t.value
    }

    // MARK: the search

    func testTheSearchIsQuietAgain() async throws {
        (Stub.answer, Stub.delay) = ({ _ in (200, [:], #"{"hits": [{"uid": "a1", "text_snippet": "coral", "partition": "2026-12"}]}"#) }, 0.2)
        let f = Finder()
        f.client = m.client
        f.query = "coral"
        for _ in 0..<3 { f.now(); try await Task.sleep(for: .milliseconds(50)) }                         // return, three times
        XCTAssertTrue(f.busy)
        try await Task.sleep(for: .milliseconds(300))
        XCTAssertEqual([f.hits.count, Stub.asked.count], [1, 1])
        XCTAssertFalse(f.busy)
        f.query = "corals"
        f.now()
        try await Task.sleep(for: .milliseconds(50))
        XCTAssertTrue(f.busy)
        f.query = "coral"                                               // back again, while the hub looks for the longer word
        XCTAssertFalse(f.busy)
        try await Task.sleep(for: .milliseconds(300))
        XCTAssertEqual([f.asked, "\(f.busy)", "\(f.hits.count)"], ["coral", "false", "1"])
    }

    func testASearchWithoutAnAnswerSaysWhatToDo() async throws {
        let f = Finder()
        f.client = m.client
        func says(_ word: String) async throws -> String {
            f.query = word
            f.now()
            try await until { !f.busy && f.trouble != nil }
            defer { f.clear() }
            return f.trouble ?? ""
        }
        Stub.answer = { _ in (0, [:], "") }
        let away = try await says("coral")
        XCTAssertEqual(away, "The hub gave no answer. Return tries again.")
        for code in [401, 403] {
            Stub.answer = { _ in (code, [:], "{}") }
            let refused = try await says("coral")
            XCTAssertEqual(refused, "The hub does not know this Mac. It wants a token for reef in ~/.config/relic5/token.")
        }
        try FileManager.default.removeItem(atPath: m.client.files.hubURLFile)
        let none = try await says("coral")
        XCTAssertEqual(none, "This Mac has no hub yet. Write its address into ~/.config/relic5/hub-url, one line, for example https://hub.example.ts.net:8796")
        await m.refresh(); await m.refresh()                            // and the panel says the same without a search
        XCTAssertEqual(HeaderView.words(m.scene, now: hub.now).0 + " " + HeaderView.words(m.scene, now: hub.now).1, none)
    }

    // MARK: the address of the page

    func testAHubThatMovedIsOpenedAtItsNewPlace() async throws {
        var opened: [String] = []
        m.open = { opened.append($0.absoluteString) }
        for host in ["reef", "atoll"] {
            try "https://\(host).example:8796\n".write(toFile: m.client.files.hubURLFile, atomically: true, encoding: .utf8)
            m.visit("/")
            for _ in 0..<200 where opened.last?.contains(host) != true { try await Task.sleep(for: .milliseconds(10)) }
        }
        XCTAssertEqual(opened, ["https://reef.example:8796/", "https://atoll.example:8796/"])
    }

    // MARK: keys

    private func press(_ code: UInt16, _ characters: String = "", _ plain: String = "", _ flags: NSEvent.ModifierFlags = []) -> NSEvent {
        NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0, windowNumber: 0, context: nil, characters: characters, charactersIgnoringModifiers: plain, isARepeat: false, keyCode: code)!
    }

    func testTheListOfWarningsIsClosedUntilSomebodyClicks() async {
        var s = Scene()
        s.notes = ["load: 11 over 15 min on 12 cpus", "readings: x"]
        XCTAssertEqual(s.warnings, "2 warnings")
        s.needs = [Need(id: "x", title: "atoll sends nothing", detail: "", ask: "")]
        XCTAssertEqual(s.warnings, "2 more warnings")      // that one stands above, so the hub's page says 3
        s.notes = ["load: 11 over 15 min on 12 cpus"]
        XCTAssertEqual(s.warnings, "1 more warning")
        // open in one panel is not open in the next one (#498)
        defer { m = nil }
        m.panelOpen = true
        m.showNotes = true
        m.panelOpen = false
        XCTAssertFalse(m.showNotes)
        // and a list that got empty while somebody read it does not open for the next warning
        m.showNotes = true
        hub.warnings = []
        await look(after: 1)
        XCTAssertEqual(m.scene.notes, [])
        XCTAssertFalse(m.showNotes)
    }

    func testTheHubsNameIsFoundWhenTailscaleStartsLater() async throws {
        let bin = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString), places = Commands.places
        try FileManager.default.createDirectory(at: bin, withIntermediateDirectories: true)
        defer { Commands.places = places; m = nil; try? FileManager.default.removeItem(at: bin) }   // without the model its loop ends
        Commands.places = [bin.path, "/usr/bin", "/bin"]
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString), conf = base.appendingPathComponent(".config/relic5")
        try FileManager.default.createDirectory(at: conf, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: base) }
        for (name, text) in [("hub-url", "http://127.0.0.1:8795\n"), ("token", "secret-1\n")] { try text.write(to: conf.appendingPathComponent(name), atomically: true, encoding: .utf8) }
        m = Model(client: HubClient(files: HubFiles(env: [:], home: base.path), protocols: [Stub.self]))
        m.start()
        try await until { !self.m.scene.address.isEmpty }
        XCTAssertEqual(m.scene.address, "http://127.0.0.1:8795")
        let f = bin.appendingPathComponent("tailscale")
        try "#!/bin/sh\necho '{\"Web\":{\"reef.example.ts.net:8796\":{\"Handlers\":{\"/\":{\"Proxy\":\"http://127.0.0.1:8797\"}}}}}'\n".write(to: f, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: f.path)
        m.panelOpen = true                                  // nobody has to start the app again
        try await until { self.m.scene.address == "https://reef.example.ts.net:8796" }
        // an address that a person wrote down goes first
        UserDefaults.standard.setVolatileDomain(["web": "https://atoll.example"], forName: UserDefaults.argumentDomain)
        defer { UserDefaults.standard.removeVolatileDomain(forName: UserDefaults.argumentDomain) }
        await m.refresh()
        XCTAssertEqual(m.scene.address, "https://atoll.example")
    }
    /// Looks every 20 ms, for ten seconds at most.
    private func until(_ done: @escaping () -> Bool, line: UInt = #line) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(done(), line: line)
    }

    func testPasteOnAThaiKeyboard() {
        XCTAssertEqual(KeyPanel.edit(press(9, "v", "อ", .command)), #selector(NSText.paste(_:)))
        XCTAssertEqual(KeyPanel.edit(press(9, "v", "v", .command)), #selector(NSText.paste(_:)))
        XCTAssertNil(KeyPanel.edit(press(9, "v", "v", [.command, .option])))
        XCTAssertNil(KeyPanel.edit(press(9, "อ", "อ")))
    }

    func testAWordThatIsBeingComposedAndTheWordsFromBefore() throws {
        _ = NSApplication.shared
        let c = PanelController(model: m), p = c.build()               // built, never on the screen
        p.contentView!.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        func field(_ v: NSView) -> NSTextField? { (v as? NSTextField).flatMap { $0.isEditable ? $0 : nil } ?? v.subviews.lazy.compactMap(field).first }
        XCTAssertTrue(p.makeFirstResponder(try XCTUnwrap(field(p.contentView!))))
        let e = try XCTUnwrap(p.firstResponder as? NSTextView), end = NSRange(location: NSNotFound, length: 0)
        e.insertText("coral", replacementRange: end)
        e.setMarkedText("´", selectedRange: NSRange(location: 1, length: 0), replacementRange: end)
        for code in [125, 126, 36, 53] as [UInt16] { XCTAssertFalse(c.key(press(code)), "\(code)") }     // for the input method
        e.unmarkText()
        XCTAssertTrue(c.key(press(125)))
        c.selectAll()                                                    // as when the panel opens
        e.insertText("budget", replacementRange: end)
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        XCTAssertEqual(m.finder.query, "budget")
    }
}

/// The app starts this Mac's `relic5`: here a stand-in that does what the first word of its file says.
@MainActor
final class CommandTests: XCTestCase {
    private var dir = URL(fileURLWithPath: "/")
    private let places = Commands.places

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        Commands.places = [dir.path, "/usr/bin", "/bin"]
    }
    override func tearDown() async throws {
        Commands.places = places
        try? FileManager.default.removeItem(at: dir)
    }
    private func relic5(_ does: String) throws {
        let f = dir.appendingPathComponent("relic5")
        try "#!/bin/sh\necho \"$*\" >> \(dir.path)/calls\n\(does)\n".write(to: f, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: f.path)
    }
    private var calls: [String] { ((try? String(contentsOf: dir.appendingPathComponent("calls"), encoding: .utf8)) ?? "").split(separator: "\n").map(String.init) }
    private var child: Int32? { (try? String(contentsOf: dir.appendingPathComponent("child"), encoding: .utf8)).flatMap { Int32($0.trimmingCharacters(in: .whitespacesAndNewlines)) } }
    private func lives(_ pid: Int32) -> Bool { kill(pid, 0) == 0 }

    func testAChildThatStaysDoesNotHoldTheEnd() async throws {
        try relic5("echo sent; sleep 30 & exit 0")
        let t0 = Date(), end = await Commands().run(["import"]) { _ in }
        guard case .done = end else { return XCTFail("\(end)") }
        XCTAssertLessThan(Date().timeIntervalSince(t0), 6)
    }

    /// Ten frames a second are no lines: the one with the reason is still there after minutes of them.
    func testTheReasonStays() async throws {
        let frames = "i=0; while [ $i -lt 400 ]; do printf '  push    ⠋ %ss\\r' $i; i=$((i+1)); done"
        try relic5("\(frames); echo; echo '  extract ✗ rc=3 0.2s'; \(frames); echo; echo '│ ▸ relic5 search …   ▸ https://reef.example:8796 │'; exit 1")
        let end = await Commands().run(["import"]) { _ in }
        XCTAssertEqual(end, .failed("Sorting failed: rc=3"))
    }

    func testStopEndsItAndWhatItStarted() async throws {
        try relic5("sleep 300 & echo $! > \(dir.path)/child; wait")
        let c = Commands(), t0 = Date()
        async let end = c.run(["import"]) { _ in }
        for _ in 0..<300 where child == nil { try await Task.sleep(for: .milliseconds(10)) }
        let below = try XCTUnwrap(child)
        XCTAssertTrue(lives(below))
        c.stop()
        let said = await end
        XCTAssertEqual(said, .note("Stopped. The next import goes on from there."))
        XCTAssertLessThan(Date().timeIntervalSince(t0), 5)
        for _ in 0..<100 where lives(below) { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertFalse(lives(below))
        try relic5("echo again")
        let next = await c.run(["import"]) { _ in }                      // and the next one is not taken for stopped
        guard case .done = next else { return XCTFail("\(next)") }
    }

    func testALinkThatEndsIsNotStartedAtEveryAnswer() async throws {
        try relic5("echo 'relic5: unknown command: link' >&2; exit 2")
        let link = Link()
        for _ in 0..<6 { link.set(true); try await Task.sleep(for: .milliseconds(120)) }
        XCTAssertEqual(calls, ["link --json --stdin-alive"])
        XCTAssertEqual(link.state, .unknown)
        XCTAssertTrue(link.state.words(machine: "tide").contains("too old"))
        link.set(false)
        link.set(true)                                                   // switched off and on: at once
        for _ in 0..<100 where calls.count < 2 { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(calls.count, 2)
        link.stop()
    }

    func testWhyThereIsNoLine() async throws {
        let link = Link()
        link.set(true)
        XCTAssertEqual(link.state, .missing)
        XCTAssertTrue(link.state.words(machine: "tide").contains("just cli"))
        link.stop()
        try relic5("echo 'relic5 link: another one of this account runs already' >&2; exit 75")
        link.set(true)
        for _ in 0..<100 where link.state == .starting { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(link.state, .another)                             // as it should be: nothing is too old
        XCTAssertFalse(link.state.words(machine: "tide").contains("too old"))
        link.stop()
    }

    // MARK: quitting (#536)

    func testOnlyAnImportThatAPersonStartedIsAskedAbout() async throws {
        try relic5("sleep 300 & echo $! > \(dir.path)/child; wait")
        let m = Model(client: HubClient(files: HubFiles(env: [:], home: dir.path), protocols: [Stub.self]))
        Stub.answer = { _ in (404, [:], "{}") }
        XCTAssertFalse(m.importsForAPerson)
        for quietly in [true, false] {
            try? FileManager.default.removeItem(at: dir.appendingPathComponent("child"))
            m.importHere(quietly: quietly)
            XCTAssertEqual(m.importsForAPerson, !quietly)
            for _ in 0..<300 where child == nil { try await Task.sleep(for: .milliseconds(10)) }
            let below = try XCTUnwrap(child)
            await m.stopAndWait()
            XCTAssertFalse(m.importsForAPerson)
            XCTAssertFalse(m.task.isRunning, "it has ended before the app does")
            for _ in 0..<100 where lives(below) { try await Task.sleep(for: .milliseconds(10)) }
            XCTAssertFalse(lives(below))
        }
        m.sync("tide")                                                   // a call: the machine goes on by itself
        XCTAssertTrue(m.task.isRunning)
        XCTAssertFalse(m.importsForAPerson)
        await m.stopAndWait()
    }

    func testALogoutIsNeverHeldUp() {
        XCTAssertTrue(Quit.asks(startedByAPerson: true, reason: nil))
        XCTAssertFalse(Quit.asks(startedByAPerson: false, reason: nil))
        func event(_ id: Int, why: Int? = nil) -> NSAppleEventDescriptor {
            let e = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(id), targetDescriptor: nil, returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
            if let why { e.setParam(NSAppleEventDescriptor(enumCode: OSType(why)), forKeyword: AEKeyword(kAEQuitReason)) }
            return e
        }
        for why in [kAEReallyLogOut, kAELogOut, kAERestart, kAEShutDown] {
            let r = Quit.reason(event(Int(kAEQuitApplication), why: Int(why)))
            XCTAssertEqual(r, OSType(why))
            XCTAssertFalse(Quit.asks(startedByAPerson: true, reason: r))
        }
        XCTAssertNil(Quit.reason(nil))                                   // the menu, or ⌘Q
        XCTAssertNil(Quit.reason(event(Int(kAEQuitApplication))))        // a script
        XCTAssertNil(Quit.reason(event(Int(kAEReopenApplication), why: Int(kAEShutDown))))
    }

    func testTheEndOfTheOldLinkLeavesTheNewOneAlone() async throws {
        try relic5("trap '' TERM; echo '{\"event\":\"online\"}'; sleep 1; exit 0")
        let link = Link()
        link.set(true)
        for _ in 0..<100 where link.state != .online { try await Task.sleep(for: .milliseconds(20)) }
        link.set(false)
        try relic5("echo $$ > \(dir.path)/child; echo '{\"event\":\"online\"}'; exec cat > /dev/null")
        link.set(true)
        try await Task.sleep(for: .milliseconds(1500))                   // the first one has ended meanwhile
        XCTAssertEqual(link.state, .online)
        let new = try XCTUnwrap(child)
        XCTAssertTrue(lives(new))
        link.stop()                                                      // and the new one can still be ended
        for _ in 0..<100 where lives(new) { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertFalse(lives(new))
    }
}
