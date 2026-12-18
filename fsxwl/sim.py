"""Connection to FSX through SimConnect.dll (ctypes, __stdcall, 32-bit).

All SimConnect calls are made on a single thread (the worker thread);
the rest of the app only queues commands with `post()`.
"""
import ctypes
import os
import queue
import re
import struct
import sys
import threading
import time

from . import radar
from .flight import FlightClock
from .i18n import t

EXC_NAMES = [
    "NONE", "ERROR", "SIZE_MISMATCH", "UNRECOGNIZED_ID", "UNOPENED", "VERSION_MISMATCH",
    "TOO_MANY_GROUPS", "NAME_UNRECOGNIZED", "TOO_MANY_EVENT_NAMES", "EVENT_ID_DUPLICATE",
    "TOO_MANY_MAPS", "TOO_MANY_OBJECTS", "TOO_MANY_REQUESTS", "WEATHER_INVALID_PORT",
    "WEATHER_INVALID_METAR", "WEATHER_UNABLE_TO_GET_OBSERVATION",
    "WEATHER_UNABLE_TO_CREATE_STATION", "WEATHER_UNABLE_TO_REMOVE_STATION",
    "INVALID_DATA_TYPE", "INVALID_DATA_SIZE", "DATA_ERROR", "INVALID_ARRAY",
    "CREATE_OBJECT_FAILED", "LOAD_FLIGHTPLAN_FAILED", "OPERATION_INVALID_FOR_OBJECT_TYPE",
    "ILLEGAL_OPERATION", "ALREADY_SUBSCRIBED", "INVALID_ENUM", "DEFINITION_ERROR",
    "DUPLICATE_ID", "DATUM_ID", "OUT_OF_BOUNDS", "ALREADY_CREATED",
    "OBJECT_OUTSIDE_REALITY_BUBBLE", "OBJECT_CONTAINER", "OBJECT_AI", "OBJECT_ATC",
    "OBJECT_SCHEDULE",
]

# SIMCONNECT_RECV_ID (SimConnect.h)
RECV_EXCEPTION, RECV_OPEN, RECV_QUIT, RECV_SIMOBJECT_DATA, RECV_WEATHER_OBS = 1, 2, 3, 8, 10
RECV_SYSTEM_STATE = 15
RECV_EVENT_FILENAME = 6
RECV_CLOUD_STATE = 11
DATATYPE_FLOAT64, DATATYPE_STRING64, DATATYPE_STRING256 = 4, 7, 9
PERIOD_VISUAL_FRAME = 3
PERIOD_SECOND = 4
OBJECT_ID_USER = 0
UNUSED = 0xFFFFFFFF
# What every call returns once FSX is gone without saying goodbye (crash or killed):
# STATUS_PIPE_BROKEN, STATUS_PIPE_CLOSING, STATUS_PIPE_DISCONNECTED.
PIPE_LOST = {0xC000014B, 0xC00000B1, 0xC00000B0}

DEF_POS, REQ_POS = 1, 1
DEF_INFO, REQ_INFO = 2, 2
REQ_PLAN = 3
REQ_POS_SEC = 4
REQ_FLIGHT = 5
EVT_FLIGHT_LOADED, EVT_FLIGHT_SAVED = 1, 2
PLAN_POLL_SECONDS = 5
REQ_WX_BASE = 1000
REQ_CLOUD_BASE = 10000     # weather radar: one id per altitude band of each sweep

