# Telepathic Recorder for Apple Silicon

A local macOS 13+ app for explicitly started sessions of main-display video,
physical keyboard events, and an eight-channel EEG LSL stream. Native Swift,
ScreenCaptureKit, CoreGraphics, and AVFoundation; Python/pylsl handles EEG.

## Typing-only training-data task

Use the source script for focused copy-typing instead of the general computer-use
app. It records eight-channel EEG and keys entered in its own text field, with
prompt/response trial labels. It does not record the screen or background keys.
This collects labeled data; it does not train a model.

```sh
git pull
python3 -m venv .venv
.venv/bin/python -m pip install pylsl
.venv/bin/python typing_training.py --stream-name TelepathicEEG --trials 10
```

Python must include Tkinter (`python3 -c "import tkinter"` checks availability).
Start your existing board-to-LSL outlet first, then press Start to consent. Type
only the displayed sentence and press Enter. Escape or leaving the input field
pauses the task; resume manually and restart the interrupted sentence. Finish
saves the session under `~/TelepathicRecordings/typing-.../`. These files include
entered text and EEG; keep them private. Only completed trials should be used as
training examples. Key timestamps are GUI callback receipt times on the same
macOS host clock as the EEG mapping; the raw Tk event time is retained separately.
They are not measured physical switch-closure times. Prompt UI-idle markers do
not establish physical display onset.

**Clock checks:** the bridge waits for two seconds of valid live data before
arming typing. It discards and counts only the startup buffer before validation,
uses the tightest of seven local-clock mapping brackets, and preserves original
source/receipt timestamps. Mapped times more than 5 ms ahead of receipt, more
than 250 ms behind receipt, or non-monotonic are rejected with a `clock_violation`.
These are configurable engineering acceptance limits, not verified alignment
accuracy. No source timestamps are silently shifted or resampled. Periodic
`clock_quality` records expose the observed lag range.

The previous test's 1.8–2.0-second future timestamps are rejected, not repaired.
The source adapter's sequence origin and actual sample rate still need fixing
in `board_to_lsl.py`; that script is not included here. Physical alignment and
long-term drift must be validated with the real device. The downloadable v0.1.0
app predates these changes; launch the source script above for typing-only work.

```sh
.venv/bin/python inspect_session.py ~/TelepathicRecordings/typing-...
```

## Download

