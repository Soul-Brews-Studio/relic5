import AppKit
import XCTest
@testable import Ammi
@testable import AmmiCore

@MainActor
final class AppTests: XCTestCase {
    private var opened: [String] = []

    private func model(_ answer: @escaping (URLRequest) -> (Int, [String: String], String)) throws -> Model {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString), conf = home.appendingPathComponent(".config/relic5")
        try FileManager.default.createDirectory(at: conf, withIntermediateDirectories: true)
        try "https://reef.example:8796\n".write(to: conf.appendingPathComponent("hub-url"), atomically: true, encoding: .utf8)
        try "secret-1\n".write(to: conf.appendingPathComponent("token"), atomically: true, encoding: .utf8)
        addTeardownBlock { try? FileManager.default.removeItem(at: home) }
        Stub.answer = answer
        Stub.asked = []
        Stub.delay = 0
        let m = Model(client: HubClient(files: HubFiles(env: [:], home: home.path), protocols: [Stub.self]))
        m.patience = .zero
        m.open = { [weak self] in self?.opened.append($0.absoluteString) }
        return m
    }
    private func until(_ what: String, _ ok: () -> Bool) async throws {
        for _ in 0..<200 where !ok() { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(ok(), what)
    }
    private func hub() -> (URLRequest) -> (Int, [String: String], String) {
        { r in
            switch r.url!.path() {
            case "/api/status": return (200, [:], StatusTests.answer.replacingOccurrences(of: #""running": true"#, with: #""running": false"#).replacingOccurrences(of: #"{"job": "index-1""#, with: #"{"gone": "index-1""#))
            case "/api/log": return (200, [:], "[]")
            default: return (404, [:], "{}")
            }
        }
    }

    // MARK: pages

    func testAPageOpensSignedInAndTheTokenStaysHere() async throws {
        let m = try model { r in r.url!.path() == "/api/signin" ? (200, [:], #"{"code": "r5c_x1", "expires_s": 120}"#) : (404, [:], "{}") }
        m.visit("/r/2026-12/ab12")
        try await until("opened") { !opened.isEmpty }
        XCTAssertEqual(opened, ["https://reef.example:8796/login#c=r5c_x1&next=%2Fr%2F2026-12%2Fab12"])
        XCTAssertEqual(Stub.asked.first?.value(forHTTPHeaderField: "Authorization"), "Bearer secret-1")
        XCTAssertFalse(opened[0].contains("secret-1"))
    }

    func testAPageOpensAlsoWhenTheHubKnowsNoCodesOrIsAway() async throws {
        for answer in [(404, #"{"detail": "Not Found"}"#), (200, #"{"code": null, "expires_s": 0}"#), (0, "")] {
            opened = []
            let m = try model { _ in (answer.0, [:], answer.1) }
            m.visit()
            try await until("opened after \(answer)") { !opened.isEmpty }
            XCTAssertEqual(opened, ["https://reef.example:8796/"])
        }
    }

    // MARK: keys

    private func press(_ code: UInt16, _ flags: NSEvent.ModifierFlags = []) -> NSEvent {
        NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0, windowNumber: 0, context: nil, characters: "", charactersIgnoringModifiers: "", isARepeat: false, keyCode: code)!
    }

    func testKeysWalkThroughTheHits() async throws {
        let m = try model { _ in (404, [:], "{}") }
        m.finder = Finder(query: "coral budget", hits: Snapshot.hits)
        let p = PanelController(model: m)
        XCTAssertEqual(m.finder.picked, 0)
        for _ in 0..<9 { XCTAssertTrue(p.key(press(125))) }                              // down, more often than there are hits
        XCTAssertEqual(m.finder.picked, 2)
        XCTAssertTrue(p.key(press(126)))
        XCTAssertEqual(m.finder.picked, 1)
        XCTAssertTrue(p.key(press(36)))                                                  // return
        try await until("a hit") { !opened.isEmpty }
        XCTAssertEqual(opened, ["https://reef.example:8796/r/2026-12/a2"])
        XCTAssertTrue(p.key(press(36, .command)))
        try await until("all hits") { opened.count > 1 }
        XCTAssertEqual(opened.last, "https://reef.example:8796/#tab=search&q=coral%20budget")
        XCTAssertTrue(p.key(press(53)))                                                  // esc: the search goes first, the panel stays
        XCTAssertFalse(m.finder.active)
        XCTAssertFalse(p.key(press(125)))                                                // with no search the arrows are the text field's
        XCTAssertFalse(p.key(press(0)))                                                  // and a letter is always
    }

    // MARK: how it is

    func testOneLostAnswerIsNoNews() async throws {
        let m = try model(hub()), now = When.parse("2026-12-25T15:00:00Z")!              // the sample's own evening: by a real clock its backup is too old after three days
        await m.refresh(now: now)
        XCTAssertEqual(m.scene.mood, .fine)
        XCTAssertEqual(m.scene.status?.hub, "reef")
        Stub.answer = { _ in (0, [:], "") }
        await m.refresh(now: now)
        XCTAssertEqual(m.scene.mood, .fine)
        await m.refresh(now: now)
        XCTAssertEqual(m.scene.mood, .down)
        XCTAssertEqual(m.scene.status?.hub, "reef")                                      // what it said last stays on the screen, dimmed
        XCTAssertTrue(m.scene.stale)
        Stub.answer = hub()
        await m.refresh(now: now)
        XCTAssertEqual(m.scene.mood, .fine)
        XCTAssertFalse(m.scene.stale)
    }

    func testAHubThatDoesNotKnowThisMacSaysSo() async throws {
        let m = try model { _ in (401, [:], #"{"error": "missing or bad Authorization: Bearer token"}"#) }
        await m.refresh(); await m.refresh()
        XCTAssertEqual(m.scene.mood, .signedOut)
        XCTAssertTrue(HeaderView.words(m.scene, now: Date()).0.contains("does not know this Mac"))
    }

    func testEveryStateHasWords() {
        for (name, scene) in Snapshot.scenes {
            let w = HeaderView.words(scene, now: Snapshot.now)
            XCTAssertFalse(w.0.isEmpty, name)
            XCTAssertLessThan(w.0.count, 60, name)
        }
    }

    // MARK: somebody asks the hub something (#543)

    func testAQuestionGlowsForAMomentAndTheNextOneIsWaitedFor() async throws {
        nonisolated(unsafe) var n = 7
        let m = try model { r in
            guard r.url!.path() == "/api/pulse" else { return (404, [:], "{}") }
            return (200, [:], #"{"n": \#(n), "running": 0, "from": "harbor", "minute": 3}"#)
        }
        m.glow = .milliseconds(150)
        m.listen()
        try await until("asked twice") { Stub.asked.count >= 2 }
        XCTAssertNil(m.asked, "what was asked before the app began is no news")
        XCTAssertNil(Stub.asked[0].url!.query())
        XCTAssertEqual(Stub.asked[1].url!.query(), "after=7&wait=25")
        n = 8
        try await until("it glows") { m.asked != nil }
        XCTAssertEqual(m.asked?.words, "Answering harbor · 3 in the last minute")
        try await until("and is still again") { m.asked == nil }
        XCTAssertTrue(Stub.asked.contains { $0.url!.query() == "after=8&wait=0" }, "while it glows the hub does not hold the request: else it would glow on for 25 s")
        m.settings.glow = false
        defer { m.settings.glow = true }
        m.listen()
        let count = Stub.asked.count
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertLessThanOrEqual(Stub.asked.count, count + 1)
    }

    func testAnOlderHubIsLeftAlone() async throws {
        let m = try model { _ in (404, [:], #"{"detail": "Not Found"}"#) }
        m.listen()
        try await until("asked") { !Stub.asked.isEmpty }
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(Stub.asked.count, 1)
        XCTAssertNil(m.asked)
    }

    // MARK: nobody is at the hub's Mac (#546, #548)

    func testWhenAMacIsImportedByItself() {
        let now = Date(timeIntervalSince1970: 1_800_000_000), m = 60.0
        func due(_ idle: Double, _ last: Double?) -> Bool { Idle.due(idle: idle * m, last: last.map { now.addingTimeInterval(-$0 * m) }, now: now) }
        XCTAssertFalse(due(0.7, nil), "somebody is there")
        XCTAssertTrue(due(0.75, nil))
        XCTAssertFalse(due(0.75, 14), "a push a moment ago, by a timer or by hand")
        XCTAssertTrue(due(0.75, 15))
        XCTAssertFalse(due(33, 30), "once for one absence")
        XCTAssertFalse(due(62, 59))
        XCTAssertTrue(due(63, 60), "and once an hour while it goes on")
        XCTAssertGreaterThanOrEqual(Idle.seconds(), 0)
    }

    func testOnlyTheHubsMacCallsAndOnlyWhenItIsTurnedOn() async throws {
        let places = Commands.places, was = Settings().idle
        Commands.places = ["/nowhere"]
        defer { Commands.places = places }
        let m = try model(hub())
        m.idle = { 600 }
        defer { m.settings.idle = was }
        m.settings.idle = true
        m.collectIfNobodyIsHere()
        XCTAssertFalse(m.busy, "the hub has not answered yet")
        await m.refresh()
        m.settings.idle = false
        let later = Date().addingTimeInterval(400 * 86400)
        m.collectIfNobodyIsHere(now: later)
        XCTAssertFalse(m.busy, "nobody turned it on")
        m.settings.idle = true
        m.idle = { 20 }
        m.collectIfNobodyIsHere(now: later)
        XCTAssertFalse(m.busy, "somebody is there")
        m.idle = { 600 }
        try XCTSkipIf(ProcessInfo.processInfo.isLowPowerModeEnabled)
        m.scene.machine = "tide"
        m.collectIfNobodyIsHere(now: later)
        XCTAssertFalse(m.busy, "a Mac that is not the hub starts nothing")
        m.scene.machine = try XCTUnwrap(m.scene.status).hub
        m.scene.linked = LinkedMachine.list(try J(data: Data(#"{"links": [{"machine": "tide", "online": true}]}"#.utf8)))
        m.collectIfNobodyIsHere(now: later)
        guard case .running("Calling the machines", _) = m.task else { return XCTFail("it calls everybody: \(m.task)") }
        try await until("over") { !m.task.isRunning }
        m.collectIfNobodyIsHere(now: later.addingTimeInterval(60))
        XCTAssertFalse(m.busy, "not again at once")
    }
}
