#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
kit_dir="$(cd "${1:?Pass the embedded-kit directory}" && pwd)"
python="${PYTHON:-python3}"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
app="$stage/Pocket Native Monitor.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" dist
xcrun swiftc -parse-as-library -O -target arm64-apple-macos26.0 Monitor.swift -o "$app/Contents/MacOS/Pocket Native Monitor"
"$python" -m PyInstaller --noconfirm --name worker --distpath "$app/Contents/Resources" --workpath "$stage/work" --specpath "$stage" --add-data "$kit_dir:embedded-kit" engine/worker.py
cp Info.plist "$app/Contents/"
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
ditto "$app" "dist/Pocket Native Monitor.app"
ditto -c -k --keepParent "$app" dist/Pocket-Native-Monitor-macOS-arm64.zip
