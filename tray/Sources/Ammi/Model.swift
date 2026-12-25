import AmmiCore
import AppKit
import Observation

/// Everything the panel and the popup show, as plain values: a picture of it can be made from sample data.
struct Scene: Equatable {
    var mood = Mood.waiting
    var status: HubStatus?
    var work: Work?
    var needs: [Need] = []
    var notes: [String] = []
    var activity: Activity?
    var linked: [LinkedMachine] = []
    var askedAt: Date?            // the last time the hub answered
    var machine = ""              // this Mac's name on the hub
    var address = ""              // the hub's address, for a person who has to find out why it is away
    var problem = ""              // why there is no answer, in the system's words
    var happyUntil: Date?         // something ended well a moment ago
    var ended: String?            // what it was: "Indexed in 1 min 56 s"

    var isHub: Bool { status.map { !$0.hub.isEmpty && $0.hub == machine } ?? false }
    /// Old numbers stay on the screen when the hub is away, but grey.
    var stale: Bool { mood == .down || mood == .signedOut }
}

@MainActor @Observable
final class Model {
    var scene = Scene()
    var finder: Finder
    var task = Commands.State.idle           // what this Mac does because somebody clicked
    var panelOpen = false { didSet { if panelOpen != oldValue { loop() } } }
    var popupOpen = false                    // the popup is on the screen: its picture may move
    var showNotes = false
    var copied: String?                      // the need whose text was copied last
    var web: URL?
    var room: CGFloat = 1000                 // how high the panel may be on the screen where it opens
    let settings: Settings

    @ObservationIgnored let client: HubClient
    @ObservationIgnored let commands = Commands()
    @ObservationIgnored var onChange: () -> Void = {}
    @ObservationIgnored var open: (URL) -> Void = { NSWorkspace.shared.open($0) }
    @ObservationIgnored private var poll: Task<Void, Never>?
    @ObservationIgnored private var failures = 0
    @ObservationIgnored private var activityAt = Date.distantPast
    @ObservationIgnored private var linksAt = Date.distantPast      // a hub without the route is asked again after ten minutes

    init(client: HubClient = HubClient()) { (self.client, settings, finder) = (client, Settings(), Finder()) }

    /// Sample data: no loop, no hub.
    init(sample: Scene, finder: Finder? = nil) {
        (client, settings) = (HubClient(files: HubFiles(env: [:], home: "/nowhere")), Settings())
        self.finder = finder ?? Finder()
        scene = sample
    }

    func start() {
        finder.client = client
        Task { await findWeb() }
        loop()
    }

    /// One loop: every 15 s, every 5 s while somebody looks or something runs. Opening the panel starts it anew, so that the first
    /// thing seen is not 15 s old.
    func loop() {
        poll?.cancel()
        poll = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                guard let self, !Task.isCancelled else { return }
                let wait: Double = failures == 1 ? 3 : panelOpen || scene.work != nil ? 5 : 15
                try? await Task.sleep(for: .seconds(wait), tolerance: .seconds(wait / 5))
            }
        }
    }

    func refresh(now: Date = Date()) async {
        var next = scene
        next.machine = client.files.machine()
        next.address = client.files.url?.absoluteString ?? ""
        do {
            async let status = client.get("/api/status")
            async let log = client.get("/api/log", ["n": "200"])
            let (s, l) = try await (HubStatus(status), log.array.compactMap(HubJob.init))
            failures = 0
            let before = next.work
            next.status = s
            next.askedAt = now
            next.problem = ""
            next.work = Say.work(s, log: l)
            next.needs = Needs.of(s, log: l, now: now)
            next.notes = Needs.notes(s, told: next.needs)
            next.mood = next.work != nil ? .working : next.needs.isEmpty ? .fine : .needsYou
            if let before, next.work == nil, next.needs.map(\.id) == scene.needs.map(\.id) {   // it ended, and nothing new is wrong
                next.happyUntil = now.addingTimeInterval(6)
                next.ended = before.since.map { "Done in \(When.duration(now.timeIntervalSince($0)))" } ?? "Done"
            }
        } catch is CancellationError {
            return
        } catch {
            failures += 1
            guard failures > 1 else { return }      // one lost answer is no news: a Mac that wakes up has no network for a second
            next.work = nil
            next.happyUntil = nil
            switch error as? HubError {
            case .refused: next.mood = .signedOut
            case .noHub: (next.mood, next.problem) = (.signedOut, "No hub is set in \(client.files.hubURLFile).")
            case .away(let why): (next.mood, next.problem) = (.down, why)
            case .http(let code, let why): (next.mood, next.problem) = (.down, "It answered \(code)\(why.isEmpty ? "" : ": \(why)").")
            default: (next.mood, next.problem) = (.down, "Something answers there, but it is not relic5.")
            }
        }
        await extras(&next, now: now)
        guard !Task.isCancelled else { return }
        if next != scene { scene = next }
        onChange()
    }

    /// The chart and the registered machines: nice to have, so a failure of these is no failure.
    private func extras(_ s: inout Scene, now: Date) async {
        guard s.mood != .down, s.mood != .signedOut else { return }
        if now.timeIntervalSince(activityAt) > (panelOpen ? 120 : 900), let j = try? await client.get("/api/activity", Activity.query(now: now)), let a = try? Activity(j, now: now) {
            (s.activity, activityAt) = (a, now)
        }
        if now > linksAt {
            do { s.linked = LinkedMachine.list(try await client.get("/api/links")) } catch HubError.http(404, _) { linksAt = now.addingTimeInterval(600) } catch {}
        }
    }

    // MARK: what a person can do

    /// `relic5 import` on this Mac: scan, extract, push; the hub does the rest by itself.
    func importHere() { run(["import"], "Reading and sending what is new on this Mac") }
    /// Call every machine that registered; with none it is only this one.
    func syncAll() { scene.linked.isEmpty ? importHere() : run(["sync", "--all", "--json"], "Calling the machines") }
    func sync(_ name: String) { name == scene.machine ? importHere() : run(["sync", name, "--json"], "Calling \(name)") }

    private func run(_ arguments: [String], _ doing: String) {
        guard !task.isRunning else { return }
        task = .running(doing, since: Date())
        onChange()
        let heard: @Sendable (String) -> Void = { [weak self] line in Task { @MainActor in self?.heard(line) } }
        Task {
            let end = await commands.run(arguments, heard: heard)
            task = end
            loop()
            try? await Task.sleep(for: .seconds(end.isFailure ? 120 : 12))
            if task == end { task = .idle }
        }
    }

    private func heard(_ line: String) {
        guard case .running(_, let since) = task, let said = SyncLine.words(line) else { return }
        task = .running(said, since: since)
    }

    func copyForAgent(_ n: Need) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(n.ask, forType: .string)
        copied = n.id
        Task { try? await Task.sleep(for: .seconds(2)); if copied == n.id { copied = nil } }
    }

    // MARK: pages in the browser

    /// Opens a page of relic5, signed in as this Mac. The hub gives a code for this Mac's token that works once, for two minutes;
    /// the token itself never leaves for the browser. A hub without that, or one that wants no token, gets the plain address.
    func visit(_ path: String = "/") {
        Task {
            if web == nil { await findWeb() }
            guard let web else { return }
            let code = try? await client.post("/api/signin", [:], timeout: 3)["code"].string
            if let u = WebAddress.page(web, path, code: code) { open(u) }
        }
    }
    func visit(_ hit: SearchHit) { if let p = hit.page { visit(p) } }
    func visitAllHits() { visit(WebAddress.search(finder.query)) }

    /// On the hub itself the address is 127.0.0.1; the page needs its https name.
    private func findWeb() async {
        guard let base = client.files.url else { return }
        web = settings.web ?? web ?? base
        guard settings.web == nil, WebAddress.isLoopback(base), let json = await commands.output("tailscale", ["serve", "status", "--json"]) else { return }
        web = WebAddress.served(json, hubPort: base.port ?? 8795) ?? web
    }
}

