import AmmiCore
import AppKit
import SwiftUI

/// An import of this Mac: its steps, and below them its own words, as in a terminal. Afterwards one sentence; the rest by a click.
struct ImportCard: View {
    var model: Model
    var run: ImportRun
    var now: Date

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 12) {
                if let end = run.end { result(end) } else { head }
                if model.showRun {
                    VStack(spacing: 8) { ForEach(run.steps) { StepRow(step: $0, now: now) } }
                    if !run.lines.isEmpty { OutputBox(text: run.output) }
                    foot
                }
            }
        }
    }

    private var head: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(alignment: .firstTextBaseline) {
                if model.scene.machine.isEmpty {
                    Text("Importing this Mac").font(Type.strong).foregroundStyle(Theme.text)
                } else {
                    Text("Importing \(model.scene.machine)").font(Type.strong).foregroundStyle(Theme.text).lineLimit(1)
                    Text("this Mac").font(Type.small).foregroundStyle(Theme.faint).fixedSize()
                }
                Spacer()
                Text(When.duration(now.timeIntervalSince(run.since))).font(Type.small).monospacedDigit().foregroundStyle(Theme.muted)
            }
            if let share = run.share(now: now, last: model.lastTimes) { Bar(share: share) }
        }
    }

    @ViewBuilder private func result(_ end: Outcome) -> some View {
        let (icon, color, words): (String, Color, String) = switch end {
        case .done(let s): ("checkmark.circle.fill", Theme.ok, s)
        case .note(let s): ("info.circle", Theme.muted, s)
        case .failed(let s): ("exclamationmark.triangle.fill", Theme.bad, s)
        }
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: icon).foregroundStyle(color)
                Text(words).font(Type.body).foregroundStyle(Theme.soft).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                Spacer(minLength: 0)
                Button { model.closeImport() } label: { Image(systemName: "xmark").font(.system(size: 12, weight: .semibold)) }
                    .buttonStyle(Press(kind: .quiet, height: 26, wide: false)).accessibilityLabel("Close")
            }
            Button { model.showRun.toggle() } label: {
                HStack(spacing: 6) {
                    Text("What it did")
                    Image(systemName: "chevron.right").imageScale(.small).rotationEffect(.degrees(model.showRun ? 90 : 0))
                }
            }
            .buttonStyle(Press(kind: .quiet, height: 30, wide: false)).padding(.leading, 18)
            .accessibilityHint(model.showRun ? "Hides its steps" : "Shows its steps")
        }
    }

    private var foot: some View {
        HStack(spacing: 8) {
            Text(left).font(Type.small).monospacedDigit().foregroundStyle(Theme.muted)
            Spacer(minLength: 4)
            Button { model.copyRun() } label: { Label(model.copied == "import" ? "Copied" : "Copy", systemImage: model.copied == "import" ? "checkmark" : "doc.on.doc") }
                .help("Copies all that it printed")
            if run.isRunning { Button("Stop") { model.stopTask() } }
        }
        .buttonStyle(Press(kind: .plain, height: 32, wide: false))
    }

    /// Against the last import, which may have had more or less to read: "about", and no number that jumps.
    private var left: String {
        guard run.isRunning, let s = run.left(now: now, last: model.lastTimes) else { return "" }
        switch s {
        case ..<2: return "longer than the last time"
        case ..<20: return "a few seconds left"
        case ..<55: return "less than a minute left"
        default: return "about \(Num.count(Int((s / 60).rounded(.up)), "minute")) left"
        }
    }
}

private struct StepRow: View {
    var step: ImportRun.Step
    var now: Date

    var body: some View {
        HStack(spacing: 10) {
            sign.frame(width: 18, height: 18)
            Text(step.name).font(Type.strong).foregroundStyle(step.state == .waiting ? Theme.faint : Theme.text).frame(minWidth: 66, alignment: .leading)
            Text(step.state == .waiting ? "" : step.detail).font(Type.small).foregroundStyle(Theme.muted).lineLimit(1)
            Spacer(minLength: 4)
            Text(step.took(now: now).map(When.duration) ?? "").font(Type.small).foregroundStyle(Theme.muted).fixedSize()
        }
        .monospacedDigit()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(step.name): \(state)\(step.detail.isEmpty ? "" : ", \(step.detail)")")
    }

