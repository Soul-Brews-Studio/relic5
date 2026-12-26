import Foundation

/// An import of this Mac while it runs: its steps and its own words, from what `relic5 import` prints. A plain value, so a picture
/// and a test can be made from lines.
public struct ImportRun: Equatable, Sendable {
    public enum State: Equatable, Sendable { case waiting, running, done, failed }

    public struct Step: Equatable, Sendable, Identifiable {
        public var id: String                    // the program's own word for it: "extract"
        public var state = State.waiting
        public var detail = ""                   // "82 new, 29 longer, 1.80 GB"
        public var since: Date?
        public var seconds: Double?              // how long it took, by the program's own clock

        /// What a person calls it.
        public var name: String {
            switch id {
            case "scan": return "Reading"
            case "extract": return "Sorting"
            case "push": return "Sending"
            case "index": return "Indexing"
            case "embed": return "Embedding"
            case "sync": return "Comparing"
            default: return id.prefix(1).uppercased() + id.dropFirst()
            }
        }
        /// So long until now, or in all.
        public func took(now: Date) -> Double? { seconds ?? (state == .running ? since.map { now.timeIntervalSince($0) } : nil) }
    }

    public let since: Date
    public private(set) var steps = [Step(id: "scan"), Step(id: "extract"), Step(id: "push")]
    /// As a terminal would show it now: a line that only counts is replaced by the next one.
    public private(set) var lines: [String] = []
    public private(set) var end: Outcome?
    public private(set) var seconds: Double?     // in all
    private var counting = false                 // the last line only counts
    private var fresh: Int?, longer: Int?        // transcripts that the scan read
    private var went: Went?                      // what the push itself says that it took along
    private var queued = false                   // the hub indexes it
    private var keeps = false                    // the skip list keeps sessions here
    private var unread: String?                  // "~/Desktop, ~/Documents": left out, for macOS would first ask on the screen
    private enum Went: Equatable, Sendable { case months, notes, nothing }

    /// The hub takes over after the push; one from before #442 has its index run by the import, and those steps come when they begin.
    public init(since: Date) {
        self.since = since
        steps[0].state = .running
        steps[0].since = since
    }

    public var isRunning: Bool { end == nil }
    public var hasFailed: Bool { if case .failed = end { true } else { false } }
    /// What it does now, in a sentence.
    public var doing: String {
        switch now?.id {
        case "scan": return "Looking for what is new."
        case "extract": return "Sorting what is new."
        case "push": return "Sending it to the hub."
        case "index", "embed", "sync": return "It is on the hub."
        default: return "Importing this Mac."
        }
    }
    public var now: Step? { steps.first { $0.state == .running } }
    public var output: String { lines.joined(separator: "\n") }

    // MARK: what it prints

    static let most = 400
    public mutating func hear(_ raw: String, at: Date) {
        guard end == nil else { return }
        let line = Self.visible(raw), text = Results.plain(raw)
        guard !text.isEmpty else { return }
        let counts = Self.onlyCounts(raw)
        if counting { lines.removeLast() }
        lines.append(line)
        counting = counts
        if lines.count > Self.most { lines.removeFirst(lines.count - Self.most) }
        read(text, at: at)
    }

