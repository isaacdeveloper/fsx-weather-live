"""Screenshot of the simulator (or the screen) as a PNG, with plain GDI through ctypes: no extra packages.

The picture is only taken when the pilot asks for it (camera button) or when Claude says it needs to
see the cockpit, and it is only sent to Claude. It is never saved: it lives in a temporary folder
that is deleted right after the answer.
"""
import ctypes
import struct
import sys
import zlib
from ctypes import wintypes

MAX_WIDTH = 1600
SRCCOPY, CAPTUREBLT, HALFTONE = 0x00CC0020, 0x40000000, 4
FSX_TITLES = ("Flight Simulator X", "Microsoft Flight Simulator")


class ScreenError(Exception):
    pass


def png(width, height, rgb):
    """Bytes of a PNG from raw RGB rows."""
    stride = width * 3
    raw = b"".join(b"\0" + rgb[y * stride:(y + 1) * stride] for y in range(height))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def bgra_to_rgb(bgra):
    out = bytearray(len(bgra) // 4 * 3)
    out[0::3], out[1::3], out[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    return bytes(out)


def fit(width, height, max_width=MAX_WIDTH):
    if width <= max_width:
        return width, height
    return max_width, max(1, round(height * max_width / width))


def _fsx_rect(user32):
    """Rectangle (x, y, w, h) of the FSX window, or None."""
    found = []

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if any(buf.value.startswith(t) or buf.value.endswith(t) for t in FSX_TITLES):
                    r = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(r))
                    if r.right - r.left > 200 and r.bottom - r.top > 150:
                        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
    user32.EnumWindows(proc, 0)
    return found[0] if found else None


def capture(mode="fsx"):
    """PNG bytes. mode: "fsx" (the FSX window, or the main screen if it is not found),
    "primary" (the main screen) or "all" (every monitor)."""
    if sys.platform != "win32":
        raise ScreenError("Windows only")
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    for fn, res in ((gdi32.CreateCompatibleDC, wintypes.HDC), (gdi32.CreateCompatibleBitmap, wintypes.HBITMAP),
                    (gdi32.SelectObject, wintypes.HGDIOBJ), (user32.GetDC, wintypes.HDC)):
        fn.restype = res
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.StretchBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.DWORD]
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]

    metric = user32.GetSystemMetrics
    if mode == "all":
        x, y, w, h = metric(76), metric(77), metric(78), metric(79)
    else:
        rect = _fsx_rect(user32) if mode == "fsx" else None
        x, y, w, h = rect or (0, 0, metric(0), metric(1))
    if w < 50 or h < 50:
        raise ScreenError("no screen")
    tw, th = fit(w, h)

    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, tw, th)
    old = gdi32.SelectObject(mem, bmp)
    try:
        gdi32.SetStretchBltMode(mem, HALFTONE)
        if not gdi32.StretchBlt(mem, 0, 0, tw, th, screen, x, y, w, h, SRCCOPY | CAPTUREBLT):
            raise ScreenError("StretchBlt failed")

        class Header(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                        ("image", wintypes.DWORD), ("xppm", wintypes.LONG), ("yppm", wintypes.LONG),
                        ("used", wintypes.DWORD), ("important", wintypes.DWORD)]
        head = Header(ctypes.sizeof(Header), tw, -th, 1, 32, 0, tw * th * 4, 0, 0, 0, 0)   # negative: top-down
        buf = ctypes.create_string_buffer(tw * th * 4)
        gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        if gdi32.GetDIBits(mem, bmp, 0, th, buf, ctypes.byref(head), 0) == 0:
            raise ScreenError("GetDIBits failed")
        return png(tw, th, bgra_to_rgb(buf.raw))
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
