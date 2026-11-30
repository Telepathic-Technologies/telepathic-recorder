import AppKit
import Carbon

final class KeyboardRecorder {
    private var tap: CFMachPort?
    private var source: CFRunLoopSource?
    var onEvent: ((CGEventType, CGEvent, Int64) -> Void)?
    var onFailure: (() -> Void)?

    func start() throws {
        let mask = (1 << CGEventType.keyDown.rawValue) | (1 << CGEventType.keyUp.rawValue)
            | (1 << CGEventType.flagsChanged.rawValue)
        let pointer = Unmanaged.passUnretained(self).toOpaque()
        guard let tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap,
            options: .listenOnly, eventsOfInterest: CGEventMask(mask), callback: { _, type, event, pointer in
                let received = hostNS()
                guard let pointer = pointer else { return Unmanaged.passUnretained(event) }
                let owner = Unmanaged<KeyboardRecorder>.fromOpaque(pointer).takeUnretainedValue()
                if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                    owner.onFailure?()
                } else { owner.onEvent?(type, event, received) }
                return Unmanaged.passUnretained(event)
            }, userInfo: pointer) else {
            throw RecorderError("Keyboard permission unavailable. Enable Input Monitoring for Telepathic Recorder in System Settings, then reopen the app.")
        }
        self.tap = tap
        source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
        CGEvent.tapEnable(tap: tap, enable: true)
    }

    func stop() {
        if let tap = tap { CGEvent.tapEnable(tap: tap, enable: false); CFMachPortInvalidate(tap) }
        if let source = source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
        source = nil; tap = nil
    }
    deinit { stop() }
}

func secureInputActive() -> Bool { IsSecureEventInputEnabled() }
