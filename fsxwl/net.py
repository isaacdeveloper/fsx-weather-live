"""Downloads: NOAA METAR, winds aloft from Open-Meteo (no API keys) and geocoding with Nominatim."""
import json
import math
import urllib.parse
import urllib.request

UA = "FSXWeatherLive/0.3 (personal flight simulator tool)"
NOAA = "https://aviationweather.gov/api/data/metar"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
# Pressure levels asked for winds aloft: from about 2,500 ft up to about 39,000 ft.
LEVELS_HPA = (925, 850, 700, 600, 500, 400, 300, 250, 200)


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace").strip()
    if not body:
        return []
    return json.loads(body)


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def _clean(items):
    """Keeps only the essentials; tolerates missing fields."""
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        icao = it.get("icaoId") or it.get("station_id")
        raw = it.get("rawOb") or it.get("raw_text")
        lat, lon = it.get("lat"), it.get("lon")
        if not (icao and raw and isinstance(lat, (int, float)) and isinstance(lon, (int, float))):
            continue
        out.append({"icao": str(icao), "raw": str(raw), "lat": float(lat), "lon": float(lon),
                    "elev_m": it.get("elev") if isinstance(it.get("elev"), (int, float)) else None,
                    "name": it.get("name") or ""})
    return out


def metars_near(lat, lon, radius_km=250, limit=25):
    """Latest METARs inside a box around (lat, lon)."""
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    bbox = "%.3f,%.3f,%.3f,%.3f" % (lat - dlat, lon - dlon, lat + dlat, lon + dlon)
    url = NOAA + "?" + urllib.parse.urlencode({"bbox": bbox, "format": "json"})
    items = _clean(_get_json(url))
    seen, res = set(), []
    for s in items:
        if s["icao"] in seen:
            continue
        seen.add(s["icao"])
        s["dist_km"] = haversine_km(lat, lon, s["lat"], s["lon"])
        if s["dist_km"] <= radius_km:
            res.append(s)
    res.sort(key=lambda s: s["dist_km"])
    return res[:limit]


def metars_in_bbox(south, west, north, east):
    """Latest METARs inside a lat/lon box (west > east means it crosses the antimeridian).

    NOAA returns at most ~400 stations and thins them out on very large boxes.
    """
    boxes = [(west, east)] if west <= east else [(west, 180.0), (-180.0, east)]
    seen, res = set(), []
    for w, e in boxes:
        bbox = "%.3f,%.3f,%.3f,%.3f" % (south, w, north, e)
        url = NOAA + "?" + urllib.parse.urlencode({"bbox": bbox, "format": "json"})
        for s in _clean(_get_json(url)):
            if s["icao"] not in seen:
                seen.add(s["icao"])
                res.append(s)
    return res


def thin_grid(stations, south, west, north, east, cols, rows):
    """Keeps at most one station per grid cell so the map stays readable."""
    width = (east - west) % 360 or 360.0
    height = max(north - south, 1e-6)
    # Stable choice per cell, preferring international airports.
    ranked = sorted(stations, key=lambda s: ("intl" not in s["name"].lower(), s["icao"]))
    cells = {}
    for s in ranked:
        cx = int(((s["lon"] - west) % 360) / width * cols)
        cy = int((s["lat"] - south) / height * rows)
        cells.setdefault((min(cx, cols - 1), min(max(cy, 0), rows - 1)), s)
    return list(cells.values())


def winds_aloft(points):
    """Current wind and temperature at several heights over each (lat, lon).

    Returns one list per point, lowest first, of
    (height in metres above sea level, wind direction, knots, temperature in °C).
    """
    if not points:
        return []
    fields = ("geopotential_height", "wind_direction", "wind_speed", "temperature")
    names = ["%s_%dhPa" % (v, p) for p in LEVELS_HPA for v in fields]
    url = OPEN_METEO + "?" + urllib.parse.urlencode({
        "latitude": ",".join("%.2f" % lat for lat, _ in points),
        "longitude": ",".join("%.2f" % lon for _, lon in points),
        "current": ",".join(names), "wind_speed_unit": "kn"})
    res = _get_json(url)
    if isinstance(res, dict):        # a single point is not wrapped in a list
        res = [res]
    if not isinstance(res, list) or len(res) != len(points):
        raise ValueError("unexpected answer from Open-Meteo")
    out = []
    for item in res:
        cur = item.get("current") or {}
        layers = []
        for p in LEVELS_HPA:
            values = [cur.get("%s_%dhPa" % (v, p)) for v in fields]
            if all(isinstance(v, (int, float)) for v in values):
                height, deg, kt, temp = (int(round(v)) for v in values)
                layers.append((height, deg % 360, kt, temp))
        out.append(sorted(layers))
    return out


def metars_by_ids(ids):
    url = NOAA + "?" + urllib.parse.urlencode({"ids": ",".join(ids), "format": "json"})
    return _clean(_get_json(url))


def geocode(query):
    """Address -> (lat, lon, name) with OpenStreetMap Nominatim (occasional use)."""
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": query, "format": "json", "limit": 1})
    res = _get_json(url)
    if not res:
        return None
    r = res[0]
    return float(r["lat"]), float(r["lon"]), r.get("display_name", query)
