#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azure_eye.py
============

Gothic 3-D spherical ASCII eyeball rendered in real time.

Nothing but the Python standard library, NumPy and tkinter is used.  On
Windows the frame is blitted straight into a 32-bit top-down DIB with Win32
GDI (ctypes), so the renderer never touches PhotoImage and holds 60 FPS.

Palette (blue only):
    Deep Midnight -> Deep Sapphire -> Electric Azure -> Cyan -> Ice White

Controls
--------
    Mouse        the eye follows the cursor (yaw / pitch parallax)
    Space        blink
    G            glitch burst
    O            force OVERDRIVE (dilated pupil)
    1 / 2 / 3    cell presets 6x8 / 8x10 / 4x6
    Esc          quit
"""

from __future__ import annotations

import math
import os
import random
import struct
import sys
import time
import zlib

import numpy as np

try:
    import tkinter as tk
except Exception:  # pragma: no cover - headless machine
    tk = None

IS_WINDOWS = (os.name == "nt")

# ---------------------------------------------------------------------------
# Crisp 5x7 bitmap glyphs (1 px strokes)
# ---------------------------------------------------------------------------
GLYPH_BITMAPS = {
    " ": [
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
    ],
    ".": [
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        "..#..",
    ],
    ":": [
        ".....",
        ".....",
        "..#..",
        ".....",
        "..#..",
        ".....",
        ".....",
    ],
    "-": [
        ".....",
        ".....",
        ".....",
        ".###.",
        ".....",
        ".....",
        ".....",
    ],
    "+": [
        ".....",
        ".....",
        "..#..",
        ".###.",
        "..#..",
        ".....",
        ".....",
    ],
    "=": [
        ".....",
        ".....",
        ".###.",
        ".....",
        ".###.",
        ".....",
        ".....",
    ],
    "*": [
        ".....",
        "..#..",
        ".###.",
        "..#..",
        ".....",
        ".....",
        ".....",
    ],
    "o": [
        ".....",
        ".###.",
        ".#.#.",
        ".#.#.",
        ".###.",
        ".....",
        ".....",
    ],
    "c": [
        ".....",
        ".###.",
        ".#...",
        ".#...",
        ".###.",
        ".....",
        ".....",
    ],
    "e": [
        ".....",
        ".###.",
        ".####",
        ".#...",
        ".###.",
        ".....",
        ".....",
    ],
    "a": [
        ".....",
        ".###.",
        ".#.#.",
        ".####",
        ".#.#.",
        ".....",
        ".....",
    ],
    "s": [
        ".....",
        ".####",
        ".#...",
        ".###.",
        "....#",
        ".###.",
        ".....",
    ],
    "w": [
        ".....",
        ".....",
        "#...#",
        "#...#",
        ".#.#.",
        "..#..",
        ".....",
    ],
    "m": [
        ".....",
        ".....",
        "##.##",
        "#.#.#",
        "#...#",
        "#...#",
        ".....",
    ],
    "z": [
        ".....",
        ".####",
        "...#.",
        "..#..",
        ".#...",
        ".####",
        ".....",
    ],
    "x": [
        ".....",
        ".....",
        "#...#",
        ".#.#.",
        "..#..",
        ".#.#.",
        "#...#",
    ],
    "%": [
        ".....",
        ".#..#",
        ".#.#.",
        "..#..",
        ".#.#.",
        "#..#.",
        ".....",
    ],
    "#": [
        ".#.#.",
        ".#.#.",
        "#####",
        ".#.#.",
        "#####",
        ".#.#.",
        ".....",
    ],
    "&": [
        ".....",
        ".##..",
        "#..#.",
        ".##..",
        "#.#.#",
        "#..#.",
        ".##.#",
    ],
    "@": [
        ".###.",
        "#...#",
        "#.###",
        "#.#.#",
        "#...#",
        ".###.",
        ".....",
    ],
    "/": [
        "....#",
        "...#.",
        "..#..",
        ".#...",
        "#....",
        ".....",
        ".....",
    ],
    "\\": [
        "#....",
        ".#...",
        "..#..",
        "...#.",
        "....#",
        ".....",
        ".....",
    ],
    "|": [
        "..#..",
        "..#..",
        "..#..",
        "..#..",
        "..#..",
        "..#..",
        ".....",
    ],
    "~": [
        ".....",
        ".....",
        "..#..",
        ".#.#.",
        "#...#",
        ".....",
        ".....",
    ],
}

GLYPH_LEVELS = [
    ".", ":", "-", "+", "=", "*", "o", "c", "e", "a",
    "s", "w", "m", "z", "x", "%", "#", "@",
]
GLYPH_ORDER = [" "] + GLYPH_LEVELS + ["/", "\\", "|", "-", "~"]

IDX_BLANK = 0
IDX_LEVEL_FIRST = 1
IDX_LEVEL_AT = 18
IDX_SLASH = 19
IDX_BACKSLASH = 20
IDX_PIPE = 21
IDX_DASH = 22
IDX_TILDE = 23


# ---------------------------------------------------------------------------
# Small math helpers
# ---------------------------------------------------------------------------
def _ss(e0, e1, x):
    """Scalar smoothstep."""
    t = (x - e0) / (e1 - e0)
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return t * t * (3.0 - 2.0 * t)


def _smoothstep(e0, e1, x):
    """Vectorised smoothstep."""
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _noise_grid(cells, rng):
    cells = max(2, int(cells))
    return rng.random((cells, cells), dtype=np.float32)


def _sample_noise(x, y, grid):
    """Bilinear, wrapping value-noise lookup. x / y live in [0, 1]."""
    cells = grid.shape[0]
    xf = np.clip(x, 0.0, 0.999999) * cells
    yf = np.clip(y, 0.0, 0.999999) * cells
    x0 = xf.astype(np.int32)
    y0 = yf.astype(np.int32)
    fx = xf - x0
    fy = yf - y0
    x1 = (x0 + 1) % cells
    y1 = (y0 + 1) % cells
    fx = fx * fx * (3.0 - 2.0 * fx)
    fy = fy * fy * (3.0 - 2.0 * fy)
    g00 = grid[y0, x0]
    g10 = grid[y0, x1]
    g01 = grid[y1, x0]
    g11 = grid[y1, x1]
    a = g00 + (g10 - g00) * fx
    b = g01 + (g11 - g01) * fx
    return a + (b - a) * fy


def _fbm_sample(x, y, cells, octaves, rng, persistence=0.5):
    total = np.zeros_like(x, dtype=np.float32)
    amp = 1.0
    norm = 0.0
    c = int(cells)
    for _ in range(int(octaves)):
        grid = _noise_grid(c, rng)
        total += _sample_noise(x, y, grid) * amp
        norm += amp
        amp *= persistence
        c = int(c * 2.0) + 1
    return total / max(norm, 1e-6)


def _dilate(tile):
    """One pixel 4-neighbour dilation of a boolean tile."""
    d = tile.copy()
    d[1:, :] |= tile[:-1, :]
    d[:-1, :] |= tile[1:, :]
    d[:, 1:] |= tile[:, :-1]
    d[:, :-1] |= tile[:, 1:]
    return d


def _build_lut(stops, n=256):
    """Piecewise-linear luminance -> RGB lookup table (uint8)."""
    xs = np.array([s[0] for s in stops], dtype=np.float32)
    cols = np.array([s[1] for s in stops], dtype=np.float32)
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    out = np.empty((n, 3), dtype=np.float32)
    for c in range(3):
        out[:, c] = np.interp(t, xs, cols[:, c])
    return np.clip(out * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)


# ---------------------------------------------------------------------------
# Procedural textures (768 px, generated once at start-up)
# ---------------------------------------------------------------------------
def build_iris_texture(size=768, seed=0xA17E):
    """Radial fibres, jagged collarette, crypts, furrows and limbal ring.

    The texture stores a *luminance* field only; the blue palette is applied
    later through a lookup table, which keeps the ink crisp and bright.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = (xx + 0.5) / float(size)
    v = (yy + 0.5) / float(size)
    dx = u - 0.5
    dy = v - 0.5
    rad = np.hypot(dx, dy)
    ang = np.arctan2(dy, dx)
    ca = np.cos(ang)
    sa = np.sin(ang)

    # --- domain warp ------------------------------------------------------
    wu = _fbm_sample(u * 2.5, v * 2.5, 4, 3, rng)
    wv = _fbm_sample(u * 2.5 + 13.7, v * 2.5 + 5.1, 4, 3, rng)
    uu = np.clip(u + (wu - 0.5) * 0.060, 0.0, 1.0)
    vv = np.clip(v + (wv - 0.5) * 0.060, 0.0, 1.0)

    # --- radial fibres (seam free angular noise) --------------------------
    fib = _fbm_sample(0.5 + 0.5 * ca, 0.5 + 0.5 * sa, 36, 3, rng)
    fine = _fbm_sample(0.5 + 0.5 * ca, 0.5 + 0.5 * sa, 96, 2, rng)
    fibre = np.clip(0.5 + (fib - 0.5) * 2.4 + (fine - 0.5) * 1.3, 0.0, 1.0)

    # --- jagged collarette ------------------------------------------------
    n_ang = _fbm_sample(0.5 + 0.5 * ca, 0.5 + 0.5 * sa, 12, 3, rng)
    coll_r = 0.392 + (n_ang - 0.5) * 0.048
    coll = np.exp(-((rad - coll_r) / 0.013) ** 2)

    # --- crypts / lacunae -------------------------------------------------
    crypt_n = _fbm_sample(uu * 7.0, vv * 7.0, 8, 4, rng)
    crypt = _smoothstep(0.56, 0.74, crypt_n)
    crypt *= _smoothstep(0.300, 0.330, rad)
    crypt *= 1.0 - _smoothstep(0.415, 0.445, rad)

    # --- concentric furrows -----------------------------------------------
    furrow_n = _fbm_sample(uu * 5.0, vv * 5.0, 6, 3, rng)
    furrow = 0.5 + 0.5 * np.sin(rad * 210.0 + furrow_n * 7.0)
    furrow *= _smoothstep(0.330, 0.355, rad)
    furrow *= 1.0 - _smoothstep(0.430, 0.455, rad)

    # --- limbal ring / inner ring -----------------------------------------
    limbus = _smoothstep(0.418, 0.462, rad)
    inner = 1.0 - _smoothstep(0.335, 0.405, rad)

    # --- luminance field ----------------------------------------------------
    lum = 0.42
    lum += (fibre - 0.5) * 0.58
    lum += coll * 0.30
    lum += inner * fibre * 0.16
    lum += furrow * 0.06
    lum -= crypt * 0.30
    lum -= limbus * 0.58
    lum = np.clip(lum, 0.0, 1.0).astype(np.float32)

    # --- edge magnitude / direction (precomputed, never per frame) ---------
    gy, gx = np.gradient(lum)
    mag = np.clip(np.hypot(gx, gy) * 6.0, 0.0, 1.0).astype(np.float32)
    ea = np.arctan2(gy, gx) + 1.5707963
    sector = ((ea + math.pi) / (math.pi / 4.0)).astype(np.int32) % 8
    dirv = np.zeros(lum.shape, dtype=np.uint8)
    dirv[sector % 4 == 0] = 3
    dirv[sector % 4 == 1] = 0
    dirv[sector % 4 == 2] = 2
    dirv[sector % 4 == 3] = 1

    return {"lum": lum, "edge": mag, "dir": dirv}


