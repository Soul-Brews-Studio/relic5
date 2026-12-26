import XCTest
@testable import AmmiCore

final class WordsTests: XCTestCase {
    func testTimes() {
        XCTAssertEqual(When.parse("2026-12-25T21:54:11+0700"), When.parse("2026-12-25T14:54:11Z"))
        XCTAssertEqual(When.parse("2026-12-25T14:54:11.439Z"), When.parse("2026-12-25T14:54:11Z"))
        XCTAssertNil(When.parse("2026-12-25"))
        XCTAssertNil(When.parse(nil))
        XCTAssertEqual([59, 60, 3599, 3600, 47 * 3600, 48 * 3600].map(When.span), ["59 s", "1 min", "59 min", "1 h", "47 h", "2 days"])
        XCTAssertEqual([38, 120, 125, 3840].map(When.duration), ["38 s", "2 min", "2 min 5 s", "1 h 4 min"])
        let late = When.parse("2026-12-25T18:30:00Z")!                                   // half past one at night in Bangkok
        XCTAssertEqual(When.clock(late, now: late), "01:30")
        XCTAssertEqual(When.clock(When.parse("2026-12-25T14:00:00Z")!, now: late), "25 Dec 21:00")
        XCTAssertEqual(When.ago(late, now: late.addingTimeInterval(-90)), "just now")    // another machine's clock may be ahead
    }

    func testNumbers() {
        XCTAssertEqual([940, 9_999, 18_515, 1_449_107, 12_345_678].map(Num.short), ["940", "9,999", "18 k", "1.45 M", "12.3 M"])
        XCTAssertEqual([Num.count(1, "note"), Num.count(1200, "note")], ["1 note", "1,200 notes"])
    }

