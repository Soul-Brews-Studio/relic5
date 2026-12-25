import CoreGraphics

/// Where the windows go, as plain rectangles (AppKit's: y grows upwards).
public enum Placement {
    /// The panel hangs under its sign in the menu bar and stays on the screen; it grows downwards only.
    public static func panel(size: CGSize, sign: CGRect, screen: CGRect, gap: CGFloat = 6, margin: CGFloat = 8) -> CGRect {
        let h = min(size.height, screen.height - margin - gap)
        let x = min(max(sign.midX - size.width / 2, screen.minX + margin), screen.maxX - margin - size.width)
        return CGRect(x: x, y: screen.maxY - gap - h, width: size.width, height: h)
    }

    /// The popup sits at the top right, left of Chippy's when that one runs, for both come when the hub works.
    public static func popup(size: CGSize, screen: CGRect, besides taken: CGFloat = 0) -> CGRect {
        CGRect(x: screen.maxX - size.width - 24 - taken, y: screen.maxY - size.height - 8, width: size.width, height: size.height)
    }
}
