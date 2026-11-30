// Synthetic frames and temporary files only. Never requests capture permissions.
import Foundation
import AVFoundation

@main struct Smoke {
    static func main() async throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: parent) }
        let store = try SessionStore(parent: parent, metadata: ["participant": "synthetic"])
        let before = hostNS()
        let probe = Process()
        probe.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        probe.arguments = ["-c", "import eeg_bridge; print(eeg_bridge.host_ns())"]
        let clockPipe = Pipe()
        probe.standardOutput = clockPipe
        try probe.run()
        let clockData = clockPipe.fileHandleForReading.readDataToEndOfFile()
        probe.waitUntilExit()
        let pythonClock = Int64(String(data: clockData, encoding: .utf8)!.trimmingCharacters(in: .whitespacesAndNewlines))!
        precondition(pythonClock >= before && pythonClock <= hostNS(), "Native/Python host clock origins differ")
        store.log(["type": "test_marker"])
        let video = ScreenRecorder(store: store, prefix: "synthetic", segmentDuration: 0.35)
        var buffer: CVPixelBuffer?
        let result = CVPixelBufferCreate(kCFAllocatorDefault, 1280, 800, kCVPixelFormatType_32BGRA,
            [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &buffer)
        guard result == kCVReturnSuccess, let buffer = buffer else { throw RecorderError("Synthetic buffer failed") }
        CVPixelBufferLockBaseAddress(buffer, [])
        if let base = CVPixelBufferGetBaseAddress(buffer) {
            memset(base, 0, CVPixelBufferGetBytesPerRow(buffer) * CVPixelBufferGetHeight(buffer))
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])
        var format: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: buffer, formatDescriptionOut: &format)
        var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 15),
            presentationTimeStamp: CMTime(value: hostNS(), timescale: 1_000_000_000), decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: buffer,
            formatDescription: format!, sampleTiming: &timing, sampleBufferOut: &sample)
        video.receiveCompleteFrame(sample!, receivedNS: hostNS())
        try await Task.sleep(nanoseconds: 1_200_000_000)
        await video.stop()
        store.finish(state: "closed")
        let frames = try String(contentsOf: store.directory.appendingPathComponent("frames.jsonl"), encoding: .utf8)
            .split(separator: "\n").map { try JSONSerialization.jsonObject(with: Data($0.utf8)) as! [String: Any] }
        precondition(frames.count >= 5, "Synthetic video must contain held frames")
        precondition(frames.contains { $0["held_source_frame"] as? Bool == true })
        let files = Set(frames.compactMap { $0["file"] as? String })
        precondition(files.count >= 2, "A static screen must still rotate video segments")
        var duration = 0.0
        for name in files {
            let asset = AVURLAsset(url: store.directory.appendingPathComponent(name))
            let time = try await asset.load(.duration)
            precondition(time.seconds > 0, "Video must be playable")
            duration += time.seconds
        }
        precondition(duration >= 0.9, "Static-screen duration was lost")
        let events = try Data(contentsOf: store.directory.appendingPathComponent("events.jsonl"))
        store.log(["type": "late_callback"])
        let afterLateCallback = try Data(contentsOf: store.directory.appendingPathComponent("events.jsonl"))
        precondition(afterLateCallback == events,
                     "Late append must not truncate or reopen closed logs")
        precondition(hostNS() >= before)
        let broken = try SessionStore(parent: parent, metadata: [:])
        broken.append(Data([0]), to: "missing/file.jsonl")
        precondition(broken.failed)
        broken.finish(state: "closed")
        print("PASS: host clock, session logging, permanent close, storage failure, synthetic video encoding, static duration, segment rotation (\(frames.count) frames; \(files.count) files)")
    }
}
