#!/usr/bin/env python3
"""Milestone 3, one app on one phone with one controller: record a path for every goal, then replay each from a fresh start.

  measure.py fixed <app> <app file>   follows the path in goals.json, the same for both controllers. No AI and no key.
  measure.py agent <app> <app file>   an AI finds its own way to each goal.

The first replay of each path is the one that counts. REPLAYS asks for more, to show how steady it is.
"""
import json, os, sys, time

import trial

mode, name, file = sys.argv[1:4]
here = os.path.dirname(os.path.abspath(__file__))
app = json.load(open(os.environ.get("GOALS") or f"{here}/goals.json"))[name]
goals, trial.allowed = app["goals"], app.get("allow", [])
only = [int(n) for n in os.environ.get("ONLY", "").replace(",", " ").split()] or range(1, len(goals) + 1)
os.makedirs(trial.PATHS, exist_ok=True)
rows = []


def note(*row):
    rows.append(row)
    line = "\t".join(str(c) for c in (trial.PLATFORM, trial.CONTROLLER, name, *row))
    print(line, flush=True)
    with open(f"{trial.PATHS}/results.tsv", "a") as f:
        f.write(line + "\n")


def today():
    """The date as the phone's own language writes it: "Thursday, December 24, 2026"."""
    if trial.PLATFORM == "android":
        import re
        found = re.search(r"\w+day, \w+ \d+, \d{4}", trial.phone.shell("date +'%A, %B %-d, %Y'"))
        return found[0] if found else ""
    return time.strftime("%A, %B ") + str(int(time.strftime("%d"))) + time.strftime(", %Y")


def path_of(goal):
    """The written path. An iPhone has its own only where the app itself differs there."""
    return goal.get("path_ios", goal["path"]) if trial.PLATFORM == "ios" else goal["path"]


def follow(n, goal):
    """Records the fixed path. When a step fails, the screen it failed on is kept."""
    at = "opening the app"
    try:
        trial.begin(n)
        for k, step in enumerate(path_of(goal), 1):
            step = [part.replace("{today}", today()) if "{today}" in part else part for part in step]
            at = f"step {k} ({' '.join(step)})"
            trial.do(*step)
        at = "the end"
        trial.end(n, goal["done"])
        return ""
    except trial.Stopped as e:
        try:
            trial.keep(n, "stuck", trial.settled(6))
        except trial.Stopped:
            pass
        return f"{at}: {e}"


try:
    trial.install(file)
except trial.Stopped as e:
    sys.exit(f"stopped: the app wasn't installed: {e}")
if mode == "agent":
    import agent

for n in only:
    goal = goals[n - 1]
    started = time.time()
    # Recording may be tried again, as anyone would whose phone was slow to start. The first replay may not.
    for turn in range(1, 4 if mode == "fixed" else 2):
        told = follow(n, goal) if mode == "fixed" else agent.record(n, goal)
        print(f"  recorded {n} at try {turn}, {time.time() - started:.0f} s" if not told else f"  try {turn} at recording {n}: {told}", flush=True)
        if not told:
            break
    if told:
        note(n, 0, "not recorded", told, "")

for n in only:
    if os.path.exists(f"{trial.PATHS}/{n}.saved"):
        for turn in range(1, int(os.environ.get("REPLAYS", "1")) + 1):
            note(n, turn, *trial.replay(n, goals[n - 1]["done"], turn))

first = [r for r in rows if r[1] in (0, 1)]
every = [r for r in rows if r[1] > 0]
told = f"{sum(r[2] == 'finished' for r in first)} of {len(first)} first replays finished"
if len(every) > len([r for r in first if r[1]]):
    told += f", and {sum(r[2] == 'finished' for r in every)} of all {len(every)} replays"
print(told)
with open(f"{trial.PATHS}/results.txt", "w") as f:
    f.write(f"{name}, {trial.PLATFORM}, {trial.CONTROLLER}, {mode}: {told}\n")
