"""Floating weather radar: the clouds FSX has ahead of the aircraft.

FSX answers SimConnect_WeatherRequestCloudState with a 64x64 grid (row 0 south, column 0
west) that only says whether each cell has cloud. Asking once per altitude band gives how
thick the cloud is in each cell, which is what the colours show. The screen is laid out
like the navigation display of an airliner.

The window is a Toplevel on the Tk thread of the wind overlay. Drag it by any point, resize
it from any corner, collapse it to its title bar with the "—" button.
"""
import json
import math
import os

from .i18n import t

CELLS = 64
BANDS = ((0, 6000), (6000, 12000), (12000, 18000), (18000, 24000), (24000, 50000))   # feet
SWEEP_SECONDS = 2.0
RANGES = (10, 20, 40)           # NM; FSX only has clouds some 20 NM around the aircraft

BAR_H, CORNER = 30, 16
MIN_W, MIN_H = 240, 200
BG, BAR, FG, DIM, EDGE = "#000000", "#1b2733", "#e8eef4", "#6b7c8c", "#2c3a48"
GREEN, CYAN, YELLOW, AMBER, WHITE = "#00e040", "#30d8f0", "#ffe000", "#ffa000", "#ffffff"
COLORS = {1: "#00c832", 2: "#f0b400", 3: "#e8141c"}
CURSORS = {"nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw"}


# ---------- data (no Tk) ----------
def box(lat, lon, range_nm):
    """(min lat, min lon, max lat, max lon) of the square reaching range_nm from the aircraft."""
    dlat = range_nm / 60.0
    dlon = dlat / max(0.1, math.cos(math.radians(lat)))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def levels(grids):
    """One grid per altitude band -> per cell 0 (clear), 1 (thin), 2, or 3 (three bands or more)."""
    return bytes(min(3, sum(1 for v in column if v)) for column in zip(*grids))


def smooth(grid):
    """64x64 levels -> 128x128 with rounded edges instead of square blocks."""
    n = CELLS

    def blur(a):          # weights 1-2-1 along rows, and turns rows into columns
        out = []
        for row in a:
            r = [row[0]] + list(row) + [row[-1]]
            out.append([(r[i] + 2 * r[i + 1] + r[i + 2]) / 4 for i in range(n)])
        return [list(col) for col in zip(*out)]

    soft = blur(blur([grid[i * n:(i + 1) * n] for i in range(n)]))

    def double(line):     # each cell becomes two, leaning towards its neighbour
        out = []
        for i, v in enumerate(line):
            out.append(0.75 * v + 0.25 * line[max(i - 1, 0)])
            out.append(0.75 * v + 0.25 * line[min(i + 1, n - 1)])
        return out

    wide = [double(row) for row in soft]
    fine = [list(row) for row in zip(*(double(col) for col in zip(*wide)))]
    return bytes((v >= 0.25) + (v >= 1.25) + (v >= 2.25) for row in fine for v in row)


def bearing_distance(lat, lon, to_lat, to_lon):
    """(true bearing in degrees, distance in NM) to a nearby point."""
    north = (to_lat - lat) * 60
    east = ((to_lon - lon + 180) % 360 - 180) * 60 * math.cos(math.radians(lat))
    return math.degrees(math.atan2(east, north)) % 360, math.hypot(north, east)


def weather_ahead(shapes, range_nm):
    """True if there is thick cloud close to the nose."""
    for level, pts in shapes:
        right = sum(p[0] for p in pts) / 4
        ahead = sum(p[1] for p in pts) / 4
        if level == 3 and ahead > 0 and abs(right) < ahead * 0.5 and ahead <= range_nm:
            return True
    return False


def echoes(sweep, lat, lon, hdg, range_nm):
    """Cloud cells ahead of the aircraft, as (level, [(right, ahead) x 4]) in NM.

    Neighbouring cells of a row with the same level are merged into one shape."""
    half = sweep["range"]
    grid = sweep["levels"]
    cells = math.isqrt(len(grid))
    size = 2.0 * half / cells
    k = math.cos(math.radians(lat))
    east0 = (sweep["lon"] - lon) * 60 * k - half       # west edge of the grid, from the aircraft
    north0 = (sweep["lat"] - lat) * 60 - half          # south edge
    s, c = math.sin(math.radians(hdg)), math.cos(math.radians(hdg))

    def turn(e, n):
        return e * c - n * s, n * c + e * s

    out = []
    for row in range(cells):
        n = north0 + row * size
        run_level, run_start = 0, 0
        for col in range(cells + 1):
            level = grid[row * cells + col] if col < cells else 0
            if level:
                right, ahead = turn(east0 + (col + 0.5) * size, n + size / 2)
                if ahead < 0 or math.hypot(right, ahead) > range_nm:
                    level = 0
            if level != run_level:
                if run_level:
                    a, b = east0 + run_start * size, east0 + col * size
                    out.append((run_level, [turn(a, n), turn(b, n), turn(b, n + size), turn(a, n + size)]))
                run_level, run_start = level, col
    return out


