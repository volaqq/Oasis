# -*- coding: utf-8 -*-
"""
azure_eye.py — Gothic 3D Spherical ASCII Eye in an Azure palette.

Windows real-time renderer: NumPy uint8 compositing + Win32 GDI (ctypes)
CreateDIBSection + BitBlt into a Tkinter canvas (60 FPS cap). PNG/zlib
fallback encoder for non-Windows (never used on the Windows GDI path).

Grid: 168 x 74 = 12,432 ASCII glyphs, cell 6x8 (preset 1; keys 1/2/3).
Palette (blue only): Deep Midnight -> Deep Sapphire -> Electric Azure ->
Cyan -> Ice White. No red/crimson anywhere. No external assets, fonts or
images. Python 3.12/3.14; standard library + numpy + tkinter only.
"""

import base64
import ctypes
import math
import random
import struct
import sys
import time
import zlib

import numpy as np
import tkinter as tk

# ----------------------------------------------------------------------------- constants
GRID_W = 168
GRID_H = 74
CELL_W = 6
CELL_H = 8
CANVAS_W = GRID_W * CELL_W
CANVAS_H = GRID_H * CELL_H
TEX = 768
N_TONES = 5
N_RAMP = 22
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
FPS_CAP = 1.0 / 60.0
HUD_PERIOD = 0.5

PALETTE_BGRA = np.array([
    (22, 26, 34, 255),      # 0 Deep Midnight
    (74, 104, 158, 255),    # 1 Deep Sapphire
    (255, 186, 96, 255),    # 2 Electric Azure
    (255, 234, 176, 255),   # 3 Cyan
    (255, 250, 244, 255),   # 4 Ice White
], dtype=np.uint8)

TONE_EDGE = np.array([40, 92, 150, 204], dtype=np.uint8)

BAYER4 = np.array([
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
], dtype=np.float32) / 16.0

# ----------------------------------------------------------------------------- small maths
def _frand(a, b):
    return a + (b - a) * random.random()

def _smoothstep(edge0, edge1, x):
    x = (x - edge0) / (edge1 - edge0 + 1e-12)
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)

def _sstep_scalar(edge0, edge1, x):
    x = (x - edge0) / max(1e-12, edge1 - edge0)
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x * x * (3.0 - 2.0 * x)

def _hash_grid(n, seed):
    x = (np.arange(n, dtype=np.uint32) ^ np.uint32(seed)) * np.uint32(2654435761)
    x = (x >> 13) ^ x
    x = (x * np.uint32(1597334677)) & np.uint32(0xFFFFFFFF)
    x = (x >> 16) ^ x
    return (x.astype(np.float32) / 4294967295.0)

def value_noise_2d(w, h, freq, octaves, seed, warp=0.0):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    fx = xx / max(1.0, freq)
    fy = yy / max(1.0, freq)
    if warp > 0.0:
        fx = fx + warp * np.sin(fy * 5.3 + 1.7)
        fy = fy + warp * np.cos(fx * 4.9 + 2.3)
    total = np.zeros((h, w), dtype=np.float32)
    amp = 0.62
    f = 1.0
    rng = random.Random(seed)
    perm = _hash_grid(65536, rng.randint(1, 1 << 30)).reshape(256, 256)
    for _ in range(octaves):
        px = (fx * f).astype(np.int32)
        py_ = (fy * f).astype(np.int32)
        gx = (fx * f - px.astype(np.float32))
        gy = (fy * f - py_.astype(np.float32))
        p00 = perm[py_ % 256, px % 256]
        p10 = perm[py_ % 256, (px + 1) % 256]
        p01 = perm[(py_ + 1) % 256, px % 256]
        p11 = perm[(py_ + 1) % 256, (px + 1) % 256]
        ix0 = p00 + gx * (p10 - p00)
        ix1 = p01 + gx * (p11 - p01)
        total += (ix0 + gy * (ix1 - ix0)) * amp
        f *= 2.0
        amp *= 0.52
    lo = total.min()
    hi = total.max()
    total = (total - lo) / max(1e-9, hi - lo)
    return (total * 255.0).astype(np.uint8)

# ----------------------------------------------------------------------------- glyph atlas
N_RAMP = 22
CELL_W = 6
CELL_H = 8

def _ramp_bits(level):
    rng = random.Random(20261225 + level * 97)
    size = 35
    bits = np.zeros(size, dtype=np.uint8)
    if level == 0:
        return bits.reshape(7, 5)
    n_on = int(round(size * (level / (N_RAMP - 1))))
    if level >= N_RAMP - 1:
        n_on = size
    order = list(range(size))
    rng.shuffle(order)
    for k in order[: max(0, min(size, n_on))]:
        bits[k] = 1
    return bits.reshape(7, 5)

