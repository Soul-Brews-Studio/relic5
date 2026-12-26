import Foundation

/// Which hub this Mac reads, its token, and this Mac's name: the same files and rules as every other client
/// (src/relic5/client.py; cli/src/hub.rs). A token never goes to another hub than its own.
public struct HubFiles: Sendable {
    let env: [String: String], home: String

    public init(env: [String: String] = ProcessInfo.processInfo.environment, home: String = NSHomeDirectory()) { (self.env, self.home) = (env, home) }

    private func path(_ setting: String, _ name: String) -> String {
        let p = env[setting] ?? "~/.config/relic5/\(name)"
        return p.hasPrefix("~/") ? home + p.dropFirst(1) : p
    }
    public var tokenFile: String { path("RELIC5_TOKEN_FILE", "token") }
    public var hubURLFile: String { path("RELIC5_HUB_URL_FILE", "hub-url") }

    /// A path of this Mac for the screen: "~/.config/relic5/hub-url"
    func shown(_ path: String) -> String { path.hasPrefix(home + "/") ? "~" + path.dropFirst(home.count) : path }

    private func lines(_ path: String) -> [String] { ((try? String(contentsOfFile: path, encoding: .utf8)) ?? "").components(separatedBy: .newlines) }
    private func firstLine(_ path: String) -> String? {
        let l = lines(path)[0].trimmingCharacters(in: .whitespaces)
        return l.isEmpty ? nil : l
    }
    private func set(_ name: String) -> String? { env[name].flatMap { $0.isEmpty ? nil : $0 } }

    /// The hub-url file's first line: the hub that a bare token belongs to.
    public var defaultURL: String? { firstLine(hubURLFile) }
    /// RELIC5_URL, else the hub-url file. No other hub is built in: an old one that still answers looks like the live one.
    public var url: URL? {
        guard let s = set("RELIC5_URL") ?? defaultURL, let u = URL(string: s), u.host() != nil, ["http", "https"].contains(u.scheme?.lowercased()) else { return nil }
        return u
    }

    /// The name the system itself keeps. ProcessInfo.hostName asks the network for it, and stood still for half a minute here.
    public static var host: String {
        var name = [CChar](repeating: 0, count: 256)
        return gethostname(&name, name.count - 1) == 0 ? String(cString: name) : ""
    }

    /// This Mac's name on the hub: RELIC5_MACHINE, else ~/.config/relic5/machine, else the short host name.
    public func machine(host: String = HubFiles.host) -> String {
        (set("RELIC5_MACHINE") ?? firstLine(path("RELIC5_MACHINE_FILE", "machine")) ?? String(host.split(separator: ".").first ?? "")).lowercased()
    }

    /// scheme://host:port in lower case, the port filled in; nil for what is no address
    public static func origin(_ u: String) -> String? {
        guard let c = URLComponents(string: u.trimmingCharacters(in: .whitespaces)), let scheme = c.scheme?.lowercased(), let host = c.host?.lowercased(), !host.isEmpty else { return nil }
        return "\(scheme)://\(host):\(c.port.flatMap { $0 == 0 ? nil : $0 } ?? (scheme == "https" ? 443 : 80))"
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
