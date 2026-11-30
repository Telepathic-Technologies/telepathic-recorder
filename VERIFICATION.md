# Public preview verification

Version: 0.1.0. Tested on Apple Silicon with macOS 15.3.1 and Swift 6.1.2.
EEG integration tests used pylsl 1.17.6 / liblsl 118 with synthetic data.

- Native application build and ad-hoc code-signature verification passed.
- Native smoke checks passed: cross-language host clock alignment, session
  logging, permanent log closure, storage errors, H.264 encoding and playback,
  static-frame duration, and segment rotation.
- Eight Python tests passed, including a local synthetic eight-channel LSL
  round trip, invalid channel/sample rejection, ambiguous stream rejection,
  timestamp mapping, and session audit checks.
- The app was opened in its idle state with consent unchecked and recording
  disabled. No personal screen, keyboard, or EEG recording was collected.
- Independent source review covered startup cancellation, failed-storage
  recovery, pipe draining, static-video duration, and shutdown behavior.

Real hardware acquisition, macOS permission transitions, lock/sleep behavior,
signal quality, physical timing, and long-duration performance still need
interactive acceptance testing. Synthetic checks do not establish decoding
accuracy or millisecond synchronization. This is an experimental local recorder.

The build scripts use a compiler-local VFS overlay when an upgraded Apple
Command Line Tools installation retains duplicate SwiftBridging module maps.
They do not modify the SDK or system files.
