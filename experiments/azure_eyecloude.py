#!/usr/bin/env python3
"""azure_eye_max.py - ASCII-глаз максимальной детализации (до 336x148 = 49 728 глифов).

Глиф подбирается по ФОРМЕ: 2x3 под-сэмпла на ячейку (эффективно 672x444 точек).
Мышь - взгляд и зрачок, Space - моргнуть, G - глитч, O - OVERDRIVE,
1/2/3 - MAX / HIGH / LITE, Esc - выход.
"""
import base64
import contextlib
import ctypes
import math
import random
import struct
import sys
import time
import tkinter as tk
import zlib
from types import SimpleNamespace

import numpy as np

CW, CH = 4, 6                                   # ячейка: глиф 3x5 + 1 px паддинга
PRESETS = {1: (336, 148), 2: (280, 124), 3: (224, 98)}
FRAME_DT = 1.0 / 60.0
TEX = 768
BALL_R = 1.72
IRIS_R = 0.66
SIN_IRIS = IRIS_R / BALL_R
CORNER = 1.60
LEVELS = 32
SKIN_Q, SKIN_H = 256, 0.75
IS_WINDOWS = hasattr(ctypes, "windll")

# рампы: azure / ice steel / indigo; везде R <= G <= B (красного нет)
RAMP_X = (0.0, 0.25, 0.5, 0.75, 1.0)
INKS = (
    ((5, 14, 52), (10, 46, 132), (0, 127, 255), (74, 220, 255), (234, 250, 255)),
    ((9, 18, 42), (30, 52, 98), (78, 116, 170), (150, 190, 232), (234, 247, 255)),
    ((8, 10, 46), (18, 28, 108), (34, 58, 172), (66, 118, 226), (188, 220, 255)),
)
BLOOM = ((0, 0, 0), (0, 2, 13), (0, 7, 30), (1, 16, 54))

# шрифт 3x5: каждая цифра - строка из 3 бит
FONT = dict(zip(
    " .,'`\"^-_~:;!|/\\()[]<>=+*ilvxzcosaeL7JTYVUunr#%&8@0OXZHMWBN$kd",
    ("00000 00002 00024 22000 42000 55000 25000 00700 00007 03600 02020 02024 22202 22222 "
     "11244 44211 24442 21112 64446 31113 12421 42124 07070 02720 05250 20222 62227 00552 "
     "00525 07247 03443 02552 03636 06357 02743 44447 71222 11152 72222 55222 55552 55557 "
     "00557 00655 00644 57575 51245 25253 75757 77747 75557 25552 55255 71247 55755 57755 "
     "55775 65656 65555 36236 45655 11353").split()))
GLYPHS = list(FONT)
NG = len(GLYPHS)


def smoothstep(a, b, x):
    k = np.clip((x - a) / (b - a), 0.0, 1.0)
    return k * k * (3.0 - 2.0 * k)


def gauss(x, s):
    return np.exp(-(x / s) ** 2)


def box_blur(a, k):
    pad = k // 2
    for axis in (0, 1):
        widths = [(0, 0), (0, 0)]
        widths[axis] = (pad + 1, pad)
        c = np.cumsum(np.pad(a, widths, mode="edge"), axis=axis, dtype=np.float64)
        n = a.shape[axis]
        a = ((c.take(range(k, k + n), axis) - c.take(range(n), axis)) / k).astype(np.float32)
    return a


class ValueNoise:
    def __init__(self, seed):
        self.table = np.random.default_rng(seed).random((256, 256), dtype=np.float32)

    def __call__(self, x, y):
        x0, y0 = np.floor(x), np.floor(y)
        fx, fy = x - x0, y - y0
        fx = fx * fx * (3.0 - 2.0 * fx)
        fy = fy * fy * (3.0 - 2.0 * fy)
        xi, yi = x0.astype(np.int32) & 255, y0.astype(np.int32) & 255
        xj, yj = (xi + 1) & 255, (yi + 1) & 255
        t = self.table
        top = t[yi, xi] + (t[yi, xj] - t[yi, xi]) * fx
        bot = t[yj, xi] + (t[yj, xj] - t[yj, xi]) * fx
        return top + (bot - top) * fy

    def fbm(self, x, y, octaves=4):
        total, amp, norm = 0.0, 0.5, 0.0
        for _ in range(octaves):
            total = total + amp * self(x, y)
            norm += amp
            amp *= 0.5
            x, y = x * 2.03 + 17.1, y * 2.03 + 9.7
        return total / norm


