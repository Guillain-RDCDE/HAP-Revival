#!/bin/bash
# Capture the README screenshots from a simulator, against the demo player.
#   python3 apps/ios/Tools/demo_player.py &      # the mock, with a bigger library
#   apps/ios/Tools/screenshots.sh <simulator-udid> [lang]
set -euo pipefail
SIM=${1:?simulator udid}
LANG_CODE=${2:-en}
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT="$HERE/screenshots"
APP_ID=org.haprevival.remote
mkdir -p "$OUT"
xcrun simctl status_bar "$SIM" override --time "9:41" --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4 || true

shot() {
  local name=$1; shift
  xcrun simctl terminate "$SIM" "$APP_ID" >/dev/null 2>&1 || true
  xcrun simctl launch "$SIM" "$APP_ID" -HAPHost 127.0.0.1 -AppleLanguages "($LANG_CODE)" -AppleLocale "$LANG_CODE" "$@" >/dev/null
  sleep "${WAIT:-7}"
  local suffix=""; [ "$LANG_CODE" != en ] && suffix="-$LANG_CODE"
  xcrun simctl io "$SIM" screenshot "$OUT/$name$suffix.png" >/dev/null
  echo "$OUT/$name$suffix.png"
}

shot 01-home -HAPTab home
shot 02-now-playing -HAPTab home -HAPScreen nowplaying
shot 03-library -HAPTab library
shot 04-album -HAPTab home -HAPScreen album:4
shot 05-search -HAPTab search -HAPScreen search:mi
shot 06-player-settings -HAPTab player
shot 07-artist -HAPTab home -HAPScreen artist:5
shot 08-playlist -HAPTab home -HAPScreen playlist:1
shot 09-sound -HAPTab home -HAPScreen sound
shot 12-playlist-edit -HAPTab home -HAPScreen playlist:1 -HAPEdit