def _dir_bits(level, direction):
    base = _ramp_bits(level)
    out = base.copy()
    if direction == 0:
        out[:, 0] = 0
        out[:, 4] = 0
        out[0, :] = 0
        out[6, :] = 0
        out[2:5, 1:4] = base[2:5, 1:4]
        return out
    if direction == 1:
        out[:, 0] = 0
        out[:, 4] = 0
        out[0, :] = 0
        out[6, :] = 0
        out[1:6, 2] = base[1:6, 2]
        return out
    if direction == 2:
        d = np.zeros((7, 5), dtype=np.uint8)
        for r in range(7):
            c = 4 - r + 1
            if 1 <= c <= 3:
                d[r, c] = base[r, 2]
        return d
    d = np.zeros((7, 5), dtype=np.uint8)
    for r in range(7):
        c = r + 1
        if 1 <= c <= 3:
            d[r, c] = base[r, 2]
    return d

def build_glyph_atlas(cell_h=CELL_H, cell_w=CELL_W):
    atlas = np.zeros((5, N_RAMP, cell_h, cell_w), dtype=np.uint8)
    for level in range(N_RAMP):
        bits = _ramp_bits(level)
        for r in range(7):
            for c in range(5):
                if bits[r, c] and (r + 1 < cell_h) and (c + 1 < cell_w):
                    atlas[0, level, r + 1, c + 1] = 1
        for d in range(1, 5):
            db = _dir_bits(level, d - 1)
            for r in range(7):
                for c in range(5):
                    if db[r, c] and (r + 1 < cell_h) and (c + 1 < cell_w):
                        atlas[d, level, r + 1, c + 1] = 1
    ramp_levels = np.array([int(round(255.0 * i / (N_RAMP - 1))) for i in range(N_RAMP)],
                           dtype=np.uint8)
    return atlas, ramp_levels

# ----------------------------------------------------------------------------- textures
def build_iris_texture():
    w = h = TEX
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx = cy = (w - 1) / 2.0
    rad = np.sqrt(np.square((xx - cx) / (w / 2.0)) + np.square((yy - cy) / (h / 2.0)))
    ang = np.arctan2(yy - cy, xx - cx)
    base = value_noise_2d(w, h, 110.0, 4, 11, warp=0.018).astype(np.float32)
    fib = value_noise_2d(w, h, 64.0, 2, 23, warp=0.0).astype(np.float32)
    fibre = (np.cos(ang * 26.0 + fib * 0.28) * 0.5 + 0.5)
    fibre = fibre * (0.30 + 0.70 * (1.0 - np.clip(rad * 1.6, 0.0, 1.0)))
    core = (base * 0.55 + fibre * 95.0) / 1.55
    coll = np.clip(_smoothstep(0.40, 0.47, rad) - _smoothstep(0.54, 0.60, rad), 0.0, 1.0)
    coll_edge = (np.cos(ang * 37.0 + rad * 40.0) > 0.12).astype(np.float32)
    core = core + coll * (0.45 + 0.55 * coll_edge) * 58.0
    crypts = value_noise_2d(w, h, 52.0, 3, 71, warp=0.05)
    crypt_mask = ((crypts.astype(np.float32) < 62.0) & (rad > 0.30) & (rad < 0.62)).astype(np.float32)
    core = core - crypt_mask * 64.0
    furrow = np.cos(rad * 46.0 + ang * 3.0) * 0.5 + 0.5
    furrow = (furrow > 0.62).astype(np.float32) * np.clip(_smoothstep(0.22, 0.82, rad), 0.0, 1.0)
    core = core - furrow * 34.0
    limbal = _smoothstep(0.74, 0.84, rad) - _smoothstep(0.88, 0.96, rad)
    core = core - limbal * 70.0
    core = core * (0.78 + 0.22 * np.clip(rad * 1.2, 0.0, 1.0))
    return np.clip(core, 0.0, 255.0).astype(np.uint8)

def _draw_line(map8, x0, y0, x1, y1, value, radius=2):
    h, w = map8.shape
    steps = max(1, int(math.hypot(x1 - x0, y1 - y0)) + 1)
    rng = random.Random(int(x0 * 7.3 + y0 * 3.1 + x1 * 5.9) & 0xFFFFFFFF)
    for i in range(steps + 1):
        t = i / max(1, steps)
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t
        rr = max(0, radius + rng.randint(-1, 1))
        lox = int(max(0, x - rr))
        hix = int(min(w - 1, x + rr))
        loy = int(max(0, y - rr))
        hiy = int(min(h - 1, y + rr))
        for yy in range(loy, hiy + 1):
            row = map8[yy]
            for xx in range(lox, hix + 1):
                if (xx - x) ** 2 + (yy - y) ** 2 <= rr * rr + 0.25:
                    v = row[xx]
                    row[xx] = v - value if v > value else 0