# ---------------- ТЕКСТУРА РАДУЖКИ ----------------
def make_iris(n, rng):
    ax = np.linspace(-1.0, 1.0, TEX, dtype=np.float32)
    x, y = np.meshgrid(ax, ax)
    r0 = np.hypot(x, y)
    wx = n.fbm(x * 3 + 5, y * 3 + 1) - 0.5
    wy = n.fbm(x * 3 + 11, y * 3 + 7) - 0.5
    fine_w = n.fbm(x * 11 + 3, y * 11 + 9, 3) - 0.5
    px, py = x + 0.07 * wx, y + 0.07 * wy                    # доменное искажение
    r = np.hypot(px, py)
    a = np.arctan2(py, px) + 0.10 * wx + 0.07 * fine_w
    ca, sa = np.cos(a), np.sin(a)

    def strands(freq, drift, twist, off, sharp):
        ang = a + twist * (r - 0.6)
        v = n(np.cos(ang) * freq + r * drift + off, np.sin(ang) * freq + r * drift + off * 1.7)
        return (1.0 - np.abs(2.0 * v - 1.0)) ** sharp

    sector = n(ca * 3 + r * 1.5 + 60, sa * 3 + r * 1.5 + 60)
    lum = np.interp(r, (0, .3, .5, .62, .8, .92, 1), (.32, .46, .52, .40, .30, .22, .08))
    lum = lum.astype(np.float32) * (0.40 + 1.05 * sector)
    env = smoothstep(0.98, 0.80, r)
    fine = strands(40, 2.6, 0.0, 71, 3)
    lum += env * (0.36 * strands(13, 0.8, 0.0, 3, 4)
                  + 0.32 * np.maximum(strands(21, 1.4, 0.55, 29, 7), strands(21, 1.4, -0.55, 47, 7))
                  + 0.30 * (fine - 0.5))
    # двойная зубчатая колларетка
    zig = np.abs((a * (19 / (2 * np.pi))) % 1.0 - 0.5) * 2.0
    rc = 0.52 + 0.06 * (zig - 0.5) + 0.13 * (n(ca * 6 + 40, sa * 6 + 40) - 0.5)
    lum *= 1.0 - 0.60 * gauss(r - rc + 0.040, 0.018)
    lum += 0.52 * gauss(r - rc, 0.015) + 0.30 * gauss(r - rc - 0.055, 0.008) * (fine > 0.4)
    # крипты Фукса: миндалевидные лакуны со светлой кромкой
    step = 2.0 / (TEX - 1)
    for _ in range(95):
        th, rho = rng.uniform(0, 2 * np.pi), rng.uniform(0.56, 0.83)
        al = rng.uniform(0.022, 0.095)
        aw = al * rng.uniform(0.20, 0.40)
        cx, cy = rho * math.cos(th), rho * math.sin(th)
        half = al * 1.7 + 0.04
        box = (slice(max(0, int((cy - half + 1) / step)), int((cy + half + 1) / step) + 1),
               slice(max(0, int((cx - half + 1) / step)), int((cx + half + 1) / step) + 1))
        ex, ey = px[box] - cx, py[box] - cy
        along = ex * math.cos(th) + ey * math.sin(th)
        across = -ex * math.sin(th) + ey * math.cos(th)
        d = (np.abs(along / al) ** 1.5 + np.abs(across / aw) ** 1.5) ** (1 / 1.5)
        hole = smoothstep(1.15, 0.65, d)
        lum[box] = lum[box] * (1.0 - 0.86 * hole) + 0.32 * gauss(d - 1.30, 0.24) * (1.0 - hole)
    # прерывистые борозды сокращения
    for rr, width in ((0.70, 0.006), (0.79, 0.008), (0.865, 0.006)):
        gate = smoothstep(0.38, 0.58, n(ca * 7 + rr * 90, sa * 7 + rr * 90))
        wob = r + 0.011 * np.sin(a * 29) - rr
        lum *= 1.0 - 0.62 * gauss(wob, width) * gate
        lum += 0.18 * gauss(wob - 0.018, width) * gate
    # узелки Вёльфлина и пигментные веснушки
    for count, lo, hi, smin, smax, val in ((110, .80, .88, .005, .011, .55),
                                           (60, .42, .80, .006, .022, -.45)):
        for _ in range(count):
            th, rho, s = rng.uniform(0, 2 * np.pi), rng.uniform(lo, hi), rng.uniform(smin, smax)
            cx, cy = rho * math.cos(th), rho * math.sin(th)
            box = (slice(int((cy - 3 * s + 1) / step), int((cy + 3 * s + 1) / step) + 1),
                   slice(int((cx - 3 * s + 1) / step), int((cx + 3 * s + 1) / step) + 1))
            lum[box] += val * gauss(np.hypot(x[box] - cx, y[box] - cy), s)
    lum *= 0.82 + 0.36 * n(x * 75, y * 75)
    # лимбальное кольцо и внутренняя тень
    lum *= 1.0 - 0.90 * smoothstep(0.855, 0.975, r0)
    lum += 0.16 * gauss(r0 - 0.90, 0.009) * (fine > 0.55)
    lum *= 0.55 + 0.45 * smoothstep(0.22, 0.46, r0)
    lum = box_blur(np.clip((lum - 0.07) * 1.22, 0.0, 1.0), 3)
    rgb = [np.interp(lum, RAMP_X, [s[c] for s in INKS[0]]) for c in range(3)]
    ref_lum = (0.30 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]) / 255.0
    tex = np.clip(ref_lum ** 0.75 * 1.08, 0.0, 1.0).astype(np.float32)

    ang = np.arctan2(y, x)
    bead = smoothstep(0.25, 0.85, 0.5 + 0.5 * np.cos(ang * 58 + 5 * wx)).astype(np.float32)
    ripple = n(np.cos(ang) * 11 + 90, np.sin(ang) * 11 + 90).astype(np.float32)
    return tex.ravel(), bead.ravel(), ripple.ravel()


