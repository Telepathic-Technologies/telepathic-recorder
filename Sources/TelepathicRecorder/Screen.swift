import AppKit
import AVFoundation
import ScreenCaptureKit

// All writer state is confined to queue. Stop drains it before closing files.
final class ScreenRecorder: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    private let queue = DispatchQueue(label: "telepathic.video")
    private let store: SessionStore
    private let prefix: String
    private var stream: SCStream?
    private var writer: AVAssetWriter?
    private var input: AVAssetWriterInput?
    private var firstPTS: CMTime = .invalid
    private var index = 0
    private var frame = 0
    private var width = 1280
    private var height = 800
    private var accepting = true
    private let group = DispatchGroup()
    private var cadence: DispatchSourceTimer?
    private var latestSample: CMSampleBuffer?
    private var latestReceived: Int64 = 0
    private var previousSourcePTS: CMTime = .invalid
    private var stoppedAt: CMTime?
    private let segmentDuration: Double
    var onFailure: ((Error) -> Void)?

    init(store: SessionStore, prefix: String, segmentDuration: Double = 60) {
        self.store = store; self.prefix = prefix; self.segmentDuration = segmentDuration
    }

    func start() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
            throw RecorderError("Main display is unavailable")
        }
        height = max(2, Int(Double(display.height) / Double(display.width) * Double(width)) / 2 * 2)
        let config = SCStreamConfiguration()
        config.width = width; config.height = height
        config.minimumFrameInterval = CMTime(value: 1, timescale: 15)
        config.queueDepth = 5
        config.showsCursor = true
        config.capturesAudio = false
        config.pixelFormat = kCVPixelFormatType_32BGRA
        let filter = SCContentFilter(display: display, excludingWindows: [])
        let s = SCStream(filter: filter, configuration: config, delegate: self)
        stream = s
        try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        store.log(["type": "display", "display_id": display.displayID,
                   "width": width, "height": height, "max_fps": 15, "segment_seconds": 60])
        try await s.startCapture()
        queue.async { self.beginCadence() }
    }

    private func beginCadence() {
        guard accepting, cadence == nil else { return }
        let began = hostNS()
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now(), repeating: 1.0 / 15.0, leeway: .milliseconds(3))
        timer.setEventHandler { [weak self] in
            guard let self = self, self.accepting else { return }
            guard let sample = self.latestSample else {
                if hostNS() - began > 10_000_000_000 {
                    self.accepting = false
                    self.onFailure?(RecorderError("Screen capture produced no image for ten seconds"))
                }
                return
            }
            self.writeFrame(sample, at: CMTime(value: hostNS(), timescale: 1_000_000_000))
        }
        cadence = timer
        timer.resume()
    }

    func disable() {
        queue.sync {
            accepting = false
            if stoppedAt == nil { stoppedAt = CMTime(value: hostNS(), timescale: 1_000_000_000) }
            cadence?.cancel(); cadence = nil
        }
    }

    func stop() async {
        disable()
        if let stream = stream {
            do { try await stream.stopCapture() }
            catch { store.log(["type": "screen_stop_error", "message": error.localizedDescription]) }
            try? stream.removeStreamOutput(self, type: .screen)
            self.stream = nil
        }
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            queue.async {
                self.closeSegment(at: self.stoppedAt ?? CMTime(value: hostNS(), timescale: 1_000_000_000))
                self.latestSample = nil
                self.group.notify(queue: self.queue) { continuation.resume() }
            }
        }
    }

    private func closeSegment(at end: CMTime) {
        guard let w = writer, let i = input else { return }
        writer = nil; input = nil
        w.endSession(atSourceTime: end)
        i.markAsFinished()
        group.enter()
        w.finishWriting {
            self.store.log(["type": "video_finalized", "file": w.outputURL.lastPathComponent,
                            "status": w.status.rawValue,
                            "error": w.error?.localizedDescription ?? ""])
            if w.status != .completed { self.onFailure?(w.error ?? RecorderError("Video finalization failed")) }
            self.group.leave()
        }
    }

    private func openSegment(at pts: CMTime) throws {
        index += 1; frame = 0; firstPTS = pts
        let name = String(format: "%@-video-%04d.mp4", prefix, index)
        let w = try AVAssetWriter(outputURL: store.directory.appendingPathComponent(name), fileType: .mp4)
        w.movieFragmentInterval = CMTime(value: 5, timescale: 1)
        let i = AVAssetWriterInput(mediaType: .video, outputSettings: [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: width, AVVideoHeightKey: height,
            AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 3_000_000,
                                               AVVideoMaxKeyFrameIntervalKey: 30]
        ])
        i.expectsMediaDataInRealTime = true
        guard w.canAdd(i) else { throw RecorderError("Cannot configure video encoder") }
        w.add(i)
        guard w.startWriting() else { throw w.error ?? RecorderError("Cannot start video writer") }
        w.startSession(atSourceTime: pts)
        writer = w; input = i
        store.log(["type": "video_started", "file": name,
                   "first_pts_ns": CMTimeConvertScale(pts, timescale: 1_000_000_000, method: .default).value])
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard accepting, type == .screen, sample.isValid,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
              let raw = attachments.first?[.status] as? Int,
              raw == SCFrameStatus.complete.rawValue else { return }
        receiveCompleteFrame(sample, receivedNS: hostNS())
    }

    func receiveCompleteFrame(_ sample: CMSampleBuffer, receivedNS: Int64) {
        queue.async {
            guard self.accepting else { return }
            self.latestSample = sample
            self.latestReceived = receivedNS
            if self.cadence == nil { self.beginCadence() }
        }
    }

    // Replay the most recent source image at 15 Hz so static screens preserve
    // duration and rotation. Preserve its source PTS separately from video PTS.
    private func writeFrame(_ sample: CMSampleBuffer, at pts: CMTime) {
        guard pts.isValid, pts.isNumeric else { return }
        do {
            if writer != nil && CMTimeGetSeconds(pts - firstPTS) >= segmentDuration { closeSegment(at: pts) }
            if writer == nil { try openSegment(at: pts) }
            guard let i = input, let w = writer else { return }
            guard i.isReadyForMoreMediaData else {
                store.log(["type": "video_frame_dropped", "reason": "encoder_backpressure", "pts_seconds": pts.seconds])
                return
            }
            var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 15), presentationTimeStamp: pts,
                                            decodeTimeStamp: .invalid)
            var retimed: CMSampleBuffer?
            let result = CMSampleBufferCreateCopyWithNewTiming(allocator: kCFAllocatorDefault,
                sampleBuffer: sample, sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleBufferOut: &retimed)
            guard result == noErr, let retimed = retimed else { throw RecorderError("Cannot timestamp video frame: \(result)") }
            guard i.append(retimed) else { throw w.error ?? RecorderError("Video append failed") }
            store.log("frames.jsonl", ["file": w.outputURL.lastPathComponent, "frame": frame,
                "host_ns": CMTimeConvertScale(pts, timescale: 1_000_000_000, method: .default).value,
                "source_host_ns": CMTimeConvertScale(sample.presentationTimeStamp, timescale: 1_000_000_000, method: .default).value,
                "received_host_ns": latestReceived, "held_source_frame": sample.presentationTimeStamp == previousSourcePTS,
                "video_seconds": CMTimeGetSeconds(pts - firstPTS)])
            previousSourcePTS = sample.presentationTimeStamp
            frame += 1
        } catch { accepting = false; onFailure?(error) }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) { onFailure?(error) }
}
