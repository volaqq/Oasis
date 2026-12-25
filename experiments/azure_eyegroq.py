#!/usr/bin/env python3
"""Gothic 3D spherical ASCII eye — azure xerox ink.

Windows draws through a Win32 DIB + BitBlt. Anywhere else, the same frame is
handed to Tk as a PNG (PPM if that build of Tk rejects PNG).

    python azure_eye.py
"""

from __future__ import annotations

import base64
import ctypes
import math
import random
import struct
import sys
import time
import zlib

import numpy as np

try:
    import tkinter as tk
except Exception:
    tk = None

COLS = 168
ROWS = 74
GLYPH_COUNT = COLS * ROWS
LIMBUS = 0.60
TEX = 768
GLOW = 89

INKS = np.array(
    [
        [6, 14, 32],
        [28, 104, 230],
        [198, 242, 255],
    ],
    dtype=np.uint8,
)
ICE = (232, 251, 255)
SRCCOPY = 0x00CC0020
BI_RGB = 0
DIB_RGB_COLORS = 0

PRESETS = {
    "1": (6, 8),
    "2": (8, 10),
    "3": (4, 6),
}


def _win32() -> bool:
    return sys.platform == "win32" and hasattr(ctypes, "windll")


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    span = edge1 - edge0
    t = 0.0 if span == 0.0 else (x - edge0) / span
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return t * t * (3.0 - 2.0 * t)


def _pixel_order() -> list[tuple[int, int]]:
    order: list[tuple[int, int]] = []

    def add(r: int, c: int) -> None:
        order.append((r, c))

    add(5, 2)
    add(2, 2)
    add(4, 2)
    add(3, 2)
    add(1, 2)
    add(6, 2)
    add(3, 1)
    add(3, 3)
    add(3, 0)
    add(3, 4)
    add(2, 1)
    add(2, 3)
    add(4, 1)
    add(4, 3)
    add(1, 1)
    add(1, 3)
    add(5, 1)
    add(5, 3)
    add(0, 2)
    add(2, 0)
    add(2, 4)
    add(4, 0)
    add(4, 4)
    add(1, 0)
    add(1, 4)
    add(5, 0)
    add(5, 4)
    add(0, 1)
    add(0, 3)
    add(6, 1)
    add(6, 3)
    add(0, 0)
    add(0, 4)
    add(6, 0)
    add(6, 4)
    return order


PIXEL_ORDER = _pixel_order()
CUTS = [0, 1, 2, 3, 4, 6, 8, 10, 12, 14, 17, 20, 23, 26, 29, 31, 33, 34, 35]


def _patterns_from_cuts() -> list[np.ndarray]:
    patterns: list[np.ndarray] = []
    for count in CUTS:
        mask = np.zeros((7, 5), dtype=np.uint8)
        for r, c in PIXEL_ORDER[:count]:
            mask[r, c] = 1
        patterns.append(mask)
    return patterns


def _bits(rows: list[str]) -> np.ndarray:
    mask = np.zeros((7, 5), dtype=np.uint8)
    for r, line in enumerate(rows):
        for c, ch in enumerate(line):
            if ch == "#":
                mask[r, c] = 1
    return mask


SLASH = _bits(["....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."])
BACKSLASH = _bits(["#....", ".#...", ".#...", "..#..", "...#.", "...#.", "....#"])
BAR = _bits(["..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."])
DASH = _bits([".....", ".....", ".....", "#####", ".....", ".....", "....."])


def _hash2(ix: np.ndarray, iy: np.ndarray) -> np.ndarray:
    n = (ix.astype(np.uint32) * np.uint32(374761393)) ^ (iy.astype(np.uint32) * np.uint32(668265263))
    n = (n ^ (n >> np.uint32(13))) * np.uint32(1274126177)
    n = n ^ (n >> np.uint32(16))
    return (n & np.uint32(0xFFFFFF)).astype(np.float32) * np.float32(1.0 / 16777215.0)