    private mutating func read(_ text: String, at: Date) {
        if let m = text.firstMatch(of: #/^([a-z][a-z-]*)\s+(?:([\u{2800}-\u{28FF}])|(✓)|(✗))\s*(.*)$/#) {   // "extract ⠋ 0.4s", "push ✗ rc=255 3.2s  why"
            let id = String(m.1), rest = String(m.5)
            if m.3 != nil { return finish(id, .done, seconds: Self.seconds(rest), at: at) }
            if m.4 != nil { return finish(id, .failed, seconds: Self.seconds(rest), at: at) }
            begin(id, at: at)
            if id == "scan", let n = rest.firstMatch(of: #/([\d,]+) entries walked/#) { set(id, "\(n.1) files looked at") }
            return
        }
        if text.hasPrefix("run: scan ") {
            func n(_ key: String) -> Int? { text.firstMatch(of: try! Regex("\\b\(key) ([\\d,]+)")).flatMap { Int(String($0.output[1].substring ?? "").replacing(",", with: "")) } }
            guard let new = n("new"), let grown = n("grown") else { return }
            (fresh, longer) = (new, grown + (n("rewritten") ?? 0))
            let parts = Self.count(new, longer!), size = text.firstMatch(of: #/([\d.,]+ [KMGT]?i?B) to read/#).flatMap { Self.size($0.1) }
            set("scan", parts.isEmpty ? "nothing new" : [parts, size].compactMap { $0 }.joined(separator: ", "))
        } else if text.hasPrefix("run: done in ") {
            finish("scan", .done, seconds: Self.seconds(String(text.dropFirst(13))), at: at)
        } else if text.hasPrefix("relic-scan: ") || text.contains(#/^scan rc=(?!0:)/#) {      // it says why and ends; the box at the end says the other one
            finish("scan", .failed, seconds: nil, at: at)
        } else if let m = text.firstMatch(of: #/\bpushed (\d+) month files?, ([\d.,]+ [KMGT]?i?B)/#) {
            set("push", [Num.count(Int(m.1) ?? 0, "file"), Self.size(m.2)].compactMap { $0 }.joined(separator: ", "))      // a month has one for each kind of row
            went = .months
        } else if text.contains("nothing new to push") {
            set("push", "nothing to send")
            went = .nothing
        } else if text.contains(#/\bpushed (\d+) files? of notes/#) {
            set("push", "notes and settings")
            went = .notes
        } else if text.contains("the hub indexes it now") {
            queued = true
        } else if let m = text.firstMatch(of: #/^skip list: ([\d,]+) sessions/#) {
            keeps = m.1 != "0"
        } else if let m = text.firstMatch(of: #/^not read: (.+?)(?:\. .*)?$/#) {
            unread = String(m.1)
        }
    }

    /// A step begins, and so the one before it is over, whether or not it said so.
    private mutating func begin(_ id: String, at: Date) {
        let i = place(id)
        guard steps[i].state == .waiting else { return }
        for j in steps.indices where j != i && steps[j].state == .running { close(j, .done, seconds: nil, at: at) }
        (steps[i].state, steps[i].since) = (.running, at)
    }
    private mutating func finish(_ id: String, _ state: State, seconds: Double?, at: Date) {
        begin(id, at: at)                        // a short one says only that it is over
        close(place(id), state, seconds: seconds, at: at)
    }
    private mutating func close(_ i: Int, _ state: State, seconds: Double?, at: Date) {
        guard steps[i].state != .failed else { return }
        steps[i].seconds = seconds ?? steps[i].seconds ?? steps[i].since.map { at.timeIntervalSince($0) }
        steps[i].state = state
    }
    private mutating func set(_ id: String, _ detail: String) { steps[place(id)].detail = detail }
    private mutating func place(_ id: String) -> Int {
        if let i = steps.firstIndex(where: { $0.id == id }) { return i }
        steps.append(Step(id: id))
        return steps.count - 1
    }

    // MARK: how it ends

    /// `outcome`: what its exit code and its lines say. One that went well says here what came of it.
    public mutating func finish(_ outcome: Outcome, at: Date) {
        seconds = at.timeIntervalSince(since)
        for i in steps.indices where steps[i].state == .running {
            switch outcome {
            case .done: close(i, .done, seconds: nil, at: at)
            case .failed: close(i, .failed, seconds: nil, at: at)
            case .note: (steps[i].state, steps[i].seconds) = (.waiting, nil)     // stopped: it is not done, and nothing is wrong with it
            }
        }
        guard case .done(let plain) = outcome else { end = outcome; return }
        end = .done([sentence(When.duration(seconds!)) ?? plain, unread.map { "Not looked at: \($0)." }].compactMap { $0 }.joined(separator: " "))
    }

    /// What was read is one thing and what went to the hub another: what an import read whose push then failed goes with the next one, and what
    /// the skip list names is read and stays here. So the push has the word, and the scan only says how many.
    private func sentence(_ took: String) -> String? {
        guard let fresh, let longer else { return nil }
        let one = fresh + longer == 1, read = Self.count(fresh, longer), files = "\(read) \(one ? "transcript" : "transcripts")"
        func then(_ it: String, _ can: String) -> String {
            queued ? "The hub indexes \(it) now." : steps.contains { $0.id == "index" && $0.state == .done } ? "\(can) can be found now." : "The hub does the rest."
        }
        switch (went, read.isEmpty) {
        case (.months, true): return "Sent what was still waiting here, in \(took). \(then("it", "It"))"
        case (.months, false), (nil, false):
            return "\(files) sent\(keeps ? ", without what the skip list keeps here," : ",") in \(took). \(one ? then("it", "It") : then("them", "They"))"
        case (.notes, true): return "No new session on this Mac; notes or settings were sent, in \(took)."
        case (.notes, false): return "\(files), and nothing in \(one ? "it" : "them") for the hub; notes or settings were sent, in \(took)."
        case (.nothing, false): return "\(files), and nothing in \(one ? "it" : "them") for the hub. It took \(took)."
        case (.nothing, true), (nil, true): return "Nothing new on this Mac. It took \(took)."
        }
    }

    /// It failed, and the hub has got nothing from this Mac since, by whichever way.
    public func isOut(pushedAt: Date?) -> Bool {
        guard hasFailed, let seconds else { return false }
        return pushedAt.map { $0 <= since.addingTimeInterval(seconds) } ?? true
    }

    // MARK: how far it is

    /// How long each step took, to tell the next time how long it may take.
    public var times: [String: Double] { Dictionary(uniqueKeysWithValues: steps.compactMap { s in s.state == .done ? s.seconds.map { (s.id, $0) } : nil }) }

    /// 0...1 against the last import, step by step, so that a step that ends sooner moves it on; never quite full before the end.
    public func share(now: Date, last: [String: Double]) -> Double? {
        guard isRunning, let all = Self.sum(last), let left = left(now: now, last: last) else { return isRunning ? nil : 1 }
        return min(max(1 - left / all, 0), 0.97)
    }
    /// The seconds that are left, by the last import. A step that takes longer than the last time counts as almost done.
    public func left(now: Date, last: [String: Double]) -> Double? {
        guard isRunning, Self.sum(last) != nil else { return nil }
        return steps.reduce(0) { sum, s in
            let usual = last[s.id] ?? 0
            switch s.state {
            case .waiting: return sum + usual
            case .running: return sum + max(usual - (s.took(now: now) ?? 0), 0)
            case .done, .failed: return sum
            }
        }
    }
    private static func sum(_ last: [String: Double]) -> Double? { let s = last.values.reduce(0, +); return s > 5 ? s : nil }

    // MARK: words

    /// A line that the next one replaces: the frame of a spinner, or relic-scan's bar ("parse ━━╸── 45%  …").
    public static func onlyCounts(_ s: String) -> Bool {
        s.unicodeScalars.contains { (0x2800...0x28ff).contains($0.value) } || Results.plain(s).contains(#/^parse\s+[━╸─╺]/#)
    }
    /// The programs give a size in one unit, however small it is: "0.00 GB" and "0.0 MB" say nothing.
    private static func size(_ s: Substring) -> String? { s.contains(#/[1-9]/#) ? String(s) : nil }
    /// "82 new and 29 longer", "1 new", ""
    private static func count(_ new: Int, _ longer: Int) -> String {
        [new > 0 ? "\(Num.full(new)) new" : nil, longer > 0 ? "\(Num.full(longer)) longer" : nil].compactMap { $0 }.joined(separator: " and ")
    }
    /// "15.6s", "rc=255 3.2s  ssh: …", "32.9s · …", "250ms"
    private static func seconds(_ s: String) -> Double? {
        s.firstMatch(of: #/(?:^|\s)([\d.]+)\s?(ms|s|m)\b/#).flatMap { m in Double(m.1).map { m.2 == "ms" ? $0 / 1000 : m.2 == "m" ? $0 * 60 : $0 } }
    }
    /// A line without colours, with its indent and its frame: the eye finds the box at the end by it.
    static func visible(_ s: String) -> String {
        var t = s.replacing(#/\u{1b}\[[0-9;?]*[A-Za-z]/#, with: "").replacing("\r", with: "").replacing("\t", with: "  ")
        while t.last?.isWhitespace == true { t.removeLast() }
        // the drawn frame is as wide as a terminal, and this is not: only its words
        if let f = t.first(where: { !$0.isWhitespace }), "╭╰│".contains(f) { t = Results.plain(t) }
        return t
    }
}
