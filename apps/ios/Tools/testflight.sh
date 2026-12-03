#!/bin/bash
# Archive HAP Revival and upload it to TestFlight, signed by team 983MSKT326 only.
#
#   apps/ios/Tools/testflight.sh
#
# For forks, or a Mac whose Xcode holds the team's Apple ID (automatic signing). The maintainer
# publishes with an App Store Connect API key and manual signing instead: see README.md.
#
# Needs, once: the Apple ID of team 983MSKT326 in Xcode > Settings > Accounts
# (Admin or App Manager role), and an app record in App Store Connect with the
# bundle id us.poulpe.haprevival. The build number is the current time
# (YYYYMMDDHHMM, UTC), so every upload is higher than the last one.
set -euo pipefail
source "$(dirname "$0")/signing_common.sh"

EXPORT_OPTIONS="$IOS_DIR/ExportOptions.plist"
BUILD_NUMBER="$(date -u +%Y%m%d%H%M)"
VERSION="$(sed -n 's/^ *MARKETING_VERSION: *"\{0,1\}\([0-9.]*\)"\{0,1\}.*/\1/p' "$IOS_DIR/project.yml" | head -1)"
WORK="$(mktemp -d /tmp/hap-testflight.XXXXXX)"
trap 'cp -f "$WORK"/*.log /tmp/ 2>/dev/null || true; rm -rf "$WORK"' EXIT

[ "$(/usr/libexec/PlistBuddy -c 'Print :teamID' "$EXPORT_OPTIONS")" = "$TEAM_ID" ] \
  || fail "ExportOptions.plist does not name team $TEAM_ID."

say "Archiving version ${VERSION:-?} build $BUILD_NUMBER for team $TEAM_ID..."
run_xcodebuild "$WORK/hap-archive.log" archive \
  -project "$PROJECT" -scheme "$SCHEME" -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath "$WORK/HAPRevival.xcarchive" \
  -derivedDataPath "$WORK/dd" \
  CURRENT_PROJECT_VERSION="$BUILD_NUMBER" "${SIGNING_ARGS[@]}"
APP="$WORK/HAPRevival.xcarchive/Products/Applications/HAPRevival.app"
[ -d "$APP" ] || fail "The archive has no app in it. Log: /tmp/hap-archive.log"
check_team "$APP"

printf '\nUpload version %s build %s to App Store Connect (TestFlight)? [y/N] ' "${VERSION:-?}" "$BUILD_NUMBER"
read -r answer
[ "$answer" = "y" ] || [ "$answer" = "Y" ] || { say "Not uploaded."; exit 0; }

say "Signing for the App Store and uploading..."
if ! xcodebuild -exportArchive -archivePath "$WORK/HAPRevival.xcarchive" \
    -exportOptionsPlist "$EXPORT_OPTIONS" -exportPath "$WORK/export" \
    -allowProvisioningUpdates >"$WORK/hap-upload.log" 2>&1; then
  grep -E "error" "$WORK/hap-upload.log" | sort -u | head -10 >&2 || true
  if grep -qiE "No suitable application records|app record|Cannot determine the Apple ID" "$WORK/hap-upload.log"; then
    fail "App Store Connect has no app with the bundle id $BUNDLE_ID.
Create it first: https://appstoreconnect.apple.com > Apps > + > New App, platform iOS, bundle id $BUNDLE_ID. Then run this again."
  fi
  if grep -qiE "bundle version must be higher|already been used|redundant binary" "$WORK/hap-upload.log"; then
    fail "App Store Connect already has build $BUILD_NUMBER. Wait a minute and run this again."
  fi
  explain_signing_failure "$WORK/hap-upload.log"
fi
grep -q "$FORBIDDEN_TEAM_ID" "$WORK/hap-upload.log" && fail "Stopped: the export mentions the Personal Team $FORBIDDEN_TEAM_ID."
say "Uploaded build $BUILD_NUMBER. It shows in App Store Connect > TestFlight after Apple's processing (often 10 to 30 minutes)."
