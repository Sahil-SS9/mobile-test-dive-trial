#!/usr/bin/env bash
# One planted bug, by hand, with phonedriver alone. It needs jq, and a phone that is only used for testing.
# Usage: by-hand.sh android|ios <app with the bug> <app whose "fix" does nothing> <app with the fix>
set -uo pipefail
platform=$1 bug=$2 false_fix=$3 fixed=$4
app=com.example.tinytodo
out=by-hand
wrong=0
rm -rf "$out"
mkdir -p "$out"
# Tiny Todo's made-up test password. `type --secret` reads the first name, and a replay reads the second.
export PHONEDRIVER_SECRET=tinytodo1 PHONEDRIVER_SECRET_1=tinytodo1

stop() { # say why, and keep what the phone shows now
  echo "stopped: $1" | tee -a "$out/results.txt"
  phonedriver screenshot "$out/stopped.png"
  phonedriver snapshot > "$out/stopped.txt" 2>&1
  exit 1
}
must() { "$@" || stop "\"$*\" failed, so nothing was proven"; }

fresh() {
  must phonedriver apps clear "$app"
  # On an iPhone simulator, clearing an app leaves saved logins behind. This clears every app's logins.
  if [ "$platform" = ios ]; then must phonedriver shell "simctl keychain reset"; fi
}

# A name for one build, from its contents. An iPhone app is a folder, so this reads every file in it.
id() { (cd "$1" 2> /dev/null || cd "$(dirname "$1")" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -c1-12); }
builds="$(id "$bug") $(id "$false_fix") $(id "$fixed")"
echo "$platform on ${ImageOS:-this computer} ${ImageVersion:-}, $(phonedriver version), builds $builds" | tee "$out/results.txt"
[ "$(tr ' ' '\n' <<< "$builds" | sort -u | wc -l)" -eq 3 ] || stop "two of the builds are the same"

# 1. Find the bug: an empty task can be added, so "4 tasks" becomes "5 tasks".
must phonedriver apps install "$bug"
fresh
must phonedriver expect alerts:allow
must phonedriver launch "$app" --restart
must phonedriver type "Ada" --into "Name"
must phonedriver type "ada@example.com" --into "Email"
must phonedriver type --secret --into "Password" # phonedriver refuses a password given as plain text
# The iPhone keyboard hides Continue (a planted bug), and Return is what closes it. Android's closes by itself.
if [ "$platform" = ios ]; then must phonedriver press enter; fi
must phonedriver tap "Continue"
must phonedriver assert text "4 tasks"
must phonedriver tap "Add"
must phonedriver assert text "5 tasks"
must phonedriver screenshot "$out/found.png"
must phonedriver bug -o "$out/found.html" # also writes found.steps

# 2. Make the path: every step before the last action, without the checks made on the way.
last=$(jq -s 'map(.method == "act") | rindex(true)' "$out/found.steps") || stop "found.steps can't be read"
jq -e -s --argjson last "$last" '.[$last].params.action | .kind == "tap" and (.target | tostring | contains("Add"))' \
  "$out/found.steps" > /dev/null || stop "the last action isn't the tap on Add"
jq -c -s --argjson last "$last" '.[:$last][] | select(.method != "assert" and .landmark != true)' \
  "$out/found.steps" > "$out/path.steps"

# 3. One try: replay the path, tap Add, then see which count is on the screen. It leaves a picture and a film.
try() { # a name for its files, the steps to replay
  fresh
  must phonedriver record start --ripples -o "$out/$1.mp4"
  said=unclear
  if phonedriver replay "$2" --any-build --expect alerts:allow > "$out/$1.replay.txt" 2>&1 &&
    ! grep -qE "(crashed|not responding): " "$out/$1.replay.txt" && # it can finish after a crash on the way
    phonedriver tap "Add" --json > "$out/$1.json" &&
    # A tap that hit nothing would leave the screen as it was, and that would look like a fix.
    jq -e '(.nochange.reason // "") | IN("covered", "no_tap", "not_responding", "behind") | not' "$out/$1.json" > /dev/null; then
    sleep "${PAUSE:-3}" # for an answer that arrives late
    phonedriver assert text "5 tasks"; five=$?
    phonedriver assert text "4 tasks"; four=$?
    case "$five $four" in "0 6") said=bug ;; "6 0") said=gone ;; esac # on the wrong screen, both fail
  fi
  must phonedriver screenshot "$out/$1.png"
  must phonedriver record stop
  if [ ! -s "$out/$1.png" ] || ! grep -q moov "$out/$1.mp4"; then stop "$1 has no picture, or a film that can't be played"; fi
  echo "$1: $said" | tee -a "$out/results.txt"
}

three() { # what each try should say, a name, the app
  must phonedriver apps install "$3"
  for n in 1 2 3; do
    try "$2-$n" "$out/path.steps"
    [ "$said" = "$1" ] || wrong=1
  done
}
three bug bug "$bug"
three bug false-fix "$false_fix"
three gone fixed "$fixed"

# 4. A try that ends on the wrong screen must say neither.
head -n 1 "$out/path.steps" > "$out/too-short.steps"
try wrong-screen "$out/too-short.steps"
[ "$said" = unclear ] || wrong=1
if [ "$wrong" = 0 ]; then echo "passed on $platform"; else echo "failed on $platform"; fi | tee -a "$out/results.txt"
exit "$wrong"
