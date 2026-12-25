import Foundation

public enum HubError: Error, Equatable, Sendable {
    case noHub                  // no address is set on this Mac
    case away(String)           // nobody answers there
    case refused(Int)           // 401, 403: it answers, but not to this Mac
    case http(Int, String)      // another answer that is no 200
    case shape                  // an answer, but not relic5's
}

/// Asks the hub, with this Mac's token for that hub. The files are read at every question, so a Mac that was moved to another
/// hub shows that one without a restart of the app.
public struct HubClient: Sendable {
    public let files: HubFiles
    private let session: URLSession

    public init(files: HubFiles = HubFiles(), protocols: [AnyClass]? = nil) {
        self.files = files
        let c = URLSessionConfiguration.ephemeral   // no cookies, nothing kept on disk
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.httpShouldSetCookies = false
        c.waitsForConnectivity = false
        if let protocols { c.protocolClasses = protocols }
        session = URLSession(configuration: c)
    }

    public func get(_ path: String, _ query: [String: String] = [:], timeout: TimeInterval = 12) async throws -> J {
        try await ask(path, query, body: nil, timeout: timeout)
    }

    /// A change: JSON with the header that a page on another site cannot send.
    public func post(_ path: String, _ body: [String: Any], timeout: TimeInterval = 12) async throws -> J {
        try await ask(path, [:], body: try JSONSerialization.data(withJSONObject: body), timeout: timeout)
    }

    private func ask(_ path: String, _ query: [String: String], body: Data?, timeout: TimeInterval) async throws -> J {
        guard let base = files.url, var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { throw HubError.noHub }
        parts.path = path
        parts.queryItems = query.isEmpty ? nil : query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")   // "C++" must not become "C  "
        guard let url = parts.url else { throw HubError.noHub }
        var req = URLRequest(url: url, timeoutInterval: timeout)
        req.setValue("ammi", forHTTPHeaderField: "X-Relic5-Client")
        if let t = files.token(for: base.absoluteString) { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
        if let body {
            req.httpMethod = "POST"
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.setValue("1", forHTTPHeaderField: "X-Relic5-Request")
        }
        let data: Data, response: URLResponse
        do { (data, response) = try await session.data(for: req, delegate: StayHere()) } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw HubError.away(e.localizedDescription)
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        switch code {
        case 200..<300: return try answer(data)
        case 401, 403: throw HubError.refused(code)
        default: throw HubError.http(code, (try? answer(data))?["error"].string ?? "")
        }
    }

    private func answer(_ data: Data) throws -> J {
        guard let j = try? J(data: data), j.exists else { throw HubError.shape }
        return j
    }
}

/// An answer that sends us on to another address is not followed: the token would go along.
private final class StayHere: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? { nil }
}
