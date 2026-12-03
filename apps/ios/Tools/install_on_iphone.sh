#!/bin/bash
# Build, sign (team 983MSKT326 only), install and launch HAP Revival on an
# iPhone plugged into this Mac by cable. No App Store, no TestFlight.
#
#   apps/ios/Tools/install_on_iphone.sh
#
# Before the first run: Xcode > Settings > Accounts holds the Apple ID of team
# 983MSKT326; the iPhone is plugged in, unlocked, "Trust This Computer" accepted,
# and Developer Mode is on (Settings > Privacy & Security > Developer Mode).
set -euo pipefail
source "$(dirname "$0")/signing_common.sh"

WORK="$(mktemp -d /tmp/hap-iphone.XXXXXX)"
# The build (several hundred MB) goes when the script ends; the log is kept.
trap 'cp -f "$WORK/build.log" /tmp/hap-iphone-last-build.log 2>/dev/null || true; rm -rf "$WORK"' EXIT

say "Looking for the iPhone..."
xcrun devicectl list devices --json-output "$WORK/devices.json" >/dev/null 2>&1 \
  || fail "Could not list devices (xcrun devicectl). Is Xcode installed and opened once?"
# One line: identifier<TAB>udid<TAB>name<TAB>pairing<TAB>developerMode
INFO="$(/usr/bin/python3 - "$WORK/devices.json" <<'PY'
import json, sys
def pick(d, new, old, key):
    # devicectl moved these fields under "properties"; read both spellings.
    for value in (d.get("properties", {}).get(new, {}).get(key), d.get(old, {}).get(key)):
        if value is not None:
            return value
    return None
devices = json.load(open(sys.argv[1])).get("result", {}).get("devices", [])
for d in devices:
    hw = lambda k: pick(d, "hardware", "hardwareProperties", k)
    if hw("platform") != "iOS" or hw("reality") != "physical" or hw("deviceType") != "iPhone":
        continue  # simulators are "simulated": never install there
    dev = str(d.get("deviceProperties", {}).get("developerModeStatus")
              or d.get("properties", {}).get("state", {}).get("developerModeStatus") or "-")
    print(d.get("identifier", "-"), hw("udid") or "-", d.get("deviceProperties", {}).get("name") or "iPhone",
          pick(d, "connection", "connectionProperties", "pairingState") or "-", dev, sep="\t")
    break
PY
)" || true
IFS=$'\t' read -r DEVICE_ID UDID NAME PAIRING DEVMODE <<<"$INFO" || true
[ -n "${DEVICE_ID:-}" ] || fail "No iPhone found.
Plug the iPhone into this Mac with a cable, unlock it, and tap Trust when it asks \"Trust This Computer?\" (then enter its passcode).
Then run this script again."
[ "$PAIRING" = "paired" ] || fail "The iPhone ($NAME) is not paired with this Mac yet.
Unlock it, tap Trust on \"Trust This Computer?\" and enter its passcode, then run this script again."
[ "$DEVMODE" = "disabled" ] && fail "Developer Mode is off on the iPhone ($NAME).
On the iPhone: Settings > Privacy & Security > Developer Mode > On, restart when asked, then confirm Turn On after the restart.
(If Developer Mode is not in the list, run this script once more: it appears after Xcode has seen the iPhone.)"
say "Found $NAME ($UDID)."

say "Building and signing for team $TEAM_ID (the first time takes a few minutes)..."
run_xcodebuild "$WORK/build.log" build \
  -project "$PROJECT" -scheme "$SCHEME" -configuration Debug \
  -destination "platform=iOS,id=$UDID" \
  -derivedDataPath "$WORK/dd" \
  -allowProvisioningDeviceRegistration "${SIGNING_ARGS[@]}"
APP="$WORK/dd/Build/Products/Debug-iphoneos/HAPRevival.app"
[ -d "$APP" ] || fail "The build finished but no app was found. Log: $WORK/build.log"
check_team "$APP"

say "Installing on $NAME..."
xcrun devicectl device install app --device "$DEVICE_ID" "$APP" \
  || fail "Installing failed. Keep the iPhone unlocked and connected, then run this script again."

say "Launching..."
if ! xcrun devicectl device process launch --device "$DEVICE_ID" "$BUNDLE_ID"; then
  fail "Installed, but the iPhone refused to open it. Unlock the iPhone and open HAP Revival from the Home Screen.
If it says \"Untrusted Developer\": Settings > General > VPN & Device Management > the developer app > Trust."
fi
say "Done. On first launch, tap Allow when iOS asks about devices on your local network."
