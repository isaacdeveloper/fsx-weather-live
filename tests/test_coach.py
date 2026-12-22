import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fsxwl import ai, coach as coachmod, screen  # noqa: E402
from fsxwl.app import App, DEFAULTS  # noqa: E402
from fsxwl.phase import PHASES, PhaseTracker  # noqa: E402


def sample(**kw):
    s = {"on_ground": 1, "gs_kt": 0, "agl_ft": 0, "vs_fpm": 0, "gear": 1, "flaps_idx": 0, "eng": 1}
    s.update(kw)
    return s


def run(tracker, s, start, seconds):
    out = None
    for i in range(seconds):
        out = tracker.update(s, start + i)
    return out


class TestPhase(unittest.TestCase):
    def test_full_flight(self):
        tr, now = PhaseTracker(), 0
        steps = [(sample(eng=0), "cold"), (sample(), "parked"), (sample(gs_kt=12), "taxi"),
                 (sample(gs_kt=90), "takeoff"),
                 (sample(on_ground=0, gs_kt=150, agl_ft=800, vs_fpm=2500), "takeoff"),
                 (sample(on_ground=0, gs_kt=280, agl_ft=8000, vs_fpm=2500, gear=0), "climb"),
                 (sample(on_ground=0, gs_kt=450, agl_ft=35000, vs_fpm=0, gear=0), "cruise"),
                 (sample(on_ground=0, gs_kt=300, agl_ft=20000, vs_fpm=-2000, gear=0), "descent"),
                 (sample(on_ground=0, gs_kt=160, agl_ft=2000, vs_fpm=-700, gear=1, flaps_idx=2), "approach"),
                 (sample(gs_kt=100, flaps_idx=4), "landing"),
                 (sample(gs_kt=15), "taxi_in"), (sample(eng=0), "shutdown")]
        for s, expected in steps:
            phase, _ = run(tr, s, now, 40)
            now += 40
            self.assertEqual(phase, expected)

    def test_short_blip_does_not_change_phase(self):
        tr = PhaseTracker()
        run(tr, sample(on_ground=0, gs_kt=450, agl_ft=35000, gear=0), 0, 40)
        self.assertEqual(tr.update(sample(on_ground=0, agl_ft=35000, vs_fpm=-900, gear=0), 41)[0], "cruise")
        self.assertEqual(tr.update(sample(on_ground=0, agl_ft=35000, vs_fpm=0, gear=0), 42)[0], "cruise")

    def test_engines_started_after_shutdown_is_a_new_flight(self):
        tr = PhaseTracker()
        run(tr, sample(on_ground=0, agl_ft=5000, vs_fpm=2000), 0, 10)
        run(tr, sample(eng=0), 20, 40)
        self.assertEqual(tr.phase, "shutdown")
        run(tr, sample(), 100, 40)
        self.assertEqual(tr.phase, "parked")


class TestProfiles(unittest.TestCase):
    def test_every_text_exists_in_both_languages(self):
        profiles = coachmod.load_profiles()
        self.assertTrue(profiles)
        for p in profiles:
            self.assertEqual(set(p["phases"]), set(PHASES), p["id"])
            for name, block in p["phases"].items():
                self.assertTrue(block["say"]["es"] and block["say"]["en"], (p["id"], name))
                ids = [i["id"] for i in block["items"]]
                self.assertEqual(len(ids), len(set(ids)), (p["id"], name))
                for entry in block["items"] + block["calls"]:
                    self.assertTrue(entry["es"] and entry["en"], (p["id"], name, entry["id"]))
                    for c in [entry["check"]] if "check" in entry else entry.get("when", []):
                        self.assertIn(c[1], coachmod.OPS)
                    entry["es"].format_map(coachmod._Fill())
                    entry["en"].format_map(coachmod._Fill())

    def test_conditions_only_use_known_variables(self):
        from fsxwl.sim import INFO_VARS
        known = {k for k, _, _ in INFO_VARS} | {"lat", "lon", "alt_ft", "hdg", "gs_kt", "wind_dir", "wind_kt",
                                                "eng", "weight_t", "fuel_kg", "head_kt"}
        for p in coachmod.load_profiles():
            for block in p["phases"].values():
                for e in block["items"] + block["calls"]:
                    for c in [e["check"]] if "check" in e else e.get("when", []):
                        self.assertIn(c[0], known, c)

    def test_pick_profile(self):
        ps = coachmod.load_profiles()
        self.assertEqual(coachmod.pick_profile(ps, "Aerosoft Airbus A320-200 CFM")["id"], "airbus_a320")
        self.assertEqual(coachmod.pick_profile(ps, "Cessna 172")["id"], "generic")


