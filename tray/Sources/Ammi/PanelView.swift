import AmmiCore
import SwiftUI

/// The panel under the sign in the menu bar. From the top: how it is, find something, what runs, what needs somebody, the machines,
/// the last day.
struct PanelView: View {
    @Bindable var model: Model
    var still = false
    var now: Date? = nil                          // a fixed time, for a picture
    var onSize: (CGSize) -> Void = { _ in }
    @State private var gaze = CGPoint.zero
    @State private var height: CGFloat = 0

    /// Seconds count while something runs; "7 min ago" needs less. Closed, nothing at all.
    private var beat: Double { !model.panelOpen ? 86400 : model.scene.work != nil || model.task.isRunning ? 1 : 15 }

    var body: some View {
        TimelineView(.periodic(from: .now, by: beat)) { t in
            if height > model.room {   // more than the screen holds: only then it scrolls
                ScrollView(.vertical, showsIndicators: false) { measured(now ?? t.date) }.frame(height: model.room)
            } else {
                measured(now ?? t.date)
            }
        }
        .frame(width: Size.panel)
        .fixedSize(horizontal: false, vertical: true)
        .background(Theme.bg)
        .clipShape(RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).strokeBorder(Theme.lineStrong))
        .onGeometryChange(for: CGSize.self) { $0.size } action: { onSize($0) }
        .onContinuousHover { phase in
            // Ammi looks at the pointer
            if case .active(let p) = phase { gaze = CGPoint(x: min(max((p.x - 50) / 160, -1), 1), y: min(max((p.y - 60) / 160, -1), 1)) } else { gaze = .zero }
        }
        .preferredColorScheme(.dark)
        .tint(Theme.accent)
    }

    private func measured(_ now: Date) -> some View {
        content(now).onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
    }

    private func content(_ now: Date) -> some View {
        VStack(alignment: .leading, spacing: Size.gap) {
            HeaderView(model: model, now: now, gaze: gaze, still: still)
            SearchField(finder: model.finder)
            if model.finder.active {
                ResultsView(model: model, now: now)
            } else {
                if let w = model.scene.work { WorkCard(work: w, now: now) }
                if let run = model.importing { ImportCard(model: model, run: run, now: now) }
                if model.task != .idle, model.importing?.isRunning != true { TaskCard(state: model.task, now: now) { model.stopTask() } }
                if !needs.isEmpty { NeedsCard(model: model, needs: needs) }
                if let s = model.scene.status {
                    MachinesCard(model: model, status: s, now: now).opacity(model.scene.stale ? 0.45 : 1)
                    // while the steps of an import are open they are what somebody looks at, and the panel would be higher than a screen
                    if let a = model.scene.activity, model.importing == nil || !model.showRun { ActivityCard(activity: a, status: s).opacity(model.scene.stale ? 0.45 : 1) }
                }
                FooterView(model: model)
            }
        }
        .padding(Size.pad)
    }

    /// An old list says nothing while the hub is away; that it is away is what somebody has to know.
    private var needs: [Need] {
        let s = model.scene
        switch s.mood {
        case .down: return [Needs.away(address: s.address, since: s.askedAt, why: s.problem)]
        case .signedOut, .waiting: return []
        default: return s.needs
        }
    }
}

// MARK: how it is

struct HeaderView: View {
    var model: Model
    var now: Date
    var gaze: CGPoint
    var still: Bool
    @State private var poked = false

