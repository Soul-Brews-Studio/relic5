import Foundation

/// Something that waits for a person. Everything else that the hub could mention is a note, without a number and without a
/// sign in the menu bar: "machines run different versions" is true for weeks and nobody has to do a thing about it.
public struct Need: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String      // what is wrong, as a sentence
    public var detail: String     // what it means, and since when
    public var ask: String        // for an agent: what to look at and the command that helps
}

public enum Needs {
    static let hour = 3600.0
    /// The Home page turns its backup card amber after 36 hours. Backups are made by hand, and a sign that is there every
    /// second day would soon be looked past, so the menu bar waits for three days.
    static let backupAfter = 72 * hour

    /// What a person has to look at, the worst first. The rules are those of the hub's Home page (web/src/views/GlancePage.tsx,
    /// checks): the hub decides whether a machine is late, a failure that ran fine again is over, few free GB is few.
    public static func of(_ s: HubStatus, log: [HubJob], now: Date = Date()) -> [Need] {
        var out: [Need] = []
        if let free = s.diskFree, let pct = s.diskFreePercent, free < 100e9, pct < 20 {
            out.append(Need(id: "disk", title: "The hub's disk is almost full", detail: "\(Int(free / 1e9)) GB free (\(Int(pct))%).",
                            ask: "The disk of the relic5 hub \(s.hub) has only \(Int(free / 1e9)) GB free. Look at what grows (relic5 gc shows what can go) and tell me before you delete anything."))
        }
        if !s.sealProblems.isEmpty {
            out.append(Need(id: "seals", title: "A closed month changed on the hub", detail: s.sealProblems[0],
                            ask: "relic5 on \(s.hub) says that sealed months changed: \(s.sealProblems.prefix(3).joined(separator: "; ")). Check with: relic5 seals --verify"))
        }
        for f in unrecovered(log, now: now) {
            let what = f.message.isEmpty ? "" : " " + clip(f.message, 140)
            out.append(Need(id: "job-\(f.verb)-\(subject(f))", title: "\(Say.noun(f)) failed at \(When.clock(f.at, now: now))", detail: "It has not run well since.\(what)",
                            ask: "On the relic5 hub \(s.hub), \(f.verb) failed at \(When.clock(f.at, now: now)) (job \(f.id), host \(f.host)):\(what) Find the cause: relic5 doctor, relic5 log."))
        }
        for (name, lane) in [("index", s.index), ("embedding", s.embed)] {   // its own loop gave up or waits to try again
            guard let e = lane.error, !out.contains(where: { $0.id.hasPrefix(name == "index" ? "job-index-" : "job-embed-") }) else { continue }
            out.append(Need(id: "lane-\(name)", title: "The hub cannot finish its \(name)", detail: clip(e, 160),
                            ask: "The relic5 hub \(s.hub) reports a failing \(name): \(clip(e, 300)). Find the cause: relic5 doctor, relic5 log."))
        }
        for m in s.machines {
            let since = m.pushedAt.map { "Last sent \(When.ago($0, now: now)), \(When.clock($0, now: now))." } ?? "Nothing has arrived yet."
            switch m.state {
            case .mismatch:
                out.append(Need(id: "m-\(m.name)", title: "\(m.name) and the hub count differently", detail: "Its last check found other numbers here than there. \(since)",
                                ask: "relic5: the last sync check of \(m.name) says MISMATCH. On \(m.name) run: relic5 import, and read its SYNC line."))
            case .late where !m.occasional:
                out.append(Need(id: "m-\(m.name)", title: "Nothing new from \(m.name)", detail: since,
                                ask: "relic5: \(m.name) has sent nothing to the hub for a while. \(since) On \(m.name) run: relic5 import"))
            default:
                if m.partial {
                    out.append(Need(id: "m-\(m.name)", title: "Only part of \(m.name) arrives", detail: "No send of it came through whole. \(since)",
                                    ask: "relic5: no push of \(m.name) arrived whole. On \(m.name) run relic5 import and read what fails."))
                }
            }
        }
        if let b = s.backupAt, now.timeIntervalSince(b) > backupAfter {
            out.append(Need(id: "backup", title: "No backup for \(When.span(now.timeIntervalSince(b)))", detail: "The last copy of everything is from \(When.clock(b, now: now)).",
                            ask: "The last backup of the relic5 hub \(s.hub) is from \(When.clock(b, now: now)). Make a new one and test it: bin/relic5-backup && bin/relic5-restore-test"))
        } else if s.backupAt == nil, !s.version.isEmpty {
            out.append(Need(id: "backup", title: "There is no backup yet", detail: "Everything is on one disk.",
                            ask: "The relic5 hub \(s.hub) has no backup. Make one and test it: bin/relic5-backup && bin/relic5-restore-test"))
        }
        for w in notes(s, told: out) where w.range(of: quiet, options: .regularExpression) == nil {
            out.append(Need(id: "w-" + w, title: "The hub warns", detail: clip(w, 160), ask: "The relic5 hub \(s.hub) warns: \(clip(w, 400)) Find the cause: relic5 doctor."))
        }
        return out
    }

