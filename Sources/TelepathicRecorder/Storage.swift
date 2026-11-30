import Foundation
import CoreMedia

// ScreenCaptureKit PTS and this clock both use the CoreMedia host clock.
func hostNS() -> Int64 {
    CMTimeConvertScale(CMClockGetTime(CMClockGetHostTimeClock()), timescale: 1_000_000_000,
                       method: .default).value
}

func clockAnchor() -> [String: Any] {
    let before = hostNS()
    let unix = Int64(Date().timeIntervalSince1970 * 1e9)
    let after = hostNS()
    return ["host_ns": before + (after - before) / 2, "unix_ns": unix,
            "uncertainty_ns": after - before]
}

struct RecorderError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
    init(_ message: String) { self.message = message }
}

// File state is lock-protected; configure onFailure before starting producers.
final class SessionStore: @unchecked Sendable {
    let directory: URL
    private let lock = NSRecursiveLock()
    private var files: [String: FileHandle] = [:]
    private var didFail = false
    private var closed = false
    var failed: Bool { lock.lock(); defer { lock.unlock() }; return didFail }
    var onFailure: ((Error) -> Void)?

    init(parent: URL, metadata: [String: Any]) throws {
        let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
        directory = parent.appendingPathComponent("session-\(stamp)-\(UUID().uuidString.prefix(8))")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                               attributes: [.posixPermissions: 0o700])
        let anchor = clockAnchor()
        try writeMetadata(metadata.merging([
            "format_version": 1, "state": "open", "started_utc": stamp,
            "host_clock_ns": anchor["host_ns"]!, "unix_ns": anchor["unix_ns"]!,
            "clock_anchor_uncertainty_ns": anchor["uncertainty_ns"]!,
            "timing": "CoreMedia host clock; callback receipt times are not physical key onset",
            "audio_recorded": false, "keyboard_text_recorded": false
        ]) { _, new in new })
    }

    func writeMetadata(_ data: [String: Any]) throws {
        let bytes = try JSONSerialization.data(withJSONObject: data, options: [.prettyPrinted, .sortedKeys])
        try bytes.write(to: directory.appendingPathComponent("session.json"), options: .atomic)
    }

    func append(_ data: Data, to name: String) {
        lock.lock(); defer { lock.unlock() }
        guard !didFail, !closed else { return }
        do {
            let file: FileHandle
            if let existing = files[name] { file = existing }
            else {
                let url = directory.appendingPathComponent(name)
                guard FileManager.default.createFile(atPath: url.path, contents: nil,
                                                     attributes: [.posixPermissions: 0o600]) else {
                    throw RecorderError("Cannot create \(name)")
                }
                file = try FileHandle(forWritingTo: url)
                files[name] = file
            }
            try file.write(contentsOf: data)
        } catch {
            didFail = true
            onFailure?(error)
        }
    }

    func log(_ fields: [String: Any]) { log("events.jsonl", fields) }

    func log(_ name: String, _ fields: [String: Any]) {
        var row = fields
        if row["host_ns"] == nil { row["host_ns"] = hostNS() }
        do {
            var bytes = try JSONSerialization.data(withJSONObject: row, options: [.sortedKeys])
            bytes.append(10)
            append(bytes, to: name)
        } catch { onFailure?(error) }
    }

    func sync() {
        lock.lock(); defer { lock.unlock() }
        do { for file in files.values { try file.synchronize() } }
        catch { didFail = true; onFailure?(error) }
    }

    func finish(state: String) {
        sync()
        lock.lock(); defer { lock.unlock() }
        closed = true
        for file in files.values { try? file.close() }
        files.removeAll()
        let url = directory.appendingPathComponent("session.json")
        do {
            var meta = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [String: Any]
            meta["state"] = failed ? "storage_error" : state
            meta["ended_host_ns"] = hostNS()
            meta["ended_utc"] = ISO8601DateFormatter().string(from: Date())
            try writeMetadata(meta)
        } catch { onFailure?(error) }
    }
}