    var body: some View {
        let s = model.scene, run = Self.leads(model.importing, s), words = Self.words(s, now: now, run: model.importing, asked: model.asked)
        HStack(alignment: .center, spacing: 14) {
            AmmiView(mood: run == nil ? s.mood : .working, months: s.status?.months ?? 12, size: Size.mascot,
                     work: s.work ?? run.map { Work(title: "", since: $0.since, share: $0.share(now: now, last: model.lastTimes)) }, happy: poked || (s.happyUntil.map { $0 > now } ?? false), gaze: gaze,
                     visible: model.panelOpen, still: still)
                .offset(y: poked ? -5 : 0)
                .animation(.spring(duration: 0.3, bounce: 0.5), value: poked)
                .onTapGesture { poked = true; Task { try? await Task.sleep(for: .seconds(0.9)); poked = false } }
                .help(s.status.map { "Ammi. \(Num.count($0.months, "month")) in relic5, one chamber each." } ?? "Ammi")
            VStack(alignment: .leading, spacing: 4) {
                Text(words.0).font(Type.title).foregroundStyle(Theme.text).fixedSize(horizontal: false, vertical: true)
                Text(words.1).font(Type.body).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    /// An import of this Mac is what somebody wants to know about, as long as the hub has nothing to say that matters more.
    static func leads(_ run: ImportRun?, _ s: Scene) -> ImportRun? { run?.isRunning == true && s.mood == .fine ? run : nil }

    /// One plain sentence, and one more that says why.
    static func words(_ s: Scene, now: Date, run: ImportRun? = nil, asked: Asked? = nil) -> (String, String) {
        if let run = leads(run, s) { return (run.doing, "You can close this panel; it goes on.") }
        if run?.isOut(pushedAt: s.here?.pushedAt) == true, s.mood == .fine { return ("This Mac is not in yet.", "Its import did not go through.") }
        switch s.mood {
        case .waiting: return ("Asking the hub…", s.address)
        case .down: return ("The hub does not answer.", [s.askedAt.map { "It did \(When.ago($0, now: now)). " } ?? "", s.problem].joined())
        case .signedOut:
            return s.address.isEmpty ? ("This Mac has no hub yet.", s.problem) : ("The hub does not know this Mac.", Say.wantsToken(s.machine))
        case .working: return (s.work?.title ?? "Working", s.work?.then ?? "")
        case .needsYou: return (s.needs.count == 1 ? "One thing needs you." : "\(s.needs.count) things need you.", newest(s, now))
        case .fine:
            if let until = s.happyUntil, until > now { return ("All caught up.", (s.ended ?? "Done") + ".") }
            if let waits = s.status.flatMap({ Say.waits($0, now: now) }) { return waits }
            return ("All caught up.", asked?.words ?? newest(s, now))
        }
    }
    private static func newest(_ s: Scene, _ now: Date) -> String { s.status.flatMap { Say.newest($0, now: now) }.map { "Newest from \($0)." } ?? "" }
}

// MARK: find

struct SearchField: View {
    @Bindable var finder: Finder
    @FocusState private var focused: Bool

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "magnifyingglass").font(.system(size: 15, weight: .medium)).foregroundStyle(focused ? Theme.accent : Theme.faint)
            TextField("Find anything you ever said", text: $finder.query, prompt: Text(""))
                .background(alignment: .leading) {      // the system's own is too dark to read here
                    if finder.query.isEmpty { Text("Find anything you ever said").font(Type.input).foregroundStyle(Theme.faint).allowsHitTesting(false).accessibilityHidden(true) }
                }
                .accessibilityLabel("Find anything you ever said")
                .textFieldStyle(.plain).font(Type.input).foregroundStyle(Theme.text).focused($focused).onSubmit { finder.now() }
            if finder.busy {
                ProgressView().controlSize(.small).accessibilityLabel("Searching")
            } else if finder.active {
                Button { finder.clear() } label: { Image(systemName: "xmark.circle.fill").font(.system(size: 15)) }
                    .buttonStyle(Press(kind: .quiet, height: 30, wide: false)).accessibilityLabel("Clear the search")
            } else {
                Text("⌥⌘K").font(Type.small).foregroundStyle(Theme.faint)
            }
        }
        .padding(.horizontal, 14)
        .frame(height: Size.button)
        .background(Theme.raised, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(focused ? Theme.accent.opacity(0.8) : Theme.lineStrong))
        .onAppear { focused = true }
        .onChange(of: finder.focus) { focused = true }
    }
}

struct ResultsView: View {
    var model: Model
    var now: Date

    var body: some View {
        let f = model.finder
        VStack(alignment: .leading, spacing: 4) {
            if let t = f.trouble {
                note(t)
            } else if f.hits.isEmpty {
                note(f.busy || f.asked != f.words ? (f.words.count < 2 ? "Two letters at least." : "Looking…") : "Nothing found for “\(f.asked)”.")
            } else {
                ForEach(Array(f.hits.enumerated()), id: \.element.id) { i, h in
                    HitRow(hit: h, picked: i == f.picked, now: now) { model.visit(h) } over: { f.picked = i }
                }
                Button { model.visitAllHits() } label: {
                    HStack { Text("All results in the browser"); Spacer(); Text("⌘↩").foregroundStyle(Theme.faint) }
                }
                .buttonStyle(Press(kind: .quiet))
            }
        }
    }

