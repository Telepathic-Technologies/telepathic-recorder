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

## Typing-only source update — December 1, 2026

Added a focused copy-typing task with EEG, trial labels, local input events, and
manual pause/resume. No screen/global keyboard capture is used by this script.
The idle task window was visually checked; no recording was started during QA.

Fifteen Python tests passed, including two actual local LSL integrations: valid
synthetic input becomes ready only after clock validation, while a synthetic
stream timestamped 1.9 seconds ahead exits with a clock violation and never
becomes ready. Focused-input scoping and Return key trial boundaries are covered.
The updated audit flags all 36,020 future-dated samples in the supplied run.
No private session files or measurements are included in this source update.

These changes reject invalid timing, preserve original timestamps, and tighten
local-clock anchoring. They do not repair the unavailable board-to-LSL adapter
or establish physical EEG-to-key alignment. v0.1.0 binaries are unchanged; use
`typing_training.py` from current source for the typing-only task.
