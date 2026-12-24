"""Checks the watcher without GitHub, with the shape of the jobs it got wrong on 24 December 2026."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))

# A pretend gh. Run 1 is never picked up twice and then runs, run 2 ran and failed, and run 3 finishes at the second look.
PRETEND = r'''#!/usr/bin/env python3
import json, os, sys
home, a = os.environ["PRETEND"], sys.argv[1:]
open(home + "/calls", "a").write(" ".join(a) + "\n")
sys.stdin.read()  # the real one may read what is meant for others
looks = open(home + "/calls").read().count(a[1]) if a[0] == "api" else 0
job = lambda status, conclusion, runner: print(json.dumps({"jobs": [{"status": status, "conclusion": conclusion, "runner_name": runner}]}))
if a[0] == "api":
    run = a[1].split("/")[-2]
    if run == "1": job("completed", "cancelled", "") if looks < 3 else job("completed", "success", "mac-7")
    if run == "2": job("completed", "failure", "mac-8")
    if run == "3": job("in_progress", None, "mac-9") if looks < 2 else job("completed", "cancelled", "mac-9")
'''


class Watcher(unittest.TestCase):
    def test_only_a_job_that_no_mac_took_is_queued_again(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(d + "/bin")
            with open(d + "/bin/gh", "w") as f:
                f.write(PRETEND)
            os.chmod(d + "/bin/gh", 0o755)
            with open(d + "/list", "w") as f:
                f.write("1 lichess-phonedriver\n2 habo-phonedriver\n3 openreads-phonedriver\n")
            code = f"import time, watch_round; time.sleep = lambda s: None; watch_round.main('me/repo', {d + '/list'!r}, {d + '/out'!r})"
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                                 env={**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "PRETEND": d, "PYTHONPATH": HERE})
            self.assertEqual(out.returncode, 0, out.stderr[-600:])
            with open(d + "/calls") as f:
                calls = f.read()
            self.assertEqual(calls.count("run rerun 1 "), 2, "twice no Mac took it")
            self.assertNotIn("run rerun 2", calls, "it ran and failed, and that is a result")
            self.assertNotIn("run rerun 3", calls, "someone stopped it while it was running")
            for name in ("lichess", "habo", "openreads"):
                self.assertTrue(os.path.isdir(f"{d}/out/{name}-phonedriver"), "every line of the list was read")
            self.assertIn("lichess-phonedriver: success", out.stdout)
            self.assertTrue(out.stdout.strip().endswith("every job has run"))


if __name__ == "__main__":
    unittest.main()
