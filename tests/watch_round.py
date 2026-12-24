#!/usr/bin/env python3
"""Keeps an iPhone round going until every job has really run. GitHub gives up on a job that no Mac took in time.

  watch_round.py <owner/repo> <list> <folder>     The list has a line for each run: "<run id> <name>".

GitHub calls such a job "cancelled" and its whole run "failure", exactly like a run whose test failed. So this looks at the
job, and at whether a Mac ever had it. A job that ran and failed is never started again: its result counts.
"""
import json, os, subprocess, sys, time


def verdict(job):
    """"wait", "again" for a job no computer took, or "done"."""
    if job["status"] != "completed":
        return "wait"
    return "again" if job["conclusion"] == "cancelled" and not job.get("runner_name") else "done"


def gh(*args):
    # Without its own stdin, gh can't swallow the rest of a list that is being read.
    return subprocess.run(["gh", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)


def main(repo, listed, folder, most=40):
    runs = [line.split(maxsplit=1) for line in open(listed).read().splitlines() if line.strip()]
    tries, left = {}, dict(runs)
    while left:
        for run, name in list(left.items()):
            try:
                jobs = json.loads(gh("api", f"repos/{repo}/actions/runs/{run}/jobs").stdout)["jobs"]
            except (json.JSONDecodeError, KeyError, subprocess.TimeoutExpired):
                continue  # GitHub didn't answer. Ask again next time
            said = {verdict(j) for j in jobs} or {"wait"}
            if "wait" in said:
                continue
            if "again" in said and tries.get(run, 0) < most:
                asked = gh("run", "rerun", run, "-R", repo, "--failed")
                if asked.returncode == 0:
                    tries[run] = tries.get(run, 0) + 1
                    print(f"{time.strftime('%H:%M')} {name}: no Mac took it, queued again ({tries[run]})", flush=True)
                continue
            os.makedirs(f"{folder}/{name}", exist_ok=True)
            gh("run", "download", run, "-R", repo, "-D", f"{folder}/{name}")
            print(f"{time.strftime('%H:%M')} {name}: {', '.join(str(j['conclusion']) for j in jobs)}", flush=True)
            del left[run]
        if left:
            time.sleep(60)
    print("every job has run", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
