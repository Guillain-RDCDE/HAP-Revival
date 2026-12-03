#!/bin/bash
# App Store screenshots, from the built-in demo player (no HAP, no mock, no network).
#   Tools/store_screenshots.sh <simulator-udid> <out-dir> [lang ...]     (default: fr en de es it ja)
# The app must already be installed on the simulator. Writes <out-dir>/<lang>/NN-name.png.
set -euo pipefail
SIM=${1:?simulator udid}
OUT=${2:?output folder}
shift 2
LANGS=("$@")
[ ${#LANGS[@]} -eq 0 ] && LANGS=(fr en de es it ja)
APP_ID=us.poulpe.haprevival
xcrun simctl status_bar "$SIM" override --time "9:41" --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4 || true

shot() {
  local lang=$1 name=$2 wait=$3; shift 3
  local locale=$lang; case $lang in fr) locale=fr_FR;; en) locale=en_US;; de) locale=de_DE;; es) locale=es_ES;; it) locale=it_IT;; ja) locale=ja_JP;; esac
  xcrun simctl terminate "$SIM" "$APP_ID" >/dev/null 2>&1 || true
  xcrun simctl launch "$SIM" "$APP_ID" -HAPHideDemoBar -HAPNoUpdateCheck -AppleLanguages "($lang)" -AppleLocale "$locale" "$@" >/dev/null
  sleep "$wait"
  mkdir -p "$OUT/$lang"
  xcrun simctl io "$SIM" screenshot "$OUT/$lang/$name.png" >/dev/null 2>&1
  echo "$OUT/$lang/$name.png"
}

for lang in "${LANGS[@]}"; do
  # The first run: the library arriving from the player (fresh copy, caught mid-download).
  shot "$lang" 06-first-run 3.4 -HAPDemoFresh
  sleep 5   # let that download finish: every other shot opens on the copy
  shot "$lang" 01-home 5 -HAPDemo -HAPTab home
  shot "$lang" 02-album 5 -HAPDemo -HAPTab home -HAPScreen album:1010
  shot "$lang" 03-now-playing 5 -HAPDemo -HAPTab home -HAPScreen nowplaying
  shot "$lang" 04-library 5 -HAPDemo -HAPTab library -HAPLibraryFilter albums
  shot "$lang" 05-themes 5 -HAPDemo -HAPTab player -HAPScreen appearance
  shot "$lang" 07-player 5 -HAPDemo -HAPTab player
done
xcrun simctl terminate "$SIM" "$APP_ID" >/dev/null 2>&1 || true
