import AmmiCore
import AppKit
import SwiftUI

/// Pictures of every state from made-up data, for the docs and to look at a change without waiting for a hub that is down:
/// Ammi --snapshot <folder>
@MainActor
enum Snapshot {
    static let now = When.parse("2026-12-25T21:40:00+0700")!

    static func run(_ folder: String) {
        do { try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true) } catch { fail(error) }
        let still = { (m: Model) in
            m.web = URL(string: "https://reef.example:8796")
            return PanelView(model: m, still: true, now: now)
        }
        for (name, scene) in scenes { save(still(Model(sample: scene)), "\(folder)/panel-\(name).png") }
        let named = Dictionary(uniqueKeysWithValues: scenes)
        save(still(Model(sample: named["fine"]!, finder: Finder(query: "coral budget", hits: hits))), "\(folder)/panel-search.png")
        save(still(Model(sample: named["fine"]!, finder: Finder(query: "xylophone", hits: []))), "\(folder)/panel-nothing.png")
        let files = HubFiles(env: ["RELIC5_MACHINE": "lagoon"], home: "/nowhere")
        for (name, why) in [("no-hub", HubError.noHub), ("refused", .refused(401)), ("no-answer", .away(""))] {
            let f = Finder(query: "coral budget", hits: [])
            f.trouble = Say.noAnswer(why, files)
            save(still(Model(sample: named[why == .noHub ? "no-hub" : why == .refused(401) ? "signed-out" : "down"]!, finder: f)), "\(folder)/panel-search-\(name).png")
        }
        for (name, run, open, last) in imports {
            let m = Model(sample: named["fine"]!)
            (m.importing, m.showRun, m.lastTimes) = (run, open, last)
            if run.isRunning { m.task = .running("Importing this Mac", since: run.since) }
            save(still(m), "\(folder)/panel-import-\(name).png")
        }
        let asked = Model(sample: named["linked"]!)
        asked.asked = Asked(n: 40, running: 1, from: "harbor", minute: 12)
        save(still(asked), "\(folder)/panel-asked.png")
        // the sign, still and glowing, on a light and on a dark bar
        save(HStack(spacing: 0) {
            ForEach([false, true], id: \.self) { dark in
                HStack(spacing: 14) { ForEach([false, true], id: \.self) { Image(nsImage: MenuGlyph.image(.plain, glowing: $0)).foregroundStyle(dark ? .white : .black) } }
                    .padding(10).background(Color(hex: dark ? 0x20242c : 0xeef0f4))
            }
        }, "\(folder)/sign-asked.png")
        let calling = Model(sample: named["linked"]!)
        calling.task = .running("Calling tide", since: now.addingTimeInterval(-7))
        calling.showNotes = true
        save(still(calling), "\(folder)/panel-calling.png")
        let failed = Model(sample: named["linked"]!)
        failed.task = .failed("tide failed: push failed: rc=255.")
        save(still(failed), "\(folder)/panel-failed.png")
        let missing = Model(sample: named["there"]!)
        missing.task = .failed(Commands.missing)
        save(still(missing), "\(folder)/panel-missing.png")
        let q = Quit.question()
        q.window.appearance = NSAppearance(named: .aqua)
        q.layout()
        q.window.contentView.map { write($0, "\(folder)/quit.png", on: .white) }
        save(PopupView(model: Model(sample: named["working"]!), still: true, now: now).background(Color(hex: 0x33415a)), "\(folder)/popup.png")
        var done = named["fine"]!
        (done.happyUntil, done.ended) = (now.addingTimeInterval(4), "Done in 1 min 56 s")
        save(PopupView(model: Model(sample: done), still: true, now: now).background(Color(hex: 0x33415a)), "\(folder)/popup-done.png")
    }

    private static func save(_ view: some View, _ to: String) {
        let h = NSHostingView(rootView: view)
        let w = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
        w.contentView = h
        h.setFrameSize(h.fittingSize)
        w.setContentSize(h.fittingSize)
        h.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.15))
        h.setFrameSize(h.fittingSize)
        w.setContentSize(h.fittingSize)
        h.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        write(h, to)
    }

    private static func write(_ h: NSView, _ to: String, on background: NSColor? = nil) {
        let b = h.bounds, scale: CGFloat = 2
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(b.width * scale), pixelsHigh: Int(b.height * scale), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        rep.size = b.size
        if let background, let g = NSGraphicsContext(bitmapImageRep: rep) {      // a system window's own ground is not in its view
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = g
            background.setFill()
            b.fill()
            NSGraphicsContext.restoreGraphicsState()
        }
        h.cacheDisplay(in: b, to: rep)
        do { try rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: to)) } catch { fail(error) }
        print("\(to)  \(Int(b.width))x\(Int(b.height))")
    }

    private static func fail(_ e: Error) -> Never {
        FileHandle.standardError.write(Data("Ammi: \(e.localizedDescription)\n".utf8))
        exit(1)
    }

    // MARK: made-up data

    static func machine(_ name: String, _ state: HubStatus.Machine.State, _ minutes: Double, _ messages: Int, occasional: Bool = false) -> HubStatus.Machine {
        .init(name: name, state: state, pushedAt: now.addingTimeInterval(-minutes * 60), newestAt: now.addingTimeInterval(-minutes * 60 - 90), occasional: occasional, messages: messages)
    }

    static var base: Scene {
        var h = HubStatus()
        (h.version, h.hub, h.automatic) = ("26.12.24-alpha.1931", "reef", true)
        h.machines = [machine("harbor", .ok, 7, 1_449_107), machine("lagoon", .away, 9_400, 18_515, occasional: true), machine("reef", .ok, 52, 11_473), machine("tide", .ok, 128, 711_012)]
        h.index = .init(lastAt: now.addingTimeInterval(-300), lastSeconds: 122)
        (h.months, h.sealed, h.messages) = (17, 15, 1_622_658)
        h.backupAt = now.addingTimeInterval(-9 * 3600)
        var a = Activity()
        (a.hours, a.firstHour, a.before) = ([102, 58, 138, 202, 166, 187, 97, 41, 12, 0, 37, 162, 280, 361, 232, 212, 269, 288, 313, 193, 159, 272, 354, 229], 22, 4_120)
        var s = Scene()
        (s.mood, s.status, s.activity, s.machine, s.address, s.askedAt) = (.fine, h, a, "reef", "https://reef.example:8796", now)
        s.notes = ["relic-scan differs between machines: harbor 26.12.24, lagoon 26.10.26", "The oldest month was read with an older extract version."]
        return s
    }

    static var links: [LinkedMachine] {
        LinkedMachine.list(try! J(data: Data(#"{"links":[{"machine":"harbor","online":true},{"machine":"lagoon","online":false,"last_seen":"2026-12-19T14:00:00Z"},{"machine":"tide","online":true,"call":{"id":"c1","state":"running","step":"push"}}]}"#.utf8)))
    }

    static var scenes: [(String, Scene)] {
        var linked = base
        linked.linked = links
        linked.linked[2].call = nil
        var working = base
        working.mood = .working
        working.work = Work(title: "Indexing what harbor sent", since: now.addingTimeInterval(-48), usual: 122)
        working.busySince = now.addingTimeInterval(-63)
        working.linked = links
        var embedding = base
        embedding.mood = .working
        embedding.work = Work(title: "Embedding what is new", since: now.addingTimeInterval(-131), share: 0.33, detail: "4,096 of 12,546 texts", then: "Until then a search finds words there, not meaning.")
        embedding.busySince = now.addingTimeInterval(-131)
        var waits = base
        waits.status!.index = .init(waiting: 1, nextAt: now.addingTimeInterval(540), lastAt: now.addingTimeInterval(-300), lastSeconds: 122)
        var needs = base
        needs.mood = .needsYou
        needs.status!.machines[3].state = .late
        needs.status!.machines[3].pushedAt = now.addingTimeInterval(-9 * 86400)
        needs.status!.backupAt = now.addingTimeInterval(-4 * 86400)
        needs.needs = Needs.of(needs.status!, log: [HubJob(id: "embed-1", verb: "embed", state: "error", at: now.addingTimeInterval(-3000), host: "reef", message: "ane: Connection refused")], now: now)
        var down = base
        (down.mood, down.problem, down.askedAt) = (.down, "Could not connect to the server.", now.addingTimeInterval(-420))
        var out = Scene()
        (out.mood, out.machine, out.address) = (.signedOut, "lagoon", "https://reef.example:8796")
        var none = Scene()
        (none.mood, none.machine, none.problem) = (.signedOut, "lagoon", Say.noHub(HubFiles(env: [:], home: "/nowhere")))
        var first = Scene()
        first.address = "https://reef.example:8796"
        var there = base                          // the hub is another Mac
        there.machine = "harbor"
        var long = linked                         // names that take all the room
        (long.status!.machines[2].name, long.status!.machines[1].name) = ("reef-at-the-old-pier", "lagoon-workshop-mini")
        (long.status!.hub, long.machine) = ("reef-at-the-old-pier", "reef-at-the-old-pier")
        return [("fine", base), ("there", there), ("long", long), ("linked", linked), ("waits", waits), ("working", working), ("embedding", embedding), ("needs", needs), ("down", down), ("signed-out", out), ("no-hub", none), ("first", first)]
    }

    /// What `relic5 import` prints, and after how many seconds.
    static let printed: [(Double, String)] = [
        (0, "2026-12-25 21:38:46 relic5 import (harbor -> https://reef.example:8796)"),
        (2, "\u{1b}[2K  scan ⠹ 14,920 entries walked · 61 homes · 0 .jsonl listed · 2s"), (6, "\u{1b}[2K  scan ⠼ 48,210 entries walked · 61 homes · 30,877 .jsonl listed · 6s"),
        (7, "run: 2 folders could not be read, e.g. ~/Desktop"), (7, "ledger: 31,204 versions of 30,877 files"),
        (7, "run: scan 7.1s · new 14 · grown 6 · rewritten 0 · unchanged 30,857 · gone 0 · 0.21 GB to read"),
        (11, "parse: 20 files · 212 MB · 61,480 rows in 3.6s"), (19, "  2026-12: 61,480 rows + 1,902,118 -> 2026-12.parquet"), (19, "merge: 1 months in 8.2s · total 8.4s"),
        (21, "vaults: 12 repos, 4,310 notes"), (22, "run: done in 22.4s · 61,480 rows · 1 month"),
        (23, "  extract ⠋ 0.3s"), (30, "  extract ✓ 8.1s"), (31, "  push    ⠙ 0.4s"), (44, "  push    ⠴ 13.6s"),
    ]
    static let rest: [(Double, String)] = [
        (69, "  push    ✓ 38.9s"), (69, "╭─ ▓▒░ RELIC5·IMPORT ░▒▓ ──────────────────╮"), (69, "│ harbor -> hub reef: text 1,449,107 · thinking 156,089     │"),
        (69, "│ not read: ~/Desktop, ~/Documents. macOS would first ask on the screen (docs/IMPORT.md) │"), (69, "│ 3 part(s) cut in 8.0s · 61,480 chunks · pushed 3 month files, 1.9 MB │"),
        (69, "│ the hub indexes it now                                    │"), (69, "│ sync queued · total 69.8s                                 │"), (69, "╰───────────────────────────────────────────╯"),
    ]
    static func run(_ lines: [(Double, String)], ago: Double, end: Outcome? = nil) -> ImportRun {
        let since = now.addingTimeInterval(-ago)
        var r = ImportRun(since: since)
        for (s, line) in lines { r.hear(line, at: since.addingTimeInterval(s)) }
        if let end { r.finish(end, at: since.addingTimeInterval((lines.last?.0 ?? 0) + 1)) }
        return r
    }
    /// name, the import, open, how long the last one took
    static var imports: [(String, ImportRun, Bool, [String: Double])] {
        let last = ["scan": 24.0, "extract": 9, "push": 47], done = run(printed + rest, ago: 95, end: .done(""))
        let no = printed.dropLast() + [(64, "  push    ✗ rc=255 32.4s  ssh: connect to host reef port 22: Operation timed out"), (64, "│ push FAILED rc=255 · sync not checked │")]
        return [("begins", run(Array(printed.prefix(2)), ago: 3), true, last), ("first", run(Array(printed.prefix(12)), ago: 25), true, [:]), ("sends", run(printed, ago: 45), true, last),
                ("done", done, false, last), ("open", done, true, last),
                ("failed", run(Array(no), ago: 95, end: .failed("Sending failed: ssh: connect to host reef port 22: Operation timed out")), true, last),
                ("stopped", run(Array(printed.prefix(12)), ago: 60, end: .note("Stopped. The next import goes on from there.")), false, last)]
    }

    static var hits: [SearchHit] {
        let raw = #"""
        {"hits": [{"uid":"a1","partition":"2026-12","ts":"2026-12-25T13:12:00Z","role":"user","machines":["harbor"],"session_name":"Reef survey plan","text_snippet":"can we keep the coral budget under two boats this season? the coral team wants three","snippet_marks":[[16,21],[22,28],[62,67]]},
         {"uid":"a2","partition":"2026-12","ts":"2026-12-22T03:20:00Z","role":"assistant","machines":["harbor"],"session_name":"Budget table","text_snippet":"The coral budget is in the second sheet: 14 dives, two boats, one spare compressor. I moved the travel line below it so that the total stays the same.","snippet_marks":[[4,9],[10,16]]},
         {"uid":"a4","partition":"2026-12","ts":"2026-12-22T03:20:00Z","role":"assistant","machines":["harbor"],"session_name":"Budget table","text_snippet":"The coral budget is in the second sheet: 14 dives, two boats, one spare compressor. I moved the travel line below it so that the total stays the same.","snippet_marks":[[4,9],[10,16]]},
         {"uid":"a5","partition":"2026-12","ts":"2026-12-22T03:20:00Z","role":"assistant","machines":["harbor"],"session_name":"Budget table","text_snippet":"The coral budget is in the second sheet: 14 dives, two boats, one spare compressor. I moved the travel line below it so that the total stays the same.","snippet_marks":[[4,9],[10,16]]},
         {"uid":"a3","partition":"2026-11","ts":"2026-11-30T08:00:00Z","role":"user","machines":["tide"],"repo_key":"-opt-Code-github-com-sea-lab-survey","text_snippet":"งบปะการังรอบนี้ใช้ coral budget เดิมได้เลย","snippet_marks":[[19,24],[25,31]]}]}
        """#
        return try! SearchAnswer(J(data: Data(raw.utf8))).rows
    }
}
