import AmmiCore
import Foundation

/// Runs this Mac's own `relic5`, and nothing else that a hub or a file could name. The words of a command are fixed here.
final class Commands: Sendable {
    enum State: Equatable {
        case idle, running(String, since: Date), done(String), note(String), failed(String)
        var isRunning: Bool { if case .running = self { true } else { false } }
        var isFailure: Bool { if case .failed = self { true } else { false } }

        static func ended(_ o: Outcome) -> State {
            switch o {
            case .done(let s): .done(s)
            case .note(let s): .note(s)
            case .failed(let s): .failed(s)
            }
        }
    }

    nonisolated(unsafe) static var places = [NSHomeDirectory() + "/.local/bin", NSHomeDirectory() + "/.cargo/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/Applications/Tailscale.app/Contents/MacOS"]
    static func find(_ name: String) -> URL? {
        places.map { URL(fileURLWithPath: $0).appendingPathComponent(name) }.first { FileManager.default.isExecutableFile(atPath: $0.path) }
    }
    static var environment: [String: String] {
        ProcessInfo.processInfo.environment.merging(["PATH": places.joined(separator: ":"), "NO_COLOR": "1"]) { _, new in new }
    }

    static let missing = "The relic5 command is not on this Mac. Run “just cli” in a relic5 checkout to install it."

    /// The longest that one may take: past that it hangs, on a line that was left open over a night for example.
    static let longest = Duration.seconds(6 * 3600)
    private let now = Running()

    func run(_ arguments: [String], heard: @escaping @Sendable (String) -> Void) async -> Outcome {
        guard let exe = Self.find("relic5") else { return .failed(Self.missing) }
        now.begin(nil)
        let t0 = Date(), said = Lines()
        let limit = Task { [now] in try await Task.sleep(for: Self.longest); now.stop() }
        let code = await launch(exe, arguments, as: now) { line in said.add(line); heard(line) }
        limit.cancel()
        if now.stopped { return .note(arguments.first == "sync" ? "Stopped. A machine that was called goes on by itself." : "Stopped. The next import goes on from there.") }
        return Results.of(arguments, code: code, lines: said.all, seconds: Date().timeIntervalSince(t0))
    }

    func stop() { now.stop() }

    func output(_ name: String, _ arguments: [String]) async -> Data? {
        guard let exe = Self.find(name) else { return nil }
        let all = Lines(most: .max)
        return await launch(exe, arguments) { all.add($0) } == 0 ? Data(all.all.joined(separator: "\n").utf8) : nil
    }

    /// Waits without holding a thread, reads stdout and stderr as they come, so that neither can fill up and stop the program.
    private func launch(_ exe: URL, _ arguments: [String], as running: Running? = nil, line: @escaping @Sendable (String) -> Void) async -> Int32 {
        let p = Process(), pipe = Pipe(), rest = LineCutter(line)
        (p.executableURL, p.arguments, p.environment) = (exe, arguments, Self.environment)
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        p.standardInput = FileHandle.nullDevice
        (p.standardOutput, p.standardError) = (pipe, pipe)
        return await withCheckedContinuation { done in
            let end = End(done)
            pipe.fileHandleForReading.readabilityHandler = { h in
                let d = h.availableData
                if d.isEmpty { h.readabilityHandler = nil; rest.end(); end.said(nil) } else { rest.add(d) }
            }
            p.terminationHandler = { q in
                running?.end()
                end.said(q.terminationStatus)
                // something that it left behind may hold the line open for hours: two seconds are enough for what was still under way
                DispatchQueue.global().asyncAfter(deadline: .now() + 2) { pipe.fileHandleForReading.readabilityHandler = nil; rest.end(); end.said(nil) }
            }
            do { try p.run() } catch {
                line(error.localizedDescription)
                pipe.fileHandleForReading.readabilityHandler = nil
                p.terminationHandler = nil
                return done.resume(returning: 127)
            }
            running?.begin(p)
            try? pipe.fileHandleForWriting.close()
        }
    }
}

/// The command that a person started, so that a person can stop it.
private final class Running: @unchecked Sendable {
    private let lock = NSLock()
    private var process: Process?, asked = false
    var stopped: Bool { lock.withLock { asked } }

    func begin(_ p: Process?) { lock.withLock { (process, asked) = (p?.isRunning == true ? p : nil, false) } }
    func end() { lock.withLock { process = nil } }

    /// An import runs other programs, one after the other. They are in its process group and end with it; one that does not listen has 5 s.
    func stop() {
        lock.withLock {
            guard let p = process else { return }
            asked = true
            Self.signal(p, SIGTERM)
            DispatchQueue.global().asyncAfter(deadline: .now() + 5) { [weak self] in
                self?.lock.withLock { if let p = self?.process { Self.signal(p, SIGKILL) } }
            }
        }
    }
    private static func signal(_ p: Process, _ s: Int32) {
        let id = p.processIdentifier
        _ = getpgid(id) == id ? kill(-id, s) : kill(id, s)      // never the group of this app
    }
}

/// Resumes once: when a program has ended and its output has too.
private final class End: @unchecked Sendable {
    private let lock = NSLock()
    private var done: CheckedContinuation<Int32, Never>?, code: Int32?, silent = false
    init(_ done: CheckedContinuation<Int32, Never>) { self.done = done }
    /// Its exit code; nil: its output is over
    func said(_ exit: Int32?) {
        lock.lock(); defer { lock.unlock() }
        if let exit { code = exit } else { silent = true }
        guard let code, silent, let done else { return }
        self.done = nil
        done.resume(returning: code)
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

/// The lines of an import between two looks at them, in their order and with their time.
final class Inbox: @unchecked Sendable {
    private var lines: [(String, Date)] = []
    private let lock = NSLock()
    func put(_ s: String) { let now = Date(); lock.withLock { lines.append((s, now)) } }
    func all() -> [(String, Date)] { lock.withLock { defer { lines = [] }; return lines } }
}

/// What a program wrote: the first lines, where a step says that it failed, and the last ones. A line that only counts is none: ten a second
/// come, and the one with the reason would fall out.
private final class Lines: @unchecked Sendable {
    private var first: [String] = [], last: [String] = []
    private let lock = NSLock(), most: Int
    init(most: Int = 300) { self.most = most }
    func add(_ s: String) {
        if most < .max, ImportRun.onlyCounts(s) { return }
        lock.lock(); defer { lock.unlock() }
        if first.count < most { first.append(s) } else { last.append(s); if last.count > most { last.removeFirst() } }
    }
    var all: [String] { lock.lock(); defer { lock.unlock() }; return first + last }
}
