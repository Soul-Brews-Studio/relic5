import CoreGraphics
import Foundation

/// The shell, as numbers only: a spiral that gets one chamber longer with every month relic5 holds. Drawn in a box of 64.
public struct ShellShape: Sendable {
    public let chambers: Int
    let center: CGPoint, radius: CGFloat
    static let growth: CGFloat = 0.150             // how fast it widens; one turn is 2.6 times the turn inside it
    static let step: CGFloat = .pi / 4.1           // the angle of one chamber
    static let mouth: CGFloat = .pi * 0.60         // where the shell opens: at the bottom, a little to the left

    /// Fewer than 9 would be no spiral, more than 26 no more than a grey middle at this size.
    public init(months: Int, center: CGPoint = CGPoint(x: 38.5, y: 26.5), radius: CGFloat = 23) {
        (chambers, self.center, self.radius) = (min(max(months, 9), 26), center, radius)
    }

    func radius(at angle: CGFloat) -> CGFloat { radius * exp(Self.growth * (angle - Self.mouth)) }
    func point(_ angle: CGFloat, _ r: CGFloat) -> CGPoint { CGPoint(x: center.x + r * cos(angle), y: center.y + r * sin(angle)) }
    /// The wall between two chambers, 0 the oldest. It leans forward at the outside, as in the real animal.
    func wall(_ i: Int) -> CGFloat { Self.mouth - CGFloat(chambers - i) * Self.step }

    /// The inside edge at this angle: the turn before it, or the middle where there is none.
    func inner(_ angle: CGFloat) -> CGFloat { angle - 2 * .pi < wall(0) ? 0 : radius(at: angle - 2 * .pi) }

    private func curve(_ path: CGMutablePath, wallAt a: CGFloat, outward: Bool) {
        let (ri, ro) = (inner(a), radius(at: a))
        let mid = point(a - 0.16, (ri + ro) / 2)
        path.addQuadCurve(to: outward ? point(a, ro) : point(a, ri), control: mid)
    }

    /// One chamber as a closed shape.
    public func chamber(_ i: Int) -> CGPath {
        let path = CGMutablePath(), (a, b) = (wall(i), wall(i + 1)), n = 12
        path.move(to: point(a, inner(a)))
        curve(path, wallAt: a, outward: true)
        for k in 1...n { let t = a + (b - a) * CGFloat(k) / CGFloat(n); path.addLine(to: point(t, radius(at: t))) }
        curve(path, wallAt: b, outward: false)
        for k in 1...n { let t = b - (b - a) * CGFloat(k) / CGFloat(n); path.addLine(to: point(t, inner(t))) }
        path.closeSubpath()
        return path
    }

    /// The outer line from the first chamber to the mouth.
    public func outline(from: CGFloat = 0, turns: CGFloat? = nil) -> CGPath {
        let path = CGMutablePath(), end = Self.mouth, start = turns.map { end - $0 * 2 * .pi } ?? wall(0), n = 160
        path.move(to: point(start, radius(at: start)))
        for k in 1...n { let t = start + (end - start) * CGFloat(k) / CGFloat(n); path.addLine(to: point(t, radius(at: t))) }
        return path
    }

    /// The whole filled shell.
    public func body() -> CGPath {
        let path = CGMutablePath(), end = Self.mouth, start = end - 2 * .pi, n = 90
        path.move(to: point(start, radius(at: start)))
        for k in 1...n { let t = start + (end - start) * CGFloat(k) / CGFloat(n); path.addLine(to: point(t, radius(at: t))) }
        path.closeSubpath()
        return path
    }
}
