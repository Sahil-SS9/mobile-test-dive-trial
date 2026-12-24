"""Moves one phone, keeps the steps as a path, and replays that path.

Both controllers sit behind the same commands and the same rules, so a difference in the results is a difference
between the controllers. Reads PLATFORM, CONTROLLER, APP, PHONE and PATHS from the environment.
"""
import collections, glob, json, os, re, shlex, shutil, struct, subprocess, time

PLATFORM, CONTROLLER = os.environ["PLATFORM"], os.environ["CONTROLLER"]
APP, PHONE, PATHS = os.environ["APP"], os.environ["PHONE"], os.environ["PATHS"]
SHARED = "/storage/emulated/0"  # where an Android app can save files that clearing the app doesn't remove
SEEN = "/data/local/tmp/mobile-test-dive"
SLOW = 3 if PLATFORM == "ios" else 1  # GitHub's free Macs take minutes for what the Android emulator does in seconds
allowed = []  # permissions the app gets beforehand, from goals.json
spoiled = ""  # why the path being recorded can't be saved any more


class Stopped(Exception):
    """A step didn't work. The message says why."""


def run(args, limit=120, check=True):
    limit *= SLOW
    """Runs a program without a shell, so words from an app can't become a command. It never sees a key of ours."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET", k)}
    try:
        done = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=limit, env=env)
    except subprocess.TimeoutExpired:
        raise Stopped(f"{' '.join(args[:2])} didn't answer in {limit} seconds")
    if check and done.returncode:
        raise Stopped(why(done) or f"{' '.join(args[:2])} stopped with {done.returncode}")
    return done


def why(done):
    """The line that says what went wrong."""
    lines = [l.strip() for l in (done.stderr + "\n" + done.stdout).splitlines() if l.strip()]
    told = [l for l in lines if re.search(r"error|refused|failed|crashed|not responding|diverg", l, re.I)]
    return (told or lines or [""])[0][:300]


def plain(text):
    """One line, with single spaces. The controllers put a line break or a dot between the parts of a label."""
    return re.sub(r"\s+", " ", re.sub(r"\s*[\n·]\s*", " ", text or "")).strip()


def says(text, words):
    """Whole words only: "5 tasks" isn't in "15 tasks"."""
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(words)}(?![A-Za-z0-9])", text) is not None


class Item:
    def __init__(self, ref, role, label, value="", field=False, state="", box=(0, 0, 0, 0)):
        self.ref, self.role, self.label, self.field, self.state, self.box = ref, role or "item", plain(label), field, state, box
        self.alone = bool(self.label)  # a screen says no when two things share the name
        value = plain(value)
        self.text = self.label if value in ("", self.label) else f"{self.label} {value}".strip()

    def place(self, along=0.5, down=0.5):
        x, y, w, h = self.box
        return round(x + w * along), round(y + h * down)

    def line(self):
        return " ".join(p for p in (f"@{self.ref}", self.role, json.dumps(self.text, ensure_ascii=False), self.state) if p)


class Screen:
    """`items` can be used by number. `words` is everything that can be read, which may be more."""

    def __init__(self, app, items, words=None):
        self.app, self.items, self.words = app, items, items if words is None else words
        named = collections.Counter(i.label for i in items)
        for i in items:
            i.alone = bool(i.label) and named[i.label] == 1

    def text(self):
        numbered = {i.text for i in self.items}
        rest = [f"- {json.dumps(i.text, ensure_ascii=False)}" for i in self.words if i.text and i.text not in numbered]
        return "\n".join([f"app {self.app}"] + [i.line() for i in self.items] + rest)


TAPPABLE = re.compile(r"button|switch|check|radio|tab|menu|link|cell|field|textbox|edit|row|option", re.I)


