// swift-tools-version: 6.0
// HAPKit — the Sony HAP-Z1ES / HAP-S1 client used by the HAP Revival iPhone app.
// Pure Swift + Foundation + Network, so `swift test` runs on a Mac with no simulator.
import PackageDescription

let package = Package(
    name: "HAPKit",
    defaultLocalization: "en",
    platforms: [.iOS(.v18), .macOS(.v15)],
    products: [
        .library(name: "HAPKit", targets: ["HAPKit"]),
        .executable(name: "hap-smoke", targets: ["hap-smoke"]),
    ],
    targets: [
        .target(
            name: "HAPKit",
            swiftSettings: [.swiftLanguageMode(.v6)]
        ),
        // Read-only live check against a real player or tools/mock_hap.py:
        //   swift run hap-smoke 192.168.1.28
        .executableTarget(
            name: "hap-smoke",
            dependencies: ["HAPKit"],
            swiftSettings: [.swiftLanguageMode(.v6)]
        ),
        .testTarget(
            name: "HAPKitTests",
            dependencies: ["HAPKit"],
            resources: [.copy("Fixtures")],
            swiftSettings: [.swiftLanguageMode(.v6)]
        ),
    ]
)
