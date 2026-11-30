import AppKit
import SwiftUI
import Darwin

@MainActor
final class Recorder: ObservableObject {
    @Published var status = "Idle — nothing is being recorded"
    @Published var active = false
    @Published var busy = false
    @Published var hasSession = false
    @Published var consent = false
    @Published var requireEEG = true
    @Published var participant = "P01"
    @Published var taskLabel = "computer-use"
    @Published var streamName = ""
    @Published var python = ""
    @Published var output = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("TelepathicRecordings").path
    @Published var blockedApps = "com.1password.1password\ncom.agilebits.onepassword7\ncom.bitwarden.desktop\ncom.apple.keychainaccess"
    @Published var lastDirectory: URL?
    private var store: SessionStore?
    private var screen: ScreenRecorder?
    private var keyboard: KeyboardRecorder?
    private var eeg: Process?
    private var eegPipe: Pipe?
    private var eegErrorPipe: Pipe?
    private var eegDone: (() -> Void)?
    private var pipeReaders = DispatchGroup()
    private var pendingPause: String?
    private var pendingFailure: Error?
    private var segment = 0
    private var timer: Timer?
    private var startTime: Int64 = 0
    private var tick = 0
    private var observers: [NSObjectProtocol] = []
    private var sessionEEG = true

    init() {
        if FileManager.default.isExecutableFile(atPath: "/opt/homebrew/bin/python3") {
            python = "/opt/homebrew/bin/python3"
        }
        let center = NSWorkspace.shared.notificationCenter
        observers.append(center.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.pause(reason: "system_sleep") }
        })
        observers.append(center.addObserver(forName: NSWorkspace.screensDidSleepNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.pause(reason: "display_sleep") }
        })
        observers.append(center.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.checkPrivacy() }
        })
        observers.append(DistributedNotificationCenter.default().addObserver(forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.pause(reason: "screen_locked") }
        })
    }

    private var frontApp: String { NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "unknown" }
    private var denied: Bool {
        let blocked = Set(blockedApps.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) })
        return secureInputActive() || blocked.contains(frontApp)
    }

    func requestPermissions() {
        _ = CGRequestScreenCaptureAccess()
        _ = CGRequestListenEventAccess()
        status = "Approve Screen Recording and Input Monitoring in System Settings, then reopen this app if requested."
    }

    func start() async {
        guard !busy, !active, consent else { return }
        guard store?.failed != true else {
            status = "This session has a storage error. End it and choose a working save folder before recording again."
            return
        }
        guard !denied else { status = "Close the protected app or secure input field before starting."; return }
        guard CGPreflightScreenCaptureAccess(), CGPreflightListenEventAccess() else {
            status = "Screen Recording and Input Monitoring permissions are required. Use Request permissions."
            return
        }
        busy = true
        pendingPause = nil
        pendingFailure = nil
        status = "Starting — checking storage, EEG, and screen capture…"
        do {
            if store == nil {
                sessionEEG = requireEEG
                let s = try SessionStore(parent: URL(fileURLWithPath: output), metadata: [
                    "participant": participant, "task": taskLabel, "eeg_required": sessionEEG,
                    "eeg_stream_name": streamName, "expected_eeg_channels": 8,
                    "blocked_bundle_ids": blockedApps, "platform": ProcessInfo.processInfo.operatingSystemVersionString,
                    "capture_scope": "main display and system keyboard; explicit recording sessions"
                ])
                store = s; lastDirectory = s.directory; hasSession = true
                s.onFailure = { [weak self, weak s] error in
                    Task { @MainActor in
                        guard let self = self, let s = s, self.store === s else { return }
                        await self.fail(error)
                    }
                }
                startTime = hostNS()
            }
            guard let s = store else { throw RecorderError("Session storage unavailable") }
            let values = try s.directory.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
            guard (values.volumeAvailableCapacityForImportantUsage ?? 0) > 2_000_000_000 else {
                throw RecorderError("At least 2 GB of free disk space is required")
            }
            segment += 1
            let part = segment
            let prefix = String(format: "part-%04d", segment)
            let video = ScreenRecorder(store: s, prefix: prefix)
            video.onFailure = { [weak self] error in
                Task { @MainActor in
                    guard let self = self, self.store === s, self.segment == part else { return }
                    await self.fail(error)
                }
            }
            screen = video
            // The EEG bridge must be launched successfully; stream discovery errors stop the session.
            if sessionEEG { try await startEEG(store: s, prefix: prefix) }
            if let error = pendingFailure { throw error }
            if let reason = pendingPause { throw RecorderError("Startup paused: \(reason). Resume manually.") }
            try await video.start()
            if let error = pendingFailure { throw error }
            // Re-check after asynchronous OS calls, before accepting keyboard events.
            guard pendingPause == nil, !denied else { throw RecorderError("Startup interrupted by privacy, lock, or sleep. Resume manually.") }
            let keys = KeyboardRecorder()
            keys.onFailure = { [weak self] in
                Task { @MainActor in
                    guard let self = self, self.store === s, self.segment == part else { return }
                    await self.fail(RecorderError("Keyboard capture was disabled by macOS"))
                }
            }
            keys.onEvent = { [weak self, weak keys] type, event, received in
                guard let self = self, let keys = keys, self.keyboard === keys, self.active else { return }
                if self.denied { self.checkPrivacy(); return }
                let code = event.getIntegerValueField(.keyboardEventKeycode)
                if type == .keyDown, code == 35,
                   event.flags.contains([.maskControl, .maskShift, .maskCommand]) {
                    self.active = false
                    Task { await self.pause(reason: "emergency_hotkey") }
                    return
                }
                s.log("keyboard.jsonl", ["host_ns": received, "os_event_ns": event.timestamp,
                    "type": type == .keyDown ? "down" : type == .keyUp ? "up" : "modifiers",
                    "key_code": code, "modifier_flags": event.flags.rawValue,
                    "autorepeat": event.getIntegerValueField(.keyboardEventAutorepeat) != 0,
                    "application": self.frontApp, "part": self.segment])
            }
            keyboard = keys
            try keys.start()
            active = true; busy = false
            status = "RECORDING — screen, keyboard\(sessionEEG ? ", eight-channel EEG" : " (EEG disabled)")"
            s.log(clockAnchor().merging(["type": "recording_started", "part": segment]) { _, new in new })
            tick = 0
            timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
                Task { @MainActor in self?.heartbeat() }
            }
        } catch {
            busy = false
            await fail(error)
        }
    }

    private func startEEG(store: SessionStore, prefix: String) async throws {
        guard !python.isEmpty, FileManager.default.isExecutableFile(atPath: python) else {
            throw RecorderError("Choose the Python executable from the EEG virtual environment (see README).")
        }
        guard let bridge = Bundle.main.url(forResource: "eeg_bridge", withExtension: "py") else {
            throw RecorderError("EEG bridge missing. Launch the built .app bundle.")
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        let ready = store.directory.appendingPathComponent("\(prefix)-eeg-ready.json")
        process.arguments = ["-u", bridge.path, "--stream-name", streamName, "--channels", "8", "--ready-file", ready.path]
        let pipe = Pipe(), errors = Pipe()
        process.standardOutput = pipe; process.standardError = errors
        process.terminationHandler = { [weak self] process in
            Task { @MainActor in
                guard let self = self else { return }
                // A graceful stop installs eegDone before sending SIGTERM.
                if let done = self.eegDone { done(); return }
                guard self.eeg === process else { return }
                await self.fail(RecorderError("EEG bridge stopped (exit \(process.terminationStatus)). Read \(prefix)-eeg-stderr.log."))
            }
        }
        try process.run()
        eeg = process; eegPipe = pipe; eegErrorPipe = errors
        let readers = DispatchGroup()
        pipeReaders = readers
        for (source, name) in [(pipe, "\(prefix)-eeg.jsonl"), (errors, "\(prefix)-eeg-stderr.log")] {
            try? source.fileHandleForWriting.close()
            readers.enter()
            DispatchQueue.global(qos: .utility).async {
                defer { try? source.fileHandleForReading.close(); readers.leave() }
                do {
                    while let data = try source.fileHandleForReading.read(upToCount: 65536), !data.isEmpty {
                        store.append(data, to: name)
                    }
                } catch { store.log(["type": "eeg_pipe_error", "message": error.localizedDescription]) }
            }
        }
        let deadline = hostNS() + 20_000_000_000
        while !FileManager.default.fileExists(atPath: ready.path) {
            if let error = pendingFailure { throw error }
            guard process.isRunning else { throw RecorderError("EEG startup failed. Read \(prefix)-eeg-stderr.log.") }
            if let reason = pendingPause { throw RecorderError("Startup paused: \(reason)") }
            guard hostNS() < deadline else { throw RecorderError("EEG startup timed out; no valid eight-channel sample received.") }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
    }

    private func stopEEG() async {
        guard let process = eeg else { return }
        if process.isRunning {
            await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
                eegDone = { continuation.resume() }
                process.terminate()
                // Native library calls should return promptly, but shutdown must be bounded.
                DispatchQueue.global().asyncAfter(deadline: .now() + 3) {
                    if process.isRunning { kill(process.processIdentifier, SIGKILL) }
                }
            }
        }
        eegDone = nil
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            pipeReaders.notify(queue: .global()) { continuation.resume() }
        }
        eeg = nil; eegPipe = nil; eegErrorPipe = nil
    }

    func pause(reason: String = "user_pause") async {
        if busy {
            pendingPause = reason
            active = false
            keyboard?.stop(); keyboard = nil
            screen?.disable()
            return
        }
        guard screen != nil || keyboard != nil || eeg != nil else { return }
        busy = true; active = false
        keyboard?.stop(); keyboard = nil
        timer?.invalidate(); timer = nil
        screen?.disable()
        store?.log(["type": "pause_requested", "reason": reason, "part": segment])
        await stopEEG()
        await screen?.stop(); screen = nil
        store?.log(["type": "paused", "reason": reason, "part": segment])
        store?.sync()
        status = pendingFailure.map { "Error: \($0.localizedDescription)" }
            ?? "Paused — \(reason). Resume manually when ready."
        busy = false
    }

    func finish() async {
        guard !busy else { return }
        await pause(reason: "session_end")
        store?.log(["type": "session_end"])
        store?.finish(state: "closed")
        store = nil; hasSession = false; segment = 0
        status = "Saved locally — nothing is being recorded"
    }

    private func fail(_ error: Error) async {
        store?.log(["type": "error", "message": error.localizedDescription])
        // Persist failure in the current transition rather than scheduling a
        // delayed error that could accidentally pause a later resumed part.
        if busy {
            pendingFailure = error
            pendingPause = "error"
            active = false
            keyboard?.stop(); keyboard = nil
            screen?.disable()
            return
        }
        await pause(reason: "error")
        status = "Error: \(error.localizedDescription)"
    }

    private func checkPrivacy() {
        guard active, denied else { return }
        active = false
        keyboard?.stop(); keyboard = nil
        screen?.disable()
        Task { await pause(reason: "protected_app_or_secure_input") }
    }

    private func heartbeat() {
        guard active else { return }
        checkPrivacy()
        guard active else { return }
        tick += 1
        if tick % 20 == 0 {
            store?.log(clockAnchor().merging(["type": "clock_anchor", "elapsed_ns": hostNS() - startTime]) { _, new in new })
            if let dir = store?.directory,
               let capacity = try? dir.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage,
               capacity < 2_000_000_000 {
                Task { await fail(RecorderError("Disk space fell below 2 GB")) }
            }
        }
        if tick % 4 == 0 { store?.sync() }
    }

    func marker() { if active { store?.log(["type": "marker", "label": taskLabel, "part": segment]) } }
}
