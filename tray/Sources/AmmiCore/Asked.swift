import Foundation

/// That somebody asks the hub something (GET /api/pulse): whose question it was and how many there were, never what was asked.
public struct Asked: Equatable, Sendable {
    public var n: Int, running: Int, from: String, minute: Int

    public init(n: Int = 0, running: Int = 0, from: String = "", minute: Int = 0) { (self.n, self.running, self.from, self.minute) = (n, running, from, minute) }
    public init(_ j: J) {
        self.init(n: j["n"].int ?? 0, running: j["running"].int ?? 0, from: j["from"].string ?? "", minute: j["minute"].int ?? 0)
    }

    /// "Answering m5 · 12 in the last minute"
    public var words: String { "Answering \(from.isEmpty || from == "loopback" ? "somebody" : from)" + (minute > 1 ? " · \(minute) in the last minute" : "") }
}
