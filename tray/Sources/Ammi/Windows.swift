import AmmiCore
import AppKit
import OSLog
import SwiftUI

/// log stream --predicate 'subsystem == "studio.soulbrews.ammi"' --level debug
let logger = Logger(subsystem: "studio.soulbrews.ammi", category: "windows")

/// The panel's window. It takes the keyboard without taking the front from the app somebody works in, as Spotlight does.
final class KeyPanel: NSPanel {
    var onKey: (NSEvent) -> Bool = { _ in false }
    override var canBecomeKey: Bool { true }

    override func sendEvent(_ e: NSEvent) {
        if e.type == .keyDown, onKey(e) { return }
        super.sendEvent(e)
    }

    /// Copy, paste and undo: the app in front owns the menu bar, so these keys find no menu of ours. With ⌘ held a Thai keyboard sends
    /// the Latin letter in `characters` only.
    static func edit(_ e: NSEvent) -> Selector? {
        guard e.modifierFlags.intersection([.command, .option, .control]) == .command else { return nil }
        return edits[e.characters?.lowercased() ?? ""] ?? edits[e.charactersIgnoringModifiers?.lowercased() ?? ""]
    }

    override func performKeyEquivalent(with e: NSEvent) -> Bool {
        if let action = Self.edit(e) {
            let redo = e.modifierFlags.contains(.shift) && action == Selector(("undo:"))
            if NSApp.sendAction(redo ? Selector(("redo:")) : action, to: nil, from: self) { return true }
        }
        return super.performKeyEquivalent(with: e)
    }
    private static let edits: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)),
                                                    "a": #selector(NSText.selectAll(_:)), "z": Selector(("undo:"))]
}

@MainActor
final class PanelController: NSObject, NSWindowDelegate {
    private let model: Model
    private var panel: KeyPanel?
    private var host: NSHostingController<PanelView>?
    private var outside: Any?
    private var closedAt: ContinuousClock.Instant?      // no Date: that one can be set back
    private var size = CGSize(width: Size.panel, height: 420)
    var sign: () -> (CGRect, NSScreen)? = { nil }        // where the sign in the menu bar is
    var onToggle: (Bool) -> Void = { _ in }

    init(model: Model) { self.model = model }
    var isOpen: Bool { panel?.isVisible ?? false }
    var window: NSWindow? { panel }

    /// A click on the sign while the panel is open takes the keyboard from it first, which closes it: that same click must not open
    /// it again.
    func toggle() { if isOpen { close() } else if closedAt.map({ $0.duration(to: .now) > .milliseconds(250) }) ?? true { open() } }