class TestSpeeds(unittest.TestCase):
    def setUp(self):
        self.p = coachmod.pick_profile(coachmod.load_profiles(), "Airbus A320")

    def test_reference_weight_gives_reference_speed(self):
        sp = coachmod.approach_speeds(self.p, 60, 0)
        self.assertEqual(sp["vls"], 130)
        self.assertEqual(sp["vapp"], 135)          # minimum 5 kt added
        self.assertEqual(sp["green_dot"], 205)

    def test_headwind_and_weight(self):
        self.assertEqual(coachmod.approach_speeds(self.p, 60, 30)["vapp"], 140)
        self.assertEqual(coachmod.approach_speeds(self.p, 60, 90)["vapp"], 145)   # capped at +15
        self.assertEqual(coachmod.approach_speeds(self.p, 60, -20)["vapp"], 135)  # tailwind: +5
        self.assertLess(coachmod.approach_speeds(self.p, 50, 0)["vls"], 130)

    def test_no_weight_no_speeds(self):
        self.assertEqual(coachmod.approach_speeds(self.p, 0, 0), {})
        self.assertEqual(coachmod.approach_speeds(None, 60, 0), {})


class FakeSim:
    connected = True

    plan_path = ""

    def __init__(self):
        from fsxwl.flight import FlightClock
        self.pos = self.info = None
        self.clock = FlightClock()


class TestCoach(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        cfg = dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, coach_copilot=False, language="es")
        self.app = App(self.tmp, cfg)
        self.app.sim = FakeSim()
        self.coach = self.app.coach

    def feed(self, now, info_kw=None, pos_kw=None):
        info = {"title": "Airbus A320-200", "on_ground": 0, "agl_ft": 5000, "ias_kt": 250, "vs_fpm": 0,
                "gear": 0, "flaps_idx": 0, "eng1": 1, "eng2": 1, "weight_lb": 132277, "light_landing": 0}
        info.update(info_kw or {})
        pos = {"lat": 40.0, "lon": -3.0, "alt_ft": 6000, "hdg": 90, "gs_kt": 250, "wind_dir": 90, "wind_kt": 30,
               "t": now}
        pos.update(pos_kw or {})
        self.app.sim.pos, self.app.sim.info = pos, info
        self.coach.step(now)

    def test_phase_announcement_lists_pending_items(self):
        self.feed(100, {"on_ground": 1, "agl_ft": 0, "ias_kt": 0, "eng1": 0, "eng2": 0, "gs_kt": 0}, {"gs_kt": 0})
        view = self.coach.view()
        self.assertEqual(view["phase"], "cold")
        msg = self.coach.messages_after(0)[0]
        self.assertEqual(msg["kind"], "phase")
        self.assertIn("Pendiente", msg["text"])
        self.assertTrue(any(not i["ok"] for i in view["items"]))

    def test_manual_item_toggles_and_clears_on_phase_change(self):
        self.feed(100, {"on_ground": 1, "agl_ft": 0, "eng1": 0, "eng2": 0}, {"gs_kt": 0})
        self.coach.toggle("pwr")
        self.assertTrue(next(i for i in self.coach.view()["items"] if i["id"] == "pwr")["ok"])
        self.coach.toggle("brk")                    # has a check: cannot be ticked by hand
        self.assertFalse(next(i for i in self.coach.view()["items"] if i["id"] == "brk")["ok"])

    def test_call_fires_once(self):
        self.coach.tracker.phase = "descent"
        self.coach.tracker.flown = True
        base = {"vs_fpm": -1500, "agl_ft": 9000, "ias_kt": 240}
        self.feed(100, base, {"alt_ft": 9800})
        self.feed(101, base, {"alt_ft": 9700})
        calls = [m for m in self.coach.messages_after(0) if m["kind"] == "call"]
        self.assertEqual(len(calls), 1)

    def test_approach_speed_is_in_the_announcement(self):
        self.feed(100, {"vs_fpm": -700, "agl_ft": 2500, "gear": 1, "flaps_idx": 2, "ias_kt": 190})
        self.coach.tracker.phase = "descent"
        for n in range(101, 110):
            self.feed(n, {"vs_fpm": -700, "agl_ft": 2500, "gear": 1, "flaps_idx": 2, "ias_kt": 190})
        texts = " ".join(m["text"] for m in self.coach.messages_after(0))
        self.assertIn("nudos", texts)
        self.assertEqual(self.coach.speeds["vls"], 130)
        self.assertNotIn("?", self.coach.speeds)

    def test_overspeed_flaps_warns_and_repeats_only_after_a_while(self):
        self.feed(100, {"flaps_idx": 3, "ias_kt": 230, "agl_ft": 3000})
        self.feed(101, {"flaps_idx": 3, "ias_kt": 230, "agl_ft": 3000})
        warns = [m for m in self.coach.messages_after(0) if m["kind"] == "warn"]
        self.assertEqual(len(warns), 1)
        self.assertIn("185", warns[0]["text"])

    def test_nothing_happens_in_the_menus(self):
        self.feed(100, None, {"lat": 0.0, "lon": 0.0})
        self.assertIsNone(self.coach.view()["phase"])

    def test_context_has_state_but_no_position(self):
        self.feed(100, {"flaps_n": 5, "flaps_idx": 2})
        ctx = self.coach.context()
        self.assertEqual(ctx["state"]["flaps_label"], "2")
        self.assertNotIn("lat", json.dumps(ctx))
        self.assertNotIn("lon", ctx["state"])


