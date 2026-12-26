import Foundation

/// What runs now, in words that need no knowledge of the hub's insides.
public struct Work: Equatable, Sendable {
    public var title: String          // "Indexing what m5 sent"
    public var since: Date?
    public var usual: Double?         // how long it took the last time
    public var share: Double?         // 0...1, only where the job itself knows how much there is
    public var detail: String?        // "4,096 of 12,546 texts"
    public var then: String           // what somebody has from it, or may do meanwhile

    public init(title: String, since: Date? = nil, usual: Double? = nil, share: Double? = nil, detail: String? = nil, then: String = "It can be found as soon as this is done.") {
        (self.title, self.since, self.usual, self.share, self.detail, self.then) = (title, since, usual, share, detail, then)
    }

    /// "38 s so far"
    public func sofar(now: Date) -> String? { since.map { "\(When.duration(now.timeIntervalSince($0))) so far" } }
    /// How far the picture goes: the real share, else the time against the last run, and then never quite to the end.
    public func progress(now: Date) -> Double? {
        if let share { return min(max(share, 0), 1) }
        guard let since, let usual, usual > 5 else { return nil }
        return min(now.timeIntervalSince(since) / usual, 0.95)
    }
}

public enum Say {
    /// "The index", "The push of m5": the subject of a sentence.
    static func noun(_ j: HubJob) -> String {
        switch j.verb {
        case "index", "index-vectors": return "The index"
        case "embed": return "Embedding"
        case "push": return j.machine.map { "Sending from \($0)" } ?? "Sending"
        case "sync": return j.machine.map { "The sync of \($0)" } ?? "A sync"
        case "backup": return "The backup"
        case "restore-test": return "The test of the backup"
        case "offsite": return "The copy to another place"
        case "seal-day": return "Closing a month"
        default: return j.verb.prefix(1).uppercased() + j.verb.dropFirst()
        }
    }

    /// What the hub does right now, the thing a person asks about first: is it in yet?
    public static func work(_ s: HubStatus, log: [HubJob]) -> Work? {
        func pushed() -> String? { log.first { $0.verb == "push" && $0.state == "done" }?.machine }
        let open = s.running
        func work(_ j: HubJob?, _ title: String, usual: Double? = nil, then: String? = nil) -> Work {
            var w = Work(title: title, since: j?.since, usual: usual)
            if let then { w.then = then }
            if let d = j?.done, let t = j?.total, t > 0, d <= t {
                w.share = d / t
                w.detail = "\(Num.full(Int(d))) of \(Num.full(Int(t))) \(j?.unit ?? "")".trimmingCharacters(in: .whitespaces)
            }
            return w
        }
        if let push = open.first(where: { $0.verb == "push" }) { return work(push, "\(push.machine ?? push.host) is sending") }
        let index = open.first { $0.verb == "index" }
        if index != nil || s.index.running {
            return work(index, pushed().map { "Indexing what \($0) sent" } ?? "Indexing what came in", usual: s.index.lastSeconds)
        }
        let embed = open.first { $0.verb == "embed" }
        if embed != nil || s.embed.running {     // how long the last one took says nothing: it depends on how much there is
            var w = work(embed, "Embedding what is new", then: "Its words can be found already, its meaning after this.")
            if w.detail == nil, let n = embed?.done, n > 0, embed?.unit == "texts" { w.detail = Num.count(Int(n), "text") }
            return w
        }
        if let sync = open.first(where: { $0.verb == "sync" }) { return work(sync, "\(sync.machine ?? "A machine") collects what is new") }
        return open.first.map { work($0, "\(noun($0)) runs", then: "Searching goes on as always.") }
    }

    /// Whether the push that ran last has an end, and a good one. A log without any push has none that broke off.
    public static func lastPushArrived(_ log: [HubJob]) -> Bool { log.first { $0.verb == "push" }.map { $0.state == "done" } ?? true }

    /// Whether the hub is about to go on by itself. Between a push and its index, and between that and the embedding, nothing runs for a
    /// few seconds.
    public static func goesOn(_ s: HubStatus, now: Date) -> Bool {
        func soon(_ l: HubStatus.Lane) -> Bool { l.waiting > 0 && l.error == nil && l.held == nil && l.nextAt.map { $0.timeIntervalSince(now) < 20 } ?? true }
        return s.automatic && (soon(s.index) || (s.embedder != nil && soon(s.embed)))
    }

    /// What is not in yet though nothing runs. The hub goes on by itself, so nobody has to do a thing; "all caught up" would still be wrong.
    public static func waits(_ s: HubStatus, now: Date) -> (String, String)? {
        func when(_ l: HubStatus.Lane) -> String {
            if l.held != nil { return "The hub waits until more memory is free." }
            if let t = l.nextAt, t > now { return "The hub goes on at \(When.clock(t, now: now))." }
            return "The hub goes on by itself in a moment."
        }
        if s.index.waiting > 0 { return ("Something new waits for the index.", when(s.index)) }
        if s.embed.waiting > 0 { return ("Everything can be found by its words.", "By meaning too, once \(Num.count(s.embed.waiting, "more text")) \(s.embed.waiting == 1 ? "is" : "are") embedded. \(when(s.embed))") }
        return nil
    }

    /// The machine that sent last: "m5, 7 min ago"
    public static func newest(_ s: HubStatus, now: Date) -> String? {
        s.machines.compactMap { m in m.pushedAt.map { (m.name, $0) } }.max { $0.1 < $1.1 }.map { "\($0.0), \(When.ago($0.1, now: now))" }
    }

    /// The steps of an import that runs on another machine (docs/SYNC.md), for a person.
    public static func step(_ s: String?) -> String {
        switch s {
        case "scan": return "reading"
        case "extract": return "sorting"
        case "push": return "sending"
        case nil, "": return "working"
        case let s?: return s
        }
    }

    /// How a machine is, in one or two words.
    public static func machine(_ m: HubStatus.Machine) -> String {
        if m.partial, m.state != .mismatch { return "incomplete" }
        switch m.state {
        case .ok: return "ok"
        case .away: return "occasional"    // its own setting on the hub (docs/MACHINES.md). "Not there" is said of the line, of what does not answer now
        case .late: return m.occasional ? "occasional" : "silent"
        case .stale: return "ok"          // its check is older than its push: nothing is wrong, the next import compares again
        case .mismatch: return "differs"
        case .unknown: return m.pushedAt == nil ? "nothing yet" : "ok"
        }
    }

    // MARK: no answer, and what to do about it

    /// No address is set, or what stands there is none.
    public static func noHub(_ f: HubFiles) -> String { "Write its address into \(f.shown(f.hubURLFile)), one line, for example https://hub.example.ts.net:8796" }
    public static func wantsToken(_ machine: String, in file: String = "~/.config/relic5/token") -> String { "It wants a token for \(machine) in \(file)." }

    /// Why a search came back with nothing.
    public static func noAnswer(_ e: Error, _ f: HubFiles) -> String {
        switch e as? HubError {
        case .noHub: return "This Mac has no hub yet. \(noHub(f))"
        case .refused: return "The hub does not know this Mac. \(wantsToken(f.machine(), in: f.shown(f.tokenFile)))"
        default: return "The hub gave no answer. Return tries again."
        }
    }
}
