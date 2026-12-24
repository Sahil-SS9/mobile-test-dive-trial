#!/usr/bin/env bash
# Keeps what phonedriver really answers on a phone, so the product's code is written from its answers and not from its manual.
# Usage: facts.sh <folder>. It runs last, because it moves the phone.
set -uo pipefail
mkdir -p "$1"; cd "$1"
keep() { local name=$1; shift; { echo "\$ phonedriver $*"; perl -e 'alarm shift; exec @ARGV' 90 phonedriver "$@"; echo "[exit $?]"; } > "$name.txt" 2>&1; }
[ "$PLATFORM" = android ] && export PHONEDRIVER_DEVICE="android:$PHONE" || export PHONEDRIVER_DEVICE="sim:$PHONE"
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
keep env-language env set font=1.3 locale=de-DE --save language.saved --json
keep env-after-language env --json
keep env-set env set font=1.3 theme=dark --save env.saved --json
cat env.saved >> env-set.txt 2> /dev/null
keep env-show env --json
keep env-restore env restore --json
keep env-after-restore env --json
keep logs logs "$APP" --json
keep screenshot screenshot shot.png --json
keep record-start record start --ripples -o film.mp4 --json
keep swipe swipe left --json
keep record-stop record stop --json
keep bug bug -o bug.html --json
keep bug-film bug -o second.html --video last.mp4 --json
ls -l last.mp4 >> bug-film.txt 2>&1
keep expect expect alerts:allow --json
keep hide-keyboard press hide-keyboard --json
keep release release --json
keep apps apps --json
if [ "$PLATFORM" = android ]; then keep crash shell "am crash $APP" --json; else keep simctl shell "simctl listapps" --json; keep crash shell "simctl terminate $APP" --json; fi
sleep 2
keep after-crash snapshot --json
keep tap-after-crash tap "Send" --json
keep help-replay replay --help
keep help-env env --help
keep help-logs logs --help
rm -f film.mp4 last.mp4 bug.html second.html shot.png
