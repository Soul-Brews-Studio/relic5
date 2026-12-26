import AmmiCore
import AppKit

/// Everything that decides how one picture of Ammi looks. Time is given, never read, so a picture can be made twice.
struct AmmiPose {
    var mood: Mood = .fine
    var months = 17
    var time: Double = 0          // seconds; only `working` and a blink use it
    var progress: Double? = nil   // 0...1 while something runs: that much of the shell is lit
    var gaze = CGPoint.zero       // -1...1, where the eyes look
    var blink = false
    var happy = false             // for a moment after something ended well
}

/// Ammi, a small ammonite: a shell with one chamber a month, and three arms like the letter in relic5's icon. In a box of 64.
enum AmmiDrawing {
    static func draw(_ c: CGContext, size: CGFloat, pose: AmmiPose) {
        c.saveGState()
        defer { c.restoreGState() }
        c.scaleBy(x: size / 64, y: size / 64)
        c.setLineCap(.round)
        c.setLineJoin(.round)
        let asleep = pose.mood == .down || pose.mood == .waiting
        let bob = pose.mood == .working ? CGFloat(sin(pose.time * 3.2)) * 0.9 : 0
        c.translateBy(x: 0, y: bob)
        if pose.happy { c.translateBy(x: 0, y: -2.5) }
        let shell = ShellShape(months: pose.months)
        arms(c, pose, asleep: asleep)
        head(c, pose, asleep: asleep)
        face(c, pose, asleep: asleep)
        paint(shell, c, pose, asleep: asleep)   // over the face: its lip hides one cheek
        badge(c, pose)
    }

    // MARK: parts

    private static func skin(_ asleep: Bool) -> CGColor { asleep ? rgb(0xa9b3c4) : rgb(0xffe3c2) }
    private static func skinShade(_ asleep: Bool) -> CGColor { asleep ? rgb(0x8893a6) : rgb(0xf3b98a) }

    private static func arms(_ c: CGContext, _ pose: AmmiPose, asleep: Bool) {
        let swing = pose.mood == .working ? CGFloat(sin(pose.time * 6)) * 1.6 : 0
        let up: CGFloat = pose.mood == .needsYou ? 1 : 0
        // three arms from the front of the head; the upper one goes up when somebody is needed
        let lines: [(CGPoint, CGPoint, CGPoint)] = asleep
            ? [(p(13, 45), p(9, 47), p(9, 51)), (p(14, 49), p(11, 52), p(12, 55)), (p(18, 51), p(17, 54), p(19, 57))]
            : [(p(13, 41), p(6 - up * 1.5, 40 - up * 5), p(4.5 + up * 5.5, 33 - up * 11 + swing)),
               (p(12, 46), p(6, 47), p(3, 43.5 - swing)),
               (p(14, 50), p(8, 53.5), p(4.5, 52 + swing))]
        for (a, m, b) in lines {
            let path = CGMutablePath()
            path.move(to: a)
            path.addQuadCurve(to: b, control: m)
            c.addPath(path); c.setLineWidth(6.6); c.setStrokeColor(skinShade(asleep)); c.strokePath()
            c.addPath(path); c.setLineWidth(4.4); c.setStrokeColor(skin(asleep)); c.strokePath()
        }
    }

    private static func head(_ c: CGContext, _ pose: AmmiPose, asleep: Bool) {
        let path = CGPath(roundedRect: CGRect(x: 10, y: 33.5, width: 32, height: 21), cornerWidth: 10.5, cornerHeight: 10.5, transform: nil)
        c.addPath(path); c.setFillColor(skin(asleep)); c.fillPath()
        c.addPath(path); c.setLineWidth(1.1); c.setStrokeColor(skinShade(asleep)); c.strokePath()
    }

