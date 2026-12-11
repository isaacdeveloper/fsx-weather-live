import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fsxwl import publish  # noqa: E402
from fsxwl.app import App, DEFAULTS  # noqa: E402

KEY = "test-key-0123456789abcdef"
SERVER = os.path.join(os.path.dirname(__file__), "..", "server")
PHP = shutil.which("php")


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def position(lat, lon, alt=5000):
    return {"lat": lat, "lon": lon, "alt_ft": alt, "hdg": 90.0, "gs_kt": 200.0, "wind_dir": 270.0, "wind_kt": 10.0,
            "t": time.time()}


class TestRemoteSettings(unittest.TestCase):
    def load(self, data):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        if data is not None:
            write(os.path.join(d, "remote.json"), data if isinstance(data, str) else json.dumps(data))
        return publish.load_remote(d)

    def test_not_configured_is_silent(self):
        self.assertEqual(self.load(None), (None, None))
        self.assertEqual(self.load({"url": "", "api_key": ""}), (None, None))

    def test_valid(self):
        for url in ("https://example.com/flight", "https://example.com/flight/", "https://example.com/flight/api.php"):
            s, err = self.load({"url": url, "api_key": KEY})
            self.assertIsNone(err)
            self.assertEqual(s["api"], "https://example.com/flight/api.php")

    def test_rejected(self):
        for data, why in (({"url": "http://example.com/", "api_key": KEY}, "pub_https"),
                          ({"url": "https://example.com/", "api_key": "short"}, "pub_nokey"),
                          ({"url": "https://example.com/", "api_key": "CHANGE-ME-CHANGE-ME"}, "pub_nokey"),
                          ("{not json", "pub_badfile")):
            s, err = self.load(data)
            self.assertIsNone(s)
            self.assertEqual(err[0], why)


