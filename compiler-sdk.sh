# Sourced from the project directory. Some upgraded Command Line Tools retain
# the legacy module.modulemap beside bridging.modulemap; both define SwiftBridging.
# Hide only that duplicate through a compiler-local VFS view. Never edit the SDK.
mkdir -p .build
/usr/bin/python3 - "$(xcrun --find swiftc)" "$PWD/.build" <<'PY'
import json
from pathlib import Path
import sys

include = Path(sys.argv[1]).parent.parent / "include" / "swift"
legacy, current = include / "module.modulemap", include / "bridging.modulemap"
build = Path(sys.argv[2])
roots = []
def write_if_changed(path, contents):
    if not path.exists() or path.read_text() != contents:
        path.write_text(contents)

if all(p.exists() and "module SwiftBridging" in p.read_text() for p in (legacy, current)):
    empty = build / "empty-legacy.modulemap"
    write_if_changed(empty, "// Duplicate legacy SwiftBridging declaration hidden for this build only.\n")
    roots.append({"type": "file", "name": str(legacy), "external-contents": str(empty)})
write_if_changed(build / "toolchain-overlay.json", json.dumps({"version": 0, "roots": roots}))
PY