    func testTrueIsNoNumber() throws {
        let j = try J(data: Data(#"{"a": true, "b": 1, "c": null, "d": 1.5, "e": "x"}"#.utf8))
        XCTAssertNil(j["a"].int)
        XCTAssertEqual(j["a"].bool, true)
        XCTAssertNil(j["b"].bool)
        XCTAssertFalse(j["c"].exists)
        XCTAssertEqual(j["d"].double, 1.5)
        XCTAssertNil(j["e"]["f"].string)
    }

    func testTheLastDayByHour() throws {
        let now = When.parse("2026-12-25T15:20:00Z")!                                    // 22:20 in Bangkok
        let j = try J(data: Data(#"{"buckets": [], "series": [{"name": "all", "counts": {"2026-12-25T22": 7, "2026-12-25T00": 5, "2026-12-24T23": 4, "2026-12-24T22": 100, "2026-12-23T23": 1, "2026-12-23T22": 1000}}]}"#.utf8))
        let a = try Activity(j, now: now)
        XCTAssertEqual(a.hours.count, 24)
        XCTAssertEqual([a.hours[0], a.hours[1], a.hours[23], a.firstHour], [4, 5, 7, 23])
        XCTAssertEqual([a.total, a.before], [16, 101])
        XCTAssertEqual(Activity.query(now: now)["since"], "2026-12-23")
        XCTAssertEqual(try Activity(J(data: Data(#"{"buckets": [], "series": []}"#.utf8)), now: now).total, 0)
        XCTAssertThrowsError(try Activity(J(data: Data(#"{"error": "x"}"#.utf8)), now: now))
    }

    // MARK: search

    func testMarksStayOnTheirWords() throws {
        // counted in code points: an emoji with a skin colour is two, a Thai vowel is one of its own
        let text = "  งบ 👍🏽\n\n  coral   budget"
        let at = Array(text.unicodeScalars).firstIndex(of: "c")!
        let (out, marks) = SearchHit.tidy(text, [at..<(at + 5), (at + 8)..<(at + 14), 900..<901])
        XCTAssertEqual(out, "งบ 👍🏽 coral budget")
        let u = Array(out.unicodeScalars)
        XCTAssertEqual(marks.map { m in String(String.UnicodeScalarView(u[m])) }, ["coral", "budget"])
        XCTAssertEqual(SearchHit.tidy("", []).0, "")
        XCTAssertEqual(SearchHit.tidy(" \n ", [0..<1]).1, [])
    }

    func testAHit() throws {
        let j = try J(data: Data(#"{"uid": "ab12", "partition": "2026-12", "session_uuid": "s-1", "seq": 7830, "role": "user", "ts": "2026-12-20T03:20:25.439Z", "repo_key": "-opt-Code-github-com-Sea-Lab-survey", "text_snippet": "coral", "snippet_marks": [[0, 5], [3, 1], "x"], "machines": ["harbor"]}"#.utf8))
        let h = try XCTUnwrap(SearchHit(j))
        XCTAssertEqual([h.who, h.place, h.machine], ["you", "Sea-Lab-survey", "harbor"])
        XCTAssertEqual(h.marks, [0..<5])
        XCTAssertEqual(h.page, "/r/2026-12/ab12")
        XCTAssertNil(SearchHit(J(["uid": "x"])))
    }

    /// The first real search in the installed app: four of its six rows were one task that went to four helper agents.
    func testRowsThatLookTheSameAreOne() throws {
        func hit(_ uid: String, _ text: String, _ name: String = "Survey", _ machine: String = "harbor", _ role: String = "user") -> [String: Any] {
            ["uid": uid, "partition": "2026-12", "role": role, "machines": [machine], "session_name": name, "text_snippet": text]
        }
        let a = try SearchAnswer(J(["hits": [
            hit("1", "count the reefs"), hit("2", "the plan"), hit("3", "count  the\nreefs"), hit("4", "count the reefs", "Another talk"),
            hit("5", "count the reefs", "Survey", "tide"), hit("6", "count the reefs", "Survey", "harbor", "assistant"), hit("7", "count the reefs")]]))
        XCTAssertEqual(a.rows.map(\.id), ["1", "2", "4", "5", "6"])                       // another session, machine or speaker is another row
        XCTAssertEqual(a.rows.map(\.times), [3, 1, 1, 1, 1])
        let many = try SearchAnswer(J(["hits": (1...SearchAnswer.asked).map { hit("\($0)", $0 < 10 ? "same" : "other \($0)") }]))
        XCTAssertEqual(many.rows.map(\.text), ["same", "other 10", "other 11", "other 12", "other 13", "other 14"])
        XCTAssertEqual(many.rows[0].times, 9)
        XCTAssertEqual(try SearchAnswer(J(["hits": []])).rows, [])
    }

    // MARK: the page's address

    func testTheHttpsNameOfThisHub() throws {
        let serve = Data(#"{"TCP": {"8796": {"HTTPS": true}}, "Web": {"reef.example.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}, "reef.example.ts.net:8796": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8797"}}}, "reef.example.ts.net:9000": {"Handlers": {"/": {"Proxy": "http://10.0.0.5:8797"}}}}}"#.utf8)
        XCTAssertEqual(WebAddress.served(serve, hubPort: 8795)?.absoluteString, "https://reef.example.ts.net:8796")
        XCTAssertEqual(WebAddress.served(serve, hubPort: 3000)?.absoluteString, "https://reef.example.ts.net")
        XCTAssertNil(WebAddress.served(serve, hubPort: 7000))
        XCTAssertNil(WebAddress.served(Data("no json".utf8), hubPort: 8795))
    }

    func testTheHubIsCalledByItsName() {
        let here = URL(string: "http://127.0.0.1:8795"), name = URL(string: "https://reef.example.ts.net:8796"), other = URL(string: "https://atoll.example:8796")
        XCTAssertEqual(WebAddress.shown(here, web: name), "https://reef.example.ts.net:8796")   // on the hub itself the app asks 127.0.0.1 (#495)
        XCTAssertEqual(WebAddress.shown(here, web: nil), "http://127.0.0.1:8795")               // no tailscale there: that is all there is
        XCTAssertEqual(WebAddress.shown(other, web: name), "https://atoll.example:8796")
        XCTAssertEqual(WebAddress.shown(nil, web: nil), "")
    }

    func testAPageAndThePageSignedIn() throws {
        let web = URL(string: "https://reef.example:8796/")!, search = WebAddress.search("C++ & #1 ก")
        XCTAssertEqual(search, "/#tab=search&q=C%2B%2B%20%26%20%231%20%E0%B8%81")
        XCTAssertEqual(WebAddress.page(web, "/")?.absoluteString, "https://reef.example:8796/")
        XCTAssertEqual(WebAddress.page(web, search)?.absoluteString, "https://reef.example:8796" + search)
        let u = try XCTUnwrap(WebAddress.page(web, search, code: "r5c_a-b"))
        XCTAssertEqual(u.path(), "/login")
        XCTAssertNil(u.query())                                                          // the code stands behind the #: it never travels
        XCTAssertEqual(u.fragment(), "c=r5c_a-b&next=%2F%23tab%3Dsearch%26q%3DC%252B%252B%2520%2526%2520%25231%2520%25E0%25B8%2581")
    }

    func testAPageOfTheWebCanOnlyNameAPageOfTheHub() {
        func asked(_ s: String) -> String? { WebAddress.asked(URL(string: s)!) }
        XCTAssertEqual(asked("ammi://open?next=%2Fr%2F2026-12%2Fab12"), "/r/2026-12/ab12")
        XCTAssertEqual(asked("ammi://open?next=%2F%23tab%3Dsearch%26q%3Da%2520b"), "/#tab=search&q=a%20b")
        XCTAssertEqual(asked("ammi://open"), "/")
        for bad in ["%2F%2Fevil.example", "https%3A%2F%2Fevil.example", "%2F%5Cevil", "%2Flogin%23c%3Dx", "%2Fa%0D%0Ab", "%2F%3Cscript%3E", "javascript%3Aalert(1)", "",
                    "%2F%256cogin%3Ft%3Dabc", "%2Fx%2F..%2Flogin%3Ft%3Dabc", "%2Fx%2F%252e%252e%2Flogin", "%2F.%2Flogin", "%2Fpasskey%2Flist", "%2F%252Fevil.example", "%2F%25zz"] {
            XCTAssertEqual(asked("ammi://open?next=" + bad), "/", bad)
        }
        XCTAssertNil(asked("ammi://sync?machine=reef"))                                  // a page may open a page, and nothing else
        XCTAssertNil(asked("https://open/?next=%2F"))
    }

    // MARK: on the screen

    func testWindowsStayOnTheScreen() {
        let screen = CGRect(x: 0, y: 0, width: 1920, height: 1055), size = CGSize(width: 392, height: 600)
        let middle = Placement.panel(size: size, sign: CGRect(x: 1000, y: 1056, width: 30, height: 24), screen: screen)
        XCTAssertEqual(middle.midX, 1015)
        XCTAssertEqual(middle.maxY, 1049)
        XCTAssertEqual(Placement.panel(size: size, sign: CGRect(x: 1890, y: 1056, width: 30, height: 24), screen: screen).maxX, 1912)
        XCTAssertEqual(Placement.panel(size: size, sign: CGRect(x: 0, y: 1056, width: 30, height: 24), screen: screen).minX, 8)
        let tall = Placement.panel(size: CGSize(width: 392, height: 3000), sign: CGRect(x: 1000, y: 1056, width: 30, height: 24), screen: screen)
        XCTAssertEqual([tall.maxY, tall.minY], [1049, 8])
        XCTAssertFalse(Placement.popup(size: CGSize(width: 176, height: 188), screen: screen, besides: 182).intersects(CGRect(x: 1920 - 24 - 170, y: 0, width: 170, height: 1055)))   // Chippy's place
    }

    func testTheShellFitsItsBoxAndGrowsWithTheMonths() {
        for months in [0, 9, 17, 26, 400] {
            let s = ShellShape(months: months)
            let box = (0..<s.chambers).reduce(CGRect.null) { $0.union(s.chamber($1).boundingBoxOfPath) }
            XCTAssertTrue(CGRect(x: 0, y: 0, width: 64, height: 64).contains(box), "\(months): \(box)")
        }
        XCTAssertEqual([0, 9, 17, 400].map { ShellShape(months: $0).chambers }, [9, 9, 17, 26])
    }
}
