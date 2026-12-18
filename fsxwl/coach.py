"""The flight instructor: follows the phase of the flight, checks what it can read from the
aircraft, announces what comes next and answers questions (see ai.py).

Procedures live in profiles/*.json, one per aircraft type, with every text in Spanish and English.
Numbers (approach speed, green dot...) are always calculated here, never left to the language model.
"""
import glob
import json
import math
import os
import threading
import time
from collections import deque

from . import ai, flight
from .i18n import get_lang, t
from .phase import PhaseTracker
from .speech import Speaker
from .wind import components

PROFILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")
LB_TO_KG = 0.45359237
OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
       ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}
WARN_EVERY = 45          # seconds before the same warning can be repeated
NAG_TOP = 5              # pending items read out when a phase starts


def load_profiles(folder=PROFILES):
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        with open(path, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def pick_profile(profiles, title):
    """The profile whose `match` words appear in the aircraft name; `generic` otherwise."""
    low = (title or "").lower()
    for p in profiles:
        if any(w in low for w in p.get("match", [])):
            return p
    return next((p for p in profiles if p["id"] == "generic"), None)


def holds(cond, s):
    """cond = [variable, operator, value]; a variable that is not known counts as not met."""
    var, op, value = cond
    v = s.get(var)
    return v is not None and OPS[op](v, value)


def all_hold(conds, s):
    return all(holds(c, s) for c in conds)


def approach_speeds(profile, weight_t, head_kt):
    """VLS in CONF FULL scales with the square root of the weight; Vapp adds a third of the
    headwind (5 to 15 kt). The green dot of the A320 is about 2 x weight(t) + 85. Estimates."""
    sp = profile.get("speeds") if profile else None
    if not sp or not weight_t or weight_t < 10:
        return {}
    vls = sp["vls_full_kt"] * math.sqrt(weight_t / sp["ref_weight_t"])
    add = max(5.0, min(15.0, head_kt / 3.0))
    gd = sp.get("green_dot")
    out = {"weight_t": round(weight_t, 1), "vls": round(vls), "vapp": round(vls + add)}
    if gd:
        out["green_dot"] = round(gd[0] * weight_t + gd[1])
    return out


def build_sample(pos, info):
    """Position and aircraft variables in one flat dict, plus a few derived values."""
    s = dict(info or {})
    s.update(pos or {})
    s["eng"] = any(s.get("eng%d" % i) for i in range(1, 5))
    s["on_ground"] = 1 if s.get("on_ground") else 0
    if s.get("weight_lb"):
        s["weight_t"] = s["weight_lb"] * LB_TO_KG / 1000.0
    if s.get("fuel_lb") is not None:
        s["fuel_kg"] = s["fuel_lb"] * LB_TO_KG
    if "hdg" in s and "wind_dir" in s:
        s["head_kt"] = components(s["hdg"], s["wind_dir"], s["wind_kt"])[1]
    return s


class _Fill(dict):
    def __missing__(self, key):
        return "?"


class Coach:
    def __init__(self, app):
        self.app = app
        cfg = app.cfg
        self.visible = bool(cfg.get("coach", True))
        self.lock = threading.RLock()
        self.profiles = load_profiles()
        self.profile = None
        self.title = None
        self.tracker = PhaseTracker()
        self.speaker = Speaker(bool(cfg.get("coach_voice", True)), app.log)
        self.backend_choice = cfg.get("coach_backend", "auto")
        self.model = cfg.get("coach_model", "")
        self.cache = {}                     # (phase, question) -> answer: the same doubt is not asked twice
        self.messages = deque(maxlen=80)    # {"id", "kind": phase|call|warn|you|coach|error, "text"}
        self._seq = 0
        self.done = set()                   # manual items ticked by the pilot
        self.fired = set()                  # calls already made this flight
        self.warned = {}
        self.items = []                     # [{"id", "text", "ok", "manual"}] of the current phase
        self.speeds = {}
        self.sample = {}
        self.history = []                   # [(question, answer)] for the chat
        self.busy = False
        self._stop = threading.Event()

    # ---------- life cycle ----------
    def start(self):
        self.speaker.start()
        threading.Thread(target=self._loop, name="coach", daemon=True).start()

    def stop(self):
        self._stop.set()
        self.speaker.stop()

    def reset(self):
        """A new flight was loaded."""
        with self.lock:
            self.tracker.reset()
            self.done.clear()
            self.fired.clear()
            self.warned.clear()
            self.items = []
            self.title = None

    def set_voice(self, on):
        self.speaker.enabled = bool(on)
        if not on:
            self.speaker.cancel()

    # ---------- output ----------
    def say(self, kind, text, speak=True):
        with self.lock:
            self._seq += 1
            self.messages.append({"id": self._seq, "kind": kind, "text": text})
        if speak:
            self.speaker.say(text)

    def _text(self, d):
        return d.get(get_lang()) or d.get("en") or ""

    def _fmt(self, text):
        return text.format_map(_Fill(self.speeds))

    # ---------- main loop ----------
    def _loop(self):
        while not self._stop.wait(1.0):
            try:
                self.step(time.time())
            except Exception as e:
                self.app.log("coach: %r" % (e,))

    def step(self, now):
        sim = self.app.sim
        pos, info = sim.pos, sim.info
        if not (sim.connected and pos and info) or now - pos.get("t", 0) > 5 \
                or flight.in_menu(pos["lat"], pos["lon"]):
            return
        s = build_sample(pos, info)
        title = info.get("title", "")
        with self.lock:
            if title != self.title:
                self.title = title
                self.profile = pick_profile(self.profiles, title)
                self.tracker.reset()
                self.done.clear()
                self.fired.clear()
            self.sample = s
            self.speeds = approach_speeds(self.profile, s.get("weight_t"), s.get("head_kt", 0))
            phase, changed = self.tracker.update(s, now)
            block = (self.profile or {}).get("phases", {}).get(phase) if phase else None
            if changed:
                self.done.clear()           # items belong to one phase
                self.fired = {f for f in self.fired if not f.startswith(phase + ":")}
            self.items = self._items(block, s)
            if changed and block:
                self._announce(phase, block)
            if block:
                self._calls(phase, block, s, now)
            self._warnings(s, now)

    def _items(self, block, s):
        out = []
        for it in (block or {}).get("items", []):
            check = it.get("check")
            ok = holds(check, s) if check else it["id"] in self.done
            out.append({"id": it["id"], "text": self._fmt(self._text(it)), "ok": ok, "manual": not check})
        return out

    def _announce(self, phase, block):
        text = self._fmt(self._text(block["say"]))
        todo = [i["text"] for i in self.items if not i["ok"]][:NAG_TOP]
        if todo:
            text += " " + t("coach_pending") + " " + "; ".join(todo) + "."
        self.say("phase", text)

    def _calls(self, phase, block, s, now):
        for c in block.get("calls", []):
            key = "%s:%s" % (phase, c["id"])
            if key in self.fired:
                # Re-arm when the condition stops holding (e.g. a second pass through 10,000 ft).
                if not all_hold(c["when"], s) and now - self.warned.get(key, 0) > 20:
                    self.fired.discard(key)
                continue
            if all_hold(c["when"], s):
                self.fired.add(key)
                self.warned[key] = now
                self.say("call", self._fmt(self._text(c)))

    def _warnings(self, s, now):
        """Limits that are the same for every aircraft of the profile."""
        prof = self.profile or {}
        if s["on_ground"]:
            return
        ias, alt = s.get("ias_kt", 0), s.get("alt_ft", 0)
        flaps = int(s.get("flaps_idx", 0))
        limit = prof.get("vfe", {}).get(str(flaps))
        if limit and ias > limit + 5:
            self._warn("vfe", "coach_vfe", now, speed=round(ias), limit=limit)
        vle = prof.get("vle_gear_kt")
        if vle and s.get("gear") and ias > vle:
            self._warn("vle", "coach_vle", now, speed=round(ias), limit=vle)
        if alt < 9800 and ias > 255 and s.get("agl_ft", 0) > 500:
            self._warn("k250", "coach_250", now, speed=round(ias))

    def _warn(self, key, msg, now, **kw):
        if now - self.warned.get(key, 0) >= WARN_EVERY:
            self.warned[key] = now
            self.say("warn", t(msg, **kw))

    # ---------- what the windows read ----------
    def toggle(self, item_id):
        """The pilot ticks (or unticks) an item the instructor cannot see."""
        with self.lock:
            for it in self.items:
                if it["id"] == item_id and it["manual"]:
                    self.done.symmetric_difference_update({item_id})
                    it["ok"] = item_id in self.done

    def view(self):
        with self.lock:
            return {"phase": self.tracker.phase, "aircraft": self.title or "",
                    "profile": (self.profile or {}).get("name", ""),
                    "items": [dict(i) for i in self.items], "speeds": dict(self.speeds),
                    "last": self._seq, "voice": self.speaker.enabled}

    def messages_after(self, last_id):
        with self.lock:
            return [m for m in self.messages if m["id"] > last_id]

    # ---------- chat ----------
    def ask(self, question):
        question = question.strip()
        if not question or self.busy:
            return
        self.say("you", question, speak=False)
        backend = ai.pick_backend(self.backend_choice, self.app.base_dir)
        if not backend:
            self.say("error", t("coach_nokey"), speak=False)
            return
        hit = self.cache.get((self.tracker.phase, " ".join(question.lower().split())))
        if hit:
            self.say("coach", hit)
            return
        self.busy = True
        threading.Thread(target=self._answer, args=(backend, question), name="coach-ai", daemon=True).start()

    def _answer(self, backend, question):
        kind, secret = backend
        phase = self.tracker.phase
        try:
            ctx = self.context()
            if kind == "cli":
                reply = ai.ask_cli(secret, self.model or ai.CLI_MODEL, ctx, self.history, question)
            else:
                reply = ai.ask(secret, self.model or ai.DEFAULT_MODEL, ctx, self.history, question)
            self.history = (self.history + [(question, reply)])[-ai.HISTORY_TURNS:]
            self.cache[(phase, " ".join(question.lower().split()))] = reply
            self.say("coach", reply)
        except ai.AiError as e:
            self.say("error", "%s: %s" % (t("coach_fail"), e), speak=False)
        except Exception as e:
            self.say("error", "%s: %r" % (t("coach_fail"), e), speak=False)
        finally:
            self.busy = False

    def context(self):
        """What the language model is told about the aircraft: procedures (stable) and the state now."""
        with self.lock:
            prof, s = self.profile or {}, self.sample
            lang = get_lang()
            procedures = {ph: [self._text(i) for i in b.get("items", [])]
                          for ph, b in prof.get("phases", {}).items()}
            keys = ("alt_ft", "agl_ft", "ias_kt", "gs_kt", "mach", "vs_fpm", "hdg", "wind_dir", "wind_kt",
                    "head_kt", "oat_c", "gear", "flaps_idx", "flaps_n", "spoilers_armed", "parking_brake",
                    "light_landing", "light_taxi", "light_strobe", "light_beacon", "light_nav", "autopilot",
                    "eng", "weight_t", "fuel_kg", "qnh_mb", "on_ground")
            state = {k: (round(s[k], 1) if isinstance(s.get(k), float) else s.get(k))
                     for k in keys if s.get(k) is not None}
            labels = prof.get("flap_labels")
            if labels and s.get("flaps_n") == len(labels):
                state["flaps_label"] = labels[int(s.get("flaps_idx", 0))]
            return {"lang": lang, "aircraft": self.title or "", "profile": prof.get("name", ""),
                    "procedures": procedures, "limits": {"vfe": prof.get("vfe"), "gear_vle": prof.get("vle_gear_kt")},
                    "phase": self.tracker.phase, "state": state, "speeds": dict(self.speeds),
                    "pending": [i["text"] for i in self.items if not i["ok"]],
                    "metar": self._nearest_metar()}

    def _nearest_metar(self):
        try:
            with self.app.lock:
                st = sorted(self.app.stations, key=lambda x: x.get("dist_km", 1e9))
            return st[0]["raw"] if st else ""
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""