def _value_noise(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    fx = (x - x0).astype(np.float32)
    fy = (y - y0).astype(np.float32)
    sx = fx * fx * (3.0 - 2.0 * fx)
    sy = fy * fy * (3.0 - 2.0 * fy)
    n00 = _hash2(x0, y0)
    n10 = _hash2(x0 + 1, y0)
    n01 = _hash2(x0, y0 + 1)
    n11 = _hash2(x0 + 1, y0 + 1)
    nx0 = n00 + (n10 - n00) * sx
    nx1 = n01 + (n11 - n01) * sx
    return nx0 + (nx1 - nx0) * sy


def _fbm(x: np.ndarray, y: np.ndarray, octaves: int = 4) -> np.ndarray:
    amp = np.float32(0.5)
    freq = np.float32(1.0)
    total = np.zeros(x.shape, dtype=np.float32)
    norm = np.float32(0.0)
    for octave in range(octaves):
        shift = np.float32(octave * 1.7)
        total += amp * _value_noise(x * freq + shift, y * freq + shift * np.float32(1.3))
        norm += amp
        amp *= np.float32(0.5)
        freq *= np.float32(2.03)
    return total / norm


def _ramp_color(lum: np.ndarray) -> np.ndarray:
    stops = (0.0, 0.18, 0.42, 0.68, 1.0)
    cols = (
        (4.0, 8.0, 18.0),
        (8.0, 28.0, 92.0),
        (14.0, 70.0, 190.0),
        (36.0, 160.0, 255.0),
        (230.0, 250.0, 255.0),
    )
    out = np.empty(lum.shape + (3,), dtype=np.float32)
    out[..., 0] = cols[0][0]
    out[..., 1] = cols[0][1]
    out[..., 2] = cols[0][2]
    for index in range(4):
        t = (lum - stops[index]) / (stops[index + 1] - stops[index])
        active = (lum >= stops[index]) & (lum <= stops[index + 1])
        blended = (1.0 - t)[..., None] * np.array(cols[index], dtype=np.float32) + t[..., None] * np.array(cols[index + 1], dtype=np.float32)
        out[active] = blended[active]
    return out


def _build_textures() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    size = TEX
    ys, xs = np.mgrid[0:size, 0:size]
    u = ((xs.astype(np.float32) + 0.5) / np.float32(size)) - np.float32(0.5)
    v = ((ys.astype(np.float32) + 0.5) / np.float32(size)) - np.float32(0.5)
    rad = np.sqrt(u * u + v * v) * np.float32(2.0)
    ang = np.arctan2(v, u)
    wx = _fbm(u * 3.0 + 2.0, v * 3.0 + 2.0, 4)
    wy = _fbm(u * 3.0 + 9.0, v * 3.0 + 1.0, 4)
    ang2 = ang + (wx - 0.5) * np.float32(0.85)
    rad2 = rad + (wy - 0.5) * np.float32(0.08)
    fib = np.abs(np.sin(ang2 * np.float32(34.0) + _fbm(u * 8.0, v * 8.0, 3) * np.float32(6.0)))
    base = np.float32(0.32) + np.float32(0.42) * _fbm(u * 5.0 + wx, v * 5.0 + wy, 4)
    lum = base * (np.float32(0.62) + np.float32(0.38) * fib)
    rings = (np.cos(rad2 * np.float32(70.0)) > np.float32(0.78)).astype(np.float32)
    lum = lum * (1.0 - np.float32(0.42) * rings * (rad2 > np.float32(0.2)))
    crypt_n = _fbm(u * 12.0 + 3.0, v * 12.0 + 8.0, 4)
    crypt = np.clip((crypt_n - np.float32(0.62)) / np.float32(0.2), 0.0, 1.0)
    band = np.clip((rad - np.float32(0.18)) / np.float32(0.1), 0.0, 1.0)
    band = band * np.clip((np.float32(0.78) - rad) / np.float32(0.16), 0.0, 1.0)
    lum = lum * (1.0 - np.float32(0.72) * crypt * band)
    collar = np.exp(-((rad - np.float32(0.46)) ** 2) / np.float32(0.0022))
    collar = collar * (np.float32(0.45) + _fbm(np.cos(ang) * 2.0, np.sin(ang) * 2.0, 3))
    lum = np.clip(lum + collar * np.float32(0.22), 0.0, 1.0)
    limb = np.clip((rad - np.float32(0.7)) / np.float32(0.24), 0.0, 1.0)
    lum = lum * (1.0 - np.float32(0.88) * limb)
    lum = lum * (np.clip(rad / np.float32(0.12), 0.0, 1.0) * np.float32(0.65) + np.float32(0.35))
    lum = np.clip(lum, 0.0, 1.0)
    iris = np.clip(_ramp_color(lum), 0.0, 255.0).astype(np.uint8)

    mott = _fbm(u * 7.0 + 4.0, v * 7.0 + 2.0, 3)
    sl = np.float32(0.74) + np.float32(0.18) * (mott - np.float32(0.5))
    edge = np.clip((rad - np.float32(0.55)) / np.float32(0.7), 0.0, 1.0)
    sl = sl * (1.0 - np.float32(0.55) * edge)
    sclera = np.empty((size, size, 3), dtype=np.float32)
    sclera[..., 0] = 170.0 + sl * 70.0
    sclera[..., 1] = 210.0 + sl * 40.0
    sclera[..., 2] = 230.0 + sl * 25.0

    vessel = np.zeros((size, size), dtype=np.float32)
    vessel_ang = np.zeros((size, size), dtype=np.float32)
    _draw_vessels(sclera, vessel, vessel_ang)
    sclera_u8 = np.clip(sclera, 0.0, 255.0).astype(np.uint8)
    return iris, sclera_u8, vessel, vessel_ang


def _stamp(vessel: np.ndarray, ang_map: np.ndarray, sclera: np.ndarray, x: float, y: float, rad: float, ang: float, strength: float) -> None:
    size = vessel.shape[0]
    radius = int(math.ceil(rad))
    x0 = max(0, int(x) - radius)
    y0 = max(0, int(y) - radius)
    x1 = min(size, int(x) + radius + 1)
    y1 = min(size, int(y) + radius + 1)
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    dist = (xx - x) ** 2 + (yy - y) ** 2
    hit = dist <= rad * rad
    if not np.any(hit):
        return
    sub_v = vessel[y0:y1, x0:x1]
    sub_a = ang_map[y0:y1, x0:x1]
    weight = strength * (1.0 - dist / (rad * rad + 1e-6))
    update = hit & (weight > sub_v)
    sub_v[update] = weight[update]
    sub_a[update] = ang
    ink = weight * 150.0
    block = sclera[y0:y1, x0:x1]
    block[..., 0] = np.maximum(8.0, block[..., 0] - ink * 0.35)
    block[..., 1] = np.maximum(16.0, block[..., 1] - ink * 0.55)
    block[..., 2] = np.maximum(40.0, block[..., 2] - ink * 0.15)


def _draw_vessels(sclera: np.ndarray, vessel: np.ndarray, vessel_ang: np.ndarray) -> None:
    size = vessel.shape[0]
    heads: list[list[float]] = []
    for index in range(42):
        ang0 = random.Random(1000 + index).random() * math.tau
        rng = random.Random(2000 + index)
        rad = (0.30 + rng.random() * 0.07) * size
        heads.append(
            [
                size * 0.5 + math.cos(ang0) * rad,
                size * 0.5 + math.sin(ang0) * rad,
                ang0 + (rng.random() - 0.5) * 1.2,
                7.0 + rng.random() * 8.0,
                90.0 + rng.random() * 140.0,
                2.0,
            ]
        )
    for index in range(70):
        rng = random.Random(3000 + index)
        ang0 = rng.random() * math.tau
        rad = (0.32 + rng.random() * 0.14) * size
        heads.append(
            [
                size * 0.5 + math.cos(ang0) * rad,
                size * 0.5 + math.sin(ang0) * rad,
                ang0 + math.pi / 2.0 + (rng.random() - 0.5),
                3.2 + rng.random() * 3.0,
                36.0 + rng.random() * 70.0,
                0.0,
            ]
        )
    while heads:
        x, y, ang, width, life, branches = heads.pop()
        step = 0
        while step < life:
            jitter = math.sin(x * 0.17 + y * 0.13) * 0.5 + 0.5
            ang += (jitter - 0.5) * 0.55
            x += math.cos(ang) * 2.6
            y += math.sin(ang) * 2.6
            if x < 2 or y < 2 or x >= size - 2 or y >= size - 2:
                break
            radial = math.hypot(x - size * 0.5, y - size * 0.5) / size
            if radial > 0.49 or radial < 0.22:
                break
            fade = 1.0 - step / life
            _stamp(vessel, vessel_ang, sclera, x, y, width * fade * 0.65 + 2.2, ang, fade)
            if branches > 0.0 and step > 22 and jitter > 0.82:
                branches -= 1.0
                heads.append([x, y, ang + (0.7 if jitter > 0.91 else -0.7), width * 0.62, life * 0.45, 0.0])
            step += 1


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png_rgb(rgb: np.ndarray) -> bytes:
    height, width, _channels = rgb.shape
    raw = np.empty((height, width * 3 + 1), dtype=np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = np.ascontiguousarray(rgb).reshape(height, width * 3)
    compressed = zlib.compress(raw.tobytes(), 6)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")


def encode_ppm_rgb(rgb: np.ndarray) -> bytes:
    height, width, _channels = rgb.shape
    header = f"P6 {width} {height} 255\n".encode("ascii")
    return header + np.ascontiguousarray(rgb).tobytes()


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


def _prime_windows() -> None:
    if not _win32():
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            return
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        return


def _end_windows_timer() -> None:
    if not _win32():
        return
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        return


class GdiPresenter:
    def __init__(self, canvas: tk.Canvas, width: int, height: int) -> None:
        if not _win32():
            raise OSError("Win32 GDI is unavailable")
        self.canvas = canvas
        self.width = 0
        self.height = 0
        self.hwnd = None
        self.hdc = None
        self.mem = None
        self.bitmap = None
        self.old = None
        self.buffer = None
        self._bind()
        self.resize(width, height)

    def _bind(self) -> None:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.GetDC.argtypes = [ctypes.c_void_p]
        user32.GetDC.restype = ctypes.c_void_p
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.ReleaseDC.restype = ctypes.c_int
        gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi32.CreateDIBSection.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        gdi32.CreateDIBSection.restype = ctypes.c_void_p
        gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi32.SelectObject.restype = ctypes.c_void_p
        gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        gdi32.DeleteObject.restype = ctypes.c_int
        gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
        gdi32.DeleteDC.restype = ctypes.c_int
        gdi32.BitBlt.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint32,
        ]
        gdi32.BitBlt.restype = ctypes.c_int
        self.user32 = user32
        self.gdi32 = gdi32

    def resize(self, width: int, height: int) -> None:
        self.close_surface()
        self.width = int(width)
        self.height = int(height)
        self.canvas.config(width=self.width, height=self.height)
        self.canvas.update_idletasks()
        self.hwnd = int(self.canvas.winfo_id())
        self.hdc = self.user32.GetDC(self.hwnd)
        if not self.hdc:
            raise OSError("GetDC failed")
        self.mem = self.gdi32.CreateCompatibleDC(self.hdc)
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = self.width
        header.biHeight = -self.height
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = BI_RGB
        header.biSizeImage = self.width * self.height * 4
        bits = ctypes.c_void_p()
        self.bitmap = self.gdi32.CreateDIBSection(self.mem, ctypes.byref(header), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not self.bitmap or not bits.value:
            raise OSError("CreateDIBSection failed")
        self.old = self.gdi32.SelectObject(self.mem, self.bitmap)
        pointer = ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint8))
        self.buffer = np.ctypeslib.as_array(pointer, shape=(self.height, self.width, 4))
        self.buffer[..., 3] = 255

    def present(self, rgb: np.ndarray) -> None:
        if self.buffer is None or self.hdc is None or self.mem is None:
            return
        frame = self.buffer
        frame[..., 0] = rgb[..., 2]
        frame[..., 1] = rgb[..., 1]
        frame[..., 2] = rgb[..., 0]
        self.gdi32.BitBlt(self.hdc, 0, 0, self.width, self.height, self.mem, 0, 0, SRCCOPY)

    def close_surface(self) -> None:
        if self.mem and self.old:
            self.gdi32.SelectObject(self.mem, self.old)
        if self.bitmap:
            self.gdi32.DeleteObject(self.bitmap)
        if self.mem:
            self.gdi32.DeleteDC(self.mem)
        if self.hwnd and self.hdc:
            self.user32.ReleaseDC(self.hwnd, self.hdc)
        self.hwnd = None
        self.hdc = None
        self.mem = None
        self.bitmap = None
        self.old = None
        self.buffer = None

    def destroy(self) -> None:
        self.close_surface()