def build_sclera_texture():
    w = h = TEX
    base = value_noise_2d(w, h, 140.0, 3, 41, warp=0.012).astype(np.float32)
    base = base * 0.8 + 46.0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx = cy = (w - 1) / 2.0
    rad = np.sqrt(np.square((xx - cx) / (w / 2.0)) + np.square((yy - cy) / (h / 2.0)))
    vign = np.clip(_smoothstep(0.55, 1.05, rad), 0.0, 1.0)
    base = base * (1.0 - 0.42 * vign)
    vessels = np.zeros((h, w), dtype=np.uint8)
    rng = random.Random(88021)
    for _ in range(rng.randint(40, 46)):
        vx = rng.uniform(0, w)
        vy = rng.uniform(0, h)
        segments = rng.randint(3, 7)
        for _ in range(segments):
            ang = rng.uniform(0, math.pi * 2)
            l = rng.uniform(34, 130)
            nx = min(max(0.0, vx + math.cos(ang) * l), w - 1.0)
            ny = min(max(0.0, vy + math.sin(ang) * l), h - 1.0)
            _draw_line(vessels, vx, vy, nx, ny, rng.randint(26, 52), radius=max(1, rng.randint(1, 3)))
            vx, vy = nx, ny
            if rng.random() < 0.34:
                ba = ang + rng.uniform(0.5, 1.4)
                bl = rng.uniform(18, 60)
                bx = min(max(0.0, vx + math.cos(ba) * bl), w - 1.0)
                by = min(max(0.0, vy + math.sin(ba) * bl), h - 1.0)
                _draw_line(vessels, vx, vy, bx, by, rng.randint(18, 36), radius=1)
                vx, vy = bx, by
    out = np.clip(base - vessels.astype(np.float32) * 0.9, 0.0, 255.0).astype(np.uint8)
    return out

