import Foundation

/// Something that waits for a person. Everything else that the hub could mention is a note, without a number and without a
/// sign in the menu bar: "machines run different versions" is true for weeks and nobody has to do a thing about it.
public struct Need: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String      // what is wrong, as a sentence
    public var detail: String     // what it means, and since when
    public var ask: String        // for an agent: what to look at and the command that helps
    var covers: [String] = []     // the hub's own warnings that say the same, as patterns: one thing is told once
}

public enum Needs {
    static let hour = 3600.0
    /// The Home page turns its backup card amber after 36 hours. Backups are made by hand, and a sign that is there every
    /// second day would soon be looked past, so the menu bar waits for three days.
    static let backupAfter = 72 * hour
    private static let notIndexed = [#"^month \S+: parts newer"#, "^the hub's last index failed"]

    /// What a person has to look at, the worst first. The rules are those of the hub's Home page (web/src/views/GlancePage.tsx,
    /// checks): the hub decides whether a machine is late, a failure that ran fine again is over, few free GB is few.
    public static func of(_ s: HubStatus, log: [HubJob], now: Date = Date()) -> [Need] {
        var out: [Need] = []
        func has(_ prefixes: String...) -> Bool { out.contains { n in prefixes.contains { n.id.hasPrefix($0) } } }
        if let free = s.diskFree, let pct = s.diskFreePercent, free < 100e9, pct < 20 {
            out.append(Need(id: "disk", title: "The hub's disk is almost full", detail: "\(Int(free / 1e9)) GB free (\(Int(pct))%).",
                            ask: "The disk of the relic5 hub \(s.hub) has only \(Int(free / 1e9)) GB free. Look at what grows (relic5 gc shows what can go) and tell me before you delete anything.",
                            covers: ["^disk: "]))
        }
        if !s.sealProblems.isEmpty {
            out.append(Need(id: "seals", title: "A closed month changed on the hub", detail: s.sealProblems[0],
                            ask: "relic5 on \(s.hub) says that sealed months changed: \(s.sealProblems.prefix(3).joined(separator: "; ")). Check with: relic5 seals --verify",
                            covers: ["^seal: "]))
        }
        for f in unrecovered(log, warnings: s.warnings, now: now) {
            let why = f.line.isEmpty ? f.message : f.line, what = why.isEmpty ? "" : " " + clip(why, 140), at = When.clock(f.at, now: now)
            out.append(Need(id: "job-\(f.verb)-\(subject(f))", title: "\(Say.noun(f)) failed at \(at)", detail: "It has not run well since.\(what)",
                            ask: "On the relic5 hub \(s.hub), \(f.verb) failed at \(at)\(f.id.isEmpty ? "" : " (job \(f.id), host \(f.host))"):\(what) Find the cause: relic5 doctor, relic5 log.",
                            covers: ["^last \(literal(f.verb)) failed at \(When.stamp(f.at))"] + (f.verb == "index" ? notIndexed : [])))
        }
        for (name, lane) in [("index", s.index), ("embed", s.embed)] {   // its own loop gave up or waits to try again
            guard let e = lane.error, !has("job-\(name)-") else { continue }
            let what = name == "index" ? "index" : "embedding"
            out.append(Need(id: "lane-\(name)", title: "The hub cannot finish its \(what)", detail: clip(e, 160),
                            ask: "The relic5 hub \(s.hub) reports a failing \(what): \(clip(e, 300)). Find the cause: relic5 doctor, relic5 log.", covers: name == "index" ? notIndexed : []))
        }
        // nobody does the hub's own work: its loop is off, or there is nothing here that embeds
        if !s.copy, !s.automatic, s.index.waiting > 0 || (s.indexAge ?? 0) > hour, !has("job-index-", "lane-index") {
            let made = s.indexAge.map { When.clock(now.addingTimeInterval(-$0), now: now) }
            out.append(Need(id: "lane-index", title: "The hub does not index by itself",
                            detail: s.index.waiting > 0 ? "What came in \(made.map { "after \($0)" } ?? "last") cannot be found yet." : "The index is from \(made ?? "long ago").",
                            ask: "The relic5 hub \(s.hub) does not index what comes in: its own loop does not run. Find out why (RELIC5_AUTO_INDEX, relic5 doctor). By hand: relic5 index --wait",
                            covers: [#"^month \S+: parts newer"#]))
        }
        if s.embed.waiting > 0, !s.automatic || s.embedder == nil, !has("job-embed-", "lane-embed") {
            out.append(Need(id: "lane-embed", title: "\(Num.count(s.embed.waiting, "text")) \(s.embed.waiting == 1 ? "waits" : "wait"), and nothing embeds \(s.embed.waiting == 1 ? "it" : "them")", detail: "Until then a search finds words there, not meaning.",
                            ask: "The relic5 hub \(s.hub) has \(s.embed.waiting) texts without a vector and nothing that embeds them (\(s.embedder == nil ? "no embedder" : "its own loop does not run")). Find out why: relic5 doctor. By hand: relic5 embed"))
        }
        for m in s.copy ? [] : s.machines {
            let since = m.pushedAt.map { "Last sent \(When.ago($0, now: now)), \(When.clock($0, now: now))." } ?? "Nothing has arrived yet."
            if m.state == .mismatch {
                out.append(Need(id: "m-\(m.name)", title: "\(m.name) and the hub count differently", detail: "Its last check found other numbers here than there. \(since)",
                                ask: "relic5: the last sync check of \(m.name) says MISMATCH. On \(m.name) run: relic5 import, and read its SYNC line.", covers: ["^machine \(literal(m.name)): .*MISMATCH"]))
            } else if m.partial {
                out.append(Need(id: "m-\(m.name)", title: "Only part of \(m.name) arrives", detail: "No send of it came through whole. \(since)",
                                ask: "relic5: no push of \(m.name) arrived whole. On \(m.name) run relic5 import and read what fails."))
            } else if m.state == .late, !m.occasional {
                out.append(Need(id: "m-\(m.name)", title: "Nothing new from \(m.name)", detail: since,
                                ask: "relic5: \(m.name) has sent nothing to the hub for a while. \(since) On \(m.name) run: relic5 import"))
            }
        }
        let backup = ["^last backup \\d", "^no backup yet"]
        if s.copy {} else if let b = s.backupAt {
            if now.timeIntervalSince(b) > backupAfter {
                out.append(Need(id: "backup", title: "No backup for \(When.span(now.timeIntervalSince(b)))", detail: "The last copy of everything is from \(When.clock(b, now: now)).",
                                ask: "The last backup of the relic5 hub \(s.hub) is from \(When.clock(b, now: now)). Make a new one and test it: bin/relic5-backup && bin/relic5-restore-test", covers: backup))
            }
        } else if !s.version.isEmpty {
            out.append(Need(id: "backup", title: "There is no backup yet", detail: "Everything is on one disk.",
                            ask: "The relic5 hub \(s.hub) has no backup. Make one and test it: bin/relic5-backup && bin/relic5-restore-test", covers: backup))
        }
        for w in notes(s, told: out) where !isNote(w) {
            out.append(Need(id: "w-" + w, title: "The hub warns", detail: clip(w, 160), ask: "The relic5 hub \(s.hub) warns: \(clip(w, 400)) Find the cause: relic5 doctor.", covers: ["^\(literal(w))$"]))
        }
        return out
    }

    /// Warnings that are only good to know (web/src/views/GlancePage.tsx, isNote). Any other one waits for a person, also one that no
    /// version of this app has seen. A copy that is made by hand has three days, as the backup above.
    private static func isNote(_ w: String) -> Bool {
        if let m = w.firstMatch(of: #/^last (?:backup|offsite copy) (\d+) h ago/#), let h = Double(m.1) { return h * hour < backupAfter }
        return w.range(of: #"^(\S+ differs between machines: |load: |readings: |month recap missing |copying the search index )"#, options: .regularExpression) != nil
    }

    /// The hub's warnings that no need tells already.
    public static func notes(_ s: HubStatus, told: [Need]) -> [String] {
        let covered = told.flatMap(\.covers)
        return s.warnings.filter { w in !covered.contains { w.range(of: $0, options: .regularExpression) != nil } }
    }

    /// The hub itself is away.
    public static func away(address: String, since: Date?, why: String, now: Date = Date()) -> Need {
        Need(id: "hub", title: "Nothing new can come in", detail: "Searching waits too. I keep asking, every 15 seconds.",
             ask: "The relic5 hub at \(address) does not answer this Mac\(since.map { " since \(When.clock($0, now: now))" } ?? ""): \(why) Find out why (is its machine on, does its service run, is Tailscale up; relic5 doctor), and tell me before you restart anything.")
    }

    // MARK: failures

    /// These work on the whole hub, not on one machine's data or on one month: a clean run on any host makes an earlier failure good,
    /// also one whose message names a month, for that is only in the path of a file.
    private static let hubwide: Set<String> = ["embed", "index", "index-vectors", "backup"]

    /// What a job is about: the month that its message names, else its machine or host.
    static func subject(_ j: HubJob) -> String {
        if hubwide.contains(j.verb) { return "" }
        if let r = j.message.range(of: #"\b\d{4}-\d{2}\b(?!-\d)"#, options: .regularExpression) { return String(j.message[r]) }
        return j.machine ?? j.host
    }

    /// The failures that nothing made good since, one for each thing that fails: those of the last 24 hours from the log, and what the
    /// hub still warns of from before.
    static func unrecovered(_ log: [HubJob], warnings: [String] = [], now: Date) -> [HubJob] {
        let day = log.filter { now.timeIntervalSince($0.at) < 24 * hour }.sorted { $0.at > $1.at }
        var seen = Set<String>()
        var out = day.filter { f in
            guard f.state == "error" else { return false }
            // a sync is an import on its machine, so a push of that machine makes it good too
            guard !day.contains(where: { $0.state == "done" && ($0.verb == f.verb || f.verb == "sync" && $0.verb == "push") && subject($0) == subject(f) && $0.at > f.at }) else { return false }
            return seen.insert(f.verb + " " + subject(f)).inserted
        }
        for w in warnings {
            guard let m = w.firstMatch(of: #/^last (\S+) failed at (\S+): (.*)$/#), let at = When.parse(String(m.2)), now.timeIntervalSince(at) >= 24 * hour else { continue }
            let f = HubJob(id: "", verb: String(m.1), state: "error", at: at, message: String(m.3))
            if seen.insert(f.verb + " " + subject(f)).inserted { out.append(f) }
        }
        return out
    }

    static func clip(_ s: String, _ n: Int) -> String {
        let one = s.split(whereSeparator: \.isNewline).joined(separator: " ")
        return one.count <= n ? one : one.prefix(n - 1) + "…"
    }
    private static func literal(_ s: String) -> String { NSRegularExpression.escapedPattern(for: s) }
}