def resized(corner, geom, dx, dy):
    """New (x, y, w, h) after dragging a corner by (dx, dy); the opposite corner stays put."""
    x, y, w, h = geom
    nw = max(MIN_W, w - dx if "w" in corner else w + dx)
    nh = max(MIN_H, h - dy if "n" in corner else h + dy)
    if "w" in corner:
        x += w - nw
    if "n" in corner:
        y += h - nh
    return x, y, nw, nh


def corner_at(px, py, w, h):
    """"nw", "ne", "sw", "se" if the point is on a corner of a w x h window, else ""."""
    v = "n" if py <= CORNER else "s" if py >= h - CORNER else ""
    side = "w" if px <= CORNER else "e" if px >= w - CORNER else ""
    return v + side if v and side else ""


# ---------- window ----------
class RadarWindow:
    def __init__(self, app):
        self.app = app
        self.visible = bool(app.cfg.get("radar", False))
        self.path = os.path.join(app.base_dir, "radar.json")
        self.x, self.y, self.w, self.h = 270, 40, 440, 460
        self.range = 20
        self.minimized = False
        self._load()
        self.win = None

    def set_visible(self, on):
        self.visible = bool(on)

    def _load(self):
        """Position, size and range of the last time."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.x, self.y = int(d["x"]), int(d["y"])
            self.w, self.h = max(MIN_W, int(d["w"])), max(MIN_H, int(d["h"]))
            self.range = d["range"] if d["range"] in RANGES else 20
            self.minimized = bool(d["minimized"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"x": self.x, "y": self.y, "w": self.w, "h": self.h,
                           "range": self.range, "minimized": self.minimized}, f)
        except OSError as e:
            self.app.log(f"radar.json: {e}")

    # ---------- Tk thread only ----------
    def attach(self, root):
        import tkinter as tk
        win = tk.Toplevel(root)
        win.title("FSX Weather Live - radar")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", float(self.app.cfg.get("overlay_alpha", 0.85)))
        except Exception:
            pass
        self.win = win
        self.c = tk.Canvas(win, bg=BG, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._motion)
        self.c.bind("<ButtonRelease-1>", self._release)
        self.c.bind("<Motion>", self._hover)
        self.c.bind("<MouseWheel>", lambda e: self._step_range(-1 if e.delta > 0 else 1))
        self._keep_on_screen()
        self._grab = None
        self._shown = True
        self._drawn = None
        self._place()
        self._tick()

    def _keep_on_screen(self):
        """A saved position may belong to a monitor that is no longer there."""
        try:
            import ctypes
            m = ctypes.windll.user32.GetSystemMetrics
            left, top, width, height = m(76), m(77), m(78), m(79)     # all monitors together
        except (AttributeError, OSError):
            left, top = 0, 0
            width, height = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        self.x = max(left - self.w + 80, min(self.x, left + width - 80))
        self.y = max(top, min(self.y, top + height - BAR_H))

    def _height(self):
        return BAR_H if self.minimized else self.h

    def _place(self):
        self.win.geometry("%dx%d+%d+%d" % (self.w, self._height(), self.x, self.y))
        self._drawn = None

    def _buttons(self):
        """name -> (x0, x1) of the title bar buttons."""
        return {"close": (self.w - 44, self.w - 18), "min": (self.w - 72, self.w - 46),
                "range": (self.w - 136, self.w - 76)}

    def _button_at(self, x, y):
        if y > BAR_H:
            return ""
        return next((name for name, (a, b) in self._buttons().items() if a <= x <= b), "")

    def _corner(self, x, y):
        return "" if self.minimized else corner_at(x, y, self.w, self.h)

    def _hover(self, e):
        corner = self._corner(e.x, e.y)
        cursor = CURSORS[corner] if corner else "hand2" if self._button_at(e.x, e.y) else "fleur"
        self.c.configure(cursor=cursor)

    def _press(self, e):
        self._grab = None
        button = self._button_at(e.x, e.y)
        if button == "close":
            self.set_visible(False)
        elif button == "min":
            self.minimized = not self.minimized
            self._place()
            self._save()
        elif button == "range":
            self._step_range(1, wrap=True)
        else:
            self._grab = (self._corner(e.x, e.y), e.x_root, e.y_root, (self.x, self.y, self.w, self.h))

    def _motion(self, e):
        if not self._grab:
            return
        corner, x0, y0, geom = self._grab
        dx, dy = e.x_root - x0, e.y_root - y0
        if corner:
            self.x, self.y, self.w, self.h = resized(corner, geom, dx, dy)
        else:
            self.x, self.y = geom[0] + dx, geom[1] + dy
        self._place()
        self._draw()

    def _release(self, _e):
        if self._grab:
            self._grab = None
            self._save()

    def _step_range(self, step, wrap=False):
        i = RANGES.index(self.range) + step
        i = i % len(RANGES) if wrap else max(0, min(i, len(RANGES) - 1))
        if RANGES[i] != self.range:
            self.range = RANGES[i]
            self._drawn = None
            self._save()

    def _tick(self):
        try:
            if self.visible != self._shown:
                self._shown = self.visible
                if self._shown:
                    self.win.deiconify()
                    self._drawn = None
                else:
                    self.win.withdraw()
            # Only ask FSX for clouds while somebody can see them.
            self.app.sim.radar_range = self.range if self._shown and not self.minimized else 0
            if self._shown:
                self.win.attributes("-topmost", True)  # FSX may steal the top spot on focus
                self._draw()
        except Exception as e:
            self.app.log(t("ov_fail", err=e))
        self.win.after(200, self._tick)

    def _draw(self):
        sim = self.app.sim
        p, sweep, info = sim.pos, sim.radar, sim.info or {}
        key = (self.w, self._height(), self.range, t("rd_title"), sim.connected,
               p and (round(p["hdg"]), round(p["lat"], 3), round(p["lon"], 3), round(p["gs_kt"]),
                      round(p["wind_dir"]), round(p["wind_kt"])),
               round(info.get("tas_kt", 0)), info.get("next_id"), sweep and sweep["t"])
        if key == self._drawn:
            return
        self._drawn = key
        self.c.delete("all")
        if not self.minimized:
            self._scope(p if sim.connected else None, sweep, info)
        self._bar()
        if not self.minimized:
            self._grips()

    def _bar(self):
        c, w = self.c, self.w
        c.create_rectangle(0, 0, w, BAR_H, fill=BAR, outline=EDGE)
        c.create_text(20, BAR_H / 2, anchor="w", fill=FG, font=("Segoe UI", 9, "bold"), text=t("rd_title"))
        labels = {"close": "✕", "min": "▢" if self.minimized else "—", "range": "%d NM" % self.range}
        for name, (a, b) in self._buttons().items():
            c.create_rectangle(a, 5, b, BAR_H - 5, fill=BG, outline=EDGE)
            c.create_text((a + b) / 2, BAR_H / 2, fill=FG, font=("Segoe UI", 9, "bold"), text=labels[name])

    def _scope(self, p, sweep, info):
        c, w, h = self.c, self.w, self.h
        cx, cy = w / 2, h - 46                                  # the aircraft
        # Pixels for the whole range. The arc may be wider than the window, as on the real one.
        radius = max(60, min(cy - BAR_H - 62, w * 0.62))
        px = radius / self.range

        def at(angle, r):
            """Screen point r pixels from the aircraft, angle degrees right of the nose."""
            a = math.radians(angle)
            return cx + r * math.sin(a), cy - r * math.cos(a)

        fresh = bool(p and sweep and sweep["range"] == self.range)
        shapes = echoes(sweep, p["lat"], p["lon"], p["hdg"], self.range) if fresh else []
        for level, pts in shapes:
            flat = [v for right, ahead in pts for v in (cx + right * px, cy - ahead * px)]
            c.create_polygon(flat, fill=COLORS[level], outline=COLORS[level])

        # Range rings, with the distance on the left side.
        for i in range(1, 4):
            r = radius * i / 4
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=180, style="arc",
                         outline=WHITE, dash=(6, 5))
            if i >= 2:
                x, y = at(-68, r)
                self._label(x, y, "%g" % (self.range * i / 4), CYAN, 9)

        # Compass arc, turning with the heading.
        c.create_arc(cx - radius, cy - radius, cx + radius, cy + radius, start=0, extent=180,
                     style="arc", outline=WHITE, width=2)
        hdg = p["hdg"] if p else 0
        for mark in range(0, 360, 5):
            angle = (mark - hdg + 180) % 360 - 180
            if abs(angle) > 75:
                continue
            long = mark % 10 == 0
            c.create_line(*at(angle, radius), *at(angle, radius + (9 if long else 5)), fill=WHITE)
            if long and p:
                x, y = at(angle, radius + 19)
                c.create_text(x, y, fill=WHITE, angle=-angle, text="%d" % (mark // 10),
                              font=("Consolas", 12 if mark % 30 == 0 else 9))

        # Next waypoint of the GPS.
        waypoint = None
        if p and info.get("gps_wp") and info.get("next_id"):
            brg, dist = bearing_distance(p["lat"], p["lon"], info["next_lat"], info["next_lon"])
            waypoint = (info["next_id"], brg, dist)
            angle = (brg - hdg + 180) % 360 - 180
            r = dist * px
            if abs(angle) < 90:
                c.create_line(cx, cy, *at(angle, min(r, radius)), fill=GREEN, width=2)
                if r <= radius:
                    x, y = at(angle, r)
                    c.create_polygon(x, y - 6, x + 5, y, x, y + 6, x - 5, y, fill="", outline=WHITE, width=2)
                    self._label(x + 9, y - 8, info["next_id"], WHITE, 9, "w")

        # Heading line, lubber mark and the aircraft.
        c.create_line(cx, cy - radius, cx, cy - 14, fill=GREEN)
        c.create_line(cx, cy - radius - 9, cx, cy - radius + 9, fill=YELLOW, width=3)
        c.create_line(cx, cy - 15, cx, cy + 22, fill=YELLOW, width=3)
        c.create_line(cx - 22, cy, cx + 22, cy, fill=YELLOW, width=3)
        c.create_line(cx - 8, cy + 18, cx + 8, cy + 18, fill=YELLOW, width=3)

        if p:
            self._readouts(p, info, waypoint)

        message = t("ov_nosim") if not p else t("rd_scan") if not fresh else "" if shapes else t("rd_clear")
        if message:
            self._label(cx, cy - radius * 0.4, message, WHITE, 10, "center")
        if weather_ahead(shapes, self.range):
            c.create_rectangle(cx - 76, h - 22, cx + 76, h - 4, fill=BG, outline=WHITE)
            c.create_text(cx, h - 13, fill=AMBER, font=("Consolas", 11, "bold"), text="WEATHER AHEAD")
        self._label(w - 16, h - 36, "WX", GREEN, 11, "e")

    def _label(self, x, y, text, color, size, anchor="center"):
        """Text on a black patch, readable over the echoes."""
        item = self.c.create_text(x, y, text=text, fill=color, anchor=anchor, font=("Consolas", size, "bold"))
        self.c.tag_lower(self.c.create_rectangle(self.c.bbox(item), fill=BG, outline=""), item)

    def _readouts(self, p, info, waypoint):
        """Speeds and wind on the top left, next waypoint on the top right."""
        c, w, top = self.c, self.w, BAR_H + 12

        def line(x, y, parts):
            for text, color, size in parts:
                item = c.create_text(x, y, anchor="w", text=text, fill=color, font=("Consolas", size, "bold"))
                x = c.bbox(item)[2] + 2

        tas = "%d" % info["tas_kt"] if "tas_kt" in info else "---"
        line(8, top, [("GS", WHITE, 9), ("%d " % p["gs_kt"], GREEN, 12), ("TAS", WHITE, 9), (tas, GREEN, 12)])
        wdir, wkt = p["wind_dir"], p["wind_kt"]
        line(8, top + 18, [("%03d/%d" % (round(wdir) % 360 or 360, round(wkt)), GREEN, 12)])
        if wkt >= 1:
            a = math.radians(wdir + 180 - p["hdg"])             # where the wind blows to
            dx, dy = 10 * math.sin(a), -10 * math.cos(a)
            c.create_line(20 - dx, top + 41 - dy, 20 + dx, top + 41 + dy, fill=GREEN, width=2, arrow="last")
        if waypoint:
            name, brg, dist = waypoint
            font = ("Consolas", 12, "bold")
            c.create_text(w - 8, top, anchor="e", fill=WHITE, font=font,
                          text="%s %03d°" % (name, round(brg) % 360 or 360))
            c.create_text(w - 8, top + 18, anchor="e", fill=GREEN, font=font, text="%.1f NM" % dist)

    def _grips(self):
        """Marks on the four corners, where the window can be resized."""
        c, w, h = self.c, self.w, self.h
        c.create_rectangle(0, 0, w - 1, h - 1, outline=EDGE)
        for x, sx in ((2, 1), (w - 3, -1)):
            for y, sy in ((2, 1), (h - 3, -1)):
                c.create_line(x, y + sy * 10, x, y, x + sx * 10, y, fill=FG, width=2)
