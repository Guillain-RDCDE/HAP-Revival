# Shared by install_on_iphone.sh, run_on_mac.sh and testflight.sh (sourced, not run).
# These scripts use AUTOMATIC signing through an Apple ID signed in to Xcode: the way for forks.
# The maintainer publishes with an App Store Connect API key and manual signing instead (see README.md,
# "How the maintainer publishes"); that script and its key are kept outside the repository.
# Signing uses ONE team only: the paid team below. Nothing here ever falls back
# to a free "Personal Team".

TEAM_ID="983MSKT326"
FORBIDDEN_TEAM_ID="2JKFYRW68X"   # the free Personal Team: never sign with it
BUNDLE_ID="us.poulpe.haprevival"
IOS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="$IOS_DIR/HAPRevival.xcodeproj"
SCHEME="HAPRevival"

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# Explain a failed xcodebuild log in plain words, then stop.
explain_signing_failure() {
  local log="$1"
  if grep -q "$FORBIDDEN_TEAM_ID" "$log"; then
    fail "Stopped: the build tried to use the Personal Team $FORBIDDEN_TEAM_ID. Only team $TEAM_ID may sign this app."
  fi
  if grep -q "No Account for Team" "$log"; then
    fail "Xcode has no account for team $TEAM_ID.
Open Xcode > Settings > Accounts, click +, choose Apple ID and sign in with the Apple ID of the paid team $TEAM_ID.
Then run this script again. (The maintainer publishes with an App Store Connect API key instead: see README.md.)"
  fi
  if grep -qiE "No signing certificate|doesn't include signing certificate|no valid signing identit" "$log"; then
    fail "No certificate for team $TEAM_ID on this Mac.
Open Xcode > Settings > Accounts, select the Apple ID, select team $TEAM_ID, click Manage Certificates..., then + and
Apple Development (to run on the iPhone or the Mac) or Apple Distribution (for TestFlight). Then run this script again."
  fi
  if grep -qiE "does not have permission|not a member of|agreement has (been updated|expired)|Program License Agreement" "$log"; then
    fail "The Apple ID in Xcode is not allowed to do this for team $TEAM_ID (role too low, or a new agreement to accept).
Check https://developer.apple.com/account: accept any pending agreement, and make sure the Apple ID is Admin or Account Holder."
  fi
  if grep -qiE "No profiles for|provisioning profile" "$log"; then
    fail "Xcode could not make a provisioning profile for $BUNDLE_ID in team $TEAM_ID.
Usually the account is missing in Xcode > Settings > Accounts, or the device is not connected."
  fi
  fail "The build failed. The errors are listed above."
}

# Run xcodebuild, keeping its log; explain the failure if there is one.
run_xcodebuild() {
  local log="$1"; shift
  if ! xcodebuild "$@" >"$log" 2>&1; then
    grep -E "error:" "$log" | sort -u | head -10 >&2 || true
    explain_signing_failure "$log"
  fi
  if grep -q "$FORBIDDEN_TEAM_ID" "$log"; then
    fail "Stopped: the build mentions the Personal Team $FORBIDDEN_TEAM_ID. Only team $TEAM_ID may sign this app."
  fi
}

# Make sure an app or archive was signed by team $TEAM_ID and nothing else.
check_team() {
  local app="$1" team
  team="$(codesign -dv --verbose=2 "$app" 2>&1 | sed -n 's/^TeamIdentifier=//p')"
  [ "$team" = "$TEAM_ID" ] || fail "Stopped: $app is signed by team '${team:-none}', not $TEAM_ID."
}

# The settings every signed build gets, so nothing in Xcode's UI can change the team.
SIGNING_ARGS=(DEVELOPMENT_TEAM="$TEAM_ID" CODE_SIGN_STYLE=Automatic -allowProvisioningUpdates)
