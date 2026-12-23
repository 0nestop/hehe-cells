#!/usr/bin/env bash
# On a virtual phone: connect, add the widget to the home screen, check what it shows, tap it. Pictures go to android/out/shots.
set -uo pipefail
cd "$(dirname "$0")/.."
S=out/shots; mkdir -p $S; PKG=io.github.onestop.hehecells
shot() { adb exec-out screencap -p > "$S/$1.png"; }
dump() { for _ in 1 2 3 4; do adb shell uiautomator dump /sdcard/u.xml >/dev/null 2>&1 && adb shell cat /sdcard/u.xml > "$S/ui.xml" && [ -s "$S/ui.xml" ] && return; sleep 2; done; }
tap() { dump; python3 - "$1" "$S/ui.xml" <<'P' | xargs -r adb shell input tap
import re,sys
for n in re.findall(r"<node [^>]*>",open(sys.argv[2],encoding="utf-8").read()):
    t=re.search(r' text="([^"]*)"',n).group(1)+"|"+re.search(r'content-desc="([^"]*)"',n).group(1)
    if re.search(sys.argv[1],t,re.I):
        a,b,c,d=map(int,re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',n).groups());print((a+c)//2,(b+d)//2);break
P
}
FAIL=0; want() { grep -qF -- "$1" "$S/ui.xml" && echo "ok: $1" || { echo "MISSING: $1"; FAIL=1; }; }
# the launcher may go back to its first page: look for the page with the widget
find_widget() { adb shell input keyevent HOME; sleep 2; for _ in 1 2 3; do dump; grep -q "Add VEGF" "$S/ui.xml" && return; adb shell input swipe 900 1300 150 1300 200; sleep 2; done; echo "widget page not found"; }
python3 test/fake_server.py > $S/server.log 2>&1 &
SERVER=$!
adb shell settings put global window_animation_scale 0
adb shell setprop persist.sys.timezone "$(date +%Z)" || true
adb logcat -c
adb install -r out/hehe-widget.apk || exit 1
adb shell am start -W -n $PKG/.MainActivity; sleep 3; dump; shot 1-not-connected; want "First connect it"
adb shell am start -W -a android.intent.action.VIEW -d hehecells://connect/ --es key test-key-123 --es email tester@example.com $PKG; sleep 4
dump; shot 2-connected; want "tester@example.com"
tap "Add to home screen"; sleep 4; shot 3-pin; tap "^(Add automatically|Add to home screen|Add)\|"; sleep 3
adb shell input keyevent HOME; sleep 8; dump; shot 4-widget
for t in "3 to do" "1 overdue" "1 done" "Image plate" "Media ×2" "Add VEGF"; do want "$t"; done
find_widget; tap "Add VEGF"; sleep 6; shot 5-tapped
adb shell dumpsys activity activities > $S/activities.txt; grep -m1 "ResumedActivity" $S/activities.txt
grep -m1 "ResumedActivity" $S/activities.txt | grep -q "com.android.chrome" && echo "ok: tap opens the browser" || { echo "MISSING: tap opens the browser"; FAIL=1; }
N=$(adb shell dumpsys jobscheduler | grep -cE "JOB #.*$PKG/.FetchJob"); echo "planned refreshes: $N"; [ "$N" -ge 3 ] || FAIL=1
kill $SERVER; find_widget; tap "Refresh"; sleep 6; dump; shot 6-offline; want "Add VEGF"; want "connect right now"
adb shell cmd uimode night yes; sleep 4; find_widget; shot 7-dark
adb logcat -d -s AndroidRuntime:E AppWidgetHostView:* RemoteViews:* | tail -40 | tee $S/errors.log
grep -q "$PKG" $S/errors.log && FAIL=1
exit $FAIL
