import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fsxwl.sim import Sim  # noqa: E402
from fsxwl import flight  # noqa: E402
from fsxwl.flight import FlightClock, Track, load_track, save_track, saved_flight_time  # noqa: E402
from fsxwl.sim import INFO_SIZE, INFO_VARS, clean_title, parse_info, text_size  # noqa: E402

PLN = """<?xml version="1.0" encoding="Windows-1252"?>
<SimBase.Document Type="AceXML" version="1,0">
  <FlightPlan.FlightPlan>
    <Title>LEMD to LEBL</Title>
    <CruisingAlt>33000</CruisingAlt>
    <DepartureID>LEMD</DepartureID>
    <DestinationID>LEBL</DestinationID>
    <DepartureName>Barajas</DepartureName>
    <DestinationName>El Prat</DestinationName>
    <ATCWaypoint id="LEMD">
      <WorldPosition>N40° 28' 20.00",W3° 33' 39.00",+001998.00</WorldPosition>
      <ICAO><ICAOIdent>LEMD</ICAOIdent></ICAO>
    </ATCWaypoint>
    <ATCWaypoint id="ZZA">
      <WorldPosition>N41° 39' 0.00",W1° 2' 0.00",+033000.00</WorldPosition>
    </ATCWaypoint>
    <ATCWaypoint id="LEBL">
      <WorldPosition>N41° 17' 49.00",E2° 4' 42.00",+000012.00</WorldPosition>
    </ATCWaypoint>
  </FlightPlan.FlightPlan>
</SimBase.Document>
""".encode("cp1252")


def pos(lat, lon, alt=10000, hdg=90, gs=300, t=1000):
    return {"lat": lat, "lon": lon, "alt_ft": alt, "hdg": hdg, "gs_kt": gs, "t": t}


class TestTrack(unittest.TestCase):
    def test_records_movement_and_thins_straight_flight(self):
        tr = flight.Track()
        tr.add(pos(40.0, -3.0))
        tr.add(pos(40.0, -3.0))                 # not moving
        tr.add(pos(40.0, -2.9999, alt=12000))   # only metres away, even with another altitude
        tr.add(pos(40.0, -2.997))               # 250 m straight and level: skipped
        self.assertEqual(len(tr.points), 1)
        tr.add(pos(40.0, -2.99))                # far enough
        tr.add(pos(40.0, -2.988, hdg=100))      # short but turning
        tr.add(pos(40.0, -2.986, alt=10300, hdg=100))  # short but climbing
        self.assertEqual(len(tr.points), 4)
        self.assertGreater(tr.stats()["dist_nm"], 0.5)

    def test_incremental_download(self):
        tr = flight.Track()
        for i in range(5):
            tr.add(pos(40.0, -3.0 + i * 0.02))
        first = tr.since(-1, 0)
        self.assertEqual(len(first["points"]), 5)
        tr.add(pos(40.0, -2.88))
        more = tr.since(first["gen"], 5)
        self.assertEqual((more["from"], len(more["points"])), (5, 1))
        tr.clear()
        again = tr.since(first["gen"], 6)
        self.assertNotEqual(again["gen"], first["gen"])
        self.assertEqual(again["points"], [])

    def test_teleport_starts_a_new_track_and_menu_is_ignored(self):
        tr = flight.Track()
        tr.add(pos(0.0, 90.0))
        self.assertEqual(tr.points, [])
        tr.add(pos(40.0, -3.0))
        tr.add(pos(40.0, -2.98))
        gen = tr.gen
        tr.add(pos(51.0, 0.0))
        self.assertEqual(len(tr.points), 1)
        self.assertNotEqual(tr.gen, gen)

    def test_long_flight_is_capped(self):
        tr = flight.Track()
        for i in range(flight.MAX_POINTS + 10):
            tr.add(pos(40.0, -3.0 + i * 0.01))
        self.assertLessEqual(len(tr.points), flight.MAX_POINTS)


