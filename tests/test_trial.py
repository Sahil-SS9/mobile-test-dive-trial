"""Checks the recorder without a phone. Each test is something that went wrong on a real one."""
import http.server, json, os, shutil, stat, subprocess, sys, tempfile, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))

# A pretend phonedriver. The app shows a dialog that takes a moment to go, a message that fades, and a note it keeps in
# shared storage. `replay` looks for each target once, as the real one does.
PRETEND = r'''#!/usr/bin/env python3
import json, os, sys, time
home = os.environ["PRETEND"]; path = home + "/state.json"
s = json.load(open(path)) if os.path.exists(path) else {"on": "home", "at": 0, "steps": [], "shared": 0, "notes": 0, "since": 0}
a = sys.argv[1:]
open(home + "/calls", "a").write(json.dumps(a) + "\n")
if any(k in os.environ for k in ("AGENT_API_KEY", "GITHUB_TOKEN")): open(home + "/leaked", "w").write("yes")
def items():
    since = time.time() - s["at"]
    if s["on"] == "home" and since < 1.2: return [("group", "Notifications", "")]  # the old dialog is still going away
    if s["on"] == "dialog": return [("group", "Notifications", ""), ("button", "Cancel", "")]
    if s["on"] == "home": return [("button", "Settings · Tab 3 of 3", ""), ("button", "Add", ""), ("button", "", ""), ("text", f"{s['notes'] + s['shared']} notes", "")]
    if s["on"] == "add": return [("text_field", "Title", s.get("typed", "")), ("button", "Save", "")]
    if s["on"] == "saved": return [("text", f"{s['notes'] + s['shared']} notes", "")] + ([("text", "Note saved", "")] if since < 2 else []) + [("button", "Add", "")]
    if s["on"] == "settings": return [("button", "System", ""), ("button", "System", ""), ("text", "General", "")]
    if s["on"] == "menu": return [("button", "Light", ""), ("button", "Dark", "")]
    if s["on"] == "dark": return [("button", "Dark", ""), ("button", "System", ""), ("text", "General", "")]
def panel(): return os.path.exists(home + "/panel")  # the phone's own notification panel, down over the app
def go(where): s["on"] = where; s["at"] = time.time()
def tap(label, nth=0):
    if label == "Cancel": go("home")
    elif label.startswith("Settings"): go("settings")
    elif label == "Add": go("add"); s["typed"] = ""
    elif label == "Save": s["notes"] += 1; go("saved")
    elif label == "System": go("menu")
    elif label == "Dark": go("dark")
def step(action): s["steps"].append({"method": "act", "changed": True, "params": {"action": action}})
def save(): json.dump(s, open(path, "w"))
def fail(why): save(); print("error: " + why, file=sys.stderr); sys.exit(1)
c = a[0]
if c == "apps" and a[1] == "clear": s["notes"] = 0
elif c == "shell":
    if "statusbar collapse" in a[1] and panel() and not os.path.exists(home + "/panel-stays"): os.remove(home + "/panel")
    if "rm -rf" in a[1]:
        if not os.path.exists(home + "/stuck"): s["shared"] = 0
        print(s["shared"])
elif c == "launch" and os.path.exists(home + "/slow-once"): os.remove(home + "/slow-once"); fail("the app was not readable after 15 s")
elif c == "launch": go("dialog"); step({"kind": "launch", "app": a[1], "restart": True})
elif c == "snapshot":
    print(json.dumps({"header": {"app": {"id": "" if panel() else "org.example.notes"}}, "elements": [{"ref": f"e{i}", "role": r, "label": l, "value": v} for i, (r, l, v) in enumerate(items(), 1)]}))
elif c == "tap":
    r, l, v = items()[int(a[1][2:]) - 1]; step({"kind": "tap", "target": {"role": None, "text": l} if l else {"point": {"x": 1, "y": 2}}}); tap(l); print("{}")
elif c == "type": s["typed"] = a[1]; step({"kind": "type", "text": a[1], "into": {"role": None, "text": "Title"}})
elif c == "bug":
    open(a[2], "w").write("<html>"); open(a[2].replace(".html", ".steps"), "w").write("\n".join(json.dumps(x) for x in s["steps"]) + "\n")
elif c == "replay":
    for n, x in enumerate(map(json.loads, open(a[1])), 1):
        if x["method"] == "wait":
            want = x["params"]["condition"].get("appears", {}).get("text"); end = time.time() + x["params"]["timeout_ms"] / 1000
            while want and not any(l == want for _, l, _ in items()):
                if time.time() > end: fail(f'step {n} (wait "{want}") failed')
                time.sleep(0.1)
            continue
        act = x["params"]["action"]
        if act["kind"] == "launch": go("dialog"); continue
        want = (act.get("target") or act.get("into") or {}).get("text")
        if not any(l == want for _, l, _ in items()): fail(f'step {n} (tap "{want}") failed: no element matches "{want}"')
        if act["kind"] == "type": s["typed"] = act["text"]
        else: tap(want)
elif c == "record" and a[1] == "start": s["film"] = a[-1]
elif c == "record":
    part = lambda n, b: (len(b) + 8).to_bytes(4, "big") + n + b
    open(s["film"], "wb").write(part(b"ftyp", b"isom") + part(b"moov", part(b"mvhd", bytes(12) + (600).to_bytes(4, "big") + (5400).to_bytes(4, "big"))))
elif c == "screenshot": open(a[1], "wb").write(b"\x89PNG\r\n\x1a\n....IEND\xaeB`\x82")
save()
'''


