"""Flown track, flight plan (.PLN) parsing and the expected route ahead of the aircraft."""
import math
import os
import re
import threading
import xml.etree.ElementTree as ET

from .net import haversine_km

KM_PER_NM = 1.852

# ---------- flown track ----------
MIN_KM = 0.03          # closer than this to the last point: the aircraft has not really moved
STEP_KM = 0.5          # straight and level: one point every STEP_KM
TURN_DEG = 3           # ...but also when the heading changes this much
CLIMB_FT = 100         # ...or the altitude
JUMP_KM = 30           # a bigger jump between two samples is a new flight (teleport / flight loaded)
MAX_POINTS = 4000


def in_menu(lat, lon):
    """While in its menus FSX reports the aircraft at latitude 0, longitude 0 or 90."""
    return abs(lat) < 0.05 and (abs(lon) < 0.05 or abs(lon - 90) < 0.05)


class Track:
    """Points [lat, lon, alt_ft, gs_kt, unix_time] of where the aircraft has really been."""

    def __init__(self):
        self.lock = threading.Lock()
        self.gen = 0          # changes when earlier points are removed: clients must reload everything
        self.flight = 1       # changes when a different flight starts
        self._reset()

    def _reset(self):
        self.points = []
        self.dist_km = 0.0
        self.started = None
        self._last_pos = None   # last sample seen, stored or not (to detect teleports)
        self._last_hdg = 0.0

    def clear(self):
        with self.lock:
            self._reset()
            self.gen += 1
            self.flight += 1

    def add(self, p):
        """p: aircraft position dict (lat, lon, alt_ft, hdg, gs_kt, t)."""
        lat, lon = p["lat"], p["lon"]
        if in_menu(lat, lon):
            return
        with self.lock:
            prev, self._last_pos = self._last_pos, (lat, lon)
            if prev and haversine_km(lat, lon, *prev) > JUMP_KM:
                self._reset()
                self._last_pos = (lat, lon)
                self.gen += 1
                self.flight += 1
            if self.points:
                last = self.points[-1]
                d = haversine_km(lat, lon, last[0], last[1])
                turn = abs((p["hdg"] - self._last_hdg + 180) % 360 - 180)
                if d < MIN_KM or (d < STEP_KM and turn < TURN_DEG and abs(p["alt_ft"] - last[2]) < CLIMB_FT):
                    return
                self.dist_km += d
            else:
                self.started = p["t"]
            self._last_hdg = p["hdg"]
            self.points.append([round(lat, 5), round(lon, 5), round(p["alt_ft"]), round(p["gs_kt"]), round(p["t"])])
            if len(self.points) > MAX_POINTS:
                # Very long flight: halve the detail of the older half.
                half = len(self.points) // 2
                self.points = self.points[:half:2] + self.points[half:]
                self.gen += 1

    def since(self, gen, n):
        """Points the client does not have yet (everything if its copy is from another generation)."""
        with self.lock:
            if gen != self.gen or not 0 <= n <= len(self.points):
                n = 0
            return {"gen": self.gen, "from": n, "points": self.points[n:]}

    def stats(self):
        with self.lock:
            return {"dist_nm": self.dist_km / KM_PER_NM, "started": self.started}


# ---------- flight plan ----------
_LLA = re.compile(r"([NS])\s*(\d+)\D+?(\d+)\D+?([\d.]+)\D*?,\s*([EW])\s*(\d+)\D+?(\d+)\D+?([\d.]+)")


def parse_lla(text):
    """'N40° 28' 20.00",W3° 33' 39.00",+001998.00' -> (lat, lon), or None."""
    m = _LLA.search(text or "")
    if not m:
        return None
    ns, d1, m1, s1, ew, d2, m2, s2 = m.groups()
    lat = int(d1) + int(m1) / 60 + float(s1) / 3600
    lon = int(d2) + int(m2) / 60 + float(s2) / 3600
    return (-lat if ns == "S" else lat, -lon if ew == "W" else lon)


