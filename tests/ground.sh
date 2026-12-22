#!/usr/bin/env bash
# Milestone 1, the ground. On a phone that is only used for testing:
#   1. film one tap in Settings and look at the screen it opens;
#   2. install Tiny Todo, clear it, and check that nothing else on the phone changed.
# Usage: ground.sh android|ios <app file>
# It needs a booted emulator or Simulator (phonedriver's action starts one), and stops at the first missing file.
set -uo pipefail
platform=$1 app_file=$2
app=com.example.tinytodo
out=ground
rm -rf "$out"
mkdir -p "$out"

stop() { echo "stopped: $1" | tee -a "$out/results.txt"; exit 1; }
must() { "$@" || stop "\"$*\" failed"; }
film_ok() { [ -s "$1" ] && grep -q moov "$1"; } # a film that was stopped the wrong way has no index

case "$platform" in
  android)
    item="Network & internet" then="Internet"
    adb=$(command -v adb || echo "${ANDROID_HOME:-}/platform-tools/adb")
    root() { "$adb" -s emulator-5554 shell su 0 sh -c "'$1'"; }
    ;;
  ios)
    item="General" then="About"
    udid=$(xcrun simctl list devices booted -j | python3 -c 'import json,sys
d=json.load(sys.stdin)["devices"]
print(next(x["udid"] for v in d.values() for x in v if x["state"]=="Booted"))') || stop "no booted Simulator"
    sim="$HOME/Library/Developer/CoreSimulator/Devices/$udid/data"
    ;;
  *) stop "usage: ground.sh android|ios <app file>" ;;
esac
echo "$platform on ${ImageOS:-this computer} ${ImageVersion:-}, $(phonedriver version 2>&1 | head -1)" | tee "$out/results.txt"

# 1. Film one tap.
must phonedriver record start --ripples -o "$out/tap.mp4"
must phonedriver launch Settings --restart
must phonedriver tap "$item"
phonedriver assert text "$then"; looked=$?
phonedriver snapshot > "$out/after-tap.txt" 2>&1
must phonedriver screenshot "$out/after-tap.png"
must phonedriver record stop
film_ok "$out/tap.mp4" || stop "the film of the tap can't be played"
[ -s "$out/after-tap.png" ] || stop "no picture after the tap"
if [ "$looked" = 0 ]; then echo "tap: \"$item\" opened a screen showing \"$then\"" | tee -a "$out/results.txt"
else stop "the tap on \"$item\" didn't open a screen showing \"$then\" (assert exit $looked)"; fi

# 2. Install Tiny Todo, open it once so it has data, then mark the app and the rest of the phone.
must phonedriver apps install "$app_file"
must phonedriver launch "$app" --restart
must phonedriver screenshot "$out/app-open.png"

# What else is on the phone, before and after the clear. Anything listed here that changes is a failure.
inventory() {
  case "$platform" in
    android)
      "$adb" -s emulator-5554 shell pm list packages -f | tr -d '\r' | sort
      root "ls /data/data" | tr -d '\r' | sort
      root "cat /data/data/com.android.settings/files/mtd-marker /data/local/tmp/mtd-marker" | tr -d '\r'
      ;;
    ios)
      xcrun simctl listapps "$udid" | plutil -convert json -o - - | python3 -c 'import json,sys; print("\n".join(sorted(json.load(sys.stdin))))'
      # Every other app's data folder, by app, with the names and sizes of its files.
      for meta in "$sim"/Containers/Data/Application/*/.com.apple.mobile_container_manager.metadata.plist; do
        id=$(plutil -extract MCMMetadataIdentifier raw "$meta" 2> /dev/null)
        [ "$id" = "$app" ] && continue
        dir=$(dirname "$meta")
        echo "$id $(cd "$dir" && find . -type f ! -path './Library/Caches/*' ! -path './Library/SplashBoard/*' ! -path './tmp/*' -exec stat -f '%N %z' {} + | sort | shasum -a 256 | cut -c1-16)"
      done | sort
      cat "$sim/Library/mtd-marker"
      ;;
  esac
}

case "$platform" in
  android)
    must root "mkdir -p /data/data/$app/files && echo app > /data/data/$app/files/mtd-marker"
    must root "mkdir -p /data/data/com.android.settings/files && echo other > /data/data/com.android.settings/files/mtd-marker"
    must root "echo phone > /data/local/tmp/mtd-marker"
    app_marker() { root "test -f /data/data/$app/files/mtd-marker"; }
    ;;
  ios)
    data=$(xcrun simctl get_app_container "$udid" "$app" data) || stop "Tiny Todo has no data folder"
    must mkdir -p "$data/Documents"
    echo app > "$data/Documents/mtd-marker" || stop "can't mark Tiny Todo's data"
    echo phone > "$sim/Library/mtd-marker" || stop "can't mark the Simulator"
    app_marker() { test -f "$(xcrun simctl get_app_container "$udid" "$app" data)/Documents/mtd-marker"; }
    ;;
esac
app_marker || stop "the mark in Tiny Todo's data isn't there"
inventory > "$out/before-clear.txt" 2>&1 || stop "can't list what else is on the phone"

must phonedriver record start --ripples -o "$out/clear.mp4"
must phonedriver apps clear "$app" > "$out/clear-reply.txt"
must phonedriver launch "$app" --restart
must phonedriver screenshot "$out/after-clear.png"
must phonedriver record stop
film_ok "$out/clear.mp4" || stop "the film of the clear can't be played"

inventory > "$out/after-clear.txt" 2>&1 || stop "can't list what else is on the phone after the clear"
if app_marker; then stop "clearing Tiny Todo left its data behind"; fi
echo "clear: Tiny Todo's data is gone" | tee -a "$out/results.txt"
if diff "$out/before-clear.txt" "$out/after-clear.txt" > "$out/changed.txt"; then
  echo "clear: nothing else changed ($(wc -l < "$out/before-clear.txt" | tr -d ' ') lines compared)" | tee -a "$out/results.txt"
else
  stop "clearing Tiny Todo changed something else, see changed.txt"
fi
echo "passed on $platform" | tee -a "$out/results.txt"
