import AmmiCore
import Foundation

/// Runs this Mac's own `relic5`, and nothing else that a hub or a file could name. The words of a command are fixed here.
final class Commands: Sendable {
    enum State: Equatable {
        case idle, running(String, since: Date), done(String), failed(String)
        var isRunning: Bool { if case .running = self { true } else { false } }
        var isFailure: Bool { if case .failed = self { true } else { false } }
    }

    static let places = [NSHomeDirectory() + "/.local/bin", NSHomeDirectory() + "/.cargo/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/Applications/Tailscale.app/Contents/MacOS"]
    static func find(_ name: String) -> URL? {
        places.map { URL(fileURLWithPath: $0).appendingPathComponent(name) }.first { FileManager.default.isExecutableFile(atPath: $0.path) }
    }
    static var environment: [String: String] {
        ProcessInfo.processInfo.environment.merging(["PATH": places.joined(separator: ":"), "NO_COLOR": "1"]) { _, new in new }
    }

    func run(_ arguments: [String], heard: @escaping @Sendable (String) -> Void) async -> State {
        guard let exe = Self.find("relic5") else { return .failed("The relic5 command is not on this Mac.") }
        let t0 = Date(), last = LastLines()
        let code = await launch(exe, arguments) { line in last.add(line); heard(line) }
        let took = When.duration(Date().timeIntervalSince(t0))
        switch code {
        case 0: return .done(arguments.first == "import" ? "Sent in \(took). The hub does the rest." : "All of them sent, in \(took).")
        case 2 where arguments.first == "import": return .failed("This Mac is not set up to send: \(last.text)")
        default: return .failed("It ended with an error (\(code)): \(last.text)")
        }
    }

    func output(_ name: String, _ arguments: [String]) async -> Data? {
        guard let exe = Self.find(name) else { return nil }
        let all = LastLines(keep: .max)
        return await launch(exe, arguments) { all.add($0) } == 0 ? Data(all.text(joined: "\n").utf8) : nil
    }

    /// Waits without holding a thread, reads stdout and stderr as they come, so that neither can fill up and stop the program.
    private func launch(_ exe: URL, _ arguments: [String], line: @escaping @Sendable (String) -> Void) async -> Int32 {
        let p = Process(), pipe = Pipe(), rest = LineCutter(line)
        (p.executableURL, p.arguments, p.environment) = (exe, arguments, Self.environment)
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        p.standardInput = FileHandle.nullDevice
        (p.standardOutput, p.standardError) = (pipe, pipe)
        return await withCheckedContinuation { done in
            let group = DispatchGroup()
            group.enter()
            pipe.fileHandleForReading.readabilityHandler = { h in
                let d = h.availableData
                if d.isEmpty { h.readabilityHandler = nil; rest.end(); group.leave() } else { rest.add(d) }
            }
            group.enter()
            p.terminationHandler = { _ in group.leave() }
            do { try p.run() } catch {
                line(error.localizedDescription)
                pipe.fileHandleForReading.readabilityHandler = nil
                p.terminationHandler = nil
                return done.resume(returning: 127)
            }
            try? pipe.fileHandleForWriting.close()
            group.notify(queue: .global()) { done.resume(returning: p.terminationStatus) }
        }
    }
}

/// Cuts a stream of bytes into lines.
private final class LineCutter: @unchecked Sendable {
    private var held = Data()
    private let lock = NSLock(), line: @Sendable (String) -> Void
    init(_ line: @escaping @Sendable (String) -> Void) { self.line = line }
    func add(_ d: Data) {
        lock.lock(); defer { lock.unlock() }
        held += d
        while let i = held.firstIndex(where: { $0 == 10 || $0 == 13 }) {
            say(held[held.startIndex..<i])
            held = Data(held[held.index(after: i)...])
        }
    }
    func end() { lock.lock(); defer { lock.unlock() }; say(held); held = Data() }
    private func say(_ d: Data) { let s = String(decoding: d, as: UTF8.self); if !s.isEmpty { line(s) } }
}

/// The last lines a program wrote: the reason when it failed.
private final class LastLines: @unchecked Sendable {
    private var lines: [String] = [], keep: Int
    private let lock = NSLock()
    init(keep: Int = 1) { self.keep = keep }
    func add(_ s: String) { lock.lock(); lines.append(s); if lines.count > keep { lines.removeFirst() }; lock.unlock() }
    func text(joined by: String) -> String { lock.lock(); defer { lock.unlock() }; return lines.joined(separator: by) }
    var text: String {   // without the drawn frame of an import
        let t = text(joined: " ").trimmingCharacters(in: CharacterSet(charactersIn: " │╭╮╰╯─▓▒░"))
        return t.count > 180 ? t.prefix(179) + "…" : t
    }
}
