#!/usr/bin/env bash
# Milestone 3, one app on one phone: an agent records a path for each goal, then each path is replayed once.
# It reads CONTROLLER, PLATFORM, APP, PATHS, PHONE and ANTHROPIC_API_KEY from the environment.
# Usage: measure.sh <app file> <file with one goal to a line> <most to spend, in dollars>
set -uo pipefail
file=$1 goals=$2 limit=$3
here=$(cd "$(dirname "$0")" && pwd)
key=$ANTHROPIC_API_KEY
unset ANTHROPIC_API_KEY # only the agent gets it
# One background service for everything. Without this, `replay` starts another, which keeps hold of the phone.
export AGENT_DEVICE_STATE_DIR=$HOME/.agent-device
results=$PATHS/results.tsv
mkdir -p "$PATHS"
if [ "$PLATFORM" = android ]; then on=(--platform android --serial "$PHONE"); else on=(--platform ios --udid "$PHONE"); fi
ad() { agent-device "$@" --session trial; }
stop() { echo "stopped: $1" | tee -a "$PATHS/results.txt"; exit 1; }

if [ "$CONTROLLER" = phonedriver ]; then
  phonedriver apps install "$file" || stop "the app wasn't installed"
else
  agent-device install "$APP" "$file" "${on[@]}" || stop "the app wasn't installed"
  if [ "$PLATFORM" = ios ]; then agent-device prepare ios-runner "${on[@]}" --timeout 600000 || stop "agent-device couldn't start on the iPhone"; fi
fi

# 1. The agent. It can run one command, `phone`, and it stops when it has spent the limit.
PATH="$here:$PATH" ANTHROPIC_API_KEY=$key claude -p "$(cat "$here/explore.md")

# The goals

$(grep -v '^#' "$goals" | grep . | cat -n)" \
  --model "${MODEL:-sonnet}" --max-turns 250 --max-budget-usd "$limit" --output-format json \
  --bare --tools Bash --allowedTools "Bash(phone:*)" \
  > "$PATHS/agent.json" 2> "$PATHS/agent-errors.txt"
jq -r '"agent: \(.subtype), \(.num_turns) turns, $\(.total_cost_usd)"' "$PATHS/agent.json" | tee "$PATHS/results.txt" ||
  stop "the agent gave no answer: $(head -c 300 "$PATHS/agent-errors.txt")"

# An agent that never ran says nothing about a controller, so it must not count as five lost paths.
jq -e '.is_error and .num_turns <= 1' "$PATHS/agent.json" > /dev/null && stop "the agent didn't run: $(jq -r .result "$PATHS/agent.json")"

# 2. The first replay of each path. It finishes only if every step ran and the screen shows the words the path ends on.
n=0
total=$(grep -v '^#' "$goals" | grep -c .)
while [ $((n += 1)) -le "$total" ]; do
  said="not recorded" why=""
  path=$(ls "$PATHS/$n.steps" "$PATHS/$n.ad" 2> /dev/null | head -1)
  if [ -n "$path" ] && [ -s "$PATHS/$n.ends" ]; then
    said=lost
    "$here/phone" fresh || why="the app's data wasn't cleared"
    if [ "$CONTROLLER" = phonedriver ]; then
      phonedriver record start --ripples -o "$PATHS/$n.mp4" > /dev/null
      phonedriver replay "$path" --any-build --expect alerts:allow > "$PATHS/$n.replay.txt" 2>&1; code=$?
      grep -qE "(crashed|not responding): " "$PATHS/$n.replay.txt" && code=99
    else
      ad record start "$PATHS/$n.mp4" --scope device "${on[@]}" > /dev/null
      # The recording ends by closing the app. The end of the path has to stay on the screen.
      ad replay "$path" --keep-session --timeout 300000 "${on[@]}" > "$PATHS/$n.replay.txt" 2>&1; code=$?
    fi
    sleep 3
    "$here/phone" words > "$PATHS/$n.replayed.txt" 2>&1
    if [ "$CONTROLLER" = phonedriver ]; then phonedriver screenshot "$PATHS/$n.png"; phonedriver record stop
    else ad screenshot "$PATHS/$n.png"; ad record stop; fi > /dev/null 2>&1
    ends=$(cat "$PATHS/$n.ends")
    if [ "$code" != 0 ]; then why="stopped: $(grep -m1 -iE 'error|stopped|diverg|crashed|failed' "$PATHS/$n.replay.txt" | cut -c1-160)"
    elif ! grep -qF -- "$ends" "$PATHS/$n.replayed.txt"; then why="every step ran, but \"$ends\" isn't on the screen"
    elif [ ! -s "$PATHS/$n.png" ] || ! grep -q moov "$PATHS/$n.mp4"; then why="no picture, or a film that can't be played"
    else said=finished; fi
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$PLATFORM" "$CONTROLLER" "$APP" "$n" "$said" "$why" | tee -a "$results"
done
echo "$(grep -c "	finished	" "$results") of $total first replays finished" | tee -a "$PATHS/results.txt"
