#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""azure_eye.py - Gothic 3-Tone Xerox Ink ASCII Eye (Azure palette).

168x74 grid = 12,432 glyphs. 3D spherical gaze with yaw/pitch parallax,
heavy upper lid with lashes, wet lower line, corneal highlights, glitch and
overdrive states. Rendering path: Win32 GDI DIB blit via ctypes at 60 FPS on
Windows; PNG fallback through tk.PhotoImage everywhere else.
Dependencies: standard library, numpy, tkinter (built-in). Run on Windows:
    python azure_eye.py
Keys: Space blink | G glitch | O overdrive | 1/2/3 cell presets | Esc exit
"""

import base64
import ctypes
import math
import platform
import random
import struct
import sys
import time
import traceback
import zlib

import numpy as np

try:
    import tkinter as tk
except Exception:
    tk = None

IS_WINDOWS = (platform.system() == "Windows")

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
BI_RGB = 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def clampf(v, lo, hi):
    """Clip scalars AND arrays: np.clip for ndarray, plain compare otherwise."""
    if isinstance(v, np.ndarray):
        return np.clip(v, lo, hi)
    return lo if v < lo else (hi if v > hi else v)


def smoothstep(x):
    x = clampf(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def fmt_fixed(v, width, digits=2):
    return ("%0" + str(int(width)) + "." + str(int(digits)) + "f") % (float(v),)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

class Config:
    GRID_W = 168
    GRID_H = 74
    GLYPH_COUNT = GRID_W * GRID_H  # 12,432

    PRESETS = {"1": (6, 8), "2": (8, 10), "3": (4, 6)}

    RAMP_STEPS = 24
    WARP_CONE = 0.28
    PUPIL_BASE = 0.36
    IRIS_R_FRAC = 0.62

    EYE_RADIUS_SCALE = 0.50
    LID_THICK_ROWS = 2.4
    LASH_ROWS = 3.6
    WET_HALF_ROWS = 0.55

    OVERDRIVE_THRESHOLD = 1.05
    GLITCH_DECAY = 2.4

    REFRESH_MIN = 1.0 / 60.0
    FALLBACK_REFRESH_MIN = 1.0 / 20.0
    HUD_PERIOD = 0.5

    BLINK_MIN, BLINK_MAX = 3.0, 6.0
    BLINK_RISE, BLINK_HOLD, BLINK_FALL = 0.09, 0.05, 0.16

    SACCADE_MIN, SACCADE_MAX = 0.9, 2.2

    ATLAS_SIZE = 768
    GRAIN_FRAMES = 4

    DITHER_AMP = 0.055
    EDGE_THRESH = 0.055
    GLOW_GAIN = 0.35

    FONT_HUD = ("Consolas", 9)
    FONT_KEYS = ("Consolas", 8)


# ---------------------------------------------------------------------------
# Palette: Deep Midnight -> Deep Sapphire -> Electric Azure -> Cyan -> Ice White
# ---------------------------------------------------------------------------

PAL_DEEP_MIDNIGHT = (4, 10, 26)
PAL_DEEP_SAPPHIRE = (10, 26, 64)
PAL_ELECTRIC_AZURE = (22, 58, 130)
PAL_CYAN = (0, 130, 190)
PAL_ICE_WHITE = (150, 230, 255)
PAL_SNOW = (188, 240, 255)
PALE = (0, 130, 190)


def build_ramp(n=24):
    stops = [
        (0.00, PAL_DEEP_MIDNIGHT),
        (0.24, PAL_DEEP_SAPPHIRE),
        (0.46, PAL_ELECTRIC_AZURE),
        (0.66, PAL_CYAN),
        (0.86, PAL_ICE_WHITE),
        (1.00, PAL_SNOW),
    ]
    ramp = []
    for i in range(n):
        t = i / (n - 1.0)
        j = 0
        while j < len(stops) - 2 and t > stops[j + 1][0]:
            j += 1
        t0, c0 = stops[j]
        t1, c1 = stops[j + 1]
        seg = clampf((t - t0) / max(1e-6, t1 - t0), 0.0, 1.0)
        r = int(round(c0[0] + (c1[0] - c0[0]) * seg))
        g = int(round(c0[1] + (c1[1] - c0[1]) * seg))
        b = int(round(c0[2] + (c1[2] - c0[2]) * seg))
        ramp.append((r, g, b))
    return ramp


TEX_STOPS = [
    (0.00, PAL_DEEP_MIDNIGHT),
    (0.35, PAL_DEEP_SAPPHIRE),
    (0.62, PAL_ELECTRIC_AZURE),
    (0.85, PAL_CYAN),
    (1.00, PAL_ICE_WHITE),
]
TEX_STOPS_ARR = [(t, np.array(c, dtype=np.float32)) for (t, c) in TEX_STOPS]


def _ramp_image(t01):
    """Map a 2D array in [0,1] through TEX_STOPS into an RGB float image."""
    h, w = t01.shape
    fr = np.zeros((h, w), dtype=np.float32)
    fg = np.zeros((h, w), dtype=np.float32)
    fb = np.zeros((h, w), dtype=np.float32)
    for k in range(len(TEX_STOPS_ARR) - 1):
        t0, c0 = TEX_STOPS_ARR[k]
        t1, c1 = TEX_STOPS_ARR[k + 1]
        m = (t01 >= t0) & (t01 <= t1)
        if not np.any(m):
            continue
        seg = np.zeros((h, w), dtype=np.float32)
        seg[m] = (t01[m] - t0) / max(1e-6, t1 - t0)
        fr[m] = c0[0] + (c1[0] - c0[0]) * seg[m]
        fg[m] = c0[1] + (c1[1] - c0[1]) * seg[m]
        fb[m] = c0[2] + (c1[2] - c0[2]) * seg[m]
    return np.stack([fr, fg, fb], axis=-1)


# ---------------------------------------------------------------------------
# 5x7 bitmap glyphs, in a 6x8 cell (22 tone levels from '.' to '@')
# ---------------------------------------------------------------------------

GLYPH_ROWS = {
    " ": ["00000"] * 7,
    ".": ["00000", "00000", "00000", "00000", "00000", "00100", "00000"],
    ",": ["00000", "00000", "00000", "00000", "00100", "00100", "01000"],
    ":": ["00000", "00100", "00000", "00000", "00000", "00100", "00000"],
    ";": ["00000", "00100", "00000", "00000", "00100", "00100", "01000"],
    "-": ["00000", "00000", "00000", "01110", "00000", "00000", "00000"],
    "~": ["00000", "00000", "10010", "01101", "00000", "00000", "00000"],
    '"': ["01010", "01010", "00000", "00000", "00000", "00000", "00000"],
    "^": ["00000", "00100", "01010", "00000", "00000", "00000", "00000"],
    "i": ["00100", "00000", "00100", "00100", "00100", "00100", "00100"],
    "+": ["00000", "00100", "00100", "01110", "00100", "00100", "00000"],
    "=": ["00000", "00000", "01110", "00000", "01110", "00000", "00000"],
    "x": ["00000", "10001", "01010", "00100", "01010", "10001", "00000"],
    "*": ["00000", "00100", "10101", "01010", "10101", "00100", "00000"],
    "o": ["00000", "00000", "01110", "10001", "10001", "01110", "00000"],
    "O": ["00000", "01110", "10001", "10001", "10001", "01110", "00000"],
    "#": ["00000", "10101", "11111", "10101", "11111", "10101", "00000"],
    "%": ["11000", "11010", "00100", "01011", "00011", "00000", "00000"],
    "&": ["01100", "10010", "01100", "10101", "10101", "01110", "00000"],
    "B": ["11110", "10001", "11110", "10001", "10001", "11110", "00000"],
    "8": ["01110", "10001", "01110", "10001", "10001", "01110", "00000"],
    "@": ["01110", "10001", "10111", "10101", "10111", "10000", "01110"],
    "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    "\\": ["10000", "01000", "01000", "00100", "00010", "00010", "00001"],
    "|": ["00100", "00100", "00100", "00100", "00100", "00100", "00100"],
    "_": ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
    "'": ["00100", "00100", "00000", "00000", "00000", "00000", "00000"],
}

TONE_CHARS = [" ", ".", ",", ":", ";", "-", "~", '"', "^", "i", "+", "=",
              "x", "*", "o", "O", "#", "%", "&", "B", "8", "@"]

DIR_CHARS = ["/", "\\", "|", "-"]

GLYPH_ORDER = TONE_CHARS + DIR_CHARS
GLYPH_INDEX = {ch: i for i, ch in enumerate(GLYPH_ORDER)}

DIR_CODE_NONE = 0
DIR_CODE_SLASH = 1
DIR_CODE_BSLASH = 2
DIR_CODE_VBAR = 3
DIR_CODE_HBAR = 4


def build_glyph_masks(cell_w, cell_h):
    masks = []
    for ch in GLYPH_ORDER:
        rows = GLYPH_ROWS[ch]
        mask = np.zeros((cell_h, cell_w), dtype=bool)
        for r in range(7):
            if r >= cell_h:
                break
            row = rows[r]
            for c in range(5):
                if c >= cell_w:
                    break
                if row[c] == "1":
                    mask[r, c] = True
        masks.append(mask)
    return masks


# ---------------------------------------------------------------------------
# Procedural noise (value noise / FBM / domain warp) - numpy only
# ---------------------------------------------------------------------------

def _upsample2d(src, oh, ow):
    h, w = src.shape
    yi = np.linspace(0.0, h - 1.0, oh, dtype=np.float32)
    xi = np.linspace(0.0, w - 1.0, ow, dtype=np.float32)
    y0 = np.clip(yi.astype(np.int32), 0, h - 2)
    x0 = np.clip(xi.astype(np.int32), 0, w - 2)
    fy = (yi - y0).astype(np.float32)[:, None]
    fx = (xi - x0).astype(np.float32)[None, :]
    a = src[y0][:, x0]
    b = src[y0][:, x0 + 1]
    c = src[y0 + 1][:, x0]
    d = src[y0 + 1][:, x0 + 1]
    return (a * (1.0 - fx) * (1.0 - fy) + b * fx * (1.0 - fy) +
            c * (1.0 - fx) * fy + d * fx * fy).astype(np.float32)


def _smooth_stack(rng, oh, ow, layers):
    acc = np.zeros((oh, ow), dtype=np.float32)
    amp, total = 1.0, 0.0
    for g in layers:
        n = int(g)
        layer = _upsample2d(rng.random((n, n)).astype(np.float32), oh, ow)
        acc += amp * layer
        total += amp
        amp *= 0.5
    return acc / max(total, 1e-6)


def _tile_lattice(rng, u, v, period=1024):
    i0 = np.floor(u).astype(np.int32) % period
    j0 = np.floor(v).astype(np.int32) % period
    fu = (u - np.floor(u)).astype(np.float32)
    fv = (v - np.floor(v)).astype(np.float32)
    i1 = (i0 + 1) % period
    j1 = (j0 + 1) % period
    lat = rng.random((period, period)).astype(np.float32)
    a = lat[j0, i0]
    b = lat[j0, i1]
    c = lat[j1, i0]
    d = lat[j1, i1]
    su = fu * fu * (3.0 - 2.0 * fu)
    sv = fv * fv * (3.0 - 2.0 * fv)
    return (a * (1.0 - su) * (1.0 - sv) + b * su * (1.0 - sv) +
            c * (1.0 - su) * sv + d * su * sv).astype(np.float32)


def _crypt_field(rng, size, xx, yy, count=26):
    out = np.zeros((size, size), dtype=np.float32)
    half = size / 2.0
    for _ in range(count):
        a0 = rng.random() * 2.0 * math.pi
        r0 = 0.40 + rng.random() * 0.40
        sx = (0.03 + rng.random() * 0.06) * half
        sy = (0.02 + rng.random() * 0.05) * half
        gx = half + math.cos(a0) * r0 * half
        gy = half + math.sin(a0) * r0 * half
        d2 = ((xx - gx) / sx) ** 2 + ((yy - gy) / sy) ** 2
        np.maximum(out, np.exp(-0.5 * d2), out=out)
    return out


# ---------------------------------------------------------------------------
# 768px procedural textures: iris, sclera, lid shading
# ---------------------------------------------------------------------------

def build_iris_texture(size):
    """Returns (rgb uint8 (s,s,3), luminance float32 in [0,1]).
    Radial fibers, toothed collarette, crypts/lacunae, concentric furrows,
    dark limbal ring."""
    rng = np.random.default_rng(7001)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    half = size / 2.0
    dxn = (xx - half) / half
    dyn = (yy - half) / half
    rr = np.sqrt(dxn * dxn + dyn * dyn)
    ang = np.arctan2(dyn, dxn)

    warp1 = _smooth_stack(rng, size, size, [5, 9, 17]) * 2.0 - 1.0
    warp2 = _smooth_stack(rng, size, size, [5, 9, 17]) * 2.0 - 1.0

    ang_s = ang + 0.85 * warp1
    rr_s = np.clip(rr + 0.10 * warp2, 0.0, 1.6)

    log_r = np.log2(np.maximum(rr_s, 0.05) + 0.06)
    theta_f = ang_s * 18.0 / math.pi

    warp3 = _smooth_stack(rng, size, size, [11, 23]) * 2.0 - 1.0
    fiber_u = theta_f + log_r * 24.0 + warp3 * 2.4
    fiber_v = log_r * 30.0
    fibers = _tile_lattice(rng, fiber_u, fiber_v)
    fibers = fibers + 0.25 * (_smooth_stack(rng, size, size, [23, 47]) * 2.0 - 1.0)

    collar_r = 0.44 + 0.05 * warp2
    collar = np.exp(-((rr_s - collar_r) ** 2) / (2.0 * 0.05 ** 2))
    teeth = 0.5 + 0.5 * np.sin(ang_s * 46.0 + warp3 * 6.0)
    collar = collar * (0.45 + 0.55 * teeth)

    crypts = _crypt_field(rng, size, xx, yy, count=26)

    furrow_p = rr_s * 42.0 + warp3 * 4.0
    furrows = 0.5 + 0.5 * np.sin(furrow_p)
    furrow_band = np.exp(-((rr_s - 0.70) ** 2) / (2.0 * 0.30 ** 2))

    limb = np.clip((rr_s - 0.82) / 0.15, 0.0, 1.0) ** 2
    outer_fall = np.clip((rr_s - 0.94) / 0.06, 0.0, 1.0)

    lum = 0.20 + 0.42 * np.clip(rr_s, 0.0, 1.0)
    lum += 0.30 * (fibers - 0.5)
    lum += 0.34 * collar
    lum -= 0.42 * crypts
    lum -= 0.16 * furrow_band * furrows
    lum -= 0.85 * limb
    lum -= 0.95 * outer_fall
    lum = np.clip(lum, 0.0, 1.0)

    hue_t = np.clip(0.16 + 0.50 * np.clip(rr_s, 0.0, 1.0)
                    + 0.18 * (fibers - 0.5) - 0.50 * limb, 0.0, 1.0)
    img = _ramp_image(hue_t)
    img = img * (0.35 + 0.75 * lum)[..., None]
    img = np.clip(img, 0, 255).astype(np.uint8)
    return img, lum.astype(np.float32)


def build_sclera_texture(size):
    """Returns (rgb uint8 (s,s,3), vessel float32 in [0,1]).
    Branching dark indigo vessels + vignette. Iterative queue-based growth
    with a hard node cap (no exponential recursion)."""
    rng = np.random.default_rng(7002)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    half = size / 2.0
    dxn = (xx - half) / half
    dyn = (yy - half) / half

    detail = _smooth_stack(rng, size, size, [7, 13, 29]) * 2.0 - 1.0
    vasc = np.zeros((size, size), dtype=np.float32)

    def _stamp(x, y, w_now):
        xi = int(clampf(x, 0, size - 1))
        yi = int(clampf(y, 0, size - 1))
        rad = int(max(1, w_now))
        y0, y1 = max(0, yi - rad), min(size, yi + rad + 1)
        x0, x1 = max(0, xi - rad), min(size, xi + rad + 1)
        gyv, gxv = np.mgrid[y0:y1, x0:x1]
        blob = np.exp(-((gxv - xi) ** 2 + (gyv - yi) ** 2)
                      / (2.0 * max(1.0, w_now) ** 2))
        np.maximum(vasc[y0:y1, x0:x1], blob.astype(np.float32),
                   out=vasc[y0:y1, x0:x1])

    queue = []
    for k in range(9):
        a0 = k / 9.0 * 2.0 * math.pi + rng.random() * 0.3
        x0 = half + math.cos(a0) * 1.25 * half
        y0 = half + math.sin(a0) * 1.25 * half
        queue.append((x0, y0, -math.cos(a0), -math.sin(a0),
                      2.4 + rng.random() * 1.4, 4, 1.0))
    nodes = 0
    while queue and nodes < 64:
        x, y, dirx, diry, width, depth, curv = queue.pop()
        nodes += 1
        steps = int(size * 0.04)
        base_ang = math.atan2(diry, dirx)
        for s in range(steps):
            t = s / float(max(1, steps))
            wob = math.sin(t * 9.0 + rng.random() * 0.2) * 0.5
            a2 = base_ang + wob * 0.12 * curv
            x += math.cos(a2) * 2.6
            y += math.sin(a2) * 2.6
            w_now = width * (1.0 - 0.55 * t)
            _stamp(x, y, w_now)
            if depth > 0 and rng.random() < 0.05 and t > 0.3:
                br = rng.random() * 2.0 * math.pi
                queue.append((x, y, math.cos(br), math.sin(br),
                              width * 0.6, depth - 1, curv))
    vasc = np.clip(vasc, 0.0, 1.0)

    rr = np.sqrt(dxn * dxn + dyn * dyn)
    vig = np.clip(1.0 - 0.55 * rr * rr, 0.0, 1.0)
    base_l = np.clip(0.74 + 0.10 * detail - 0.10 * np.clip(rr - 0.2, 0.0, 1.5),
                     0.15, 1.0)
    shade = base_l * vig

    col = np.zeros((size, size, 3), dtype=np.float32)
    col[..., 0] = 150.0 + 70.0 * shade - 40.0 * vasc
    col[..., 1] = 195.0 + 55.0 * shade - 60.0 * vasc
    col[..., 2] = 240.0 - 150.0 * vasc
    col = np.clip(col, 0, 255).astype(np.uint8)
    return col, vasc


def build_lid_texture(size):
    """Subtle lid skin shading (returns rgb uint8)."""
    rng = np.random.default_rng(7003)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    g = _smooth_stack(rng, size, size, [6, 13, 27]) * 2.0 - 1.0
    v = np.clip(0.5 + 0.28 * g - 0.22 * (yy / size), 0.0, 1.0)
    col = np.zeros((size, size, 3), dtype=np.uint8)
    col[..., 0] = np.clip(v * 34.0 + 6.0, 0, 255).astype(np.uint8)
    col[..., 1] = np.clip(v * 44.0 + 8.0, 0, 255).astype(np.uint8)
    col[..., 2] = np.clip(v * 78.0 + 14.0, 0, 255).astype(np.uint8)
    return col


# ---------------------------------------------------------------------------
# Background frames: grunge ring + flickering stars + film grain
# ---------------------------------------------------------------------------

def build_background_frames(W, H, n_frames):
    rng = np.random.default_rng(9101)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2.0, H / 2.0
    dxn = (xx - cx) / (W / 2.0)
    dyn = (yy - cy) / (H / 2.0)
    rr = np.sqrt(dxn * dxn + dyn * dyn)

    grunge = _smooth_stack(rng, H, W, [7, 15, 31])
    grunge = np.clip(grunge - 0.42, 0.0, 1.0)
    grunge = grunge * np.exp(-((rr - 0.55) ** 2) / (2 * 0.20 ** 2))

    base = np.zeros((H, W, 3), dtype=np.float32)
    base[..., 0] = grunge * 12.0
    base[..., 1] = grunge * 30.0
    base[..., 2] = grunge * 66.0

    stars = np.zeros((H, W), dtype=np.float32)
    star_phase = np.zeros((H, W), dtype=np.float32)
    for _ in range(240):
        sx = int(rng.integers(0, W))
        sy = int(rng.integers(0, H))
        b = 35.0 + rng.random() * 180.0
        ph = rng.random() * 2.0 * math.pi
        y0, y1 = max(0, sy - 1), min(H, sy + 2)
        x0, x1 = max(0, sx - 1), min(W, sx + 2)
        gyv, gxv = np.mgrid[y0:y1, x0:x1]
        blob = np.exp(-((gxv - sx) ** 2 + (gyv - sy) ** 2) / (2 * 0.7 ** 2)) * b
        np.maximum(stars[y0:y1, x0:x1], blob, out=stars[y0:y1, x0:x1])
        np.maximum(star_phase[y0:y1, x0:x1], ph, out=star_phase[y0:y1, x0:x1])

    frames = []
    for f in range(n_frames):
        ph = f / float(n_frames) * 2.0 * math.pi
        amt = 0.55 + 0.45 * np.sin(star_phase + ph)
        fr = base.copy()
        fr[..., 0] += stars * amt
        fr[..., 1] += stars * amt
        fr[..., 2] += stars * amt * 1.15
        fr += (rng.random((H, W, 1)).astype(np.float32) - 0.5) * 9.0
        frames.append(np.clip(fr, 0, 255).astype(np.uint8))
    return frames


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------

class Renderer:
    """Grid-based ASCII renderer with precomputed atlases and metric cache."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.cell_w, self.cell_h = cfg.PRESETS["1"]
        self.tone_levels = build_ramp(cfg.RAMP_STEPS)
        self.ramp_arr = np.array(self.tone_levels, dtype=np.uint8)
        self.pale = np.array(PALE, dtype=np.float32)
        self.tone_thresholds = np.linspace(
            0.0, 1.0, cfg.RAMP_STEPS + 1)[1:-1].astype(np.float32)
        self._rebuild_all()

    def _rebuild_all(self):
        self._build_metric()
        self._build_glyph_tables()
        self._build_atlases()
        self._build_textures()
        self._build_background()
        self._build_buffers()

    def set_cell(self, cw, ch):
        self.cell_w, self.cell_h = int(cw), int(ch)
        self._rebuild_all()

    # ----- metric geometry cache -----

    def _build_metric(self):
        cfg = self.cfg
        W, H = cfg.GRID_W, cfg.GRID_H
        aspect = self.cell_h / float(self.cell_w)
        self.aspect = aspect
        cols = np.arange(W, dtype=np.float32)
        rows = np.arange(H, dtype=np.float32)
        self.gx, self.gy = np.meshgrid(cols, rows)
        self.col_arange = cols.astype(np.int64)
        self.row_arange = rows.astype(np.int64)
        self.cx0 = W / 2.0
        self.cy0 = H / 2.0
        R = min(W, H / aspect) * cfg.EYE_RADIUS_SCALE
        self.R = R

        dxm = self.gx - self.cx0
        dym = (self.gy - self.cy0) * aspect
        self.r2m = dxm * dxm + dym * dym
        self.inside = self.r2m <= R * R
        self.nz = np.sqrt(np.clip(1.0 - self.r2m / (R * R), 0.0, 1.0))
        self.nz = self.nz.astype(np.float32)
        self.nx = (dxm / R).astype(np.float32)
        self.ny = (dym / R).astype(np.float32)

        margin = R * 1.45
        near = self.r2m <= margin * margin
        r_idx = np.nonzero(np.any(near, axis=1))[0]
        c_idx = np.nonzero(np.any(near, axis=0))[0]
        r0, r1 = int(r_idx[0]), int(r_idx[-1]) + 1
        c0, c1 = int(c_idx[0]), int(c_idx[-1]) + 1
        self.bbox_rows = (r0 * self.cell_h, r1 * self.cell_h)
        self.bbox_cols = (c0 * self.cell_w, c1 * self.cell_w)

    # ----- glyph tables and atlases -----

    def _build_glyph_tables(self):
        cfg = self.cfg
        masks = build_glyph_masks(self.cell_w, self.cell_h)
        self.NG = len(masks)
        self.masks_arr = np.array(masks, dtype=bool)
        L = cfg.RAMP_STEPS
        self.L = L
        tone_gid = np.array(
            [min(int(round(i / (L - 1.0) * (len(TONE_CHARS) - 1))),
                 len(TONE_CHARS) - 1) for i in range(L)],
            dtype=np.int32)
        self.tone_gid = tone_gid
        dir_ids = [GLYPH_INDEX[ch] for ch in DIR_CHARS]
        self.dir_gid = np.array([0] + dir_ids, dtype=np.int32)

        cH, cW = self.cell_h, self.cell_w
        glow_int = np.zeros((self.NG, cH, cW), dtype=np.uint8)
        rng = np.random.default_rng(4242)
        for gi in range(self.NG):
            m = self.masks_arr[gi]
            if not m.any():
                continue
            dil = m.copy()
            dil[1:, :] |= m[:-1, :]
            dil[:-1, :] |= m[1:, :]
            dil[:, 1:] |= m[:, :-1]
            dil[:, :-1] |= m[:, 1:]
            halo = dil & ~m
            ys, xs = np.nonzero(halo)
            if ys.size:
                keep = rng.random(ys.size) < 0.30
                inten = (rng.random(ys.size) * 0.5 + 0.5) * cfg.GLOW_GAIN * 255.0
                glow_int[gi, ys[keep], xs[keep]] = np.clip(
                    inten[keep], 0, 255).astype(np.uint8)
        self.glow_int = glow_int

    def _build_atlases(self):
        cfg = self.cfg
        cH, cW = self.cell_h, self.cell_w
        NG, L = self.NG, self.L
        masks = self.masks_arr
        ink = np.zeros((L * NG, cH, cW, 3), dtype=np.uint8)
        glow = np.zeros((L * NG, cH, cW, 3), dtype=np.uint8)
        for li in range(L):
            col = np.array(self.tone_levels[li], dtype=np.float32)
            block = np.where(masks[..., None], col[None, None, None, :],
                             0.0).astype(np.uint8)
            ink[li * NG:(li + 1) * NG] = block
            gf = 0.22 + 0.62 * (li / (L - 1.0))
            gcol = self.pale[None, None, None, :] * (
                self.glow_int[..., None].astype(np.float32) / 255.0) * gf
            glow[li * NG:(li + 1) * NG] = np.clip(gcol, 0, 255).astype(np.uint8)
        self.ink_atlas = ink
        self.glow_atlas = glow

    # ----- textures and background -----

    def _build_textures(self):
        size = self.cfg.ATLAS_SIZE
        self.iris_img, self.iris_lum = build_iris_texture(size)
        self.sclera_img, self.sclera_vasc = build_sclera_texture(size)
        self.lid_img = build_lid_texture(size)

    def _build_background(self):
        W = self.cfg.GRID_W * self.cell_w
        H = self.cfg.GRID_H * self.cell_h
        self.bg_frames = build_background_frames(W, H, self.cfg.GRAIN_FRAMES)
        rng = np.random.default_rng(1234)
        self.dither = [
            (rng.random((self.cfg.GRID_H, self.cfg.GRID_W)).astype(np.float32)
             - 0.5) for _ in range(self.cfg.GRAIN_FRAMES)]

    def _build_buffers(self):
        cfg = self.cfg
        H, W = cfg.GRID_H, cfg.GRID_W
        self._buf_rgb = np.zeros((H, W, 3), dtype=np.uint8)
        self._buf_lum = np.zeros((H, W), dtype=np.float32)
        self.frame = np.zeros((H * self.cell_h, W * self.cell_w, 3),
                              dtype=np.uint8)

    # ----- texture sampling helpers -----

    @staticmethod
    def _sample_tex(tex, u, v):
        h, w = tex.shape[:2]
        ui = np.clip((u * (w - 1)).astype(np.int32), 0, w - 1)
        vi = np.clip((v * (h - 1)).astype(np.int32), 0, h - 1)
        return tex[vi, ui]

    @staticmethod
    def _sample_lum(lum, u, v):
        h, w = lum.shape[:2]
        ui = np.clip((u * (w - 1)).astype(np.int32), 0, w - 1)
        vi = np.clip((v * (h - 1)).astype(np.int32), 0, h - 1)
        return lum[vi, ui]

    # ----- per-frame render -----

    def render(self, t, yaw, pitch, pupil_scale, lid_open, threat, glitch,
               frame_idx, row_offsets):
        cfg = self.cfg
        H, W = cfg.GRID_H, cfg.GRID_W
        R = self.R
        aspect = self.aspect
        cH, cW = self.cell_h, self.cell_w

        ps = max(0.48, pupil_scale)
        pupil_r = cfg.PUPIL_BASE * ps
        overdrive = ps > cfg.OVERDRIVE_THRESHOLD
        aberr = overdrive or glitch > 0.0

        # ---- rotation (world -> local gaze frame) ----
        cosp, sinp = math.cos(pitch), math.sin(pitch)
        cosy, siny = math.cos(yaw), math.sin(yaw)

        nx = self.nx
        ny = self.ny
        nz = self.nz

        y1 = ny * cosp + nz * sinp
        z1 = nz * cosp - ny * sinp
        x1 = nx
        x2 = x1 * cosy - z1 * siny
        y2 = y1
        z2 = x1 * siny + z1 * cosy
        nzl = np.maximum(z2, 0.08)

        # ---- iris plane projection (spherical) ----
        if_ = cfg.IRIS_R_FRAC
        zf = math.sqrt(max(1.0 - if_ * if_, 0.0))
        u = (x2 / nzl) * zf / if_
        v = (y2 / nzl) * zf / if_
        rad_uv = np.sqrt(u * u + v * v)
        ang = np.arctan2(v, u)

        # warp cone: pupil dilation squeezes the sampled texture ring
        rad = 0.5 * rad_uv
        rad_warped = rad * (1.0 + cfg.WARP_CONE * (1.0 / ps - 1.0) * 0.52)
        rad_w = np.clip(rad_warped, 0.0, 0.75)

        u_samp = 0.50 + np.cos(ang) * rad_w
        v_samp = 0.50 + np.sin(ang) * rad_w
        su = np.clip(0.50 + u * 0.30, 0.0, 1.0)
        sv = np.clip(0.50 + v * 0.30, 0.0, 1.0)

        # ---- texture sampling ----
        iris_rgb = self._sample_tex(self.iris_img, u_samp, v_samp)
        iris_l = self._sample_lum(self.iris_lum, u_samp, v_samp)
        scl_rgb = self._sample_tex(self.sclera_img, su, sv)
        scl_v = self._sample_lum(self.sclera_vasc, su, sv)

        on_iris = self.inside & (rad_uv <= 1.0)
        on_sclera = self.inside & (rad_uv > 1.0)
        on_pupil = self.inside & (rad_uv <= pupil_r)

        # ---- sclera: darken / indigo-shift along vessels ----
        scl_f = scl_rgb.astype(np.float32)
        scl_f[..., 0] *= (1.0 - 0.85 * scl_v)
        scl_f[..., 1] *= (1.0 - 0.80 * scl_v)
        scl_f[..., 2] *= (1.0 - 0.45 * scl_v)

        img = self._buf_rgb
        img[on_iris] = iris_rgb[on_iris]
        img[on_sclera] = np.clip(scl_f[on_sclera], 0, 255).astype(np.uint8)
        img[on_pupil] = 0

        lum = self._buf_lum
        lum[...] = 0.0
        lum[on_iris] = iris_l[on_iris]
        scl_sel = scl_f[on_sclera]
        if scl_sel.size:
            scl_l = (0.30 * scl_sel[:, 0] + 0.59 * scl_sel[:, 1]
                     + 0.11 * scl_sel[:, 2]) / 255.0
            lum[on_sclera] = np.clip(scl_l, 0.0, 1.0)
        lum[on_pupil] = 0.0

        # ---- pupil anti-alias band ----
        edge_d = np.abs(rad_uv - pupil_r)
        soft = (edge_d < 0.035) & self.inside
        lum[soft] *= 0.45

        # ---- lids: heavy upper lid, lashes, wet lower line, shadow ----
        cxg = self.cx0 + yaw * R * 0.30
        cyg_rows = self.cy0 + pitch * R * 0.30 / aspect
        dxn = (self.gx - cxg) / R
        arch = np.sqrt(np.clip(1.0 - dxn * dxn, 0.0, 1.0))
        arc_rows = R * arch / aspect
        upper_row = cyg_rows - (1.00 + 0.10 * lid_open) * arc_rows
        lower_row = cyg_rows + (1.00 + 0.10 * (1.0 - lid_open)) * arc_rows

        span = np.abs(dxn) <= 1.08
        under_lid = (self.gy < upper_row) & span & self.inside
        lid_band = ((self.gy < upper_row + cfg.LID_THICK_ROWS) & ~under_lid
                    & span & self.inside)
        lash_band = ((self.gy >= upper_row)
                     & (self.gy < upper_row + cfg.LASH_ROWS) & span)
        lash_stem = (np.remainder(self.gx.astype(np.int32), 3) == 1)
        lash = lash_band & lash_stem
        wet = ((np.abs(self.gy - lower_row) < cfg.WET_HALF_ROWS) & span
               & self.inside)
        shadow = ((self.gy >= upper_row)
                  & (self.gy < upper_row + cfg.LID_THICK_ROWS)
                  & span & self.inside)

        lum[under_lid] = 0.045
        img[under_lid] = 0
        lum[lid_band] *= 0.55
        lum[lash] = 0.06
        lum[wet] = np.clip(lum[wet] * 1.8 + 0.25, 0.0, 1.0)
        lum[shadow] *= 0.55

        # ---- 3D spherical shading + threat boost ----
        lum *= (0.50 + 0.50 * self.nz)
        lum = np.clip(lum * (1.0 + 0.30 * threat), 0.0, 1.0)

        # ---- corneal highlights (primary + secondary) ----
        b1x = self.cx0 - 0.34 * R + yaw * R * 0.10
        b1y_rows = self.cy0 - 0.40 * R / aspect + pitch * R * 0.10 / aspect
        s1 = 0.10 * R
        d1 = (self.gx - b1x) ** 2 + ((self.gy - b1y_rows) * aspect) ** 2
        b1 = 1.05 * np.exp(-d1 / (2.0 * s1 * s1))
        b2x = self.cx0 + 0.30 * R + yaw * R * 0.10
        b2y_rows = self.cy0 + 0.30 * R / aspect + pitch * R * 0.10 / aspect
        s2 = 0.055 * R
        d2b = (self.gx - b2x) ** 2 + ((self.gy - b2y_rows) * aspect) ** 2
        b2 = 0.42 * np.exp(-d2b / (2.0 * s2 * s2))
        bl = np.maximum(b1, b2)
        lum = np.maximum(lum, np.where(self.inside, bl, 0.0))

        # ---- xerox dither ----
        tq = np.clip(lum + self.dither[frame_idx % len(self.dither)]
                     * cfg.DITHER_AMP, 0.0, 1.0)
        tone_idx = np.searchsorted(self.tone_thresholds, tq,
                                   side="right").astype(np.int32)
        tone_idx = np.minimum(tone_idx, self.L - 1)

        # ---- directional glyph selection ----
        gx_ = np.zeros_like(lum)
        gx_[:, 1:-1] = (lum[:, 2:] - lum[:, :-2]) * 0.5
        gy_ = np.zeros_like(lum)
        gy_[1:-1, :] = (lum[2:, :] - lum[:-2, :]) * 0.5
        emag = np.abs(gx_) + np.abs(gy_)
        edge = emag > cfg.EDGE_THRESH
        strong_h = np.abs(gx_) > 3.0 * np.abs(gy_)
        strong_v = np.abs(gy_) > 3.0 * np.abs(gx_)
        cross = (gx_ * gy_) > 0.0
        dir_sel = np.zeros((H, W), dtype=np.int32)
        dir_sel[edge & strong_h] = DIR_CODE_VBAR
        dir_sel[edge & strong_v] = DIR_CODE_HBAR
        rest = edge & ~strong_h & ~strong_v
        dir_sel[rest & cross] = DIR_CODE_SLASH
        dir_sel[rest & ~cross] = DIR_CODE_BSLASH

        dir_ov = np.zeros((H, W), dtype=np.int32)
        left = lash & (dxn < -0.2)
        right = lash & (dxn > 0.2)
        mid = lash & ~left & ~right
        dir_ov[left] = DIR_CODE_BSLASH
        dir_ov[right] = DIR_CODE_SLASH
        dir_ov[mid] = DIR_CODE_VBAR
        dir_sel = np.where(dir_ov > 0, dir_ov, dir_sel)

        # ---- glitch: horizontal row shift (grid-level, cached offsets) ----
        if glitch > 0.0 and row_offsets is not None:
            gather = (self.col_arange[None, :] - row_offsets) % W
            gid = np.take_along_axis(self.tone_gid[tone_idx], gather, axis=1)
            tone_idx = np.take_along_axis(tone_idx, gather, axis=1)
            dir_sel = np.take_along_axis(dir_sel, gather, axis=1)
        else:
            gid = self.tone_gid[tone_idx]

        dg = self.dir_gid[dir_sel]
        gid = np.where(dg > 0, dg, gid)

        # ---- chromatic aberration: channel-split colors at grid level ----
        r0p, r1p = self.bbox_rows
        c0p, c1p = self.bbox_cols
        gr0, gr1 = r0p // cH, r1p // cH
        gc0, gc1 = c0p // cW, c1p // cW

        if aberr:
            shift = 1 + int(2 * glitch)
            tone_r = np.roll(tone_idx, shift, axis=1)
            tone_b = np.roll(tone_idx, -shift, axis=1)
            col_r = self.ramp_arr[tone_r][..., 0]
            col_g = self.ramp_arr[tone_idx][..., 1]
            col_b = self.ramp_arr[tone_b][..., 2]
            col3 = np.stack([col_r, col_g, col_b], axis=-1).astype(np.uint8)
            ink4 = np.where(self.masks_arr[gid][..., None],
                            col3[:, :, None, None, :], 0).astype(np.uint8)
        else:
            idx = tone_idx * self.NG + gid
            ink4 = self.ink_atlas[idx]

        glow4 = self.glow_atlas[tone_idx * self.NG + gid]
        mask4 = self.masks_arr[gid]

        ink_t = ink4.transpose(0, 2, 1, 3, 4).reshape(H * cH, W * cW, 3)
        glow_t = glow4.transpose(0, 2, 1, 3, 4).reshape(H * cH, W * cW, 3)
        mask_t = mask4.transpose(0, 2, 1, 3).reshape(H * cH, W * cW)

        # ---- composite: background + glow(bleed) + ink (uint8/uint16) ----
        bgf = self.bg_frames[frame_idx % len(self.bg_frames)]
        frame = self.frame
        np.copyto(frame, bgf)

        sub = frame[r0p:r1p, c0p:c1p]
        bgs = bgf[r0p:r1p, c0p:c1p]
        Hr, Wp = sub.shape[0], sub.shape[1]
        Hr_c, Wc_c = Hr // cH, Wp // cW
        tmp = bgs.astype(np.uint16).reshape(Hr_c, cH, Wc_c, cW, 3)
        gt = glow_t[r0p:r1p, c0p:c1p].reshape(Hr_c, cH, Wc_c, cW, 3)
        tmp += gt
        np.minimum(tmp, 255, out=tmp)
        out = tmp.astype(np.uint8)
        mt = mask_t[r0p:r1p, c0p:c1p].reshape(Hr_c, cH, Wc_c, cW)
        if aberr:
            ct = col3[gr0:gr1, gc0:gc1][:, None, None, None, :]
            np.copyto(out, ct, where=mt[..., None])
        else:
            it = ink_t[r0p:r1p, c0p:c1p].reshape(Hr_c, cH, Wc_c, cW, 3)
            np.copyto(out, it, where=mt[..., None])
        sub[...] = out.reshape(Hr, Wp, 3)
        return frame


