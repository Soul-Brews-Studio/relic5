import Foundation

/// The address of the hub's page for a browser. The page wants https (a passkey works nowhere else), and on the hub itself
/// this app talks to 127.0.0.1, so there the name comes from what `tailscale serve` puts in front of the hub.
public enum WebAddress {
    /// `tailscale serve status --json` -> https://<name>:<port> of the entry that leads to this hub. bin/relic5-mirror and
    /// docs/SELF-HOSTING.md put it on the hub's port + 2 (the serve door); the hub's own port is taken too.
    public static func served(_ json: Data, hubPort: Int) -> URL? {
        guard let j = try? J(data: json) else { return nil }
        for port in [hubPort + 2, hubPort] {
            for host in j["Web"].keys.sorted() {
                guard let to = j["Web"][host]["Handlers"]["/"]["Proxy"].string, let u = URL(string: to), ["127.0.0.1", "localhost"].contains(u.host()), u.port == port else { continue }
                return URL(string: "https://" + (host.hasSuffix(":443") ? String(host.dropLast(4)) : host))
            }
        }
        return nil
    }

    /// The hub's address as somebody reads it: by its name. On the hub itself the app asks 127.0.0.1, which no other machine can open.
    public static func shown(_ hub: URL?, web: URL?) -> String { (hub.flatMap { isLoopback($0) ? web : nil } ?? hub)?.absoluteString ?? "" }

    public static func isLoopback(_ u: URL) -> Bool { ["127.0.0.1", "localhost", "::1", "[::1]"].contains(u.host()?.lowercased() ?? "") }

    // MARK: a page, signed in

    /// The path of the search page for these words.
    public static func search(_ q: String) -> String { "/#tab=search&q=" + encode(q) }

    /// A page of the hub. With a code (POST /api/signin, docs/TRAY.md) the browser is signed in on the way: the code stands behind
    /// the #, so no server and no log ever sees it, and it works once.
    public static func page(_ web: URL, _ path: String, code: String? = nil) -> URL? {
        let base = web.absoluteString.trimmingCharacters(in: ["/"])
        guard let code else { return URL(string: base + path) }
        return URL(string: base + "/login#c=" + encode(code) + "&next=" + encode(path))
    }

    /// ammi://open?next=/r/2026-12/ab12, from the button on the hub's sign-in page -> the path. Any page on the web can send this,
    /// so it names a page of this Mac's own hub or nothing. The sign-in page is none, however it is written (/%6cogin, /x/../login): a link
    /// could bring somebody else's token to it. The hub looks in the same way (safe_next in src/relic5/signin.py).
    public static func asked(_ u: URL) -> String? {
        guard u.scheme?.lowercased() == "ammi", u.host()?.lowercased() == "open" else { return nil }
        let next = URLComponents(url: u, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "next" }?.value ?? "/"
        let odd = next.unicodeScalars.contains { $0.value < 33 || $0.value > 126 || $0 == "\\" || $0 == "<" || $0 == ">" || $0 == "\"" }
        guard !odd, next.count <= 2000, let path = next.prefix(while: { $0 != "?" && $0 != "#" }).removingPercentEncoding, path.hasPrefix("/"), !path.hasPrefix("//"),
              !path.hasPrefix("/login"), !path.hasPrefix("/passkey"), !path.split(separator: "/").contains(where: { $0 == "." || $0 == ".." }) else { return "/" }
        return next
    }

    private static func encode(_ s: String) -> String {
        s.addingPercentEncoding(withAllowedCharacters: CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")) ?? ""
    }
}