    private static func paint(_ s: ShellShape, _ c: CGContext, _ pose: AmmiPose, asleep: Bool) {
        c.addPath(s.body()); c.setFillColor(asleep ? rgb(0x3b4352) : rgb(0x123a5c)); c.fillPath()
        let n = s.chambers
        for i in 0..<n {
            let share = Double(i) / Double(n - 1)
            var color = mix(asleep ? 0x4a5364 : 0x1f5f94, asleep ? 0x8b96a9 : 0x7cc4ff, share)
            if pose.mood == .working {
                if let done = pose.progress {
                    color = share <= done ? mix(0x3f8fd0, 0xbfe6ff, share) : mix(0x173a59, 0x2a5f8c, share)
                } else {
                    // a light that runs through the shell once every 2.4 seconds: nobody knows how far it is
                    let at = (pose.time / 2.4).truncatingRemainder(dividingBy: 1) * 1.3
                    color = mix(rgbOf(color), 0xeaf7ff, max(0, 1 - abs(at - share) * 5))
                }
            } else if i == n - 1, !asleep {
                color = rgb(0xbfe6ff)   // this month, still open
            }
            let path = s.chamber(i)
            c.addPath(path); c.setFillColor(color); c.fillPath()
            c.addPath(path); c.setLineWidth(0.9); c.setStrokeColor(asleep ? rgb(0x2b3240) : rgb(0x0d2b45)); c.strokePath()
        }
        c.addPath(s.outline()); c.setLineWidth(1.5); c.setStrokeColor(asleep ? rgb(0x2b3240) : rgb(0x0d2b45)); c.strokePath()
        // light from the upper left
        c.saveGState()
        c.addPath(s.body()); c.clip()
        let shine = CGGradient(colorsSpace: nil, colors: [rgb(0xffffff, 0.34), rgb(0xffffff, 0)] as CFArray, locations: [0, 1])!
        c.drawRadialGradient(shine, startCenter: p(30, 13), startRadius: 0, endCenter: p(30, 13), endRadius: 19, options: [])
        c.restoreGState()
    }

    private static func face(_ c: CGContext, _ pose: AmmiPose, asleep: Bool) {
        let ink = asleep ? rgb(0x39414f) : rgb(0x14202e)
        let (l, r) = (p(17.4, 43), p(27, 43))
        c.setStrokeColor(ink)
        if asleep {   // closed eyes
            for e in [l, r] { arc(c, e, 2.9, up: false, width: 1.7) }
        } else if pose.happy {
            for e in [l, r] { arc(c, p(e.x, e.y + 1.2), 3.1, up: true, width: 2) }
        } else if pose.blink {
            for e in [l, r] { line(c, p(e.x - 3, e.y), p(e.x + 3, e.y), 1.9) }
        } else {
            let wide: CGFloat = pose.mood == .working || pose.mood == .needsYou ? 0.5 : 0
            for e in [l, r] {
                let at = p(e.x + pose.gaze.x * 0.9, e.y + pose.gaze.y * 0.8)
                disc(c, at, 3.7 + wide, ink)
                disc(c, p(at.x + 1.1, at.y - 1.3), 1.35, rgb(0xffffff))
                disc(c, p(at.x - 1.2, at.y + 1.2), 0.65, rgb(0xffffff, 0.75))
            }
        }
        if !asleep {
            for x in [12.8, 31.6] as [CGFloat] {
                c.setFillColor(rgb(0xff8f70, 0.42)); c.fillEllipse(in: CGRect(x: x - 2.1, y: 46.3, width: 4.2, height: 2.6))
            }
        }
        c.setStrokeColor(ink)
        switch pose.mood {
        case .needsYou, .signedOut: disc(c, p(22.2, 48.8), 1.5, ink)                   // "oh!"
        case .down, .waiting: line(c, p(20.5, 49), p(23.9, 49), 1.4)
        default: arc(c, p(22.2, 46.6), pose.happy ? 2.6 : 2, up: false, width: 1.4)     // a smile
        }
    }

    private static func badge(_ c: CGContext, _ pose: AmmiPose) {
        let mark: (String, CGColor)
        switch pose.mood {
        case .needsYou: mark = ("!", rgb(0xf0a24a))
        case .down: mark = ("×", rgb(0xff7b72))
        case .signedOut: mark = ("?", rgb(0xf0a24a))
        default: return
        }
        let at = p(55, 51)
        disc(c, at, 9.2, rgb(0x0f0f14))
        disc(c, at, 7.7, mark.1)
        let s = NSAttributedString(string: mark.0, attributes: [.font: NSFont.systemFont(ofSize: 11.5, weight: .heavy), .foregroundColor: NSColor(cgColor: rgb(0x14110a))!])
        let box = s.size()
        // text is drawn upright in a picture whose y goes down
        c.saveGState()
        c.translateBy(x: at.x, y: at.y); c.scaleBy(x: 1, y: -1)
        let old = NSGraphicsContext.current
        NSGraphicsContext.current = NSGraphicsContext(cgContext: c, flipped: false)
        s.draw(at: CGPoint(x: -box.width / 2, y: -box.height / 2))
        NSGraphicsContext.current = old
        c.restoreGState()
    }

    // MARK: small helpers