# ---------------- ТЕКСТУРА СКЛЕРЫ: ветвящиеся сосуды ----------------
def make_sclera(n, seed):
    rnd = random.Random(seed)
    ax = np.linspace(-1.0, 1.0, TEX, dtype=np.float32)
    x, y = np.meshgrid(ax, ax)
    ves = np.zeros((TEX, TEX), np.float32)
    kernels = {}

    def stamp(cx, cy, width):
        key = max(1, int(width * 4))
        if key not in kernels:
            w = key / 4
            reach = int(w) + 1
            gy, gx = np.mgrid[-reach:reach + 1, -reach:reach + 1]
            strength = min(1.0, 0.45 + w / 6.0)
            kernels[key] = (np.clip(w + 0.5 - np.hypot(gx, gy), 0, 1) * strength).astype(np.float32)
        k = kernels[key]
        reach = k.shape[0] // 2
        ix, iy = int(cx), int(cy)
        if reach <= ix < TEX - reach and reach <= iy < TEX - reach:
            view = ves[iy - reach:iy + reach + 1, ix - reach:ix + reach + 1]
            np.maximum(view, k, out=view)

    stack = []
    for i in range(38):
        side = 1 if i % 2 else -1
        sx = TEX * (0.5 + side * rnd.uniform(0.30, 0.48))
        sy = TEX * (0.5 + rnd.uniform(-0.28, 0.28))
        heading = math.atan2(TEX / 2 - sy, TEX / 2 - sx) + rnd.uniform(-0.8, 0.8)
        stack.append((sx, sy, heading, rnd.uniform(1.4, 4.8), rnd.randint(50, 130)))
    while stack:
        cx, cy, heading, width, steps = stack.pop()
        for _ in range(steps):
            heading += rnd.gauss(0.0, 0.24)
            cx += math.cos(heading) * 1.8
            cy += math.sin(heading) * 1.8
            width *= 0.989
            stamp(cx, cy, width)
            if width > 0.8 and rnd.random() < 0.055:
                turn = rnd.choice((-1, 1)) * rnd.uniform(0.5, 1.2)
                stack.append((cx, cy, heading + turn, width * 0.62, steps // 2))
            if width < 0.45:
                break

    wx = n.fbm(x * 4 + 2, y * 4 + 8) - 0.5
    wy = n.fbm(x * 4 + 19, y * 4 + 23) - 0.5
    cap = n.fbm(x * 8 + wx * 2, y * 12 + wy * 2, 3)
    cap = (1.0 - np.abs(2.0 * cap - 1.0)) ** 18 * smoothstep(0.15, 0.65, np.abs(x))
    ves = np.maximum(box_blur(ves, 3), 0.55 * cap)
    lum = 0.84 + 0.34 * (n.fbm(x * 8, y * 8) - 0.5) + 0.12 * (n(x * 90, y * 90) - 0.5)
    lum *= 1.0 - 0.70 * smoothstep(0.40, 1.05, np.hypot(x * 1.05, y * 1.35))   # виньетка
    lum *= 1.0 - 0.82 * ves
    return np.clip(lum, 0, 1).astype(np.float32).ravel(), ves.astype(np.float32).ravel()


# ---------------- ГЛИФЫ: таблица «форма 2x3 -> символ» и цветные тайлы ----------------
def build_glyph_tables():
    bits = np.array([[[(int(row) >> (2 - i)) & 1 for i in range(3)] for row in FONT[c]]
                     for c in GLYPHS], np.float32)
    wx = np.array(((1, .5, 0), (0, .5, 1)), np.float32)
    wy = np.array(((1, 2 / 3, 0, 0, 0), (0, 1 / 3, 1, 1 / 3, 0), (0, 0, 0, 2 / 3, 1)), np.float32)
    cov = (np.einsum("ry,gyx,cx->grc", wy, bits, wx) / 2.5).reshape(NG, 6)
    cov = np.clip(cov / 0.90, 0, 1).astype(np.float32)
    digits = (np.arange(4096)[:, None] >> (2 * np.arange(6))) & 3
    want = np.array((0.0, 0.30, 0.62, 1.0), np.float32)[digits]
    cost = ((want[:, None, :] - cov[None]) ** 2).sum(-1)
    cost += 2.0 * (want.mean(1)[:, None] - cov.mean(1)[None]) ** 2
    shape_lut = cost.argmin(1).astype(np.int32)

    mask = np.zeros((NG, CH, CW), bool)
    mask[:, :5, :3] = bits > 0.5
    near = np.zeros_like(mask)
    near[:, 1:] |= mask[:, :-1]
    near[:, :-1] |= mask[:, 1:]
    near[:, :, 1:] |= mask[:, :, :-1]
    near[:, :, :-1] |= mask[:, :, 1:]
    halo = near & ~mask
    x = np.linspace(0, 1, LEVELS)
    colors = np.concatenate([np.stack([np.interp(x, RAMP_X, [s[c] for s in ink])
                                       for c in range(3)], 1) for ink in INKS]).astype(np.float32)
    nc, nb = len(colors), len(BLOOM)
    tiles = np.empty((nc, NG, nb, CH, CW, 3), np.float32)
    tiles[:] = np.array(BLOOM, np.float32)[None, None, :, None, None, :]     # свечение под глифом
    soft = (colors * 0.24)[:, None, None, None, None, :]                     # ореол штриха
    tiles = np.where(halo[None, :, None, :, :, None], np.maximum(tiles, soft), tiles)
    tiles = np.where(mask[None, :, None, :, :, None], colors[:, None, None, None, None, :], tiles)
    t = tiles.astype(np.uint32)
    packed = 0xFF000000 | (t[..., 0] << 16) | (t[..., 1] << 8) | t[..., 2]    # BGRA в памяти
    packed = packed.astype(np.uint32).reshape(-1, CH, CW)
    # одна строка тайла = 4 пикселя = 16 байт = один complex128: очень быстрый take
    rows = [np.ascontiguousarray(packed[:, k]).view(np.complex128).ravel() for k in range(CH)]
    return shape_lut, rows


class EyeRenderer:
    def __init__(self, seed=7):
        self.noise = ValueNoise(seed)
        self.rng = np.random.default_rng(seed + 1)
        self.iris, self.bead, self.ripple = make_iris(self.noise, self.rng)
        self.sclera, self.vessel = make_sclera(self.noise, seed + 2)
        self.shape_lut, self.tile_rows = build_glyph_tables()
        self.upper = self._make_lashes(170, 0.30, 1.46, 1.0, clumps=34, thick=0.45)
        self.lower = self._make_lashes(96, 0.12, 1.34, 0.70, clumps=30, thick=0.20)
        self.geo = {p: self._build_geometry(*size) for p, size in PRESETS.items()}
        self.preset = 1

    def _make_lashes(self, count, length, spread, bright, clumps, thick, samples=80):
        rng = self.rng
        x0 = np.sort(np.linspace(-spread, spread, count) + rng.uniform(-0.02, 0.02, count))
        centers = np.linspace(-spread, spread, clumps)
        group = np.abs(x0[:, None] - centers[None, :]).argmin(1)
        ln = (length * rng.uniform(0.45, 1.3, count)
              * (0.50 + 0.50 * np.clip(1 - (x0 / CORNER) ** 2, 0, 1)))
        lean = 0.58 * x0 * ln + rng.uniform(-0.035, 0.035, count)
        pull = (centers[group] - x0) * 0.75                     # кончики слипаются в пучки
        tip_x, tip_y = lean + pull, ln
        mid_x, mid_y = lean * 0.20, ln * 0.80
        s = np.linspace(0, 1, samples)
        a, b = 2 * (1 - s) * s, s * s
        return SimpleNamespace(
            x0=x0.astype(np.float32),
            dx=(mid_x[:, None] * a + tip_x[:, None] * b).astype(np.float32),
            dy=(mid_y[:, None] * a + tip_y[:, None] * b).astype(np.float32),
            val=np.broadcast_to((bright * (0.92 - 0.62 * s)).astype(np.float32), (count, samples)),
            thick=np.broadcast_to(s < thick, (count, samples)))

    # ---------------- КЭШ ГЕОМЕТРИИ ----------------
    def _build_geometry(self, cols, rows):
        n, rng = self.noise, self.rng
        g = SimpleNamespace(cols=cols, rows=rows, W=cols * CW, H=rows * CH,
                            sw=cols * 2, sh=rows * 3)
        unit = min(g.H / 2, g.W / 2 / 1.70)
        g.d = 2.0 / unit                          # под-сэмпл 2x2 px: метрика X = Y
        g.u1 = ((np.arange(g.sw) + 0.5 - g.sw / 2) * g.d).astype(np.float32)
        g.v1 = ((np.arange(g.sh) + 0.5 - g.sh / 2) * g.d).astype(np.float32)
        g.u, g.v = np.meshgrid(g.u1, g.v1)
        nx, ny = g.u / BALL_R, g.v / BALL_R
        norm = np.maximum(1.0, np.hypot(nx, ny))
        g.nx, g.ny = (nx / norm).astype(np.float32), (ny / norm).astype(np.float32)
        g.nz = np.sqrt(np.clip(1.0 - g.nx ** 2 - g.ny ** 2, 0, 1))
        g.shade = (0.90 * (0.50 + 0.55 * g.nz ** 1.6)).astype(np.float32)
        g.arch = np.clip(1.0 - (g.u1 / CORNER) ** 2, 0, 1).astype(np.float32)
        g.col = np.arange(g.sw, dtype=np.int32)[None, :]

        # кожа век в «координатах века»: складки растягиваются вместе с ним
        d, uu = np.meshgrid(np.linspace(0, SKIN_H, SKIN_Q, dtype=np.float32), g.u1)
        d, uu = d.T, uu.T
        arch = np.clip(1.0 - (uu / CORNER) ** 2, 0, 1)
        fade = smoothstep(0.62, 0.06, d) * smoothstep(1.95, 1.15, np.abs(uu))
        pores = smoothstep(0.48, 0.78, n.fbm(uu * 17 + 4, d * 38))
        wr = n.fbm(uu * 4.5 + 33, d * 30 + n(uu * 6, d * 6) * 2.5, 3)
        wr = (1.0 - np.abs(2.0 * wr - 1.0)) ** 9
        h = 0.07 + 0.19 * arch ** 0.6
        bulge = np.sin(np.pi * np.clip(d / h, 0, 1))
        up = fade * (0.05 + 0.26 * bulge * (0.35 + 0.9 * n.fbm(uu * 6, d * 14))
                     + 0.16 * pores + 0.26 * wr)
        up *= 1.0 - 0.85 * gauss(d - h + 0.017, 0.012)
        up += 0.52 * gauss(d - h - 0.004, 0.007) * smoothstep(0.02, 0.3, arch)
        up += (0.30 * gauss(d - h * 1.28 - 0.025, 0.006)
               * smoothstep(0.35, 0.6, n(uu * 3 + 7, d))) * arch
        up += 0.78 * gauss(d - 0.012, 0.009) + 0.50 * gauss(d - 0.062, 0.010)
        up *= 1.0 - 0.75 * gauss(d - 0.036, 0.011)
        up *= smoothstep(1.85, 1.50, np.abs(uu)) * 0.75 + 0.25
        h2 = 0.07 + 0.11 * arch
        low = fade * (0.04 + 0.13 * pores + 0.20 * wr + 0.10 * gauss(d - 0.08, 0.05))
        low *= 1.0 - 0.6 * gauss(d - h2, 0.016)
        low += 0.30 * gauss(d - h2 - 0.022, 0.008) * arch + 0.19 * gauss(d - h2 * 1.9, 0.007) * arch
        wet = (d < 0.020) & (np.abs(uu) < CORNER)
        low = np.where(wet, 0.55 + 0.45 * n(uu * 42, d * 9) ** 2, low)
        low += 0.55 * gauss(d - 0.046, 0.008) * smoothstep(1.75, 1.45, np.abs(uu))
        g.skin = np.clip(np.concatenate([up, low]), 0, 1).astype(np.float32).ravel()

        dust = (rng.random(g.u.shape) > 0.975) * rng.uniform(0.10, 0.34, g.u.shape)
        g.dust = (dust * smoothstep(2.1, 0.8, np.hypot(g.u * 0.8, g.v))).astype(np.float32)

        # слёзное мясцо и полулунная складка у внутреннего угла
        g.car_box = (slice(np.searchsorted(g.v1, -0.30), np.searchsorted(g.v1, 0.38)),
                     slice(np.searchsorted(g.u1, -1.60), np.searchsorted(g.u1, -1.05)))
        cu, cv = g.u[g.car_box], g.v[g.car_box]
        dist = np.hypot((cu + 1.37) / 0.14, (cv - 0.075) / 0.095)
        bumps = n.fbm(cu * 34, cv * 34, 3)
        body = 0.14 + 0.85 * smoothstep(0.35, 0.72, bumps) * (1.0 - 0.45 * dist)
        body += 0.8 * gauss(np.hypot(cu + 1.40, cv - 0.045), 0.020)
        arc = np.hypot(cu + 1.45, (cv - 0.045) * 1.15) - 0.29
        fold = gauss(arc, 0.011) * (cu > -1.30)
        alpha = smoothstep(1.12, 0.90, dist)
        g.car_lum = np.where(fold > 0.2, 0.74 * fold, body).astype(np.float32)
        g.car_lum *= 1.0 - 0.8 * gauss(dist - 1.12, 0.09).astype(np.float32)
        g.car_a = np.maximum(alpha, np.minimum(1.0, fold * 1.3)).astype(np.float32)

        g.window = self._window_sprite(int(0.20 / g.d), int(0.25 / g.d))
        r = max(3, int(0.045 / g.d))
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1] / r
        g.dot = smoothstep(1.0, 0.35, np.hypot(xx, yy)).astype(np.float32)

        bayer = np.array(((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5)))
        tiled = np.tile((bayer + 0.5) / 16.0, (g.sh // 4 + 1, g.sw // 4 + 1))[:g.sh, :g.sw]
        g.grain = [(tiled * 0.86 + 0.07 + rng.uniform(-0.07, 0.07, tiled.shape)).astype(np.float32)
                   for _ in range(4)]
        sr, sc = np.nonzero(np.hypot(g.u[1::3, ::2] * 0.66, g.v[1::3, ::2]) > 1.02)
        pick = rng.choice(sr.size, min(130, sr.size), replace=False)
        g.star_r, g.star_c = sr[pick], sc[pick]
        g.star_w = rng.uniform(0.6, 2.6, pick.size)
        g.star_p = rng.uniform(0, 6.283, pick.size)
        g.frame = np.zeros((g.H, g.W), np.uint32)
        return g

    @staticmethod
    def _window_sprite(w, h):
        """Отражение стрельчатого готического окна на роговице (с суперсэмплингом)."""
        yy, xx = np.mgrid[0:h * 4, 0:w * 4].astype(np.float32)
        y = yy / (h * 4) * 2.0 - 1.0
        x = (xx / (w * 4) * 2.0 - 1.0 - 0.10 * y * y) * (1.0 + 0.10 * y)
        arch = np.where(y < 0, (np.abs(x) + 0.225) ** 2 + (y * 1.02) ** 2 < 1.025 ** 2,
                        (np.abs(x) < 0.80) & (y < 0.90))
        bars = (np.abs(x) < 0.075) | (np.abs(y - 0.30) < 0.055) | (np.abs(y + 0.22) < 0.050)
        a = (arch & ~bars) * (1.0 - 0.16 * (x + y + 2.0) / 2.0)
        return a.reshape(h, 4, w, 4).mean((1, 3)).astype(np.float32)

    @staticmethod
    def _stamp(g, lum, sprite, u, v, gain, inside):
        h, w = sprite.shape
        x = int(u / g.d + g.sw / 2 - w / 2)
        y = int(v / g.d + g.sh / 2 - h / 2)
        if 0 <= x < g.sw - w and 0 <= y < g.sh - h:
            box = (slice(y, y + h), slice(x, x + w))
            region = lum[box]
            region += sprite * gain * inside[box] * np.maximum(0.0, 1.0 - region)

    @staticmethod
    def _draw_lashes(g, lash, curve, direction, lum, inside, lit):
        px = lash.x0[:, None] + lash.dx
        py = np.interp(lash.x0, g.u1, curve).astype(np.float32)[:, None] - direction * lash.dy
        col = (px * (1.0 / g.d) + g.sw / 2).astype(np.int32)
        row = (py * (1.0 / g.d) + g.sh / 2).astype(np.int32)
        ok = (col >= 0) & (col < g.sw - 1) & (row >= 0) & (row < g.sh)
        for mask, shift in ((ok, 0), (ok & lash.thick, 1)):
            r, c = row[mask], col[mask] + shift
            dark = inside[r, c]                   # на глазу - чёрные силуэты, на коже - свет
            lum[r, c] = np.where(dark, 0.02, lash.val[mask])
            bright = ~dark
            lit[r[bright] // 3, c[bright] // 2] = True

    # ---------------- КАДР ----------------
    def render(self, t, yaw, pitch, pupil_scale, lid_open, threat, glitch):
        g = self.geo[self.preset]
        ps = max(0.48, pupil_scale)
        pupil_r = 0.36 * ps
        warp_cone = 0.28
        sy, cy = math.sin(yaw), math.cos(yaw)
        sp, cp = math.sin(pitch), math.cos(pitch)
        icx, icy = BALL_R * sy * cp, BALL_R * sp

        meet1 = (0.03 + 0.04 * g.u1 / CORNER + 0.26 * g.arch).astype(np.float32)
        opening = lid_open / 0.88
        yu1 = meet1 - opening * 0.98 * g.arch ** 0.8 + 0.20 * icy * g.arch
        yl1 = np.maximum(meet1 + opening * 0.44 * g.arch ** 0.9 + 0.10 * icy * g.arch, yu1)
        v = g.v
        inside = (v > yu1) & (v < yl1)

        # кожа: один проход по объединённой таблице верхнего и нижнего века
        below = v >= meet1
        dist = np.where(below, v - yl1, yu1 - v)
        qi = np.clip(dist * ((SKIN_Q - 1) / SKIN_H), 0, SKIN_Q - 1).astype(np.int32)
        qi += below * SKIN_Q
        qi *= g.sw
        qi += g.col
        lum = g.skin.take(qi)
        np.maximum(lum, g.dust, out=lum)

        # глазное яблоко: считаем только прямоугольник разреза
        r0 = int(np.searchsorted(g.v1, yu1.min()))
        r1 = max(r0 + 1, int(np.searchsorted(g.v1, yl1.max())) + 1)
        c0, c1 = np.searchsorted(g.u1, (-CORNER, CORNER))
        box = (slice(r0, r1), slice(c0, c1))
        nx, ny, nz = g.nx[box], g.ny[box], g.nz[box]
        lx = nx * cy - nz * sy                    # 3D-поворот нормалей сферы
        ly = ny * cp - (nx * sy + nz * cy) * sp
        half = (TEX - 1) * 0.4995
        idx = (ly * half + half).astype(np.int32)
        idx *= TEX
        idx += (lx * half + half).astype(np.int32)
        eye = self.sclera.take(idx)
        eye *= g.shade[box]

        # радужка: cos(ang)*rad_warped == lx*k, поэтому atan2 не нужен
        reach = IRIS_R * 1.18
        a0, a1 = np.searchsorted(g.u1[c0:c1], (icx - reach, icx + reach))
        b0, b1 = np.searchsorted(g.v1[r0:r1], (icy - reach, icy + reach))
        if a1 > a0 and b1 > b0:
            sub = (slice(b0, b1), slice(a0, a1))
            ix, iy = lx[sub], ly[sub]
            r_n = np.sqrt(ix * ix + iy * iy)
            r_n *= 1.0 / SIN_IRIS
            warp = 1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52
            k = 0.5 * warp / SIN_IRIS
            tidx = (np.clip(0.50 + iy * k, 0, 1) * (TEX - 1)).astype(np.int32)
            tidx *= TEX
            tidx += (np.clip(0.50 + ix * k, 0, 1) * (TEX - 1)).astype(np.int32)
            iris = self.iris.take(tidx)
            caustic = np.clip(ix * (0.45 / SIN_IRIS) + iy * (0.89 / SIN_IRIS), 0, 1)
            caustic *= 0.55
            caustic += 1.0 + 0.22 * threat
            iris *= caustic
            edge = self.ripple.take(tidx)
            edge *= 0.045
            edge += pupil_r * (1.0 + 0.022 * math.sin(3.1 * t)) - 0.022
            beyond = r_n - edge
            iris *= np.clip(beyond * 26.0, 0, 1)
            ruff = (beyond > 0.0) & (beyond < 0.045)       # бисерная кайма зрачка
            iris[ruff] = 0.10 + 0.72 * self.bead.take(tidx[ruff])
            sclera = eye[sub]
            sclera *= 0.55 + 0.45 * np.clip((r_n - 1.0) * 9.0, 0, 1)
            sclera += (iris - sclera) * np.clip((1.04 - r_n) * 14.0, 0, 1)

        shadow = np.clip((v[box] - yu1[c0:c1]) * (1.0 / 0.30), 0, 1)
        shadow *= 2.0 - shadow
        shadow *= 0.85
        shadow += 0.15
        eye *= shadow
        np.copyto(lum[box], eye, where=inside[box])

        car = lum[g.car_box]
        car += (g.car_lum - car) * (g.car_a * inside[g.car_box])

        # роговичные блики: окно + вторичные точки, с параллаксом
        seen = float(smoothstep(0.12, 0.40, lid_open))
        hx, hy = 0.62 * icx - 0.25, 0.62 * icy - 0.20
        self._stamp(g, lum, g.window, hx, hy, seen, inside)
        for du, dv, gain in ((0.47, 0.43, 0.95), (0.56, 0.34, 0.60), (0.11, -0.15, 0.75)):
            self._stamp(g, lum, g.dot, hx + du, hy + dv, gain * seen, inside)

        lit = np.zeros((g.rows, g.cols), bool)
        direction = float(np.clip((lid_open - 0.28) / 0.22, -0.7, 1.0))
        self._draw_lashes(g, self.upper, yu1 - 0.030, direction, lum, inside, lit)
        self._draw_lashes(g, self.lower, yl1 + 0.040, -1.0, lum, inside, lit)

        # ---- подбор символа по форме: 6 под-сэмплов по 4 уровня ----
        q = lum * 3.0
        q += g.grain[int(t * 10) % 4]
        q = q.astype(np.int32)
        np.minimum(q, 3, out=q)
        q *= lum > 0.015
        parts = [(slice(i, None, 3), slice(j, None, 2)) for i in range(3) for j in range(2)]
        code = q[parts[0]].copy()
        total = lum[parts[0]].copy()
        peak = total.copy()
        for n, part in enumerate(parts[1:], 1):
            code |= q[part] << (2 * n)
            total += lum[part]
            np.maximum(peak, lum[part], out=peak)
        glyph = self.shape_lut.take(code)
        tone = total * (0.45 / 6.0) + peak * 0.55
        np.clip(tone, 0, 1, out=tone)
        level = (np.sqrt(tone) * (LEVELS - 1)).astype(np.int32)

        # семейство цвета по ячейкам: 0 azure, 1 сталь, 2 индиго
        inside_c = inside[1::3, ::2]
        nxc, nyc, nzc = g.nx[1::3, ::2], g.ny[1::3, ::2], g.nz[1::3, ::2]
        lxc = nxc * cy - nzc * sy
        lyc = nyc * cp - (nxc * sy + nzc * cy) * sp
        iris_c = inside_c & (lxc * lxc + lyc * lyc < (SIN_IRIS * 1.01) ** 2)
        idx_c = (lyc * half + half).astype(np.int32) * TEX + (lxc * half + half).astype(np.int32)
        fam = np.full((g.rows, g.cols), 2, np.int32)
        fam[inside_c] = 1
        fam[inside_c & (self.vessel.take(idx_c) > 0.30)] = 2
        fam[iris_c | lit | (tone > 0.72) | (~inside_c & (tone > 0.40))] = 0

        # свечение: размываем яркие ячейки
        hot = (tone > 0.66).astype(np.float32)
        for reach_px in (1, 3):
            spread = hot.copy()
            spread[reach_px:] += hot[:-reach_px]
            spread[:-reach_px] += hot[reach_px:]
            spread[:, reach_px:] += hot[:, :-reach_px]
            spread[:, :-reach_px] += hot[:, reach_px:]
            hot = spread * 0.30
        bloom = np.minimum((hot * 4.0).astype(np.int32), len(BLOOM) - 1)

        # звёзды
        tw = np.sin(t * g.star_w * (1.0 + threat) + g.star_p)
        on = tw > 0.55
        r, c, amp = g.star_r[on], g.star_c[on], (tw[on] - 0.55) / 0.45
        stars = np.array([GLYPHS.index(ch) for ch in ".+*"])
        glyph[r, c] = stars[np.searchsorted((0.5, 0.85), amp)]
        level[r, c] = (11 + 20 * amp).astype(np.int32)
        fam[r, c] = 0

        frame = self._composite(g, ((fam * LEVELS + level) * NG + glyph) * len(BLOOM) + bloom)
        self._post_fx(g, frame, pupil_scale, threat, glitch)
        return frame

    def _composite(self, g, code):
        flat = code.ravel()
        frame = g.frame
        for k, table in enumerate(self.tile_rows):
            frame[k::CH] = table.take(flat).view(np.uint32).reshape(g.rows, g.W)
        return frame

    def _post_fx(self, g, frame, pupil_scale, threat, glitch):
        if glitch > 0.02:
            for _ in range(2 + int(10 * glitch)):
                y0 = int(self.rng.integers(0, g.H - 1))
                y1 = y0 + int(self.rng.integers(1, 5)) * CH
                shift = int(self.rng.integers(-40, 41) * glitch)
                if shift > 0:
                    frame[y0:y1, shift:] = frame[y0:y1, :-shift]
                elif shift < 0:
                    frame[y0:y1, :shift] = frame[y0:y1, -shift:]
        over = 0.35 + 0.65 * threat if pupil_scale > 1.05 else 0.0
        power = max(glitch, over)
        if power > 0.02:
            # голубая аберрация: красный канал не сдвигается
            k = 1 + int(1.6 * power)
            pix = frame.view(np.uint8).reshape(g.H, g.W, 4)
            cyan = (frame[:, k:] >> 1) & 0x00007F7F
            np.maximum(pix[:, :-k], cyan.view(np.uint8).reshape(g.H, -1, 4), out=pix[:, :-k])
            blue = (frame[:, :-k] >> 1) & 0x0000007F
            np.maximum(pix[:, k:], blue.view(np.uint8).reshape(g.H, -1, 4), out=pix[:, k:])


# ---------------- ВЫВОД: Win32 GDI ----------------
class BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class GDIPresenter:
    def __init__(self, canvas):
        from ctypes import wintypes as wt
        self.canvas = canvas
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        c_int = ctypes.c_int

        def bind(dll, name, restype, *argtypes):
            func = getattr(dll, name)
            func.restype, func.argtypes = restype, argtypes
            return func

        self.get_dc = bind(user32, "GetDC", wt.HDC, wt.HWND)
        self.release_dc = bind(user32, "ReleaseDC", c_int, wt.HWND, wt.HDC)
        self.create_dc = bind(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
        self.create_dib = bind(gdi32, "CreateDIBSection", wt.HBITMAP, wt.HDC, ctypes.c_void_p,
                               wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD)
        self.select = bind(gdi32, "SelectObject", wt.HANDLE, wt.HDC, wt.HANDLE)
        self.delete_object = bind(gdi32, "DeleteObject", wt.BOOL, wt.HANDLE)
        self.delete_dc = bind(gdi32, "DeleteDC", wt.BOOL, wt.HDC)
        self.bitblt = bind(gdi32, "BitBlt", wt.BOOL, wt.HDC, c_int, c_int, c_int, c_int,
                           wt.HDC, c_int, c_int, wt.DWORD)
        self.memdc = self.create_dc(None)
        self.bitmap = self.previous = self.pixels = self.size = None

    def _free(self):
        if self.bitmap:
            self.pixels = None
            self.select(self.memdc, self.previous)
            self.delete_object(self.bitmap)
            self.bitmap = self.size = None

    def _allocate(self, w, h):
        self._free()
        header = BitmapInfoHeader(ctypes.sizeof(BitmapInfoHeader), w, -h, 1, 32, 0)
        bits = ctypes.c_void_p()
        self.bitmap = self.create_dib(self.memdc, ctypes.byref(header), 0,
                                      ctypes.byref(bits), None, 0)
        if not self.bitmap or not bits.value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.previous = self.select(self.memdc, self.bitmap)
        buffer = (ctypes.c_uint32 * (w * h)).from_address(bits.value)
        self.pixels = np.ctypeslib.as_array(buffer).reshape(h, w)
        self.size = (w, h)

    def present(self, frame):
        h, w = frame.shape
        if self.size != (w, h):
            self._allocate(w, h)
        self.pixels[:] = frame                    # уже BGRA
        hwnd = self.canvas.winfo_id()
        dc = self.get_dc(hwnd)
        if dc:
            self.bitblt(dc, 0, 0, w, h, self.memdc, 0, 0, 0x00CC0020)
            self.release_dc(hwnd, dc)

    def close(self):
        self._free()
        self.delete_dc(self.memdc)


class PNGPresenter:
    """Fallback для не-Windows."""

    def __init__(self, canvas):
        self.photo = tk.PhotoImage(master=canvas)
        canvas.create_image(0, 0, anchor="nw", image=self.photo)

    @staticmethod
    def encode(frame):
        h, w = frame.shape
        raw = np.zeros((h, w * 3 + 1), np.uint8)
        raw[:, 1:] = frame.view(np.uint8).reshape(h, w, 4)[..., 2::-1].reshape(h, w * 3)

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data)))

        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw.tobytes(), 1)) + chunk(b"IEND", b""))

    def present(self, frame):
        self.photo.configure(data=base64.b64encode(self.encode(frame)), format="png")

    def close(self):
        self.photo = None


