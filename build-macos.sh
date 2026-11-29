#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
kit_dir="$(cd "${1:?Pass the embedded-kit directory}" && pwd)"
python="${PYTHON:-python3}"
identity="${PN_SIGN_IDENTITY:-}"
notary_profile="${PN_NOTARY_PROFILE:-}"
if [[ -n "$identity" || -n "$notary_profile" ]]; then
    if [[ -z "$identity" || -z "$notary_profile" ]]; then
        echo "Set both PN_SIGN_IDENTITY and PN_NOTARY_PROFILE for a notarized build." >&2
        exit 1
    fi
    if ! security find-identity -v -p codesigning | grep -F "Developer ID Application:" | grep -Fq -- "$identity"; then
        echo "No matching Developer ID Application identity in the keychain." >&2
        exit 1
    fi
fi
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
app="$stage/Pocket Native Monitor.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" dist
xcrun swiftc -parse-as-library -O -target arm64-apple-macos26.0 Monitor.swift -o "$app/Contents/MacOS/Pocket Native Monitor"
"$python" -m PyInstaller --noconfirm --name worker --distpath "$app/Contents/Resources" --workpath "$stage/work" --specpath "$stage" --add-data "$kit_dir:embedded-kit" engine/worker.py
cp Info.plist "$app/Contents/"
if [[ -n "$identity" ]]; then
    worker="$app/Contents/Resources/worker"
    while IFS= read -r -d '' binary; do
        if file -b "$binary" | grep -q 'Mach-O'; then
            codesign --force --sign "$identity" --timestamp --options runtime "$binary"
        fi
    done < <(find "$worker" -type f -print0)
    while IFS= read -r -d '' framework; do
        codesign --force --sign "$identity" --timestamp --options runtime "$framework"
    done < <(find "$worker" -depth -type d -name '*.framework' -print0)
    codesign --force --sign "$identity" --timestamp --options runtime "$app"
    codesign --verify --deep --strict "$app"

    submission="$stage/notary-submission.zip"
    ditto -c -k --keepParent "$app" "$submission"
    xcrun notarytool submit "$submission" --keychain-profile "$notary_profile" --wait
    xcrun stapler staple "$app"
    xcrun stapler validate "$app"
    syspolicy_check distribution "$app"
else
    codesign --force --deep --sign - "$app"
fi
codesign --verify --deep --strict "$app"
ditto "$app" "dist/Pocket Native Monitor.app"
ditto -c -k --keepParent "$app" dist/Pocket-Native-Monitor-macOS-arm64.zip
