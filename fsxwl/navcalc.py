"""Navigation numbers the copilot gets already calculated (Claude never does the arithmetic)."""
from .wind import components


def runway_hint(wind_dir, wind_kt):
    """The runway number the wind favours and the wind on it. There is no runway database: it is a hint
    (the real runway in use comes from ATIS or the chart). None when the wind is calm or variable."""
    if wind_dir is None or not wind_kt or wind_kt < 3:
        return None
    num = int(round(wind_dir / 10.0)) % 36 or 36
    _, head, cross = components(num * 10, wind_dir, wind_kt)
    return {"runway_by_wind": "%02d" % num, "headwind_kt": round(head), "crosswind_kt": round(abs(cross)),
            "from": "right" if cross > 0 else "left"}


def descent_profile(alt_ft, dest_elev_ft, to_go_nm, gs_kt):
    """Where the aircraft stands against a 3:1 descent (3 NM per 1,000 ft) to the destination."""
    if None in (alt_ft, dest_elev_ft, to_go_nm) or to_go_nm < 0:
        return {}
    above = alt_ft - dest_elev_ft
    top = max(0.0, above / 1000.0 * 3.0)
    out = {"top_of_descent_nm_from_destination": round(top),
           "nm_to_top_of_descent": round(max(0.0, to_go_nm - top))}
    if to_go_nm <= top + 5:        # before the top of descent the profile says nothing
        out["ft_above_3to1_profile"] = round(alt_ft - (dest_elev_ft + to_go_nm * 1000.0 / 3.0))
    if gs_kt and gs_kt > 60 and to_go_nm > 1:
        out["vs_needed_to_destination_fpm"] = -round(above / (to_go_nm / gs_kt * 60.0) / 100.0) * 100
    return out
