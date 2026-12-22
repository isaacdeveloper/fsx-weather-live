"""Which phase of the flight the aircraft is in, worked out from the telemetry alone."""

PHASES = ("cold", "parked", "taxi", "lineup", "takeoff", "climb", "cruise", "descent", "approach",
          "go_around", "landing", "taxi_in", "shutdown")

# Seconds a new phase has to hold before it is announced (so a bump does not flip it back and forth).
HOLD = {"takeoff": 2.0, "landing": 2.0, "cruise": 30.0}
HOLD_DEFAULT = 6.0


class PhaseTracker:
    """Feed it one sample per second: a dict with on_ground, gs_kt, agl_ft, vs_fpm, gear, flaps_idx, eng."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.phase = None
        self.flown = False        # has this flight been airborne yet
        self._cand = None
        self._since = 0.0

    def _raw(self, s):
        gs = s.get("gs_kt", 0)
        if s.get("on_ground"):
            if self.flown:
                if gs >= 40:
                    return "landing"
                return "taxi_in" if s.get("eng") else "shutdown"
            if not s.get("eng"):
                return "cold"
            if gs >= 40:
                return "takeoff"
            if gs >= 3:
                return "taxi"
            # Stopped with strobes, landing lights and takeoff flaps: holding short or lined up.
            if s.get("light_strobe") and s.get("light_landing") and s.get("flaps_idx", 0) >= 1 \
                    and not s.get("parking_brake"):
                return "lineup"
            return "parked"
        agl, vs, prev = s.get("agl_ft", 0), s.get("vs_fpm", 0), self.phase
        if prev in ("takeoff", "landing") and agl < 1500 and vs > -300:
            return "takeoff"             # (from "landing": touch and go)
        configured = s.get("gear") or s.get("flaps_idx", 0) > 0
        if prev == "approach" and configured and agl < 3500 and vs > 700:
            return "go_around"
        if prev == "go_around" and agl < 3000 and vs > -200:
            return "go_around"
        if agl < 3500 and (s.get("gear") or s.get("flaps_idx", 0) > 0) and vs < 300 \
                and prev not in ("takeoff", "climb"):
            return "approach"
        # Hysteresis: once climbing or descending a gentle rate keeps the phase (level-offs, shallow descents).
        if vs > 500 or (prev == "climb" and vs > 200):
            return "climb"
        if vs < -500 or (prev in ("cruise", "descent") and vs < -300 and agl > 3000):
            return "descent"
        if prev in ("descent", "approach"):
            return prev                  # levelling off on the way: still the same phase
        return "cruise" if agl > 2000 else (prev or "climb")

    def update(self, s, now):
        """Returns the current phase and whether it just changed."""
        if not s.get("on_ground") and s.get("agl_ft", 0) > 20:
            self.flown = True
        if self.phase == "shutdown" and s.get("eng"):
            self.flown = False           # engines started again: another flight
        raw = self._raw(s)
        if self.phase is None:
            self.phase = raw
            return raw, True
        if raw == self.phase:
            self._cand = None
            return raw, False
        if raw != self._cand:
            self._cand, self._since = raw, now
        if now - self._since >= HOLD.get(raw, HOLD_DEFAULT):
            self.phase, self._cand = raw, None
            return raw, True
        return self.phase, False
