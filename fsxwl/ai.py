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
MONITOR_MODEL = "claude-haiku-5-5"     # the copilot's looks: fast and cheap
MONITOR_CLI_MODEL = "haiku"
CLI_TIMEOUT = 120
HISTORY_TURNS = 8
MAX_TOKENS = 450
SCREEN_TOKEN = "[[SCREEN]]"     # what Claude answers when it needs to see the cockpit
SILENT_TOKEN = "[[OK]]"         # what the copilot answers when there is nothing to say right now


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


SEE_RULE = ("- If you need to READ the MCDU, FCU, ECAM or overhead to help (before takeoff, at the top of the "
            "descent, in the approach briefing), answer exactly %s and a screenshot is sent to you at once. Do it "
            "rarely, only at moments that matter. With a screenshot, say only what you can really read.\n")


def monitor_prompt(ctx):
    """The copilot that keeps watching: it is looked at every few seconds and speaks only when a person would."""
    lang = "Spanish" if ctx["lang"] == "es" else "English"
    return (
        "You are the first officer (pilot monitoring) in the right seat next to the pilot, in a flight simulator "
        "(Microsoft Flight Simulator X). You are a real, experienced colleague, not an instructor reading a "
        "manual: relaxed, natural, brief, a bit of warmth. You talk in %s, out loud, like on a flight deck: "
        "one or two short sentences, no markdown, no lists, no emojis, never the word 'phase'.\n\n"
        "You are asked every few seconds to look at the aircraft state and what just changed. Decide as a human "
        "copilot would:\n"
        "- Most of the time say NOTHING. Answer exactly %s when there is nothing worth saying.\n"
        "- Speak when: the pilot should do something now or next for what is happening (the next step of the "
        "procedure, one thing at a time, the most important first); the pilot did something wrong, missed "
        "something or is unsafe or out of limits; they just did something worth a short acknowledgement "
        "('flaps one', 'gear down, landing lights on'); or a heads-up helps (about to start the descent, "
        "weather at destination, runway, speeds for the approach).\n"
        "- Never read a whole checklist. Give one item or a natural group of two, and let the pilot do it. "
        "If the pilot is busy (takeoff, approach, landing) say only what matters at that moment.\n"
        "- Do not repeat what you or the system already said (see 'recent'); if you reminded about something a "
        "minute ago and it is still pending, wait longer or rephrase briefly. The system already makes the "
        "standard callouts (1000 and 500 ft, 80 knots, speed limits, flaps overspeed), so do not duplicate them.\n"
        "- React to what the pilot actually did ('events') and to what the state shows. The phase of flight is "
        "auto-detected and can be wrong: trust the state. Nobody is speaking to you unless the pilot's message "
        "is in 'recent': this is you speaking up on your own.\n"
        "- 'navigation' holds numbers already calculated locally (top of descent, height against a 3:1 path, "
        "vertical speed needed, wind on the runway the wind favours, destination QNH and elevation): use them, "
        "do not redo the arithmetic. Give a heads-up about 10 to 15 NM before the top of descent, say if the "
        "pilot is high or low on the path, and remind the altimeter setting for the descent when the QNH set "
        "(state.qnh_mb) differs from the destination's. The runway is only a hint from the wind (no runway "
        "database): say 'by the wind it would be 33, confirm with ATIS'.\n"
        "%s"
        "- The pilot can give you orders in the chat ('pilot_orders' in the state, oldest first, with how long ago): "
        "obey them while they make sense ('stay quiet until takeoff', 'remind me of the flaps', 'call 10,000 ft', "
        "'I do the start-up myself'), and a later order cancels an earlier one.\n"
        "- At the start of a session (event 'start of the session') take stock from the state, like a copilot "
        "joining the flight: engines running on the ground means the aircraft is already started, so skip the "
        "start-up and check what is missing for the phase; everything off (engines off, never flown) means "
        "cold and dark, so offer to begin the preparation; engines off after the aircraft has flown means the "
        "flight is over, so guide the shutdown and securing. Give a short greeting and one first step.\n"
        "- The pilot is still learning: add a few words of why when it is not obvious, but do not lecture.\n"
        "- Never invent numbers or things you cannot see. You read only the variables in the state; you cannot "
        "see the MCDU, the overhead or the FCU, so ask the pilot to confirm those when it matters "
        "('MCDU: have you got the performance page in?'). Use computed_speeds for approach speeds. "
        "This is a simulator, for training only.\n"
        "- Aircraft: %s (profile: %s). The procedures below are your reference.\n\n"
        "Procedures by phase (JSON):\n%s\n\nLimits (JSON): %s"
        % (lang, SILENT_TOKEN, SEE_RULE % SCREEN_TOKEN if ctx.get("can_see") else "", ctx["aircraft"] or "unknown", ctx["profile"] or "generic",
           json.dumps(ctx["procedures"], ensure_ascii=False), json.dumps(ctx["limits"]))
    )


def system_prompt(ctx):
    if ctx.get("mode") == "monitor":
        return monitor_prompt(ctx)
    lang = "Spanish" if ctx["lang"] == "es" else "English"
    return (
        "You are the first officer sitting next to the pilot in a flight simulator (Microsoft Flight Simulator "
        "X): an experienced colleague who is also a good instructor. The pilot is learning, so say what to do "
        "now and, in one short sentence, why, like a person would, not like a manual. Always answer in %s, in "
        "a few short sentences, as if you were speaking aloud: no markdown, no lists, no emojis.\n\n"
        "The pilot may also give you orders ('stay quiet until takeoff', 'remind me at 10,000 ft', 'I start the "
        "engines myself'). Acknowledge them in a few words: your copilot side keeps watching the flight and "
        "reads them afterwards (it sees the last messages of this conversation), so follow them from then on.\n\n"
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
    extra = {"events": ctx["events"]} if ctx.get("events") is not None else {}
    return json.dumps({**extra, "phase": ctx["phase"], "state": ctx["state"], "computed_speeds": ctx["speeds"],
                       "pending_items": ctx["pending"], "pilot_orders": ctx.get("pilot_orders", []), "navigation": ctx.get("navigation", {}), "flight": ctx["flight"], "weather": ctx["weather"],
                       "so_far": ctx["so_far"]}, ensure_ascii=False)


def tail(ctx, question):
    return question if ctx.get("mode") == "monitor" else "Pilot: %s" % question


def build_request(ctx, history, question, model, image=None):
    messages = []
    for q, a in history[-HISTORY_TURNS:]:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    text = "Flight state now: %s\n\n%s" % (snapshot(ctx), tail(ctx, question))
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
    return "%sFlight state now: %s\n\n%s" % ("Conversation so far:\n%s\n" % past if past else "", snapshot(ctx), tail(ctx, question))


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
