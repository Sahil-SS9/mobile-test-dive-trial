#!/usr/bin/env bash
# Start one phone in a GitHub job, with no phone controller involved. It prints nothing but errors and the phone's name.
# Usage: start-phone.sh android|ios
set -euo pipefail
case "$1" in
  android)
    sdk=$ANDROID_HOME image="system-images;android-35;google_apis;x86_64"
    sudo chmod 666 /dev/kvm # the emulator is far too slow without it
    export ANDROID_AVD_HOME=$RUNNER_TEMP/avd # else the tool that makes the phone and the emulator look in different places
    mkdir -p "$ANDROID_AVD_HOME"
    (yes || true) | "$sdk/cmdline-tools/latest/bin/sdkmanager" --install emulator platform-tools "$image" > /dev/null
    echo no | "$sdk/cmdline-tools/latest/bin/avdmanager" create avd -n trial -k "$image" -d pixel_6 --force > /dev/null
    nohup "$sdk/emulator/emulator" -avd trial -port 5554 -no-window -no-audio -no-boot-anim -no-snapshot \
      -gpu swiftshader_indirect > "$RUNNER_TEMP/emulator.log" 2>&1 < /dev/null &
    adb="$sdk/platform-tools/adb"
    echo "$sdk/platform-tools" >> "$GITHUB_PATH"
    emulator=$!
    for _ in $(seq 200); do
      kill -0 "$emulator" 2> /dev/null || break
      if [ "$("$adb" -s emulator-5554 shell getprop sys.boot_completed 2> /dev/null | tr -d '\r')" = 1 ] &&
        "$adb" -s emulator-5554 shell pm path android > /dev/null 2>&1; then
        echo "PHONE=emulator-5554" >> "$GITHUB_ENV"
        echo "emulator-5554, Android $("$adb" -s emulator-5554 shell getprop ro.build.version.release)"
        exit 0
      fi
      sleep 3
    done
    tail -40 "$RUNNER_TEMP/emulator.log"
    exit 1
    ;;
  ios)
    defaults write com.apple.iphonesimulator ConnectHardwareKeyboard -bool false # keep the keyboard on the screen
    phone=$(xcrun simctl list devices available -j | jq -r '[.devices | to_entries[] | select(.key | test("iOS"))
      | {os: (.key | capture("iOS-(?<v>[0-9-]+)").v | split("-") | map(tonumber)), d: .value[]}
      | select(.d.name == "iPhone 17 Pro")] | sort_by(.os) | last | "\(.d.udid) \(.os | map(tostring) | join("."))"')
    udid=${phone% *}
    xcrun simctl boot "$udid"
    xcrun simctl bootstatus "$udid" -b > /dev/null
    echo "PHONE=$udid" >> "$GITHUB_ENV"
    echo "iPhone 17 Pro, iOS ${phone#* }, $udid"
    ;;
esac
