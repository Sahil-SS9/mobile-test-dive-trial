#!/usr/bin/env python3
"""The testing agent for milestone 3, on an OpenAI-compatible model (Ollama Cloud).

It gets one tool, `phone`, which runs the phone script beside this file. It reads the job from a
brief (explore.md) and a goals file, and stops when the model gives a final answer or runs out of turns.
"""
import argparse, json, os, shlex, subprocess, sys, time, urllib.error, urllib.request

BASE = (os.environ.get("AGENT_BASE_URL") or os.environ.get("OLLAMA_BASE_URL", "https://ollama.com/v1")).rstrip("/")
KEY = os.environ.get("AGENT_API_KEY") or os.environ.get("OLLAMA_API_KEY")
PHONE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone")
ALLOWED = {"begin", "look", "tap", "type", "scroll", "swipe", "back", "enter", "end"}
TOOL = {
    "type": "function",
    "function": {
        "name": "phone",
        "description": "Run one command on the phone. The only way to see or touch the phone.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string",
                         "description": 'One command, such as: begin 1 | look | tap "@e5" | type "Ada" "@e3" | scroll down | back | enter | end 1 "words"'}},
            "required": ["command"],
        },
    },
}


def ask(model, messages, timeout):
    body = json.dumps({"model": model, "messages": messages, "tools": [TOOL], "tool_choice": "auto", "stream": False}).encode()
    req = urllib.request.Request(BASE + "/chat/completions", data=body, headers={
        "Authorization": "Bearer " + KEY, "Content-Type": "application/json",
        # some providers sit behind Cloudflare, which turns away Python's default name
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept": "application/json"})
    for attempt in range(10):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as x:
            text = x.read()[:300].decode("utf-8", "replace")
            if x.code in (429, 500, 502, 503, 504) and attempt < 9:
                wait = 20 * (attempt + 1) # a free-tier rate limit clears by itself; wait it out
                retry = x.headers.get("retry-after") if x.headers else None
                try: wait = max(wait, int(retry))
                except (TypeError, ValueError): pass
                print(f"(waiting {wait}s: HTTP {x.code})", file=sys.stderr); sys.stderr.flush()
                time.sleep(wait); continue
            raise SystemExit(f"the model refused: HTTP {x.code}: {text}")
        except (urllib.error.URLError, TimeoutError) as x:
            if attempt < 9:
                time.sleep(5 * (attempt + 1)); continue
            raise SystemExit(f"the model didn't answer: {x}")


def compact(messages, keep=14):
    """Keep the recent turns whole; shorten older tool output, which only repeats screens that are gone."""
    out = [messages[0]]
    cut = len(messages) - keep
    for i, m in enumerate(messages[1:], 1):
        if i <= cut:
            m = dict(m)
            if m.get("role") == "tool":
                m["content"] = m.get("content", "")[:200] + " …(earlier screen omitted)"
            elif m.get("role") == "assistant" and m.get("content"):
                m["content"] = m["content"][:300]
        out.append(m)
    return out


def run_phone(command):
    """Run the phone script with a command split into words, never through a shell."""
    try:
        words = shlex.split(command)
    except ValueError as x:
        return f"refused: the command can't be read ({x}). The phone commands are: begin 1, look, tap, type, scroll, back, enter, end."
    if not words or words[0] not in ALLOWED:
        return "refused: there is no such phone command. Use: begin 1 | look | tap <@e5 or name> | type <text> <@e5 or name> | scroll down | scroll up | back | enter | end 1 \"words\"."
    try:
        r = subprocess.run([PHONE, *words], capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return "the phone took longer than four minutes to answer."
    out = (r.stdout + (("\n" + r.stderr) if r.stderr.strip() else "")).strip()
    return (out or f"(done, exit {r.returncode})")[:6000]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("brief"); p.add_argument("goals")
    p.add_argument("--model", default=os.environ.get("AGENT_MODEL", "glm-5.4"))
    p.add_argument("--max-turns", type=int, default=120)
    p.add_argument("--max-tokens", type=int, default=2000000, help="stop after this many prompt tokens in total")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--out", default="")
    a = p.parse_args()
    if not KEY:
        raise SystemExit("no OLLAMA_API_KEY")
    goals = [l.split(".", 1)[1].strip() if l[:1].isdigit() else l for l in open(a.goals) if l.strip() and not l.startswith("#")]
    numbered = "\n".join(f"{i}. {g}" for i, g in enumerate(goals, 1))
    system = open(a.brief).read() + "\n\n# The goals\n\n" + numbered
    messages = [{"role": "system", "content": system}, {"role": "user", "content": "Begin."}]
    turns = calls = prompt_tokens = completion_tokens = nudges = 0
    final = ""
    log = open(a.out + ".messages.jsonl", "w") if a.out else None
    while turns < a.max_turns and prompt_tokens < a.max_tokens:
        turns += 1
        reply = ask(a.model, compact(messages), a.timeout)
        u = reply.get("usage") or {}
        prompt_tokens += int(u.get("prompt_tokens") or 0)
        completion_tokens += int(u.get("completion_tokens") or 0)
        msg = reply["choices"][0]["message"]
        messages.append({k: msg[k] for k in ("role", "content", "tool_calls") if msg.get(k) is not None})
        if not msg.get("tool_calls"):
            final = (msg.get("content") or "").strip()
            if log: log.write(json.dumps({"turn": turns, "final": final}) + "\n")
            # Some models stop after one path. Ask them to carry on until every goal has its path saved.
            saved = set()
            base = os.environ.get("PATHS")
            if base and os.path.isdir(base):
                saved = {i for i in range(1, len(goals) + 1) if os.path.exists(os.path.join(base, f"{i}.ends"))}
            missing = [i for i in range(1, len(goals) + 1) if i not in saved]
            if missing and turns < a.max_turns - 2 and nudges < 8:
                nudges += 1
                messages.append({"role": "user", "content": "Paths saved so far: " + (", ".join(map(str, sorted(saved))) or "none") +
                                 ". Not saved yet: " + ", ".join(map(str, missing)) +
                                 ". Use the phone tool to do those goals and end each with `phone end <number> \"words\"`. Do not stop until all are saved."})
                if log: log.write(json.dumps({"turn": turns, "nudge": missing}) + "\n")
                continue
            break
        for tc in msg["tool_calls"]:
            calls += 1
            try:
                cmd = json.loads(tc["function"].get("arguments") or "{}").get("command", "")
            except json.JSONDecodeError:
                cmd = ""
            result = run_phone(cmd)
            print(f"[{turns}] phone {cmd!r} -> {result.splitlines()[0] if result else ''}"[:300], file=sys.stderr)
            if log:
                log.write(json.dumps({"turn": turns, "command": cmd}) + "\n"); log.flush()
            messages.append({"role": "tool", "tool_call_id": tc.get("id", "x"), "content": result})
    summary = {"model": a.model, "turns": turns, "calls": calls, "prompt_tokens": prompt_tokens,
               "completion_tokens": completion_tokens, "final": final, "stopped_early": not final}
    if a.out:
        open(a.out, "w").write(json.dumps(summary))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
