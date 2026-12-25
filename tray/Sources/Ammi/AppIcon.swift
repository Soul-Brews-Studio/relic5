import AmmiCore
import AppKit

/// The app's icon, drawn by the same code as Ammi itself: make_app.sh turns these files into AppIcon.icns.
@MainActor
enum AppIcon {
    static func write(_ folder: String) {
        try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        for (points, scale) in [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)] {
            let px = points * scale, rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            let g = NSGraphicsContext(bitmapImageRep: rep)!, c = g.cgContext, s = CGFloat(px)
            NSGraphicsContext.current = g
            c.translateBy(x: 0, y: s); c.scaleBy(x: s / 1024, y: -s / 1024)
            let face = CGPath(roundedRect: CGRect(x: 100, y: 100, width: 824, height: 824), cornerWidth: 186, cornerHeight: 186, transform: nil)
            c.addPath(face); c.clip()
            let sky = CGGradient(colorsSpace: nil, colors: [AmmiDrawing.rgb(0x1b2a3f), AmmiDrawing.rgb(0x0a0a0f)] as CFArray, locations: [0, 1])!
            c.drawLinearGradient(sky, start: CGPoint(x: 512, y: 100), end: CGPoint(x: 512, y: 924), options: [])
            c.translateBy(x: 186, y: 200)
            AmmiDrawing.draw(c, size: 650, pose: AmmiPose())
            try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(folder)/icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"))
        }
    }
}