def find(screen, name):
    """The one item a person would mean. "System#2" is the second one called System, "field#1" the first text field and
    "unnamed button#1" the first button without a name."""
    if name.startswith("@"):
        found = [i for i in screen.items if i.ref == name[1:]]
        if not found:
            raise Stopped(f"{name} isn't on the screen now")
        return found[0]
    m = re.fullmatch(r"(.+?)#(\d+)", name)
    want, nth = (m[1], int(m[2])) if m else (name, 0)
    if want == "field":
        found = [i for i in screen.items if i.field]
    elif want.startswith("unnamed "):
        found = [i for i in screen.items if not i.text and want[8:] in i.role]
    else:
        same = plain(want)
        for test in (lambda i: i.label == same, lambda i: i.label.startswith(same + " "), lambda i: says(i.text, same)):
            found = [i for i in screen.items if test(i)]
            found = [i for i in found if TAPPABLE.search(i.role)] or found
            if found:
                break
    if len(found) < max(nth, 1):
        raise Stopped(f'nothing on the screen is called "{name}"')
    if not nth and len(found) > 1:
        raise Stopped(f'{len(found)} things are called "{want}". Say "{want}#1" for the first one')
    return found[max(nth, 1) - 1]


def missing(done, screen):
    """Why this screen isn't the end of the path, or nothing when it is. The end is fixed before anyone records."""
    told = [f'"{w}" isn\'t there' for w in done.get("shows", []) if not any(says(i.text, w) for i in screen.words)]
    told += [f'"{w}" is still there' for w in done.get("hides", []) if any(says(i.text, w) for i in screen.words)]
    told += [f'no text field says "{w}"' for w in done.get("typed", []) if not any(i.field and says(i.text, w) for i in screen.words)]
    for w in done.get("once", []):
        n = len({(i.ref, i.text) for i in screen.items if not i.field and says(i.text, w)})
        if n != 1:
            told.append(f'"{w}" is there {n} times, not once')
    if screen.app and screen.app != APP:
        told.append(f"{screen.app} is in front")
    return "; ".join(told)


class PhoneDriver:
    def __init__(self):
        os.environ["PHONEDRIVER_DEVICE"] = ("android:" if PLATFORM == "android" else "sim:") + PHONE

    def call(self, *args, limit=120, check=True):
        return run(["phonedriver", *args], limit, check)

    def install(self, file):
        if PLATFORM == "android":
            self.call("apps", "install", file, limit=600)

    def shell(self, command):
        return self.call("shell", command, check=False).stdout

    def rest(self): pass
    def clear(self): self.call("apps", "clear", APP)

    def open(self, n):
        self.call("expect", "alerts:allow")
        self.call("launch", APP, "--restart")

    def screen(self):
        for _ in range(5):
            answer = json.loads(self.call("snapshot", "--json").stdout)
            head = answer["header"]
            if not any(head.get(k) for k in ("cut", "too_large", "unread")):
                break
            time.sleep(1)
        else:
            raise Stopped("the whole screen couldn't be read")
        items = []
        for e in answer["elements"]:
            role = str(e.get("role") or "")
            state = e.get("state")
            state = " ".join(state) if isinstance(state, list) else state if isinstance(state, str) else ""
            field, b = bool(re.search(r"field|textbox", role)), e.get("bounds") or {}
            # The second text of a row, such as "Dark" beside "App theme", comes as its hint. A field's hint is a placeholder.
            value = " ".join(v for v in (e.get("value"), None if field else e.get("hint")) if v)
            items.append(Item(str(e["ref"]).lstrip("@"), role, e.get("label"), value, field, state, [b.get(k, 0) for k in "xywh"]))
        return Screen((head.get("app") or {}).get("id") or "", items)

    def tap(self, item): self.tap_at(f"@{item.ref}")

    def tap_at(self, *place):
        answer = self.call("tap", ",".join(map(str, place)), "--json").stdout
        reason = (json.loads(answer).get("nochange") or {}).get("reason")
        if reason in ("covered", "no_tap", "not_responding", "behind"):
            raise Stopped(f"the tap didn't land: {reason}")

    def type(self, text, item):
        # A field without a name is kept by its place, and the keyboard moves it. The cursor is in it already, so no place is needed.
        here = not item.label and "FOCUSED" in item.state
        self.call("type", text, *([] if here else ["--into", f"@{item.ref}"]))

    def scroll(self, way): self.call("scroll", way)
    def swipe(self, way): self.call("swipe", way, "--fast", "--distance", "0.8")  # a flick. A plain swipe drags half a screen and stops
    def back(self): self.call("press", "back")
    def enter(self): self.call("press", "enter")

    def save(self, n):
        self.call("bug", "-o", f"{PATHS}/{n}.html")
        steps = [json.loads(l) for l in open(f"{PATHS}/{n}.steps") if l.strip()]
        kind = lambda s: ((s.get("params") or {}).get("action") or {}).get("kind")
        opened = [i for i, s in enumerate(steps) if kind(s) == "launch"]
        if not opened:
            raise Stopped("the path has no beginning")
        path = []
        for step in steps[opened[-1]:]:
            if step["method"] != "act":
                continue
            # A replay looks for its next target once, straight after the last step. The person or agent who recorded it
            # had waited for the screen, so the replay has to wait too.
            if path:
                action = step["params"]["action"]
                target = action.get("target") or action.get("into") or {}
                named = target.get("text") or target.get("id")
                path.append({"method": "wait", "params": {"condition": {"appears": target} if named else {"settled": True}, "timeout_ms": 10000 * SLOW}})
            path.append(step)
        shutil.move(f"{PATHS}/{n}.steps", f"{PATHS}/{n}.recorded")
        with open(f"{PATHS}/{n}.path", "w") as f:
            f.writelines(json.dumps(s) + "\n" for s in path)

    def replay(self, n):
        done = self.call("replay", f"{PATHS}/{n}.path", "--any-build", "--expect", "alerts:allow", limit=600, check=False)
        crashed = re.search(r"(crashed|not responding): .*", done.stdout)
        return done, crashed[0][:200] if crashed else why(done) if done.returncode else ""

    def film(self, to): self.call("record", "start", "--ripples", "-o", to)
    def stop_film(self): self.call("record", "stop", limit=240)
    def picture(self, to): self.call("screenshot", to)