class Recorder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        os.mkdir(f"{d}/bin")
        with open(f"{d}/bin/phonedriver", "w") as f:
            f.write(PRETEND)
        os.chmod(f"{d}/bin/phonedriver", os.stat(f"{d}/bin/phonedriver").st_mode | stat.S_IXUSR)
        self.env = {**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "PRETEND": d, "PATHS": f"{d}/paths", "PLATFORM": "android",
                    "CONTROLLER": "phonedriver", "APP": "org.example.notes", "PHONE": "pretend", "PYTHONPATH": HERE, "GITHUB_TOKEN": "x"}
        os.mkdir(f"{d}/paths")

    def python(self, code, **env):
        done = subprocess.run([sys.executable, "-c", "import trial\n" + code], env={**self.env, **env}, capture_output=True, text=True, timeout=170)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        return done.stdout

    def test_a_path_is_kept_and_replays_although_a_dialog_is_slow_to_go(self):
        out = self.python("""
done = {"shows": ["Dark", "General"], "hides": ["Light"]}
trial.begin(1)
for step in (["tap", "Cancel"], ["tap", "Settings"], ["tap", "System#1"], ["tap", "Dark"]): trial.do(*step)
trial.end(1, done)
print(trial.replay(1, done, 1))
# The path as phonedriver kept it, without the waits, is what the first trials replayed.
import json, shutil
steps = [json.loads(l) for l in open(trial.PATHS + "/1.path")]
print(sum(s["method"] == "wait" for s in steps), "waits")
open(trial.PATHS + "/1.path", "w").writelines(json.dumps(s) + "\\n" for s in steps if s["method"] != "wait")
print(trial.replay(1, done, 2))
""")
        self.assertIn("('finished', '', '')", out)
        self.assertIn("4 waits", out)
        self.assertIn("('lost', 'error: step 3 (tap \"Settings · Tab 3 of 3\") failed: no element matches", out)

    def test_a_message_that_fades_is_not_the_end_of_a_path(self):
        out = self.python("""
trial.begin(1)
for step in (["tap", "Cancel"], ["tap", "Add"], ["type", "Milk", "field#1"], ["tap", "Save"]): trial.do(*step)
try: trial.end(1, {"shows": ["Note saved"]})
except trial.Stopped as e: print("refused:", e)
trial.end(1, {"shows": ["1 notes"]})
print("saved")
""")
        self.assertIn("refused: this isn't the end of the path yet: it was there for a moment and went", out)
        self.assertIn("saved", out)

    def test_files_left_in_shared_storage_are_removed_or_the_replay_is_lost(self):
        spoil = "import json; p = trial.os.environ['PRETEND'] + '/state.json'; s = json.load(open(p)); s['shared'] = 1; json.dump(s, open(p, 'w'))\n"
        out = self.python("trial.fresh()\n" + spoil + "trial.fresh()\nprint(json.load(open(p))['shared'], 'left')\nopen(trial.os.environ['PRETEND'] + '/stuck', 'w')\n"
                          + spoil + "print(trial.replay(1, {}, 1))")
        self.assertIn("0 left", out)
        self.assertIn("files the app left outside its own folder couldn't be removed", out)

    def test_two_things_with_one_name_are_never_guessed_between(self):
        out = self.python("""
I, S = trial.Item, trial.Screen
s = S("a", [I("e1", "button", "Settings\\nTab 3 of 3"), I("e2", "button", "System"), I("e3", "button", "System"), I("e4", "button", ""),
            I("e5", "text", "Theme"), I("e6", "button", "Theme · Device"), I("e7", "text_field", "", "oat", field=True), I("e8", "text", "15 tasks")])
def f(name):
    try: return trial.find(s, name).ref
    except trial.Stopped as e: return str(e)
for name in ("Settings", "System", "System#2", "unnamed button#1", "Theme", "field#1", "@e3", "@e9", "5 tasks", "Nothing"): print(name, "->", f(name))
print(repr(trial.missing({"shows": ["5 tasks"], "hides": ["System"], "typed": ["oat"], "once": ["System"]}, S(trial.APP, s.items))))
print(repr(trial.missing({"shows": ["Theme"]}, S("com.android.settings", s.items))))
""")
        for line in ("Settings -> e1", "System -> 2 things are called", "System#2 -> e3", "unnamed button#1 -> e4", "Theme -> e5", "field#1 -> e7", "@e3 -> e3",
                     "@e9 -> @e9 isn't on the screen now", '5 tasks -> nothing on the screen is called', '"5 tasks" isn\'t there; "System" is still there; "System" is there 2 times, not once',
                     "com.android.settings is in front"):
            self.assertIn(line.replace("'", "\\'") if line.startswith('"') else line, out)

    def test_no_other_program_ever_sees_a_key(self):
        self.python("trial.begin(1)", AGENT_API_KEY="secret")
        self.assertFalse(os.path.exists(f"{self.dir.name}/leaked"))

    def test_each_goal_has_a_budget_of_its_own(self):
        """A model that wastes everything on the first goal must not cost the second one its path."""
        class Model(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                turn = sum(m["role"] == "assistant" for m in body["messages"])
                hard = "never" in body["messages"][1]["content"]
                command = "look" if hard else ['tap "Cancel"', 'tap "Settings"', "done", 'tap "System#1"', "tap Dark", "done"][turn]
                call = {"id": f"c{turn}", "type": "function", "function": {"name": "phone", "arguments": json.dumps({"command": command})}}
                answer = json.dumps({"usage": {"total_tokens": 400}, "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]}).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(answer)
            def log_message(self, format, *args): pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        out = self.python("""
import agent
print(1, repr(agent.record(1, {"goal": "never reached", "done": {"shows": ["x"]}})))
print(2, repr(agent.record(2, {"goal": "the dark theme", "done": {"shows": ["Dark", "General"], "hides": ["Light"]}})))
""", AGENT_API_KEY="secret", AGENT_MODEL="m", AGENT_BASE_URL=f"http://127.0.0.1:{server.server_port}", MAX_TURNS="30", MAX_TOKENS="3000")
        self.assertIn("1 'the agent used all its tokens'", out)
        self.assertIn("2 ''", out)
        with open(f"{self.dir.name}/paths/agent-2.jsonl") as f:
            log = f.read()
        self.assertIn('isn\'t there', log, "`done` too early says what is missing")
        self.assertFalse(os.path.exists(f"{self.dir.name}/leaked"))

    def test_agent_device_waits_for_each_target_and_keeps_what_it_knows_beside_its_step(self):
        out = self.python(r'''
ad = """context platform=android device="trial" kind=emulator theme=unknown
open "org.example.notes" --relaunch
# agent-device:target-v1 {"role":"button","label":"Cancel"}
press "role=\\"button\\" label=\\"Cancel\\" || label=\\"Cancel\\""
scroll "down"
screenshot "/paths/1.last.png"
press 60 100
# agent-device:target-v1 {"role":"edittext"}
fill "role=\\"edittext\\" editable=true" "Buy oat milk"
close
"""
trial.phone.call = lambda *a, **k: open(trial.PATHS + "/1.ad", "w").write(ad)
trial.phone.save(1)
print(open(trial.PATHS + "/1.path.ad").read())
trial.phone.call = lambda *a, **k: (_ for _ in ()).throw(trial.Stopped("Error (COMMAND_FAILED): press @e24 left org.example.notes and foregrounded com.android.settings."))
try: trial.phone.tap(trial.Item("e24", "button", "All files access"))
except trial.Stopped as e: print("lost:", e)
''', CONTROLLER="agent-device")
        lines = out.splitlines()
        at = lines.index('press "role=\\"button\\" label=\\"Cancel\\" || label=\\"Cancel\\""')
        self.assertEqual(lines[at - 3], 'wait "role=\\"button\\" label=\\"Cancel\\" || label=\\"Cancel\\"" 10000')
        self.assertEqual(lines[at - 2], "wait stable", "it saw the target while the screen before was still going away")
        self.assertNotIn("screenshot", out, "a replay would write over the recording's own picture")
        self.assertEqual(lines[lines.index("press 60 100") - 1], "wait stable")
        self.assertTrue(lines[at - 1].startswith("# agent-device:target-v1"))
        self.assertEqual(lines[at + 1:at + 3], ["wait stable", 'scroll "down"'])
        self.assertIn("lost: it may have happened, and it isn't in the path any more", out)

    def test_the_second_text_of_a_row_is_read_and_a_placeholder_is_not(self):
        """The picture showed "App theme: Dark", and the word was in a part of the answer nobody read."""
        out = self.python("""
import json, types
rows = [{"ref": "e1", "role": "button", "label": "App theme", "value": None, "hint": "Dark", "state": "ENABLED"},
        {"ref": "e2", "role": "text_field", "label": "Email", "value": None, "hint": "name@example.com", "state": "ENABLED"}]
trial.phone.call = lambda *a, **k: types.SimpleNamespace(stdout=json.dumps({"header": {"app": {"id": trial.APP}}, "elements": rows}))
s = trial.phone.screen()
print([i.text for i in s.items], repr(trial.missing({"shows": ["App theme", "Dark"]}, s)))
print(trial.missing({"typed": ["name@example.com"]}, s))
""")
        self.assertIn("['App theme Dark', 'Email'] ''", out)
        self.assertIn('no text field says "name@example.com"', out)

    def test_a_recording_never_starts_behind_another_screen(self):
        out = self.python("""
home = trial.os.environ["PRETEND"]
open(home + "/panel", "w").close(); print(trial.begin(1).app)
open(home + "/panel-stays", "w").close(); open(home + "/panel", "w").close()
try: trial.begin(1); print("recorded")
except trial.Stopped as e: print("refused:", e)
""")
        self.assertEqual(out.splitlines()[0], "org.example.notes", "the panel is closed first")
        self.assertIn("refused: the app isn't in front", out)

    def test_a_field_without_a_name_is_typed_into_where_the_cursor_is(self):
        """Kept by its place, it was missed as soon as the keyboard moved the window."""
        out = self.python("""
trial.phone.call = lambda *a, **k: print(a)
for item in (trial.Item("e1", "text_field", "", field=True, state="ENABLED | FOCUSED"), trial.Item("e2", "text_field", "Name", field=True, state="ENABLED | FOCUSED"),
             trial.Item("e3", "text_field", "", field=True, state="ENABLED")): trial.phone.type("oat", item)
""")
        self.assertEqual(out.splitlines(), ["('type', 'oat')", "('type', 'oat', '--into', '@e2')", "('type', 'oat', '--into', '@e3')"])

    def test_a_step_that_may_be_missing_from_the_path_spoils_it_until_a_restart(self):
        """AnkiDroid froze for a moment at the first tap. The tap went through, and agent-device left it out of the path."""
        out = self.python("""
trial.phone.call = lambda *a, **k: (_ for _ in ()).throw(trial.Stopped("Error (COMMAND_FAILED): Android app ANR blocked press"))
try: trial.phone.tap(trial.Item("e1", "button", "Get started"))
except trial.Stopped as e: print("told:", e)
trial.arrived = lambda done: ""
try: trial.end(1, {}); print("saved")
except trial.Stopped as e: print("refused:", e)
trial.fresh = trial.phone.open = lambda *a: None
trial.settled = lambda *a: trial.Screen(trial.APP, [])
trial.keep = lambda *a: None
trial.begin(1); trial.phone.save = lambda n: print("kept")
trial.end(1, {})
""", CONTROLLER="agent-device")
        self.assertIn("refused: a step may be missing from the path", out)
        self.assertTrue(out.strip().endswith("kept"), "a restart begins a new path")

    def test_a_recording_that_failed_is_tried_again_and_a_replay_is_not(self):
        """The first replay counts. How often it took to record the path is told, and says nothing about the path."""
        d = self.dir.name
        with open(f"{d}/goals.json", "w") as f:
            json.dump({"notes": {"allow": ["android.permission.POST_NOTIFICATIONS"], "goals": [{"goal": "dark", "done": {"shows": ["Dark", "General"]}, "path": [["tap", "Cancel"], ["tap", "Settings"], ["tap", "System#1"], ["tap", "Dark"]],
                "path_ios": [["tap", "only on an iPhone"]]}]}}, f)
        open(f"{d}/slow-once", "w").close()  # the first launch doesn't answer
        out = subprocess.run([sys.executable, f"{HERE}/measure.py", "fixed", "notes", "app.apk"], env={**self.env, "GOALS": f"{d}/goals.json"}, capture_output=True, text=True, timeout=170).stdout
        self.assertIn("recorded 1 at try 2", out)
        self.assertIn("1 of 1 first replays finished", out)
        with open(f"{d}/calls") as f:
            self.assertIn("pm grant org.example.notes android.permission.POST_NOTIFICATIONS", f.read(), "goals.json says who gets it")

    def test_on_an_iphone_a_fresh_start_installs_the_app_again(self):
        """Clearing the app's folder left its preferences, which the simulator keeps in memory. Habo's welcome never came back."""
        d = self.dir.name
        with open(f"{d}/bin/xcrun", "w") as f:
            f.write(f'#!/bin/sh\necho "$@" >> {d}/xcrun\n')
        os.chmod(f"{d}/bin/xcrun", 0o755)
        for controller in ("phonedriver", "agent-device"):
            open(f"{d}/xcrun", "w").close()
            self.python("""
trial.phone.call = trial.phone.clear = lambda *a, **k: None
trial.install("Notes.app"); open(trial.os.environ["PRETEND"] + "/xcrun", "w").close()
trial.fresh()
""", CONTROLLER=controller, PLATFORM="ios")
            with open(f"{d}/xcrun") as f:
                did = [line.split()[1] for line in f]
            self.assertEqual(did, ["terminate", "uninstall", "install", "keychain", "privacy"], controller)

    def test_only_an_app_that_needs_a_permission_gets_it(self):
        """Given to every app, it took away Habo's own question, and with it the first step of all five paths."""
        out = self.python("""
trial.phone.clear = lambda: None
trial.phone.shell = lambda command: (print(command), "0")[1]
trial.fresh(); print("--"); trial.allowed = ["android.permission.POST_NOTIFICATIONS"]; trial.fresh()
""")
        without, with_it = out.split("--")
        self.assertNotIn("pm grant", without)
        self.assertIn("pm grant org.example.notes android.permission.POST_NOTIFICATIONS", with_it)

    def test_a_scroll_that_could_not_start_becomes_a_flick(self):
        """On Habo's settings, agent-device's iPhone half finds nothing to scroll and says so before it touches anything."""
        out = self.python("""
def call(*a, **k):
    if a[0] == "scroll": raise trial.Stopped(why)
    print(*a)
trial.phone.call = call
trial.phone.nodes = lambda *flags: ("", [{"rect": {"x": 0, "y": 100, "width": 400, "height": 800}}])
why = "Error (COMMAND_FAILED): scroll could not resolve a usable interaction frame. May have reached the device."
trial.do("scroll", "down"); trial.do("scroll", "up"); trial.do("swipe", "left"); print("spoiled:", repr(trial.spoiled))
trial.spoiled = "an earlier step"; trial.do("scroll", "down"); print("spoiled:", trial.spoiled)
trial.spoiled = ""; why = "agent-device scroll didn't answer in 120 seconds"
try: trial.do("scroll", "down"); print("went on")
except trial.Stopped: print("spoiled:", trial.spoiled)
""", CONTROLLER="agent-device")
        self.assertEqual(out.splitlines(), ["swipe 200 700 200 300 --settle", "swipe 200 300 200 700 --settle", "swipe 340 500 60 500 --settle", "spoiled: ''",
                                            "swipe 200 700 200 300 --settle", "spoiled: an earlier step", "spoiled: agent-device scroll didn't answer in 120 seconds"])

    def test_the_iphones_own_question_is_answered_for_both(self):
        """Lichess asks to send notifications. phonedriver says yes by itself, and agent-device never got past the question."""
        code = """
trial.run = lambda *a, **k: None
trial.do = lambda *a: print(*a)
trial.phone.open(1); print("--"); trial.allowed = ["android.permission.POST_NOTIFICATIONS"]; trial.phone.open(1)
"""
        self.assertEqual(self.python(code, CONTROLLER="agent-device", PLATFORM="ios").splitlines(), ["--", "tap Allow"])
        self.assertEqual(self.python(code, CONTROLLER="agent-device").splitlines(), ["--"], "on Android it was given beforehand")

    def test_an_iphone_follows_its_own_path_where_the_app_differs(self):
        """LocalSend's colour button says "System" on Android and "LocalSend" on an iPhone."""
        code = "import sys; sys.argv = ['measure.py', 'fixed', 'x', 'y']\nimport ast, os\ns = open(os.environ['PYTHONPATH'] + '/measure.py').read()\n" \
               "f = next(n for n in ast.parse(s).body if getattr(n, 'name', '') == 'path_of'); exec(compile(ast.Module([f], []), 'm', 'exec'))\n" \
               "print(path_of({'path': [1], 'path_ios': [2]}), path_of({'path': [1]}))"
        self.assertEqual(self.python(code).strip(), "[1] [1]")
        self.assertEqual(self.python(code, PLATFORM="ios").strip(), "[2] [1]")

    def test_the_facts_script_runs_on_a_mac(self):
        """macOS has no `timeout`, so the first iPhone round kept 33 times "command not found" instead of an answer."""
        d = self.dir.name
        for tool in ("bash", "perl", "mkdir", "cat", "ls", "rm", "sleep", "env", "python3"):  # a computer without `timeout`
            os.symlink(shutil.which(tool), f"{d}/bin/{tool}")
        done = subprocess.run([f"{d}/bin/bash", f"{HERE}/facts.sh", f"{d}/facts"], env={**self.env, "PATH": f"{d}/bin", "PLATFORM": "ios"}, capture_output=True, text=True, timeout=170)
        with open(f"{d}/facts/snapshot.txt") as f:
            answer = f.read()
        self.assertNotIn("not found", answer + done.stderr)
        self.assertIn('"header"', answer)

    def test_a_swipe_turns_a_page(self):
        """phonedriver's plain swipe drags half a screen and stops, so a page falls back."""
        out = self.python("trial.phone.call = lambda *a, **k: print(a)\ntrial.do('swipe', 'left')")
        self.assertEqual(out.strip(), "('swipe', 'left', '--fast', '--distance', '0.8')")

    def test_things_that_share_a_name_are_kept_by_their_place(self):
        out = self.python("""
I = trial.Item
s = trial.Screen(trial.APP, [I("e1", "button", "System", box=(10, 20, 100, 40)), I("e2", "button", "System", box=(10, 80, 100, 40)), I("e3", "button", "Send", box=(0, 0, 10, 10)),
                             I("e4", "button", "", box=(300, 60, 40, 40)), I("e5", "button", "Theme Device", box=(0, 200, 400, 60))])
trial.phone.act = lambda *a: print(a)
trial.phone.screen = lambda: s
for name in ("System#2", "Send", "unnamed button#1", "Theme~right", "Theme~top"): trial.do("tap", name)
f = trial.Screen(trial.APP, [I("e6", "edittext", "", field=True, box=(0, 0, 400, 60)), I("e7", "edittext", "", field=True, box=(0, 100, 400, 60)), I("e8", "edittext", "Author", field=True, box=(0, 200, 400, 60))])
trial.phone.screen = lambda: f
for name in ("field#2", "Author"): trial.do("type", "Dune", name)
""", CONTROLLER="agent-device")
        self.assertEqual(out.splitlines(), ["('press', '60', '100', '--settle')", "('press', '@e3', '--settle')", "('press', '320', '80', '--settle')", "('press', '368', '230', '--settle')", "('press', '200', '215', '--settle')",
                                            "('fill', '200', '130', 'Dune', '--settle')", "('fill', '@e8', 'Dune', '--settle')"])

    def test_a_film_that_was_cut_short_is_no_film(self):
        out = self.python("""
trial.phone.film(trial.PATHS + "/f.mp4"); trial.phone.stop_film()
whole = open(trial.PATHS + "/f.mp4", "rb").read()
print(trial.film_length(trial.PATHS + "/f.mp4"))
pictures = (108).to_bytes(4, "big") + b"mdat" + bytes(100)
for film in (whole + pictures, whole[:-3], whole[:12], b"", whole + pictures[:60]):
    with open(trial.PATHS + "/f.mp4", "wb") as f: f.write(film)
    print(trial.film_length(trial.PATHS + "/f.mp4"))
""")
        self.assertEqual(out.split(), ["9.0", "9.0", "0", "0", "0", "0"], "the last one has its length, and not all of its pictures")

    def test_every_goal_can_be_checked_and_every_app_has_goals(self):
        with open(f"{HERE}/goals.json") as g, open(f"{HERE}/apps.json") as a:
            goals, apps = json.load(g), json.load(a)
        for name in apps:
            self.assertEqual(len(goals[name]["goals"]), 5, name)
            for goal in goals[name]["goals"]:
                self.assertTrue(goal["done"].get("shows") or goal["done"].get("once"), "an end that an empty screen would pass")
                self.assertTrue(goal["path"] and goal["goal"])
                self.assertNotEqual(goal.get("path_ios"), goal["path"], "an iPhone's own path is only for where the app itself differs")


if __name__ == "__main__":
    unittest.main()
