import Foundation

/// How much was said per hour, for the small chart: the last 24 hours, so that it is not empty after midnight.
public struct Activity: Equatable, Sendable {
    public var hours: [Int] = []      // oldest first, the last one is the hour that runs now
    public var firstHour = 0          // the clock hour of hours[0], in Bangkok
    public var before = 0             // the 24 hours before these

    public init() {}
    public var total: Int { hours.reduce(0, +) }
    public var peak: Int { hours.max() ?? 0 }

    /// The two days before today are asked for: the route knows days, not "the last 48 hours".
    public static func query(now: Date = Date()) -> [String: String] { ["by": "hour", "since": day(now.addingTimeInterval(-2 * 86400))] }

    /// The route leaves out hours in which nothing was said.
    public init(_ j: J, now: Date = Date()) throws {
        guard j["buckets"].exists else { throw HubError.shape }
        let buckets = j["series"].array.first?["counts"] ?? J(nil)   // no series at all: nothing was said in these days
        let key = Self.formatter("yyyy-MM-dd'T'HH")
        let counts = (0..<48).map { back in buckets[key.string(from: now.addingTimeInterval(Double(-back) * 3600))].int ?? 0 }
        hours = counts[0..<24].reversed()
        before = counts[24..<48].reduce(0, +)
        firstHour = Int(Self.formatter("HH").string(from: now.addingTimeInterval(-23 * 3600))) ?? 0
    }

    private static func day(_ d: Date) -> String { formatter("yyyy-MM-dd").string(from: d) }
    private static func formatter(_ f: String) -> DateFormatter {
        let d = DateFormatter()
        d.locale = Locale(identifier: "en_US_POSIX")
        d.timeZone = When.bangkok
        d.dateFormat = f
        return d
    }
}