    static func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x, y: y) }
    private static func disc(_ c: CGContext, _ at: CGPoint, _ r: CGFloat, _ color: CGColor) {
        c.setFillColor(color); c.fillEllipse(in: CGRect(x: at.x - r, y: at.y - r, width: 2 * r, height: 2 * r))
    }
    private static func line(_ c: CGContext, _ a: CGPoint, _ b: CGPoint, _ w: CGFloat) {
        c.setLineWidth(w); c.move(to: a); c.addLine(to: b); c.strokePath()
    }
    private static func arc(_ c: CGContext, _ at: CGPoint, _ r: CGFloat, up: Bool, width: CGFloat) {
        c.setLineWidth(width)
        c.addArc(center: at, radius: r, startAngle: up ? .pi * 1.1 : .pi * 0.1, endAngle: up ? .pi * 1.9 : .pi * 0.9, clockwise: false)
        c.strokePath()
    }
    static func rgb(_ v: Int, _ a: CGFloat = 1) -> CGColor {
        CGColor(srgbRed: CGFloat(v >> 16 & 255) / 255, green: CGFloat(v >> 8 & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: a)
    }
    private static func rgbOf(_ c: CGColor) -> Int {
        let v = c.components ?? [0, 0, 0]
        return Int(v[0] * 255) << 16 | Int(v[1] * 255) << 8 | Int(v[2] * 255)
    }
    private static func mix(_ a: Int, _ b: Int, _ t: Double) -> CGColor {
        let k = CGFloat(min(max(t, 0), 1))
        func ch(_ s: Int) -> CGFloat { (CGFloat(a >> s & 255) * (1 - k) + CGFloat(b >> s & 255) * k) / 255 }
        return CGColor(srgbRed: ch(16), green: ch(8), blue: ch(0), alpha: 1)
    }
}

/// The sign in the menu bar: the head with two eyes under the shell's spiral, in one colour, so that macOS can tint it. All on
/// whole pixels, for a screen that has only one for a point.
enum MenuGlyph {
    enum Sign: Equatable { case plain, dot, asleep }

    /// `glowing`: in the blue of its shell (orange is a warning's), which is seen on a light and on a dark menu bar. Without it the system colours the sign.
    static func image(_ sign: Sign, points: CGFloat = 18, glowing: Bool = false) -> NSImage {
        let img = NSImage(size: NSSize(width: points, height: points), flipped: true) { _ in
            guard let c = NSGraphicsContext.current?.cgContext else { return false }
            c.scaleBy(x: points / 18, y: points / 18)
            draw(c, sign)
            if glowing { c.setBlendMode(.sourceAtop); c.setFillColor(CGColor(red: 0.16, green: 0.56, blue: 0.96, alpha: 1)); c.fill(CGRect(x: 0, y: 0, width: 18, height: 18)) }
            return true
        }
        img.isTemplate = !glowing
        return img
    }

    /// A spiral of even width: the drawn shell's own would be too small on top at this size.
    private static func spiral(_ at: CGPoint, from: CGFloat, to: CGFloat, turns: CGFloat, end: CGFloat) -> CGPath {
        let path = CGMutablePath(), n = 90
        for k in 0...n {
            let t = CGFloat(k) / CGFloat(n), a = end - (1 - t) * turns * 2 * .pi, r = from + (to - from) * t
            let q = CGPoint(x: at.x + r * cos(a), y: at.y + r * sin(a))
            if k == 0 { path.move(to: q) } else { path.addLine(to: q) }
        }
        return path
    }

    private static func draw(_ c: CGContext, _ sign: Sign) {
        c.setLineCap(.round); c.setLineJoin(.round)
        c.setStrokeColor(.black); c.setFillColor(.black)
        c.addPath(spiral(CGPoint(x: 11, y: 7.4), from: 0.6, to: 6.4, turns: 1.6, end: .pi * 0.5)); c.setLineWidth(1.7); c.strokePath()
        let head = CGPath(roundedRect: CGRect(x: 1, y: 10, width: 11, height: 7), cornerWidth: 3.5, cornerHeight: 3.5, transform: nil)
        c.setBlendMode(.clear); c.addPath(head); c.setLineWidth(1.6); c.strokePath()
        c.setBlendMode(.normal); c.addPath(head); c.fillPath()
        c.setBlendMode(.clear)
        if sign == .asleep {   // an empty head with closed eyes
            c.addPath(CGPath(roundedRect: CGRect(x: 2.4, y: 11.4, width: 8.2, height: 4.2), cornerWidth: 2.1, cornerHeight: 2.1, transform: nil)); c.fillPath()
            c.setBlendMode(.normal)
            for x in [4, 7] as [CGFloat] { c.fill(CGRect(x: x, y: 13, width: 2, height: 1)) }
        } else {
            for x in [4, 7] as [CGFloat] { c.fill(CGRect(x: x, y: 12, width: 2, height: 3)) }
        }
        if sign == .dot {
            c.setBlendMode(.clear); c.fillEllipse(in: CGRect(x: 11, y: 10.4, width: 7.6, height: 7.6))
            c.setBlendMode(.normal); c.fillEllipse(in: CGRect(x: 12.2, y: 11.6, width: 5.2, height: 5.2))
        }
        c.setBlendMode(.normal)
    }
}
