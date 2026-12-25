import AppKit

let arguments = CommandLine.arguments
if let i = arguments.firstIndex(of: "--snapshot"), arguments.count > i + 1 {
    MainActor.assumeIsolated {
        _ = NSApplication.shared
        Snapshot.run(arguments[i + 1])
    }
    exit(0)
}
if let i = arguments.firstIndex(of: "--icon"), arguments.count > i + 1 {
    MainActor.assumeIsolated { AppIcon.write(arguments[i + 1]) }
    exit(0)
}

// one at a time: a second one would put a second sign in the menu bar
let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Ammi")
try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
let lock = open(folder.appendingPathComponent("lock").path, O_CREAT | O_RDWR | O_CLOEXEC, 0o600)
if lock >= 0, flock(lock, LOCK_EX | LOCK_NB) != 0 {
    FileHandle.standardError.write(Data("Ammi runs already.\n".utf8))
    exit(0)
}

let app = NSApplication.shared
let delegate = MainActor.assumeIsolated { App() }
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
