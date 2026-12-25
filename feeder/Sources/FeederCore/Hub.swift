import Foundation

/// What the panel shows, decoded from the hub's own answers (GET /api/status, GET /api/log): no local guesses.
public struct MachineRow: Equatable {
    public var name: String
    public var newest: String?
    public var behindSeconds: Int?
    public var pushedAt: String?
    public var sync: String?        // the machine's own relic-chain verdict: "2026-10-23 23:28:07 SYNC OK  text|…"
    public var vectorsPending: Int?
    public var pushAgeSeconds: Int? // since its last push
    public var state: String?       // the hub's judgement of it: ok, away, late, stale, mismatch, unknown (none from a hub before relic5 #405)

    /// "OK 23:28" / "MISMATCH 23:40" / "away 13 d" / "check stale" / "no chain log", for the one-line view of the other machines.
    public var syncShort: String {
        let days = "\((pushAgeSeconds ?? 0) / 86_400) d"
        switch state {
        case "away": return "away \(days)"
        case "late": return "no push for \(days)"
        case "stale": return "check stale"
        default: break
        }
        guard let s = sync else { return "no chain log" }
        let verdict = s.contains("MISMATCH") ? "MISMATCH" : "OK"
        let time = s.split(separator: " ").dropFirst().first.map { String($0.prefix(5)) } ?? ""
        return "\(verdict) \(time)"
    }
}

public struct HubStatus: Equatable {
    public var machines: [MachineRow]
    public var warnings: [String]
    public var diskFreePct: Double?

    public static func decode(_ data: Data) throws -> HubStatus {
        guard let o = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw HubError.shape }
        let fresh = ((o["freshness"] as? [String: Any])?["machines"] as? [String: [String: Any]]) ?? [:]
        let models = (((o["watermarks"] as? [String: Any])?["vectors"] as? [String: Any])?["models"] as? [String: [String: [String: Any]]]) ?? [:]
        let pending = models.values.first ?? [:]
        let rows = fresh.keys.sorted().map { m -> MachineRow in
            let f = fresh[m] ?? [:]
            return MachineRow(name: m, newest: f["newest_ts"] as? String, behindSeconds: f["lag_s"] as? Int,
                              pushedAt: f["pushed_at"] as? String, sync: f["sync"] as? String,
                              vectorsPending: pending[m]?["pending"] as? Int, pushAgeSeconds: f["push_age_s"] as? Int, state: f["state"] as? String)
        }
        let disk = ((o["store"] as? [String: Any])?["disk"] as? [String: Any])?["free_pct"] as? Double
        return HubStatus(machines: rows, warnings: (o["warnings"] as? [String]) ?? [], diskFreePct: disk)
    }

    /// This machine's row, and the others as one read-only line: "white OK 23:40 · mba OK 23:35".
    public func row(_ me: String) -> MachineRow? { machines.first { $0.name == me } }
    public func othersLine(_ me: String) -> String {
        machines.filter { $0.name != me && !$0.name.hasSuffix("-import") }.map { "\($0.name) \($0.syncShort)" }.joined(separator: " · ")
    }
}

public struct JobLine: Equatable {
    public var at: String, verb: String, state: String, rc: Int?, host: String?, message: String?

    public static func decode(_ data: Data, host: String? = nil, limit: Int = 5) throws -> [JobLine] {
        guard let a = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { throw HubError.shape }
        let all = a.map { JobLine(at: $0["at"] as? String ?? "", verb: $0["verb"] as? String ?? "", state: $0["state"] as? String ?? "",
                                  rc: $0["rc"] as? Int, host: $0["host"] as? String, message: $0["message"] as? String) }
        let mine = host.map { h in all.filter { ($0.host ?? "").lowercased().hasPrefix(h.lowercased()) || ($0.message ?? "").contains("machine \(h)") } } ?? all
        return Array(mine.prefix(limit))
    }
}

public enum HubError: LocalizedError, Equatable {
    case shape
    case http(Int, String)   // the hub's answer, and what fixes it ("" when nothing here does)