    /// Warnings that are only good to know (web/src/views/GlancePage.tsx, isNote), or that a rule above has judged already. Any
    /// other one waits for a person, also one that no version of this app has seen.
    private static let quiet = #"^(\S+ differs between machines: |load: |readings: |month recap missing |last backup |last offsite copy |last \S+ failed at |seal day |copying the search index |config: )"#

    /// The hub's warnings that no need tells already.
    public static func notes(_ s: HubStatus, told: [Need]) -> [String] {
        let ids = Set(told.map(\.id))
        return s.warnings.filter { w in
            if ids.contains("w-" + w) { return false }
            if ids.contains("backup"), w.hasPrefix("last backup ") || w.hasPrefix("no backup yet") { return false }
            if ids.contains("disk"), w.hasPrefix("disk: ") { return false }
            if ids.contains("seals"), w.hasPrefix("seal: ") { return false }
            if w.range(of: #"^last \S+ failed at "#, options: .regularExpression) != nil, ids.contains(where: { $0.hasPrefix("job-") }) { return false }
            return !told.contains { $0.id.hasPrefix("m-") && w.hasPrefix("machine \($0.id.dropFirst(2)):") }
        }
    }

    /// The hub itself is away.
    public static func away(address: String, since: Date?, why: String, now: Date = Date()) -> Need {
        Need(id: "hub", title: "Nothing new can come in", detail: "Searching waits too. I keep asking, every 15 seconds.",
             ask: "The relic5 hub at \(address) does not answer this Mac\(since.map { " since \(When.clock($0, now: now))" } ?? ""): \(why) Find out why (is its machine on, does its service run, is Tailscale up; relic5 doctor), and tell me before you restart anything.")
    }

    // MARK: failures

    /// These work on the whole hub, not on one machine's data: a clean run on any host makes an earlier failure good.
    private static let hubwide: Set<String> = ["embed", "index", "index-vectors", "backup"]

    /// What a job is about: the month that its message names, else its machine or host.
    static func subject(_ j: HubJob) -> String {
        if let r = j.message.range(of: #"\b\d{4}-\d{2}\b(?!-\d)"#, options: .regularExpression) { return String(j.message[r]) }
        return hubwide.contains(j.verb) ? "" : j.machine ?? j.host
    }

    /// The failures of the last 24 hours that nothing made good since: one for each thing that fails, the newest.
    static func unrecovered(_ log: [HubJob], now: Date) -> [HubJob] {
        let day = log.filter { now.timeIntervalSince($0.at) < 24 * hour }.sorted { $0.at > $1.at }
        var seen = Set<String>()
        return day.filter { f in
            guard f.state == "error" else { return false }
            let mine = f.verb + " " + subject(f)
            guard !day.contains(where: { $0.state == "done" && $0.verb == f.verb && subject($0) == subject(f) && $0.at > f.at }) else { return false }
            return seen.insert(mine).inserted
        }
    }

    static func clip(_ s: String, _ n: Int) -> String {
        let one = s.split(whereSeparator: \.isNewline).joined(separator: " ")
        return one.count <= n ? one : one.prefix(n - 1) + "…"
    }
}
