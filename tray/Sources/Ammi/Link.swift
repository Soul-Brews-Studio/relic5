import AmmiCore
import Foundation
import Observation

/// Keeps `relic5 link` running beside the app, so that the hub can ask this Mac to import (docs/SYNC.md). The command holds the
/// line to the hub; the app only starts it and ends it. Its stdin is held open: when the app is gone, so is the link.
@MainActor @Observable
final class Link {
    enum State: Equatable { case off, starting, online, offline, refused, unknown }
    private(set) var state = State.off
    @ObservationIgnored private var process: Process?
    @ObservationIgnored private var stdin: Pipe?
    @ObservationIgnored private var again: Task<Void, Never>?

    func set(_ on: Bool) {
        if on, process == nil { start() } else if !on { stop() }
    }

    private func start() {
        again?.cancel()
        guard let exe = Commands.find("relic5") else { state = .unknown; return }
        let p = Process(), out = Pipe(), hold = Pipe(), t0 = Date()
        (p.executableURL, p.arguments, p.environment) = (exe, ["link", "--json", "--stdin-alive"], Commands.environment)
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        (p.standardInput, p.standardOutput, p.standardError) = (hold, out, FileHandle.nullDevice)
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty else { h.readabilityHandler = nil; return }
            for l in d.split(separator: 10) {
                guard let e = try? J(data: Data(l)), let what = e["event"].string else { continue }
                Task { @MainActor in self?.heard(what) }
            }
        }
        p.terminationHandler = { [weak self] q in
            let code = q.terminationStatus
            Task { @MainActor in self?.ended(code, after: Date().timeIntervalSince(t0)) }
        }
        state = .starting
        do { try p.run(); (process, stdin) = (p, hold) } catch { state = .unknown }
    }

    private func heard(_ what: String) {
        switch what {
        case "online", "call", "step", "done", "failed": state = .online
        case "offline": state = .offline
        case "refused": state = .refused
        case "old-hub": state = .unknown
        default: break
        }
    }

    private func ended(_ code: Int32, after: Double) {
        (process, stdin) = (nil, nil)
        guard state != .off else { return }
        // 2: this relic5 is older than the command; 75: another link of this Mac runs already. Asked again an hour later, in case it was updated
        state = .unknown
        again = Task { [weak self] in
            try? await Task.sleep(for: .seconds(after > 60 ? 10 : 3600))
            if !Task.isCancelled { self?.start() }
        }
    }

    func stop() {
        state = .off
        again?.cancel()
        try? stdin?.fileHandleForWriting.close()
        process?.terminate()
        (process, stdin) = (nil, nil)
    }
}
