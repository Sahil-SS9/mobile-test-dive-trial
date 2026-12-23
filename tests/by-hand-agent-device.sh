#!/usr/bin/env bash
# The test in by-hand.sh, with agent-device moving the phone instead of phonedriver. PHONE names the phone.
# Usage: by-hand-agent-device.sh android|ios <app with the bug> <app whose "fix" does nothing> <app with the fix>
set -uo pipefail
platform=$1 bug=$2 false_fix=$3 fixed=$4
app=com.example.tinytodo
out=$PWD/by-hand
wrong=0
rm -rf "$out"
mkdir -p "$out"
export AD_VAR_PASSWORD=tinytodo1 # Tiny Todo's made-up test password. The saved path holds only its name.
export AGENT_DEVICE_NO_UPDATE_NOTIFIER=1
# One background service for everything. Without this, `replay` starts another, which keeps hold of the phone.
export AGENT_DEVICE_STATE_DIR=$HOME/.agent-device
if [ "$platform" = android ]; then on=(--platform android --serial "$PHONE"); else on=(--platform ios --udid "$PHONE"); fi

ad() { agent-device "$@" --session trial; }
stop() { # say why, and keep what the phone shows now
  echo "stopped: $1" | tee -a "$out/results.txt"
  ad screenshot "$out/stopped.png"
  ad snapshot > "$out/stopped.txt" 2>&1
  exit 1
}
must() { "$@" || stop "\"$*\" failed, so nothing was proven"; }

# Open the app to record its first steps. The iPhone runner sometimes needs a second try when its bridge is still starting.
openapp() {
  local i
  for i in 1 2 3; do ad open "$app" --relaunch --save-script="$out/path.ad" "${on[@]}" && return 0; sleep 5; done
  return 1
}

fresh() {
  ad close > /dev/null 2>&1 # ends the last try. There may be none
  must agent-device settings clear-app-state "$app" "${on[@]}"
  # On an iPhone simulator, clearing an app leaves saved logins behind. This clears every app's logins.
  if [ "$platform" = ios ]; then must agent-device settings reset-keychain clear "${on[@]}"; fi
}

# The number agent-device gives the item with this name, from a new look at the screen.
item() {
  ad snapshot -i --json > "$out/look.json" || return 1
  jq -er --arg name "$1" 'first(.. | objects | select(.ref? and ([.label, .placeholder, .value, .identifier] | index($name)))
    | .ref | if startswith("@") then . else "@" + . end)' "$out/look.json"
}
fill() { ref=$(item "$1") || stop "\"$1\" isn't on the screen"; shift; must ad fill "$ref" "$@"; }

# Wait for a label on the screen. iPhone snapshots sometimes fail for a moment right after a screen changes, so try again.
waitfor() {
  for i in 1 2 3 4 5; do ad wait "$1" "$2" && return 0; sleep 2; done
  return 1
}

# Every word on the screen, from one look, one item to a line.
words() { ad snapshot --json > "$1" && jq -r '.. | objects | select(.ref? or .type?) | .label?, .value? | strings' "$1"; }

id() { (cd "$1" 2> /dev/null || cd "$(dirname "$1")" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -c1-12); }
builds="$(id "$bug") $(id "$false_fix") $(id "$fixed")"
echo "$platform on ${ImageOS:-this computer} ${ImageVersion:-}, agent-device $(agent-device --version), builds $builds" | tee "$out/results.txt"
[ "$(tr ' ' '\n' <<< "$builds" | sort -u | wc -l)" -eq 3 ] || stop "two of the builds are the same"

# 1. Walk to the task list and save the path there. Then find the bug: Add with nothing typed makes "5 tasks".
must agent-device install "$app" "$bug" "${on[@]}"
if [ "$platform" = ios ]; then must agent-device prepare ios-runner "${on[@]}" --timeout 600000; fi
fresh
must openapp
fill Name "Ada"
fill Email "ada@example.com"
fill Password "$AD_VAR_PASSWORD" --record-as PASSWORD
if [ "$platform" = ios ]; then must ad keyboard enter; fi # the keyboard hides Continue, and Return closes it
must ad press 'role=button label="Continue"'
must waitfor 'label="4 tasks"' 10000
must ad session save-script
must ad press 'role=button label="Add"'
must waitfor 'label="5 tasks"' 10000
must ad screenshot "$out/found.png"
grep -q "$AD_VAR_PASSWORD" "$out/path.ad" && stop "the saved path holds the password"

# 2. One try: replay the path, press Add, then see which count is on the screen. It leaves a picture and a film.
try() { # a name for its files, the path to replay
  fresh
  must ad record start "$out/$1.mp4" --scope device "${on[@]}"
  said=unclear
  if ad replay "$2" --timeout 300000 "${on[@]}" > "$out/$1.replay.txt" 2>&1 &&
    ad press 'role=button label="Add"' --json > "$out/$1.json" 2>&1; then
    sleep "${PAUSE:-3}" # for an answer that arrives late
    if words "$out/$1.screen.json" > "$out/$1.words.txt"; then
      five=no four=no
      grep -qx "5 tasks" "$out/$1.words.txt" && five=yes
      grep -qx "4 tasks" "$out/$1.words.txt" && four=yes
      case "$five $four" in "yes no") said=bug ;; "no yes") said=gone ;; esac
    fi
  fi
  must ad screenshot "$out/$1.png"
  must ad record stop
  if [ ! -s "$out/$1.png" ] || ! grep -q moov "$out/$1.mp4"; then stop "$1 has no picture, or a film that can't be played"; fi
  echo "$1: $said" | tee -a "$out/results.txt"
}

three() { # what each try should say, a name, the app
  ad close > /dev/null 2>&1
  must agent-device install "$app" "$3" "${on[@]}"
  for n in 1 2 3; do
    try "$2-$n" "$out/path.ad"
    [ "$said" = "$1" ] || wrong=1
  done
}
three bug bug "$bug"
three bug false-fix "$false_fix"
three gone fixed "$fixed"

# 3. A try that ends on the wrong screen must say neither.
sed '/^open /q' "$out/path.ad" > "$out/too-short.ad"
try wrong-screen "$out/too-short.ad"
[ "$said" = unclear ] || wrong=1
if [ "$wrong" = 0 ]; then echo "passed on $platform"; else echo "failed on $platform"; fi | tee -a "$out/results.txt"
exit "$wrong"
