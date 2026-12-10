"""Sends the flight to the user's web server (see server/) so other people can follow it live.

Configured in remote.json, next to config.json. That file holds the API key, so git ignores it.
"""
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import flight as flightmod
from .i18n import SUPPORTED, t
from .metar import summary, weather_info

DEFAULT_INTERVAL = 3
MAX_STATIONS = 25
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def load_remote(base_dir):
    """-> (settings or None, error note or None). No remote.json, or no URL in it, means "not wanted"."""
    path = os.path.join(base_dir, "remote.json")
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        url = str(data.get("url") or "").strip()
        key = str(data.get("api_key") or "").strip()
        interval = max(1.0, float(data.get("interval_seconds") or DEFAULT_INTERVAL))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        return None, ("pub_badfile", {"err": e})
    if not url:
        return None, None
    u = urlparse(url)
    # The key travels in a header: without https anyone on the way could read it.
    if not (u.scheme == "https" and u.hostname) and not (u.scheme == "http" and u.hostname in LOCAL_HOSTS):
        return None, ("pub_https", {})
    if len(key) < 16 or "CHANGE-ME" in key or not key.isascii() or not key.isprintable():
        return None, ("pub_nokey", {})
    page = url[:-len("api.php")] if url.endswith("api.php") else url.rstrip("/") + "/"
    return {"page": page, "api": page + "api.php", "key": key, "interval": interval}, None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the API key to another server."""

    def redirect_request(self, *a, **kw):
        return None


class Publisher:
    def __init__(self, app):
        self.app = app
        self.settings, self.error = load_remote(app.base_dir)   # error: (key, kwargs), rendered per language
        self.sent_at = None
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._session = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        self._cursor = (None, -1, 0)      # flight id, track generation and points the server already has
        self._stop = threading.Event()

    def flight_id(self):
        return "%s-%d" % (self._session, self.app.track.flight)

    def snapshot(self):
        """What visitors get to see, or None when there is no aircraft to show.

        Deliberately leaves out the log and error messages (they contain paths of this PC).
        """
        app = self.app
        p = app.sim.pos
        if not (app.sim.connected and p) or flightmod.in_menu(p["lat"], p["lon"]):
            return None
        fl = app.flight_state()
        with app.lock:
            # Each visitor picks a language, so the weather descriptions go in all of them.
            stations = [dict(public, summaries={lang: summary(s["_d"], lang) for lang in SUPPORTED},
                             texts={lang: weather_info(s["_d"], lang)["text"] for lang in SUPPORTED})
                        for s, public in zip(app.stations, app._public(app.stations[:MAX_STATIONS]))]
            updated = app.updated
        return {"pos": p, "flight": fl, "stations": stations, "updated": updated}

    def send_once(self):
        """One upload. Returns True if something was sent and accepted."""
        state = self.snapshot()
        if state is None:
            return False
        fid = self.flight_id()
        sent_id, gen, n = self._cursor
        if sent_id != fid:
            gen, n = -1, 0
        track = self.app.track.since(gen, n)
        body = {"flight": fid, "gen": track["gen"], "from": track["from"], "points": track["points"], "state": state}
        try:
            req = urllib.request.Request(
                self.settings["api"], json.dumps(body, allow_nan=False).encode("utf-8"),
                {"Content-Type": "application/json", "X-API-Key": self.settings["key"],
                 "User-Agent": "FSXWeatherLive"}, method="POST")
            with self._opener.open(req, timeout=10) as r:
                answer = json.loads(r.read(10000))
            self._cursor = (fid, int(answer["gen"]), int(answer["n"]))
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read(2000))["error"]
            except (ValueError, KeyError, TypeError, OSError):
                detail = e.reason
            self._fail("HTTP %d: %s" % (e.code, detail))
            return False
        except Exception as e:      # no network, wrong URL, server returning HTML...
            self._fail(str(e))
            return False
        if self.error or self.sent_at is None:
            self.app.log(t("pub_ok", url=self.settings["page"]))
        self.error = None
        self.sent_at = time.time()
        return True

    def _fail(self, msg):
        note = ("pub_fail", {"err": msg})
        if not self.error or str(self.error[1].get("err")) != msg:    # log each problem once
            self.app.log(t(note[0], **note[1]))
        self.error = note

    def status(self):
        """For the local web UI."""
        return {"enabled": bool(self.settings), "url": self.settings["page"] if self.settings else "",
                "live": bool(self.sent_at and not self.error and time.time() - self.sent_at < 20),
                "error": t(self.error[0], **self.error[1]) if self.error else ""}

    def _run(self):
        while not self._stop.is_set():
            try:
                self.send_once()
            except Exception as e:
                self._fail(str(e))
            # Slow down while the server is failing.
            self._stop.wait(max(30, self.settings["interval"]) if self.error else self.settings["interval"])

    def start(self):
        if self.error:
            self.app.log(t(self.error[0], **self.error[1]))
        if self.settings:
            self.app.log(t("pub_on", url=self.settings["page"]))
            threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stop.set()