class TestPlan(unittest.TestCase):
    def test_parse(self):
        p = flight.parse_pln(PLN)
        self.assertEqual((p["from"], p["to"], p["cruise_ft"]), ("LEMD", "LEBL", 33000))
        self.assertEqual([w["id"] for w in p["waypoints"]], ["LEMD", "ZZA", "LEBL"])
        self.assertAlmostEqual(p["waypoints"][0]["lat"], 40.4722, 3)
        self.assertAlmostEqual(p["waypoints"][0]["lon"], -3.5608, 3)

    def test_cache_reads_file_and_survives_bad_ones(self):
        d = tempfile.mkdtemp()
        good, bad = os.path.join(d, "a.PLN"), os.path.join(d, "b.PLN")
        with open(good, "wb") as f:
            f.write(PLN)
        with open(bad, "wb") as f:
            f.write(b"not xml")
        c = flight.PlanCache()
        self.assertEqual(c.get(good)["to"], "LEBL")
        self.assertIsNone(c.get(bad))
        self.assertIsNone(c.get(os.path.join(d, "missing.PLN")))
        self.assertIsNone(c.get(""))


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.plan = flight.parse_pln(PLN)
        self.zza = self.plan["waypoints"][1]

    def test_follows_plan_from_the_gps_next_waypoint(self):
        info = {"gps_plan": 1.0, "next_id": "ZZA", "next_lat": self.zza["lat"], "next_lon": self.zza["lon"]}
        r = flight.route_ahead(pos(41.0, -2.5), info, self.plan)
        self.assertEqual(r["source"], "plan")
        self.assertEqual([w["id"] for w in r["points"]], ["ZZA", "LEBL"])
        self.assertTrue(0 < r["progress"] < 1)
        self.assertGreater(r["dist_nm"], r["next_nm"])

    def test_direct_to_a_point_outside_the_plan(self):
        info = {"gps_wp": 1.0, "next_id": "LEZG", "next_lat": 41.0, "next_lon": 0.0}
        r = flight.route_ahead(pos(41.0, -2.5), info, self.plan)
        self.assertEqual((r["source"], [w["id"] for w in r["points"]]), ("gps", ["LEZG"]))

    def test_plan_without_gps_uses_the_closest_leg(self):
        r = flight.route_ahead(pos(41.5, 0.5), {}, self.plan)
        self.assertEqual([w["id"] for w in r["points"]], ["LEBL"])

    def test_without_route_projects_the_track(self):
        r = flight.route_ahead(pos(40.0, -3.0, hdg=0, gs=360), {"track": 90.0}, None)
        self.assertEqual(r["source"], "heading")
        end = r["points"][0]
        self.assertGreater(end["lon"], -2.0)            # 60 NM east
        self.assertAlmostEqual(end["lat"], 40.0, 1)

    def test_nothing_expected_on_the_ground(self):
        r = flight.route_ahead(pos(40.0, -3.0, gs=5), {"on_ground": 1.0}, None)
        self.assertEqual((r["source"], r["points"]), (None, []))


class TestInfo(unittest.TestCase):
    def test_parse_info_block(self):
        data = b""
        for i, (key, _, unit) in enumerate(INFO_VARS):
            data += key.encode().ljust(text_size(key), b"\0") if unit is None else struct.pack("<d", i)
        self.assertEqual(len(data), INFO_SIZE)
        d = parse_info(data)
        self.assertEqual(d["title"], "title")
        self.assertEqual(d["sim_clock"], float(len(INFO_VARS) - 1))

    def test_addon_codes_are_removed_from_the_aircraft_title(self):
        code = "FREEWARE_COPYRIGHT_TenkuuDevelopersStudio_01JUN2013"
        self.assertEqual(clean_title("Plane0  %s OPTANT1110000000_OPTDEC11110 Boeing 787-9 GE " % code),
                         "Boeing 787-9 GE")
        self.assertEqual(clean_title("Boeing 787-10 GEnx KLM | %s OPTANT1110000000_OPTDEC00000" % code),
                         "Boeing 787-10 GEnx KLM")
        self.assertEqual(clean_title("Boeing 787-10 GEnx Rikoooo 3 | %s// Also total length" % code),
                         "Boeing 787-10 GEnx Rikoooo 3")
        self.assertEqual(clean_title("Cessna Skyhawk 172SP Paint1"), "Cessna Skyhawk 172SP Paint1")