# Extra aircraft and GPS data shown in the flight panel, read once per second: (key, SimConnect variable, unit).
# A unit of None means a text variable.
INFO_VARS = [
    ("title", b"TITLE", None),
    ("atc_id", b"ATC ID", None),
    ("airline", b"ATC AIRLINE", None),
    ("flight_number", b"ATC FLIGHT NUMBER", None),
    ("model", b"ATC MODEL", None),
    ("next_id", b"GPS WP NEXT ID", None),
    ("ias_kt", b"Airspeed Indicated", b"knots"),
    ("tas_kt", b"Airspeed True", b"knots"),
    ("mach", b"Airspeed Mach", b"mach"),
    ("vs_fpm", b"Vertical Speed", b"feet per minute"),
    ("agl_ft", b"Plane Alt Above Ground", b"feet"),
    ("on_ground", b"Sim On Ground", b"bool"),
    ("oat_c", b"Ambient Temperature", b"celsius"),
    ("tat_c", b"Total Air Temperature", b"celsius"),
    ("fuel_gal", b"Fuel Total Quantity", b"gallons"),
    ("track", b"GPS Ground True Track", b"degrees"),
    ("gps_plan", b"GPS Is Active Flight Plan", b"bool"),
    ("gps_wp", b"GPS Is Active Way Point", b"bool"),
    ("next_lat", b"GPS WP Next Lat", b"degrees"),
    ("next_lon", b"GPS WP Next Lon", b"degrees"),
    ("gear", b"GEAR HANDLE POSITION", b"bool"),
    ("flaps_idx", b"FLAPS HANDLE INDEX", b"number"),
    ("flaps_n", b"FLAPS NUM HANDLE POSITIONS", b"number"),
    ("spoilers_armed", b"SPOILERS ARMED", b"bool"),
    ("parking_brake", b"BRAKE PARKING POSITION", b"bool"),
    ("light_landing", b"LIGHT LANDING", b"bool"),
    ("light_taxi", b"LIGHT TAXI", b"bool"),
    ("light_strobe", b"LIGHT STROBE", b"bool"),
    ("light_beacon", b"LIGHT BEACON", b"bool"),
    ("light_nav", b"LIGHT NAV", b"bool"),
    ("autopilot", b"AUTOPILOT MASTER", b"bool"),
    ("weight_lb", b"TOTAL WEIGHT", b"pounds"),
    ("fuel_lb", b"FUEL TOTAL QUANTITY WEIGHT", b"pounds"),
    ("eng1", b"GENERAL ENG COMBUSTION:1", b"bool"),
    ("eng2", b"GENERAL ENG COMBUSTION:2", b"bool"),
    ("eng3", b"GENERAL ENG COMBUSTION:3", b"bool"),
    ("eng4", b"GENERAL ENG COMBUSTION:4", b"bool"),
    ("qnh_mb", b"KOHLSMAN SETTING MB", b"millibars"),
    ("sim_clock", b"ABSOLUTE TIME", b"seconds"),   # keep last
]
LONG_TEXT = {"title"}     # add-on aircraft put their codes in the title, so the real name may come late


def text_size(key):
    return 256 if key in LONG_TEXT else 64


INFO_SIZE = sum(text_size(key) if unit is None else 8 for key, _, unit in INFO_VARS)

# Internal codes some add-ons put in the aircraft title.
_TITLE_JUNK = re.compile(r"FREEWARE_COPYRIGHT\S*|\bOPT[A-Z]{3}\d\S*|^\s*Plane\d+\b|\|")


def clean_title(title):
    """'Plane0  FREEWARE_COPYRIGHT_x OPTANT111_OPTDEC11 Boeing 787-9 GE' -> 'Boeing 787-9 GE'."""
    return " ".join(_TITLE_JUNK.sub(" ", title.split("//")[0]).split())   # "//" starts a comment


def parse_info(payload):
    """Unpacks the data block of the INFO_VARS definition."""
    out, off = {}, 0
    for key, _, unit in INFO_VARS:
        if unit is None:
            size = text_size(key)
            out[key] = payload[off:off + size].split(b"\0", 1)[0].decode("cp1252", "replace").strip()
            off += size
        else:
            out[key] = struct.unpack_from("<d", payload, off)[0]
            off += 8
    out["title"] = clean_title(out["title"])
    return out


def is_32bit_python():
    return struct.calcsize("P") * 8 == 32


