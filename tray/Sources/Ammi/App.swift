import AmmiCore
import AppKit
import ServiceManagement

@MainActor
final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let model = Model(), link = Link()
    private var item: NSStatusItem!
    private lazy var panel = PanelController(model: model)
    private lazy var popup = PopupController(model: model)
    private lazy var hotkey = HotKey { [weak self] in self?.panel.toggle() }
    private var hotkeyFree = true
    private var shown: (MenuGlyph.Sign, String, Bool)?
    private var popupEnd: Task<Void, Never>?

    func applicationDidFinishLaunching(_ n: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.autosaveName = "ammi"
        if let b = item.button {
            b.imagePosition = .imageLeading
            b.font = .monospacedDigitSystemFont(ofSize: 12, weight: .medium)
            b.target = self
            b.action = #selector(clicked)
            b.sendAction(on: [.leftMouseDown, .rightMouseDown])
        }
        panel.sign = { [weak self] in
            guard let w = self?.item.button?.window, let s = w.screen ?? NSScreen.main else { return nil }
            return (w.frame, s)
        }
        panel.onToggle = { [weak self] open in
            // after the click itself, which would take the highlight away again
            DispatchQueue.main.async { self?.item.button?.highlight(open) }
            self?.popup.update()
        }
        model.onChange = { [weak self] in self?.changed() }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.model.loop(); self?.model.listen() }
        }
        hotkeyFree = hotkey.set(model.settings.hotkey)
        changed()
        model.start()
        if CommandLine.arguments.contains("--open-panel") { Task { try? await Task.sleep(for: .seconds(1)); self.panel.open() } }
    }

    /// Opened a second time from the Finder or Spotlight: then somebody looks for it.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool { panel.open(); return false }
    /// ammi://open?next=...: "Sign in with this Mac" on the hub's sign-in page.
    func application(_ application: NSApplication, open urls: [URL]) { urls.first.flatMap(WebAddress.asked).map { model.visit($0) } }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard Quit.asks(startedByAPerson: model.importsForAPerson, reason: Quit.reason()) else { return .terminateNow }
        // asked when this call is over: AppKit hears no logout inside it. Not from the main queue, which would stand still meanwhile
        if sender.modalWindow == nil { perform(#selector(askAndQuit), with: nil, afterDelay: 0) }
        return .terminateCancel
    }
    @objc private func askAndQuit() {
        panel.close()
        NSApp.activate()
        guard Quit.question().runModal() == .alertSecondButtonReturn else { return }
        // the import has a moment to end by itself: its push tells the hub that it was stopped (#534)
        Task { await model.stopAndWait(); NSApp.terminate(nil) }
    }
    func applicationWillTerminate(_ n: Notification) { link.stop() }

    @objc private func clicked() {
        if NSApp.currentEvent?.type == .rightMouseDown || NSApp.currentEvent?.modifierFlags.contains(.control) == true { panel.close(); menu() } else { panel.toggle() }
    }

    // MARK: the sign

    private func changed() {
        let s = model.scene
        let sign: MenuGlyph.Sign = s.mood == .down || s.mood == .signedOut ? .asleep : s.needs.isEmpty && !model.isOut ? .plain : .dot
        // one short number at most: how far it is, how long it runs, or how many things wait
        var words = model.importWords ?? ""
        if !words.isEmpty {} else if let w = s.work {
            if let share = w.share { words = "\(Int(share * 100))%" } else if let t = s.busySince.map({ Date().timeIntervalSince($0) }), t >= 60 { words = "\(Int(t / 60))m" }
        } else if s.needs.count > 1 { words = "\(s.needs.count)" }
        let glowing = model.asked != nil && sign != .asleep
        if shown == nil || shown! != (sign, words, glowing) {
            if shown?.2 != glowing { breathe(glowing) }
            shown = (sign, words, glowing)
            item.button?.image = MenuGlyph.image(sign, glowing: glowing)
            item.button?.title = words
        }
        let says = HeaderView.words(s, now: Date(), run: model.importing, asked: model.asked)
        item.button?.toolTip = "Ammi: \(says.0) \(says.1)"
        item.button?.setAccessibilityLabel("Ammi, relic5. \(says.0)")
        popup.update()
        if let until = s.happyUntil, popupEnd == nil {
            popupEnd = Task { [weak self] in
                try? await Task.sleep(for: .seconds(max(0.1, until.timeIntervalSinceNow + 0.1)))
                self?.popupEnd = nil
                self?.popup.update()
            }
        }
        // the hub calls the others; there is nobody to call the hub
        link.set(model.settings.link && !s.isHub && s.status != nil)
    }

    /// The glow comes and goes softly, once a second. Somebody who asked the system for less motion gets the colour alone.
    private func breathe(_ on: Bool) {
        guard let b = item.button else { return }
        b.wantsLayer = true
        b.layer?.removeAnimation(forKey: "breathe")
        guard on, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let a = CABasicAnimation(keyPath: "opacity")
        (a.fromValue, a.toValue, a.duration, a.autoreverses, a.repeatCount) = (1, 0.45, 0.5, true, .infinity)
        a.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        b.layer?.add(a, forKey: "breathe")
    }

    // MARK: the small menu

    private func menu() {
        let m = NSMenu()
        func add(_ title: String, _ action: Selector, key: String = "", on: Bool? = nil, enabled: Bool = true, tip: String? = nil) {
            let i = NSMenuItem(title: title, action: enabled ? action : nil, keyEquivalent: key)
            i.target = self
            if let on { i.state = on ? .on : .off }
            i.toolTip = tip
            m.addItem(i)
        }
        add("Open relic5 in the browser", #selector(openWeb), enabled: model.web != nil)
        add("Import this Mac", #selector(importHere), enabled: !model.busy)
        if model.scene.canCall { add("Sync all machines", #selector(syncAll), enabled: !model.task.isRunning) }
        m.addItem(.separator())
        add("Popup while the hub works", #selector(flipPopup), on: model.settings.popup)
        add("Glow when the hub is asked", #selector(flipGlow), on: model.settings.glow)
        add(hotkeyFree ? "Open with ⌥⌘K from anywhere" : "Open with ⌥⌘K (the system does not allow it)", #selector(flipHotkey), on: model.settings.hotkey && hotkeyFree)
        if model.scene.isHub { add("Sync all when nobody is at this Mac", #selector(flipIdle), on: model.settings.idle, tip: "After 45 seconds without the mouse and the keyboard, and then once an hour.") }
        if !model.scene.isHub { add("The hub may ask this Mac to import", #selector(flipLink), on: model.settings.link, tip: link.state.words(machine: model.scene.machine)) }
        add("Open at login", #selector(flipLogin), on: SMAppService.mainApp.status == .enabled)
        m.addItem(.separator())
        add("Quit Ammi", #selector(NSApplication.terminate(_:)))
        m.items.last?.target = NSApp
        item.menu = m
        item.button?.performClick(nil)
        item.menu = nil
    }

    @objc private func openWeb() { model.visit() }
    /// The panel shows what it does.
    @objc private func importHere() { model.importHere(); panel.open() }
    @objc private func syncAll() { model.syncAll() }
    @objc private func flipPopup() { model.settings.popup.toggle(); popup.update() }
    @objc private func flipGlow() { model.settings.glow.toggle(); model.listen() }
    @objc private func flipHotkey() { model.settings.hotkey.toggle(); hotkeyFree = hotkey.set(model.settings.hotkey) }
    @objc private func flipIdle() { model.settings.idle.toggle() }
    @objc private func flipLink() { model.settings.link.toggle(); changed() }
    @objc private func flipLogin() {
        do { SMAppService.mainApp.status == .enabled ? try SMAppService.mainApp.unregister() : try SMAppService.mainApp.register() } catch {
            let a = NSAlert(error: error)
            a.runModal()
        }
    }
}
