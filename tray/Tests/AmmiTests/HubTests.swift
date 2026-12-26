import XCTest
@testable import AmmiCore

final class HubTests: XCTestCase {
    /// A home folder with these files in ~/.config/relic5.
    private func files(token: String = "", hubURL: String? = nil, machine: String? = nil, env: [String: String] = [:]) throws -> HubFiles {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString), conf = home.appendingPathComponent(".config/relic5")
        try FileManager.default.createDirectory(at: conf, withIntermediateDirectories: true)
        for (name, text) in [("token", token), ("hub-url", hubURL), ("machine", machine)] { try text?.write(to: conf.appendingPathComponent(name), atomically: true, encoding: .utf8) }
        addTeardownBlock { try? FileManager.default.removeItem(at: home) }
        return HubFiles(env: env, home: home.path)
    }

    func testATokenGoesOnlyToItsOwnHub() throws {   // the cases of tests/test_hub_get.py
        let f = try files(token: "# c\n\nbare-1\nbare-2\nhttp://127.0.0.1:8799 local-2\nhttps://Relic5.example/ tunnel-3\n", hubURL: " http://Hub.example:8795/ \n")
        XCTAssertEqual(f.token(for: "https://hub.example.ts.net:8796/api/x?q=1"), "bare-1")
        XCTAssertEqual(f.token(for: "http://127.0.0.1:8799"), "local-2")
        XCTAssertEqual(f.token(for: "https://relic5.example:443/mcp"), "tunnel-3")
        for other in ["https://hub.example:8795", "http://hub.example", "http://hub.example.evil:8795", "https://hub.example.ts.net:8796@evil:1", "hub.example:8795", ""] { XCTAssertNil(f.token(for: other), other) }
        XCTAssertNil(try files(token: "bare-1\n").token(for: "https://hub.example.ts.net:8796"))   // no hub set: a bare token is nobody's
    }

    func testTheHubIsTheOneThatIsSetAndNoOther() throws {
        XCTAssertNil(try files().url)
        XCTAssertNil(try files(hubURL: "\n", env: ["RELIC5_URL": ""]).url)
        XCTAssertNil(try files(hubURL: "file:///etc/passwd\n").url)
        XCTAssertEqual(try files(hubURL: "https://hub.example.ts.net:8796\n").url?.absoluteString, "https://hub.example.ts.net:8796")
        XCTAssertEqual(try files(hubURL: "https://hub.example.ts.net:8796\n", env: ["RELIC5_URL": "http://other:1"]).url?.absoluteString, "http://other:1")
    }

    func testTheNameOfThisMac() throws {
        XCTAssertEqual(try files(machine: "reef\n").machine(host: "Somebodys-Mac.local"), "reef")
        XCTAssertEqual(try files().machine(host: "Somebodys-Mac.local"), "somebodys-mac")
        XCTAssertEqual(try files(machine: "reef\n", env: ["RELIC5_MACHINE": "Tide"]).machine(host: "x"), "tide")
    }

    func testTheNameOfThisMacIsThereAtOnce() {
        let t0 = Date()
        for _ in 0..<100 { XCTAssertFalse(HubFiles.host.isEmpty) }
        XCTAssertLessThan(Date().timeIntervalSince(t0), 0.05)                            // it is asked with every question
    }

    // MARK: asking

    private func client(_ f: HubFiles, _ answer: @escaping (URLRequest) -> (Int, [String: String], String)) -> HubClient {
        Stub.answer = answer
        Stub.asked = []
        return HubClient(files: f, protocols: [Stub.self])
    }

    func testAQuestionCarriesTheTokenAndAChangeSaysWhatItIs() async throws {
        let c = client(try files(token: "secret-1\n", hubURL: "https://hub.example.ts.net:8796")) { _ in (200, [:], #"{"ok": true}"#) }
        _ = try await c.get("/api/search", ["q": "C++ & ก", "limit": "6"])
        _ = try await c.post("/api/sync", ["all": true])
        let (get, post) = (Stub.asked[0], Stub.asked[1])
        XCTAssertEqual(get.url?.absoluteString, "https://hub.example.ts.net:8796/api/search?limit=6&q=C%2B%2B%20%26%20%E0%B8%81")
        XCTAssertEqual(get.value(forHTTPHeaderField: "Authorization"), "Bearer secret-1")
        XCTAssertNil(get.value(forHTTPHeaderField: "X-Relic5-Request"))
        XCTAssertEqual(post.httpMethod, "POST")
        XCTAssertEqual(post.value(forHTTPHeaderField: "X-Relic5-Request"), "1")
        XCTAssertEqual(post.value(forHTTPHeaderField: "Content-Type"), "application/json")
    }

    func testTheTokenDoesNotFollowToAnotherHost() async throws {
        let c = client(try files(token: "secret-1\n", hubURL: "https://hub.example.ts.net:8796")) { _ in (302, ["Location": "http://evil.example/"], "") }
        do { _ = try await c.get("/api/status"); XCTFail("an answer from elsewhere") } catch let e as HubError { XCTAssertEqual(e, .http(302, "")) }
        XCTAssertEqual(Stub.asked.map { $0.url?.host() }, ["hub.example"])
    }

    func testEachWayToFailIsAnotherOne() async throws {
        let f = try files(hubURL: "https://hub.example.ts.net:8796")
        for (code, body, want) in [(401, "{}", HubError.refused(401)), (404, #"{"error": "no such route"}"#, .http(404, "no such route")), (200, "<html>", .shape), (500, "oops", .http(500, ""))] {
            do { _ = try await client(f) { _ in (code, [:], body) }.get("/api/status"); XCTFail("\(code)") } catch let e as HubError { XCTAssertEqual(e, want) }
        }
        do { _ = try await client(f) { _ in (0, [:], "") }.get("/api/status"); XCTFail("away") } catch let e as HubError { guard case .away = e else { return XCTFail("\(e)") } }
        do { _ = try await client(try files()) { _ in (200, [:], "{}") }.get("/api/status"); XCTFail("no hub") } catch let e as HubError { XCTAssertEqual(e, .noHub) }
    }
}

/// Answers in place of a hub. Status 0: nobody is there.
final class Stub: URLProtocol {
    nonisolated(unsafe) static var answer: (URLRequest) -> (Int, [String: String], String) = { _ in (200, [:], "{}") }
    nonisolated(unsafe) static var asked: [URLRequest] = []
    nonisolated(unsafe) static var delay = 0.0
    private var gone = false
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() { gone = true }
    override func startLoading() {
        Self.asked.append(request)
        let said = Self.answer(request)
        if Self.delay == 0 { say(said) } else { DispatchQueue.global().asyncAfter(deadline: .now() + Self.delay) { [self] in if !gone { say(said) } } }
    }
    private func say(_ answer: (Int, [String: String], String)) {
        let (code, headers, body) = answer
        guard code > 0 else { client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)); return }
        let r = HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: "HTTP/1.1", headerFields: headers)!
        if let to = headers["Location"].flatMap(URL.init(string:)) { client?.urlProtocol(self, wasRedirectedTo: URLRequest(url: to), redirectResponse: r) }
        client?.urlProtocol(self, didReceive: r, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}
