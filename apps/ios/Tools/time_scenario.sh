#!/bin/zsh
# Time one launch of the app against Tools/slow_player.py, in a simulator.
#
#   Tools/time_scenario.sh <simulator-udid> <app-path> <cold|warm> <seconds> [app arguments…]
#
# cold: the app's data (catalogue, covers) is wiped first; warm: kept from the previous run.
# The slow player must already run on 127.0.0.1:60200. Prints the app's PERF marks
# (ms since launch) and the player's request statistics. Never touches a real player.
set -u
UDID=$1; APP=$2; MODE=$3; SECS=$4; shift 4
BUNDLE=us.poulpe.haprevival
xcrun simctl boot $UDID 2>/dev/null
xcrun simctl bootstatus $UDID -b > /dev/null
xcrun simctl terminate $UDID $BUNDLE 2>/dev/null
if [[ $MODE == cold ]]; then
  xcrun simctl uninstall $UDID $BUNDLE 2>/dev/null
fi
xcrun simctl install $UDID $APP
curl -s http://127.0.0.1:60200/_reset > /dev/null
LOG=$(mktemp -t happerf)
xcrun simctl launch --console-pty --terminate-running-process $UDID $BUNDLE \
  -HAPHost 127.0.0.1 -HAPPerf -HAPNoPush "$@" > $LOG 2>&1 &
PID=$!
sleep $SECS
xcrun simctl terminate $UDID $BUNDLE 2>/dev/null
kill $PID 2>/dev/null
grep "^PERF" $LOG | grep -v " mem "
grep "^PERF" $LOG | grep " mem " | tail -1
echo "player:" $(curl -s http://127.0.0.1:60200/_stats | /usr/bin/python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["counts"], "longest", d["longest_s"], "s", d["longest_path"][-60:], "overlaps", d["overlaps"])')
rm -f $LOG