    private func note(_ s: String) -> some View {
        Text(s).font(Type.body).foregroundStyle(Theme.muted).multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, minHeight: 60, alignment: .center)
    }
}

struct HitRow: View {
    var hit: SearchHit
    var picked: Bool
    var now: Date
    var open: () -> Void
    var over: () -> Void
    @State private var inside = false

    var body: some View {
        Button(action: open) {
            VStack(alignment: .leading, spacing: 5) {
                Text(Self.marked(hit)).font(Type.body).foregroundStyle(Theme.soft).lineLimit(2).multilineTextAlignment(.leading)
                HStack(spacing: 6) {
                    Text(hit.at.map { When.ago($0, now: now) } ?? "")
                    Text("·")
                    Text(hit.who == "you" ? "you" : hit.who)
                    Text("·")
                    Text(hit.name ?? hit.place).lineLimit(1).truncationMode(.tail)
                    if hit.times > 1 { Text("·"); Text("\(hit.times)×").fixedSize() }
                    Spacer(minLength: 0)
                    Text(hit.machine)
                }
                .font(Type.small).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 12).padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(picked ? Theme.hover : .clear, in: RoundedRectangle(cornerRadius: 10))
            .contentShape(RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        .hand($inside)
        .onChange(of: inside) { if inside { over() } }
    }

    /// The matched words in amber. The hub counts in code points, Swift in characters: the scalars are the common ground.
    static func marked(_ h: SearchHit) -> AttributedString {
        let u = Array(h.text.unicodeScalars)
        // a long text begins a little before its first match, or the two lines may not hold it
        let from = h.marks.first.map { $0.lowerBound > 70 ? $0.lowerBound - 40 : 0 } ?? 0
        var out = AttributedString(from > 0 ? "…" : ""), at = from
        func part(_ a: Int, _ b: Int) -> AttributedString { var s = String.UnicodeScalarView(); s.append(contentsOf: u[a..<b]); return AttributedString(String(s)) }
        for m in h.marks where m.lowerBound >= at && m.upperBound <= u.count {
            out += part(at, m.lowerBound)
            var hit = part(m.lowerBound, m.upperBound)
            hit.foregroundColor = Theme.match
            hit.font = Type.strong
            out += hit
            at = m.upperBound
        }
        return out + part(at, u.count)
    }
}

// MARK: what runs

struct Bar: View {
    var share: Double?
    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Theme.raised)
                Capsule().fill(Theme.accent).frame(width: max(6, g.size.width * (share ?? 0)))
            }
        }
        .frame(height: 6)
        .animation(.easeOut(duration: 0.6), value: share)
    }
}

struct WorkCard: View {
    var work: Work
    var now: Date
    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 9) {
                HStack(alignment: .firstTextBaseline) {
                    Text(work.detail ?? work.sofar(now: now) ?? "Just begun").font(Type.strong).foregroundStyle(Theme.soft)
                    Spacer()
                    Text(work.usual.map { "last time \(When.duration($0))" } ?? (work.detail == nil ? "" : work.sofar(now: now) ?? "")).font(Type.small).foregroundStyle(Theme.muted)
                }
                .monospacedDigit()
                if let p = work.progress(now: now) { Bar(share: p) }
            }
        }
    }
}

struct TaskCard: View {
    var state: Commands.State
    var now: Date
    var stop: () -> Void = {}
    var body: some View {
        Card {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                switch state {
                case .running(let what, let since):
                    ProgressView().controlSize(.small)
                    Text(what).font(Type.body).foregroundStyle(Theme.soft).fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 4)
                    Text(When.duration(now.timeIntervalSince(since))).font(Type.small).monospacedDigit().foregroundStyle(Theme.muted)
                    Button("Stop", action: stop).buttonStyle(Press(kind: .plain, height: 30, wide: false))
                case .done(let what): line("checkmark.circle.fill", Theme.ok, what)
                case .note(let what): line("info.circle", Theme.muted, what)
                case .failed(let why): line("exclamationmark.triangle.fill", Theme.bad, why)
                case .idle: EmptyView()
                }
            }
        }
    }
    @ViewBuilder private func line(_ icon: String, _ color: Color, _ text: String) -> some View {
        Image(systemName: icon).foregroundStyle(color)
        Text(text).font(Type.body).foregroundStyle(Theme.soft).fixedSize(horizontal: false, vertical: true)
        Spacer(minLength: 0)
    }
}

