import AmmiCore
import Foundation
import Observation

/// Keeps `relic5 link` running beside the app, so that the hub can ask this Mac to import (docs/SYNC.md). The command holds the
/// line to the hub; the app only starts it and ends it. Its stdin is held open: when the app is gone, so is the link.
@MainActor @Observable
final class Link {
    enum State: Equatable {
        case off, starting, online, offline, refused, another, missing, unknown

        func words(machine: String) -> String {
            switch self {
            case .online: "The hub can reach this Mac."
            case .offline: "The hub does not answer; it goes on by itself."
            case .refused: "The hub does not take this Mac's token for \(machine)."
            case .another: "Another relic5 link of this Mac holds the line to the hub. One is enough."
            case .missing: Commands.missing
            case .unknown: "This relic5, or the hub's, is too old for it."
            case .off, .starting: "Off."
            }
        }
    }
    private(set) var state = State.off
    @ObservationIgnored private var process: Process?
    @ObservationIgnored private var stdin: Pipe?
    @ObservationIgnored private var again: Task<Void, Never>?

    /// Called after every answer of the hub, so it starts nothing while one runs or while the next try has its time.
    func set(_ on: Bool) {
        if on, process == nil, again == nil { start() } else if !on, state != .off { stop() }
    }

    private func start() {
        guard let exe = Commands.find("relic5") else { state = .missing; later(3600); return }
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
            let id = q.processIdentifier, code = q.terminationStatus
            Task { @MainActor in self?.ended(id, code, after: Date().timeIntervalSince(t0)) }
        }
        state = .starting
        do { try p.run(); (process, stdin) = (p, hold) } catch { state = .unknown; later(3600) }
    }

    private func heard(_ what: String) {
        guard process != nil else { return }
        switch what {
        case "online", "call", "step", "done", "failed": state = .online
        case "offline": state = .offline
        case "refused": state = .refused
        case "old-hub": state = .unknown
        default: break
        }
    }

    private func ended(_ id: Int32, _ code: Int32, after: Double) {
        guard process?.processIdentifier == id else { return }      // one that was stopped before ends late: there may be a new one
        (process, stdin) = (nil, nil)
        // it is not meant to end. 2: this relic5 is older than the command; 75: another link of this Mac runs already
        state = code == 75 ? .another : .unknown
        later(after > 60 ? 10 : 3600)       // in an hour, in case that relic5 was updated
    }

    private func later(_ seconds: Double) {
        again = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, let self else { return }
            again = nil
            start()
        }
    }

    func stop() {
        state = .off
        again?.cancel()
        again = nil
        try? stdin?.fileHandleForWriting.close()
        process?.terminate()
        (process, stdin) = (nil, nil)
    }
}