    @ViewBuilder private var sign: some View {
        switch step.state {
        case .waiting: Image(systemName: "circle").foregroundStyle(Theme.faint)
        case .running: ProgressView().controlSize(.small)
        case .done: Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.ok)
        case .failed: Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.bad)
        }
    }
    private var state: String {
        switch step.state {
        case .waiting: "waits"
        case .running: "runs"
        case .done: "done"
        case .failed: "failed"
        }
    }
}

/// What it prints, like a terminal: at its end while lines come, and left alone while somebody reads further up or selects something.
struct OutputBox: View {
    var text: String
    static let height: CGFloat = 156

    var body: some View {
        OutputText(text: text)
            .frame(height: Self.height)
            .overlay(alignment: .top) {      // what is further up fades out, or its last line would be cut through
                LinearGradient(colors: [Theme.bg, Theme.bg.opacity(0)], startPoint: .top, endPoint: .bottom).frame(height: OutputText.inset.height).allowsHitTesting(false)
            }
            .background(Theme.bg)
            .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

/// SwiftUI's own text loses a selection with every line that comes, and its scroll view goes back to the end.
private struct OutputText: NSViewRepresentable {
    var text: String
    static let inset = NSSize(width: 5, height: 11)

    func makeNSView(context: Context) -> Scroll { Scroll() }
    func updateNSView(_ s: Scroll, context: Context) { s.show(text) }

    final class Scroll: NSScrollView {
        private let words = NSTextView(frame: .zero)
        private var end: CGFloat = 0          // where it stood when it was put to its end last: still there means that nobody has scrolled
        private let look: [NSAttributedString.Key: Any] = {
            let p = NSMutableParagraphStyle()
            (p.lineSpacing, p.headIndent) = (2, 14)      // the rest of a long line stands in a little, or it looks like a line of its own
            return [.font: NSFont.monospacedSystemFont(ofSize: 12, weight: .regular), .foregroundColor: NSColor(Theme.soft), .paragraphStyle: p]
        }()

        init() {
            super.init(frame: .zero)
            (drawsBackground, hasVerticalScroller, hasHorizontalScroller) = (false, false, false)
            (words.isEditable, words.isRichText, words.drawsBackground, words.textContainerInset) = (false, false, false, OutputText.inset)
            (words.isVerticallyResizable, words.autoresizingMask) = (true, [.width])
            words.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: .greatestFiniteMagnitude)
            words.textContainer?.widthTracksTextView = true
            words.setAccessibilityLabel("What the import prints")
            documentView = words
            words.postsFrameChangedNotifications = true      // it knows its height only when all lines are laid out
            NotificationCenter.default.addObserver(self, selector: #selector(grown), name: NSView.frameDidChangeNotification, object: words)
        }
        @objc private func grown() { if follows { toEnd() } }
        required init?(coder: NSCoder) { nil }

        private var follows: Bool { abs(contentView.bounds.minY - end) < 1 || documentVisibleRect.maxY >= words.frame.height - 4 }
        private func toEnd() {
            if let c = words.textContainer { words.layoutManager?.ensureLayout(for: c) }
            words.sizeToFit()
            contentView.scroll(to: NSPoint(x: 0, y: max(0, words.frame.height - contentView.bounds.height)))      // at once: the system's own way there is animated
            reflectScrolledClipView(contentView)
            end = contentView.bounds.minY
        }
        override func layout() { let f = follows; super.layout(); if f { toEnd() } }

        func show(_ text: String) {
            guard let held = words.textStorage, held.string != text else { return }
            let f = follows, old = held.string as NSString, same = (old.commonPrefix(with: text, options: .literal) as NSString).length
            held.replaceCharacters(in: NSRange(location: same, length: old.length - same), with: NSAttributedString(string: (text as NSString).substring(from: same), attributes: look))
            if f { toEnd() }
        }
    }
}
