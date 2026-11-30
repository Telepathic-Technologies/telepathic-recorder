#!/bin/sh
set -eu
cd "$(dirname "$0")"
. ./compiler-sdk.sh
APP="$PWD/dist/Telepathic Recorder.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -swift-version 5 -O -whole-module-optimization -parse-as-library \
    -vfsoverlay "$PWD/.build/toolchain-overlay.json" \
    -Xcc -ivfsoverlay -Xcc "$PWD/.build/toolchain-overlay.json" \
    -target arm64-apple-macosx13.0 Sources/TelepathicRecorder/*.swift \
    -o "$APP/Contents/MacOS/TelepathicRecorder"
cp eeg_bridge.py "$APP/Contents/Resources/eeg_bridge.py"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.telepathic.local-recorder</string>
<key>CFBundleName</key><string>Telepathic Recorder</string>
<key>CFBundleExecutable</key><string>TelepathicRecorder</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSScreenCaptureUsageDescription</key><string>Record your main display during explicitly started EEG research sessions.</string>
<key>NSInputMonitoringUsageDescription</key><string>Record physical key events during explicitly started EEG research sessions.</string>
</dict></plist>
PLIST
codesign --force --deep --sign - "$APP"
printf 'Built: %s\n' "$APP"
