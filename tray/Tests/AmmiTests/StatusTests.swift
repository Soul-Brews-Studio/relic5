import XCTest
@testable import AmmiCore

final class StatusTests: XCTestCase {
    let now = When.parse("2026-12-25T15:00:00Z")!

    /// The shape of a real answer, with other names and numbers.
    static let answer = #"""
    {"you": "token:reef", "api": 1, "code": {"name": "relic5", "version": "26.12.24-alpha.1931"}, "hub_machine": "reef",
     "queue": {"auto": true, "index": {"months": ["2026-12"], "also": ["memory"], "since": "2026-12-25T14:54:24Z", "running": true, "last": {"at": "2026-12-25T14:37:53Z", "seconds": 122.1, "rc": 0}, "error": null},
               "embed": {"pending": 40, "embedder": "reef-ane", "running": false, "last": {"at": "2026-12-25T14:40:52Z", "seconds": 310.7}, "error": null}},
     "months": {"total": 3, "sealed": 1, "open": "2026-12", "list": [{"month": "2026-11", "sealed": true}, {"month": "2026-12", "sealed": false}, {"month": "undated", "sealed": false}]},
     "freshness": {"machines": {
        "harbor": {"newest_ts": "2026-12-25T14:15:06.002Z", "pushed_at": "2026-12-25T21:54:11+0700", "state": "ok"},
        "lagoon": {"newest_ts": "2026-12-25T06:19:41.898Z", "pushed_at": "2026-12-19T21:29:46+0700", "state": "late", "occasional": true},
        "tide": {"newest_ts": null, "pushed_at": null, "state": "brand-new-state"},
        "old-import": {"newest_ts": "2026-09-23T02:02:01.925Z", "pushed_at": null}}},
     "machines": {"harbor": {"text": {"rows": 1449107}}, "lagoon": {"text": {"rows": 18515}}},
     "rows": {"events": 10, "text": 1622658, "tools": 3558463, "sessions": 95100},
     "jobs": {"running": [{"job": "index-1", "verb": "index", "pid": 27950, "host": "reef", "state": "progress", "at": "2026-12-25T14:56:17Z", "done": 2, "unit": "tables", "message": "fts"}], "recent": []},
     "backup": {"at": "2026-12-24T07:51:18Z", "bytes": 5834559488, "age_s": 111903, "host": "harbor"},
     "seals": {"verify": {"at": "2026-12-25T14:37:52Z", "checked": 47, "problems": []}},
     "store": {"disk": {"total": 1995165736960, "free": 1801041870848, "free_pct": 90.3}},
     "warnings": ["relic-scan differs between machines: a, b"]}
    """#
    private func status(_ text: String = StatusTests.answer) throws -> HubStatus { try HubStatus(J(data: Data(text.utf8))) }
    private func job(_ id: String, _ verb: String, _ state: String, _ minutesAgo: Double, host: String = "reef", _ message: String = "", done: Double? = nil, total: Double? = nil) -> HubJob {
        HubJob(id: id, verb: verb, state: state, at: now.addingTimeInterval(-minutesAgo * 60), host: host, message: message, done: done, total: total, unit: "texts")
    }

    func testTheAnswerIsRead() throws {
        let s = try status()
        XCTAssertEqual(s.machines.map(\.name), ["harbor", "lagoon", "tide"])          // what was taken in once is no machine
        XCTAssertEqual(s.machines.map(\.state), [.ok, .late, .unknown])               // a state of a newer hub is no reason to fail
        XCTAssertEqual(s.machines[0].messages, 1_449_107)
        XCTAssertEqual(s.machines[0].pushedAt, When.parse("2026-12-25T14:54:11Z"))
        XCTAssertEqual([s.hub, s.version, s.embedder], ["reef", "26.12.24-alpha.1931", "reef-ane"])
        XCTAssertEqual([s.months, s.sealed], [2, 1])                                  // "undated" is no month
        XCTAssertTrue(s.index.running)
        XCTAssertEqual(s.index.lastSeconds, 122.1)
        XCTAssertEqual(s.embed.waiting, 40)
        XCTAssertEqual(s.running.first?.verb, "index")
        XCTAssertThrowsError(try status(#"{"hello": "world"}"#))
    }

    func testNothingNeedsAnybodyWhenAllIsWell() throws {
        let s = try status()
        XCTAssertEqual(Needs.of(s, log: [], now: now), [])                            // lagoon is late, but it may stay away; versions differ, but nobody has to act
        XCTAssertEqual(Needs.notes(s, told: []), s.warnings)
    }

    func testAFailureCountsUntilTheSameThingRanFineAgain() throws {
        let s = try status()
        func ids(_ log: [HubJob]) -> [String] { Needs.of(s, log: log, now: now).map(\.id) }
        XCTAssertEqual(ids([job("i1", "index", "error", 60, "boom")]), ["job-index-"])
        XCTAssertEqual(ids([job("i1", "index", "error", 60), job("i2", "index", "done", 50, host: "harbor")]), [])      // the index is the hub's, whoever ran it
        XCTAssertEqual(ids([job("i1", "index", "error", 60), job("i2", "index", "done", 70)]), ["job-index-"])            // before it is not after it
        XCTAssertEqual(ids([job("p1", "push", "error", 60, "machine tide"), job("p2", "push", "done", 50, "machine harbor")]), ["job-push-tide"])
        XCTAssertEqual(ids([job("p1", "push", "error", 60, "machine tide"), job("p2", "push", "error", 30, "machine tide")]), ["job-push-tide"])   // twice is one thing
        XCTAssertEqual(ids([job("r1", "recap", "error", 60, "no file for 2026-11"), job("r2", "recap", "done", 50, "2026-10 written")]), ["job-recap-2026-11"])
        XCTAssertEqual(ids([job("i1", "index", "error", 25 * 60)]), [])                 // yesterday's
    }

    func testMachinesBackupDiskAndSeals() throws {
        var s = try status()
        s.machines[0].state = .mismatch
        s.machines[1].occasional = false
        s.machines[2].partial = true
        s.backupAt = now.addingTimeInterval(-4 * 86400)
        (s.diskFree, s.diskFreePercent) = (40e9, 4)
        s.sealProblems = ["tide 2026-10 text: other bytes"]
        s.warnings = ["last backup 96 h ago", "disk: 4 % free", "seal: tide 2026-10", "machine harbor: SYNC MISMATCH", "load: 11.2 over 15 min on 12 cpus"]
        let n = Needs.of(s, log: [], now: now)
        XCTAssertEqual(n.map(\.id), ["disk", "seals", "m-harbor", "m-lagoon", "m-tide", "backup"])
        XCTAssertEqual(Needs.notes(s, told: n), ["load: 11.2 over 15 min on 12 cpus"])   // one thing is said once
        XCTAssertTrue(n.allSatisfy { !$0.ask.isEmpty })
        s.backupAt = now.addingTimeInterval(-2 * 86400)
        XCTAssertFalse(Needs.of(s, log: [], now: now).contains { $0.id == "backup" })
        (s.diskFree, s.diskFreePercent) = (900e9, 12)                                    // few percent of a large disk is a lot
        XCTAssertFalse(Needs.of(s, log: [], now: now).contains { $0.id == "disk" })
    }

    func testAWarningThatNobodyKnowsCounts() throws {
        var s = try status()
        s.warnings = ["index table text is missing (text-1): run relic5 index", "relic5-push differs between machines: a 1, b 2", "month recap missing for 2026-11 (x)", "readings: the newest is old"]
        let n = Needs.of(s, log: [], now: now)
        XCTAssertEqual(n.map(\.title), ["The hub warns"])
        XCTAssertTrue(n[0].ask.contains("run relic5 index"))
        XCTAssertEqual(Needs.notes(s, told: n), Array(s.warnings.dropFirst()))
    }

    func testTheLaneSaysItOnlyWhenNoJobDoes() throws {
        var s = try status()
        s.index.error = "no memory"
        XCTAssertEqual(Needs.of(s, log: [], now: now).map(\.id), ["lane-index"])
        XCTAssertEqual(Needs.of(s, log: [job("i1", "index", "error", 3)], now: now).map(\.id), ["job-index-"])
    }

    func testWhatRunsInWords() throws {
        var s = try status()
        let log = [job("p1", "push", "done", 6, "machine harbor"), job("index-1", "index", "progress", 1), job("index-1", "index", "start", 4)]
        let w = try XCTUnwrap(Say.work(s, log: log))
        XCTAssertEqual(w.title, "Indexing what harbor sent")
        XCTAssertEqual(w.sofar(now: now), "4 min so far")
        XCTAssertEqual(w.usual, 122.1)
        XCTAssertNil(w.share)                                                            // "2 tables" of nobody knows how many
        XCTAssertEqual(try XCTUnwrap(w.progress(now: now)), 0.95)                        // longer than last time: almost there, never there
        s.running = [job("e1", "embed", "progress", 1, done: 4096, total: 12546)]
        s.index.running = false
        let e = try XCTUnwrap(Say.work(s, log: []))
        XCTAssertEqual(e.detail, "4,096 of 12,546 texts")
        XCTAssertEqual(try XCTUnwrap(e.progress(now: now)), 4096.0 / 12546, accuracy: 0.001)
        s.running = [job("p2", "push", "start", 1, "machine tide"), job("e1", "embed", "progress", 1)]
        XCTAssertEqual(Say.work(s, log: [])?.title, "tide is sending")                   // what comes in first is what somebody waits for
        s.running = []
        XCTAssertNil(Say.work(s, log: []))
    }

    func testMachinesInWords() throws {
        XCTAssertEqual(try status().machines.map(Say.machine), ["ok", "away", "nothing yet"])
        XCTAssertEqual(Say.newest(try status(), now: now), "harbor, 5 min ago")
    }

    func testMachinesThatCanBeCalled() throws {
        let l = LinkedMachine.list(try J(data: Data(#"{"hub": "reef", "links": [{"machine": "tide", "online": true, "last_seen": "2026-12-25T14:59:50Z", "call": {"id": "c1", "state": "running", "step": "push"}}, {"machine": "harbor", "online": false, "call": null}, {"nonsense": 1}]}"#.utf8)))
        XCTAssertEqual(l.map(\.name), ["harbor", "tide"])
        XCTAssertEqual(l.map(\.online), [false, true])
        XCTAssertTrue(l[1].call?.isOpen ?? false)
        XCTAssertEqual(SyncLine.words(#"{"machine": "tide", "state": "importing", "step": "push"}"#), "tide is sending")
        XCTAssertNil(SyncLine.words(#"{"machine": null, "state": "end", "ok": 1}"#))
        XCTAssertNil(SyncLine.words("scan 0.4s"))
    }
}