@unittest.skipUnless(PHP, "PHP is not installed")
class TestServer(unittest.TestCase):
    """The desktop app against the real PHP server."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.web = os.path.join(self.tmp, "web")
        shutil.copytree(SERVER, self.web, ignore=shutil.ignore_patterns("data", "config.php"))
        self.configure(KEY)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = "http://127.0.0.1:%d/" % port
        php = subprocess.Popen([PHP, "-d", "opcache.enable=0", "-S", "127.0.0.1:%d" % port, "-t", self.web],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(php.wait)
        self.addCleanup(php.kill)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.05)

    def configure(self, key):
        write(os.path.join(self.web, "config.php"), "<?php return ['api_key' => '%s', 'keep_hours' => 24];" % key)

    def make_app(self, key=KEY):
        write(os.path.join(self.tmp, "remote.json"), json.dumps({"url": self.url, "api_key": key}))
        app = App(self.tmp, dict(DEFAULTS, simconnect_dll="none.dll"))
        app.sim.connected = True
        return app

    def fly(self, app, lat, lon):
        app.sim.pos = position(lat, lon)
        app.track.add(app.sim.pos)

    def read(self, **query):
        q = "&".join("%s=%s" % kv for kv in query.items())
        with urllib.request.urlopen(self.url + "api.php?" + q) as r:
            return json.loads(r.read())

    def raw_post(self, body, key=KEY):
        req = urllib.request.Request(self.url + "api.php", body, {"X-API-Key": key}, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_flight_is_published_incrementally(self):
        app = self.make_app()
        self.assertEqual(self.read(), {"id": None})
        self.fly(app, 40.0, -3.0)
        self.fly(app, 40.0, -2.99)
        self.assertTrue(app.publisher.send_once(), app.publisher.error)
        r = self.read()
        self.assertEqual(r["id"], app.publisher.flight_id())
        self.assertTrue(r["live"])
        self.assertEqual(len(r["points"]), 2)
        self.assertEqual(r["state"]["pos"]["lat"], 40.0)
        self.assertNotIn("log", r["state"])

        self.fly(app, 40.0, -2.98)
        self.assertTrue(app.publisher.send_once())
        more = self.read(flight=r["id"], gen=r["gen"], n=2)
        self.assertEqual((more["from"], len(more["points"])), (2, 1))

    def test_weather_is_sent_in_both_languages(self):
        app = self.make_app()
        app.stations = app._build([{"icao": "LEMD", "raw": "LEMD 201000Z 27012KT 9999 FEW030 14/05 Q1021",
                                    "lat": 40.47, "lon": -3.56}])
        self.fly(app, 40.0, -3.0)
        self.assertTrue(app.publisher.send_once(), app.publisher.error)
        station = self.read()["state"]["stations"][0]
        self.assertNotEqual(station["texts"]["es"], station["texts"]["en"])
        summaries = station["summaries"]
        self.assertIn("Viento", summaries["es"])
        self.assertIn("Wind", summaries["en"])

    def test_server_that_lost_the_track_gets_it_again(self):
        app = self.make_app()
        self.fly(app, 40.0, -3.0)
        self.fly(app, 40.0, -2.99)
        app.publisher.send_once()
        shutil.rmtree(os.path.join(self.web, "data"))
        self.fly(app, 40.0, -2.98)
        app.publisher.send_once()     # the server answers it has nothing
        app.publisher.send_once()     # ...so everything is sent again
        self.assertEqual(len(self.read()["points"]), 3)

    def test_each_flight_has_its_own_id(self):
        app = self.make_app()
        self.fly(app, 40.0, -3.0)
        app.publisher.send_once()
        first = self.read()["id"]
        self.fly(app, 51.0, 0.0)      # teleport: another flight
        app.publisher.send_once()
        latest = self.read()
        self.assertNotEqual(latest["id"], first)
        self.assertEqual(len(latest["points"]), 1)
        self.assertEqual(self.read(flight=first)["state"]["pos"]["lat"], 40.0)

    def test_viewers_are_counted_as_they_come_and_go(self):
        app = self.make_app()
        self.fly(app, 40.0, -3.0)
        app.publisher.send_once()
        flight = self.read()["id"]
        self.assertEqual(self.read()["viewers"], 0)             # no visitor id: not counted
        self.assertEqual(self.read(v="visitor-one")["viewers"], 1)
        self.assertEqual(self.read(v="visitor-one")["viewers"], 1)
        self.assertEqual(self.read(v="visitor-two")["viewers"], 2)
        self.assertEqual(self.read(flight=flight, v="visitor-one", bye=1)["viewers"], 1)
        path = os.path.join(self.web, "data", "viewers-%s.json" % flight)
        write(path, json.dumps({"visitor-two": int(time.time()) - 60}))    # closed without saying bye
        self.assertEqual(self.read()["viewers"], 0)

    def test_nothing_sent_without_a_flight(self):
        app = self.make_app()
        self.assertFalse(app.publisher.send_once())
        app.sim.pos = position(0.0, 0.0)          # FSX menu
        self.assertFalse(app.publisher.send_once())
        self.assertEqual(self.read(), {"id": None})

    def test_wrong_key_is_rejected(self):
        app = self.make_app("another-key-0123456789")
        self.fly(app, 40.0, -3.0)
        self.assertFalse(app.publisher.send_once())
        self.assertIn("401", app.publisher.status()["error"])
        self.assertEqual(self.read(), {"id": None})

    def test_unconfigured_server_accepts_nothing(self):
        self.configure("CHANGE-ME")
        self.assertEqual(self.raw_post(b"{}", "CHANGE-ME"), 503)

    def test_bad_input_is_rejected(self):
        good = {"flight": "abcdefgh-1", "gen": 0, "from": 0, "points": [], "state": {}}
        self.assertEqual(self.raw_post(b"nonsense"), 400)
        self.assertEqual(self.raw_post(json.dumps(dict(good, flight="../../config")).encode()), 400)
        self.assertEqual(self.raw_post(json.dumps(dict(good, points=[["<script>", 0, 0, 0, 0]])).encode()), 400)
        self.assertEqual(self.raw_post(b" " * (1024 * 1024 + 10)), 413)
        self.assertEqual(self.read(flight="../config"), self.read(flight="nope"))


if __name__ == "__main__":
    unittest.main()