// MARK: what needs somebody

struct NeedsCard: View {
    var model: Model
    var needs: [Need]
    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 14) {
                ForEach(needs.prefix(4)) { n in
                    HStack(alignment: .top, spacing: 10) {
                        Circle().fill(n.id == "hub" ? Theme.bad : Theme.warn).frame(width: 8, height: 8).padding(.top, 5)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(n.title).font(Type.strong).foregroundStyle(Theme.text).fixedSize(horizontal: false, vertical: true)
                            Text(n.detail).font(Type.small).foregroundStyle(Theme.muted).lineLimit(3).fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: 4)
                        Button { model.copyForAgent(n) } label: {
                            Label(model.copied == n.id ? "Copied" : "Copy", systemImage: model.copied == n.id ? "checkmark" : "doc.on.doc").lineLimit(1).fixedSize()
                        }
                        .buttonStyle(Press(kind: .plain, height: 34, wide: false))
                        .help("Copies what is wrong and what helps, to paste to an agent")
                    }
                }
                if needs.count > 4 {
                    Button("\(needs.count - 4) more on the page") { model.visit() }.buttonStyle(Press(kind: .quiet, height: 30, wide: false))
                }
            }
        }
    }
}

// MARK: machines

struct MachinesCard: View {
    var model: Model
    var status: HubStatus
    var now: Date
    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(status.machines.enumerated()), id: \.element.id) { i, m in
                MachineRow(model: model, machine: m, isHub: m.name == status.hub, link: model.scene.linked.first { $0.name == m.name }, now: now)
                    .background(i % 2 == 1 ? Theme.raised.opacity(0.55) : .clear)
            }
        }
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: Size.radius))
        .overlay(RoundedRectangle(cornerRadius: Size.radius).strokeBorder(Theme.line))
    }
}

struct MachineRow: View {
    var model: Model
    var machine: HubStatus.Machine
    var isHub: Bool
    var link: LinkedMachine?
    var now: Date

    private var isHere: Bool { machine.name == model.scene.machine }
    /// Which one it is, in as many words as there is room for: the name comes first.
    private var marks: [String] { isHub && isHere ? ["the hub, this Mac", "hub, this Mac", "this Mac"] : isHub ? ["the hub", "hub"] : isHere ? ["this Mac"] : [] }

    private var color: Color {
        switch Say.machine(machine) {
        case "ok": return Theme.ok
        case "silent", "incomplete", "differs": return Theme.warn
        default: return Theme.faint
        }
    }

    var body: some View {
        HStack(spacing: 8) {
            Circle().fill(color).frame(width: 8, height: 8).padding(.trailing, 2)
            Text(machine.name).font(Type.strong).foregroundStyle(Theme.text).lineLimit(1).layoutPriority(2)
            if !marks.isEmpty {
                ViewThatFits(in: .horizontal) {
                    ForEach(marks, id: \.self) { Text($0).fixedSize() }
                    Color.clear.frame(width: 0, height: 1)
                }
                .font(Type.small).foregroundStyle(Theme.faint).layoutPriority(1)
            }
            if let c = link?.call, c.isOpen {
                Text(c.state == "waiting" ? "called" : Say.step(c.step)).font(Type.small).foregroundStyle(Theme.accent).fixedSize()
            } else {
                Text(Say.machine(machine)).font(Type.small).foregroundStyle(color == Theme.warn ? Theme.warn : Theme.muted).fixedSize()
            }
            Spacer(minLength: 0)
            Text(Num.short(machine.messages)).foregroundStyle(Theme.faint).fixedSize()
            Text(machine.pushedAt.map { When.ago($0, now: now) } ?? "never").foregroundStyle(Theme.muted).fixedSize().frame(width: 78, alignment: .trailing)
            if model.scene.canCall { call }
        }
        .font(Type.small)
        .monospacedDigit()
        .padding(.leading, 14)
        .padding(.trailing, model.scene.canCall ? 8 : 14)
        .frame(height: Size.row)
        .accessibilityElement(children: .combine)
    }

