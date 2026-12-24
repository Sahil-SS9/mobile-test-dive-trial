#!/usr/bin/env bash
# Keeps what phonedriver really answers on a phone, so the product's code is written from its answers and not from its manual.
# Usage: facts.sh <folder>. It runs last, because it moves the phone.
set -uo pipefail
mkdir -p "$1"; cd "$1"
keep() { local name=$1; shift; { echo "\$ phonedriver $*"; timeout 90 phonedriver "$@"; echo "[exit $?]"; } > "$name.txt" 2>&1; }
export PHONEDRIVER_DEVICE="android:$PHONE"
keep devices devices --json
keep shell-ok shell "echo one; echo two" --json
keep shell-fails shell "ls /no-such-folder" --json
keep appops shell "appops get $APP MANAGE_EXTERNAL_STORAGE" --json
keep clear apps clear "$APP" --json
keep launch launch "$APP" --restart --json
keep snapshot snapshot --json
keep tap tap "Send · Tab 2 of 3" --json
keep tap-nothing tap "No such thing" --json
keep tap-twice tap "Send · Tab 2 of 3" --json
keep env-set env set font=1.3 locale=en-US --save env.saved --json
keep env-show env --json
cat env.saved >> env-set.txt 2> /dev/null
keep env-restore env restore --json
keep logs logs "$APP" --json
keep screenshot screenshot shot.png --json
keep record-start record start --ripples -o film.mp4 --json
keep swipe swipe left --json
keep record-stop record stop --json
keep bug bug -o bug.html --json
keep apps apps --json
keep crash shell "am crash $APP" --json
sleep 2
keep after-crash snapshot --json
keep tap-after-crash tap "Send" --json
keep help-replay replay --help
keep help-env env --help
keep help-logs logs --help
rm -f film.mp4 bug.html shot.png