class TestFlightClock(unittest.TestCase):
    def save(self, text, encoding="cp1252"):
        fd, path = tempfile.mkstemp(suffix=".FLT")
        os.close(fd)
        self.addCleanup(os.remove, path)
        with open(path, "wb") as f:
            f.write(text.encode(encoding))
        return path

    FLT = "[Main]\r\nTitle=x\r\n\r\n[SimScheduler]\r\nSimSpeed=001.00\r\nSimTime=3372.65\r\n\r\n[Weather]\r\n"

    def test_reads_the_time_stored_in_the_flight(self):
        self.assertEqual(saved_flight_time(self.save(self.FLT)), 3372.65)
        self.assertEqual(saved_flight_time(self.save(self.FLT, "utf-16")), 3372.65)
        self.assertIsNone(saved_flight_time(self.save("[Main]\r\nTitle=x\r\n")))
        self.assertIsNone(saved_flight_time("no-such-file.FLT"))

    def test_counts_on_from_the_saved_time(self):
        c = FlightClock()
        c.tick(1000.0)
        self.assertIsNone(c.seconds)
        c.sync(self.save(self.FLT))
        for sim_clock in (5000.0, 5001.0, 5002.0, 5002.0, 5003.0):     # one second paused
            c.tick(sim_clock)
        self.assertAlmostEqual(c.seconds, 3375.65)
        c.tick(40000.0)      # time of day changed: not flight time
        c.tick(40001.0)
        self.assertAlmostEqual(c.seconds, 3376.65)


class TestSavedTrack(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.flt = os.path.join(self.dir, "my flight.FLT")
        self.write_flight(100)

    def write_flight(self, seconds):
        with open(self.flt, "w") as f:
            f.write("[SimScheduler]\nSimTime=%d\n" % seconds)

    @staticmethod
    def at(lat, lon):
        return {"lat": lat, "lon": lon, "alt_ft": 5000, "hdg": 90, "gs_kt": 200, "t": 1000}

    def saved(self):
        t = Track()
        for lon in (-3.0, -2.98, -2.96):
            t.add(self.at(40.0, lon))
        save_track(self.dir, self.flt, t.snapshot())
        return t

    def test_loading_the_flight_brings_its_track_back(self):
        before = self.saved().snapshot()
        t = Track()                          # the app opened another day
        t.resume_later(load_track(self.dir, self.flt))
        t.add(self.at(51.0, 0.0))            # FSX still reporting somewhere else
        t.add(self.at(40.0, -2.955))         # the loaded flight appears
        self.assertEqual(t.points[:3], before["points"])
        t.add(self.at(40.0, -2.93))
        self.assertGreater(t.dist_km, before["dist_km"])

    def test_another_place_does_not_get_that_track(self):
        self.saved()
        t = Track()
        t.resume_later(load_track(self.dir, self.flt))
        t.add(self.at(51.0, 0.0))
        self.assertEqual(len(t.points), 1)

    def test_flight_saved_again_without_the_app_is_ignored(self):
        self.saved()
        self.write_flight(900)
        self.assertIsNone(load_track(self.dir, self.flt))
        self.assertIsNone(load_track(self.dir, "never saved.FLT"))


class TestLostConnection(unittest.TestCase):
    def sim(self, hr):
        sim = Sim("none.dll", lambda m: None)
        sim._Next = lambda *a: hr
        return sim

    def test_fsx_gone_without_goodbye_disconnects(self):
        self.assertFalse(self.sim(-0x3FFFFEB5)._dispatch())    # 0xC000014B as a signed HRESULT

    def test_no_message_waiting_keeps_the_connection(self):
        self.assertTrue(self.sim(-0x7FFFBFFB)._dispatch())     # E_FAIL

if __name__ == "__main__":
    unittest.main()
