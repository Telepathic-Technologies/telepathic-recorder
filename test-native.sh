#!/bin/sh
set -eu
cd "$(dirname "$0")"
. ./compiler-sdk.sh
mkdir -p .build
swiftc -swift-version 5 -parse-as-library \
    -vfsoverlay "$PWD/.build/toolchain-overlay.json" \
    -Xcc -ivfsoverlay -Xcc "$PWD/.build/toolchain-overlay.json" \
    -target arm64-apple-macosx13.0 \
    Sources/TelepathicRecorder/Storage.swift Sources/TelepathicRecorder/Screen.swift \
    smoke/Smoke.swift -o .build/native-smoke
.build/native-smoke