def parse_pln(data):
    """FSX .PLN file contents (bytes) -> dict with departure, destination, cruise altitude and waypoints."""
    root = ET.fromstring(data)
    fp = root.find("FlightPlan.FlightPlan")
    if fp is None:
        raise ValueError("not a flight plan")

    def text(tag):
        return (fp.findtext(tag) or "").strip()

    wps = []
    for w in fp.findall("ATCWaypoint"):
        pos = parse_lla(w.findtext("WorldPosition"))
        if pos:
            ident = (w.findtext("ICAO/ICAOIdent") or w.get("id") or "").strip()
            wps.append({"id": ident, "lat": pos[0], "lon": pos[1]})
    try:
        cruise = round(float(text("CruisingAlt")))
    except ValueError:
        cruise = None
    return {"title": text("Title"), "from": text("DepartureID"), "from_name": text("DepartureName"),
            "to": text("DestinationID"), "to_name": text("DestinationName"),
            "cruise_ft": cruise, "waypoints": wps}


class PlanCache:
    """Reads the .PLN FSX reports as active, again only when the file changes."""

    def __init__(self, log=None):
        self.log = log
        self._key = None
        self._plan = None

    def get(self, path):
        if not path:
            return None
        if not os.path.isfile(path) and os.path.isfile(path + ".PLN"):
            path += ".PLN"
        try:
            key = (path, os.path.getmtime(path))
        except OSError:
            return None
        if key != self._key:
            self._key, self._plan = key, None
            try:
                with open(path, "rb") as f:
                    self._plan = parse_pln(f.read())
            except (OSError, ValueError, ET.ParseError, LookupError) as e:
                if self.log:
                    self.log("%s: %s" % (os.path.basename(path), e))
        return self._plan


# ---------- expected route ----------
MATCH_KM = 4            # the GPS' next waypoint is "the same" as a plan waypoint within this distance
PROJECT_MIN = 10        # without any route: where the aircraft will be in this many minutes


def destination_point(lat, lon, bearing, km):
    """Great-circle destination."""
    d, b = km / 6371.0, math.radians(bearing)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180


def _nearest_leg_end(wps, lat, lon):
    """Index of the waypoint that ends the plan leg the aircraft is closest to."""
    def detour(i):
        a, b = wps[i - 1], wps[i]
        return (haversine_km(lat, lon, a["lat"], a["lon"]) + haversine_km(lat, lon, b["lat"], b["lon"])
                - haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]))
    return min(range(1, len(wps)), key=detour)


def route_ahead(pos, info, plan):
    """What lies ahead of the aircraft.

    Returns {"source": "plan" | "gps" | "heading" | None, "points": [{id, lat, lon}], "dist_nm", "next_nm",
    "progress"}. `points` excludes the aircraft itself; `progress` (0-1) is only known when following a plan.
    """
    info = info or {}
    lat, lon = pos["lat"], pos["lon"]
    wps = plan["waypoints"] if plan else []
    gps_wp = None
    if (info.get("gps_plan") or info.get("gps_wp")) and (info.get("next_lat") or info.get("next_lon")):
        gps_wp = {"id": info.get("next_id", ""), "lat": info["next_lat"], "lon": info["next_lon"]}

    source, points = None, []
    if gps_wp:
        near = [(haversine_km(w["lat"], w["lon"], gps_wp["lat"], gps_wp["lon"]), i) for i, w in enumerate(wps)]
        best = min(near) if near else None
        if best and best[0] <= MATCH_KM:
            source, points = "plan", wps[best[1]:]
        else:                       # "direct to" a point that is not in the plan
            source, points = "gps", [gps_wp]
    elif len(wps) > 1:              # plan loaded but the GPS is not following it
        source, points = "plan", wps[_nearest_leg_end(wps, lat, lon):]

    if not points:
        if info.get("on_ground") or pos["gs_kt"] < 30:
            return {"source": None, "points": [], "dist_nm": None, "next_nm": None, "progress": None}
        track = info.get("track", pos["hdg"])
        end = destination_point(lat, lon, track, pos["gs_kt"] * KM_PER_NM * PROJECT_MIN / 60)
        return {"source": "heading", "points": [{"id": "", "lat": end[0], "lon": end[1]}],
                "dist_nm": None, "next_nm": None, "progress": None}

    dist, here = 0.0, (lat, lon)
    for w in points:
        dist += haversine_km(here[0], here[1], w["lat"], w["lon"])
        here = (w["lat"], w["lon"])
    progress = None
    if source == "plan":
        total = sum(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(wps, wps[1:]))
        if total > 0:
            progress = max(0.0, min(1.0, 1 - dist / total))
    return {"source": source, "points": points, "dist_nm": dist / KM_PER_NM, "progress": progress,
            "next_nm": haversine_km(lat, lon, points[0]["lat"], points[0]["lon"]) / KM_PER_NM}