    public var errorDescription: String? {
        switch self {
        case .shape: return "that answer is not relic5's"
        case .http(let code, let fix): return "it answered \(code)" + (fix.isEmpty ? "" : ": \(fix)")
        }
    }
}

/// The hub this Mac reads, and the token that goes with it: the same files and the same rule as every other client
/// (src/relic5/client.py; cli/src/hub.rs). A token never goes to another hub than its own.
public struct HubFiles {
    let env: [String: String], home: URL

    public init(env: [String: String] = ProcessInfo.processInfo.environment, home: URL = FileManager.default.homeDirectoryForCurrentUser) {
        (self.env, self.home) = (env, home)
    }

    private func file(_ setting: String, _ name: String) -> String {
        let p = env[setting] ?? "~/.config/relic5/\(name)"
        return p.hasPrefix("~/") ? home.appendingPathComponent(String(p.dropFirst(2))).path : p
    }
    public var tokenFile: String { file("RELIC5_TOKEN_FILE", "token") }
    public var hubURLFile: String { file("RELIC5_HUB_URL_FILE", "hub-url") }

    private func lines(_ path: String) -> [String] {
        ((try? String(contentsOfFile: path, encoding: .utf8)) ?? "").components(separatedBy: .newlines)
    }

    /// The hub-url file's first line: the hub a bare token belongs to.
    public var defaultURL: String? {
        let l = lines(hubURLFile)[0].trimmingCharacters(in: .whitespaces)
        return l.isEmpty ? nil : l
    }

    /// The hub this Mac reads: RELIC5_URL, else the hub-url file. No other is built in: an old hub that still answers looks
    /// like the live one (#466).
    public var url: URL? { (env["RELIC5_URL"].flatMap { $0.isEmpty ? nil : $0 } ?? defaultURL).flatMap(URL.init(string:)) }
    public var noHub: String { "no hub is set: RELIC5_URL is empty and \(hubURLFile) names none. Write its address there, one line, for example http://hub.example:8795" }

    /// scheme://host:port in lower case, the port filled in; nil for what is no address
    static func origin(_ u: String) -> String? {
        guard let c = URLComponents(string: u), let scheme = c.scheme?.lowercased(), let host = c.host?.lowercased(), !host.isEmpty else { return nil }
        let port = c.port.flatMap { $0 == 0 ? nil : $0 } ?? (scheme == "https" ? 443 : 80)
        return "\(scheme)://\(host):\(port)"
    }

    /// The line `<origin> <token>` that names this hub, else the bare token when it is the default hub, else nil.
    public func token(for url: String) -> String? {
        guard let want = Self.origin(url) else { return nil }
        var bare: String?
        for line in lines(tokenFile) {
            let p = line.split(whereSeparator: \.isWhitespace).map(String.init)
            guard let first = p.first, !first.hasPrefix("#") else { continue }
            if p.count == 1 { bare = bare ?? first } else if Self.origin(first) == want { return p[1] }
        }
        return defaultURL.flatMap(Self.origin) == want ? bare : nil
    }
}

/// An answer that sends us on to another address is not followed: the token would go along.
private final class StayHere: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? { nil }
}

/// GET a hub route with this Mac's token for that hub, if it has one (a hub with closed doors wants it: doors.py).
public func fetch(_ base: URL, _ path: String, timeout: TimeInterval = 20, files: HubFiles = HubFiles()) async throws -> Data {
    var req = URLRequest(url: base.appendingPathComponent(path), timeoutInterval: timeout)
    req.setValue("relic-feeder", forHTTPHeaderField: "X-Relic5-Client")
    if let t = files.token(for: base.absoluteString) { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
    let (data, resp) = try await URLSession.shared.data(for: req, delegate: StayHere())
    let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
    guard code == 200 else {
        throw HubError.http(code, code == 401 ? "put the line `\(HubFiles.origin(base.absoluteString) ?? "") <token>` in \(files.tokenFile)" : "")
    }
    return data
}
