import Foundation

/// One hit of GET /api/search.
public struct SearchHit: Equatable, Sendable, Identifiable {
    public var id: String                    // the message
    public var month: String, session: String, seq: Int?
    public var text: String
    public var marks: [Range<Int>]           // what matched, in Unicode code points of `text`
    public var at: Date?, who: String        // "you" | "assistant"
    public var machine: String, place: String, name: String?
    public var times = 1                     // how many messages this row stands for

    public init?(_ j: J) {
        guard let uid = j["uid"].string, let snippet = j["text_snippet"].string else { return nil }
        id = uid
        month = j["partition"].string ?? j["locator"]["month"].string ?? ""
        session = j["session_uuid"].string ?? ""
        seq = j["seq"].int
        (text, marks) = Self.tidy(snippet, j["snippet_marks"].array.compactMap { m in
            guard m.array.count == 2, let a = m.array[0].int, let b = m.array[1].int, a < b else { return nil }
            return a..<b
        })
        at = When.parse(j["ts"].string)
        who = j["role"].string == "user" ? "you" : j["role"].string ?? ""
        machine = j["machines"].strings.first ?? ""
        place = Self.repo(j["repo_key"].string ?? "")
        name = j["session_name"].string ?? j["title"].string
    }

    /// Line breaks and runs of spaces become one space, and the marks move along.
    static func tidy(_ s: String, _ marks: [Range<Int>]) -> (String, [Range<Int>]) {
        var out = String.UnicodeScalarView(), to: [Int] = []      // to[i]: where code point i went
        for u in s.unicodeScalars {
            to.append(out.count)
            if u.properties.isWhitespace {
                if let last = out.last, last != " " { out.append(" ") } else if !out.isEmpty { to[to.count - 1] = out.count - 1 }
            } else { out.append(u) }
        }
        to.append(out.count)
        let kept = marks.compactMap { m -> Range<Int>? in
            guard m.lowerBound < to.count - 1 else { return nil }
            let (a, b) = (to[m.lowerBound], to[min(m.upperBound, to.count - 1)])
            return a < b ? a..<b : nil
        }
        return (String(out), kept)
    }

    /// "-opt-Code-github-com-Soul-Brews-Studio-relic5" -> "Soul-Brews-Studio-relic5": what comes after the host
    static func repo(_ key: String) -> String {
        guard let r = key.range(of: "-github-com-") else { return key.split(separator: "-").suffix(2).joined(separator: "-") }
        return String(key[r.upperBound...])
    }

    /// The page of this message on the hub. The path survives a sign-in, a fragment would not.
    public var page: String? {
        month.isEmpty ? nil : "/r/\(month)/\(id)"
    }
}

public struct SearchAnswer: Equatable, Sendable {
    public var hits: [SearchHit], note: String?
    public init(_ j: J) throws {
        guard j["hits"].exists else { throw HubError.shape }
        hits = j["hits"].array.compactMap(SearchHit.init)
        note = j["note"].string
    }

    /// What the hub is asked for, and what the panel has room for.
    public static let asked = 24, shown = 6

    /// The rows for the panel, best first, no two of them that a person could not tell apart: a task that went to four helper
    /// agents is four messages with the same words in the same session. One row stands for them, and says for how many.
    public var rows: [SearchHit] {
        var rows: [SearchHit] = [], known: [[String]: Int] = [:]
        for h in hits {
            let looks = [h.text, h.who, h.name ?? h.place, h.machine]
            if let i = known[looks] { rows[i].times += 1 } else { known[looks] = rows.count; rows.append(h) }
        }
        return Array(rows.prefix(Self.shown))
    }
}
