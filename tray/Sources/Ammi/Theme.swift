import SwiftUI

/// relic5's own dark colours (web/src/index.css) and every size in one place. Dark only: that is how relic5 looks.
enum Theme {
    static let bg = Color(hex: 0x0a0a0f), card = Color(hex: 0x111118), raised = Color(hex: 0x1a1a23), hover = Color(hex: 0x24242f)
    static let line = Color.white.opacity(0.10), lineStrong = Color.white.opacity(0.20)
    static let text = Color(hex: 0xf0f2f7), soft = Color(hex: 0xd6dbe5), muted = Color(hex: 0xaab2c3), faint = Color(hex: 0x9099ac)
    static let accent = Color(hex: 0x64b5f6), onAccent = Color(hex: 0x06121f)
    static let match = Color(hex: 0xf5b73b), ok = Color(hex: 0x6fd6a0), warn = Color(hex: 0xf0a24a), bad = Color(hex: 0xff7b72)
}

enum Size {
    static let panel: CGFloat = 392, pad: CGFloat = 16, gap: CGFloat = 12, inner: CGFloat = 8
    static let radius: CGFloat = 14, button: CGFloat = 44, row: CGFloat = 44
    static let mascot: CGFloat = 92, popup = CGSize(width: 176, height: 188)
}

enum Type {
    static let small = Font.system(size: 12), body = Font.system(size: 14), strong = Font.system(size: 14, weight: .semibold)
    static let title = Font.system(size: 18, weight: .semibold), input = Font.system(size: 16)
    static let number = Font.system(size: 30, weight: .bold, design: .rounded)
}

extension Color {
    init(hex: Int) { self.init(.sRGB, red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255) }
}

/// A card: one level only, never a card in a card.
struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        content
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: Size.radius))
            .overlay(RoundedRectangle(cornerRadius: Size.radius).strokeBorder(Theme.line))
    }
}

/// Buttons of one height. The whole face can be clicked, and the pointer says so.
struct Press: ButtonStyle {
    enum Kind { case primary, plain, quiet }
    var kind: Kind = .plain
    var height = Size.button
    var wide = true
    var tint: Color?   // of a quiet button that has to be seen
    @State private var over = false
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Type.strong)
            .foregroundStyle(!enabled ? Theme.faint : kind == .primary ? Theme.onAccent : kind == .quiet ? (tint ?? (over ? Theme.text : Theme.muted)) : Theme.soft)
            .padding(.horizontal, kind == .quiet ? 6 : 14)
            .frame(maxWidth: wide ? .infinity : nil, minHeight: height)
            .background(face(configuration.isPressed), in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(kind == .quiet ? .clear : !enabled ? Theme.line : kind == .plain ? Theme.lineStrong : .clear))
            .contentShape(RoundedRectangle(cornerRadius: 10))
            .hand($over)
    }

    private func face(_ pressed: Bool) -> Color {
        switch kind {
        case .primary where !enabled, .plain where !enabled: return Theme.raised.opacity(0.6)
        case .primary: return Theme.accent.opacity(pressed ? 0.75 : over ? 0.9 : 1)
        case .plain: return pressed || over ? Theme.hover : Theme.raised
        case .quiet: return pressed || over ? Theme.hover.opacity(0.7) : .clear
        }
    }
}

extension View {
    /// The hand over what can be clicked.
    func hand(_ over: Binding<Bool>) -> some View {
        onHover { inside in
            over.wrappedValue = inside
            if inside { NSCursor.pointingHand.push() } else { NSCursor.pop() }
        }
    }
}