/// The search in the panel. Every search is kept in the hub's "Searched lately", so it asks after a real pause, not per key.
@MainActor @Observable
final class Finder {
    var query = "" { didSet { if query != oldValue { changed() } } }
    var hits: [SearchHit] = []
    var picked = 0
    var busy = false
    var asked = ""                 // the words that `hits` belong to
    var trouble: String?
    var focus = 0                  // goes up when the field should have the keyboard
    @ObservationIgnored var client: HubClient?
    @ObservationIgnored private var task: Task<Void, Never>?

    init() {}
    init(query: String, hits: [SearchHit]) { (self.query, self.hits, asked) = (query, hits, query) }

    var words: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
    var active: Bool { !words.isEmpty }

    private func changed() {
        task?.cancel()
        guard client != nil else { return }
        guard active else { (hits, asked, trouble, busy, picked) = ([], "", nil, false, 0); return }
        guard words.count > 1, words != asked else { return }
        ask(after: 0.7)
    }

    /// Return: at once.
    func now() { if active, words != asked { task?.cancel(); ask(after: 0) } }

    private func ask(after pause: Double) {
        let q = words
        task = Task { [weak self] in
            if pause > 0 { try? await Task.sleep(for: .seconds(pause)) }
            guard !Task.isCancelled, let self, let client else { return }
            busy = true
            defer { if self.words == q { self.busy = false } }
            do {
                let a = try SearchAnswer(try await client.get("/api/search", ["q": q, "limit": "6"], timeout: 45))
                guard !Task.isCancelled else { return }
                (hits, asked, trouble, picked) = (a.hits, q, nil, 0)
            } catch is CancellationError {
            } catch { if !Task.isCancelled { (hits, asked, trouble) = ([], q, "The hub gave no answer. Return tries again."); asked = "" } }
        }
    }

    func move(_ by: Int) { if !hits.isEmpty { picked = min(max(picked + by, 0), hits.count - 1) } }
    func clear() { query = "" }
}

/// What a person switched on or off. The rest has one right answer.
@MainActor @Observable
final class Settings {
    private static let store = UserDefaults.standard
    private static func on(_ key: String) -> Bool { store.object(forKey: key) as? Bool ?? true }
    var popup = Settings.on("popup") { didSet { Self.store.set(popup, forKey: "popup") } }
    var hotkey = Settings.on("hotkey") { didSet { Self.store.set(hotkey, forKey: "hotkey") } }
    var link = Settings.on("link") { didSet { Self.store.set(link, forKey: "link") } }
    /// `defaults write studio.soulbrews.ammi web https://…` when the page has another address than the hub's own
    var web: URL? { Self.store.string(forKey: "web").flatMap(URL.init(string:)) }
}