class AgentDevice:
    def __init__(self):
        # One background service for everything. Without this, `replay` starts another, which keeps hold of the phone.
        os.environ["AGENT_DEVICE_STATE_DIR"] = os.path.expanduser("~/.agent-device")
        os.environ["AGENT_DEVICE_NO_UPDATE_NOTIFIER"] = "1"
        self.on = ["--platform", "android", "--serial", PHONE] if PLATFORM == "android" else ["--platform", "ios", "--udid", PHONE]

    def call(self, *args, limit=120, check=True, session=True):
        return run(["agent-device", *args, *(["--session", "trial"] if session else self.on)], limit, check)

    def install(self, file):
        if PLATFORM == "android":
            self.call("install", APP, file, limit=600, session=False)
        else:
            self.call("prepare", "ios-runner", "--timeout", "600000", limit=700, session=False)

    def shell(self, command):
        adb = shutil.which("adb") or f"{os.environ.get('ANDROID_HOME', '')}/platform-tools/adb"
        return run([adb, "-s", PHONE, "shell", command], check=False).stdout

    def rest(self): self.call("close", check=False)
    def clear(self): self.call("settings", "clear-app-state", APP, session=False)

    def open(self, n):
        run(["agent-device", "open", APP, "--relaunch", f"--save-script={PATHS}/{n}.ad", "--force", *self.on, "--session", "trial"], 240)
        if PLATFORM == "ios" and allowed:  # it can't be given beforehand here. As a step of its own, it's in the path too
            do("tap", "Allow")

    def nodes(self, *flags):
        # Without --force-full, a screen that hasn't changed comes back as a sentence with no items in it.
        answer = json.loads(self.call("snapshot", *flags, "--force-full", "--json").stdout)
        data = answer.get("data", answer)
        mine = [n for n in data["nodes"] if not n.get("systemBar") and not n.get("inputMethodWindow") and n.get("bundleId") != "com.android.systemui"]
        return data.get("appBundleId") or "", mine

    def screen(self):
        def item(n):
            role = str(n.get("kind") or n.get("role") or n.get("type") or "")
            state = [w for w, on in (("on", n.get("checked") is True), ("off", n.get("checked") is False), ("selected", n.get("selected")), ("disabled", n.get("enabled") is False)) if on]
            r = n.get("rect") or {}
            return Item(str(n.get("ref") or ""), role, n.get("label") or n.get("text"), n.get("value"), bool(n.get("editable")) or "field" in role, " ".join(state),
                        [r.get(k, 0) for k in ("x", "y", "width", "height")])
        app, every = self.nodes()
        # The numbers have to come from the interactive reading, taken last. A replay reads the screen that way, and
        # refuses a step whose surroundings were recorded from the full one.
        front, touch = self.nodes("-i")
        return Screen(front or app, [item(n) for n in touch if n.get("ref") and not n.get("inheritsLabel")], [item(n) for n in every])

    def act(self, *args):
        global spoiled
        try:
            self.call(*args)
        except Stopped as e:
            # It may have happened all the same, and agent-device keeps no step that failed: a tap that opened another app,
            # or one that the app took a moment to answer. A path without it can't be replayed.
            spoiled = str(e)
            raise Stopped(f"it may have happened, and it isn't in the path any more, so use restart: {e}")

    def tap(self, item):
        # It keeps a name and a role. When two things share those, its replay refuses to choose, so the place is kept instead.
        self.tap_at(f"@{item.ref}") if item.alone else self.tap_at(*item.place())

    def tap_at(self, *place): self.act("press", *map(str, place), "--settle")
    def type(self, text, item): self.act("fill", *([f"@{item.ref}"] if item.alone else map(str, item.place())), text, "--settle")
    def scroll(self, way):
        global spoiled
        before = spoiled
        try:
            self.act("scroll", way, "--settle")
        except Stopped as e:
            if "usable interaction frame" not in str(e):
                raise
            # Its iPhone half says this before it touches anything, on Habo's settings for one. A flick by place does the same.
            spoiled = before
            self.flick(*{"down": (0.5, 0.75, 0.5, 0.25), "up": (0.5, 0.25, 0.5, 0.75)}[way])

    def back(self): self.act("back", "--settle")
    def enter(self): self.act("keyboard", "enter")

    def swipe(self, way): self.flick(*{"left": (0.85, 0.5, 0.15, 0.5), "right": (0.15, 0.5, 0.85, 0.5)}[way])

    def flick(self, x1, y1, x2, y2):
        """From one place to another, each as a share of the screen."""
        r = next(n["rect"] for n in self.nodes()[1] if n.get("rect"))
        at = lambda x, y: (str(round(r["x"] + r["width"] * x)), str(round(r["y"] + r["height"] * y)))
        self.act("swipe", *at(x1, y1), *at(x2, y2), "--settle")

    def save(self, n):
        self.call("close")
        if not os.path.exists(f"{PATHS}/{n}.ad"):
            raise Stopped("agent-device saved no path")
        path, notes = [], []
        for line in open(f"{PATHS}/{n}.ad").read().splitlines():
            if line.startswith("#"):
                notes.append(line)  # what it knows about the next step's target has to stay next to that step
                continue
            if line.startswith("screenshot"):
                continue  # ours, for the evidence. A replay would write over the recording's own picture
            # Its manual says a step looks for its target once, and to wait for the target first.
            target = re.match(r'(?:press|fill|longpress|click) ("(?:[^"\\]|\\.)*")', line)
            if target:
                path += [f"wait {target[1]} {10000 * SLOW}", "wait stable"]
            elif re.match(r"press|fill|scroll|swipe|back|keyboard", line):
                path.append("wait stable")
            path += notes + [line]
            notes = []
        os.rename(f"{PATHS}/{n}.ad", f"{PATHS}/{n}.recorded")
        with open(f"{PATHS}/{n}.path.ad", "w") as f:
            f.write("\n".join(path) + "\n")

    def replay(self, n):
        # The recording ends by closing the app. The end of the path has to stay on the screen.
        done = run(["agent-device", "replay", f"{PATHS}/{n}.path.ad", "--keep-session", "--timeout", str(300000 * SLOW), *self.on, "--session", "trial"], 400, False)
        return done, why(done) if done.returncode else ""

    def film(self, to): run(["agent-device", "record", "start", to, "--scope", "device", *self.on, "--session", "trial"], 120)
    def stop_film(self): self.call("record", "stop", limit=240)
    def picture(self, to): self.call("screenshot", to)