    func open() {
        let p = build()
        model.panelOpen = true
        if let screen = sign()?.1 { model.room = screen.visibleFrame.height - 14 }
        if let host { size = host.sizeThatFits(in: CGSize(width: Size.panel, height: 10_000)) }     // or it would jump right after it opens
        place()
        p.makeKeyAndOrderFront(nil)
        model.finder.focus += 1
        DispatchQueue.main.async { [weak self] in self?.selectAll() }
        onToggle(true)
        outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in Task { @MainActor in self?.close("a click elsewhere") } }
    }

    func close(_ why: String = "asked") {
        guard isOpen else { return }
        logger.debug("panel closed: \(why, privacy: .public)")
        closedAt = .now
        panel?.orderOut(nil)
        model.panelOpen = false
        outside.map(NSEvent.removeMonitor)
        outside = nil
        onToggle(false)
    }

    /// The words from before stay, selected: the first letter takes their place, as in Spotlight.
    func selectAll() { (panel?.firstResponder as? NSTextView)?.selectAll(nil) }

    func windowDidResignKey(_ notification: Notification) { close("another window took the keyboard") }

    /// The window, made once.
    func build() -> KeyPanel {
        if let panel { return panel }
        let p = KeyPanel(contentRect: CGRect(origin: .zero, size: size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        p.level = .popUpMenu
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.animationBehavior = .utilityWindow
        p.delegate = self
        p.title = "Ammi"
        p.setAccessibilitySubrole(.systemDialog)     // a window without a frame is nothing to VoiceOver otherwise
        p.onKey = { [weak self] e in self?.key(e) ?? false }
        let h = NSHostingController(rootView: PanelView(model: model) { [weak self] s in self?.resize(s) })
        h.sizingOptions = []                     // this controller moves the window, top edge fixed
        host = h
        let box = NSView(frame: CGRect(origin: .zero, size: size))
        h.view.frame = box.bounds
        h.view.autoresizingMask = [.width, .height]
        box.addSubview(h.view)
        p.contentView = box
        panel = p
        return p
    }

    private func resize(_ s: CGSize) {
        guard abs(s.height - size.height) > 0.5 else { return }
        size = s
        place()
    }

    private func place() {
        guard let panel, let (rect, screen) = sign() else { return }
        panel.setFrame(Placement.panel(size: size, sign: rect, screen: screen.visibleFrame), display: true)
        panel.invalidateShadow()
    }

    func key(_ e: NSEvent) -> Bool {
        // while a letter or a word is being composed (´ and then e, or Japanese), return, esc and the arrows belong to that
        if (panel?.firstResponder as? NSTextView)?.hasMarkedText() == true { return false }
        let f = model.finder, command = e.modifierFlags.contains(.command)
        switch Int(e.keyCode) {
        case 53:                                          // esc: first the search, then the panel
            if f.active { f.clear() } else { close() }
        case 125 where f.active: f.move(1)                // down
        case 126 where f.active: f.move(-1)               // up
        case 36, 76:                                      // return
            guard f.active else { return false }
            if command { model.visitAllHits(); close() } else if f.words != f.asked || f.hits.isEmpty { f.now() } else { model.visit(f.hits[f.picked]); close() }
        case 40 where command && !e.modifierFlags.contains(.option): f.focus += 1; selectAll()        // ⌘K
        case 12 where command: NSApp.terminate(nil)       // ⌘Q
        default: return false
        }
        return true
    }
}

/// The popup: on every space, above everything, and no click ever stops at it.
@MainActor
final class PopupController {
    private let model: Model
    private var panel: NSPanel?
    private var hide: Task<Void, Never>?
    init(model: Model) { self.model = model }

    func update() {
        // the panel says the same in more words, and work of a few seconds is over before anybody has looked. Once it is out it stays
        // until all is done: a push, its index and the embedding
        let worth = model.scene.busySince.map { model.popupOpen || Date().timeIntervalSince($0) > 8 } ?? false
        let happy = model.popupOpen && (model.scene.happyUntil.map { $0 > Date() } ?? false)
        (worth || happy) && model.settings.popup && !model.panelOpen ? show() : leave()
    }

    private func show() {
        hide?.cancel()
        hide = nil
        guard !model.popupOpen else { return }
        let p = panel ?? make()
        panel = p
        // the screen with the pointer is the one somebody looks at
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(NSEvent.mouseLocation) }) ?? NSScreen.main else { return }
        let chippy = NSWorkspace.shared.runningApplications.contains { $0.bundleIdentifier?.hasPrefix("studio.soulbrews.ane-embed") ?? false }
        p.setFrame(Placement.popup(size: Size.popup, screen: screen.visibleFrame, besides: chippy ? 182 : 0), display: true)
        p.alphaValue = 0
        p.orderFrontRegardless()
        model.popupOpen = true
        fade(p, to: 1, in: 0.25)
    }

    private func fade(_ p: NSPanel, to: CGFloat, in seconds: Double) {
        NSAnimationContext.runAnimationGroup { $0.duration = seconds; p.animator().alphaValue = to }
    }

    private func leave() {
        guard model.popupOpen, hide == nil, let p = panel else { return }
        fade(p, to: 0, in: 0.6)
        hide = Task { [weak self] in
            try? await Task.sleep(for: .seconds(0.7))
            guard !Task.isCancelled else { p.alphaValue = 1; return }
            p.orderOut(nil)
            self?.model.popupOpen = false
            self?.hide = nil
        }
    }

    private func make() -> NSPanel {
        let p = NSPanel(contentRect: CGRect(origin: .zero, size: Size.popup), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.title = "Ammi works"
        p.contentView = NSHostingView(rootView: PopupView(model: model))
        return p
    }
}
