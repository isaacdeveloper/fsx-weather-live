import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fsxwl.navcalc import runway_hint, descent_profile  # noqa: E402
from fsxwl.phase import PhaseTracker  # noqa: E402


def run(samples):
    t, now, last = PhaseTracker(), 0.0, None
    for s in samples:
        for _ in range(8):
            now += 1
            last = t.update(s, now)[0]
    return last


GROUND = dict(on_ground=1, eng=1, gs_kt=0, agl_ft=0)


class PhaseTests(unittest.TestCase):
    def test_lineup(self):
        s = dict(GROUND, light_strobe=1, light_landing=1, flaps_idx=1, parking_brake=0)
        self.assertEqual(run([GROUND, s]), "lineup")
        self.assertEqual(run([GROUND]), "parked")

    def test_go_around(self):
        app = dict(agl_ft=1500, vs_fpm=-700, gear=1, flaps_idx=4, on_ground=0, gs_kt=140)
        ga = dict(app, vs_fpm=1800, agl_ft=1200)
        self.assertEqual(run([app, ga]), "go_around")
        self.assertEqual(run([app, ga, dict(ga, agl_ft=3500)]), "climb")

    def test_touch_and_go(self):
        air = dict(agl_ft=200, vs_fpm=500, gear=1, flaps_idx=1, on_ground=0, gs_kt=120)
        land = dict(on_ground=1, eng=1, gs_kt=120, agl_ft=0, flaps_idx=1)
        self.assertEqual(run([air, dict(air, vs_fpm=-600), land, air]), "takeoff")


class NavTests(unittest.TestCase):
    def test_runway(self):
        r = runway_hint(330, 12)
        self.assertEqual((r["runway_by_wind"], r["headwind_kt"], r["crosswind_kt"]), ("33", 12, 0))
        self.assertIsNone(runway_hint(330, 2))
        self.assertIsNone(runway_hint(None, 10))

    def test_descent(self):
        d = descent_profile(36000, 2000, 160, 450)
        self.assertEqual(d["top_of_descent_nm_from_destination"], 102)
        self.assertEqual(d["nm_to_top_of_descent"], 58)
        self.assertNotIn("ft_above_3to1_profile", d)
        self.assertEqual(descent_profile(10000, 2000, 24, 250)["ft_above_3to1_profile"], 0)


class CopilotTests(unittest.TestCase):
    def setUp(self):
        from test_coach import FakeSim
        from fsxwl.app import App, DEFAULTS
        import tempfile
        self.app = App(tempfile.mkdtemp(), dict(DEFAULTS, simconnect_dll="x.dll", coach_voice=False, language="es"))
        self.app.sim = FakeSim()
        self.c = self.app.coach
        self.c._backend_at = (1e18, ("cli", "claude"))     # a backend is "there"
        self.c.sample = {"gear": 0, "flaps_idx": 0, "on_ground": 0, "eng": 1}
        self.c.tracker.phase = "approach"

    def look(self, reply, change=False):
        from unittest import mock
        def fake(*a, **k):
            if change:
                self.c.sample = dict(self.c.sample, gear=1)
            return reply
        with mock.patch.object(self.c, "_ask_ai", side_effect=fake), \
                mock.patch("fsxwl.coach.ai.pick_backend", return_value=("cli", "claude")):
            self.c._look([])
        return [m["text"] for m in self.c.messages_after(0)]

    def test_speaks_and_stays_silent(self):
        self.assertEqual(self.look("[[OK]]"), [])
        self.assertEqual(self.look("Flaps dos, velocidad bien."), ["Flaps dos, velocidad bien."])

    def test_late_reply_is_dropped(self):
        self.assertEqual(self.look("Baja el tren.", change=True), [])

    def test_monitor_model_is_the_fast_one(self):
        from unittest import mock
        with mock.patch("fsxwl.coach.ai.ask_cli", return_value="x") as m:
            self.c._ask_ai(("cli", "claude"), {}, [], "q", None, monitor=True)
            self.c._ask_ai(("cli", "claude"), {}, [], "q", None)
        self.assertEqual([c.args[1] for c in m.call_args_list], ["haiku", "sonnet"])

    def test_pause_stops_following(self):
        self.app.sim.connected = True
        self.c._visible = True
        info = {"title": "A320", "sim_clock": 100, "on_ground": 0}
        self.app.sim.pos, self.app.sim.info = {"lat": 40.0, "lon": -3.0, "t": 10, "hdg": 0, "gs_kt": 0}, info
        self.c.step(10)
        self.app.sim.pos["t"] = 15
        self.c.step(15)
        self.assertEqual(self.c.sample_t, 0)


if __name__ == "__main__":
    unittest.main()