phone = PhoneDriver() if CONTROLLER == "phonedriver" else AgentDevice()


def simctl(*args, check=True): return run(["xcrun", "simctl", args[0], PHONE, *args[1:]], 300, check)


def put():
    """Installs the app on a simulator. agent-device gives up after two minutes, and a slow Mac can need longer."""
    for turn in range(3):
        try:
            return simctl("install", app_file)
        except Stopped:
            if turn == 2:
                raise
            time.sleep(20)


def install(file):
    global app_file
    app_file = file
    if PLATFORM == "ios":
        put()
    phone.install(file)
    if PLATFORM == "android":  # what was in shared storage before the app first ran
        phone.shell(f"mkdir -p {SEEN}; cd {SHARED} && find . -mindepth 1 -maxdepth 2 ! -path './Android*' | sort > {SEEN}/before")


def fresh():
    """The app as it was when it was installed. Clearing its data isn't enough: AnkiDroid keeps its cards in shared
    storage, so they came back after every clear. This emulator is only used for this app, so what's new there is its."""
    phone.rest()
    if PLATFORM == "ios":
        # Clearing the app's folder leaves its preferences, which the simulator keeps in memory. A new install has none.
        simctl("terminate", APP, check=False)
        simctl("uninstall", APP)
        put()
        simctl("keychain", "reset")  # this simulator has no other app of ours
        simctl("privacy", "reset", "all", check=False)
        return
    phone.clear()
    left = phone.shell(
        f"cd {SHARED} && find . -mindepth 1 -maxdepth 2 ! -path './Android*' | sort > {SEEN}/now; "
        f"comm -13 {SEEN}/before {SEEN}/now | while read -r f; do rm -rf \"$f\"; done; "
        f"find . -mindepth 1 -maxdepth 2 ! -path './Android*' | sort > {SEEN}/now; comm -13 {SEEN}/before {SEEN}/now | wc -l")
    if not re.search(r"(?m)^\s*0\s*$", left):
        raise Stopped(f"files the app left outside its own folder couldn't be removed: {plain(left)[:120]}")
    # Granted beforehand for both, because asking for it leads out of the app and into Android's own settings.
    phone.shell("cmd statusbar collapse")  # a notification panel that is down covers the app
    for permission in allowed:  # only phonedriver answers Android's own questions, and that isn't what is being compared
        phone.shell(f"pm grant {shlex.quote(APP)} {permission}")
    phone.shell(f"dumpsys package {shlex.quote(APP)} | grep -q android.permission.MANAGE_EXTERNAL_STORAGE && appops set {shlex.quote(APP)} MANAGE_EXTERNAL_STORAGE allow")


