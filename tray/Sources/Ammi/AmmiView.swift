import AmmiCore
import SwiftUI

/// Ammi on the screen. It moves only while the hub works and somebody can see it; at rest it blinks now and then.
struct AmmiView: View {
    var mood: Mood
    var months: Int
    var size: CGFloat
    var work: Work? = nil
    var happy = false
    var gaze = CGPoint.zero
    var visible = true                       // false: nothing is drawn again, not even a blink
    var still = false                        // for a picture
    @State private var blink = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Ammi fills only this part of its square box.
    static let top: CGFloat = 5.5 / 64, share: CGFloat = 55 / 64
    private var moves: Bool { visible && mood == .working && !reduceMotion && !still }

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 24, paused: !moves)) { t in
            Canvas(rendersAsynchronously: false) { g, _ in
                var pose = AmmiPose(mood: mood, months: months, gaze: gaze, blink: blink, happy: happy)
                pose.time = moves ? t.date.timeIntervalSinceReferenceDate : 0.8
                pose.progress = work?.progress(now: still ? work?.since?.addingTimeInterval(48) ?? t.date : t.date)
                g.withCGContext { c in
                    c.translateBy(x: 0, y: -size * Self.top)
                    AmmiDrawing.draw(c, size: size, pose: pose)
                }
            }
        }
        .frame(width: size, height: size * Self.share)
        .accessibilityHidden(true)
        .task(id: visible) {
            while visible, !still, !Task.isCancelled {
                try? await Task.sleep(for: .seconds(Double.random(in: 2.8...5.5)))
                guard visible, !Task.isCancelled else { return }
                blink = true
                try? await Task.sleep(for: .seconds(0.13))
                blink = false
            }
        }
    }
}
