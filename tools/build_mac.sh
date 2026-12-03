#!/bin/sh
# Build "HAP Manager.app" — HAP Manager for macOS (Apple silicon), windowed.
#
#     sh tools/build_mac.sh                 # unsigned
#     HAP_CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)" sh tools/build_mac.sh
#
# Needs a Python 3.10+ with Tk (python.org's, or Homebrew's python@3.x plus
# python-tk@3.x) and PyInstaller + pysmb in it: PYTHON=/path/to/python overrides
# the default `python3`. The bundle's settings (Info.plist with the Local Network
# sentence, the data files) live in tools/HAPManager.spec, shared with Windows.
#
# With HAP_CODESIGN_IDENTITY set, every binary is signed with the hardened
# runtime and a secure timestamp, as notarization requires. Notarizing is a
# separate step that needs an Apple ID (xcrun notarytool submit ... --wait, then
# xcrun stapler staple "dist/HAP Manager.app").
set -eu

PYTHON="${PYTHON:-python3}"
TOOLS="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

"$PYTHON" -c "import tkinter, PyInstaller, smb" || {
    echo "This Python lacks Tk, PyInstaller or pysmb: $PYTHON" >&2
    exit 1
}

# The app icon, from the web remote's 512 px vinyl.
ICONSET="$WORK/HAPManager.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
    sips -z $size $size "$TOOLS/pwa/icon-512.png" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    if [ $double -le 512 ]; then
        sips -z $double $double "$TOOLS/pwa/icon-512.png" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
    fi
done
cp "$TOOLS/pwa/icon-512.png" "$ICONSET/icon_512x512@2x.png"
iconutil -c icns "$ICONSET" -o "$WORK/HAPManager.icns"
export HAP_ICNS="$WORK/HAPManager.icns"

"$PYTHON" -m PyInstaller --noconfirm --workpath "$WORK/build" "$TOOLS/HAPManager.spec"

APP="dist/HAP Manager.app"
if [ -n "${HAP_CODESIGN_IDENTITY:-}" ]; then
    # PyInstaller signed the pieces; sign the bundle as a whole, hardened, timestamped.
    codesign --force --deep --options runtime --timestamp \
        --sign "$HAP_CODESIGN_IDENTITY" "$APP"
    codesign --verify --deep --strict --verbose=2 "$APP"
fi
"$APP/Contents/MacOS/HAP Manager" --selftest || [ $? -eq 1 ]
echo "Done -> $APP"