def settled(limit=20):
    """The screen once it has stopped changing."""
    last, end = None, time.time() + limit * SLOW
    while True:
        try:
            now = phone.screen()
        except (Stopped, ValueError, KeyError) as e:
            if time.time() > end:
                raise Stopped(f"the screen couldn't be read: {e}")
            now = None
        if now and now.items and last and [i.text for i in now.words] == [i.text for i in last.words]:
            return now
        if time.time() > end:
            return now or last or Screen("", [])
        last = now
        time.sleep(0.7)


def arrived(done, limit=12):
    """Why the path isn't at its end, or nothing. The end has to stay: a message that fades is no proof."""
    end = time.time() + limit * SLOW
    while True:
        told = missing(done, settled(6))
        if not told:
            time.sleep(4)
            told = missing(done, settled(6))
            return f"it was there for a moment and went: {told}" if told else ""
        if time.time() > end:
            return told


def words(screen): return [i.text for i in screen.words if i.text]


def begin(n):
    """Clears the app, opens it and starts keeping its steps."""
    global spoiled
    spoiled = ""
    for old in glob.glob(f"{PATHS}/{n}.*"):
        os.remove(old)
    fresh()
    phone.open(n)
    screen = settled()
    keep(n, "first", screen)
    if screen.app != APP and (screen.app or PLATFORM == "android"):
        raise Stopped(f"the app isn't in front. {screen.app or 'Something of the phone itself'} is")
    return screen


def keep(n, name, screen):
    """The words and the picture of one moment. A picture shows what a screen reader can't."""
    json.dump({"app": screen.app, "words": words(screen)}, open(f"{PATHS}/{n}.{name}.json", "w"), ensure_ascii=False, indent=1)
    open(f"{PATHS}/{n}.{name}.txt", "w").write(screen.text() + "\n")
    try:
        phone.picture(f"{PATHS}/{n}.{name}.png")
    except Stopped:
        pass


