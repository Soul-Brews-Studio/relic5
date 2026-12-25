import Foundation

/// Times as the hub writes them: UTC with a Z, or Bangkok time with +0700.
public enum When {
    public static func parse(_ s: String?) -> Date? {
        guard var s, s.count >= 19 else { return nil }
        // 2026-12-25T21:54:11+0700 and .439Z both have to be read
        if let r = s.range(of: #"[+-]\d{4}$"#, options: .regularExpression) { s.insert(":", at: s.index(r.lowerBound, offsetBy: 3)) }
        if let r = s.range(of: #"\.\d+"#, options: .regularExpression) { s.removeSubrange(r) }
        return try? Date(s, strategy: .iso8601)
    }

    /// As the hub's jobs have it: 2026-12-25T14:54:11Z
    static func stamp(_ d: Date) -> String { d.formatted(.iso8601) }

    static let bangkok = TimeZone(identifier: "Asia/Bangkok")!
    /// 21:54, or "24 Dec 21:54" when it is another day
    public static func clock(_ d: Date, now: Date = Date()) -> String {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = bangkok
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = bangkok
        f.dateFormat = c.isDate(d, inSameDayAs: now) ? "HH:mm" : "d MMM HH:mm"
        return f.string(from: d)
    }

    /// 40 s, 6 min, 3 h, 2 days: one number, rounded down
    public static func span(_ seconds: Double) -> String {
        let s = max(0, seconds)
        switch s {
        case ..<60: return "\(Int(s)) s"
        case ..<3600: return "\(Int(s / 60)) min"
        case ..<(48 * 3600): return "\(Int(s / 3600)) h"
        default: return "\(Int(s / 86400)) days"
        }
    }
    /// 38 s, 2 min 5 s, 1 h 4 min: for something that runs
    public static func duration(_ seconds: Double) -> String {
        let s = Int(max(0, seconds).rounded())
        switch s {
        case ..<60: return "\(s) s"
        case ..<3600: return s % 60 == 0 ? "\(s / 60) min" : "\(s / 60) min \(s % 60) s"
        default: return "\(s / 3600) h \(s % 3600 / 60) min"
        }
    }
    public static func ago(_ d: Date, now: Date = Date()) -> String {
        let s = now.timeIntervalSince(d)
        return s < 45 ? "just now" : "\(span(s)) ago"
    }
}

public enum Num {
    /// 1,449,107
    public static func full(_ n: Int) -> String {
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_US")
        f.numberStyle = .decimal
        return f.string(from: n as NSNumber) ?? "\(n)"
    }
    /// 1.45 M, 711 k, 940
    public static func short(_ n: Int) -> String {
        switch n {
        case 1_000_000...: return String(format: n < 10_000_000 ? "%.2f M" : "%.1f M", Double(n) / 1e6)
        case 10_000...: return "\(n / 1000) k"
        default: return full(n)
        }
    }
    public static func count(_ n: Int, _ one: String, _ many: String? = nil) -> String { "\(full(n)) \(n == 1 ? one : many ?? one + "s")" }
}
