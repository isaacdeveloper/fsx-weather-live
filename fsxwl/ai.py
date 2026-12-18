"""Questions to Claude, only when the pilot types one.

By default they go through the Claude Code installed on this PC (`claude -p`), which uses the
session you already have open: no key to store. Without it, the Anthropic Messages API is used with a
key from the ANTHROPIC_API_KEY environment variable or from coach.json (never from config.json, which
is committed). What is sent: the aircraft's name, its procedures, the flight state (speeds, altitude,
configuration, weight, wind) and the nearest METAR, plus your questions. Position and route are not sent.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"
CLI_MODEL = "sonnet"       # alias understood by Claude Code
CLI_TIMEOUT = 120
HISTORY_TURNS = 8
MAX_TOKENS = 450
SCREEN_TOKEN = "[[SCREEN]]"     # what Claude answers when it needs to see the cockpit


class AiError(Exception):
    pass


def load_key(base_dir):
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key
    try:
        with open(os.path.join(base_dir, "coach.json"), encoding="utf-8") as f:
            key = str(json.load(f).get("api_key", "")).strip()
    except (OSError, ValueError, AttributeError):
        return ""
    return "" if key.startswith("CHANGE-ME") else key


def system_prompt(ctx):
    lang = "Spanish" if ctx["lang"] == "es" else "English"
    return (
        "You are a professional airline flight instructor sitting next to the pilot in a flight simulator "
        "(Microsoft Flight Simulator X). The pilot is learning, so teach: say what to do now and, in one short "
        "sentence, why. Always answer in %s, in a few short sentences, as if you were speaking aloud: no "
        "markdown, no lists, no emojis.\n\n"
        "Rules:\n"
        "- Aircraft: %s (procedure profile: %s). Follow the procedures below; they are the reference for this "
        "aircraft. If the question is about something they do not cover, answer from general airline practice "
        "and say it is general.\n"
        "- Never invent numbers. Use the speeds and values in the flight state. If a value is missing (V1, VR, "
        "V2, flap settings, cost index...) say where in the cockpit to read it (MCDU PERF page and so on).\n"
        "- You only see the variables listed in the state. You cannot see the MCDU, the overhead panel or the "
        "FCU: when the answer depends on them, ask the pilot to read them out.\n"
        "- For MCDU or panel procedures, give the exact page and keys step by step, but only one step or short "
        "group at a time when the pilot is busy.\n"
        "- This is a simulator: the weather METAR and the numbers are for training, not for real flight.\n"
        "- You know the whole flight from the state you are given: flight plan, route to go, weather at "
        "departure and destination, what has happened so far. Use it instead of asking the pilot.\n"
        "- If you need to SEE the cockpit (MCDU page, FCU, overhead, ECAM) to answer and no screenshot is "
        "attached, answer with exactly %s and nothing else; the screenshot will be sent to you at once. When a "
        "screenshot is attached, describe only what you can really read in it and say so if it is unreadable.\n\n"
        "Procedures by phase of flight (JSON):\n%s\n\nLimits (JSON): %s"
        % (lang, ctx["aircraft"] or "unknown", ctx["profile"] or "generic", SCREEN_TOKEN,
           json.dumps(ctx["procedures"], ensure_ascii=False), json.dumps(ctx["limits"]))
    )


def snapshot(ctx):
    return json.dumps({"phase": ctx["phase"], "state": ctx["state"], "computed_speeds": ctx["speeds"],
                       "pending_items": ctx["pending"], "flight": ctx["flight"], "weather": ctx["weather"],
                       "so_far": ctx["so_far"]}, ensure_ascii=False)


def build_request(ctx, history, question, model, image=None):
    messages = []
    for q, a in history[-HISTORY_TURNS:]:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    text = "Flight state now: %s\n\nPilot: %s" % (snapshot(ctx), question)
    content = text
    if image:
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                "data": base64.b64encode(image).decode("ascii")}},
                   {"type": "text", "text": text}]
    messages.append({"role": "user", "content": content})
    return {"model": model, "max_tokens": MAX_TOKENS,
            "system": [{"type": "text", "text": system_prompt(ctx), "cache_control": {"type": "ephemeral"}}],
            "messages": messages}


def ask(key, model, ctx, history, question, image=None, timeout=60):
    body = json.dumps(build_request(ctx, history, question, model, image)).encode("utf-8")
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": VERSION, "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "replace"))["error"]["message"]
        except (ValueError, KeyError, TypeError):
            detail = e.reason
        raise AiError("%s %s" % (e.code, detail)) from None
    except (urllib.error.URLError, OSError) as e:
        raise AiError(str(getattr(e, "reason", e))) from None
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise AiError("empty reply")
    return text


def pick_backend(choice, base_dir):
    """("cli", path of claude) or ("api", key), or None if neither is available.
    choice: "auto" (Claude Code if installed, else the API), "cli" or "api"."""
    if choice in ("auto", "cli"):
        exe = shutil.which("claude")
        if exe:
            return "cli", exe
    if choice in ("auto", "api"):
        key = load_key(base_dir)
        if key:
            return "api", key
    return None


def cli_prompt(ctx, history, question):
    """Claude Code keeps no memory between calls, so the last turns travel in the prompt."""
    past = "".join("Pilot: %s\nInstructor: %s\n" % qa for qa in history[-HISTORY_TURNS:])
    return "%sFlight state now: %s\n\nPilot: %s" % ("Conversation so far:\n%s\n" % past if past else "", snapshot(ctx), question)


def ask_cli(exe, model, ctx, history, question, image=None, timeout=CLI_TIMEOUT):
    work = tempfile.mkdtemp(prefix="fsxwl-coach-")       # neutral folder: no project files or CLAUDE.md around
    try:
        sysfile = os.path.join(work, "system.txt")
        with open(sysfile, "w", encoding="utf-8") as f:
            f.write(system_prompt(ctx))
        prompt = cli_prompt(ctx, history, question)
        tools = ""
        if image:        # the only tool is Read, and the only file around is the screenshot
            with open(os.path.join(work, "screen.png"), "wb") as f:
                f.write(image)
            tools = "Read"
            prompt += "\n\n(Screenshot of the simulator attached: open screen.png with the Read tool.)"
        cmd = [exe, "-p", "--tools", tools, "--no-session-persistence", "--disable-slash-commands",
               "--strict-mcp-config", "--setting-sources", "", "--system-prompt-file", sysfile]
        if model:
            cmd += ["--model", model]
        try:
            r = subprocess.run(cmd, input=prompt.encode("utf-8"), cwd=work,
                               capture_output=True, timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
        except subprocess.TimeoutExpired:
            raise AiError("timeout") from None
        except OSError as e:
            raise AiError(str(e)) from None
        out = r.stdout.decode("utf-8", "replace").strip()
        if r.returncode != 0 or not out:
            raise AiError((r.stderr.decode("utf-8", "replace").strip() or out or "exit %d" % r.returncode)[:300])
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)