# ---------------------------------------------------------------------------
# Glitch field: per-row cell offsets, rebuilt at ~20 Hz while active
# ---------------------------------------------------------------------------

class GlitchField:
    def __init__(self, H, W):
        self.H = H
        self.W = W
        self.row_offsets = np.zeros((H, 1), dtype=np.int64)
        self.next_rebuild = 0.0
        self.intensity = 0.0
        self._rng = random.Random(777)

    def update(self, intensity, t):
        self.intensity = intensity
        if t >= self.next_rebuild:
            n_active = int(self.H * clampf(intensity, 0.0, 1.0) * 0.30)
            offs = np.zeros(self.H, dtype=np.int64)
            idxs = self._rng.sample(range(self.H), min(n_active, self.H))
            for i in idxs:
                offs[i] = self._rng.randint(-4, 4)
            self.row_offsets = offs[:, None]
            self.next_rebuild = t + 0.05


# ---------------------------------------------------------------------------
# Win32 GDI backend (ctypes): 32-bit top-down DIB + BitBlt, 60 FPS friendly
# ---------------------------------------------------------------------------

class Win32Backend:
    def __init__(self, width, height):
        self.ok = False
        self.width = int(width)
        self.height = int(height)
        self.hwnd = 0
        self.hdc = 0
        self.mem_dc = 0
        self.dib = 0
        self.buf_ptr = 0
        self._buf = None
        self._bgra = None
        self.gdi32 = None
        self.user32 = None
        self._bmi = None
        self.BITMAPINFOHEADER = None
        self.BITMAPINFO = None
        if IS_WINDOWS:
            self._init_win32()

    def _define_structs(self):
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
            _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                        ("bmiColors", ctypes.c_uint32 * 3)]

        self.BITMAPINFOHEADER = BITMAPINFOHEADER
        self.BITMAPINFO = BITMAPINFO

    def _init_win32(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass

        self.gdi32 = ctypes.windll.gdi32
        self.user32 = ctypes.windll.user32
        self._define_structs()
        self._create_dib()

    def _create_dib(self):
        bmi = self.BITMAPINFO()
        hdr = bmi.bmiHeader
        hdr.biSize = ctypes.sizeof(self.BITMAPINFOHEADER)
        hdr.biWidth = self.width
        hdr.biHeight = -self.height  # top-down
        hdr.biPlanes = 1
        hdr.biBitCount = 32
        hdr.biCompression = BI_RGB
        hdr.biSizeImage = self.width * self.height * 4
        self._bmi = bmi

        ppv = ctypes.c_void_p()
        self.mem_dc = self.gdi32.CreateCompatibleDC(None)
        self.dib = self.gdi32.CreateDIBSection(
            None, ctypes.byref(bmi), DIB_RGB_COLORS,
            ctypes.byref(ppv), None, 0)
        if not self.dib or not ppv.value:
            self.ok = False
            return
        self.gdi32.SelectObject(self.mem_dc, self.dib)
        self.buf_ptr = ppv.value
        nbytes = self.width * self.height * 4
        self._buf = (ctypes.c_ubyte * nbytes).from_address(self.buf_ptr)
        self._bgra = np.empty((self.height, self.width, 4), dtype=np.uint8)
        self._bgra[..., 3] = 255
        self.ok = True

    def attach_window(self, hwnd):
        if not self.ok:
            return
        self.hwnd = hwnd
        self.hdc = self.user32.GetDC(hwnd)

    def present(self, rgb):
        if not self.ok or self.hdc == 0:
            return
        bgra = self._bgra
        bgra[..., 0] = rgb[..., 2]
        bgra[..., 1] = rgb[..., 1]
        bgra[..., 2] = rgb[..., 0]
        nbytes = self.width * self.height * 4
        ctypes.memmove(self.buf_ptr, bgra.ctypes.data, nbytes)
        self.gdi32.BitBlt(self.hdc, 0, 0, self.width, self.height,
                          self.mem_dc, 0, 0, SRCCOPY)

    def resize(self, width, height):
        if not IS_WINDOWS:
            return
        if self.dib:
            self.gdi32.DeleteObject(self.dib)
        if self.mem_dc:
            self.gdi32.DeleteDC(self.mem_dc)
        self.width = int(width)
        self.height = int(height)
        self._create_dib()

    def shutdown(self):
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass

    @staticmethod
    def encode_png(rgb):
        """PNG fallback encoder: zlib + struct, no external libs."""
        h, w = rgb.shape[:2]
        raw = rgb.tobytes()
        stride = w * 3
        scanlines = b"".join(b"\x00" + raw[y * stride:(y + 1) * stride]
                             for y in range(h))
        comp = zlib.compress(scanlines, 1)

        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
            return c

        sig = b"\x89PNG\r\n\x1a\n"
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", comp) + chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# App: tkinter window, input, state machine, HUD, main loop
# ---------------------------------------------------------------------------

class App:
    def __init__(self):
        self.cfg = Config()
        self.renderer = Renderer(self.cfg)
        self.W = self.cfg.GRID_W * self.renderer.cell_w
        self.H = self.cfg.GRID_H * self.renderer.cell_h
        self.backend = Win32Backend(self.W, self.H)

        self.glitch_field = GlitchField(self.cfg.GRID_H, self.cfg.GRID_W)
        self.glitch_level = 0.0

        self.t = 0.0
        self.t0 = time.perf_counter()
        self.last_render = 0.0
        self.frame_count = 0
        self.fps = 0.0
        self.fps_accum = 0.0
        self.fps_frames = 0
        self.last_hud = 0.0

        self.mouse_x = 0.5
        self.mouse_y = 0.5
        self.mouse_inside = False
        self.cursor_hook = True

        self.yaw = 0.0
        self.pitch = 0.0
        self.yaw_target = 0.0
        self.pitch_target = 0.0

        self.pupil_scale = 1.0
        self.pupil_target = 1.0
        self.threat = 0.0
        self.threat_target = 0.0
        self.overdrive_manual = False

        self.manual_blink = 0.0
        self.blink_phase = -1.0
        self.next_auto_blink = self.cfg.BLINK_MIN
        self.lid_open = 0.82

        self.next_saccade = self.cfg.SACCADE_MIN
        self.sacc_x = 0.0
        self.sacc_y = 0.0

        self.running = True
        self.root = None
        self.photo = None
        self._attached = False
        self.refresh_min = (self.cfg.REFRESH_MIN if self.backend.ok
                            else self.cfg.FALLBACK_REFRESH_MIN)

        if tk is not None:
            self._build_window()

    def _fit_window(self):
        self.root.update_idletasks()
        h_needed = max(self.H, self.root.winfo_reqheight())
        self.root.geometry("%dx%d+100+100" % (self.W, h_needed))

    def _build_window(self):
        self.root = tk.Tk()
        self.root.title("AZURE EYE - 3D Spherical Ink ASCII")
        self.root.configure(bg="#000000")
        self.root.resizable(False, False)

        self.keys_var = tk.StringVar(value="[SPACE] blink  [G] glitch  "
                                           "[O] overdrive  [1/2/3] cell "
                                           "6x8 | 8x10 | 4x6  [ESC] quit")
        self.keys_label = tk.Label(self.root, textvariable=self.keys_var,
                                   font=self.cfg.FONT_KEYS, fg="#2f6fa8",
                                   bg="#000000", anchor="w", justify="left")
        self.keys_label.pack(fill="x", side="bottom")

        self.hud_var = tk.StringVar(value="")
        self.hud_label = tk.Label(self.root, textvariable=self.hud_var,
                                  font=self.cfg.FONT_HUD, fg="#5fb8ff",
                                  bg="#000000", anchor="w", justify="left")
        self.hud_label.pack(fill="x", side="bottom")

        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H,
                                bg="#000000", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        if not self.backend.ok:
            self.photo = tk.PhotoImage(width=self.W, height=self.H)
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw")

        self.root.bind("<KeyPress>", self._on_key)
        self.root.bind("<Motion>", self._on_motion)
        self.root.bind("<Leave>", self._on_leave)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._fit_window()

    def _on_key(self, ev):
        k = ev.keysym
        if k == "Escape":
            self.running = False
            self.root.destroy()
        elif k == "space":
            self.manual_blink = 1.0
        elif k in ("g", "G"):
            self.glitch_level = min(1.0, self.glitch_level + 0.7)
        elif k in ("o", "O"):
            self.overdrive_manual = not self.overdrive_manual
        elif k in ("1", "2", "3"):
            self._set_preset(k)

    def _set_preset(self, key):
        cw, ch = self.cfg.PRESETS[key]
        self.renderer.set_cell(cw, ch)
        self.W = self.cfg.GRID_W * cw
        self.H = self.cfg.GRID_H * ch
        self.glitch_field = GlitchField(self.cfg.GRID_H, self.cfg.GRID_W)
        if self.root is None:
            return
        self.canvas.configure(width=self.W, height=self.H)
        self._fit_window()
        if self.backend.ok:
            self.backend.resize(self.W, self.H)
            self._attached = False
        else:
            self.photo = tk.PhotoImage(width=self.W, height=self.H)
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw")

    def _on_motion(self, ev):
        w = max(1, self.canvas.winfo_width())
        h = max(1, self.canvas.winfo_height())
        self.mouse_x = clampf(ev.x / w, 0.0, 1.0)
        self.mouse_y = clampf(ev.y / h, 0.0, 1.0)
        self.mouse_inside = True

    def _on_leave(self, ev):
        self.mouse_inside = False
        self.next_saccade = self.t + random.uniform(self.cfg.SACCADE_MIN,
                                                    self.cfg.SACCADE_MAX)

    def _on_close(self):
        self.running = False
        if self.root is not None:
            self.root.destroy()

    def _update_state(self, dt):
        cfg = self.cfg
        self.t += dt

        if self.cursor_hook and self.mouse_inside:
            self.yaw_target = (self.mouse_x - 0.5) * 2.0 * 0.55
            self.pitch_target = (self.mouse_y - 0.5) * 2.0 * 0.42
            d = math.hypot(self.mouse_x - 0.5, self.mouse_y - 0.5)
            if d < 0.22:
                self.pupil_target = 1.0 + (0.22 - d) * 2.4
                self.threat_target = clampf((0.22 - d) * 3.0, 0.0, 1.0)
            else:
                self.pupil_target = 0.92
                self.threat_target = 0.0
        else:
            if self.t >= self.next_saccade:
                self.next_saccade = self.t + random.uniform(
                    cfg.SACCADE_MIN, cfg.SACCADE_MAX)
                self.sacc_x = random.uniform(-0.5, 0.5)
                self.sacc_y = random.uniform(-0.35, 0.35)
            self.yaw_target = self.sacc_x
            self.pitch_target = self.sacc_y
            self.pupil_target = 0.92
            self.threat_target = 0.0

        if self.overdrive_manual:
            self.pupil_target = 1.35
            self.threat_target = max(self.threat_target, 0.9)

        k = clampf(dt * 7.0, 0.0, 1.0)
        self.yaw += (self.yaw_target - self.yaw) * k
        self.pitch += (self.pitch_target - self.pitch) * k
        self.pupil_scale += (self.pupil_target - self.pupil_scale) * clampf(
            dt * 5.0, 0.0, 1.0)
        self.threat += (self.threat_target - self.threat) * clampf(
            dt * 3.0, 0.0, 1.0)

        if self.manual_blink > 0.0:
            self.manual_blink = max(0.0, self.manual_blink - dt * 5.0)

        if self.t >= self.next_auto_blink:
            self.blink_phase = 0.0
            self.next_auto_blink = self.t + random.uniform(cfg.BLINK_MIN,
                                                           cfg.BLINK_MAX)

        base_open = 0.82
        if self.blink_phase >= 0.0:
            p = self.blink_phase
            if p < cfg.BLINK_RISE:
                bl = smoothstep(p / cfg.BLINK_RISE)
            elif p < cfg.BLINK_RISE + cfg.BLINK_HOLD:
                bl = 1.0
            else:
                bl = 1.0 - smoothstep(clampf(
                    (p - cfg.BLINK_RISE - cfg.BLINK_HOLD) / cfg.BLINK_FALL,
                    0.0, 1.0))
            self.blink_phase += dt
            if self.blink_phase > (cfg.BLINK_RISE + cfg.BLINK_HOLD
                                   + cfg.BLINK_FALL):
                self.blink_phase = -1.0
        else:
            bl = 0.0

        self.lid_open = float(np.clip(
            base_open * (1.0 - max(bl, self.manual_blink)), 0.02, 0.88))

        self.glitch_level = max(0.0, self.glitch_level - dt * cfg.GLITCH_DECAY)
        if self.pupil_scale > cfg.OVERDRIVE_THRESHOLD and self.glitch_level < 0.05:
            if random.random() < 0.10:
                self.glitch_level = random.uniform(0.2, 0.6)

    def _hud_lines(self):
        cfg = self.cfg
        n = cfg.GRID_W * cfg.GRID_H
        od = " [OVERDRIVE]" if self.pupil_scale > cfg.OVERDRIVE_THRESHOLD else ""
        mx = int(self.mouse_x * self.W) if self.mouse_inside else 0
        my = int(self.mouse_y * self.H) if self.mouse_inside else 0
        yaw_s = ("+" if self.yaw >= 0 else "-") + fmt_fixed(abs(self.yaw), 4, 2)
        pitch_s = ("+" if self.pitch >= 0 else "-") + fmt_fixed(abs(self.pitch), 4, 2)
        fps_s = fmt_fixed(self.fps, 4, 1)
        lines = [
            "[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII (%s glyphs)"
            % format(n, ","),
            "[SHADER] Gothic 3-Tone Blue Xerox Ramp | %s FPS | Cursor Hook: %s"
            % (fps_s, "ON" if self.cursor_hook and self.mouse_inside else "OFF"),
            "[MOUSE] x=%04d y=%04d | yaw=%s pitch=%s | pupil=%s%s | %s FPS"
            % (mx, my, yaw_s, pitch_s, fmt_fixed(self.pupil_scale, 4, 2),
               od, fps_s),
        ]
        return "\n".join(lines)

    def _push_hud(self):
        text = self._hud_lines()
        print(text, flush=True)
        if self.root is not None:
            try:
                self.hud_var.set(text)
            except Exception:
                pass

    def _frame_step(self, now):
        dt = clampf(now - max(self.last_render, self.t0), 0.001, 0.1)
        self.last_render = now

        if not self._attached and self.backend.ok:
            try:
                self.root.update()
                self.backend.attach_window(self.canvas.winfo_id())
                self._attached = True
            except Exception:
                pass

        self._update_state(dt)

        frame_idx = self.frame_count % self.cfg.GRAIN_FRAMES
        glitch = self.glitch_level
        if glitch > 0.0:
            self.glitch_field.update(glitch, self.t)
            offsets = self.glitch_field.row_offsets
        else:
            offsets = None  # reuse the cached path when glitch == 0

        rgb = self.renderer.render(
            self.t, self.yaw, self.pitch, self.pupil_scale,
            self.lid_open, self.threat, glitch, frame_idx, offsets)

        if self.backend.ok:
            self.backend.present(rgb)
        elif self.photo is not None:
            png = self.backend.encode_png(rgb)
            try:
                self.photo.configure(data=base64.b64encode(png))
            except Exception:
                pass

        self.frame_count += 1
        self.fps_frames += 1
        self.fps_accum += dt
        if self.fps_accum >= 0.5:
            self.fps = self.fps_frames / self.fps_accum
            self.fps_accum = 0.0
            self.fps_frames = 0

        if self.t - self.last_hud >= self.cfg.HUD_PERIOD:
            self.last_hud = self.t
            self._push_hud()

    def _loop(self):
        if not self.running:
            return
        now = time.perf_counter()
        if now - self.last_render >= self.refresh_min:
            try:
                self._frame_step(now)
            except Exception:
                traceback.print_exc()
        if self.root is not None:
            self.root.after(1, self._loop)

    def run(self):
        if self.root is None:
            print("tkinter unavailable; nothing to show.", flush=True)
            return
        self.root.after(30, self._loop)
        self.root.mainloop()
        if self.backend.ok:
            self.backend.shutdown()


def main():
    app = App()
    app.run()


if __name__ == "__main__":
    main()