class PngPresenter:
    def __init__(self, canvas: tk.Canvas, width: int, height: int) -> None:
        if tk is None:
            raise OSError("tkinter is unavailable")
        self.canvas = canvas
        self.photo = None
        self.item = None
        self.resize(width, height)

    def resize(self, width: int, height: int) -> None:
        self.canvas.config(width=int(width), height=int(height))
        self.photo = tk.PhotoImage(width=int(width), height=int(height))
        if self.item is None:
            self.item = self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        else:
            self.canvas.itemconfig(self.item, image=self.photo)

    def present(self, rgb: np.ndarray) -> None:
        if self.photo is None:
            return
        try:
            blob = base64.b64encode(encode_png_rgb(rgb)).decode("ascii")
            self.photo.configure(data=blob)
        except tk.TclError:
            blob = base64.b64encode(encode_ppm_rgb(rgb)).decode("ascii")
            self.photo.configure(data=blob)

    def destroy(self) -> None:
        self.photo = None


class AzureEyeEngine:
    def __init__(self) -> None:
        self.cols = COLS
        self.rows = ROWS
        self.cell_w = 6
        self.cell_h = 8
        self.t = 0.0
        self.yaw = 0.0
        self.pitch = 0.0
        self.pupil_scale = 0.90
        self.lid_open = 0.88
        self.threat = 0.0
        self.glitch = 0.0
        self.frame = 0
        self.cursor_inside = False
        self.mouse_x = 0
        self.mouse_y = 0
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.cursor_dist = 1.0
        self.sacc_yaw = 0.0
        self.sacc_pitch = 0.0
        self.next_saccade = 1.1
        self.blinking = False
        self.blink_t = 0.0
        self.blink_dur = 0.46
        self.next_blink = random.uniform(3.0, 6.0)
        self.glitch_hold = False
        self.burst = 0.0
        self.next_glitch = 2.2
        self.force_overdrive = False
        self.fps = 60.0
        self.iris, self.sclera, self.vessel, self.vessel_ang = _build_textures()
        self._build_preset(6, 8)

    def _build_preset(self, cell_w: int, cell_h: int) -> None:
        self.cell_w = cell_w
        self.cell_h = cell_h
        self.pix_w = self.cols * cell_w
        self.pix_h = self.rows * cell_h
        self._build_geometry()
        self._build_atlas()
        self._build_background()
        self.glyphs = np.zeros((self.rows, self.cols), dtype=np.uint8)
        self.colors = np.zeros((self.rows, self.cols, 3), dtype=np.uint8)
        self.rgb = np.zeros((self.pix_h, self.pix_w, 3), dtype=np.uint8)

    def set_cell(self, cell_w: int, cell_h: int) -> None:
        self._build_preset(cell_w, cell_h)

    def _build_geometry(self) -> None:
        xs = (np.arange(self.cols, dtype=np.float32) + np.float32(0.5)) * np.float32(self.cell_w)
        ys = (np.arange(self.rows, dtype=np.float32) + np.float32(0.5)) * np.float32(self.cell_h)
        cx = np.float32(self.pix_w * 0.5)
        cy = np.float32(self.pix_h * 0.46)
        radius = np.float32(self.pix_h * 0.46)
        sx = (xs[None, :] - cx) / radius
        sy = (ys[:, None] - cy) / radius
        self.sx = np.broadcast_to(sx, (self.rows, self.cols)).copy()
        self.sy = np.broadcast_to(sy, (self.rows, self.cols)).copy()
        self.y_up = (-self.sy).astype(np.float32)
        self.u = ((np.arange(self.cols, dtype=np.float32) + np.float32(0.5)) / np.float32(self.cols)).copy()
        self.v_metric = self.y_up.copy()
        self.arch = (self.sx * self.sx).astype(np.float32)
        r2 = self.sx * self.sx + self.y_up * self.y_up
        self.disk = (r2 <= 1.0).astype(np.uint8)
        self.nz = np.sqrt(np.maximum(np.float32(0.0), np.float32(1.0) - r2)).astype(np.float32)
        nd = self.sx * np.float32(-0.40) + self.y_up * np.float32(0.58) + self.nz * np.float32(0.71)
        self.lambert = (np.float32(0.18) + np.float32(0.82) * np.clip(nd, 0.0, 1.0)).astype(np.float32)
        hx = self.sx - np.float32(-0.26)
        hy = self.y_up - np.float32(0.32)
        self.spec = np.exp(-(hx * hx) / np.float32(0.0024) - (hy * hy) / np.float32(0.0052)).astype(np.float32)
        hx2 = self.sx - np.float32(0.18)
        hy2 = self.y_up - np.float32(0.04)
        self.spec2 = (np.exp(-(hx2 * hx2) / np.float32(0.0011) - (hy2 * hy2) / np.float32(0.0016)) * np.float32(0.75)).astype(np.float32)
        bayer4 = np.array(
            [
                [0, 8, 2, 10],
                [12, 4, 14, 6],
                [3, 11, 1, 9],
                [15, 7, 13, 5],
            ],
            dtype=np.float32,
        ) / np.float32(16.0)
        rr = np.arange(self.rows)[:, None]
        cc = np.arange(self.cols)[None, :]
        self.bayer = bayer4[rr % 4, cc % 4].astype(np.float32)
        rng = np.random.default_rng(11)
        self.grain = [rng.integers(-4, 5, size=(self.rows, self.cols), dtype=np.int16) for _ in range(4)]
        star_rng = np.random.default_rng(19)
        pick = star_rng.random((self.rows, self.cols))
        self.star_cell = ((pick > 0.988) & (self.disk == 0)).astype(np.uint8)
        self.star_phase = star_rng.random((self.rows, self.cols)).astype(np.float32) * np.float32(math.tau)
        self.star_freq = (np.float32(1.2) + star_rng.random((self.rows, self.cols)).astype(np.float32) * np.float32(2.4))

    def _raster(self, pattern: np.ndarray, solid: bool) -> np.ndarray:
        mask = np.zeros((self.cell_h, self.cell_w), dtype=np.uint8)
        if solid:
            mask[:, :] = 255
            return mask
        dst_w = self.cell_w if self.cell_w < 6 else self.cell_w - 1
        dst_h = self.cell_h if self.cell_h < 8 else self.cell_h - 1
        for y in range(dst_h):
            sy = min(6, int(y * 7 / dst_h))
            for x in range(dst_w):
                sx = min(4, int(x * 5 / dst_w))
                if pattern[sy, sx]:
                    mask[y, x] = 255
        return mask

    def _store_glyph(self, index: int, mask: np.ndarray) -> None:
        self.ink_atlas[index] = mask
        padded = np.pad(mask, 1, mode="constant")
        height, width = mask.shape
        acc = np.zeros_like(mask)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                acc = np.maximum(acc, padded[1 + dy : 1 + dy + height, 1 + dx : 1 + dx + width])
        glow = np.zeros_like(mask)
        glow[acc > 0] = np.uint8(GLOW)
        self.glow_atlas[index] = glow

    def _build_atlas(self) -> None:
        patterns = _patterns_from_cuts() + [SLASH, BACKSLASH, BAR, DASH]
        self.ramp_count = len(CUTS)
        self.slash_id = self.ramp_count
        self.back_id = self.ramp_count + 1
        self.bar_id = self.ramp_count + 2
        self.dash_id = self.ramp_count + 3
        self.solid_id = self.ramp_count + 4
        self.dot_id = 1
        count = self.solid_id + 1
        self.ink_atlas = np.zeros((count, self.cell_h, self.cell_w), dtype=np.uint8)
        self.glow_atlas = np.zeros((count, self.cell_h, self.cell_w), dtype=np.uint8)
        covers: list[int] = []
        for index, pattern in enumerate(patterns):
            mask = self._raster(pattern, False)
            covers.append(int(mask.sum() // 255))
            self._store_glyph(index, mask)
        self._store_glyph(self.solid_id, self._raster(patterns[0], True))
        peak = max(covers[: self.ramp_count] or [1])
        norm = [value / float(peak) for value in covers[: self.ramp_count]]
        thresholds = [(norm[i] + norm[i + 1]) * 0.5 for i in range(len(norm) - 1)]
        self.thresholds = np.array(thresholds, dtype=np.float32)

    def _build_background(self) -> None:
        height, width = self.pix_h, self.pix_w
        yy, xx = np.mgrid[0:height, 0:width]
        cx = width * 0.5
        cy = height * 0.46
        radius = height * 0.46
        dx = (xx - cx) / radius
        dy = (yy - cy) / radius
        fog = np.exp(-(dx * dx + dy * dy) / 3.2).astype(np.float32)
        bg = np.zeros((height, width, 3), dtype=np.uint8)
        bg[..., 0] = np.clip(fog * 8.0, 0, 255).astype(np.uint8)
        bg[..., 1] = np.clip(fog * 12.0, 0, 255).astype(np.uint8)
        bg[..., 2] = np.clip(fog * 22.0, 0, 255).astype(np.uint8)
        n = (xx.astype(np.uint32) * np.uint32(374761393)) ^ (yy.astype(np.uint32) * np.uint32(668265263))
        speck = (n & np.uint32(1023)) > np.uint32(1012)
        bg[speck, 1] = np.clip(bg[speck, 1].astype(np.int16) + 10, 0, 255).astype(np.uint8)
        bg[speck, 2] = np.clip(bg[speck, 2].astype(np.int16) + 28, 0, 255).astype(np.uint8)
        self._scratch(bg, 18, 0.15, (14, 22, 48))
        self._scratch(bg, 7, 1.2, (10, 18, 40))
        self._scratch(bg, 11, -0.45, (12, 26, 58))
        ang = np.linspace(0.0, math.tau, 720, endpoint=False)
        keep = ((n[0, : ang.shape[0]] if False else (np.arange(ang.shape[0]) * 17) % 5) != 0)
        ring = radius * 1.12
        rx = (cx + np.cos(ang) * ring).astype(np.int32)
        ry = (cy + np.sin(ang) * ring).astype(np.int32)
        valid = keep & (rx >= 0) & (ry >= 0) & (rx < width) & (ry < height)
        bg[ry[valid], rx[valid]] = (8, 20, 48)
        self.bg_base = bg
        rng = np.random.default_rng(5)
        self.star_px = rng.integers(0, width, size=180, dtype=np.int32)
        self.star_py = rng.integers(0, height, size=180, dtype=np.int32)
        self.star_pf = rng.uniform(1.2, 3.6, size=180).astype(np.float32)
        self.star_pp = rng.uniform(0.0, math.tau, size=180).astype(np.float32)
        self.frame_bg = bg.copy()

    def _scratch(self, bg: np.ndarray, seed: int, slope: float, color: tuple[int, int, int]) -> None:
        height, width, _channels = bg.shape
        rng = random.Random(seed)
        x = int(rng.random() * width)
        y = int(rng.random() * height * 0.3)
        length = int(height * (0.45 + rng.random() * 0.5))
        step_x = 1 if slope > 0 else -1
        for _ in range(length):
            x += step_x
            y += 1
            if rng.randrange(7) == 0:
                x += step_x * 2
            if x < 1 or y < 1 or x >= width - 1 or y >= height - 1:
                break
            bg[y, x] = color

    def request_blink(self) -> None:
        self.blinking = True
        self.blink_t = 0.0

    def toggle_glitch(self) -> None:
        self.glitch_hold = not self.glitch_hold

    def toggle_overdrive(self) -> None:
        self.force_overdrive = not self.force_overdrive

    def reset_gaze(self) -> None:
        self.glitch_hold = False
        self.force_overdrive = False
        self.burst = 0.0
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.yaw = 0.0
        self.pitch = 0.0

    def _blink_amount(self) -> float:
        if not self.blinking:
            return 0.0
        phase = self.blink_t / self.blink_dur
        if phase < 0.28:
            return _smoothstep(0.0, 0.28, phase)
        if phase < 0.42:
            return 1.0
        return 1.0 - _smoothstep(0.42, 1.0, phase)

    def step(self, dt: float) -> None:
        if dt > 0.05:
            dt = 0.05
        self.t += dt
        follow = 1.0 - math.exp(-dt * 8.0)
        target_yaw = self.target_yaw
        target_pitch = self.target_pitch
        if not self.cursor_inside:
            if self.t >= self.next_saccade:
                self.sacc_yaw = random.uniform(-0.42, 0.42)
                self.sacc_pitch = random.uniform(-0.28, 0.28)
                self.next_saccade = self.t + random.uniform(0.9, 2.2)
            target_yaw = self.sacc_yaw
            target_pitch = self.sacc_pitch
        self.yaw += (target_yaw - self.yaw) * follow
        self.pitch += (target_pitch - self.pitch) * follow
        speed = math.hypot(target_yaw - self.yaw, target_pitch - self.pitch)
        threat_target = min(1.0, speed * 1.4 + (0.4 if self.pupil_scale > 1.05 else 0.0))
        self.threat += (threat_target - self.threat) * (1.0 - math.exp(-dt * 2.0))
        if self.cursor_inside:
            target_pupil = 1.42 + (0.62 - 1.42) * self.cursor_dist
        else:
            target_pupil = 0.84
        if self.force_overdrive:
            target_pupil = 1.40
        self.pupil_scale += (target_pupil - self.pupil_scale) * (1.0 - math.exp(-dt * 6.0))
        if self.blinking:
            self.blink_t += dt
            if self.blink_t >= self.blink_dur:
                self.blinking = False
                self.next_blink = self.t + random.uniform(3.0, 6.0)
        elif self.t >= self.next_blink:
            self.blinking = True
            self.blink_t = 0.0
        manual_blink = self._blink_amount()
        base_open = 1.0 - 0.25 * self.threat
        self.lid_open = float(np.clip(base_open * (1.0 - manual_blink), 0.02, 0.88))
        if self.pupil_scale > 1.05 and self.t >= self.next_glitch:
            self.burst = 1.0
            self.next_glitch = self.t + random.uniform(1.4, 2.8)
        if self.force_overdrive:
            self.burst = max(self.burst, 0.45)
        self.burst = max(0.0, self.burst - dt * 3.2)
        self.glitch = 1.0 if self.glitch_hold else self.burst
        self.frame += 1

    def _glitch_index(self) -> np.ndarray:
        y = np.arange(self.rows, dtype=np.float32)
        wave = np.sin(y * 0.85 + np.float32(self.t * 36.0)) * np.float32(self.glitch * 5.0)
        tear = np.sin(y * 0.17 + np.float32(self.t * 13.0))
        extra = (tear > np.float32(0.65)).astype(np.float32) * np.float32(self.glitch * 12.0)
        offset = (wave + extra).astype(np.int32)
        cols = np.arange(self.cols, dtype=np.int32)
        return (cols[None, :] - offset[:, None]) % self.cols

    def _view(self):
        if self.glitch > 0.0:
            idx = self._glitch_index()
            sx = np.take_along_axis(self.sx, idx, axis=1)
            y_up = np.take_along_axis(self.v_metric, idx, axis=1)
            arch = np.take_along_axis(self.arch, idx, axis=1)
            nz = np.take_along_axis(self.nz, idx, axis=1)
            disk = np.take_along_axis(self.disk, idx, axis=1)
            lambert = np.take_along_axis(self.lambert, idx, axis=1)
            spec = np.take_along_axis(self.spec, idx, axis=1)
            spec2 = np.take_along_axis(self.spec2, idx, axis=1)
        else:
            sx = self.sx
            y_up = self.v_metric
            arch = self.arch
            nz = self.nz
            disk = self.disk
            lambert = self.lambert
            spec = self.spec
            spec2 = self.spec2
        return sx, y_up, arch, nz, disk, lambert, spec, spec2

    def _sample(self, tex: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        size = tex.shape[0]
        x = np.clip((u * (size - 1)).astype(np.int32), 0, size - 1)
        y = np.clip((v * (size - 1)).astype(np.int32), 0, size - 1)
        return tex[y, x]

    def _dir_ids(self, dx: np.ndarray, dy: np.ndarray) -> np.ndarray:
        ax = np.abs(dx)
        ay = np.abs(dy)
        horiz = ax > ay * 1.65
        vert = ay > ax * 1.65
        back = (dx * dy) >= 0.0
        ids = np.full(dx.shape, self.slash_id, dtype=np.uint8)
        ids[back] = np.uint8(self.back_id)
        ids[horiz] = np.uint8(self.dash_id)
        ids[vert] = np.uint8(self.bar_id)
        return ids

    def shade(self) -> None:
        sx, y_up, arch, nz, disk, lambert, spec, spec2 = self._view()
        flick = np.float32(0.90 + 0.10 * math.sin(self.t * 2.6))
        spec = spec * flick
        spec2 = spec2 * flick
        ps = max(0.48, float(self.pupil_scale))
        pupil_r = np.float32(0.36 * ps)
        warp_cone = 0.28
        cp = math.cos(self.pitch)
        sp = math.sin(self.pitch)
        cyaw = math.cos(self.yaw)
        syaw = math.sin(self.yaw)
        y1 = y_up * np.float32(cp) - nz * np.float32(sp)
        z1 = y_up * np.float32(sp) + nz * np.float32(cp)
        x2 = sx * np.float32(cyaw) + z1 * np.float32(syaw)
        y2 = y1
        rad = np.sqrt(x2 * x2 + y2 * y2)
        ang = np.arctan2(y2, x2)
        rad_warped = rad * (1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52)
        u_samp = np.float32(0.50) + np.cos(ang) * rad_warped
        v_samp = np.float32(0.50) + np.sin(ang) * rad_warped
        iris_rgb = self._sample(self.iris, u_samp, v_samp).astype(np.float32)
        ref_iris = (np.float32(0.30) * iris_rgb[..., 0] + np.float32(0.59) * iris_rgb[..., 1] + np.float32(0.11) * iris_rgb[..., 2]) / np.float32(255.0)
        u_s = np.float32(0.50) + x2 * np.float32(0.48)
        v_s = np.float32(0.50) + y2 * np.float32(0.48)
        sclera_rgb = self._sample(self.sclera, u_s, v_s).astype(np.float32)
        ref_sclera = (np.float32(0.30) * sclera_rgb[..., 0] + np.float32(0.59) * sclera_rgb[..., 1] + np.float32(0.11) * sclera_rgb[..., 2]) / np.float32(255.0)
        vessel = self._sample(self.vessel, u_s, v_s)
        vessel_ang = self._sample(self.vessel_ang, u_s, v_s)

        upper = (np.float32(-0.20) + np.float32(self.lid_open * 0.70)) - arch * np.float32(0.46)
        lower = (np.float32(-0.22) - np.float32(self.lid_open * 0.62)) + arch * np.float32(0.16)
        gap = upper - y_up
        lash_len = (np.float32(0.055) + np.float32(0.07) * (np.float32(0.5) + np.float32(0.5) * np.sin(sx * np.float32(23.0)))) * (1.0 - np.minimum(np.float32(1.0), arch) * np.float32(0.45))
        is_lash = (np.sin(sx * np.float32(110.0)) > np.float32(-0.05)) & (gap > 0.0) & (gap < lash_len) & (np.abs(sx) < np.float32(1.03))
        inside = disk.astype(bool)
        brow = (np.abs(sx) < np.float32(1.06)) & (y_up > upper) & (y_up < upper + np.float32(0.18))
        covered_upper = (y_up > upper) & (inside | brow)
        covered_lower = inside & (y_up < lower)
        lash_m = is_lash & ~covered_upper
        in_pupil = inside & (rad < pupil_r) & ~covered_upper & ~covered_lower & ~lash_m
        in_iris = inside & (rad >= pupil_r) & (rad < LIMBUS) & ~covered_upper & ~covered_lower & ~lash_m
        in_sclera = inside & (rad >= LIMBUS) & ~covered_upper & ~covered_lower & ~lash_m

        fib = np.abs(np.sin(ang * np.float32(22.0) + ref_iris * np.float32(6.0)))
        iris_l = (np.float32(0.38) + np.float32(0.55) * ref_iris) * (np.float32(0.48) + np.float32(0.62) * fib)
        ann = (rad - pupil_r) / np.maximum(np.float32(0.04), np.float32(LIMBUS) - pupil_r)
        fur = np.cos(ann * np.float32(math.pi) * np.float32(6.0))
        iris_l = iris_l * (1.0 - np.float32(0.28) * np.maximum(fur, np.float32(0.0)))
        jag = np.float32(0.014) * np.sin(ang * np.float32(9.0)) + np.float32(0.008) * np.sin(ang * np.float32(17.0) + np.float32(1.7))
        collar_r = np.minimum(pupil_r + np.float32(0.055) + jag, np.float32(LIMBUS - 0.04))
        collar = np.exp(-((rad - collar_r) ** 2) / np.float32(0.0014))
        iris_l = np.minimum(np.float32(1.0), iris_l + collar * np.float32(0.45))
        limb_d = np.abs(rad - np.float32(LIMBUS))
        iris_band = limb_d < np.float32(0.022)
        iris_l = np.where(iris_band, iris_l * (np.float32(0.2) + np.float32(0.8) * (limb_d / np.float32(0.022))), iris_l)
        shadow = np.clip(1.0 - gap / np.float32(0.2), 0.0, 1.0)
        shadow = shadow * shadow
        below = gap > 0.0
        iris_l = iris_l * (1.0 - np.float32(0.55) * shadow * below)
        iris_l = iris_l * (np.float32(0.55) + np.float32(0.45) * lambert)

        sclera_l = np.float32(0.82) + np.float32(0.16) * ref_sclera
        sclera_l = sclera_l * (np.float32(0.62) + np.float32(0.38) * lambert)
        sclera_l = sclera_l * (np.float32(0.72) + np.float32(0.28) * nz)
        shadow_s = np.clip(1.0 - gap / np.float32(0.22), 0.0, 1.0)
        sclera_l = sclera_l * (1.0 - np.float32(0.45) * shadow_s * shadow_s * below)
        vein = vessel > np.float32(0.28)
        sclera_l = sclera_l * (1.0 - np.float32(0.78) * np.minimum(vessel, np.float32(1.0)) * vein)
        sclera_band = limb_d < np.float32(0.02)
        sclera_l = np.where(sclera_band, sclera_l * (np.float32(0.25) + np.float32(0.75) * (limb_d / np.float32(0.02))), sclera_l)

        luma = np.zeros((self.rows, self.cols), dtype=np.float32)
        luma[in_iris] = iris_l[in_iris]
        luma[in_sclera] = sclera_l[in_sclera]
        wet = inside & (np.abs(y_up - lower) < np.float32(0.028)) & (y_up <= upper) & ~lash_m & ~covered_upper & ~covered_lower
        luma[wet] = np.maximum(luma[wet], np.float32(0.94))
        eye_open = inside & ~covered_upper & ~covered_lower & ~lash_m
        luma[eye_open] = np.maximum(luma[eye_open], spec[eye_open])
        luma[eye_open] = np.maximum(luma[eye_open], spec2[eye_open] * np.float32(0.90))
        np.clip(luma, 0.0, 1.0, out=luma)

        lid = (covered_upper | covered_lower) & ~lash_m
        crease = covered_upper & (np.abs(y_up - (upper + np.float32(0.085))) < np.float32(0.016))
        lid_l = np.where(covered_lower, np.float32(0.2), np.float32(0.16))
        lid_l = lid_l + np.float32(0.05) * (np.float32(0.5) + np.float32(0.5) * np.sin(sx * np.float32(18.0) + y_up * np.float32(9.0)))
        lid_l = np.where(crease, np.float32(0.46), lid_l)
        lid_l = lid_l * (np.float32(0.75) + np.float32(0.25) * nz)
        luma[lid] = np.clip(lid_l[lid], 0.0, 1.0)

        grain = self.grain[self.frame & 3]
        dither = np.clip(luma + (self.bayer - np.float32(0.5)) * np.float32(0.10) + grain.astype(np.float32) / np.float32(255.0), 0.0, 1.0)
        glyphs = np.searchsorted(self.thresholds, dither).astype(np.uint8)
        band = np.minimum((dither * np.float32(2.999)).astype(np.int32), 2)
        colors = INKS[band]

        ss = np.zeros((self.rows, self.cols), dtype=np.float32)
        sdx = np.zeros((self.rows, self.cols), dtype=np.float32)
        sdy = np.zeros((self.rows, self.cols), dtype=np.float32)
        fib_edge = np.abs(np.cos(ang * np.float32(22.0) + ref_iris * np.float32(6.0)))
        m = in_iris & (fib_edge > np.float32(0.72))
        ss[m] = fib_edge[m]
        sdx[m] = np.cos(ang[m])
        sdy[m] = -np.sin(ang[m])
        m = in_iris & (fur > np.float32(0.70))
        ss[m] = np.maximum(ss[m], np.float32(0.88))
        sdx[m] = -np.sin(ang[m])
        sdy[m] = -np.cos(ang[m])
        m = in_iris & (collar > np.float32(0.42))
        ss[m] = np.float32(0.96)
        sdx[m] = -np.sin(ang[m])
        sdy[m] = -np.cos(ang[m])
        m = in_iris & (limb_d < np.float32(0.03))
        ss[m] = np.float32(1.0)
        sdx[m] = -np.sin(ang[m])
        sdy[m] = -np.cos(ang[m])
        m = in_iris & (np.abs(rad - pupil_r) < np.float32(0.028))
        ss[m] = np.float32(1.0)
        sdx[m] = -np.sin(ang[m])
        sdy[m] = -np.cos(ang[m])
        m = in_sclera & vein
        ss[m] = np.float32(0.92)
        sdx[m] = np.cos(vessel_ang[m])
        sdy[m] = -np.sin(vessel_ang[m])
        m = in_sclera & sclera_band
        ss[m] = np.float32(1.0)
        sdx[m] = -np.sin(ang[m])
        sdy[m] = -np.cos(ang[m])
        ss[wet] = np.float32(0.98)
        sdx[wet] = np.float32(1.0)
        sdy[wet] = np.float32(0.0)
        use = ss > np.float32(0.72)
        directed = self._dir_ids(sdx, sdy)
        glyphs[use] = directed[use]

        outside = ~inside & ~covered_upper & ~lash_m
        glyphs[outside] = 0
        glyphs[in_pupil] = np.uint8(self.solid_id)
        colors[in_pupil] = (0, 0, 0)
        spec_m = eye_open & (spec > np.float32(0.62))
        spec2_m = eye_open & (spec2 > np.float32(0.52)) & ~spec_m
        glyphs[spec_m] = np.uint8(self.solid_id)
        colors[spec_m] = ICE
        glyphs[spec2_m] = np.uint8(self.ramp_count - 2)
        colors[spec2_m] = (186, 236, 255)
        glyphs[crease] = np.uint8(self.dash_id)
        lash_ids = self._dir_ids(sx, np.ones_like(sx))
        glyphs[lash_m] = lash_ids[lash_m]
        colors[lash_m] = (3, 6, 12)

        tw = np.sin(np.float32(self.t) * self.star_freq + self.star_phase)
        star_on = (self.star_cell == 1) & (glyphs == 0) & (tw > np.float32(0.15))
        bright = star_on & (tw > np.float32(0.72))
        dim = star_on & ~bright
        glyphs[bright] = np.uint8(self.dot_id + 2)
        glyphs[dim] = np.uint8(self.dot_id)
        colors[bright] = (200, 236, 255)
        colors[dim] = (36, 88, 170)

        self.glyphs = glyphs
        self.colors = colors

    def composite(self) -> np.ndarray:
        np.copyto(self.frame_bg, self.bg_base)
        twinkle = np.float32(0.45) + np.float32(0.55) * np.sin(np.float32(self.t) * self.star_pf + self.star_pp)
        star_rgb = np.stack(
            (
                np.clip(twinkle * 40.0, 0, 255),
                np.clip(twinkle * 120.0, 0, 255),
                np.clip(twinkle * 255.0, 0, 255),
            ),
            axis=1,
        ).astype(np.uint8)
        self.frame_bg[self.star_py, self.star_px] = star_rgb
        ink = self.ink_atlas[self.glyphs]
        glow = self.glow_atlas[self.glyphs]
        ink_img = np.transpose(ink, (0, 2, 1, 3)).reshape(self.pix_h, self.pix_w)
        glow_img = np.transpose(glow, (0, 2, 1, 3)).reshape(self.pix_h, self.pix_w)
        alpha = np.maximum(glow_img, ink_img)
        color = np.repeat(np.repeat(self.colors, self.cell_h, axis=0), self.cell_w, axis=1)
        a16 = alpha.astype(np.uint16)
        inv = np.uint16(255) - a16
        base = self.frame_bg.astype(np.uint16)
        mixed = (base * inv[..., None] + color.astype(np.uint16) * a16[..., None] + np.uint16(127)) // np.uint16(255)
        out = mixed.astype(np.uint8)
        shift = 0
        if self.glitch > 0.0:
            shift = int(2 + self.glitch * 5)
        elif self.pupil_scale > 1.05:
            shift = 2
        if shift > 0:
            aber = out.copy()
            aber[:, shift:, 1] = out[:, :-shift, 1]
            aber[:, shift:, 2] = out[:, :-shift, 2]
            halo = out[:, shift:, 2].astype(np.uint16) // np.uint16(2)
            base_b = aber[:, :-shift, 2].astype(np.uint16)
            aber[:, :-shift, 2] = np.maximum(base_b, halo).astype(np.uint8)
            out = aber
        self.rgb = out
        return out

    def render(self) -> np.ndarray:
        self.shade()
        return self.composite()

    def hud_lines(self) -> tuple[str, str, str]:
        fps = f"{self.fps:.1f}"
        hook = "ON" if self.cursor_inside else "OFF"
        mx = max(0, min(9999, int(self.mouse_x)))
        my = max(0, min(9999, int(self.mouse_y)))
        over = " [OVERDRIVE]" if self.pupil_scale > 1.05 else ""
        yaw = f"{self.yaw:+.2f}"
        pitch = f"{self.pitch:+.2f}"
        line1 = "[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII (12,432 glyphs)"
        line2 = f"[SHADER] Gothic 3-Tone Blue Xerox Ramp | {fps} FPS | Cursor Hook: {hook}"
        line3 = f"[MOUSE] x={mx:04d} y={my:04d} | yaw={yaw} pitch={pitch} | pupil={self.pupil_scale:.2f}{over} | {fps} FPS"
        return line1, line2, line3


class AzureEyeApp:
    def __init__(self) -> None:
        if tk is None:
            raise SystemExit("tkinter is required to open the eye")
        _prime_windows()
        self.root = tk.Tk()
        self.root.title("Eye - Azure")
        self.root.configure(bg="black")
        self.root.resizable(False, False)
        self.engine = AzureEyeEngine()
        self.canvas = tk.Canvas(
            self.root,
            width=self.engine.pix_w,
            height=self.engine.pix_h,
            highlightthickness=0,
            bg="black",
            cursor="none",
        )
        self.canvas.pack()
        self.root.update_idletasks()
        self.presenter = self._make_presenter(self.engine.pix_w, self.engine.pix_h)
        self.alive = True
        self.last_tick = time.perf_counter()
        self.last_render = 0.0
        self.last_hud = 0.0
        self.hud_frames = 0
        self.hud_mark = self.last_tick
        self.hud_drawn = False
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Enter>", self._enter)
        self.canvas.bind("<Leave>", self._leave)
        self.root.bind("<KeyPress>", self._key)
        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        self.after_id = None

    def _make_presenter(self, width: int, height: int):
        if _win32():
            try:
                return GdiPresenter(self.canvas, width, height)
            except Exception:
                return PngPresenter(self.canvas, width, height)
        return PngPresenter(self.canvas, width, height)

    def _motion(self, event) -> None:
        self.engine.cursor_inside = True
        self.engine.mouse_x = int(event.x_root)
        self.engine.mouse_y = int(event.y_root)
        width = max(1, self.engine.pix_w)
        height = max(1, self.engine.pix_h)
        nx = (event.x / width - 0.5) * 2.0
        ny = (event.y / height - 0.5) * 2.0
        self.engine.target_yaw = nx * 0.55
        self.engine.target_pitch = ny * 0.42
        self.engine.cursor_dist = min(1.0, math.hypot(nx * 0.85, ny))

    def _enter(self, event) -> None:
        self.engine.cursor_inside = True
        self._motion(event)

    def _leave(self, _event) -> None:
        self.engine.cursor_inside = False

    def _key(self, event) -> None:
        key = event.keysym
        if key == "space":
            self.engine.request_blink()
        elif key in ("g", "G"):
            self.engine.toggle_glitch()
        elif key in ("o", "O"):
            self.engine.toggle_overdrive()
        elif key in PRESETS:
            cell_w, cell_h = PRESETS[key]
            self.engine.set_cell(cell_w, cell_h)
            self.presenter.destroy()
            self.canvas.config(width=self.engine.pix_w, height=self.engine.pix_h)
            self.root.update_idletasks()
            self.presenter = self._make_presenter(self.engine.pix_w, self.engine.pix_h)
        elif key == "Escape":
            self._quit()

    def _print_hud(self) -> None:
        line1, line2, line3 = self.engine.hud_lines()
        if self.hud_drawn and sys.stdout.isatty():
            sys.stdout.write(f"\x1b[3A\r{line1}\n{line2}\n{line3}\n")
        else:
            sys.stdout.write(f"{line1}\n{line2}\n{line3}\n")
            self.hud_drawn = True
        sys.stdout.flush()

    def _tick(self) -> None:
        if not self.alive:
            return
        now = time.perf_counter()
        dt = now - self.last_tick
        self.last_tick = now
        self.engine.step(dt)
        if now - self.last_render >= (1.0 / 60.0):
            rgb = self.engine.render()
            self.presenter.present(rgb)
            self.last_render = now
            self.hud_frames += 1
        if now - self.last_hud >= 0.5:
            elapsed = now - self.hud_mark
            if elapsed > 0.0 and self.hud_frames:
                self.engine.fps = self.hud_frames / elapsed
            self.hud_frames = 0
            self.hud_mark = now
            self.last_hud = now
            self._print_hud()
        self.after_id = self.root.after(1, self._tick)

    def _quit(self) -> None:
        self.alive = False
        if self.after_id is not None:
            try:
                self.root.after_cancel(self.after_id)
            except Exception:
                self.after_id = None
        self.presenter.destroy()
        _end_windows_timer()
        self.root.destroy()

    def run(self) -> None:
        self.after_id = self.root.after(1, self._tick)
        self.root.mainloop()


def main() -> None:
    AzureEyeApp().run()


if __name__ == "__main__":
    main()
