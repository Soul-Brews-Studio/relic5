import Foundation

/// How Ammi feels: the one thing the menu bar and the panel both say.
public enum Mood: String, CaseIterable, Sendable {
    case fine       // everything is in, nothing runs
    case working    // the hub indexes, embeds or takes something in
    case needsYou   // something waits for a person
    case down       // the hub does not answer
    case signedOut  // it answers, but not to this Mac
    case waiting    // not asked yet
}