def build_sclera_texture(size=768, seed=0x5C1E):
    """Icy sclera with branching indigo vessels and a soft vignette."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = (xx + 0.5) / float(size)
    v = (yy + 0.5) / float(size)
    dx = u - 0.5
    dy = v - 0.5
    rad = np.hypot(dx, dy)

    base_n = _fbm_sample(u * 6.0, v * 6.0, 6, 3, rng)

    # --- vessel network (ridged, domain warped noise) ----------------------
    wu = _fbm_sample(u * 5.0, v * 5.0, 5, 3, rng)
    wv = _fbm_sample(u * 5.0 + 4.4, v * 5.0 + 8.8, 5, 3, rng)
    uu = np.clip(u + (wu - 0.5) * 0.10, 0.0, 1.0)
    vv = np.clip(v + (wv - 0.5) * 0.10, 0.0, 1.0)

    vn = _fbm_sample(uu * 9.0, vv * 9.0, 9, 4, rng)
    ridge = 1.0 - np.abs(2.0 * vn - 1.0)
    vessel = _smoothstep(0.90, 0.965, ridge)

    vn2 = _fbm_sample(uu * 4.0 + 1.7, vv * 4.0 + 9.3, 4, 3, rng)
    ridge2 = 1.0 - np.abs(2.0 * vn2 - 1.0)
    vessel2 = _smoothstep(0.93, 0.985, ridge2)

    v = np.clip(vessel + vessel2 * 0.85, 0.0, 1.0)

    # --- luminance field ----------------------------------------------------
    lum = 0.88 + (base_n - 0.5) * 0.14
    lum -= v * 0.62
    lum *= 0.62 + 0.38 * _smoothstep(0.455, 0.505, rad)
    lum *= 1.0 - 0.22 * _smoothstep(0.55, 0.72, rad)
    lum = np.clip(lum, 0.0, 1.0).astype(np.float32)

    gy, gx = np.gradient(lum)
    mag = np.clip(np.hypot(gx, gy) * 5.0, 0.0, 1.0).astype(np.float32)
    ea = np.arctan2(gy, gx) + 1.5707963
    sector = ((ea + math.pi) / (math.pi / 4.0)).astype(np.int32) % 8
    dirv = np.zeros(lum.shape, dtype=np.uint8)
    dirv[sector % 4 == 0] = 3
    dirv[sector % 4 == 1] = 0
    dirv[sector % 4 == 2] = 2
    dirv[sector % 4 == 3] = 1

    return {"lum": lum, "edge": mag, "dir": dirv}


# ---------------------------------------------------------------------------
# PNG fallback encoder (non Windows only)
# ---------------------------------------------------------------------------
def _png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png(path, rgb):
    """Minimal RGB PNG writer used only when GDI is unavailable."""
    h, w, _ = rgb.shape
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw.extend(rgb[y].tobytes())
    png = b"\x89PNG\r\n\x1a\n"
    png += _png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += _png_chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


# ---------------------------------------------------------------------------
# Win32 GDI presenter
# ---------------------------------------------------------------------------
if IS_WINDOWS:
    import ctypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _winmm = ctypes.WinDLL("winmm", use_last_error=True)

    _user32.GetDC.restype = ctypes.c_void_p
    _user32.GetDC.argtypes = [ctypes.c_void_p]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    # BitBlt lives in gdi32.dll, NOT user32.dll
    _gdi32.BitBlt.restype = ctypes.c_int
    _gdi32.BitBlt.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.c_uint32,
    ]
    _gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    _gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    _gdi32.CreateDIBSection.restype = ctypes.c_void_p
    _gdi32.CreateDIBSection.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
        ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint,
    ]
    _gdi32.SelectObject.restype = ctypes.c_void_p
    _gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    _gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    _winmm.timeBeginPeriod.argtypes = [ctypes.c_uint]
    _winmm.timeEndPeriod.argtypes = [ctypes.c_uint]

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

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", ctypes.c_uint32 * 3),
        ]


def enable_win32_dpi():
    """Per-monitor DPI awareness with a graceful fallback."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class Win32Presenter:
    """Blits a NumPy RGB frame into the canvas through a top-down DIB."""

    SRCCOPY = 0x00CC0020

    def __init__(self, canvas, width, height):
        self.canvas = canvas
        self.width = int(width)
        self.height = int(height)
        self.hwnd = canvas.winfo_id()
        self.hdc_window = None
        self.hdc_mem = None
        self.hbm = None
        self.old_bmp = None
        self.dib = None
        self.bits_addr = 0
        self.ok = False
        try:
            self._setup()
        except Exception as exc:  # pragma: no cover - driver dependent
            print(f"[GDI] fallback to PNG: {exc}")
            self.close()
            self.ok = False

    def _setup(self):
        self.hdc_window = _user32.GetDC(self.hwnd)
        if not self.hdc_window:
            raise RuntimeError("GetDC failed")
        self.hdc_mem = _gdi32.CreateCompatibleDC(self.hdc_window)
        if not self.hdc_mem:
            raise RuntimeError("CreateCompatibleDC failed")

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height          # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0                # BI_RGB

        bits = ctypes.c_void_p(0)
        self.hbm = _gdi32.CreateDIBSection(
            self.hdc_mem, ctypes.byref(bmi), 0,
            ctypes.byref(bits), None, 0,
        )
        if not self.hbm or not bits.value:
            raise RuntimeError("CreateDIBSection failed")

        self.old_bmp = _gdi32.SelectObject(self.hdc_mem, self.hbm)
        self.bits_addr = bits.value
        self.dib = np.ctypeslib.as_array(
            ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)),
            shape=(self.height, self.width, 4),
        )
        self.dib[:, :, 3] = 255                        # alpha, once
        self.ok = True

    def present(self, frame_rgb):
        if not self.ok:
            return
        try:
            # RGB -> BGR through NumPy slices; alpha already 255.
            self.dib[:, :, :3] = frame_rgb[:, :, ::-1]
        except ValueError:  # pragma: no cover - read-only mapping
            bgra = np.empty((self.height, self.width, 4), dtype=np.uint8)
            bgra[:, :, 3] = 255
            bgra[:, :, :3] = frame_rgb[:, :, ::-1]
            ctypes.memmove(self.bits_addr, bgra.ctypes.data, bgra.nbytes)
        _gdi32.BitBlt(
            self.hdc_window, 0, 0, self.width, self.height,
            self.hdc_mem, 0, 0, self.SRCCOPY,
        )

    def close(self):
        try:
            if self.hdc_mem and self.old_bmp:
                _gdi32.SelectObject(self.hdc_mem, self.old_bmp)
            if self.hbm:
                _gdi32.DeleteObject(self.hbm)
            if self.hdc_mem:
                _gdi32.DeleteDC(self.hdc_mem)
            if self.hdc_window:
                _user32.ReleaseDC(self.hwnd, self.hdc_window)
        except Exception:
            pass
        self.hdc_window = None
        self.hdc_mem = None
        self.hbm = None
        self.old_bmp = None
        self.dib = None
        self.ok = False


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------
class AzureEyeApp:
    COLS = 168
    ROWS = 74
    PRESETS = {1: (6, 8), 2: (8, 10), 3: (4, 6)}

    def __init__(self, root):
        self.root = root
        self.running = True

        self.cols = self.COLS
        self.rows = self.ROWS
        self.total_glyphs = self.cols * self.rows
        self.cell_w = 6
        self.cell_h = 8
        self.preset_index = 1

        self.width = self.cols * self.cell_w
        self.height = self.rows * self.cell_h

        # --- interaction state ---------------------------------------------
        self.yaw = 0.0
        self.pitch = 0.0
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.pupil_scale = 0.96
        self.target_pupil = 0.96
        self.base_open = 0.80
        self.manual_blink = 0.0
        self.blinking = False
        self.blink_phase = 0.0
        self.next_blink = time.perf_counter() + random.uniform(3.0, 6.0)
        self.glitch = 0.0
        self.overdrive = False
        self.force_overdrive = False
        self.cursor_inside = False
        self.mouse_x = 0
        self.mouse_y = 0
        self.next_saccade = time.perf_counter() + 1.2

        # --- timing ---------------------------------------------------------
        self.last_render = time.perf_counter()
        self.last_hud = time.perf_counter()
        self.last_png = 0.0
        self.frames = 0
        self.fps = 60.0
        self.frame_count = 0

        # --- renderer resources --------------------------------------------
        self.presenter = None
        self.frame_buf = None
        self.atlas = None
        self.atlas_flat = None
        self.glow = None
        self.glow_flat = None
        self.tile_offsets = None
        self.thresholds = np.linspace(0.035, 0.93, 17).astype(np.float32)
        self.tex_size = 768
        self.tex_zoom = 1.15
        self.lum_gain = 1.35

        self.iris = build_iris_texture(self.tex_size)
        self.sclera = build_sclera_texture(self.tex_size)

        self.iris_lum_flat = self.iris["lum"].ravel()
        self.iris_edge_flat = self.iris["edge"].ravel()
        self.iris_dir_flat = self.iris["dir"].ravel()
        self.sclera_lum_flat = self.sclera["lum"].ravel()
        self.sclera_edge_flat = self.sclera["edge"].ravel()
        self.sclera_dir_flat = self.sclera["dir"].ravel()

        self._build_luts()

        self.root.title(
            "Eye - Azure :: 3D Spherical Ink ASCII "
            f"({self.total_glyphs:,} glyphs)"
        )
        self.root.configure(bg="black")
        self.root.resizable(False, False)

        self.canvas = tk.Canvas(
            self.root, width=self.width, height=self.height,
            bg="black", highlightthickness=0, bd=0,
        )
        self.canvas.pack(fill="both", expand=False)

        self._bind()
        self._build()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_luts(self):
        """Bright blue-only tone ramps: luminance -> ink colour."""
        self.iris_lut = _build_lut([
            (0.00, (0.000, 0.000, 0.000)),
            (0.04, (0.020, 0.030, 0.100)),
            (0.10, (0.030, 0.100, 0.320)),
            (0.18, (0.050, 0.200, 0.550)),
            (0.28, (0.080, 0.340, 0.750)),
            (0.40, (0.150, 0.520, 0.900)),
            (0.52, (0.300, 0.680, 0.960)),
            (0.64, (0.550, 0.820, 1.000)),
            (0.76, (0.750, 0.910, 1.000)),
            (0.88, (0.900, 0.960, 1.000)),
            (1.00, (0.970, 0.990, 1.000)),
        ])
        self.sclera_lut = _build_lut([
            (0.00, (0.000, 0.000, 0.000)),
            (0.04, (0.020, 0.040, 0.120)),
            (0.10, (0.050, 0.120, 0.350)),
            (0.18, (0.100, 0.250, 0.600)),
            (0.28, (0.200, 0.450, 0.800)),
            (0.40, (0.400, 0.650, 0.920)),
            (0.52, (0.600, 0.800, 0.970)),
            (0.64, (0.780, 0.900, 1.000)),
            (0.76, (0.880, 0.950, 1.000)),
            (0.88, (0.940, 0.970, 1.000)),
            (1.00, (0.980, 0.990, 1.000)),
        ])

    def _bind(self):
        self.root.bind("<Escape>", lambda _e: self.on_close())
        self.root.bind("<space>", lambda _e: self.trigger_blink())
        self.root.bind("<g>", lambda _e: self.trigger_glitch())
        self.root.bind("<G>", lambda _e: self.trigger_glitch())
        self.root.bind("<o>", lambda _e: self.toggle_overdrive())
        self.root.bind("<O>", lambda _e: self.toggle_overdrive())
        self.root.bind("<1>", lambda _e: self._apply_preset(1))
        self.root.bind("<2>", lambda _e: self._apply_preset(2))
        self.root.bind("<3>", lambda _e: self._apply_preset(3))
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Enter>", self.on_enter)
        self.canvas.bind("<Leave>", self.on_leave)
        try:
            self.root.focus_force()
        except Exception:
            pass

    def _apply_preset(self, idx):
        if idx not in self.PRESETS:
            return
        cw, ch = self.PRESETS[idx]
        if (cw, ch) == (self.cell_w, self.cell_h):
            return
        self.cell_w = cw
        self.cell_h = ch
        self.preset_index = idx
        self._build()

    def _build(self):
        self.width = self.cols * self.cell_w
        self.height = self.rows * self.cell_h
        self.canvas.config(width=self.width, height=self.height)
        self._build_geometry()
        self._build_atlas()
        self._build_backgrounds()
        self.frame_buf = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        if self.presenter is not None:
            self.presenter.close()
            self.presenter = None
        if IS_WINDOWS:
            self.presenter = Win32Presenter(self.canvas, self.width, self.height)
            if not self.presenter.ok:
                self.presenter = None
        self.last_render = time.perf_counter()

    def _build_geometry(self):
        ch, cw = self.cell_h, self.cell_w
        C, R = self.cols, self.rows
        half_h = float(self.height) * 0.5

        jj = np.arange(C, dtype=np.float32)
        ii = np.arange(R, dtype=np.float32)
        px = (jj + 0.5) * cw - self.width * 0.5
        py = self.height * 0.5 - (ii + 0.5) * ch

        xs = (px / half_h)[None, :].repeat(R, axis=0)
        ys = (py / half_h)[:, None].repeat(C, axis=1)
        self.xs = np.ascontiguousarray(xs, dtype=np.float32)
        self.ys = np.ascontiguousarray(ys, dtype=np.float32)

        r2 = self.xs * self.xs + self.ys * self.ys
        self.nz = np.sqrt(np.maximum(0.0, 1.0 - r2)).astype(np.float32)
        self.sphere_m = r2 <= 1.0
        self.r_screen = np.sqrt(r2)

        arch_t = np.clip(self.xs[0, :] / 1.08, -1.0, 1.0)
        self.arch = np.sqrt(
            np.maximum(0.0, 1.0 - arch_t * arch_t)
        ).astype(np.float32)
        self.arch_up = (0.18 + 0.82 * self.arch).astype(np.float32)
        self.arch_dn = (0.70 * (0.30 + 0.70 * self.arch)).astype(np.float32)

        rng = np.random.default_rng(0xC0DE + self.preset_index)
        self.lid_noise = rng.random((R, C), dtype=np.float32)
        self.lash_pattern = rng.random(C) > 0.42

        n_stars = 170
        sr = rng.integers(0, R, n_stars)
        sc = rng.integers(0, C, n_stars)
        keep = ~self.sphere_m[sr, sc]
        self.star_r = sr[keep]
        self.star_c = sc[keep]
        self.star_speed = rng.uniform(1.4, 4.2, len(self.star_r))
        self.star_phase = rng.uniform(0.0, 6.283, len(self.star_r))

    def _build_atlas(self):
        ch, cw = self.cell_h, self.cell_w
        glyphs = GLYPH_ORDER
        n = len(glyphs)
        atlas = np.zeros((n, ch, cw), dtype=np.uint8)

        for gi, g in enumerate(glyphs):
            bm = GLYPH_BITMAPS[g]
            if cw >= 5 and ch >= 7:
                ox = (cw - 5) // 2
                oy = (ch - 7) // 2
                for r in range(7):
                    row = bm[r]
                    for c in range(5):
                        if row[c] == "#":
                            atlas[gi, oy + r, ox + c] = 255
            else:
                # compact preset: nearest-neighbour fit of the 5x7 bitmap
                for r in range(ch):
                    sr = min(6, (r * 7) // ch)
                    row = bm[sr]
                    for c in range(cw):
                        sc = min(4, (c * 5) // cw)
                        if row[sc] == "#":
                            atlas[gi, r, c] = 255

        self.atlas = atlas
        self.atlas_flat = atlas.reshape(-1)

        glow = np.zeros_like(atlas)
        for gi in range(n):
            tile = atlas[gi] > 127
            d1 = _dilate(tile)
            d2 = _dilate(d1)
            val = d1.astype(np.float32) * 0.34 + d2.astype(np.float32) * 0.16
            glow[gi] = np.clip(val * 255.0, 0.0, 255.0).astype(np.uint8)
        self.glow = glow
        self.glow_flat = glow.reshape(-1)

        self.tile_offsets = np.arange(ch * cw, dtype=np.int32).reshape(ch, cw)

    def _build_backgrounds(self):
        H, W = self.height, self.width
        rng = np.random.default_rng(0x607C)

        yy = (np.arange(H, dtype=np.float32) + 0.5 - H * 0.5) / (H * 0.5)
        xx = (np.arange(W, dtype=np.float32) + 0.5 - W * 0.5) / (H * 0.5)
        PX = np.repeat(xx[None, :], H, axis=0)
        PY = np.repeat(yy[:, None], W, axis=1)
        rr = np.hypot(PX / 1.18, PY / 1.05)

        vig = np.clip(1.10 - 0.55 * rr, 0.0, 1.0).astype(np.float32)
        base = np.empty((H, W, 3), dtype=np.float32)
        base[..., 0] = 0.010 * vig
        base[..., 1] = 0.026 * vig
        base[..., 2] = 0.068 * vig

        gn = rng.random((H, W), dtype=np.float32)
        base[gn < 0.055] *= 0.30

        # gothic scratches around the eye
        for _ in range(48):
            x0 = float(rng.uniform(0.0, float(W)))
            y0 = float(rng.uniform(0.0, float(H)))
            ln = int(rng.integers(10, 90))
            a = float(rng.uniform(0.0, math.pi))
            ca = math.cos(a)
            sa = math.sin(a)
            for s in range(ln):
                x = int(x0 + ca * s)
                y = int(y0 + sa * s)
                if 0 <= x < W and 0 <= y < H:
                    base[y, x] *= 0.45

        n_stars = 220
        sx = rng.integers(0, W, n_stars)
        sy = rng.integers(0, H, n_stars)
        phase = rng.uniform(0.0, 6.283, n_stars)

        self.bg_frames = []
        for k in range(4):
            img = np.clip(base * 255.0, 0.0, 255.0).astype(np.uint8)
            for i in range(n_stars):
                x = int(sx[i])
                y = int(sy[i])
                if rr[y, x] < 0.98:
                    continue
                br = 0.30 + 0.70 * abs(math.sin(phase[i] + k * 1.9))
                c = np.array(
                    [int(20 * br), int(80 * br), int(200 * br)],
                    dtype=np.uint8,
                )
                img[y, x] = c
                if br > 0.75:
                    if x + 1 < W:
                        img[y, x + 1] = c // 2
                    if x > 0:
                        img[y, x - 1] = c // 2
                    if y + 1 < H:
                        img[y + 1, x] = c // 2
                    if y > 0:
                        img[y - 1, x] = c // 2
            self.bg_frames.append(img)

        self.grain_index = 0

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------
    def on_motion(self, event):
        self.mouse_x = int(event.x)
        self.mouse_y = int(event.y)
        self.cursor_inside = True
        nx = (event.x / max(1, self.width) - 0.5) * 2.0
        ny = (0.5 - event.y / max(1, self.height)) * 2.0
        self.target_yaw = float(np.clip(nx * 0.62, -0.85, 0.85))
        self.target_pitch = float(np.clip(ny * 0.50, -0.65, 0.65))
        d = math.hypot(nx * 0.95, ny)
        self.target_pupil = float(
            np.clip(0.96 + 0.62 * math.exp(-(d / 0.30) ** 2), 0.48, 1.25)
        )

    def on_enter(self, _event):
        self.cursor_inside = True

    def on_leave(self, _event):
        self.cursor_inside = False
        self.next_saccade = time.perf_counter() + random.uniform(0.9, 2.2)

    def trigger_blink(self):
        self.blinking = True
        self.blink_phase = 0.0
        self.next_blink = time.perf_counter() + random.uniform(3.0, 6.0)

    def trigger_glitch(self):
        self.glitch = 1.0

    def toggle_overdrive(self):
        self.force_overdrive = not self.force_overdrive
        if self.force_overdrive:
            self.target_pupil = max(self.target_pupil, 1.26)

    def on_close(self):
        self.running = False
        if self.presenter is not None:
            self.presenter.close()
            self.presenter = None
        try:
            self.root.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def start(self):
        print(
            f"[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII "
            f"({self.total_glyphs:,} glyphs)"
        )
        self.root.after(1, self._tick)

    def _tick(self):
        if not self.running:
            return
        now = time.perf_counter()
        if now - self.last_render >= 1.0 / 60.0:
            dt = min(0.08, now - self.last_render)
            self.last_render = now
            self._update(dt, now)
            self._render(now)
            self.frame_count += 1
            self.frames += 1

        if now - self.last_hud >= 0.5:
            elapsed = now - self.last_hud
            self.fps = self.frames / max(elapsed, 1e-6)
            self.frames = 0
            self.last_hud = now
            self._print_hud()

        try:
            self.root.after(1, self._tick)
        except Exception:
            pass

    def _update(self, dt, now):
        k = 1.0 - math.exp(-dt * 8.0)
        self.yaw += (self.target_yaw - self.yaw) * k
        self.pitch += (self.target_pitch - self.pitch) * k

        kp = 1.0 - math.exp(-dt * 5.5)
        self.pupil_scale += (self.target_pupil - self.pupil_scale) * kp

        if self.force_overdrive:
            self.target_pupil = max(self.target_pupil, 1.26)
        self.overdrive = bool(self.pupil_scale > 1.05)

        if not self.cursor_inside and now >= self.next_saccade:
            self.target_yaw = random.uniform(-0.40, 0.40)
            self.target_pitch = random.uniform(-0.30, 0.30)
            self.target_pupil = random.uniform(0.80, 1.20)
            self.next_saccade = now + random.uniform(0.9, 2.2)

        if self.blinking:
            self.blink_phase += dt / 0.24
            if self.blink_phase >= 1.0:
                self.blinking = False
                self.blink_phase = 0.0
                self.manual_blink = 0.0
            else:
                p = self.blink_phase
                if p < 0.5:
                    self.manual_blink = _ss(0.0, 0.42, p)
                else:
                    self.manual_blink = 1.0 - _ss(0.58, 1.0, p)
        else:
            self.manual_blink = 0.0
            if now >= self.next_blink:
                self.blinking = True
                self.blink_phase = 0.0
                self.next_blink = now + random.uniform(3.0, 6.0)

        if self.glitch > 0.0:
            self.glitch = max(0.0, self.glitch - dt * 1.8)
        if self.overdrive and random.random() < dt * 1.6:
            self.glitch = max(self.glitch, random.uniform(0.25, 0.65))

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _render(self, now):
        R, C = self.rows, self.cols
        xs = self.xs
        ys = self.ys
        nz = self.nz

        yaw = float(self.yaw)
        pitch = float(self.pitch)
        cy = math.cos(yaw)
        sy = math.sin(yaw)
        cp = math.cos(pitch)
        sp = math.sin(pitch)

        # --- 3-D spherical rotation ----------------------------------------
        x1 = xs * cy + nz * sy
        z1 = nz * cy - xs * sy
        y1 = ys * cp - z1 * sp
        z2 = ys * sp + z1 * cp

        u = 0.5 + 0.5 * x1 * self.tex_zoom
        v = 0.5 + 0.5 * y1 * self.tex_zoom
        du = u - 0.5
        dv = v - 0.5
        rad = np.hypot(du, dv)
        ang = np.arctan2(dv, du)

        # --- pupil warp -----------------------------------------------------
        ps = max(0.48, float(self.pupil_scale))
        pupil_r = 0.36 * ps
        warp_cone = 0.28
        rad_warped = rad * (1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52)
        u_samp = 0.50 + np.cos(ang) * rad_warped
        v_samp = 0.50 + np.sin(ang) * rad_warped

        xi = np.clip(
            (u_samp * (self.tex_size - 1)).astype(np.int32),
            0, self.tex_size - 1,
        )
        yi = np.clip(
            (v_samp * (self.tex_size - 1)).astype(np.int32),
            0, self.tex_size - 1,
        )
        sidx = yi * self.tex_size + xi

        # --- iris / sclera blend --------------------------------------------
        w_scl = _smoothstep(0.442, 0.472, rad)
        lum = (self.iris_lum_flat[sidx] * (1.0 - w_scl)
               + self.sclera_lum_flat[sidx] * w_scl)

        edge = (self.iris_edge_flat[sidx] * (1.0 - w_scl)
                + self.sclera_edge_flat[sidx] * w_scl)
        dirv = np.where(
            w_scl > 0.5,
            self.sclera_dir_flat[sidx],
            self.iris_dir_flat[sidx],
        ).astype(np.int32)

        # --- sphere shading --------------------------------------------------
        shade = 0.40 + 0.60 * np.clip(z2, 0.0, 1.0)
        lum *= shade

        rim = 1.0 - 0.30 * _smoothstep(0.80, 1.0, self.r_screen)
        lum *= rim

        # --- pupil -----------------------------------------------------------
        pupil_m = rad_warped < pupil_r
        lum[pupil_m] = 0.0

        rim_m = (rad_warped >= pupil_r) & (rad_warped < pupil_r + 0.014)
        lum[rim_m] *= 0.30

        # --- eyelids ---------------------------------------------------------
        lid_open = float(np.clip(self.base_open * (1.0 - self.manual_blink), 0.02, 0.88))
        y_up = lid_open * self.arch_up[None, :] + 0.012
        y_dn = -(lid_open * self.arch_dn[None, :] + 0.016)
        open_m = (ys < y_up) & (ys > y_dn)
        lid_m = ~open_m

        d_up = ys - y_up
        shadow = np.exp(-((d_up + 0.045) / 0.085) ** 2)
        shadow *= (d_up < 0.0)
        lum *= (1.0 - 0.55 * shadow)

        lid_lum = 0.050 + 0.060 * self.lid_noise
        lum = np.where(lid_m, lid_lum, lum)

        lash_band = ((ys > y_up) & (ys < y_up + 0.080)
                     & self.lash_pattern[None, :])
        lash_band &= self.arch_up[None, :] > 0.25

        # --- wet lower lid line ----------------------------------------------
        d_dn = ys - y_dn
        wet = np.exp(-((d_dn - 0.004) / 0.011) ** 2)
        wet *= open_m
        lum = np.maximum(lum, wet * 0.92)

        # --- corneal highlight ------------------------------------------------
        d2 = (xs + 0.13) ** 2 + (ys - 0.11) ** 2
        hi = np.exp(-d2 / 0.0016)
        d2b = (xs - 0.03) ** 2 + (ys - 0.18) ** 2
        hi2 = np.exp(-d2b / 0.00045) * 0.60
        hl = np.clip((hi + hi2) * open_m, 0.0, 1.0)
        lum = np.maximum(lum, hl)

        # --- outside the eyeball ------------------------------------------------
        bg_m = ~self.sphere_m
        lum[bg_m] = 0.0

        # --- blue xerox tone mapping ------------------------------------------
        lum_disp = np.clip(lum * self.lum_gain + 0.02, 0.0, 1.0)
        lb = (lum_disp * 255.0).astype(np.int32)
        wf = w_scl[..., None].astype(np.float32)
        col = (self.iris_lut[lb].astype(np.float32) * (1.0 - wf)
               + self.sclera_lut[lb].astype(np.float32) * wf)

        # --- glyph selection -----------------------------------------------------
        lvl = np.searchsorted(self.thresholds, lum_disp).astype(np.int32) + 1
        glyph = lvl
        glyph[pupil_m] = IDX_BLANK
        glyph[bg_m] = IDX_BLANK

        dir_m = (edge > 0.11) & (lum_disp > 0.09) & (lum_disp < 0.94) & open_m & (~pupil_m)
        glyph[dir_m] = IDX_SLASH + dirv[dir_m]

        lash_m = lash_band & lid_m
        if np.any(lash_m):
            lum[lash_m] = 0.20 + 0.10 * self.lid_noise[lash_m]
            glyph[lash_m] = np.where(xs[lash_m] < 0.0, IDX_SLASH, IDX_BACKSLASH)

        wet_m = wet > 0.50
        glyph[wet_m] = IDX_TILDE

        hi_m = hl > 0.55
        glyph[hi_m] = IDX_LEVEL_AT

        # --- twinkling background stars --------------------------------------------
        if len(self.star_r) > 0:
            tw = 0.5 + 0.5 * np.sin(now * self.star_speed + self.star_phase)
            sel = tw > 0.72
            if np.any(sel):
                rr = self.star_r[sel]
                cc = self.star_c[sel]
                glyph[rr, cc] = IDX_LEVEL_FIRST + 4          # '+'
                t = tw[sel]
                col[rr, cc] = np.stack(
                    [40.0 + 60.0 * t, 120.0 + 100.0 * t, 210.0 + 45.0 * t],
                    axis=1,
                )

        # --- glitch / chromatic aberration -------------------------------------------
        if self.glitch > 0.01:
            amp = 2.0 + 6.0 * self.glitch
            shifts = (
                np.sin(np.arange(R, dtype=np.float32) * 0.9 + now * 11.0) * amp
            ).astype(np.int32)
            cols_idx = (np.arange(C, dtype=np.int32)[None, :] + shifts[:, None]) % C
            glyph = np.take_along_axis(glyph, cols_idx, axis=1)
            col = np.take_along_axis(
                col, np.broadcast_to(cols_idx[:, :, None], (R, C, 3)), axis=1
            )
            ca = 1 + int(2.0 * self.glitch)
            rch = np.roll(col[:, :, 0], ca, axis=1)
            bch = np.roll(col[:, :, 2], -ca, axis=1)
            col[:, :, 0] = rch
            col[:, :, 2] = bch

        # --- final uint8 colours ------------------------------------------------
        col_u8 = np.clip(col, 0.0, 255.0).astype(np.uint8)

        self._rasterize(glyph, col_u8)

        if self.presenter is None and (now - self.last_png) > 0.20:
            self.last_png = now
            try:
                write_png("azure_eye_frame.png", self.frame_buf)
            except Exception:
                pass

    def _rasterize(self, glyph, color):
        R, C = self.rows, self.cols
        ch, cw = self.cell_h, self.cell_w
        frame = self.frame_buf
        self.grain_index = int(time.perf_counter() * 8.0) % 4
        np.copyto(frame, self.bg_frames[self.grain_index])

        # (R, 1, C, 1) * tile + (1, ch, 1, cw) -> (R, ch, C, cw)
        idx = (glyph[:, None, :, None] * (ch * cw)
               + self.tile_offsets[None, :, None, :])
        tiles = self.atlas_flat[idx]
        glow = self.glow_flat[idx]

        frame5 = frame.reshape(R, ch, C, cw, 3)
        glow_color = (color * 0.35).astype(np.uint8)

        halo = glow > 0
        np.copyto(frame5, glow_color[:, None, :, None, :], where=halo[..., None])

        mask = tiles > 127
        np.copyto(frame5, color[:, None, :, None, :], where=mask[..., None])

        if self.presenter is not None:
            self.presenter.present(frame)

    # ------------------------------------------------------------------
    # HUD
    # ------------------------------------------------------------------
    def _print_hud(self):
        fps = float(self.fps)
        cursor = "ON" if self.cursor_inside else "OFF"
        od = " [OVERDRIVE]" if self.overdrive else ""
        print(
            f"[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII "
            f"({self.total_glyphs:,} glyphs)"
        )
        print(
            f"[SHADER] Gothic 3-Tone Blue Xerox Ramp | {fps:4.1f} FPS | "
            f"Cursor Hook: {cursor}"
        )
        print(
            f"[MOUSE] x={self.mouse_x:04d} y={self.mouse_y:04d} | "
            f"yaw={self.yaw:+.2f} pitch={self.pitch:+.2f} | "
            f"pupil={self.pupil_scale:.2f}{od} | {fps:4.1f} FPS"
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    if tk is None:
        print("[ERROR] tkinter is not available in this interpreter")
        return 1

    if IS_WINDOWS:
        enable_win32_dpi()
        try:
            _winmm.timeBeginPeriod(1)
        except Exception:
            pass

    root = tk.Tk()
    app = AzureEyeApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    app.start()

    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.on_close()

    if IS_WINDOWS:
        try:
            _winmm.timeEndPeriod(1)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
