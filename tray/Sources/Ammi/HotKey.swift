import Carbon

/// ⌥⌘K from anywhere. Carbon's call is the one that needs no permission: it hears this one key and no other.
@MainActor
final class HotKey {
    private var key: EventHotKeyRef?, handler: EventHandlerRef?
    private let action: @MainActor () -> Void
    init(_ action: @escaping @MainActor () -> Void) { self.action = action }

    /// false when the system does not give it. That another app has it too says nobody: then both hear it
    @discardableResult
    func set(_ on: Bool) -> Bool {
        if !on { if let key { UnregisterEventHotKey(key) }; key = nil; return true }
        guard key == nil else { return true }
        if handler == nil {
            var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            InstallEventHandler(GetApplicationEventTarget(), { _, _, me in
                guard let me else { return noErr }
                let it = Unmanaged<HotKey>.fromOpaque(me).takeUnretainedValue()
                Task { @MainActor in it.action() }
                return noErr
            }, 1, &spec, Unmanaged.passUnretained(self).toOpaque(), &handler)
        }
        return RegisterEventHotKey(UInt32(kVK_ANSI_K), UInt32(optionKey | cmdKey), EventHotKeyID(signature: OSType(0x616d6d69), id: 1), GetApplicationEventTarget(), 0, &key) == noErr
    }
}
