#!/bin/bash
# Build HAP Revival as "Designed for iPhone" for this Apple-silicon Mac, sign it
# with team 983MSKT326 only, and open it. It then talks to the player over the LAN
# like the iPhone app does.
#
#   apps/ios/Tools/run_on_mac.sh                 # the saved player, or the connect screen
#   apps/ios/Tools/run_on_mac.sh -HAPHost <ip>   # extra arguments go to the app
#   apps/ios/Tools/run_on_mac.sh --clean         # delete the build folder and stop
#
# Before the first run: Xcode > Settings > Accounts holds the Apple ID of team
# 983MSKT326. The first build registers this Mac in the team's devices.
set -euo pipefail
source "$(dirname "$0")/signing_common.sh"

BUILD_DIR="${TMPDIR:-/tmp}/hap-revival-mac"   # kept between runs: the app runs from here
if [ "${1:-}" = "--clean" ]; then rm -rf "$BUILD_DIR"; say "Removed $BUILD_DIR."; exit 0; fi
[ "$(uname -m)" = "arm64" ] || fail "iPhone apps run only on a Mac with Apple silicon."
mkdir -p "$BUILD_DIR"

say "Building for this Mac (Designed for iPhone), signed by team $TEAM_ID..."
pkill -x HAPRevival 2>/dev/null || true
run_xcodebuild "$BUILD_DIR/build.log" build \
  -project "$PROJECT" -scheme "$SCHEME" -configuration Debug \
  -destination 'platform=macOS,arch=arm64,variant=Designed for iPhone' \
  -derivedDataPath "$BUILD_DIR/dd" \
  -allowProvisioningDeviceRegistration "${SIGNING_ARGS[@]}"
APP="$BUILD_DIR/dd/Build/Products/Debug-iphoneos/HAPRevival.app"
[ -d "$APP" ] || fail "The build finished but no app was found. Log: $BUILD_DIR/build.log"
check_team "$APP"

say "Opening HAP Revival..."
open -n "$APP" --args "$@"
say "On first launch macOS asks whether HAP Revival may find devices on your local network: click Allow.
Said no by mistake? System Settings > Privacy & Security > Local Network > HAP Revival: on.
Remove the build later with: $0 --clean"
