#!/usr/bin/env python3
"""Counts a round again from its files alone, without asking the program that recorded it.

  recount.py <folder with a results.tsv> ...

A first replay counts when its last screen shows the goal, its film has more than one picture and its screenshot opens. A
path that was never recorded counts as lost. Needs ffprobe.
"""
import json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def says(text, words):
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(words)}(?![A-Za-z0-9])", text) is not None


def lost(replay, done):
    """Why this replay doesn't count, or nothing."""
    if not os.path.exists(f"{replay}.json"):
        return "there is no replay"
    with open(f"{replay}.json") as f:
        words = json.load(f)["words"]
    for w in done.get("shows", []) + done.get("typed", []):
        if not any(says(t, w) for t in words):
            return f'"{w}" isn\'t on its last screen'
    for w in done.get("hides", []):
        if any(says(t, w) for t in words):
            return f'"{w}" is still on its last screen'
    film = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", f"{replay}.mp4"],
                          capture_output=True, text=True)
    if film.stderr.strip() or int((re.findall(r"\d+", film.stdout) or ["0"])[0]) < 2:
        return "its film can't be played"
    with open(f"{replay}.png", "rb") as f:
        return "" if f.read(8) == b"\x89PNG\r\n\x1a\n" else "its picture can't be opened"


def main(folders):
    with open(f"{HERE}/goals.json") as f:
        goals = json.load(f)
    total, odd = {}, 0
    for folder in folders:
        with open(f"{folder}/results.tsv") as f:
            rows = [line.rstrip("\n").split("\t") for line in f]
        platform, controller, app = rows[0][:3]
        said = {int(r[3]): r[5] == "finished" for r in rows if r[4] in ("0", "1")}
        good = 0
        for n, goal in enumerate(goals[app]["goals"], 1):
            why = lost(f"{folder}/{n}.replay-1", goal["done"])
            good += not why
            if (not why) != said.get(n, False):
                odd += 1
                print(f"  {app} {n}: the files say {why or 'finished'}, and results.tsv says something else")
        count = total.setdefault((platform, controller), [0, 0, []])
        count[0] += good
        count[1] += len(goals[app]["goals"])
        count[2].append(f"{app} {good}")
    for (platform, controller), (good, every, apps) in sorted(total.items()):
        print(f"{controller} on {platform}: {good} of {every} first replays ({', '.join(apps)})")
    print(f"{odd} differences from what the recorder said")
    return bool(odd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
