// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TelepathicRecorder",
    platforms: [.macOS(.v13)],
    products: [.executable(name: "TelepathicRecorder", targets: ["TelepathicRecorder"])],
    targets: [
        .executableTarget(name: "TelepathicRecorder"),
        .testTarget(name: "TelepathicRecorderTests", dependencies: ["TelepathicRecorder"], path: "tests/TelepathicRecorderTests")
    ]
)
