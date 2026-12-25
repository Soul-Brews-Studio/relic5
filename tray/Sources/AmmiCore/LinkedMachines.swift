import Foundation

/// A machine that registered with the hub and can be called (GET /api/links, docs/SYNC.md).
public struct LinkedMachine: Equatable, Sendable, Identifiable {
    public struct Call: Equatable, Sendable {
        public var id: String, state: String, step: String?, line: String?, at: Date?, endedAt: Date?
        public var isOpen: Bool { state == "waiting" || state == "running" }
    }
    public var name: String, online: Bool, lastSeen: Date?, call: Call?
    public var id: String { name }

    public init?(_ j: J) {
        guard let m = j["machine"].string else { return nil }
        (name, online, lastSeen) = (m, j["online"].bool ?? false, When.parse(j["last_seen"].string))
        let c = j["call"]
        call = c["id"].string.map { Call(id: $0, state: c["state"].string ?? "", step: c["step"].string, line: c["line"].string, at: When.parse(c["at"].string), endedAt: When.parse(c["ended_at"].string)) }
    }

    /// A hub from before this route answers 404: then nobody can be called, and that is all.
    public static func list(_ j: J) -> [LinkedMachine] { j["links"].array.compactMap(LinkedMachine.init).sorted { $0.name < $1.name } }
}

/// A line of `relic5 sync --json` in words; nil for what nobody has to read.
public enum SyncLine {
    public static func words(_ line: String) -> String? {
        guard let j = try? J(data: Data(line.utf8)), let m = j["machine"].string, let state = j["state"].string else { return nil }
        switch state {
        case "called": return "\(m) was called"
        case "importing": return "\(m) is \(Say.step(j["step"].string))"
        case "fetching": return "Taking in \(m)"
        case "done": return "\(m) is done"
        case "failed": return "\(m) failed" + (j["line"].string.map { ": \(Needs.clip($0, 120))" } ?? "")
        case "away": return "\(m) is not there"
        default: return nil
        }
    }
}
