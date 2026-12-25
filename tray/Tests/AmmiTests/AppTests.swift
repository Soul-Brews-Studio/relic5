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
        let m = Model(client: HubClient(files: HubFiles(env: [:], home: home.path), protocols: [Stub.self]))
        m.open = { [weak self] in self?.opened.append($0.absoluteString) }
        return m
    }
    private func until(_ what: String, _ ok: () -> Bool) async throws {
        for _ in 0..<200 where !ok() { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(ok(), what)
    }
    private func hub(_ running: Bool = false, jobs: String = "[]") -> (URLRequest) -> (Int, [String: String], String) {
        { r in
            switch r.url!.path() {
            case "/api/status": return (200, [:], StatusTests.answer.replacingOccurrences(of: #""running": true"#, with: "\"running\": \(running)").replacingOccurrences(of: #"{"job": "index-1""#, with: running ? #"{"job": "index-1""# : #"{"gone": "index-1""#))
            case "/api/log": return (200, [:], jobs)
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
        let m = try model(hub())
        await m.refresh()
        XCTAssertEqual(m.scene.mood, .fine)
        XCTAssertEqual(m.scene.status?.hub, "reef")
        Stub.answer = { _ in (0, [:], "") }
        await m.refresh()
        XCTAssertEqual(m.scene.mood, .fine)
        await m.refresh()
        XCTAssertEqual(m.scene.mood, .down)
        XCTAssertEqual(m.scene.status?.hub, "reef")                                      // what it said last stays on the screen, dimmed
        XCTAssertTrue(m.scene.stale)
        Stub.answer = hub()
        await m.refresh()
        XCTAssertEqual(m.scene.mood, .fine)
        XCTAssertFalse(m.scene.stale)
    }

    func testAHubThatDoesNotKnowThisMacSaysSo() async throws {
        let m = try model { _ in (401, [:], #"{"error": "missing or bad Authorization: Bearer token"}"#) }
        await m.refresh(); await m.refresh()
        XCTAssertEqual(m.scene.mood, .signedOut)
        XCTAssertTrue(HeaderView.words(m.scene, now: Date()).0.contains("does not know this Mac"))
    }

    func testWorkBeginsAndEnds() async throws {
        let m = try model(hub(true))
        await m.refresh()
        XCTAssertEqual(m.scene.mood, .working)
        XCTAssertNotNil(m.scene.work)
        Stub.answer = hub(false)
        await m.refresh()
        XCTAssertNil(m.scene.work)
        XCTAssertNotNil(m.scene.happyUntil)                                              // a moment of joy, then still again
        XCTAssertEqual(HeaderView.words(m.scene, now: Date()).0, "All caught up.")
    }

    func testEveryStateHasWords() {
        for (name, scene) in Snapshot.scenes {
            let w = HeaderView.words(scene, now: Snapshot.now)
            XCTAssertFalse(w.0.isEmpty, name)
            XCTAssertLessThan(w.0.count, 60, name)
        }
    }
}
