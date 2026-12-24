"""The testing agent for milestone 3: any model behind an OpenAI-compatible address, with one tool, `phone`.

Each goal gets a conversation and a budget of its own. When all five shared one, the first goals used it up and the last
ones were counted as lost paths, which says nothing about a phone controller.
"""
import json, os, shlex, sys, time, urllib.error, urllib.request

import trial

BASE = os.environ["AGENT_BASE_URL"].rstrip("/")
MODEL = os.environ["AGENT_MODEL"]
KEY = os.environ.pop("AGENT_API_KEY")  # taken out, so that no program started from here can read it
TURNS = int(os.environ.get("MAX_TURNS") or 60)        # for one goal
TOKENS = int(os.environ.get("MAX_TOKENS") or 900000)  # for one goal
BRIEF = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "explore.md")).read()
USE = "restart | look | tap <name or @number> | type <text> <name or @number> | scroll up|down | swipe left|right | back | enter | done"
WANTS = {"restart": 0, "look": 0, "tap": 1, "type": 2, "scroll": 1, "swipe": 1, "back": 0, "enter": 0, "done": 0}
WAYS = {"scroll": ("up", "down"), "swipe": ("left", "right")}
TOOL = {"type": "function", "function": {
    "name": "phone", "description": "Does one thing on the phone, then shows the screen. The only way to see or touch the phone.",
    "parameters": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string", "description": f"One command: {USE}"}}}}}


def ask(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "tools": [TOOL], "tool_choice": "auto", "stream": False}).encode()
    request = urllib.request.Request(BASE + "/chat/completions", data=body, headers={
        "Authorization": "Bearer " + KEY, "Content-Type": "application/json", "Accept": "application/json",
        # Some providers sit behind Cloudflare, which turns away Python's default name.
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"})
    for attempt in range(8):
        try:
            with urllib.request.urlopen(request, timeout=300) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            told = e.read()[:300].decode("utf-8", "replace")
            if e.code not in (429, 500, 502, 503, 504) or attempt == 7:
                raise SystemExit(f"stopped: the model refused, HTTP {e.code}: {told}")
            time.sleep(min(300, 20 * (attempt + 1)))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 7:
                raise SystemExit(f"stopped: the model didn't answer: {e}")
            time.sleep(10 * (attempt + 1))


def shorter(messages, whole=8):
    """Old screens are gone, so only the newest are sent whole."""
    cut = len(messages) - whole
    return [{**m, "content": m["content"][:160] + " …(an earlier screen)"} if 1 < i < cut and m["role"] == "tool" else m
            for i, m in enumerate(messages)]


def act(command, n, goal):
    """Does one command and answers with the whole screen after it, so nothing has to be asked twice."""
    try:
        words = shlex.split(command)
    except ValueError as e:
        return f"refused: the command can't be read ({e}). Use: {USE}", False
    action, rest = (words[0], words[1:]) if words else ("", [])
    if action not in WANTS or len(rest) != WANTS[action] or (action in WAYS and rest[0] not in WAYS[action]):
        return f"refused. Use: {USE}", False
    try:
        if action == "restart":
            return "The app is as new, and the path starts again.\n" + trial.begin(n).text(), False
        if action == "done":
            trial.end(n, goal["done"])
            return "saved", True
        if action != "look":
            trial.do(action, *rest)
        return "ok\n" + trial.settled(8).text(), False
    except trial.Lost:
        raise
    except trial.Stopped as e:
        try:
            now = trial.settled(6).text()
        except trial.Stopped:
            now = "(it can't be read)"
        return f"That didn't work: {e}\nThe screen now:\n{now}", False


def record(n, goal):
    """Lets the model find its way to one goal. Returns why there's no path, or nothing when it was saved."""
    log = open(f"{trial.PATHS}/agent-{n}.jsonl", "w")
    note = lambda **what: (log.write(json.dumps(what, ensure_ascii=False) + "\n"), log.flush())
    used = turns = quiet = 0
    told = "the agent used all its turns"
    try:
        first = trial.begin(n).text()
        messages = [{"role": "system", "content": BRIEF},
                    {"role": "user", "content": f"The goal: {goal['goal']}\n\nThe app is open, and the path has started. The screen:\n{first}"}]
        while turns < TURNS:
            if used > TOKENS:
                told = "the agent used all its tokens"
                break
            turns += 1
            reply = ask(shorter(messages))
            used += int((reply.get("usage") or {}).get("total_tokens") or 0)
            message = reply["choices"][0]["message"]
            messages.append({k: message[k] for k in ("role", "content", "tool_calls") if message.get(k) is not None})
            if not message.get("tool_calls"):
                quiet += 1
                note(turn=turns, said=(message.get("content") or "")[:500])
                if quiet > 2 or "GIVE UP" in (message.get("content") or ""):
                    told = "the agent gave up"
                    break
                messages.append({"role": "user", "content": "The path isn't saved yet. Go on with the phone tool, and end with `done`. If the goal can't be reached, answer GIVE UP."})
                continue
            for call in message["tool_calls"]:
                try:
                    command = str(json.loads(call["function"].get("arguments") or "{}").get("command", ""))
                except (json.JSONDecodeError, AttributeError):
                    command = ""
                answer, saved = act(command, n, goal)
                note(turn=turns, command=command, answer=answer[:1500])
                if saved:
                    told = ""
                    return told
                messages.append({"role": "tool", "tool_call_id": call.get("id", "x"), "content": answer[:7000]})
    except trial.Stopped as e:
        told = str(e)
    finally:
        note(turns=turns, tokens=used, model=MODEL, ended=told or "saved")
        log.close()
        print(f"  goal {n}: {turns} turns, {used} tokens, {told or 'saved'}", file=sys.stderr, flush=True)
    try:
        trial.keep(n, "stuck", trial.settled(6))
    except trial.Stopped:
        pass
    return told
