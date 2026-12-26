import Foundation

/// What became of a command of this Mac, in a sentence, from what it printed.
public enum Outcome: Equatable, Sendable {
    case done(String), failed(String)
    case note(String)               // nothing went wrong, and nothing came of it
}

public enum Results {
    public static func of(_ arguments: [String], code: Int32, lines: [String], seconds: Double) -> Outcome {
        let took = When.duration(seconds)
        if arguments.first == "sync", let end = sync(lines, took: took) { return end }
        if code == 0 { return .done("Sent in \(took). The hub does the rest.") }
        let said = why(lines) ?? "it ended with error \(code)"
        return .failed(code == 2 ? "This Mac is not set up to send: \(said)" : said.prefix(1).uppercased() + said.dropFirst())
    }

    /// `relic5 sync --json`: what each machine came to.
    private static func sync(_ lines: [String], took: String) -> Outcome? {
        var order: [String] = [], last: [String: J] = [:]
        for l in lines {
            guard let j = try? J(data: Data(l.utf8)), let m = j["machine"].string else { continue }
            if last[m] == nil { order.append(m) }
            last[m] = j
        }
        func those(_ states: String...) -> [String] { order.filter { states.contains(last[$0]?["state"].string ?? "") } }
        let ok = those("done", "called"), bad = those("failed"), away = those("away")
        guard !order.isEmpty else { return nil }
        func names(_ m: [String]) -> String { m.count < 2 ? m.joined() : m.dropLast().joined(separator: ", ") + " and " + m.last! }
        let came = ok.isEmpty ? "" : "\(names(ok)) \(ok.count == 1 ? "has" : "have") sent"
        if let b = bad.first {
            let more = bad.count > 1 ? " \(names(Array(bad.dropFirst()))) failed too." : ""
            return .failed("\(b) failed: \(Needs.clip(last[b]?["line"].string ?? "it does not say why", 200)).\(more)" + (came.isEmpty ? "" : " \(came)."))
        }
        if ok.isEmpty { return away.isEmpty ? nil : .note("\(names(away)) \(away.count == 1 ? "is" : "are") not there now.") }
        return .done("\(came), in \(took)." + (away.isEmpty ? " The hub does the rest." : " Not there: \(names(away))."))
    }

    /// The reason in what an import printed: the scan, which has no ✗ but says why and ends, else the first step with one, else its last words.
    /// The steps have the names that stand in the panel.
    static func why(_ lines: [String]) -> String? {
        let plain = lines.map(plain).filter { !$0.isEmpty }
        if let scan = plain.first(where: { $0.contains(#/^scan rc=(?!0:)/#) }) {
            return Needs.clip("\(ImportRun.Step(id: "scan").name) failed: \(plain.last { $0.hasPrefix("relic-scan: ") }.map { String($0.dropFirst(12)) } ?? scan)", 200)
        }
        for l in plain {
            guard let m = l.firstMatch(of: #/^(\S+)\s+✗\s*(rc=\d+)?\s*(?:[\d.]+\s?m?s)?\s*(.*)$/#) else { continue }
            let rest = String(m.3), step = ImportRun.Step(id: String(m.1)).name
            return Needs.clip("\(step) failed: \(rest.isEmpty ? m.2.map(String.init) ?? "it does not say why" : rest)", 200)
        }
        return plain.last { !$0.contains("RELIC5·IMPORT") }.map { Needs.clip($0, 200) }
    }

    /// A line without colours and without the drawn frame around it.
    static func plain(_ s: String) -> String {
        s.replacing(#/\u{1b}\[[0-9;?]*[A-Za-z]/#, with: "").trimmingCharacters(in: CharacterSet(charactersIn: " \t│╭╮╰╯─▓▒░"))
    }
}