# ----------------------------------------------------------------------------- engine
class AzureEyeEngine:
    def __init__(self, root):
        self.root = root
        self.t = 0.0
        self.yaw = 0.0
        self.pitch = 0.0
        self.pupil_scale = 1.0
        self.lid_open = 1.0
        self.threat = 0.0
        self.glitch = 0.0
        self.manual_overdrive = False
        self.cell_w = CELL_W
        self.cell_h = CELL_H
        self.grid_w = GRID_W
        self.grid_h = GRID_H
        self.canvas_w = CANVAS_W
        self.canvas_h = CANVAS_H
        self.fps = 60.0
        self.frames = 0
        self.last_render = 0.0
        self.last_hud = 0.0
        self.cursor_x = self.canvas_w // 2
        self.cursor_y = self.canvas_h // 2
        self.cursor_in_window = True
        self.saccade_until = 0.0
        self.saccade_target = (0.0, 0.0)
        self.blink_state = 0
        self.blink_t0 = 0.0
        self.blink_next_auto = time.monotonic() + _frand(3.0, 6.0)
        self.blink_manual = False
        self.gdi_ready = False
        self._cache_uv = None
        self._tk_img = None
        self.hwnd = None
        self.hbmp = None
        self.hdc_mem = None
        self.hdc_screen = None
        self.pv_bits = None
        self.dib_bytes = 0
        self.dib_w = 0
        self.dib_h = 0
        self.bmi = None
        random.seed(20261225)
        self.atlas, self.ramp_levels = build_glyph_atlas(self.cell_h, self.cell_w)
        self.atlas_color = np.zeros((5, N_RAMP, 4), dtype=np.uint8)
        for d in range(5):
            for lv in range(N_RAMP):
                band = int(np.searchsorted(TONE_EDGE, self.ramp_levels[lv], side="right"))
                self.atlas_color[d, lv] = PALETTE_BGRA[band]
        self.iris_tex = build_iris_texture()
        self.sclera_tex = build_sclera_texture()
        self._build_geometry_cache()
        self._build_background()
        self._build_glow_atlas()
        self._build_window()
        self._init_gdi()
        self.root.after(1, self.tick)

    # ---- static geometry cache (u/v metric, arch, nz, bayer, 4 grain frames) ----
    def _build_geometry_cache(self):
        gw, gh = self.grid_w, self.grid_h
        ch, cw = self.cell_h, self.cell_w
        j = np.arange(gw, dtype=np.float32)
        i = np.arange(gh, dtype=np.float32)
        jj, ii = np.meshgrid(j, i)
        self.jx = (jj + 0.5) * cw
        self.iy = (ii + 0.5) * ch
        self.cx_grid = gw * cw / 2.0
        self.cy_grid = gh * ch / 2.0
        self.rx_grid = gw * cw * 0.50
        self.ry_grid = gh * ch * 0.50
        self.u0 = (jj + 0.5) / gw
        self.v0 = (ii + 0.5) / gh
        self.nz = np.sqrt(np.maximum(
            1.0 - np.square((self.jx - self.cx_grid) / max(1.0, self.rx_grid))
                - np.square((self.iy - self.cy_grid) / max(1.0, self.ry_grid)), 0.0)).astype(np.float32)
        dxn = ((self.jx - self.cx_grid) / max(1.0, self.rx_grid * 0.92)).astype(np.float32)
        dxn = np.clip(dxn, -1.0, 1.0)
        self.arch = (self.cy_grid / ch - 0.5 - (
            np.sqrt(np.maximum(1.0 - dxn * dxn, 0.0)) * (self.ry_grid * 0.82 / ch))).astype(np.float32)
        self.arch_bot = (self.cy_grid / ch + 0.5 + (
            np.sqrt(np.maximum(1.0 - dxn * dxn, 0.0)) * (self.ry_grid * 0.50 / ch))).astype(np.float32)
        self.dxn = dxn
        ang = np.arctan2(self.iy - self.cy_grid, self.jx - self.cx_grid).astype(np.float32)
        ad = np.abs(np.cos(ang)) * (cw / max(1.0, ch))
        self.dir_map = np.where(ad > 0.66, np.int32(0), np.int32(1))
        diag = np.where(np.abs(np.sin(ang + 0.78)) > np.abs(np.sin(ang)), np.int32(2), np.int32(3))
        self.dir_map = np.where((ad > 0.32) & (ad <= 0.66), diag, self.dir_map)
        self.bayer = (BAYER4[np.arange(gh)[:, None] % 4, np.arange(gw)[None, :] % 4]).astype(np.float32)
        self.grain = []
        for k in range(4):
            g = (value_noise_2d(gw, gh, 33.0, 2, 300 + k, warp=0.0).astype(np.float32) - 128.0) / 2.0
            self.grain.append(g)
        self.spec_main = (self._ellipse_mask(0.34, 0.30, 0.10, 0.17) > 0.5)
        self.spec_second = (self._ellipse_mask(0.66, 0.62, 0.05, 0.08) > 0.5)
        rng = random.Random(404)
        self.lash_rows = np.array([rng.randint(0, 2) for _ in range(gw)], dtype=np.int32)
        self.lash_flip = np.array([rng.random() < 0.5 for _ in range(gw)], dtype=np.uint8)
        self.star_mask = np.zeros((gh, gw), dtype=bool)
        self.star_color = np.zeros((gh, gw, 4), dtype=np.uint8)
        self._scatter_stars(0.020, PALETTE_BGRA[3], 0)
        self._scatter_stars(0.008, PALETTE_BGRA[4], 1)
        self.bruise = np.zeros((gh, gw), dtype=np.float32)
        self._bruise_ellipse(0.12, 0.06, 0.14, 0.30, 46.0)
        self._bruise_ellipse(0.86, 0.10, 0.12, 0.26, 38.0)
        self._bruise_ellipse(0.08, 0.88, 0.16, 0.18, 42.0)
        self._bruise_ellipse(0.82, 0.90, 0.18, 0.22, 34.0)
        self._bruise_ellipse(0.50, 0.03, 0.30, 0.08, 30.0)

    def _ellipse_mask(self, fx, fy, rx, ry):
        m = (np.square((self.u0 - fx) / max(1e-9, rx)) +
             np.square((self.v0 - fy) / max(1e-9, ry))) <= 1.0
        return m.astype(np.float32)

    def _scatter_stars(self, density, bgra, kind):
        h, w = self.grid_h, self.grid_w
        n = int(h * w * density)
        rng = random.Random(1000 + kind * 777)
        for _ in range(n):
            r = rng.randint(0, h - 1)
            c = rng.randint(0, w - 1)
            b = max(0, min(255, int(bgra[0]) + rng.randint(-40, 40)))
            g = max(0, min(255, int(bgra[1]) + rng.randint(-30, 30)))
            rr = max(0, min(255, int(bgra[2]) + rng.randint(-30, 30)))
            self.star_mask[r, c] = True
            self.star_color[r, c] = np.array([b, g, rr, 255], dtype=np.uint8)

    def _bruise_ellipse(self, fx, fy, rx, ry, depth):
        m = (np.square((self.u0 - fx) / max(1e-9, rx)) +
             np.square((self.v0 - fy) / max(1e-9, ry))) <= 1.0
        self.bruise = np.maximum(self.bruise, m.astype(np.float32) * (depth / 255.0))

    def _build_background(self):
        ph, pw = self.canvas_h, self.canvas_w
        self.bg_bgra = np.zeros((ph, pw, 4), dtype=np.uint8)
        self.bg_bgra[:, :, 0] = 14
        self.bg_bgra[:, :, 1] = 17
        self.bg_bgra[:, :, 2] = 26
        self.bg_bgra[:, :, 3] = 255
        rng = random.Random(777)
        row_tint = np.array([rng.randint(-6, 6) for _ in range(ph)], dtype=np.int16).reshape(ph, 1)
        self.bg_bgra[:, :, 0] = np.clip(self.bg_bgra[:, :, 0].astype(np.int16) + row_tint, 0, 255).astype(np.uint8)
        self.bg_bgra[:, :, 1] = np.clip(self.bg_bgra[:, :, 1].astype(np.int16) + row_tint, 0, 255).astype(np.uint8)
        self.bg_bgra[:, :, 2] = np.clip(self.bg_bgra[:, :, 2].astype(np.int16) + row_tint * 2, 0, 255).astype(np.uint8)
        jj, ii = np.meshgrid(np.arange(pw, dtype=np.float32), np.arange(ph, dtype=np.float32))
        cx, cy = pw / 2.0, ph / 2.0
        rr = np.sqrt(np.square((jj - cx) / (pw * 0.5)) + np.square((ii - cy) / (ph * 0.5)))
        glow = np.clip(1.0 - rr, 0.0, 1.0)
        gb = np.clip((12.0 + glow * 26.0), 0, 255).astype(np.uint8)
        gg = np.clip((16.0 + glow * 30.0), 0, 255).astype(np.uint8)
        gr = np.clip((28.0 + glow * 46.0), 0, 255).astype(np.uint8)
        np.maximum(self.bg_bgra[:, :, 0], gb, out=self.bg_bgra[:, :, 0])
        np.maximum(self.bg_bgra[:, :, 1], gg, out=self.bg_bgra[:, :, 1])
        np.maximum(self.bg_bgra[:, :, 2], gr, out=self.bg_bgra[:, :, 2])
        self.bg_glow = glow

    def _build_glow_atlas(self):
        h, w = self.grid_h, self.grid_w
        j = np.arange(w, dtype=np.float32)
        i = np.arange(h, dtype=np.float32)
        jj, ii = np.meshgrid(j, i)
        dx = (jj + 0.5) / w - 0.5
        dy = (ii + 0.5) / h - 0.5
        rad = np.sqrt(np.maximum(dx * dx + dy * dy, 0.0))
        ring = np.clip(_smoothstep(0.42, 0.50, rad) - _smoothstep(0.62, 0.74, rad), 0.0, 1.0)
        self.glow_map = ring * 0.35

    # ---- window / input -------------------------------------------------
    def _build_window(self):
        self.root.title("azure_eyegigachat.py — Gothic 3D Spherical Ink ASCII (12,432 glyphs)")
        self.root.resizable(False, False)
        self.root.configure(bg="#0a0d18")
        self.canvas = tk.Canvas(self.root, width=self.canvas_w, height=self.canvas_h,
                                bg="#0a0d18", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.root.update_idletasks()
        sw = max(1, self.root.winfo_screenwidth())
        sh = max(1, self.root.winfo_screenheight())
        ww = self.canvas_w
        wh = self.canvas_h
        x = max(0, min((sw - ww) // 2, sw - ww - 16))
        y = max(0, min((sh - wh) // 2, sh - wh - 48))
        self.root.geometry("{}x{}+{}+{}".format(ww, wh, x, y))
        self.root.update_idletasks()
        self.root.bind("<Motion>", self._on_motion)
        self.root.bind("<Leave>", self._on_leave)
        self.root.bind("<Enter>", self._on_enter)
        self.root.bind("<KeyPress>", self._on_key)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        try:
            self.hwnd = int(self.canvas.winfo_id())
        except Exception:
            self.hwnd = None

    def _on_motion(self, ev):
        self.cursor_x = max(0, min(self.canvas_w, ev.x))
        self.cursor_y = max(0, min(self.canvas_h, ev.y))
        self.cursor_in_window = True

    def _on_leave(self, ev=None):
        self.cursor_in_window = False

    def _on_enter(self, ev=None):
        self.cursor_in_window = True

    def _on_key(self, ev):
        k = (ev.keysym or "").lower()
        if k == "escape":
            self._on_close()
        elif k == "space":
            self._start_blink(manual=True)
        elif k == "g":
            self.glitch = min(1.0, self.glitch + 0.9)
        elif k == "o":
            self.manual_overdrive = not self.manual_overdrive
        elif k == "1":
            self._apply_preset(6, 8)
        elif k == "2":
            self._apply_preset(8, 10)
        elif k == "3":
            self._apply_preset(4, 6)

    def _apply_preset(self, cw, ch):
        self.cell_w = max(1, cw)
        self.cell_h = max(1, ch)
        gw = self.canvas_w // self.cell_w
        gh = self.canvas_h // self.cell_h
        if gw < 4 or gh < 4:
            return
        self.grid_w = gw
        self.grid_h = gh
        self._cache_uv = None
        self.atlas, self.ramp_levels = build_glyph_atlas(self.cell_h, self.cell_w)
        self._build_geometry_cache()
        self._build_glow_atlas()
        self._resize_gdi()

    def _on_close(self):
        self._cleanup_gdi()
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---- GDI (Windows) ---------------------------------------------------
    def _init_gdi(self):
        if not (hasattr(ctypes, "windll") and sys.platform == "win32" and self.hwnd):
            self.gdi_ready = False
            return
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
        self._resize_gdi()
        self.gdi_ready = True

    def _resize_gdi(self):
        if not (hasattr(ctypes, "windll") and sys.platform == "win32"):
            return
        try:
            if self.hbmp is not None:
                ctypes.windll.gdi32.DeleteObject(ctypes.c_void_p(self.hbmp))
        except Exception:
            pass
        w, h = self.canvas_w, self.canvas_h
        self.dib_w, self.dib_h = w, h
        bmi = struct.pack("<IiiHHIIIIII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bmi = (ctypes.c_char * len(bmi)).from_buffer_copy(bmi)
        pv = ctypes.c_void_p()
        hdc = ctypes.windll.user32.GetDC(ctypes.c_void_p(self.hwnd))
        hbmp = ctypes.windll.gdi32.CreateDIBSection(
            ctypes.c_void_p(hdc), ctypes.cast(self.bmi, ctypes.c_void_p), ctypes.c_uint(DIB_RGB_COLORS),
            ctypes.byref(pv), ctypes.c_void_p(0), ctypes.c_uint(0))
        if not hbmp:
            self.gdi_ready = False
            return
        self.pv_bits = pv
        self.hbmp = hbmp
        self.hdc_screen = hdc
        self.hdc_mem = ctypes.windll.gdi32.CreateCompatibleDC(ctypes.c_void_p(hdc))
        ctypes.windll.gdi32.SelectObject(ctypes.c_void_p(self.hdc_mem), ctypes.c_void_p(hbmp))
        self.dib_bytes = w * h * 4

    def _blit_gdi(self, bgra):
        if not self.gdi_ready or self.pv_bits is None:
            return False
        try:
            src = np.ascontiguousarray(bgra).tobytes()
            ctypes.memmove(self.pv_bits, src, min(len(src), self.dib_bytes))
            ctypes.windll.gdi32.BitBlt(ctypes.c_void_p(self.hdc_screen), 0, 0,
                                       self.dib_w, self.dib_h, ctypes.c_void_p(self.hdc_mem),
                                       0, 0, SRCCOPY)
            return True
        except Exception:
            return False

    def _cleanup_gdi(self):
        try:
            if getattr(self, "hdc_mem", None) is not None:
                ctypes.windll.gdi32.DeleteDC(ctypes.c_void_p(self.hdc_mem))
        except Exception:
            pass
        try:
            if getattr(self, "hbmp", None) is not None:
                ctypes.windll.gdi32.DeleteObject(ctypes.c_void_p(self.hbmp))
        except Exception:
            pass
        try:
            if getattr(self, "hdc_screen", None) is not None:
                ctypes.windll.user32.ReleaseDC(ctypes.c_void_p(self.hwnd), ctypes.c_void_p(self.hdc_screen))
        except Exception:
            pass
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        self.gdi_ready = False

    # ---- input / state machine ------------------------------------------
    def _update_cursor_state(self, now):
        if self.cursor_in_window:
            fx = self.cursor_x / max(1.0, self.canvas_w)
            fy = self.cursor_y / max(1.0, self.canvas_h)
            ty = (fx - 0.5) * 0.78
            tp = (0.5 - fy) * 0.58
            dx = math.hypot(self.cursor_x - self.canvas_w / 2.0, self.cursor_y - self.canvas_h / 2.0)
            dmax = math.hypot(self.canvas_w / 2.0, self.canvas_h / 2.0)
            near = 1.0 - min(1.0, dx / max(1.0, dmax))
            self.pupil_scale = 0.92 + 0.50 * near
            self.saccade_until = 0.0
            self.glitch = max(0.0, self.glitch)
        else:
            if now >= self.saccade_until:
                self.saccade_until = now + _frand(0.9, 2.2)
                self.saccade_target = (_frand(-0.34, 0.34), _frand(-0.26, 0.26))
            ty, tp = self.saccade_target
            self.pupil_scale = 0.92
        self.yaw += (ty - self.yaw) * 0.16
        self.pitch += (tp - self.pitch) * 0.16
        if self.manual_overdrive:
            self.pupil_scale = max(self.pupil_scale, 1.36)
        ps = max(0.48, self.pupil_scale)
        if ps > 1.05:
            self.glitch = max(self.glitch, 0.10 + 0.25 * random.random())
        self.glitch = max(0.0, self.glitch * 0.86)
        self.threat = min(1.0, self.threat * 0.94 + (0.06 if ps > 1.20 else 0.0))

    def _start_blink(self, manual=False):
        self.blink_state = 1
        self.blink_t0 = time.monotonic()
        self.blink_manual = manual

    def _update_blink(self, now):
        base = 0.86
        if self.blink_state == 0:
            if now >= self.blink_next_auto:
                self.blink_state = 1
                self.blink_t0 = now
        if self.blink_state == 1:
            el = now - self.blink_t0
            self.lid_open = float(np.clip(base * (1.0 - _sstep_scalar(0.0, 0.09, el)), 0.02, 0.88))
            if el > 0.09:
                self.blink_state = 2
                self.blink_t0 = now
        elif self.blink_state == 2:
            el = now - self.blink_t0
            self.lid_open = float(np.clip(base * _sstep_scalar(0.0, 0.16, el), 0.02, 0.88))
            if el >= 0.16:
                self.blink_state = 0
                self.blink_next_auto = now + _frand(3.0, 6.0)
            self.blink_manual = False

    # ---- per-frame compositing (uint8 / fast NumPy only) ------------------
    def render(self, now):
        t = now
        ps = max(0.48, self.pupil_scale)
        pupil_r = 0.36 * ps
        warp_cone = 0.28
        rad_warped_factor = 1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52
        gh, gw = self.grid_h, self.grid_w
        ch, cw = self.cell_h, self.cell_w
        ph, pw = self.canvas_h, self.canvas_w

        if self.glitch == 0.0 and self._cache_uv is not None:
            u_samp, v_samp, rad_px = self._cache_uv
        else:
            cx_s = self.cx_grid / cw + self.yaw * 0.26
            cy_s = self.cy_grid / ch + self.pitch * 0.26
            dxx = (self.jx / cw - cx_s) / max(1.0, gw * 0.01)
            dyy = (self.iy / ch - cy_s) / max(1.0, gh * 0.01)
            rad_px = np.sqrt(np.maximum(dxx * dxx + dyy * dyy, 0.0)).astype(np.float32)
            ang = np.arctan2(dyy, dxx).astype(np.float32)
            rw = rad_px * rad_warped_factor
            u_samp = 0.50 + np.cos(ang) * rw
            v_samp = 0.50 + np.sin(ang) * rw
            self._cache_uv = (u_samp, v_samp, rad_px)
        u_samp = np.clip(u_samp, 0.0, 1.0)
        v_samp = np.clip(v_samp, 0.0, 1.0)
        tx = np.clip((u_samp * (TEX - 1)).astype(np.int32), 0, TEX - 1)
        ty = np.clip((v_samp * (TEX - 1)).astype(np.int32), 0, TEX - 1)
        rad = rad_px

        iris = self.iris_tex[ty, tx].astype(np.float32)
        sclera = self.sclera_tex[ty, tx].astype(np.float32)
        iris_zone = (rad > 0.06) & (rad <= 0.86)
        pupil_zone = rad <= min(0.50, pupil_r)
        lum = np.where(iris_zone, iris, sclera)
        lum[pupil_zone] = 9.0

        collar = (rad > 0.38) & (rad < 0.58)
        lum = np.where(collar, lum + 22.0, lum)

        hl = (self.spec_main + self.spec_second) > 0.5
        lum = np.where(hl & iris_zone, 255.0, lum)

        lid_rows = np.clip(np.round(self.arch - (1.0 - self.lid_open) * 4.6).astype(np.int32), 0, gh - 1)
        rows = np.arange(gh, dtype=np.int32)[:, None]
        lid_line = rows == lid_rows[None, :]
        lid_shadow = ((rows >= lid_rows[None, :] + 1) & (rows <= lid_rows[None, :] + 2))
        lum = np.where(lid_line, np.minimum(lum, 30.0), lum)
        lum = np.where(lid_shadow, np.maximum(lum - 38.0, 0.0), lum)
        lash_rows = np.clip(lid_rows[None, :] - 1 - self.lash_rows[None, :], 0, gh - 1)
        lash_mask = (rows == lash_rows)
        flip = self.lash_flip.astype(np.int32)[None, :]
        self.dir_map = np.where(lash_mask, np.where(flip == 1, 3, 2), self.dir_map)
        lum = np.where(lash_mask, np.minimum(lum, 14.0), lum)

        bot_rows = np.clip(np.round(self.arch_bot - self.lid_open * 2.2).astype(np.int32), 0, gh - 1)
        wet_mask = rows == bot_rows[None, :]
        lum = np.where(wet_mask, np.minimum(lum + 34.0, 255.0), lum)
        self.dir_map = np.where(wet_mask, 0, self.dir_map)

        grain_frame = self.grain[int(t * 6.0) % 4]
        star_tw = np.clip((grain_frame + 128.0) / 1.6, 0.0, 255.0)
        outside = rad > 0.96
        lum = np.where(self.star_mask & outside, star_tw, lum)
        lum = np.maximum(lum - self.bruise * 70.0 * (rad > 0.90).astype(np.float32), 0.0)

        glow_cells = (self.glow_map > 0.12) & iris_zone
        glow_add = (self.glow_map * 2.4).astype(np.float32)
        lum = lum + glow_add * (rad <= 0.96).astype(np.float32)

        dithered = np.clip(lum + (self.bayer - 0.5) * 10.0, 0.0, 255.0).astype(np.uint8)

        idx = np.clip(np.searchsorted(self.ramp_levels, dithered, side="right") - 1, 0, N_RAMP - 1)
        if self.glitch > 0.0:
            shifts = (np.sin(t * 9.0 + np.arange(gh)[:, None] * 0.31) * self.glitch * 7.0).astype(np.int32)
            idx = np.take(idx, (np.arange(gw)[None, :] + shifts) % gw, axis=1)
            self.dir_map = np.take(self.dir_map, (np.arange(gw)[None, :] + (shifts * 0)) % gw, axis=1)

        glyph_big = self.atlas[self.dir_map.ravel(), idx.ravel()].reshape(gh, gw, ch, cw)
        glyph_big = np.ascontiguousarray(glyph_big.transpose(0, 2, 1, 3)).reshape(ph, pw)
        glyph_mask = glyph_big.astype(bool)

        tone_band = np.clip(np.searchsorted(TONE_EDGE, dithered, side="right"), 0, N_TONES - 1)
        tone_big = np.repeat(np.repeat(tone_band, ch, axis=0), cw, axis=1)
        out_px = PALETTE_BGRA[tone_big].reshape(ph, pw, 4)
        out = self.bg_bgra.copy()
        np.copyto(out, out_px, where=glyph_mask[..., None])

        star_big = np.repeat(np.repeat(self.star_mask.astype(np.uint8), ch, axis=0), cw, axis=1).astype(bool)
        star_px = np.repeat(np.repeat(self.star_color, ch, axis=0), cw, axis=1)
        np.copyto(out, star_px, where=star_big[..., None] & outside.repeat(ch, 0).repeat(cw, 1)[..., None])

        if ps > 1.05 or self.glitch > 0.0:
            shift = 1 if ps > 1.05 else max(1, int(self.glitch * 3))
            b = out[:, :, 0].copy()
            r = out[:, :, 2].copy()
            out[shift:, :, 0] = b[:-shift]
            out[:-shift, :, 2] = r[shift:]
        return np.ascontiguousarray(out)

    # ---- non-Windows PNG fallback (zlib + struct only) -------------------
    def _png_fallback(self, bgra):
        try:
            if self._tk_img is None:
                self._tk_img = tk.PhotoImage(width=self.canvas_w, height=self.canvas_h)
                self.canvas.create_image(0, 0, image=self._tk_img, anchor="nw")
            rgb = np.ascontiguousarray(bgra[:, :, :3][:, :, ::-1]).tobytes()
            self._tk_img.configure(data=_encode_png(self.canvas_w, self.canvas_h, rgb))
        except Exception:
            pass

    @staticmethod
    def _png_chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    # ---- main loop --------------------------------------------------------
    def tick(self):
        try:
            now = time.monotonic()
            self._update_cursor_state(now)
            self._update_blink(now)
            if now - self.last_render >= FPS_CAP:
                bgra = self.render(now)
                if not self._blit_gdi(bgra):
                    self._png_fallback(bgra)
                self.frames += 1
                dt = now - self.last_render if self.last_render > 0 else 0.0166
                self.fps = 0.9 * self.fps + 0.1 / max(1e-9, dt)
                self.last_render = now
            self._hud(now)
            self.root.after(1, self.tick)
        except Exception:
            try:
                self.root.after(1, self.tick)
            except Exception:
                pass

    def _hud(self, now):
        if now - self.last_hud < HUD_PERIOD:
            return
        self.last_hud = now
        fps = self.fps
        mx, my = self.cursor_x, self.cursor_y
        ov = " [OVERDRIVE]" if max(0.48, self.pupil_scale) > 1.05 or self.manual_overdrive else ""
        sys.stdout.write("[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII (12,432 glyphs)\n")
        sys.stdout.write("[SHADER] Gothic 3-Tone Blue Xerox Ramp | {:.1f} FPS | Cursor Hook: ON\n".format(fps))
        sys.stdout.write("[MOUSE] x={:04d} y={:04d} | yaw={:+.2f} pitch={:+.2f} | pupil={:.2f}{} | {:.1f} FPS\n"
                         .format(int(mx), int(my), self.yaw, self.pitch, self.pupil_scale, ov, fps))
        sys.stdout.flush()

def _encode_png(w, h, rgb):
    raw = b""
    stride = w * 3
    for y in range(h):
        raw += b"\x00" + rgb[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + AzureEyeEngine._png_chunk(b"IHDR", ihdr) + \
        AzureEyeEngine._png_chunk(b"IDAT", zlib.compress(raw, 6)) + AzureEyeEngine._png_chunk(b"IEND", b"")
    return base64.b64encode(png).decode("ascii")

def main():
    root = tk.Tk()
    app = AzureEyeEngine(root)
    try:
        root.mainloop()
    finally:
        try:
            app._cleanup_gdi()
        except Exception:
            pass

if __name__ == "__main__":
    main()
