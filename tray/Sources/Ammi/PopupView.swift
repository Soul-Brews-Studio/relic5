import AmmiCore
import SwiftUI

/// Ammi beside the menu bar while the hub works. Every click goes through it to what is behind.
struct PopupView: View {
    var model: Model
    var still = false
    var now: Date? = nil

    var body: some View {
        TimelineView(.periodic(from: .now, by: model.popupOpen ? 1 : 3600)) { t in
            let now = now ?? t.date, s = model.scene, happy = s.happyUntil.map { $0 > now } ?? false
            VStack(spacing: 6) {
                AmmiView(mood: s.work == nil ? .fine : .working, months: s.status?.months ?? 12, size: 108, work: s.work, happy: happy, visible: model.popupOpen, still: still)
                VStack(spacing: 2) {
                    Text(s.work?.title ?? (s.ended == nil ? "Nothing runs now." : "Everything is in.")).font(.system(size: 13, weight: .semibold)).foregroundStyle(Theme.text).lineLimit(2).multilineTextAlignment(.center)
                    Text(s.work.map { w in w.since.map { When.duration(now.timeIntervalSince($0)) } ?? "" } ?? s.ended ?? "").font(Type.small).monospacedDigit().foregroundStyle(Theme.muted)
                }
                .padding(.horizontal, 12).padding(.vertical, 7)
                .background(Theme.bg.opacity(0.88), in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.line))
            }
            .frame(width: Size.popup.width, height: Size.popup.height, alignment: .top)
        }
        .preferredColorScheme(.dark)
    }
}