class Sim:
    def __init__(self, dll_path, log):
        self.dll_path = dll_path
        self.log = log
        self.connected = False
        self.pos = None            # dict lat, lon, alt_ft, hdg, gs_kt, wind_dir, wind_kt, t
        self.info = None           # dict with the INFO_VARS keys
        self.plan_path = ""        # .PLN file of the flight plan active in FSX
        self.clock = FlightClock() # time flown, kept across saving and loading
        self.on_position = None    # called on the worker thread with every new position
        self.on_flight = None      # called with (.FLT path, True if saved / False if loaded)
        self._plan_asked = 0.0
        self.radar_range = 0       # NM the radar window is showing (0 = nobody is looking)
        self.radar = None          # last complete sweep: dict lat, lon, range, levels, t
        self._sweep = None         # sweep waiting for its replies
        self._sweeps = 0
        self.readback = {}         # icao -> METAR returned by FSX
        self.last_error = ""
        self._h = None
        self._dll = None
        self._q = queue.Queue()
        self._stop = threading.Event()
        self._created = set()
        self._create_pkts = {}     # SimConnect packet id -> icao of a WeatherCreateStation call
        self._custom_on = False
        self._glob_orig = None     # FSX's GLOB observation before custom weather overwrote it
        self._checks = {}          # request id -> label of a post-injection readback check
        self._diag_running = False
        self._exc = []             # exceptions received (for the diagnostic)
        self._req = REQ_WX_BASE
        self._thread = threading.Thread(target=self._run, name="simconnect", daemon=True)

    # ---------- public API (any thread) ----------
    def start(self):
        if sys.platform != "win32":
            self.last_error = t("sim_win")
            return
        if not is_32bit_python():
            self.last_error = t("sim_32")
            self.log(self.last_error)
            return
        if not os.path.isfile(self.dll_path):
            self.last_error = t("sim_nodll", path=self.dll_path)
            self.log(self.last_error)
            return
        self._thread.start()

    def stop(self):
        self._stop.set()

    def post(self, fn, *args):
        self._q.put((fn, args))

    # ---------- SimConnect calls (worker thread only) ----------
    def _bind(self):
        d = ctypes.WinDLL(self.dll_path)
        H, C = ctypes.c_void_p, ctypes.c_char_p
        L, U, F, I = ctypes.c_long, ctypes.c_uint32, ctypes.c_float, ctypes.c_int

        def sig(name, args):
            f = getattr(d, name)
            f.restype = L
            f.argtypes = args
            return f

        self._Open = sig("SimConnect_Open", [ctypes.POINTER(H), C, H, U, H, U])
        self._Close = sig("SimConnect_Close", [H])
        self._AddDef = sig("SimConnect_AddToDataDefinition", [H, U, C, C, I, F, U])
        self._ReqData = sig("SimConnect_RequestDataOnSimObject", [H, U, U, U, I, U, U, U, U])
        self._Next = sig("SimConnect_GetNextDispatch",
                         [H, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(U)])
        self._SetCustom = sig("SimConnect_WeatherSetModeCustom", [H])
        self._SetGlobal = sig("SimConnect_WeatherSetModeGlobal", [H])
        self._Create = sig("SimConnect_WeatherCreateStation", [H, U, C, C, F, F, F])
        self._Remove = sig("SimConnect_WeatherRemoveStation", [H, U, C])
        self._SetObs = sig("SimConnect_WeatherSetObservation", [H, U, C])
        self._ReqNearest = sig("SimConnect_WeatherRequestObservationAtNearestStation", [H, U, F, F])
        self._ReqStation = sig("SimConnect_WeatherRequestObservationAtStation", [H, U, C])
        self._SetRate = sig("SimConnect_WeatherSetDynamicUpdateRate", [H, U])
        self._LastPkt = sig("SimConnect_GetLastSentPacketID", [H, ctypes.POINTER(U)])
        self._SysState = sig("SimConnect_RequestSystemState", [H, U, C])
        self._Subscribe = sig("SimConnect_SubscribeToSystemEvent", [H, U, C])
        self._CloudState = sig("SimConnect_WeatherRequestCloudState", [H, U, F, F, F, F, F, F, U])
        self._dll = d

    def _connect(self):
        h = ctypes.c_void_p()
        hr = self._Open(ctypes.byref(h), b"FSX Weather Live", None, 0, None, 0)
        if hr != 0:
            return False
        self._h = h
        names = [(b"Plane Latitude", b"degrees"), (b"Plane Longitude", b"degrees"),
                 (b"Plane Altitude", b"feet"), (b"Plane Heading Degrees True", b"degrees"),
                 (b"Ground Velocity", b"knots"),
                 (b"Ambient Wind Direction", b"degrees"), (b"Ambient Wind Velocity", b"knots")]
        for n, u in names:
            self._AddDef(h, DEF_POS, n, u, DATATYPE_FLOAT64, 0.0, UNUSED)
        # Every 6th visual frame (~5-10 Hz) so the wind overlay follows turns smoothly.
        self._ReqData(h, REQ_POS, DEF_POS, OBJECT_ID_USER, PERIOD_VISUAL_FRAME, 0, 0, 5, 0)
        # And once per second: the per-frame request sends nothing while FSX is paused.
        self._ReqData(h, REQ_POS_SEC, DEF_POS, OBJECT_ID_USER, PERIOD_SECOND, 0, 0, 0, 0)
        for key, name, unit in INFO_VARS:
            kind = DATATYPE_FLOAT64
            if unit is None:
                kind = DATATYPE_STRING256 if key in LONG_TEXT else DATATYPE_STRING64
            self._AddDef(h, DEF_INFO, name, unit, kind, 0.0, UNUSED)
        self._ReqData(h, REQ_INFO, DEF_INFO, OBJECT_ID_USER, PERIOD_SECOND, 0, 0, 0, 0)
        # Which flight is loaded now, and tell us whenever another one is loaded or saved.
        self.clock.reset()
        self._SysState(h, REQ_FLIGHT, b"FlightLoaded")
        self._Subscribe(h, EVT_FLIGHT_LOADED, b"FlightLoaded")
        self._Subscribe(h, EVT_FLIGHT_SAVED, b"FlightSaved")
        self._plan_asked = 0.0
        self.connected = True
        self._created.clear()
        self._create_pkts.clear()
        self._custom_on = False
        self.log(t("sim_connected"))
        return True

    def _disconnect(self):
        if self._h is not None:
            try:
                self._Close(self._h)
            except Exception:
                pass
        self._h = None
        self.connected = False
        self.pos = None
        self.info = None
        self.radar = None
        self._sweep = None
        self.plan_path = ""
        self.clock.reset()
        self._created.clear()
        self._custom_on = False
        self._glob_orig = None     # belongs to the FSX that just went away

    def _flight_file(self, path, saved):
        self.clock.sync(path)
        if self.on_flight:
            self.on_flight(path, saved)

    def _radar_poll(self):
        """Asks FSX for the clouds around the aircraft while the radar window is open."""
        rng, pos = self.radar_range, self.pos
        if not rng or not pos:
            return
        last = self._sweep
        if last and last["range"] == rng and time.time() - last["t"] < radar.SWEEP_SECONDS:
            return
        self._sweeps = (self._sweeps + 1) % 1000
        first = REQ_CLOUD_BASE + self._sweeps * len(radar.BANDS)
        self._sweep = {"first": first, "bands": {}, "range": rng, "lat": pos["lat"], "lon": pos["lon"],
                       "t": time.time()}
        south, west, north, east = radar.box(pos["lat"], pos["lon"], rng)
        for i, (low, high) in enumerate(radar.BANDS):
            self._CloudState(self._h, first + i, south, west, low, north, east, high, 0)

    def _cloud_reply(self, req, grid):
        sw = self._sweep
        if not sw or not 0 <= req - sw["first"] < len(radar.BANDS) or len(grid) != radar.CELLS ** 2:
            return      # late reply of an older sweep
        sw["bands"][req - sw["first"]] = grid
        if len(sw["bands"]) == len(radar.BANDS):
            self.radar = {"lat": sw["lat"], "lon": sw["lon"], "range": sw["range"], "t": sw["t"],
                          "levels": radar.smooth(radar.levels(list(sw["bands"].values())))}

    def _dispatch(self):
        for _ in range(200):
            ptr = ctypes.c_void_p()
            cb = ctypes.c_uint32()
            hr = self._Next(self._h, ctypes.byref(ptr), ctypes.byref(cb))
            if (hr & 0xFFFFFFFF) in PIPE_LOST:
                self.log(t("sim_quit"))
                return False
            if hr != 0 or not ptr.value:      # nothing waiting
                return True
            data = ctypes.string_at(ptr.value, cb.value)
            _size, _ver, rid = struct.unpack_from("<III", data, 0)
            if rid == RECV_QUIT:
                self.log(t("sim_quit"))
                return False
            if rid == RECV_EXCEPTION:
                exc, sendid, idx = struct.unpack_from("<III", data, 12)
                name = EXC_NAMES[exc] if exc < len(EXC_NAMES) else str(exc)
                self.last_error = t("sim_exc", name=name, pid=sendid, idx=idx)
                self._exc.append(name)
                if name == "WEATHER_UNABLE_TO_CREATE_STATION" and sendid in self._create_pkts:
                    # The station already exists in FSX: it is not ours, so never remove it later.
                    self._created.discard(self._create_pkts.pop(sendid))
                if not self._diag_running:
                    self.log(self.last_error)
            elif rid == RECV_SIMOBJECT_DATA and cb.value >= 40:
                req = struct.unpack_from("<I", data, 12)[0]
                if req in (REQ_POS, REQ_POS_SEC) and cb.value >= 40 + 7 * 8:
                    lat, lon, alt, hdg, gs, wdir, wkt = struct.unpack_from("<7d", data, 40)
                    self.pos = {"lat": lat, "lon": lon, "alt_ft": alt, "hdg": hdg, "gs_kt": gs,
                                "wind_dir": wdir, "wind_kt": wkt, "t": time.time()}
                    if self.on_position:
                        self.on_position(self.pos)
                elif req == REQ_INFO and cb.value >= 40 + INFO_SIZE:
                    self.info = parse_info(data[40:])
                    self.clock.tick(self.info["sim_clock"])
            elif rid == RECV_SYSTEM_STATE and cb.value >= 24:
                req = struct.unpack_from("<I", data, 12)[0]
                path = data[24:].split(b"\0", 1)[0].decode("mbcs", "replace")
                if req == REQ_PLAN:
                    self.plan_path = path
                elif req == REQ_FLIGHT:
                    self._flight_file(path, False)
            elif rid == RECV_EVENT_FILENAME and cb.value > 24:
                event = struct.unpack_from("<I", data, 16)[0]
                if event in (EVT_FLIGHT_LOADED, EVT_FLIGHT_SAVED):
                    self._flight_file(data[24:284].split(b"\0", 1)[0].decode("mbcs", "replace"),
                                      event == EVT_FLIGHT_SAVED)
            elif rid == RECV_CLOUD_STATE and cb.value > 20:
                req, size = struct.unpack_from("<II", data, 12)
                self._cloud_reply(req, data[20:20 + size])
            elif rid == RECV_WEATHER_OBS:
                req = struct.unpack_from("<I", data, 12)[0]
                txt = data[16:].split(b"\0", 1)[0].decode("ascii", "replace")
                self.readback[req] = txt
                if req in self._checks:
                    self.log(t("sim_check", label=self._checks.pop(req), txt=txt))
                elif req >= 5000:
                    self.log(t("sim_readback", req=req, txt=txt))
        return True

    def _run(self):
        try:
            self._bind()
        except Exception as e:  # DLL cannot be loaded
            self.last_error = t("sim_loadfail", err=e)
            self.log(self.last_error)
            return
        while not self._stop.is_set():
            if not self.connected:
                if not self._connect():
                    time.sleep(3)
                    continue
            try:
                while True:
                    fn, args = self._q.get_nowait()
                    try:
                        fn(self, *args)
                    except Exception as e:
                        self.log(t("sim_cmd_err", err=repr(e)))
            except queue.Empty:
                pass
            try:
                if time.time() - self._plan_asked > PLAN_POLL_SECONDS:
                    self._plan_asked = time.time()
                    self._SysState(self._h, REQ_PLAN, b"FlightPlan")
                self._radar_poll()
                if not self._dispatch():
                    self._disconnect()
            except Exception as e:
                self.log(t("sim_read_err", err=repr(e)))
                self._disconnect()
            time.sleep(0.1)
        self._disconnect()

    # ---------- weather commands (run on the worker thread) ----------
    def _next_req(self):
        # Stay below 5000: the diagnostic uses fixed ids from 5001.
        self._req = self._req + 1 if self._req < 4900 else REQ_WX_BASE + 1
        return self._req

    def _last_packet(self):
        pid = ctypes.c_uint32()
        return pid.value if self._LastPkt(self._h, ctypes.byref(pid)) == 0 else None

    def cmd_enable_custom(self, freeze=True):
        hr = self._SetCustom(self._h)
        self._custom_on = True
        self.log("WeatherSetModeCustom hr=0x%08X" % (hr & 0xFFFFFFFF))
        if freeze:
            # Stop FSX from evolving ("dynamic weather") the injected conditions on its own.
            hr = self._SetRate(self._h, 0)
            self.log("WeatherSetDynamicUpdateRate(0) hr=0x%08X" % (hr & 0xFFFFFFFF))

    def cmd_restore_global(self, rate=None):
        if not self._custom_on and not self._created and self._glob_orig is None:
            return  # FSX weather was never touched on this connection: nothing to restore
        for icao in list(self._created):
            self._Remove(self._h, self._next_req(), icao.encode("ascii"))
        self._created.clear()
        self._create_pkts.clear()
        self._custom_on = False
        hr = self._SetGlobal(self._h)
        self._restore_glob()
        self.log(t("sim_restore", hr=hr & 0xFFFFFFFF))
        if rate is not None:
            self._SetRate(self._h, int(rate))

    def _restore_glob(self):
        """Puts back FSX's own GLOB observation if custom weather replaced it."""
        if self._glob_orig:
            self._SetObs(self._h, 0, self._glob_orig.encode("ascii", "ignore"))
            self.log(t("sim_glob_restored"))
        self._glob_orig = None

    def _set_glob(self, metar, seconds):
        if self._glob_orig is None:
            req = self._next_req()
            self._ReqStation(self._h, req, b"GLOB")
            end = time.time() + 1.5
            while req not in self.readback and time.time() < end:
                self._dispatch()
                time.sleep(0.05)
            self._glob_orig = self.readback.pop(req, "")
        return self._SetObs(self._h, int(seconds), metar.encode("ascii", "ignore"))

    def cmd_apply(self, stations, seconds, freeze=True, glob_metar=None):
        """stations: list of dicts with icao, name, lat, lon, elev_m, sim_metar.

        glob_metar: also set FSX's global station (GLOB) so the weather covers places
        between and beyond the stations (custom weather). Without it, a GLOB set earlier
        is given back to FSX."""
        from collections import Counter
        if not self._custom_on:
            self.cmd_enable_custom(freeze)
        self._exc.clear()
        self._diag_running = True      # silences per-exception logging
        ok = 0
        try:
            if glob_metar:
                hr = self._set_glob(glob_metar, seconds)
                if hr != 0:
                    self.log("SetObservation GLOB hr=0x%08X" % (hr & 0xFFFFFFFF))
            else:
                self._restore_glob()
            for s in stations:
                icao = s["icao"].encode("ascii", "ignore")
                if s["icao"] not in self._created:
                    hr = self._Create(self._h, self._next_req(), icao, s.get("name", "").encode("ascii", "ignore"),
                                      float(s["lat"]), float(s["lon"]), float(s.get("elev_m") or 0.0))
                    self._created.add(s["icao"])
                    pid = self._last_packet()
                    if pid is not None:
                        self._create_pkts[pid] = s["icao"]
                    if hr != 0:
                        self.log("CreateStation %s hr=0x%08X" % (s["icao"], hr & 0xFFFFFFFF))
                hr = self._SetObs(self._h, int(seconds), s["sim_metar"].encode("ascii", "ignore"))
                if hr == 0:
                    ok += 1
                else:
                    self.log("SetObservation %s hr=0x%08X" % (s["icao"], hr & 0xFFFFFFFF))
            self._pump(0.6)
        finally:
            self._diag_running = False
        c = Counter(self._exc)
        extra = t("sim_exc_list", lst=", ".join("%s x%d" % kv for kv in sorted(c.items()))) if c \
            else t("sim_noexc")
        self.log(t("sim_sent", ok=ok, n=len(stations), extra=extra))

    def cmd_check(self, lat, lon, label):
        """Asks FSX what weather it has now at the station nearest the aircraft (logged on reply)."""
        req = self._next_req()
        self._checks[req] = label
        self._ReqNearest(self._h, req, float(lat), float(lon))

    # ---------- diagnostic ----------
    def _pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self._dispatch()
            time.sleep(0.05)

    def _diag_set(self, label, metar):
        self._exc.clear()
        hr = self._SetObs(self._h, 0, metar.encode("ascii", "ignore"))
        self._pump(0.8)
        res = list(self._exc)
        self.log("DIAG %-22s -> %s   [%s]" % (label, t("dg_ok") if not res and hr == 0
                                               else t("dg_bad") + " " + ",".join(res or ["hr=0x%08X" % (hr & 0xFFFFFFFF)]),
                                               metar))

    def cmd_diag(self, lat, lon, parsed, sample_icao):
        """Asks FSX for its own format and tries string variants, logging which ones it accepts."""
        import re
        from .metar import to_simconnect
        self._diag_running = True
        try:
            self.log(t("dg_start"))
            self._ReqNearest(self._h, 5001, float(lat), float(lon))
            self._pump(1.5)
            near = self.readback.get(5001, "")
            self._ReqStation(self._h, 5002, b"GLOB")
            self._pump(1.5)
            sid = re.split(r"[&\s]", near.strip())[0] if near.strip() else ""
            if not re.fullmatch(r"[A-Z0-9]{3,4}", sid or ""):
                sid = sample_icao
            if not near:
                self.log(t("dg_nonear"))
            self.log(t("dg_station", sid=sid))

            base = to_simconnect(sid, parsed, include_type=False)
            with_type = to_simconnect(sid, parsed, include_type=True)
            stamp = base.split()[1]
            self.cmd_enable_custom()
            for label, m in [
                (t("dg_t1"), with_type),
                (t("dg_t2"), base),
                (t("dg_t3"), re.sub(r"\b\d+KM\b", "6SM", base)),
                (t("dg_t4"), "%s %s 27012KT SKC 14/05 Q1021" % (sid, stamp)),
                (t("dg_t5"), "%s 030405Z 27007KT 15SM SKC 17/13 A2992" % sid),
            ]:
                self._diag_set(label, m)

            self._SetGlobal(self._h)
            self._custom_on = False
            for label, m in [
                (t("dg_g1"), re.sub(r"^\S+", "GLOB", base, count=1)),
                (t("dg_g2"), re.sub(r"^\S+", "GLOB", with_type, count=1)),
                (t("dg_g3"), "GLOB 030405Z 27007KT 15SM SKC 17/13 A2992"),
            ]:
                self._diag_set(label, m)
            glob = self.readback.get(5002, "")
            if glob:
                # The G tests overwrote the global weather: put back what FSX had before.
                self._diag_set(t("dg_restore"), glob)
            self.log(t("dg_end"))
        finally:
            self._diag_running = False