class TestAi(unittest.TestCase):
    ctx = {"lang": "es", "aircraft": "Airbus A320", "profile": "Airbus A320 family", "procedures": {"cruise": ["x"]},
           "limits": {}, "phase": "cruise", "state": {"ias_kt": 250}, "speeds": {"vapp": 135},
           "pending": ["a"], "flight": {"from": "LEMD", "to": "LEBL"}, "weather": {"nearest": "LEMD ..."},
           "so_far": {"phases": [], "recent": []}}

    def test_request_shape(self):
        req = ai.build_request(self.ctx, [("hola", "buenas")], "¿qué hago?", "claude-sonnet-5-5")
        self.assertEqual([m["role"] for m in req["messages"]], ["user", "assistant", "user"])
        self.assertIn("¿qué hago?", req["messages"][-1]["content"])
        self.assertIn("vapp", req["messages"][-1]["content"])
        self.assertEqual(req["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIn("Spanish", req["system"][0]["text"])

    def test_key_from_file_and_env(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertEqual(ai.load_key(d), "")
            with open(os.path.join(d, "coach.json"), "w") as f:
                json.dump({"api_key": "CHANGE-ME-sk"}, f)
            self.assertEqual(ai.load_key(d), "")
            with open(os.path.join(d, "coach.json"), "w") as f:
                json.dump({"api_key": "sk-ant-abc"}, f)
            self.assertEqual(ai.load_key(d), "sk-ant-abc")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "from-env"}):
            self.assertEqual(ai.load_key(d), "from-env")

    def test_ask_parses_reply_and_errors(self):
        class Resp:
            def __init__(self, body): self.body = body
            def read(self): return self.body
            def __enter__(self): return self
            def __exit__(self, *a): return False
        ok = json.dumps({"content": [{"type": "text", "text": "Flaps 1."}]}).encode()
        with mock.patch("urllib.request.urlopen", return_value=Resp(ok)) as m:
            self.assertEqual(ai.ask("k", "m", self.ctx, [], "q"), "Flaps 1.")
            self.assertEqual(m.call_args[0][0].get_header("X-api-key"), "k")
        with mock.patch("urllib.request.urlopen", return_value=Resp(b'{"content": []}')):
            with self.assertRaises(ai.AiError):
                ai.ask("k", "m", self.ctx, [], "q")

    def test_backend_choice(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}):
            with mock.patch("shutil.which", return_value="C:/bin/claude.exe"):
                self.assertEqual(ai.pick_backend("auto", d), ("cli", "C:/bin/claude.exe"))
                self.assertEqual(ai.pick_backend("api", d), ("api", "k"))
            with mock.patch("shutil.which", return_value=None):
                self.assertEqual(ai.pick_backend("auto", d), ("api", "k"))
                self.assertIsNone(ai.pick_backend("cli", d))

    def test_cli_call_sends_prompt_on_stdin_and_cleans_up(self):
        seen = {}

        def fake_run(cmd, input, cwd, **kw):
            seen.update(cmd=cmd, input=input.decode(), cwd=cwd, system=open(cmd[cmd.index("--system-prompt-file") + 1], encoding="utf-8").read())
            return mock.Mock(returncode=0, stdout="Flaps 2.".encode(), stderr=b"")
        with mock.patch("subprocess.run", fake_run):
            self.assertEqual(ai.ask_cli("claude", "sonnet", self.ctx, [("a", "b")], "¿y ahora?"), "Flaps 2.")
        self.assertIn("¿y ahora?", seen["input"])
        self.assertIn("Pilot: a", seen["input"])
        self.assertIn("first officer", seen["system"])
        self.assertEqual(seen["cmd"][seen["cmd"].index("--tools") + 1], "")
        self.assertFalse(os.path.exists(seen["cwd"]))
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout=b"", stderr=b"not logged in")):
            with self.assertRaises(ai.AiError):
                ai.ask_cli("claude", "", self.ctx, [], "q")

    def test_same_question_is_answered_from_memory(self):
        app = App(tempfile.mkdtemp(), dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, language="es"))
        c = app.coach
        c.cache[(None, "hola")] = "ya te lo dije"
        with mock.patch("fsxwl.ai.pick_backend", return_value=("cli", "claude")), \
                mock.patch("fsxwl.ai.ask_cli", side_effect=AssertionError("must not be called")):
            c.ask("  Hola ")
        self.assertEqual([m["text"] for m in c.messages_after(0)][-1], "ya te lo dije")

    def test_image_goes_in_the_api_request_and_the_cli_gets_read_only(self):
        req = ai.build_request(self.ctx, [], "mira", "m", image=b"\x89PNGxx")
        blocks = req["messages"][-1]["content"]
        self.assertEqual(blocks[0]["type"], "image")
        self.assertEqual(blocks[0]["source"]["media_type"], "image/png")
        seen = {}

        def fake_run(cmd, input, cwd, **kw):
            seen.update(cmd=cmd, input=input.decode(), shot=os.path.isfile(os.path.join(cwd, "screen.png")))
            return mock.Mock(returncode=0, stdout=b"Veo el MCDU.", stderr=b"")
        with mock.patch("subprocess.run", fake_run):
            ai.ask_cli("claude", "", self.ctx, [], "mira", image=b"\x89PNGxx")
        self.assertEqual(seen["cmd"][seen["cmd"].index("--tools") + 1], "Read")
        self.assertTrue(seen["shot"])
        self.assertIn("screen.png", seen["input"])

    def test_claude_asks_for_the_screen_and_gets_it_once(self):
        app = App(tempfile.mkdtemp(), dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, language="es"))
        c = app.coach
        calls = []

        def fake(exe, model, ctx, history, question, image=None):
            calls.append(image)
            return ai.SCREEN_TOKEN if image is None else "Veo INIT A vacío: rellena origen y destino."
        with mock.patch("fsxwl.ai.pick_backend", return_value=("cli", "claude")), \
                mock.patch("fsxwl.ai.ask_cli", fake), mock.patch("fsxwl.screen.capture", return_value=b"png"):
            c._answer(("cli", "claude"), "¿qué falta en el MCDU?", False)
        self.assertEqual(calls, [None, b"png"])
        self.assertEqual(c.messages_after(0)[-1]["text"], "Veo INIT A vacío: rellena origen y destino.")
        self.assertEqual(c.cache, {})            # answers that depended on a picture are not reused

    def test_flight_info_and_weather_reach_the_context(self):
        app = App(tempfile.mkdtemp(), dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, language="es"))
        c = app.coach
        plan = {"from": "LEMD", "from_name": "Madrid", "to": "LEBL", "to_name": "Barcelona", "cruise_ft": 35000,
                "waypoints": [{"id": "LEMD", "lat": 40.4, "lon": -3.5}, {"id": "LEBL", "lat": 41.3, "lon": 2.1}]}
        app.sim = FakeSim()
        app.sim.plan_path = "x.pln"
        app.sim.pos = {"lat": 40.5, "lon": -3.0, "gs_kt": 300, "hdg": 80, "t": 0}
        app.sim.info = {"title": "Airbus A320"}
        c.sample = {"gs_kt": 300}
        c.airports["LEBL"] = (time.time(), "LEBL 181000Z 27005KT CAVOK 15/05 Q1018")
        with mock.patch.object(app.plans, "get", return_value=plan):
            info, ctx = c.flight_info(), c.context()
        self.assertEqual((info["from"], info["to"], info["cruise_ft"]), ("LEMD", "LEBL", 35000))
        self.assertGreater(info["to_go_nm"], 100)
        self.assertIn("eta_min", info)
        self.assertEqual(ctx["weather"]["destination"][:4], "LEBL")

    def test_chat_without_key_explains_instead_of_failing(self):
        app = App(tempfile.mkdtemp(), dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, language="es"))
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), mock.patch("shutil.which", return_value=None):
            app.coach.ask("hola")
        kinds = [m["kind"] for m in app.coach.messages_after(0)]
        self.assertEqual(kinds, ["you", "error"])



class TestScreen(unittest.TestCase):
    def test_png_is_valid(self):
        import struct as st
        import zlib as z
        data = screen.png(2, 2, bytes(range(12)))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(st.unpack(">II", data[16:24]), (2, 2))
        idat = data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8]
        self.assertEqual(z.decompress(idat), b"\0" + bytes(range(6)) + b"\0" + bytes(range(6, 12)))

    def test_colour_order_and_fit(self):
        self.assertEqual(screen.bgra_to_rgb(bytes([1, 2, 3, 255, 4, 5, 6, 255])), bytes([3, 2, 1, 6, 5, 4]))
        self.assertEqual(screen.fit(3200, 1800), (1600, 900))
        self.assertEqual(screen.fit(1280, 720), (1280, 720))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_capture(self):
        data = screen.capture("primary")
        self.assertTrue(data.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
