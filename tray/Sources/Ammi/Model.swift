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
    var busySince: Date?          // when all of this began: a push, its index and the embedding are one piece of work for a person
    var askedAt: Date?            // the last time the hub answered
    var machine = ""              // this Mac's name on the hub
    var address = ""              // the hub's address, for a person who has to find out why it is away
    var problem = ""              // why there is no answer, in the system's words
    var happyUntil: Date?         // something ended well a moment ago
    var ended: String?            // what it was: "Done in 1 min 56 s"

    var isHub: Bool { status.map { !$0.hub.isEmpty && $0.hub == machine } ?? false }
    /// This Mac, as the hub knows it.
    var here: HubStatus.Machine? { status?.machines.first { $0.name == machine } }
    /// The hub takes a call for another machine from its own Mac only (docs/SYNC.md).
    var canCall: Bool { isHub && !linked.isEmpty }
    /// What is counted below the rest. What needs somebody stands above and is no second time in it: together it is the number on the hub's page.
    var warnings: String { Num.count(notes.count, needs.isEmpty ? "warning" : "more warning") }
    /// Old numbers stay on the screen when the hub is away, but grey.
    var stale: Bool { mood == .down || mood == .signedOut }
}

@MainActor @Observable
final class Model {
    var scene = Scene()
    var finder: Finder
    var task = Commands.State.idle           // what this Mac does because somebody clicked
    var importing: ImportRun?                // the import among it, as of a moment ago; how it ended stays until somebody closes it
    var showRun = false                      // its steps and its words after the end: by a click, or because it failed
    var panelOpen = false { didSet { if panelOpen != oldValue { showNotes = false; if panelOpen, let live { importing = live }; loop() } } }
    var asked: Asked? { didSet { if asked != oldValue { onChange() } } }   // somebody asked the hub something a moment ago
    var popupOpen = false                    // the popup is on the screen: its picture may move
    var showNotes = false                    // the list below, by a click, for as long as this panel is open
    var copied: String?                      // the need whose text was copied last, or "import"
    var web: URL?
    var room: CGFloat = 1000                 // how high the panel may be on the screen where it opens
    let settings: Settings

    @ObservationIgnored let client: HubClient
    @ObservationIgnored let commands = Commands()
    @ObservationIgnored var onChange: () -> Void = {}
    @ObservationIgnored var open: (URL) -> Void = { NSWorkspace.shared.open($0) }
    @ObservationIgnored var patience = Duration.seconds(8)          // so long the hub may be silent before that is news
    @ObservationIgnored private var poll: Task<Void, Never>?
    @ObservationIgnored private var listening: Task<Void, Never>?
    @ObservationIgnored private var watching: Task<Void, Never>?
    @ObservationIgnored private var tried: Date?                    // the last import from here, however it ended
    @ObservationIgnored var idle: () -> TimeInterval = Idle.seconds
    @ObservationIgnored var glow = Duration.seconds(2)              // so long one question is seen
    @ObservationIgnored private var failures = 0
    @ObservationIgnored private var failingSince: ContinuousClock.Instant?
    @ObservationIgnored private var log: [HubJob] = []              // the hub's last 200 jobs
    @ObservationIgnored private var statusAt: ContinuousClock.Instant?
    @ObservationIgnored private var seen = Set<String>()            // what the job log told when the status was asked last
    @ObservationIgnored private(set) var owed = 0                        // how often the hub still gets asked for a status that knows the last job
    @ObservationIgnored private var gapSince: Date?
    @ObservationIgnored private var activityAt = Date.distantPast
    @ObservationIgnored private var recount = false                 // the count shown may be an old one, and the hub is making a new one
    @ObservationIgnored private var linksAt = Date.distantPast      // a hub without the route is asked again after ten minutes
    @ObservationIgnored private var webOf: URL?                     // the hub that `web` was found for
    @ObservationIgnored private var live: ImportRun?                // the import that runs, up to its last line
    @ObservationIgnored private var clicked = false                 // a person started it, not the app by itself
    @ObservationIgnored private var told: String?                   // what the menu bar says of it
    @ObservationIgnored var lastTimes: [String: Double] = [:]       // how long each step of the last import took