    /// Asks this machine for what is new on it. One that never registered has no button; one that is away has a dim one.
    @ViewBuilder private var call: some View {
        let busy = model.task.isRunning || link?.call?.isOpen == true
        if isHere || link != nil {
            Button { model.sync(machine.name) } label: { Image(systemName: "arrow.down.circle").font(.system(size: 17)) }
                .buttonStyle(Press(kind: .quiet, height: 32, wide: false))
                .disabled(busy || !(isHere || link?.online == true))
                .help(isHere ? "Read what is new on this Mac" : link?.online == true ? "Ask \(machine.name) for what is new. It reads and sends; the index and the embeddings are made on the hub."
                      : "\(machine.name) is not there now" + (link?.lastSeen.map { ", last seen \(When.ago($0, now: now))" } ?? "") + ".")
                .accessibilityLabel("Sync \(machine.name)")
        } else {
            Color.clear.frame(width: 32, height: 32)
        }
    }
}

// MARK: the last day

struct ActivityCard: View {
    var activity: Activity
    var status: HubStatus
    @State private var at: Int?

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if let at {
                        Text(Num.full(activity.hours[at])).font(Type.number).monospacedDigit().foregroundStyle(Theme.text)
                        Text(String(format: "from %02d:00 to %02d:00", (activity.firstHour + at) % 24, (activity.firstHour + at + 1) % 24)).font(Type.body).foregroundStyle(Theme.muted)
                    } else {
                        Text(Num.full(activity.total)).font(Type.number).monospacedDigit().foregroundStyle(Theme.text)
                        Text("messages in 24 hours").font(Type.body).foregroundStyle(Theme.muted)
                    }
                }
                HStack(alignment: .bottom, spacing: 3) {
                    ForEach(activity.hours.indices, id: \.self) { i in
                        RoundedRectangle(cornerRadius: 2)
                            .fill(at == i ? Theme.match : i == activity.hours.count - 1 ? Theme.accent : Theme.accent.opacity(0.55))
                            .frame(height: max(2, 44 * CGFloat(activity.hours[i]) / CGFloat(max(activity.peak, 1))))
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                            .contentShape(Rectangle())
                            .onHover { at = $0 ? i : at == i ? nil : at }
                    }
                }
                .frame(height: 44)
                HStack {
                    Text(String(format: "%02d:00", activity.firstHour))
                    Spacer()
                    Text("\(Num.short(status.messages)) in all, \(Num.count(status.months, "month"))")
                    Spacer()
                    Text("now")
                }
                .font(Type.small).foregroundStyle(Theme.faint)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(activity.total) messages in the last 24 hours")
    }
}

// MARK: below

struct FooterView: View {
    var model: Model
    var body: some View {
        let s = model.scene
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: Size.inner) {
                Button { model.syncAll() } label: {
                    Label(s.canCall ? "Sync all machines" : "Import this Mac", systemImage: "arrow.triangle.2.circlepath")
                }
                .buttonStyle(Press(kind: .primary)).disabled((s.canCall ? model.task.isRunning : model.busy) || s.stale)
                Button { model.visit() } label: { Label("Open relic5", systemImage: "arrow.up.right.square") }
                    .buttonStyle(Press()).disabled(model.web == nil)
            }
            HStack {
                if !s.notes.isEmpty {
                    // as on the hub's pages (#495): counted in their colour, closed until somebody clicks
                    Button { model.showNotes.toggle() } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "exclamationmark.triangle").imageScale(.small)
                            Text(s.warnings)
                            Image(systemName: "chevron.right").imageScale(.small).foregroundStyle(Theme.muted).rotationEffect(.degrees(model.showNotes ? 90 : 0))
                        }
                    }
                    .buttonStyle(Press(kind: .quiet, height: 30, wide: false, tint: s.stale ? nil : Theme.warn))   // old news is grey
                    .accessibilityHint(model.showNotes ? "Hides them" : "Shows them")
                }
                Spacer()
                // with its name: there may be two hubs, and their pages look the same
                if let h = s.status { Text(h.hub.isEmpty ? "relic5 \(h.version)" : "hub \(h.hub) · \(h.version)").font(Type.small).foregroundStyle(Theme.faint).textSelection(.enabled) }
            }
            if model.showNotes {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(s.notes.prefix(8), id: \.self) { note in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Circle().fill(s.stale ? Theme.faint : Theme.warn).frame(width: 6, height: 6).alignmentGuide(.firstTextBaseline) { $0[.bottom] + 2 }
                            Text(note).font(Type.small).foregroundStyle(Theme.soft).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                        }
                    }
                }
                .padding(.horizontal, 6)
            }
        }
    }
}
