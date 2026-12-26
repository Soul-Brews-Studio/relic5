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
        let busy = Model(sample: named["fine"]!)
        busy.task = .running("Reading and sending what is new on this Mac", since: now.addingTimeInterval(-7))
        busy.showNotes = true
        save(still(busy), "\(folder)/panel-import.png")
        let failed = Model(sample: named["fine"]!)
        failed.task = .failed("Sending failed: ssh: connect to host reef port 22: Operation timed out")
        save(still(failed), "\(folder)/panel-failed.png")
        let stopped = Model(sample: named["fine"]!)
        stopped.task = .note("Stopped. The next import goes on from there.")
        save(still(stopped), "\(folder)/panel-stopped.png")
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
        let b = h.bounds, scale: CGFloat = 2
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(b.width * scale), pixelsHigh: Int(b.height * scale), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        rep.size = b.size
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
        var first = Scene()
        first.address = "https://reef.example:8796"
        return [("fine", base), ("linked", linked), ("waits", waits), ("working", working), ("embedding", embedding), ("needs", needs), ("down", down), ("signed-out", out), ("first", first)]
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