# ---------------- ПРИЛОЖЕНИЕ ----------------
class App:
    def __init__(self):
        if IS_WINDOWS:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                with contextlib.suppress(AttributeError, OSError):
                    ctypes.windll.user32.SetProcessDPIAware()
        print("Генерация текстур...", flush=True)
        self.renderer = EyeRenderer()
        self.root = tk.Tk()
        self.root.title("Eye - Azure :: MAX DETAIL")
        self.root.configure(bg="black")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(self.root, bg="black", highlightthickness=0, bd=0)
        self.canvas.pack()
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        fits = [p for p, (c, r) in PRESETS.items()
                if c * CW <= screen_w and r * CH + 90 <= screen_h]
        self.set_preset(min(fits) if fits else 3)
        self.root.update()
        self.presenter = (GDIPresenter if IS_WINDOWS else PNGPresenter)(self.canvas)
        if IS_WINDOWS:
            ctypes.windll.winmm.timeBeginPeriod(1)

        now = time.perf_counter()
        self.t0 = self.last_frame = self.hud_time = now
        self.last_render = now - FRAME_DT
        self.frames = 0
        self.yaw = self.pitch = self.glitch = 0.0
        self.pupil = 0.9
        self.forced = False
        self.saccade = (0.0, 0.0, 0.9)
        self.next_saccade = 0.0
        self.auto_blink = self.manual_start = -10.0
        self.next_blink = random.uniform(3.0, 6.0)
        self.mouse = (0, 0)
        self.running = True
        self.after_id = None
        self.root.bind("<KeyPress>", self.on_key)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def set_preset(self, number):
        self.renderer.preset = number
        g = self.renderer.geo[number]
        self.canvas.config(width=g.W, height=g.H)
        self.root.geometry("")

    def on_key(self, event):
        key = event.keysym.lower()
        if IS_WINDOWS:                            # коды не зависят от раскладки
            key = {32: "space", 27: "escape", 71: "g", 79: "o",
                   49: "1", 50: "2", 51: "3"}.get(event.keycode, key)
        if key == "escape":
            self.close()
        elif key == "space":
            self.manual_start = time.perf_counter() - self.t0
        elif key == "g":
            self.glitch = 1.0
        elif key == "o":
            self.forced = not self.forced
        elif key in ("1", "2", "3"):
            self.set_preset(int(key))

    @staticmethod
    def blink_curve(age):
        """Быстрое закрытие, медленное открытие, smoothstep."""
        if age < 0.0 or age >= 0.36:
            return 0.0
        if age < 0.08:
            s = age / 0.08
        elif age < 0.13:
            s = 1.0
        else:
            s = 1.0 - (age - 0.13) / 0.23
        return s * s * (3.0 - 2.0 * s)

    def step(self, now, dt):
        t = now - self.t0
        g = self.renderer.geo[self.renderer.preset]
        self.mouse = self.root.winfo_pointerxy()
        mx = self.mouse[0] - self.canvas.winfo_rootx()
        my = self.mouse[1] - self.canvas.winfo_rooty()
        if 0 <= mx < g.W and 0 <= my < g.H:
            nx, ny = mx / g.W * 2 - 1, my / g.H * 2 - 1
            target_yaw, target_pitch = nx * 0.36, ny * 0.24
            pupil_target = 0.80 + 0.75 * (1.0 - min(1.0, math.hypot(nx, ny))) ** 2.2
            rate = 9.0
        else:                                     # микросаккады
            if t >= self.next_saccade:
                self.saccade = (random.uniform(-0.26, 0.26), random.uniform(-0.13, 0.13),
                                random.uniform(0.82, 1.0))
                self.next_saccade = t + random.uniform(0.9, 2.2)
            target_yaw, target_pitch, pupil_target = self.saccade
            rate = 13.0
        if self.forced:
            pupil_target = 1.45
        ease = 1.0 - math.exp(-dt * rate)
        self.yaw += (target_yaw - self.yaw) * ease
        self.pitch += (target_pitch - self.pitch) * ease
        self.pupil += (pupil_target - self.pupil) * (1.0 - math.exp(-dt * 4.5))

        if t >= self.next_blink:
            self.auto_blink = t
            self.next_blink = t + random.uniform(3.0, 6.0)
        manual_blink = max(self.blink_curve(t - self.auto_blink),
                           self.blink_curve(t - self.manual_start))
        threat = float(np.clip((self.pupil - 1.05) / 0.4, 0.0, 1.0))
        base_open = 0.78 + 0.02 * math.sin(0.9 * t) + 0.06 * threat
        lid_open = float(np.clip(base_open * (1.0 - manual_blink), 0.02, 0.88))
        self.glitch = max(0.0, self.glitch - dt * 1.8)
        if self.pupil > 1.05 and random.random() < dt * 0.9:
            self.glitch = max(self.glitch, random.uniform(0.25, 0.6))

        self.presenter.present(self.renderer.render(
            t, self.yaw, self.pitch, self.pupil, lid_open, threat, self.glitch))
        self.frames += 1
        if now - self.hud_time >= 0.5:
            self.print_hud(self.frames / (now - self.hud_time))
            self.frames, self.hud_time = 0, now

    def print_hud(self, fps):
        if sys.stdout is None:
            return
        g = self.renderer.geo[self.renderer.preset]
        x, y = self.mouse
        tag = " [OVERDRIVE]" if self.pupil > 1.05 else ""
        print(f"[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII ({g.cols * g.rows:,} glyphs)\n"
              f"[SHADER] Gothic 3-Tone Blue Xerox Ramp | {fps:.1f} FPS | Cursor Hook: ON\n"
              f"[MOUSE] x={x:04d} y={y:04d} | yaw={self.yaw:+.2f} pitch={self.pitch:+.2f} | "
              f"pupil={self.pupil:.2f}{tag} | {fps:.1f} FPS", flush=True)

    def tick(self):
        if not self.running:
            return
        now = time.perf_counter()
        if now - self.last_render >= FRAME_DT:
            dt = min(0.1, now - self.last_frame)
            self.last_frame = now
            self.last_render = max(self.last_render + FRAME_DT, now - FRAME_DT)
            self.step(now, dt)
        if self.running:
            self.after_id = self.root.after(1, self.tick)

    def close(self):
        if not self.running:
            return
        self.running = False
        if self.after_id:
            self.root.after_cancel(self.after_id)
        self.presenter.close()
        self.root.destroy()
        if IS_WINDOWS:
            ctypes.windll.winmm.timeEndPeriod(1)

    def run(self):
        self.tick()
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self.close()


if __name__ == "__main__":
    App().run()
