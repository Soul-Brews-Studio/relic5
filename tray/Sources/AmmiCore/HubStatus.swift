import Foundation

/// GET /api/status, the parts that Ammi shows. The hub's own judgements (is a machine late, is a check old) are taken as they are.
public struct HubStatus: Equatable, Sendable {
    public struct Machine: Equatable, Sendable, Identifiable {
        public enum State: String, Sendable { case ok, away, late, stale, mismatch, unknown }
        public var name: String, state: State
        public var pushedAt: Date?
        public var newestAt: Date?
        public var occasional = false      // it may stay away as long as it likes
        public var partial = false         // no push of it arrived whole
        public var messages = 0
        public var id: String { name }

        public init(name: String, state: State, pushedAt: Date?, newestAt: Date? = nil, occasional: Bool = false, partial: Bool = false, messages: Int = 0) {
            (self.name, self.state, self.pushedAt, self.newestAt, self.occasional, self.partial, self.messages) = (name, state, pushedAt, newestAt, occasional, partial, messages)
        }
    }
    /// What the hub does by itself after a push: "index", then "embed".
    public struct Lane: Equatable, Sendable {
        public var running: Bool, waiting: Int
        public var nextAt: Date?           // when it goes on, where that is not at once
        public var lastAt: Date?, lastSeconds: Double?, error: String?
        public var held: String?           // why it does not go on though it could: too little memory is free

        public init(running: Bool = false, waiting: Int = 0, nextAt: Date? = nil, lastAt: Date? = nil, lastSeconds: Double? = nil, error: String? = nil, held: String? = nil) {
            (self.running, self.waiting, self.nextAt, self.lastAt, self.lastSeconds, self.error, self.held) = (running, waiting, nextAt, lastAt, lastSeconds, error, held)
        }
    }

    public var version = "", hub = ""
    public var copy = false                // a copy of a hub gets no pushes, no backups and no seals of its own
    public var automatic = false           // it indexes and embeds by itself
    public var machines: [Machine] = []
    public var index = Lane(), embed = Lane(), embedder: String?
    public var indexAge: Double?           // seconds since the search index was made
    public var running: [HubJob] = [], recent: [HubJob] = []
    public var months = 0, sealed = 0
    public var messages = 0, tools = 0, sessions = 0
    public var backupAt: Date?, sealProblems: [String] = []
    public var diskFree: Double?, diskFreePercent: Double?
    public var warnings: [String] = []

    public init() {}

    public init(_ j: J) throws {
        guard j["code"].exists, j["freshness"].exists else { throw HubError.shape }
        version = j["code"]["version"].string ?? ""
        hub = j["hub_machine"].string ?? ""
        copy = j["copy"].exists
        let fresh = j["freshness"]["machines"]
        // "<name>-import" is a folder of something taken in once: nobody waits for its next push
        machines = fresh.keys.filter { !$0.hasSuffix("-import") }.sorted().map { name in
            let f = fresh[name], of = j["machines"][name]
            return Machine(name: name, state: f["state"].string.flatMap(Machine.State.init) ?? .unknown, pushedAt: When.parse(f["pushed_at"].string),
                           newestAt: When.parse(f["newest_ts"].string), occasional: f["occasional"].bool ?? false, partial: f["partial"].bool ?? false,
                           messages: of["text"]["rows"].int ?? 0)
        }
        automatic = j["queue"]["auto"].bool ?? false
        let (i, e) = (j["queue"]["index"], j["queue"]["embed"])
        func lane(_ q: J, _ waiting: Int) -> Lane {
            Lane(running: q["running"].bool ?? false, waiting: waiting, nextAt: When.parse(q["next_at"].string), lastAt: When.parse(q["last"]["at"].string),
                 lastSeconds: q["last"]["seconds"].double, error: q["error"].string, held: q["held"].string)
        }
        index = lane(i, i["months"].array.count + i["also"].array.count)
        embed = lane(e, e["pending"].int ?? 0)
        embedder = e["embedder"].string
        indexAge = j["freshness"]["fts"]["age_s"].double
        running = j["jobs"]["running"].array.compactMap(HubJob.init)
        recent = j["jobs"]["recent"].array.compactMap(HubJob.init)
        months = j["months"]["list"].array.filter { $0["month"].string != "undated" }.count
        sealed = j["months"]["sealed"].int ?? 0
        messages = j["rows"]["text"].int ?? 0
        tools = j["rows"]["tools"].int ?? 0
        sessions = j["rows"]["sessions"].int ?? 0
        backupAt = When.parse(j["backup"]["at"].string)
        sealProblems = j["seals"]["verify"]["problems"].strings
        diskFree = j["store"]["disk"]["free"].double
        diskFreePercent = j["store"]["disk"]["free_pct"].double
        warnings = j["warnings"].strings
    }
}

/// One job of the hub, by the last line that it wrote (GET /api/log, or jobs.running in the status).
public struct HubJob: Equatable, Sendable {
    public var id: String, verb: String, state: String, at: Date, host = "", message = ""
    public var line = ""                   // how it ended, where the job says that
    public var since: Date                 // when it began. An older hub does not say it: then the first time that this app saw is as good
    public var done: Double?, total: Double?, unit: String?

    public init?(_ j: J) {
        guard let id = j["job"].string, let verb = j["verb"].string, let at = When.parse(j["at"].string) else { return nil }
        self.init(id: id, verb: verb, state: j["state"].string ?? "", at: at, since: When.parse(j["since"].string), host: j["host"].string ?? "", message: j["message"].string ?? "",
                  done: j["done"].double, total: j["total"].double, unit: j["unit"].string)
        line = j["line"].string ?? ""
    }

    public init(id: String, verb: String, state: String, at: Date, since: Date? = nil, host: String = "", message: String = "", done: Double? = nil, total: Double? = nil, unit: String? = nil) {
        (self.id, self.verb, self.state, self.at, self.since, self.host, self.message, self.done, self.total, self.unit) = (id, verb, state, at, since ?? at, host, message, done, total, unit)
    }

    /// "machine m5" in a push's or sync's lines names the machine that it is about.
    public var machine: String? { message.hasPrefix("machine ") ? message.split(separator: " ").dropFirst().first.map(String.init) : nil }
    public var isOpen: Bool { state == "start" || state == "progress" }

    /// What happened, without how far it is: the same for as long as no job begins and none ends.
    public static func marks(_ jobs: some Sequence<HubJob>) -> Set<String> { Set(jobs.map { $0.isOpen ? $0.id : "\($0.id) \($0.state)" }) }
}