[Download the v0.1.0 Apple Silicon app](https://github.com/Telepathic-Technologies/telepathic-recorder/releases/tag/v0.1.0),
or build from source below. The preview app is ad-hoc signed and not notarized;
macOS may block the downloaded app. Building locally is an alternative.

Recording is off at launch. The app requires your explicit consent and macOS
permissions before capture. This repository and its release contain software
only; they include no personal recordings or training dataset.

See [verification and acceptance limits](VERIFICATION.md). Licensed under [MIT](LICENSE).

## Build and launch

Requires Apple Command Line Tools (`xcode-select --install` if absent).

```sh
git clone https://github.com/Telepathic-Technologies/telepathic-recorder.git
cd telepathic-recorder
sh build-app.sh
open "dist/Telepathic Recorder.app"
```

The script compiles directly with `swiftc`, avoiding Swift Package Manager
manifest-library mismatches in some Command Line Tools installations. It also
uses a local compiler filesystem overlay to hide a duplicate `SwiftBridging`
module map when an upgraded Command Line Tools installation retains both files.
The system installation is not modified. It builds and ad-hoc signs an arm64
app using the default SDK (`SDKROOT` can override it). Keep the bundle in a stable path;
rebuilding or moving it can cause macOS to request permissions again. This is a
local development app, not a notarized installer.

1. In the app, request **Screen Recording** and **Input Monitoring** permissions.
   Enable them for Telepathic Recorder in System Settings → Privacy & Security.
   Reopen the app if macOS requests it. No capture starts on launch.
2. Set the save folder, participant, task, and blocked application IDs. Metadata
   fields are fixed until the session ends.
3. Start your EEG manufacturer's LSL outlet. It must advertise type `EEG`, exactly
   eight numeric channels, and a positive nominal sampling rate. Specify its exact
   stream name if multiple EEG streams are present. Startup waits for one valid
   sample; missing, ambiguous, or incompatible streams fail explicitly.
4. Set the absolute path to a Python interpreter with working `pylsl`. For an
   isolated installation:

   ```sh
   python3 -m venv .venv
   .venv/bin/python -m pip install pylsl
   # If pylsl cannot load its native library, install liblsl from its official
   # distribution and follow pylsl's library-path instructions.
   ```

5. Check the consent box and choose **Start recording**. The window and menu bar
   show recording status. **Control + Shift + Command + P** pauses capture.
   **Resume** starts a new part in the same session; **End session** closes files.
   Quitting normally also finalizes the session. Closing the window leaves the
   menu-bar controls available.

To exercise screen/keyboard capture without hardware, explicitly uncheck the
EEG requirement. Such sessions record `eeg_required: false`; do not present them
as EEG training data.

**Hardware boundary:** this does not open serial ports, configure electrodes,
or send firmware commands. Serial-only boards need a verified serial-to-LSL
adapter that preserves the manufacturer's CRC, sequence, and telemetry checks.
EEG units and electrode labels must be supplied accurately by the outlet.

## Files and timing

Default destination: `~/TelepathicRecordings/session-<UTC>-<random>/`.

| File | Contents |
| --- | --- |
| `session.json` | Participant/task, capture configuration, clock anchor, state |
| `events.jsonl` | Start/pause/resume, markers, clock anchors, errors, video finalization |
| `keyboard.jsonl` | Down/up/modifier events, physical macOS key code, flags, repeat, app bundle ID, part |
| `frames.jsonl` | Encoded frame number, video offset, video host time, original screen host time, receipt time, held-frame flag |
| `part-0001-video-0001.mp4` | H.264 main-display video, 1280 pixels wide, 15 fps target, 3 Mbps target |
| `part-0001-eeg.jsonl` | Stream XML metadata, clock corrections, original and mapped sample times, raw values, discontinuities |
| `part-0001-eeg-ready.json` | First valid EEG sample acknowledgement |
| `part-0001-eeg-stderr.log` | Native-library diagnostics and EEG failures |

`host_ns` is nanoseconds on the Mac's monotonic host clock. CoreMedia host time
and the Python bridge both read `mach_absolute_time`; the bridge calls libSystem
directly because older Python releases have a process-relative monotonic origin.
Keyboard timestamps are captured at callback entry: they are software receipt
times, not measured electrical switch closures. `os_event_ns` is also preserved.

Video is sampled at a target 15 Hz from the latest complete ScreenCaptureKit
image. Static images are repeated to preserve duration and keep rotating files.
Use `source_host_ns` for the original image time and `host_ns`/`video_seconds`
for the encoded timeline. Held frames are explicitly identified; do not mistake
them for new screen observations. Encoding backpressure is logged as drops.
The timer is best effort; files rotate at the first tick after 60 seconds.
Five-second MP4 fragments improve recoverability, but the active file is not
guaranteed recoverable after power loss. Clean stop explicitly ends video at the
pause time. Display/layout changes require ending and starting a new session.

EEG mapping is `(source_lsl_seconds + clock_correction_seconds) * 1e9 + offset`.
The bridge records the offset and correction every five seconds. Original source
timestamps, receipt times, and raw samples remain available for offline drift
fitting. A timestamp discontinuity is flagged; it is not proof of the precise
number of missing hardware samples. LSL cannot remove unknown device buffering.
Do not claim millisecond alignment without physical timing validation.

Pauses have request and completion events. Crop training data to the active
recording intervals; EEG shutdown may retain a short tail after a pause request.
Resume creates a new part and rechecks the EEG connection. Clock anchors provide
UTC context; use the host timeline for alignment within the Mac. Every start
and resume also records a fresh bracketed UTC/host anchor, so wall-clock changes
and time spent asleep can be handled piecewise.

## Operational behavior

- User consent is required at each app launch. No launch agent, hidden recording,
  network upload, clipboard, audio, or automatic data deletion.
- Lock, display sleep, system sleep, protected apps, or detected secure input
  pause capture. Startup interruption also requires a manual restart/resume.
- Secure-input checks run on key callbacks and every 250 ms. App changes trigger
  another check. These protections are best effort: video may show transitions,
  and ordinary fields, browser tabs, notifications, remote sessions, and some
  embedded password managers may contain secrets. Pause before sensitive work.
- Default blocked bundle IDs cover common 1Password/Bitwarden/Keychain apps;
  verify your installed applications' IDs and add your own.
- EEG silence longer than five seconds, bridge termination, keyboard tap disable,
  or video/storage errors pauses capture. A failed storage session cannot resume.
  Stream discovery/mapping calls can add to the time before silence is reported.
- Free space is checked at start and every five seconds; below 2 GB, pause.
  Logs are synchronized once a second. Forced termination can lose recent writes.
- Session directories use owner-only permissions. No application-level encryption
  is implemented; enable FileVault or choose an encrypted destination yourself.
- Budget about 1.35 GB/hour of video at the target bitrate. JSON EEG logs have
  substantially more overhead than packed float32. Measure actual pilot storage,
  CPU, thermal behavior, and battery drain before long recordings.

## Validate and prepare training data

```sh
sh test-native.sh                          # synthetic video + storage, no capture
python3 -m unittest discover -s tests -v
python3 inspect_session.py ~/TelepathicRecordings/session-...
```

Native smoke checks exercise real MP4 encoding, static-frame duration, segment
rotation, permanent file closure, and storage failure. Python tests cover clock
mapping, channel validation, ambiguity rejection, and a real local LSL round
trip using synthetic data. `swift test` is also available with a consistent
SwiftPM installation. The structural audit is read-only and does not establish
physiological signal quality or physical synchronization accuracy.

Run a 30-minute pilot, then a two-hour soak. Check pauses/resume, lock/sleep,
protected-app behavior, disk usage, EOF handling, EEG gaps, video drops, and
signal quality. Use a photodiode/device trigger if physical onset precision
matters. These interactive/hardware checks require your EEG and OS permissions;
synthetic tests cannot substitute for them.

Before training, decide the prediction target and window lengths. Preserve the
raw session, create derived preprocessing outputs separately, exclude pauses,
review private content, and split by session/day. For upcoming-key prediction,
use only EEG and screen observations preceding the target key; avoid adjacent
window leakage across splits. This app records data; it does not establish EEG
decoding performance or train a model.
