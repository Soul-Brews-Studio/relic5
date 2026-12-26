import AppKit

/// Whether quitting has to wait for an answer (#536). An import that a person started here ends with the app, so that person is asked.
/// Nobody is asked for what the app began by itself, nor for an import that the hub called: that one is a process of its own and goes on.
@MainActor
enum Quit {
    /// `reason`: why the system wants the app to end, see below. A logout, a restart or a shutdown is never held up.
    nonisolated static func asks(startedByAPerson: Bool, reason: OSType?) -> Bool { startedByAPerson && reason == nil }

    /// The system ends every app with the same Apple event, and says in it why when the whole session ends (AERegistry.h, kAEQuitReason:
    /// 'rlgo', 'rest', 'shut', …). "Quit Ammi" and ⌘Q come without an event, and a script's quit comes without a reason.
    static func reason(_ e: NSAppleEventDescriptor? = NSAppleEventManager.shared().currentAppleEvent) -> OSType? {
        guard let e, e.eventClass == kCoreEventClass, e.eventID == kAEQuitApplication,
              let why = e.paramDescriptor(forKeyword: AEKeyword(kAEQuitReason)) ?? e.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason)) else { return nil }
        return why.enumCodeValue != 0 ? why.enumCodeValue : why.typeCodeValue      // either way it is a reason
    }

    /// Return goes on: whoever pressed ⌘Q without a thought loses nothing.
    static func question() -> NSAlert {
        let a = NSAlert()
        a.messageText = "This Mac is being imported."
        a.informativeText = "Quitting stops it. The next import goes on from there."
        a.addButton(withTitle: "Go on importing")
        a.addButton(withTitle: "Stop and quit")
        a.window.preventsApplicationTerminationWhenModal = false      // or a logout that comes while it is open would be held up by it
        return a
    }
}
