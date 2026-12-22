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

from . import ai, flight, navcalc, net, screen
from .metar import parse_metar
from .i18n import get_lang, t
from .phase import PhaseTracker
from .speech import Speaker
from .wind import components

PROFILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")
LB_TO_KG = 0.45359237
OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
       ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}
WARN_EVERY = 45          # seconds before the same warning can be repeated
MIN_GAP = 10             # seconds between two looks of the copilot
SETTLE = 3               # seconds without new events before the copilot looks at them
WATCH = (("gear", "landing gear"), ("flaps_idx", "flaps"), ("spoilers_armed", "ground spoilers armed"),
         ("parking_brake", "parking brake"), ("light_landing", "landing lights"), ("light_taxi", "taxi light"),
         ("light_strobe", "strobes"), ("light_beacon", "beacon"), ("light_nav", "nav lights"),
         ("autopilot", "autopilot"), ("eng", "engines running"))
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
        self._visible = bool(cfg.get("coach", True))
        self.lock = threading.RLock()
        self.profiles = load_profiles()
        self.profile = None
        self.title = None
        self.tracker = PhaseTracker()
        self.speaker = Speaker(bool(cfg.get("coach_voice", True)), app.log)
        self.backend_choice = cfg.get("coach_backend", "auto")
        self.model = cfg.get("coach_model", "")
        self.phase_log = []                 # [{"phase", "at_min"}] what this flight has gone through
        self.airports = {}                  # icao -> (time, METAR)
        self.airport_info = {}              # icao -> {"elev_ft", "wind_dir", "wind_kt", "qnh_hpa"}
        self.monitor_model = cfg.get("coach_monitor_model", "")
        self.auto_screen = bool(cfg.get("coach_auto_screen", True))
        self._last_shot = 0
        self._clk = (None, 0)               # (simulator clock, real time it last moved): pause detection
        self.screen_mode = cfg.get("coach_screen", "fsx")
        self.cache = {}                     # (phase, question) -> answer: the same doubt is not asked twice
        self.orders = deque(maxlen=8)       # what the pilot typed: standing orders for the copilot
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
        self.copilot = bool(cfg.get("coach_copilot", True))
        self.beat = max(15, int(cfg.get("coach_beat", 45)))
        self.events = []                    # [(time, text)] what changed since the copilot last looked
        self.sample_t = 0
        self._prev = None
        self._last_look = 0
        self._looking = False
        self._backoff = 0
        self._err_said = 0
        self._backend_at = (0, None)
        self._stop = threading.Event()

    # ---------- on / off ----------
    @property
    def visible(self):
        return self._visible

    @visible.setter
    def visible(self, on):
        """Window closed = instructor off: no tracking, no voice, no chat, no calls to Claude."""
        on = bool(on)
        if on == self._visible:
            return
        self._visible = on
        if not on:
            self.speaker.cancel()
        else:
            with self.lock:
                self.tracker.reset()        # starts again from the current phase
                self.fired.clear()
                self.items = []
                self.events = []
                self._prev = None

    # ---------- life cycle ----------
    def start(self):
        self.speaker.start()
        threading.Thread(target=self._loop, name="coach", daemon=True).start()
        threading.Thread(target=self._copilot_loop, name="copilot", daemon=True).start()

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
            self.phase_log = []
            self.items = []
            self.title = None
            self.events = []
            self._prev = None
            self.orders.clear()             # orders and conversation belong to one flight
            self.history = []
            self.cache.clear()
            self.messages.clear()
            self.speaker.cancel()
            self._backoff = 0

    def set_voice(self, on):
        self.speaker.enabled = bool(on)
        if not on:
            self.speaker.cancel()

    # ---------- output ----------
    def say(self, kind, text, speak=True):
        if not self._visible:
            return
        with self.lock:
            self._seq += 1
            self.messages.append({"id": self._seq, "kind": kind, "text": text, "t": time.time()})
            if kind == "you":
                self.orders.append({"t": time.time(), "text": text})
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
        if not self._visible:
            return
        sim = self.app.sim
        pos, info = sim.pos, sim.info
        if not (sim.connected and pos and info) or now - pos.get("t", 0) > 5 \
                or flight.in_menu(pos["lat"], pos["lon"]):
            return
        clk = info.get("sim_clock")
        if clk is not None:
            if clk != self._clk[0]:
                self._clk = (clk, now)
            elif now - self._clk[1] > 3:
                self.sample_t = 0           # FSX is paused: nothing to follow, nothing to say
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
                self.phase_log = []
                self.events = []
            self.sample = s
            self.sample_t = now
            watching = self._monitoring()
            if watching:
                self._watch(self._prev, s)
            self._prev = s
            self.speeds = approach_speeds(self.profile, s.get("weight_t"), s.get("head_kt", 0))
            phase, changed = self.tracker.update(s, now)
            block = (self.profile or {}).get("phases", {}).get(phase) if phase else None
            if changed:
                self.phase_log = (self.phase_log + [{"phase": phase, "at_min": round((self.app.sim.clock.seconds or 0) / 60)}])[-20:]
                self.done.clear()           # items belong to one phase
                self.fired = {f for f in self.fired if not f.startswith(phase + ":")}
            before = {i["id"] for i in self.items if i["ok"]}
            texts = {i["id"]: i["text"] for i in self.items}
            self.items = self._items(block, s)
            if watching and not changed:
                for i in self.items:
                    if i["ok"] and i["id"] not in before and i["id"] in texts:
                        self._event("checklist item now done: " + i["text"])
                    elif not i["ok"] and i["id"] in before:
                        self._event("checklist item no longer true: " + i["text"])
            if changed and watching:
                self._event("phase auto-detected: %s%s" % (phase, " (start of the session)" if len(self.phase_log) <= 1 else ""))
            elif changed and block:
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

    # ---------- copilot: Claude watches the flight and speaks up on its own ----------
    def _monitoring(self):
        if not (self._visible and self.copilot):
            return False
        at, found = self._backend_at
        if time.time() - at > 30:
            found = ai.pick_backend(self.backend_choice, self.app.base_dir)
            self._backend_at = (time.time(), found)
        return found is not None

    def _event(self, text):
        self.events.append((time.time(), text))
        del self.events[:-30]

    def _watch(self, prev, s):
        """Turns changes in the aircraft into short events the copilot reads."""
        if not prev:
            return
        labels = (self.profile or {}).get("flap_labels")
        for key, name in WATCH:
            a, b = prev.get(key), s.get(key)
            if a is None or b is None or a == b:
                continue
            if key == "flaps_idx":
                n = s.get("flaps_n")
                a, b = (labels[int(v)] if labels and n == len(labels) else int(v) for v in (a, b))
                self._event("flaps %s -> %s" % (a, b))
            elif key == "autopilot":
                self._event("autopilot %s" % ("engaged" if b else "disengaged"))
            else:
                self._event("%s %s" % (name, "on" if b else "off"))
        if prev.get("on_ground") != s.get("on_ground"):
            self._event("touched down" if s.get("on_ground") else "lifted off")
        a, b = prev.get("alt_ft"), s.get("alt_ft")
        if a is not None and b is not None and (a - 10000) * (b - 10000) < 0 and not s.get("on_ground"):
            self._event("passing 10,000 ft %s" % ("climbing" if b > a else "descending"))

    def _copilot_loop(self):
        while not self._stop.wait(1.0):
            try:
                self._copilot_tick(time.time())
            except Exception as e:
                self.app.log("copilot: %r" % (e,))

    def _copilot_tick(self, now):
        if self._looking or self.busy or now < self._backoff or now - self.sample_t > 5 or not self._monitoring():
            return
        with self.lock:
            ev = list(self.events)
            if ev:
                due = now - self._last_look >= MIN_GAP and (now - ev[-1][0] >= SETTLE or now - ev[0][0] >= 10)
            else:
                due = now - self._last_look >= self.beat
            if not due:
                return
            del self.events[:len(ev)]
            self._looking = True
            self._last_look = now
        threading.Thread(target=self._look, args=(ev,), name="copilot-ai", daemon=True).start()

    def _look(self, ev):
        try:
            backend = ai.pick_backend(self.backend_choice, self.app.base_dir)
            if not backend:
                return
            self._refresh_airports()
            ctx = self.context()
            now = time.time()
            ctx["mode"] = "monitor"
            ctx["can_see"] = self.auto_screen
            sig = self._sig()
            ctx["events"] = ["%ds ago: %s" % (now - t, txt) for t, txt in ev]
            question = ("Your look at the instrument panel now. 'events' are what changed since your last look. "
                        "Say what you would say out loud, or exactly %s if there is nothing worth saying." % ai.SILENT_TOKEN)
            reply = self._ask_ai(backend, ctx, [], question, None, monitor=True)
            if ai.SCREEN_TOKEN in reply and self.auto_screen and time.time() - self._last_shot > 90:
                self._last_shot = time.time()
                image = self._shot()
                if image:
                    reply = self._ask_ai(backend, ctx, [], question, image, monitor=True)
            if not self._visible or self.busy:
                return
            if self._sig() != sig:          # the situation moved on while Claude was thinking: new look will follow
                return
            reply = reply.replace(ai.SILENT_TOKEN, "").replace(ai.SCREEN_TOKEN, "").strip()
            if reply:
                self.say("coach", reply[:400])
        except ai.AiError as e:
            self.app.log("copilot: %s" % e)
            self._backoff = time.time() + 60
            if time.time() - self._err_said > 600:
                self._err_said = time.time()
                self.say("error", "%s: %s" % (t("coach_fail"), e), speak=False)
        except Exception as e:
            self.app.log("copilot: %r" % (e,))
            self._backoff = time.time() + 60
        finally:
            self._last_look = time.time()
            self._looking = False

    def _ask_ai(self, backend, ctx, history, question, image, monitor=False):
        kind, secret = backend
        if kind == "cli":
            model = (self.monitor_model or ai.MONITOR_CLI_MODEL) if monitor else (self.model or ai.CLI_MODEL)
            return ai.ask_cli(secret, model, ctx, history, question, image)
        model = (self.monitor_model or ai.MONITOR_MODEL) if monitor else (self.model or ai.DEFAULT_MODEL)
        return ai.ask(secret, model, ctx, history, question, image)

    def _sig(self):
        """What must still hold when a reply arrives for it to be worth saying."""
        s = self.sample
        return (self.tracker.phase, s.get("gear"), s.get("flaps_idx"), s.get("on_ground"), s.get("eng"))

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
    def ask(self, question, with_screen=False):
        question = question.strip()
        if not question or self.busy or not self._visible:
            return
        self.say("you", question + (" 📷" if with_screen else ""), speak=False)
        backend = ai.pick_backend(self.backend_choice, self.app.base_dir)
        if not backend:
            self.say("error", t("coach_nokey"), speak=False)
            return
        hit = None if with_screen else self.cache.get((self.tracker.phase, " ".join(question.lower().split())))
        if hit:
            self.say("coach", hit)
            return
        self.busy = True
        threading.Thread(target=self._answer, args=(backend, question, with_screen), name="coach-ai",
                         daemon=True).start()

    def _shot(self):
        try:
            return screen.capture(self.screen_mode)
        except Exception as e:
            self.say("error", "%s: %s" % (t("coach_noshot"), e), speak=False)
            return None

    def _answer(self, backend, question, with_screen):
        phase = self.tracker.phase
        try:
            self._refresh_airports()
            ctx = self.context()

            def call(image):
                return self._ask_ai(backend, ctx, self.history, question, image)

            image = self._shot() if with_screen else None
            reply = call(image)
            if ai.SCREEN_TOKEN in reply and image is None:      # Claude asks to see the cockpit
                self.say("coach", t("coach_looking"), speak=False)
                image = self._shot()
                if not image:
                    return
                reply = call(image)
            reply = reply.replace(ai.SCREEN_TOKEN, "").strip() or t("coach_fail")
            self.history = (self.history + [(question, reply)])[-ai.HISTORY_TURNS:]
            if not image:
                self.cache[(phase, " ".join(question.lower().split()))] = reply
            self.say("coach", reply)
        except ai.AiError as e:
            self.say("error", "%s: %s" % (t("coach_fail"), e), speak=False)
        except Exception as e:
            self.say("error", "%s: %r" % (t("coach_fail"), e), speak=False)
        finally:
            self.busy = False
            self._last_look = time.time()       # the copilot does not talk over the conversation

    # ---------- what Claude is told about the flight ----------
    def _refresh_airports(self):
        """METAR of the departure and destination of the flight plan (cached 15 minutes)."""
        try:
            plan = self.app.plans.get(self.app.sim.plan_path) or {}
        except Exception:
            return
        for icao in {plan.get("from"), plan.get("to")} - {None, ""}:
            if time.time() - self.airports.get(icao, (0, ""))[0] > 900:
                try:
                    found = net.metars_by_ids([icao])
                    self.airports[icao] = (time.time(), found[0]["raw"] if found else "")
                    if found:
                        d = parse_metar(found[0]["raw"])
                        w, em = d.get("wind") or {}, found[0].get("elev_m")
                        self.airport_info[icao] = {
                            "elev_ft": round(em * 3.28084) if em is not None else None,
                            "wind_dir": w.get("dir"), "wind_kt": w.get("kt"), "qnh_hpa": d.get("qnh_hpa")}
                except Exception:
                    self.airports[icao] = (time.time() - 600, "")      # try again in 5 minutes

    def flight_info(self):
        """Plan, route to go and time flown, as far as FSX and the GPS know."""
        try:
            fl = self.app.flight_state()
            plan = self.app.plans.get(self.app.sim.plan_path)
        except Exception:
            return {}
        if not fl:
            return {}
        out = {}
        if plan:
            out.update({"from": plan.get("from"), "from_name": plan.get("from_name"), "to": plan.get("to"),
                        "to_name": plan.get("to_name"), "cruise_ft": plan.get("cruise_ft"),
                        "route": [w["id"] for w in plan["waypoints"] if w["id"]][:30]})
        route, flown = fl.get("route") or {}, fl.get("flown") or {}
        gs = self.sample.get("gs_kt", 0)
        if route.get("dist_nm") is not None:
            out["to_go_nm"] = round(route["dist_nm"])
            out["next_wp"] = (route["points"][0]["id"] if route.get("points") else "")
            out["next_wp_nm"] = round(route["next_nm"]) if route.get("next_nm") is not None else None
            if gs > 60:
                out["eta_min"] = round(route["dist_nm"] / gs * 60)
        out["flown_nm"] = round(flown.get("dist_nm", 0))
        out["flight_time_min"] = round((fl.get("time_s") or 0) / 60)
        return {k: v for k, v in out.items() if v not in (None, "")}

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
                    "flight": self.flight_info(), "weather": self._weather(), "navigation": self._navigation(),
                    "pilot_orders": [{"ago_s": round(time.time() - m["t"]), "text": m["text"][:200]}
                                     for m in self.orders],
                    "so_far": {"phases": list(self.phase_log),
                               "recent": [{"kind": m["kind"], "text": m["text"][:160],
                                           "ago_s": round(time.time() - m.get("t", time.time()))}
                                          for m in list(self.messages)[-10:]]}}

    def _navigation(self):
        """Top of descent, 3:1 profile and the runway the wind favours: calculated here, not by Claude."""
        try:
            plan = self.app.plans.get(self.app.sim.plan_path) or {}
        except Exception:
            return {}
        out, s = {}, self.sample
        for label, icao in (("departure", plan.get("from")), ("destination", plan.get("to"))):
            info = self.airport_info.get(icao) if icao else None
            if not info:
                continue
            o = {"icao": icao, "elevation_ft": info["elev_ft"], "qnh_hpa": info["qnh_hpa"],
                 **(navcalc.runway_hint(info["wind_dir"], info["wind_kt"]) or {})}
            out[label] = {k: v for k, v in o.items() if v is not None}
        dest = self.airport_info.get(plan.get("to") or "") or {}
        to_go = self.flight_info().get("to_go_nm")
        if dest.get("elev_ft") is not None and to_go is not None and not s.get("on_ground"):
            out["descent"] = navcalc.descent_profile(s.get("alt_ft"), dest["elev_ft"], to_go, s.get("gs_kt"))
        return out

    def _weather(self):
        plan = self.app.plans.get(self.app.sim.plan_path) or {}
        out = {"nearest": self._nearest_metar()}
        for label, icao in (("departure", plan.get("from")), ("destination", plan.get("to"))):
            raw = self.airports.get(icao, (0, ""))[1] if icao else ""
            if raw:
                out[label] = raw
        return {k: v for k, v in out.items() if v}

    def _nearest_metar(self):
        try:
            with self.app.lock:
                st = sorted(self.app.stations, key=lambda x: x.get("dist_km", 1e9))
            return st[0]["raw"] if st else ""
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""
