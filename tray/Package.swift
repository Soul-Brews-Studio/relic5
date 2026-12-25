// swift-tools-version:5.10
// Ammi: relic5 in the menu bar (docs/TRAY.md). AmmiCore holds everything that can be tested without a screen; the app
// target is the panel, the popup and the drawing.
import PackageDescription

let package = Package(
    name: "Ammi",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "Ammi", targets: ["Ammi"])],
    targets: [
        .target(name: "AmmiCore"),
        .executableTarget(name: "Ammi", dependencies: ["AmmiCore"], linkerSettings: [.linkedFramework("Carbon")]),
        .testTarget(name: "AmmiTests", dependencies: ["AmmiCore", "Ammi"]),
    ]
)