def do(action, *args):
    """One thing a person could do by hand. Waits up to ten seconds for whatever it names."""
    if action in ("tap", "type"):
        end = time.time() + 10 * SLOW
        name, _, part = args[-1].partition("~")
        while True:
            try:
                item = find(phone.screen(), name)
                break
            except Stopped:
                if time.time() > end:
                    raise
                time.sleep(0.7)
        if action == "type":
            phone.type(args[0], item)
        elif part == "right":  # where a wide row has its switch or its menu
            phone.tap_at(*item.place(along=0.92))
        elif part == "top":  # a row's name, when only that answers. A tap in the middle hits the value under it
            phone.tap_at(*item.place(down=0.25))
        else:
            phone.tap(item)
    elif action in ("scroll", "swipe"):
        getattr(phone, action)(args[0])
    elif action in ("back", "enter"):
        getattr(phone, action)()
    else:
        raise Stopped(f"there is no action called {action}")


def end(n, done):
    """Saves the path, if it's really at its end."""
    if spoiled:
        raise Stopped(f"a step may be missing from the path, so use restart: {spoiled}")
    told = arrived(done)
    if told:
        raise Stopped(f"this isn't the end of the path yet: {told}")
    keep(n, "last", settled())
    phone.save(n)
    open(f"{PATHS}/{n}.saved", "w").write("yes")


def replay(n, done, turn):
    """One replay from a fresh start, with a film and a picture. Returns whether it finished, why not, and what was
    different from the screen it was recorded on."""
    name = f"{PATHS}/{n}.replay-{turn}"
    try:
        fresh()
        phone.film(f"{name}.mp4")
    except Stopped as e:
        return "lost", f"it couldn't start: {e}", ""
    answer, told = "", ""
    try:
        result, told = phone.replay(n)
        answer = result.stdout + result.stderr
        told = told or arrived(done)
        screen = settled()
        keep(n, f"replay-{turn}", screen)
    except Stopped as e:
        told, screen = told or str(e), Screen("", [])
    finally:
        try:
            phone.stop_film()
        except Stopped as e:
            told = told or f"the film wasn't finished: {e}"
    open(f"{name}.answer.txt", "w").write(answer)
    if not told and not (is_picture(f"{name}.png") and film_length(f"{name}.mp4") > 0):
        told = "its picture or its film can't be opened"
    return ("lost" if told else "finished"), told, changed(n, screen)


def changed(n, screen):
    """What is on the replayed screen and wasn't on the recorded one, and the other way round. Numbers are ignored."""
    try:
        then = json.load(open(f"{PATHS}/{n}.last.json"))["words"]
    except OSError:
        return ""
    count = lambda lines: collections.Counter(re.sub(r"\d+", "0", l) for l in lines)
    a, b = count(then), count(words(screen))
    return "; ".join([f"+{l[:40]}" for l in (b - a)][:3] + [f"-{l[:40]}" for l in (a - b)][:3])


def is_picture(path):
    try:
        b = open(path, "rb").read()
    except OSError:
        return False
    return b.startswith(b"\x89PNG\r\n\x1a\n") and b.endswith(b"IEND\xaeB`\x82")


def film_length(path):
    """Seconds, or 0 for a film that was cut short. A recorder that was killed never writes the `moov` part, and a copy that
    stopped halfway ends in the middle of one."""
    def part(b, name):
        at, found = 0, None
        while at < len(b):
            size = struct.unpack(">I", b[at:at + 4])[0]
            head = 8
            if size == 1:
                size, head = struct.unpack(">Q", b[at + 8:at + 16])[0], 16
            size = size or len(b) - at
            if size < 8 or at + size > len(b):
                return None
            if b[at + 4:at + 8] == name:
                found = b[at + head:at + size]
            at += size
        return found
    try:
        head = part(part(open(path, "rb").read(), b"moov") or b"", b"mvhd")
        scale, length = struct.unpack(">II", head[12:20]) if head[0] == 0 else struct.unpack(">IQ", head[20:32])
        return length / scale
    except (OSError, TypeError, struct.error, ZeroDivisionError, IndexError):
        return 0
