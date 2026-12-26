import CoreGraphics
import Foundation

/// When a Mac that nobody sits at gets imported (#546).
public enum Idle {
    public static let away: TimeInterval = 180           // no mouse and no key for so long: nobody is there
    public static let apart: TimeInterval = 15 * 60      // not sooner after the last push or try
    public static let again: TimeInterval = 3600         // while the same absence goes on: agents may work on

    /// `idle`: seconds since somebody touched this Mac. `last`: the last push that the hub knows, by whomever, or the last try from here.
    public static func due(idle: TimeInterval, last: Date?, now: Date) -> Bool {
        guard idle >= away else { return false }
        guard let last else { return true }
        let left = now.addingTimeInterval(-idle)
        return now.timeIntervalSince(last) >= (last.timeIntervalSince(left) >= away ? again : apart)
    }

    /// Seconds since the last mouse move, click, scroll or key, as the system counts them. It needs no permission and says nothing of what it was.
    public static func seconds() -> TimeInterval {
        CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!)
    }
}