    init(client: HubClient = HubClient()) {
        (self.client, settings, finder) = (client, Settings(), Finder())
        lastTimes = settings.importTimes
    }

    /// Sample data: no loop, no hub.
    init(sample: Scene, finder: Finder? = nil) {
        (client, settings) = (HubClient(files: HubFiles(env: [:], home: "/nowhere")), Settings())
        self.finder = finder ?? Finder()
        scene = sample
    }

    func start() {
        finder.client = client
        loop()
        listen()
        watching = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(15), tolerance: .seconds(5))
                self?.collectIfNobodyIsHere()
            }
        }
    }

    /// Nobody has touched the hub's Mac for 45 seconds (#546, #548): it calls every machine, itself too, and the hub indexes what comes.
    /// Only there: the index is made there, and a Mac that is not the hub starts nothing by itself. Only when somebody turned it on.
    func collectIfNobodyIsHere(now: Date = Date()) {
        guard settings.idle, scene.isHub, !busy, !scene.stale, !ProcessInfo.processInfo.isLowPowerModeEnabled,
              Idle.due(idle: idle(), last: [tried, scene.here?.pushedAt].compactMap { $0 }.max(), now: now) else { return }
        tried = now
        if scene.canCall { syncAll() } else { importHere(quietly: true) }
    }

    /// One request that the hub holds until somebody asks it something (#543). Questions are over in a moment: each is shown for two
    /// seconds, and the next one is waited for from there on. A hub that does not know the route is asked again after ten minutes.
    func listen() {
        listening?.cancel()
        asked = nil
        guard settings.glow else { return }
        listening = Task { [weak self] in
            var n: Int?
            while !Task.isCancelled {
                guard let self else { return }
                var pause = Duration.zero
                do {
                    let a = Asked(try await client.get("/api/pulse", n.map { ["after": "\($0)", "wait": asked == nil ? "25" : "0"] } ?? [:], timeout: 40))
                    guard !Task.isCancelled else { return }
                    let new = a.running > 0 || n != nil && n != a.n
                    asked = new ? a : nil
                    if new { pause = glow } else if n == a.n { pause = .milliseconds(200) }     // a hub that does not wait is not asked without end
                    n = a.n
                } catch {
                    guard !Task.isCancelled else { return }
                    (asked, n) = (nil, nil)
                    if case HubError.http(404, _) = error { pause = .seconds(600) } else { pause = .seconds(15) }
                }
                try? await Task.sleep(for: pause)
            }
        }
    }

    /// One loop: every 15 s, every 5 s while somebody looks or something runs. Opening the panel starts it anew, so that the first
    /// thing seen is not 15 s old.
    func loop() {
        Task { await findWeb() }   // here, for tailscale may start after this app
        poll?.cancel()
        poll = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                guard let self, !Task.isCancelled else { return }
                let wait: Double = owed > 0 ? 2 : recount ? 1 : failures > 0 && !scene.stale ? 3 : panelOpen || scene.work != nil ? 5 : 15
                try? await Task.sleep(for: .seconds(wait), tolerance: .seconds(wait / 5))
            }
        }
    }

    func refresh(now: Date = Date()) async {
        var next = scene
        next.machine = client.files.machine()
        do {
            let s = try await ask()
            (failures, failingSince) = (0, nil)
            digest(s, into: &next, now: now)
        } catch is CancellationError {
            return
        } catch {
            let first = failingSince ?? .now, e = error as? HubError
            (failures, failingSince, statusAt) = (failures + 1, first, nil)
            // one lost answer is no news, and a Mac that wakes up has no network for some seconds; a "no" is one, however soon
            var no = e == .noHub
            if case .refused = e { no = true }
            guard failures > 1, no || first.duration(to: .now) >= patience else { return }
            (next.work, next.busySince, next.happyUntil) = (nil, nil, nil)
            switch e {
            case .refused: next.mood = .signedOut
            case .noHub: (next.mood, next.problem) = (.signedOut, Say.noHub(client.files))
            case .away(let why): (next.mood, next.problem) = (.down, why)
            case .http(let code, let why): (next.mood, next.problem) = (.down, "It answered \(code)\(why.isEmpty ? "" : ": \(why)").")
            default: (next.mood, next.problem) = (.down, "Something answers there, but it is not relic5.")
            }
        }
        guard !Task.isCancelled else { return }
        show(next)
        await extras(now: now)
    }

    private func show(_ new: Scene) {
        var next = new
        next.address = WebAddress.shown(client.files.url, web: settings.web ?? (webOf == client.files.url ? web : nil))   // the name may come after the hub's answer
        if next != scene { scene = next }
        if next.notes.isEmpty { showNotes = false }
        onChange()
    }

    /// The status is a large question: the hub reads its whole store for it. So the end of the job log is asked first, and the status only
    /// when a job began or ended since, and every two minutes (every 15 s while somebody looks or something runs).
    private func ask() async throws -> HubStatus {
        let old = statusAt.map { $0.duration(to: .now) > .seconds(panelOpen || scene.work != nil ? 15 : 120) } ?? true
        if !old, owed == 0, var s = scene.status {
            let jobs = try await client.get("/api/log", ["n": "20"]).array.compactMap(HubJob.init)
            if HubJob.marks(jobs) == seen {      // at most further on than before
                let new = remembered(jobs)
                log = log.map { l in new.first { $0.id == l.id } ?? l }
                s.running = s.running.map { r in new.first { $0.id == r.id } ?? r }
                return s
            }
        }
        async let status = client.get("/api/status")
        async let all = client.get("/api/log", ["n": "200"])
        var s = try await HubStatus(status)
        let jobs = try await all.array.compactMap(HubJob.init)
        log = remembered(jobs)
        s.running = remembered(s.running)
        (seen, statusAt) = (HubJob.marks(jobs.prefix(20)), .now)
        // the hub answers with the status that it has ready, and makes a new one behind it: one from before the last job is asked for again
        let knows = HubJob.marks(jobs.prefix(5)).isSubset(of: HubJob.marks(s.recent))
        owed = knows ? 0 : owed == 0 ? 4 : owed - 1
        return s
    }

    /// A hub from before #472 gives only the last line of a job, without when it began. The first time that it was seen here is as good.
    private func remembered(_ jobs: [HubJob]) -> [HubJob] {
        jobs.map { j in
            var j = j
            for k in log + (scene.status?.running ?? []) where k.id == j.id { j.since = min(j.since, k.since) }
            return j
        }
    }

    private func digest(_ s: HubStatus, into next: inout Scene, now: Date) {
        (next.status, next.askedAt, next.problem) = (s, now, "")
        next.needs = Needs.of(s, log: log, now: now)
        next.notes = Needs.notes(s, told: next.needs)
        next.work = Say.work(s, log: log)
        // nothing runs for a few seconds between a push and its index, and between that and the embedding: it goes on
        if next.work == nil, scene.work != nil, Say.goesOn(s, now: now), now.timeIntervalSince(gapSince ?? now) < 45 {
            (next.work, gapSince) = (scene.work, gapSince ?? now)
        } else {
            gapSince = nil
        }
        next.mood = next.work != nil ? .working : next.needs.isEmpty ? .fine : .needsYou
        if let w = next.work {
            next.busySince = min(scene.busySince ?? now, w.since ?? now)
            (next.happyUntil, next.ended) = (nil, nil)
        } else if let began = scene.busySince {
            next.busySince = nil
            // all of it is done, nothing new is wrong, and what was sent last came whole: a push that broke off leaves no work behind either
            if Say.waits(s, now: now) == nil, next.needs.map(\.id) == scene.needs.map(\.id), Say.lastPushArrived(log) {
                (next.happyUntil, next.ended) = (now.addingTimeInterval(6), "Done in \(When.duration(now.timeIntervalSince(began)))")
                activityAt = .distantPast                          // what came in counts too
            }
        }
    }

    /// The registered machines and the chart: nice to have, so a failure of these is no failure, and the news does not wait for them.
    private func extras(now: Date) async {
        guard !scene.stale else { return }
        if now > linksAt {
            do {
                let l = LinkedMachine.list(try await client.get("/api/links"))
                if l != scene.linked, !Task.isCancelled { scene.linked = l; onChange() }
            } catch HubError.http(404, _) { linksAt = now.addingTimeInterval(600) } catch {}
        }
        // the hub answers with the count that it has ready, however old, and makes a new one behind it: the second answer is the one from now
        let age = now.timeIntervalSince(activityAt), second = recount && age < 30   // a Mac that slept in between asks twice again
        guard recount || age > (panelOpen ? 120 : 900) else { return }
        let a = (try? await client.get("/api/activity", Activity.query(now: now))).flatMap { try? Activity($0, now: now) }
        guard !Task.isCancelled else { return }   // the next loop asks for it
        recount = a != nil && !second
        if let a { (scene.activity, activityAt) = (a, now) }
    }

    // MARK: what a person can do

    /// `relic5 import` on this Mac: scan, extract, push; the hub does the rest by itself. It takes minutes, so the panel shows its steps
    /// and its words, some times a second and only while somebody looks.
    func importHere(quietly: Bool = false) {
        guard !busy else { return }
        tried = Date()
        let start = Date(), inbox = Inbox()
        (live, showRun, clicked) = (ImportRun(since: start), !quietly, !quietly)
        importing = live
        task = .running("Importing this Mac", since: start)
        onChange()
        Task {
            let listen = Task { while !Task.isCancelled { take(inbox.all()); try? await Task.sleep(for: .milliseconds(250)) } }
            let end = await commands.run(["import"]) { inbox.put($0) }
            listen.cancel()
            take(inbox.all())
            live?.finish(end, at: Date())
            (importing, live) = (live, nil)
            if case .done = end, let run = importing { (lastTimes, settings.importTimes) = (run.times, run.times) }
            if case .failed = end { showRun = true } else { showRun = false }
            (task, told) = (.idle, nil)
            onChange()
            loop()
        }
    }
    private func take(_ lines: [(String, Date)]) {
        guard live != nil else { return }
        for (line, at) in lines { live?.hear(line, at: at) }
        if panelOpen, !lines.isEmpty { importing = live }
        if importWords != told { told = importWords; onChange() }
    }
    /// How far the import is, for the menu bar: "45%"; the first time, when nobody knows, "2m" as for the hub's own work.
    var importWords: String? {
        guard let live else { return nil }
        if let share = live.share(now: Date(), last: lastTimes) { return "\(Int(share * 100))%" }
        let t = Date().timeIntervalSince(live.since)
        return t < 60 ? nil : "\(Int(t / 60))m"
    }
    func closeImport() { if importing?.isRunning == false { (importing, showRun) = (nil, false); onChange() } }
    func copyRun() { if let r = importing { copy(r.output, as: "import") } }

    /// Something of this Mac runs already: what somebody clicked, or an import that the hub asked for. Two at once are in each other's way.
    var busy: Bool { task.isRunning || scene.linked.first { $0.name == scene.machine }?.call?.isOpen == true }
    /// The last import from here did not go through, and none since.
    var isOut: Bool { importing?.isOut(pushedAt: scene.here?.pushedAt) == true }

    /// Call every machine that registered; where nobody can be called it is only this one.
    func syncAll() { scene.canCall ? run(["sync", "--all", "--json"], "Calling the machines") : importHere() }
    func sync(_ name: String) { name == scene.machine ? importHere() : run(["sync", name, "--json"], "Calling \(name)") }

    private func run(_ arguments: [String], _ doing: String) {
        guard !task.isRunning else { return }
        task = .running(doing, since: Date())
        onChange()
        let heard: @Sendable (String) -> Void = { [weak self] line in Task { @MainActor in self?.heard(line) } }
        Task {
            let end = Commands.State.ended(await commands.run(arguments, heard: heard))
            task = end
            loop()
            try? await Task.sleep(for: .seconds(end.isFailure ? 120 : 12))
            if task == end { task = .idle }
        }
    }
    /// Ends it, and the programs that it started.
    func stopTask() { commands.stop() }
    /// An import runs that a person started here: the only thing that quitting asks about.
    var importsForAPerson: Bool { live != nil && clicked }
    /// Until the import has ended. One that does not listen is killed after five seconds, so this is over soon after.
    func stopAndWait() async {
        clicked = false             // the person has answered
        stopTask()
        for _ in 0..<80 where live != nil { try? await Task.sleep(for: .milliseconds(100)) }
    }

    private func heard(_ line: String) {
        guard case .running(_, let since) = task, let said = SyncLine.words(line) else { return }
        task = .running(said, since: since)
    }

    func copyForAgent(_ n: Need) { copy(n.ask, as: n.id) }
    private func copy(_ text: String, as id: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        copied = id
        Task { try? await Task.sleep(for: .seconds(2)); if copied == id { copied = nil } }
    }

    // MARK: pages in the browser

    /// Opens a page of relic5, signed in as this Mac. The hub gives a code for this Mac's token that works once, for two minutes;
    /// the token itself never leaves for the browser. A hub without that, or one that wants no token, gets the plain address.
    func visit(_ path: String = "/") {
        Task {
            await findWeb()
            guard let web else { return }
            let code = try? await client.post("/api/signin", [:], timeout: 3)["code"].string
            if let u = WebAddress.page(web, path, code: code) { open(u) }
        }
    }
    func visit(_ hit: SearchHit) { if let p = hit.page { visit(p) } }
    func visitAllHits() { visit(WebAddress.search(finder.query)) }

    /// On the hub itself the address is 127.0.0.1; the page needs its https name. Looked for again when the hub is another one, and as long
    /// as there is no better one: tailscale may start after this app.
    private func findWeb() async {
        guard let base = client.files.url else { return }
        if let own = settings.web { (web, webOf) = (own, nil); return }
        if webOf == base, let web, !WebAddress.isLoopback(web) { return }
        (web, webOf) = (webOf == base ? web : base, base)
        guard WebAddress.isLoopback(base), let json = await commands.output("tailscale", ["serve", "status", "--json"]) else { return }
        web = WebAddress.served(json, hubPort: base.port ?? 8795) ?? base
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
    @ObservationIgnored private var asking = ""        // the words that the hub looks for now
    @ObservationIgnored private var turn = 0           // which question that is: what an older one brings is not looked at

    init() {}
    init(query: String, hits: [SearchHit]) { (self.query, self.hits, asked) = (query, hits, query) }

    var words: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
    var active: Bool { !words.isEmpty }

    private func changed() {
        if active, words == asking { return }     // a space more or less
        task?.cancel()
        (busy, asking, turn) = (false, "", turn + 1)
        guard client != nil else { return }
        guard active else { (hits, asked, trouble, picked) = ([], "", nil, 0); return }
        guard words.count > 1, words != asked else { return }
        ask(after: 0.7)
    }

    /// Return: at once, and only once.
    func now() { if active, words != asked, words != asking { task?.cancel(); ask(after: 0) } }

    private func ask(after pause: Double) {
        let q = words
        turn += 1
        let mine = turn
        task = Task { [weak self] in
            if pause > 0 { try? await Task.sleep(for: .seconds(pause)) }
            guard !Task.isCancelled, let self, let client, turn == mine else { return }
            (busy, asking) = (true, q)
            defer { if turn == mine { (busy, asking) = (false, "") } }
            do {
                let a = try SearchAnswer(try await client.get("/api/search", ["q": q, "limit": "\(SearchAnswer.asked)"], timeout: 45))
                guard !Task.isCancelled else { return }
                (hits, asked, trouble, picked) = (a.rows, q, nil, 0)
            } catch is CancellationError {
            } catch { if !Task.isCancelled { (hits, asked, trouble) = ([], "", Say.noAnswer(error, client.files)) } }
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
    var glow = Settings.on("glow") { didSet { Self.store.set(glow, forKey: "glow") } }
    /// Off until somebody turns it on: it sends sessions without a click.
    var idle = Settings.store.bool(forKey: "idle") { didSet { Self.store.set(idle, forKey: "idle") } }
    var link = Settings.on("link") { didSet { Self.store.set(link, forKey: "link") } }
    /// How long the steps of the last import took, and nothing else of it.
    var importTimes: [String: Double] {
        get { Self.store.dictionary(forKey: "import") as? [String: Double] ?? [:] }
        set { Self.store.set(newValue, forKey: "import") }
    }
    /// `defaults write studio.soulbrews.ammi web https://…` when the page has another address than the hub's own
    var web: URL? { Self.store.string(forKey: "web").flatMap(URL.init(string:)) }
}
