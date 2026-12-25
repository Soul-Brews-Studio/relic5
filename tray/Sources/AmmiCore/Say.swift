import Foundation

/// What runs now, in words that need no knowledge of the hub's insides.
public struct Work: Equatable, Sendable {
    public var title: String          // "Indexing what m5 sent"
    public var since: Date?
    public var usual: Double?         // how long it took the last time
    public var share: Double?         // 0...1, only where the job itself knows how much there is
    public var detail: String?        // "4,096 of 12,546 texts"

    public init(title: String, since: Date? = nil, usual: Double? = nil, share: Double? = nil, detail: String? = nil) {
        (self.title, self.since, self.usual, self.share, self.detail) = (title, since, usual, share, detail)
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
        default: return j.verb.prefix(1).uppercased() + j.verb.dropFirst()
        }
    }

    /// What the hub does right now, the thing a person asks about first: is it in yet?
    public static func work(_ s: HubStatus, log: [HubJob]) -> Work? {
        func began(_ id: String) -> Date? { log.filter { $0.id == id }.map(\.at).min() }
        func pushed() -> String? { log.first { $0.verb == "push" && $0.state == "done" }?.machine }
        let open = s.running
        func work(_ j: HubJob?, _ title: String, _ lane: HubStatus.Lane?) -> Work {
            var w = Work(title: title, since: j.flatMap { began($0.id) } ?? j?.at, usual: lane?.lastSeconds)
            if let d = j?.done, let t = j?.total, t > 0, d <= t {
                w.share = d / t
                w.detail = "\(Num.full(Int(d))) of \(Num.full(Int(t))) \(j?.unit ?? "")".trimmingCharacters(in: .whitespaces)
            }
            return w
        }
        if let push = open.first(where: { $0.verb == "push" }) { return work(push, "\(push.machine ?? push.host) is sending", nil) }
        let index = open.first { $0.verb == "index" }
        if index != nil || s.index.running {
            return work(index, pushed().map { "Indexing what \($0) sent" } ?? "Indexing what came in", s.index)
        }
        let embed = open.first { $0.verb == "embed" }
        if embed != nil || s.embed.running {
            var w = work(embed, "Embedding what is new", nil)      // how long the last one took says nothing: it depends on how much there is
            if w.detail == nil, let n = embed?.done, n > 0, embed?.unit == "texts" { w.detail = Num.count(Int(n), "text") }
            return w
        }
        if let sync = open.first(where: { $0.verb == "sync" }) { return work(sync, "\(sync.machine ?? "A machine") collects what is new", nil) }
        return open.first.map { work($0, "\(noun($0)) runs", nil) }
    }

    /// The machine that sent last: "m5, 7 min ago"
    public static func newest(_ s: HubStatus, now: Date) -> String? {
        s.machines.compactMap { m in m.pushedAt.map { (m.name, $0) } }.max { $0.1 < $1.1 }.map { "\($0.0), \(When.ago($0.1, now: now))" }
    }

    /// The steps of an import that runs on another machine (docs/SYNC.md), for a person.
    public static func step(_ s: String?) -> String {
        switch s {
        case "scan", "extract": return "reading"
        case "push": return "sending"
        case nil, "": return "working"
        case let s?: return s
        }
    }

    /// How a machine is, in one or two words.
    public static func machine(_ m: HubStatus.Machine) -> String {
        if m.partial { return "incomplete" }
        switch m.state {
        case .ok: return "ok"
        case .away: return "away"
        case .late: return m.occasional ? "away" : "silent"
        case .stale: return "ok"          // its check is older than its push: nothing is wrong, the next import compares again
        case .mismatch: return "differs"
        case .unknown: return m.pushedAt == nil ? "nothing yet" : "ok"
        }
    }
}
