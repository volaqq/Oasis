#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AZURE EYE :: Cathedral Optics ASCII Renderer

A procedural, real-time blue/cyan eye renderer for Windows.

Python 3.12+ | NumPy | tkinter | standard library

Keys:
    Space  blink
    G      glitch burst
    O      toggle overdrive
    1      MAX detail
    2      HIGH detail
    3      LITE detail
    Esc    quit

The renderer uses a custom 3x4 micro-sample to 5x7 glyph matcher, a warped
procedural iris, a branching scleral capillary field, layered eyelids, a
corneal cathedral reflection, and a top-down Win32 DIBSection presenter.
"""

from __future__ import annotations

import base64
import ctypes
import math
import random
import struct
import sys
import time
import tkinter as tk
import zlib
from dataclasses import dataclass
from typing import Optional

import numpy as np


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CELL_W = 6
CELL_H = 8
MICRO_X = 3
MICRO_Y = 4
TEXTURE_SIZE = 768
FRAME_INTERVAL = 1.0 / 60.0

# (columns, rows). Cell dimensions remain 6x8 output pixels.
PRESETS = {
    1: (280, 124),  # MAX: 1680x992
    2: (216, 88),   # HIGH: 1296x704
    3: (160, 66),   # LITE: 960x528
}

# Eye anatomy in metric coordinates.
EYE_RX = 1.52
EYE_RY = 0.95
IRIS_RADIUS = 0.435
PUPIL_BASE_RADIUS = 0.305

TONE_LEVELS = 28
BLOOM_LEVELS = 4

# No red channel. Midnight -> sapphire -> azure -> cyan -> ice.
PALETTES = np.asarray(
    [
        # Void / background
        [
            (0, 1, 7), (0, 2, 12), (0, 4, 20), (0, 7, 31),
            (0, 12, 47), (0, 19, 67), (0, 29, 91), (0, 42, 119),
            (0, 60, 148), (0, 82, 178), (0, 112, 208),
        ],
        # Living tissue / indigo skin
        [
            (0, 2, 12), (0, 4, 20), (0, 7, 31), (0, 12, 45),
            (0, 19, 65), (0, 29, 89), (0, 43, 119), (0, 62, 149),
            (0, 82, 177), (0, 106, 202), (0, 135, 224),
        ],
        # Sclera / ice steel
        [
            (0, 5, 17), (0, 10, 29), (0, 17, 44), (0, 27, 62),
            (0, 40, 84), (0, 57, 109), (0, 77, 137), (0, 101, 166),
            (0, 129, 195), (0, 162, 224), (0, 205, 248),
        ],
        # Iris / electric azure
        [
            (0, 3, 18), (0, 7, 34), (0, 13, 57), (0, 22, 83),
            (0, 35, 112), (0, 51, 143), (0, 71, 174), (0, 96, 203),
            (0, 128, 229), (0, 166, 246), (0, 211, 255),
        ],
        # Corneal highlights / cyan ice
        [
            (0, 8, 24), (0, 18, 45), (0, 34, 72), (0, 54, 105),
            (0, 79, 139), (0, 110, 174), (0, 145, 207), (0, 180, 232),
            (0, 211, 247), (0, 235, 255), (0, 252, 255),
        ],
    ],
    dtype=np.float32,
)

BLOOM_COLORS = np.asarray(
    [
        (0, 0, 1),
        (0, 2, 10),
        (0, 6, 25),
        (0, 13, 48),
    ],
    dtype=np.uint8,
)

SRCCOPY = 0x00CC0020
BI_RGB = 0
DIB_RGB_COLORS = 0


# ---------------------------------------------------------------------------
# Original 5x7 glyph vocabulary
# ---------------------------------------------------------------------------

# Each row is a five-bit bitmap. The glyphs include stipple, thin strokes,
# diagonals, broad masses and several letterforms for richer local structure.
FONT = {
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00100", "00100"),
    ",": ("00000", "00000", "00000", "00000", "00100", "00100", "01000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ";": ("00000", "00100", "00100", "00000", "00100", "00100", "01000"),
    "'": ("00100", "00100", "00000", "00000", "00000", "00000", "00000"),
    "`": ("01000", "00100", "00000", "00000", "00000", "00000", "00000"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "|": ("00100", "00100", "00100", "00100", "00100", "00100", "00100"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "\\": ("10000", "01000", "01000", "00100", "00010", "00010", "00001"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "=": ("00000", "00000", "11111", "00000", "11111", "00000", "00000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "*": ("00000", "10101", "01110", "11111", "01110", "10101", "00000"),
    "x": ("00000", "10001", "01010", "00100", "01010", "10001", "00000"),
    "o": ("00000", "01110", "10001", "10001", "10001", "01110", "00000"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "#": ("01010", "11111", "01010", "01010", "11111", "01010", "00000"),
    "%": ("11001", "11010", "00100", "01000", "10110", "00110", "00000"),
    "@": ("01110", "10001", "10111", "10101", "10111", "10000", "01110"),
    "^": ("00100", "01010", "10001", "00000", "00000", "00000", "00000"),
    "~": ("00000", "00000", "01001", "10110", "00000", "00000", "00000"),
    "[": ("01110", "01000", "01000", "01000", "01000", "01000", "01110"),
    "]": ("01110", "00010", "00010", "00010", "00010", "00010", "01110"),
    "<": ("00010", "00100", "01000", "10000", "01000", "00100", "00010"),
    ">": ("01000", "00100", "00010", "00001", "00010", "00100", "01000"),
}

GLYPHS = tuple(FONT.keys())
GLYPH_COUNT = len(GLYPHS)
GLYPH_INDEX = {ch: i for i, ch in enumerate(GLYPHS)}


# ---------------------------------------------------------------------------
# Math and noise
# ---------------------------------------------------------------------------

def smoothstep(edge0: float, edge1: float, x: np.ndarray | float):
    if edge0 == edge1:
        return np.asarray(x) >= edge1
    q = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return q * q * (3.0 - 2.0 * q)


def gauss(x: np.ndarray, sigma: float):
    return np.exp(-((x / sigma) ** 2))


class ValueNoise:
    """Deterministic 2-D value noise with smooth interpolation and FBM."""

    def __init__(self, seed: int):
        self.table = np.random.default_rng(seed).random(
            (256, 256), dtype=np.float32
        )

    def __call__(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        x0 = np.floor(x)
        y0 = np.floor(y)
        fx = x - x0
        fy = y - y0
        fx = fx * fx * (3.0 - 2.0 * fx)
        fy = fy * fy * (3.0 - 2.0 * fy)
        xi = x0.astype(np.int32) & 255
        yi = y0.astype(np.int32) & 255
        xj = (xi + 1) & 255
        yj = (yi + 1) & 255
        table = self.table
        a = table[yi, xi]
        b = table[yi, xj]
        c = table[yj, xi]
        d = table[yj, xj]
        top = a + (b - a) * fx
        bottom = c + (d - c) * fx
        return top + (bottom - top) * fy

    def fbm(
        self,
        x: np.ndarray,
        y: np.ndarray,
        octaves: int = 4,
    ) -> np.ndarray:
        total = np.zeros_like(x, dtype=np.float32)
        amplitude = 0.5
        norm = 0.0
        xx = x
        yy = y
        for _ in range(octaves):
            total += amplitude * self(xx, yy)
            norm += amplitude
            amplitude *= 0.5
            xx = xx * 2.03 + 17.1
            yy = yy * 2.03 + 9.7
        return total / norm


def box_blur(image: np.ndarray, size: int = 3) -> np.ndarray:
    """Small separable box blur, used only while generating static textures."""
    result = image.astype(np.float32, copy=False)
    pad = size // 2
    for axis in (0, 1):
        widths = [(0, 0), (0, 0)]
        widths[axis] = (pad, pad)
        padded = np.pad(result, widths, mode="edge")
        cumulative = np.cumsum(padded, axis=axis, dtype=np.float32)
        # prepend a zero plane so every window has exactly `size` samples
        zero_shape = list(cumulative.shape)
        zero_shape[axis] = 1
        cumulative = np.concatenate(
            (np.zeros(zero_shape, dtype=np.float32), cumulative), axis=axis
        )
        n = result.shape[axis]
        hi = [slice(None), slice(None)]
        lo = [slice(None), slice(None)]
        hi[axis] = slice(size, size + n)
        lo[axis] = slice(0, n)
        result = (cumulative[tuple(hi)] - cumulative[tuple(lo)]) / size
    return result


# ---------------------------------------------------------------------------
# Procedural iris: optical fibres, lacunae, crypts and contraction furrows
# ---------------------------------------------------------------------------

def make_iris(noise: ValueNoise, seed: int = 1401):
    rng = np.random.default_rng(seed)
    axis = np.linspace(-1.0, 1.0, TEXTURE_SIZE, dtype=np.float32)
    x, y = np.meshgrid(axis, axis)
    raw_r = np.hypot(x, y)
    nx = noise.fbm(x * 3.2 + 5.0, y * 3.2 + 1.0)
    ny = noise.fbm(x * 3.2 + 11.0, y * 3.2 + 7.0)
    fine_warp = noise.fbm(x * 12.0 + 3.0, y * 12.0 + 9.0, 3)
    px = x + 0.075 * (nx - 0.5) + 0.018 * (fine_warp - 0.5)
    py = y + 0.075 * (ny - 0.5) - 0.018 * (fine_warp - 0.5)
    radius = np.hypot(px, py)
    angle = np.arctan2(py, px)

    def fibre_field(frequency: float, drift: float, twist: float, offset: float, sharp: float):
        a = angle + twist * (radius - 0.55)
        n = noise(
            np.cos(a) * frequency + radius * drift + offset,
            np.sin(a) * frequency + radius * drift + offset * 1.71,
        )
        return (1.0 - np.abs(2.0 * n - 1.0)) ** sharp

    # Uneven radial illumination and three interleaved fibre systems.
    radial = np.interp(
        radius,
        (0.0, 0.18, 0.34, 0.50, 0.63, 0.78, 0.91, 1.0),
        (0.20, 0.37, 0.50, 0.46, 0.36, 0.30, 0.22, 0.09),
    ).astype(np.float32)
    sector = noise(np.cos(angle) * 4.0 + radius * 2.0 + 60,
                   np.sin(angle) * 4.0 + radius * 2.0 + 60)
    f1 = fibre_field(17, 1.2, 0.0, 13, 5)
    f2 = fibre_field(31, 2.4, 0.42, 41, 7)
    f3 = fibre_field(49, 3.7, -0.31, 71, 3)
    f4 = fibre_field(73, 1.8, 0.12, 97, 2)
    envelope = smoothstep(1.02, 0.63, radius)
    lum = radial * (0.48 + 1.02 * sector)
    lum += envelope * (
        0.25 * f1
        + 0.24 * np.maximum(f2, f3)
        + 0.18 * (f4 - 0.5)
        + 0.14 * (noise(px * 83.0, py * 83.0) - 0.5)
    )

    # Layered collarette with a broken zig-zag edge.
    teeth = np.abs(((angle * (23.0 / (2.0 * np.pi))) % 1.0) - 0.5) * 2.0
    irregular = noise(np.cos(angle) * 8.0 + 40, np.sin(angle) * 8.0 + 40) - 0.5
    collarette_radius = 0.515 + 0.055 * (teeth - 0.5) + 0.095 * irregular
    lum *= 1.0 - 0.66 * gauss(radius - collarette_radius + 0.035, 0.018)
    lum += 0.38 * gauss(radius - collarette_radius, 0.013)
    lum += 0.22 * gauss(radius - collarette_radius - 0.052, 0.009) * (f4 > 0.45)

    # Fuchs-like crypts: almond-shaped hollows with a bright raised rim.
    step = 2.0 / (TEXTURE_SIZE - 1)
    for _ in range(150):
        theta = float(rng.uniform(0.0, 2.0 * np.pi))
        rho = float(rng.uniform(0.54, 0.86))
        half_length = float(rng.uniform(0.018, 0.082))
        half_width = half_length * float(rng.uniform(0.16, 0.38))
        cx = rho * math.cos(theta)
        cy = rho * math.sin(theta)
        extent = half_length * 1.9 + 0.035
        y0 = max(0, int((cy - extent + 1.0) / step))
        y1 = min(TEXTURE_SIZE, int((cy + extent + 1.0) / step) + 2)
        x0 = max(0, int((cx - extent + 1.0) / step))
        x1 = min(TEXTURE_SIZE, int((cx + extent + 1.0) / step) + 2)
        if x0 >= x1 or y0 >= y1:
            continue
        ex = px[y0:y1, x0:x1] - cx
        ey = py[y0:y1, x0:x1] - cy
        along = ex * math.cos(theta) + ey * math.sin(theta)
        across = -ex * math.sin(theta) + ey * math.cos(theta)
        shape = (np.abs(along / half_length) ** 1.5
                 + np.abs(across / half_width) ** 1.5) ** (1.0 / 1.5)
        hollow = smoothstep(1.20, 0.62, shape)
        patch = lum[y0:y1, x0:x1]
        patch *= 1.0 - 0.78 * hollow
        patch += 0.19 * gauss(shape - 1.24, 0.22) * (1.0 - hollow)

    # Broken contraction furrows and their raised outer lips.
    for rr, width, freq in (
        (0.695, 0.0060, 8.0),
        (0.785, 0.0075, 11.0),
        (0.875, 0.0060, 14.0),
    ):
        gate = smoothstep(0.30, 0.65,
                          noise(np.cos(angle) * freq + rr * 83,
                                np.sin(angle) * freq + rr * 83))
        wobble = radius + 0.009 * np.sin(angle * 31.0) - rr
        lum *= 1.0 - 0.58 * gauss(wobble, width) * gate
        lum += 0.15 * gauss(wobble - 0.016, width * 1.2) * gate

    # Pigment flecks and small radial islands.
    for count, rmin, rmax, smin, smax, amount in (
        (145, 0.79, 0.91, 0.004, 0.010, 0.30),
        (85, 0.43, 0.81, 0.006, 0.019, -0.25),
    ):
        for _ in range(count):
            theta = float(rng.uniform(0.0, 2.0 * np.pi))
            rho = float(rng.uniform(rmin, rmax))
            sigma = float(rng.uniform(smin, smax))
            cx, cy = rho * math.cos(theta), rho * math.sin(theta)
            x0 = max(0, int((cx - 3.2 * sigma + 1.0) / step))
            x1 = min(TEXTURE_SIZE, int((cx + 3.2 * sigma + 1.0) / step) + 2)
            y0 = max(0, int((cy - 3.2 * sigma + 1.0) / step))
            y1 = min(TEXTURE_SIZE, int((cy + 3.2 * sigma + 1.0) / step) + 2)
            if x0 >= x1 or y0 >= y1:
                continue
            distance = np.hypot(x[y0:y1, x0:x1] - cx,
                                y[y0:y1, x0:x1] - cy)
            lum[y0:y1, x0:x1] += amount * gauss(distance, sigma)

    # Limbal melanotic ring and an internal blue-black iris shadow.
    lum *= 0.87 + 0.28 * noise(x * 72.0, y * 72.0)
    lum *= 1.0 - 0.93 * smoothstep(0.865, 0.985, raw_r)
    lum += 0.13 * gauss(raw_r - 0.902, 0.009) * (f4 > 0.52)
    lum *= 0.55 + 0.45 * smoothstep(0.16, 0.43, raw_r)
    lum = box_blur(np.clip((lum - 0.045) * 1.24, 0.0, 1.0), 3)

    # Corneal fibre sparkle and a subtle per-angle pearl ripple.
    bead = smoothstep(0.24, 0.87,
                      0.5 + 0.5 * np.cos(angle * 61.0 + 5.0 * (nx - 0.5)))
    ripple = noise(np.cos(angle) * 13.0 + 90,
                   np.sin(angle) * 13.0 + 90)
    return lum.astype(np.float32), bead.astype(np.float32), ripple.astype(np.float32)


# ---------------------------------------------------------------------------
# Sclera and branching capillaries
# ---------------------------------------------------------------------------

def make_sclera(noise: ValueNoise, seed: int = 2207):
    rng = random.Random(seed)
    axis = np.linspace(-1.0, 1.0, TEXTURE_SIZE, dtype=np.float32)
    x, y = np.meshgrid(axis, axis)
    vessels = np.zeros((TEXTURE_SIZE, TEXTURE_SIZE), dtype=np.float32)
    kernel_cache: dict[int, np.ndarray] = {}

    def stamp(px: float, py: float, width: float, strength: float):
        key = max(1, int(width * 5.0))
        kernel = kernel_cache.get(key)
        if kernel is None:
            radius = key / 5.0
            reach = max(1, int(math.ceil(radius + 0.7)))
            yy, xx = np.mgrid[-reach:reach + 1, -reach:reach + 1]
            kernel = np.clip(radius + 0.65 - np.hypot(xx, yy), 0.0, 1.0)
            kernel = (kernel * strength).astype(np.float32)
            kernel_cache[key] = kernel
        reach = kernel.shape[0] // 2
        ix, iy = int(px), int(py)
        if (reach <= ix < TEXTURE_SIZE - reach
                and reach <= iy < TEXTURE_SIZE - reach):
            view = vessels[iy - reach:iy + reach + 1,
                           ix - reach:ix + reach + 1]
            np.maximum(view, kernel, out=view)

    # Avascular-looking limbus with vessel arcades entering from both sides.
    pending = []
    for i in range(46):
        side = -1.0 if i % 2 == 0 else 1.0
        sx = TEXTURE_SIZE * (0.5 + side * rng.uniform(0.29, 0.49))
        sy = TEXTURE_SIZE * (0.5 + rng.uniform(-0.31, 0.31))
        heading = math.atan2(TEXTURE_SIZE * 0.5 - sy,
                             TEXTURE_SIZE * 0.5 - sx)
        heading += rng.uniform(-0.72, 0.72)
        pending.append((sx, sy, heading, rng.uniform(1.7, 4.6),
                        rng.randint(55, 125), rng.uniform(0.48, 0.90)))

    while pending:
        px, py, heading, width, steps, shade = pending.pop()
        for step_index in range(steps):
            heading += rng.gauss(0.0, 0.19)
            px += math.cos(heading) * rng.uniform(1.25, 1.95)
            py += math.sin(heading) * rng.uniform(1.25, 1.95)
            width *= 0.991
            stamp(px, py, width, shade)
            if width > 0.85 and rng.random() < 0.052:
                turn = rng.choice((-1.0, 1.0)) * rng.uniform(0.42, 1.05)
                pending.append((px, py, heading + turn,
                                width * rng.uniform(0.52, 0.70),
                                max(18, steps - step_index) // 2,
                                shade * rng.uniform(0.68, 0.88)))
            if width < 0.48:
                break

    # Fine terminal capillaries and faint choroidal lace.
    wx = noise.fbm(x * 4.0 + 2.0, y * 4.0 + 8.0) - 0.5
    wy = noise.fbm(x * 4.0 + 19.0, y * 4.0 + 23.0) - 0.5
    lace = noise.fbm(x * 8.0 + wx * 2.0, y * 12.0 + wy * 2.0, 3)
    lace = (1.0 - np.abs(2.0 * lace - 1.0)) ** 16
    lace *= smoothstep(0.13, 0.66, np.abs(x))
    vessels = np.maximum(box_blur(vessels, 3), 0.42 * lace)

    tissue = (
        0.80
        + 0.24 * (noise.fbm(x * 8.0, y * 8.0) - 0.5)
        + 0.10 * (noise(x * 91.0, y * 91.0) - 0.5)
    )
    vignette = 1.0 - 0.63 * smoothstep(
        0.38, 1.05, np.hypot(x * 1.05, y * 1.30)
    )
    tissue *= vignette
    tissue *= 1.0 - 0.84 * vessels
    tissue += 0.045 * (noise.fbm(x * 28.0 + 5, y * 31.0 - 2, 3) - 0.5)
    return np.clip(tissue, 0.0, 1.0).astype(np.float32), vessels.astype(np.float32)


# ---------------------------------------------------------------------------
# Font shape matcher and coloured tile atlas
# ---------------------------------------------------------------------------

def build_shape_lut() -> np.ndarray:
    """Map every 12-bit 3x4 micro-pattern to the closest 5x7 glyph shape."""
    masks = np.asarray(
        [[[int(bit) for bit in row] for row in FONT[ch]] for ch in GLYPHS],
        dtype=np.float32,
    )

    # Area-coverage resampling from 5x7 to the 3x4 micro grid.
    coverage = np.zeros((GLYPH_COUNT, MICRO_Y, MICRO_X), dtype=np.float32)
    for gy in range(MICRO_Y):
        y0 = gy * 7.0 / MICRO_Y
        y1 = (gy + 1) * 7.0 / MICRO_Y
        for gx in range(MICRO_X):
            x0 = gx * 5.0 / MICRO_X
            x1 = (gx + 1) * 5.0 / MICRO_X
            total = np.zeros(GLYPH_COUNT, dtype=np.float32)
            area = 0.0
            for sy in range(7):
                wy = max(0.0, min(y1, sy + 1.0) - max(y0, float(sy)))
                if wy == 0.0:
                    continue
                for sx in range(5):
                    wx = max(0.0, min(x1, sx + 1.0) - max(x0, float(sx)))
                    if wx:
                        total += masks[:, sy, sx] * (wx * wy)
                        area += wx * wy
            coverage[:, gy, gx] = total / max(area, 1e-6)

    candidates = coverage.reshape(GLYPH_COUNT, MICRO_X * MICRO_Y)
    states = np.arange(1 << (MICRO_X * MICRO_Y), dtype=np.uint16)
    bit_positions = np.arange(MICRO_X * MICRO_Y, dtype=np.uint16)
    wanted = ((states[:, None] >> bit_positions[None, :]) & 1).astype(np.float32)

    # Weighted Hamming/coverage error. Density is weighted separately so the
    # shape matcher does not confuse a thin contour with a filled block.
    error = ((wanted[:, None, :] - candidates[None, :, :]) ** 2).sum(axis=2)
    wanted_density = wanted.mean(axis=1, keepdims=True)
    candidate_density = candidates.mean(axis=1)[None, :]
    error += 1.35 * (wanted_density - candidate_density) ** 2

    # Encourage directional glyphs on one-sided contours.
    lut = np.argmin(error, axis=1).astype(np.uint8)
    return lut


def interpolate_palette(stops: np.ndarray, levels: int) -> np.ndarray:
    x = np.linspace(0.0, 1.0, levels, dtype=np.float32)
    anchors = np.linspace(0.0, 1.0, stops.shape[0], dtype=np.float32)
    result = np.empty((levels, 3), dtype=np.uint8)
    for channel in range(3):
        result[:, channel] = np.clip(
            np.interp(x, anchors, stops[:, channel]), 0, 255
        ).astype(np.uint8)
    return result


def build_tile_atlas():
    """Precompute packed BGRA glyph cells for every ink, tone and bloom."""
    masks = np.asarray(
        [[[int(bit) for bit in row] for row in FONT[ch]] for ch in GLYPHS],
        dtype=np.uint8,
    )
    glyph_masks = np.zeros((GLYPH_COUNT, CELL_H, CELL_W), dtype=bool)
    glyph_masks[:, 0:7, 0:5] = masks.astype(bool)

    dilated = glyph_masks.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            src_y0 = max(0, -dy)
            src_y1 = min(CELL_H, CELL_H - dy)
            src_x0 = max(0, -dx)
            src_x1 = min(CELL_W, CELL_W - dx)
            dst_y0 = max(0, dy)
            dst_y1 = min(CELL_H, CELL_H + dy)
            dst_x0 = max(0, dx)
            dst_x1 = min(CELL_W, CELL_W + dx)
            dilated[:, dst_y0:dst_y1, dst_x0:dst_x1] |= (
                glyph_masks[:, src_y0:src_y1, src_x0:src_x1]
            )
    halos = dilated & ~glyph_masks

    palettes = np.stack(
        [interpolate_palette(stops, TONE_LEVELS) for stops in PALETTES],
        axis=0,
    )

    # Atlas dimensions: family, tone, glyph, bloom, cell_y, cell_x.
    atlas = np.empty(
        (len(PALETTES), TONE_LEVELS, GLYPH_COUNT, BLOOM_LEVELS,
         CELL_H, CELL_W),
        dtype=np.uint32,
    )

    for family in range(len(PALETTES)):
        for level in range(TONE_LEVELS):
            color = palettes[family, level].astype(np.uint16)
            for glyph in range(GLYPH_COUNT):
                mask = glyph_masks[glyph]
                halo = halos[glyph]
                for bloom in range(BLOOM_LEVELS):
                    tile = np.broadcast_to(
                        BLOOM_COLORS[bloom], (CELL_H, CELL_W, 3)
                    ).copy()
                    halo_color = (color * 0.24).astype(np.uint8)
                    tile[halo] = halo_color
                    tile[mask] = color.astype(np.uint8)
                    # Little-endian DIB byte order is B,G,R,A for AARRGGBB.
                    packed = (
                        np.uint32(0xFF000000)
                        | (tile[..., 0].astype(np.uint32) << 16)
                        | (tile[..., 1].astype(np.uint32) << 8)
                        | tile[..., 2].astype(np.uint32)
                    )
                    atlas[family, level, glyph, bloom] = packed

    return atlas, palettes


# ---------------------------------------------------------------------------
# Static display geometry
# ---------------------------------------------------------------------------

@dataclass
class Geometry:
    cols: int
    rows: int
    width: int
    height: int
    sw: int
    sh: int
    d: float
    u_axis: np.ndarray
    u: np.ndarray
    v: np.ndarray
    nx: np.ndarray
    ny: np.ndarray
    nz: np.ndarray
    arch: np.ndarray
    pores: np.ndarray
    wrinkles: np.ndarray
    canthus_noise: np.ndarray
    background: np.ndarray
    stars_r: np.ndarray
    stars_c: np.ndarray
    stars_phase: np.ndarray
    stars_speed: np.ndarray
    bayer: np.ndarray
    grain_frames: tuple[np.ndarray, ...]
    row_wave: np.ndarray


class CathedralEyeRenderer:
    """Layered eye optics and shape-based ASCII renderer."""

    def __init__(self, seed: int = 7811):
        print("[INIT] Building iris, capillaries and glyph optics...", flush=True)
        self.rng = np.random.default_rng(seed)
        self.noise = ValueNoise(seed)
        self.iris, self.iris_bead, self.iris_ripple = make_iris(self.noise, seed + 1)
        self.sclera, self.vessels = make_sclera(self.noise, seed + 2)
        self.shape_lut = build_shape_lut()
        self.atlas, self.palette_levels = build_tile_atlas()
        if np.any(PALETTES[..., 0] != 0):
            raise RuntimeError("The Azure Eye palette must not contain red.")
        self.glyph_bloom = np.empty(0, dtype=np.uint8)
        self.geometries: dict[int, Geometry] = {}
        self.preset = 3
        self._lash_data = self._make_lashes()
        self._build_all_geometries()

    def _make_lashes(self):
        rng = self.rng
        upper_n = 228
        lower_n = 132
        upper_x = np.sort(
            np.linspace(-1.48, 1.48, upper_n)
            + rng.uniform(-0.014, 0.014, upper_n)
        ).astype(np.float32)
        lower_x = np.sort(
            np.linspace(-1.40, 1.40, lower_n)
            + rng.uniform(-0.018, 0.018, lower_n)
        ).astype(np.float32)
        upper_len = (
            rng.uniform(0.075, 0.205, upper_n)
            * (0.50 + 0.50 * np.clip(1.0 - (upper_x / 1.55) ** 2, 0, 1))
        )
        lower_len = rng.uniform(0.032, 0.090, lower_n)
        upper_slant = 0.34 * upper_x * upper_len + rng.uniform(-0.030, 0.030, upper_n)
        lower_slant = -0.25 * lower_x * lower_len + rng.uniform(-0.024, 0.024, lower_n)
        upper_samples = np.linspace(0.0, 1.0, 42, dtype=np.float32)
        lower_samples = np.linspace(0.0, 1.0, 24, dtype=np.float32)
        ua = 2.0 * (1.0 - upper_samples) * upper_samples
        ub = upper_samples * upper_samples
        la = 2.0 * (1.0 - lower_samples) * lower_samples
        lb = lower_samples * lower_samples
        return {
            "upper_x": upper_x,
            "upper_dx": upper_slant[:, None] * ua + (upper_slant * 1.45)[:, None] * ub,
            "upper_dy": upper_len[:, None] * (0.82 * ua + ub),
            "upper_val": np.broadcast_to(
                (0.94 - 0.55 * upper_samples)[None, :],
                (upper_n, upper_samples.size),
            ),
            "lower_x": lower_x,
            "lower_dx": lower_slant[:, None] * la + (lower_slant * 1.30)[:, None] * lb,
            "lower_dy": lower_len[:, None] * (0.78 * la + lb),
            "lower_val": np.broadcast_to(
                (0.68 - 0.35 * lower_samples)[None, :],
                (lower_n, lower_samples.size),
            ),
        }

    def _build_all_geometries(self):
        for preset, (cols, rows) in PRESETS.items():
            self.geometries[preset] = self._build_geometry(cols, rows, preset)

    def _build_geometry(self, cols: int, rows: int, seed: int) -> Geometry:
        sw = cols * MICRO_X
        sh = rows * MICRO_Y
        width = cols * CELL_W
        height = rows * CELL_H

        # All geometry uses one metric scale: sample pitch is identical in X/Y.
        d = 3.46 / float(sw)
        u_axis = ((np.arange(sw, dtype=np.float32) + 0.5 - sw * 0.5) * d)
        v_axis = ((np.arange(sh, dtype=np.float32) + 0.5 - sh * 0.5) * d)
        u, v = np.meshgrid(u_axis, v_axis)

        nx = u / EYE_RX
        ny = v / EYE_RY
        norm = np.maximum(1.0, np.hypot(nx, ny))
        nx = (nx / norm).astype(np.float32)
        ny = (ny / norm).astype(np.float32)
        nz = np.sqrt(np.clip(1.0 - nx * nx - ny * ny, 0.0, 1.0)).astype(np.float32)
        arch = np.sqrt(np.clip(1.0 - (u_axis / EYE_RX) ** 2, 0.0, 1.0)).astype(np.float32)

        # Procedural periocular skin: pores and shallow crease maps are static;
        # only their distance-to-lid coordinate changes when the eye blinks.
        pores = self.noise.fbm(u * 15.0 + 4.0, v * 23.0 + 11.0, 3)
        wrinkles = self.noise.fbm(u * 4.5 + 33.0,
                                  v * 29.0 + self.noise(u * 5.5, v * 5.5) * 2.0,
                                  4)
        canthus_noise = self.noise(u * 37.0 + 3.0, v * 39.0 + 8.0)

        # Cathedral halo / radial engraving outside the palpebral opening.
        r = np.hypot(u / 1.78, v / 1.12)
        angle = np.arctan2(v, u)
        ring1 = np.abs(r - 0.91 - 0.012 * np.sin(angle * 18.0))
        ring2 = np.abs(r - 1.06 - 0.010 * np.sin(angle * 24.0 + 0.4))
        engraving = np.exp(-(ring1 / 0.008) ** 2) * 0.085
        engraving += np.exp(-(ring2 / 0.006) ** 2) * 0.055
        radial_cut = np.abs(np.sin(angle * 48.0 + r * 55.0))
        engraving += ((radial_cut < 0.035) & (r > 0.90) & (r < 1.12)) * 0.018
        dust = self.rng.random(u.shape, dtype=np.float32)
        dust = np.where(dust > 0.997, self.rng.uniform(0.10, 0.35, u.shape), 0.0)
        background = 0.0035 + 0.0045 * self.noise(u * 32.0, v * 32.0)
        background += engraving + dust
        background *= np.clip(1.16 - 0.48 * r, 0.30, 1.0)

        # Dither matrix with four deterministic phase variants.
        bayer4 = np.asarray(
            [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
            dtype=np.float32,
        )
        tiled = np.tile(bayer4, (sh // 4 + 1, sw // 4 + 1))[:sh, :sw]
        bayer = (tiled + 0.5) / 16.0

        # Stars deliberately live in the outer negative space, not over the iris.
        star_rows, star_cols = np.nonzero(r[1::MICRO_Y, ::MICRO_X] > 1.13)
        if star_rows.size:
            pick = self.rng.choice(star_rows.size, min(160, star_rows.size), replace=False)
            star_rows = star_rows[pick]
            star_cols = star_cols[pick]
        stars_phase = self.rng.uniform(0.0, 2.0 * np.pi, star_rows.size).astype(np.float32)
        stars_speed = self.rng.uniform(0.55, 2.8, star_rows.size).astype(np.float32)
        row_wave = np.sin(np.arange(sh, dtype=np.float32) * 0.073
                          + np.sin(np.arange(sh, dtype=np.float32) * 0.013) * 2.1)

        return Geometry(
            cols=cols, rows=rows, width=width, height=height,
            sw=sw, sh=sh, d=d, u_axis=u_axis.astype(np.float32),
            u=u.astype(np.float32), v=v.astype(np.float32),
            nx=nx, ny=ny, nz=nz, arch=arch,
            pores=pores.astype(np.float32),
            wrinkles=wrinkles.astype(np.float32),
            canthus_noise=canthus_noise.astype(np.float32),
            background=np.clip(background, 0.0, 1.0).astype(np.float32),
            stars_r=star_rows.astype(np.int32),
            stars_c=star_cols.astype(np.int32),
            stars_phase=stars_phase, stars_speed=stars_speed,
            bayer=bayer.astype(np.float32),
            grain_frames=tuple(np.roll(bayer, k, axis=0).astype(np.float32) for k in range(4)),
            row_wave=row_wave.astype(np.float32),
        )

    @staticmethod
    def gaze_offset(yaw: float, pitch: float) -> tuple[float, float]:
        """Screen-space iris shift: positive yaw is RIGHT, positive pitch DOWN."""
        return 0.53 * math.sin(yaw), 0.36 * math.sin(pitch)

    def _draw_lashes(
        self,
        g: Geometry,
        lum: np.ndarray,
        upper_curve: np.ndarray,
        lower_curve: np.ndarray,
        lid_open: float,
        inside: np.ndarray,
    ):
        lashes = self._lash_data
        # Upper lashes are dense near the outer corners and curl into clumps.
        for prefix, curve, direction, width_gain in (
            ("upper", upper_curve - 0.018, -1.0, 1.0),
            ("lower", lower_curve + 0.014, 1.0, 0.70),
        ):
            x0 = lashes[f"{prefix}_x"]
            dx = lashes[f"{prefix}_dx"]
            dy = lashes[f"{prefix}_dy"]
            values = lashes[f"{prefix}_val"]
            base_y = np.interp(x0, np.linspace(-1.62, 1.62, g.sw), curve)
            px = x0[:, None] + dx
            py = base_y[:, None] + direction * dy
            col = np.rint(px / g.d + g.sw * 0.5).astype(np.int32)
            row = np.rint(py / g.d + g.sh * 0.5).astype(np.int32)
            valid = (col >= 0) & (col < g.sw) & (row >= 0) & (row < g.sh)
            rr = row[valid]
            cc = col[valid]
            if rr.size == 0:
                continue
            on_eye = inside[rr, cc]
            idx = rr * g.sw + cc
            flat = lum.ravel()
            dark_value = 0.010 if prefix == "upper" else 0.025
            bright_value = values[valid] * width_gain
            if np.any(on_eye):
                flat[idx[on_eye]] = np.minimum(flat[idx[on_eye]], dark_value)
            if np.any(~on_eye):
                np.maximum.at(flat, idx[~on_eye], bright_value[~on_eye])

    def render(
        self,
        t: float,
        yaw: float,
        pitch: float,
        pupil_scale: float,
        lid_open: float,
        threat: float,
        glitch: float,
    ) -> np.ndarray:
        g = self.geometries[self.preset]
        u = g.u
        v = g.v
        arch = g.arch
        ps = max(0.48, float(pupil_scale))
        pupil_r = PUPIL_BASE_RADIUS * ps
        warp_cone = 0.28

        # Positive pointer motion directly moves the iris in the same direction.
        gaze_x, gaze_y = self.gaze_offset(yaw, pitch)
        cos_yaw = max(0.80, math.cos(yaw))
        cos_pitch = max(0.84, math.cos(pitch))

        # Eye opening follows the palpebral arch; the upper lid is heavier.
        # These are 1-D screen-space curves, then broadcast over the sample rows.
        opening = float(np.clip(lid_open / 0.88, 0.02, 1.0))
        # Classic human palpebral fissure: pointed canthi, a fuller upper
        # arc and a shallower lower arc. This restores the earlier almond eye.
        arch_1d = np.clip(g.arch, 0.0, 1.0)
        midline_1d = (
            0.010 + 0.040 * (g.u_axis / EYE_RX)
            + 0.008 * np.sin(g.u_axis * 3.2)
        )
        upper = midline_1d - opening * 0.855 * np.power(arch_1d, 1.00)
        lower = midline_1d + opening * 0.590 * np.power(arch_1d, 1.08)
        upper += 0.060 * gaze_y * arch_1d
        lower += 0.040 * gaze_y * arch_1d
        upper_map = np.broadcast_to(upper[None, :], v.shape)
        lower_map = np.broadcast_to(lower[None, :], v.shape)
        aperture = (
            (u > -EYE_RX) & (u < EYE_RX)
            & (v > upper_map) & (v < lower_map)
        )

        # Start with a cathedral-blue negative space and engraved halo.
        lum = g.background.copy()
        family = np.zeros(g.u.shape, dtype=np.uint8)

        # Sculpted periocular tissue around both lids.
        skin_extent = (np.abs(u) < EYE_RX + 0.22) & (np.abs(v) < 0.98)
        upper_skin = v <= upper_map
        lower_skin = v >= lower_map
        skin_dist = np.where(upper_skin, upper_map - v, v - lower_map)
        skin_dist = np.maximum(skin_dist, 0.0)
        skin_noise = (g.pores - 0.5) * 0.055 + (g.wrinkles - 0.5) * 0.042
        skin_fade = np.exp(-skin_dist * 2.8)
        skin_lum = 0.012 + 0.165 * np.exp(-skin_dist * 4.7) + skin_noise * skin_fade
        fold_height = 0.095 + 0.17 * np.clip(arch, 0.0, 1.0)
        fold = np.exp(-((skin_dist - fold_height) / 0.013) ** 2)
        fold_shadow = np.exp(-((skin_dist - fold_height + 0.025) / 0.022) ** 2)
        secondary_fold = np.exp(-((skin_dist - fold_height - 0.060) / 0.010) ** 2)
        tertiary_crease = np.exp(-((skin_dist - fold_height - 0.105) / 0.018) ** 2)
        skin_lum += (0.13 * fold - 0.075 * fold_shadow
                     + 0.065 * secondary_fold - 0.035 * tertiary_crease)
        pore_sparkle = np.clip((g.pores - 0.74) * 0.30, 0.0, 0.065)
        skin_lum += pore_sparkle * np.exp(-skin_dist * 3.0)
        skin_mask = skin_extent & ~aperture & (skin_dist < 0.48)
        np.copyto(lum, np.clip(skin_lum, 0.008, 0.43), where=skin_mask)
        family[skin_mask] = 1

        # Spherical eyeball normals and view-dependent sclera projection.
        nx = g.nx
        ny = g.ny
        nz = g.nz
        cy = math.cos(yaw)
        sy = math.sin(yaw)
        cp = math.cos(pitch)
        sp = math.sin(pitch)
        # Rotate the surface frame; the gaze centre itself is screen-space calibrated.
        view_x = nx * cy - nz * sy
        view_z = nz * cy + nx * sy
        view_y = ny * cp - view_z * sp
        sx = np.clip((view_x * 0.46 + 0.5) * (TEXTURE_SIZE - 1), 0, TEXTURE_SIZE - 1).astype(np.int32)
        sy_idx = np.clip((view_y * 0.46 + 0.5) * (TEXTURE_SIZE - 1), 0, TEXTURE_SIZE - 1).astype(np.int32)
        sclera_lum = self.sclera[sy_idx, sx]
        vessel_ink = self.vessels[sy_idx, sx]
        sphere_shade = 0.71 + 0.29 * np.power(np.clip(nz, 0.0, 1.0), 1.4)
        # Capillaries are a separate optical layer, so their branching stays
        # visible after the luminance-to-glyph conversion.
        sclera_lum = sclera_lum * (1.0 - 0.91 * vessel_ink)
        sclera_lum = 0.22 + 0.78 * sclera_lum
        sclera_lum = sclera_lum * sphere_shade
        sclera_lum += 0.045 * (g.pores - 0.5)

        # Iris disk is projected from the same gaze centre used by the pupil.
        # cos() terms provide a restrained perspective squash at extreme gaze.
        dx = (u - gaze_x) * cos_yaw
        dy = (v - gaze_y) * cos_pitch
        radius = np.sqrt((dx / IRIS_RADIUS) ** 2 + (dy / (IRIS_RADIUS * 0.98)) ** 2)
        angle = np.arctan2(dy, dx)
        rad_warped = radius * (
            1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52
        )
        us = np.clip(0.5 + np.cos(angle) * rad_warped * 0.5, 0.0, 1.0)
        vs = np.clip(0.5 + np.sin(angle) * rad_warped * 0.5, 0.0, 1.0)
        tx = (us * (TEXTURE_SIZE - 1)).astype(np.int32)
        ty = (vs * (TEXTURE_SIZE - 1)).astype(np.int32)
        iris_texture = self.iris[ty, tx]
        bead = self.iris_bead[ty, tx]
        ripple = self.iris_ripple[ty, tx]

        iris_mask = aperture & (radius >= pupil_r) & (radius <= 1.035)
        pupil_mask = aperture & (radius < pupil_r)
        sclera_mask = aperture & (radius > 1.00)

        # Scleral limbal overlap: a short soft transition prevents a pasted-on disk.
        eye_lum = sclera_lum.copy()
        iris_light = np.clip(
            0.78 + 0.18 * np.clip((-dx * 0.5 + dy * 0.8) / IRIS_RADIUS, -0.4, 0.4)
            + 0.10 * threat,
            0.55, 1.12,
        )
        iris_texture = np.clip((iris_texture - 0.075) * 1.20, 0.0, 1.0)
        iris_lum = np.clip(iris_texture * iris_light, 0.0, 1.0)
        limb = np.clip((radius - 0.87) / 0.13, 0.0, 1.0)
        iris_lum *= 1.0 - 0.58 * limb
        iris_lum += 0.14 * np.exp(-((radius - 0.94) / 0.012) ** 2)

        # Pupil rim has a living, slightly scalloped border.
        pupil_edge = pupil_r * (1.0 + 0.018 * np.sin(3.0 * t)) + 0.014 * (ripple - 0.5)
        edge_dist = radius - pupil_edge
        pupil_rim = np.exp(-((edge_dist - 0.020) / 0.012) ** 2) * (0.28 + 0.52 * bead)
        iris_lum = np.maximum(iris_lum, pupil_rim)

        # Blend iris into sclera at the outer edge, then apply deep pupil.
        edge_alpha = np.clip((1.045 - radius) * 18.0, 0.0, 1.0)
        eye_lum += (iris_lum - eye_lum) * edge_alpha
        eye_lum[pupil_mask] = 0.006 + 0.010 * np.exp(-((radius[pupil_mask] / max(pupil_r, 1e-4)) ** 2) * 4.0)

        # Upper lid shadow across cornea and iris.
        shadow_depth = np.clip((v - upper_map) / 0.34, 0.0, 1.0)
        shadow = 0.18 + 0.82 * (shadow_depth * (2.0 - shadow_depth))
        eye_lum *= shadow
        eye_lum += 0.065 * np.exp(-((v - upper_map - 0.055) / 0.020) ** 2) * aperture

        np.copyto(lum, np.clip(eye_lum, 0.0, 1.0), where=aperture)
        family[aperture] = 2
        family[iris_mask] = 3
        family[pupil_mask] = 0

        # Dark limbal contour and radial ciliary fringe on the sclera boundary.
        limbal_shadow = aperture & (radius > 0.985) & (radius < 1.045)
        lum[limbal_shadow] *= 0.58

        # Wet meniscus along the lower lid; irregular micro highlights.
        wetline = aperture & (np.abs(v - lower_map + 0.014) < 0.018)
        wet_noise = 0.86 + 0.14 * g.pores
        lum[wetline] = np.maximum(lum[wetline], (0.70 * wet_noise[wetline]))
        family[wetline] = 4

        # Tear film glints and a gothic lancet-window reflection on the cornea.
        hx = gaze_x - 0.165
        hy = gaze_y - 0.205
        win_y = (v - hy) / 0.145
        win_x = (u - hx) / 0.105
        tapered_x = (np.abs(win_x) + 0.20 * win_y * win_y) * (1.0 + 0.10 * win_y)
        lancet = np.where(
            win_y < 0.0,
            (tapered_x + 0.16) ** 2 + (win_y * 1.02) ** 2 < 1.0,
            (np.abs(tapered_x) < 0.84) & (win_y < 0.86),
        )
        bars = (np.abs(win_x) < 0.065) | (np.abs(win_y - 0.27) < 0.045)
        window_reflection = lancet & ~bars & aperture
        window_alpha = 0.60 * float(smoothstep(0.10, 0.48, lid_open))
        lum[window_reflection] += window_alpha * (1.0 - lum[window_reflection])
        family[window_reflection] = 4

        main_glint = np.exp(-(((u - hx - 0.015) / 0.027) ** 2
                              + ((v - hy + 0.006) / 0.037) ** 2) * 2.0)
        secondary_glint = np.exp(-(((u - hx - 0.115) / 0.018) ** 2
                                   + ((v - hy + 0.095) / 0.022) ** 2) * 2.8)
        pin_glint = np.exp(-(((u - hx + 0.12) / 0.012) ** 2
                             + ((v - hy - 0.08) / 0.014) ** 2) * 2.0)
        highlight = np.maximum(main_glint, secondary_glint * 0.92)
        highlight = np.maximum(highlight, pin_glint * 0.72)
        highlight *= aperture
        lum = np.maximum(lum, highlight * 0.98)
        family[highlight > 0.30] = 4

        # Paired canthi: tear caruncle at the nasal corner and a smaller
        # lateral commissure, each with a wet highlight and a dark crease.
        canthus_left = np.hypot((u + 1.49) / 0.105, (v - 0.018) / 0.075)
        canthus_right = np.hypot((u - 1.49) / 0.085, (v + 0.006) / 0.060)
        left_mask = (canthus_left < 1.5) & (u < -1.32) & (np.abs(v) < 0.25)
        right_mask = (canthus_right < 1.45) & (u > 1.34) & (np.abs(v) < 0.22)
        caruncle = left_mask | right_mask
        caruncle_dist = np.where(left_mask, canthus_left, canthus_right)
        caruncle_lum = 0.15 + 0.25 * g.canthus_noise
        caruncle_lum += 0.40 * np.exp(-((caruncle_dist - 0.72) / 0.14) ** 2)
        caruncle_lum -= 0.13 * np.exp(-((caruncle_dist - 1.18) / 0.075) ** 2)
        lum[caruncle] = caruncle_lum[caruncle]
        family[caruncle] = 2

        # Sharp upper lash-root ink, a second fold and the lower wet rim.
        upper_root = aperture & (np.abs(v - upper_map - 0.003) < 0.013)
        upper_root |= aperture & (np.abs(v - upper_map - 0.022) < 0.006)
        lum[upper_root] *= 0.14
        family[upper_root] = 0
        lower_contour = aperture & (np.abs(v - lower_map + 0.040) < 0.009)
        lum[lower_contour] *= 0.64

        # Lashes are rasterized onto the same micro-sample field.
        self._draw_lashes(g, lum, upper, lower, lid_open, aperture)

        # Directional edge ink: vessels and iris fibres become slash glyphs
        # through the underlying shape matcher; local contrast is preserved.
        # Dither grain is static in four phases to avoid per-frame RNG work.
        phase = int(t * 11.0) & 3
        lum += (g.bayer - 0.5) * 0.030
        lum += (g.grain_frames[phase] - 0.5) * 0.010
        lum = np.clip(lum, 0.0, 1.0)

        # Glitch displacement is restricted to occasional scan bands; no full
        # frame np.roll is used. It happens before cell shape extraction.
        if glitch > 0.015:
            source = lum.copy()
            band_count = 2 + int(8.0 * glitch)
            for k in range(band_count):
                row0 = int(self.rng.integers(0, max(1, g.sh - 5)))
                row1 = min(g.sh, row0 + int(self.rng.integers(1, 4)) * MICRO_Y)
                shift = int(self.rng.integers(-18, 19) * glitch)
                if shift > 0:
                    lum[row0:row1, shift:] = source[row0:row1, :-shift]
                elif shift < 0:
                    lum[row0:row1, :shift] = source[row0:row1, -shift:]

        # 3x4 cell micro-pattern. A relative threshold makes the glyph carry
        # the actual local silhouette while `tone` retains the analogue value.
        cells = lum.reshape(g.rows, MICRO_Y, g.cols, MICRO_X).transpose(0, 2, 1, 3)
        mean = cells.mean(axis=(2, 3))
        peak = cells.max(axis=(2, 3))
        threshold = np.maximum(0.075, mean[..., None, None] * 0.96)
        occupied = cells > threshold
        bit_weights = (1 << np.arange(MICRO_X * MICRO_Y, dtype=np.uint16)).reshape(
            1, 1, MICRO_Y, MICRO_X
        )
        pattern_code = np.sum(
            occupied.astype(np.uint16) * bit_weights,
            axis=(2, 3),
            dtype=np.uint16,
        )
        glyph = self.shape_lut[pattern_code]

        # Tone combines mean body with local peaks so tiny capillaries/glints
        # remain visible instead of washing into their neighbours.
        tone_value = np.clip(mean * 0.56 + peak * 0.44, 0.0, 1.0)
        level = np.clip(
            np.power(tone_value, 0.82) * (TONE_LEVELS - 1),
            0,
            TONE_LEVELS - 1,
        ).astype(np.uint8)

        # Palette family is sampled from each cell's central micro sample.
        family_cells = family.reshape(
            g.rows, MICRO_Y, g.cols, MICRO_X
        )[:, MICRO_Y // 2, :, MICRO_X // 2].astype(np.uint8)
        family_cells = np.clip(family_cells, 0, len(PALETTES) - 1)

        # Bloom index from contrast between the brightest point and average.
        bloom_strength = np.clip((peak - mean - 0.10) * 7.0, 0.0, 3.0)
        bloom = bloom_strength.astype(np.uint8)

        # Twinkling stars in the outer frame. They are intentionally sparse.
        if g.stars_r.size:
            twinkle = np.sin(t * g.stars_speed + g.stars_phase)
            visible = twinkle > 0.64
            rr = g.stars_r[visible]
            cc = g.stars_c[visible]
            amp = (twinkle[visible] - 0.64) / 0.36
            star_chars = np.asarray(
                [GLYPH_INDEX["."], GLYPH_INDEX["+"], GLYPH_INDEX["*"]],
                dtype=np.uint8,
            )
            which = np.minimum((amp * 3.0).astype(np.int32), 2)
            glyph[rr, cc] = star_chars[which]
            level[rr, cc] = np.clip(12 + amp * 15, 0, TONE_LEVELS - 1).astype(np.uint8)
            family_cells[rr, cc] = 4
            bloom[rr, cc] = 1

        # Overdrive adds a mild chromatic energy lift without introducing red.
        if pupil_scale > 1.05:
            level = np.clip(
                level.astype(np.int16) + int(2 + 4 * threat),
                0,
                TONE_LEVELS - 1,
            ).astype(np.uint8)

        # Atlas indexing gives a packed uint32 BGRA cell, then transpose makes
        # the cell rows contiguous in the final top-down output image.
        tiles = self.atlas[family_cells, level, glyph, bloom]
        frame = tiles.transpose(0, 2, 1, 3).reshape(g.height, g.width).copy()

        # Pixel-space glitch and cyan/blue channel split after the atlas.
        power = max(float(glitch), float(threat) * 0.62 if pupil_scale > 1.05 else 0.0)
        if power > 0.02:
            if glitch > 0.02:
                pix_source = frame.copy()
                for _ in range(1 + int(5 * glitch)):
                    y0 = int(self.rng.integers(0, max(1, g.height - 2)))
                    y1 = min(g.height, y0 + int(self.rng.integers(1, 4)) * CELL_H)
                    shift = int(self.rng.integers(-24, 25) * glitch)
                    if shift > 0:
                        frame[y0:y1, shift:] = pix_source[y0:y1, :-shift]
                    elif shift < 0:
                        frame[y0:y1, :shift] = pix_source[y0:y1, -shift:]
            k = 1 + int(2.0 * power)
            channels = frame.view(np.uint8).reshape(g.height, g.width, 4)
            temp = channels.copy()
            # BGRA memory: offset blue and green only; red remains zero.
            channels[:, k:, 0] = temp[:, :-k, 0]
            channels[:, :-k, 1] = np.maximum(channels[:, :-k, 1], temp[:, k:, 1] // 2)
            channels[..., 2] = 0
            channels[..., 3] = 255

        return frame


# ---------------------------------------------------------------------------
# Win32 output
# ---------------------------------------------------------------------------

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


class GDIPresenter:
    """Persistent top-down 32-bit DIBSection presented with BitBlt."""

    def __init__(self, canvas: tk.Canvas):
        if not hasattr(ctypes, "WinDLL"):
            raise OSError("Win32 APIs are unavailable")
        from ctypes import wintypes

        self.canvas = canvas
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        def bind(dll, name, restype, *argtypes):
            fn = getattr(dll, name)
            fn.restype = restype
            fn.argtypes = argtypes
            return fn

        self.GetDC = bind(self.user32, "GetDC", wintypes.HDC, wintypes.HWND)
        self.ReleaseDC = bind(self.user32, "ReleaseDC", ctypes.c_int,
                              wintypes.HWND, wintypes.HDC)
        self.CreateCompatibleDC = bind(self.gdi32, "CreateCompatibleDC",
                                       wintypes.HDC, wintypes.HDC)
        self.CreateDIBSection = bind(
            self.gdi32, "CreateDIBSection", wintypes.HBITMAP,
            wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        )
        self.SelectObject = bind(self.gdi32, "SelectObject", wintypes.HANDLE,
                                 wintypes.HDC, wintypes.HANDLE)
        self.DeleteObject = bind(self.gdi32, "DeleteObject", wintypes.BOOL,
                                 wintypes.HANDLE)
        self.DeleteDC = bind(self.gdi32, "DeleteDC", wintypes.BOOL, wintypes.HDC)
        self.BitBlt = bind(
            self.gdi32, "BitBlt", wintypes.BOOL,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
        )

        self.memdc = self.CreateCompatibleDC(None)
        if not self.memdc:
            raise ctypes.WinError(ctypes.get_last_error())
        self.bitmap = None
        self.previous = None
        self.pixels = None
        self.buffer = None
        self.size = None

    def _release_bitmap(self):
        if self.bitmap:
            self.pixels = None
            self.buffer = None
            if self.previous:
                self.SelectObject(self.memdc, self.previous)
            self.DeleteObject(self.bitmap)
            self.bitmap = None
            self.previous = None
            self.size = None

    def _allocate(self, width: int, height: int):
        self._release_bitmap()
        header = BITMAPINFOHEADER(
            ctypes.sizeof(BITMAPINFOHEADER), width, -height,
            1, 32, BI_RGB, width * height * 4, 0, 0, 0, 0,
        )
        bits = ctypes.c_void_p()
        bitmap = self.CreateDIBSection(
            self.memdc, ctypes.byref(header), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0,
        )
        if not bitmap or not bits.value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.bitmap = bitmap
        self.previous = self.SelectObject(self.memdc, bitmap)
        if not self.previous:
            raise ctypes.WinError(ctypes.get_last_error())
        self.buffer = (ctypes.c_uint32 * (width * height)).from_address(bits.value)
        self.pixels = np.ctypeslib.as_array(self.buffer).reshape(height, width)
        self.size = (width, height)

    def present(self, frame: np.ndarray):
        height, width = frame.shape
        if self.size != (width, height):
            self._allocate(width, height)
        self.pixels[:] = frame
        hwnd = self.canvas.winfo_id()
        dc = self.GetDC(hwnd)
        if not dc:
            return
        try:
            if not self.BitBlt(dc, 0, 0, width, height,
                               self.memdc, 0, 0, SRCCOPY):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.ReleaseDC(hwnd, dc)

    def close(self):
        self._release_bitmap()
        if self.memdc:
            self.DeleteDC(self.memdc)
            self.memdc = None


# ---------------------------------------------------------------------------
# PNG fallback for non-Windows systems
# ---------------------------------------------------------------------------

def png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + tag + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def encode_png_bgra(frame: np.ndarray) -> bytes:
    height, width = frame.shape
    bgra = frame.view(np.uint8).reshape(height, width, 4)
    rgb = np.ascontiguousarray(bgra[..., 2::-1])
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(raw, 1))
        + png_chunk(b"IEND", b"")
    )


class PNGPresenter:
    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.photo = None
        self.item = canvas.create_image(0, 0, anchor="nw")

    def present(self, frame: np.ndarray):
        data = base64.b64encode(encode_png_bgra(frame)).decode("ascii")
        self.photo = tk.PhotoImage(master=self.canvas, data=data, format="png")
        self.canvas.itemconfigure(self.item, image=self.photo)

    def close(self):
        self.photo = None


# ---------------------------------------------------------------------------
# Application and interaction
# ---------------------------------------------------------------------------

class AzureEyeApp:
    def __init__(self):
        self._set_dpi_awareness()
        self.timer_api = self._begin_timer_period()
        self.renderer = CathedralEyeRenderer()
        self.root = tk.Tk()
        self.root.title("AZURE EYE :: Cathedral Optics")
        self.root.configure(bg="#000000")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(
            self.root, bg="#000000", highlightthickness=0, bd=0
        )
        self.canvas.pack()

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        fitting = [
            p for p, (cols, rows) in PRESETS.items()
            if cols * CELL_W <= screen_w - 8
            and rows * CELL_H + 50 <= screen_h - 8
        ]
        # Start with the fast preset so the first frame is never starved on
        # high-resolution displays. MAX/HIGH remain available via keys 1/2.
        self.set_preset(3 if 3 in fitting else (max(fitting) if fitting else 3))
        self.root.update_idletasks()
        self.presenter = self._make_presenter()

        now = time.perf_counter()
        self.start_time = now
        self.last_frame = now
        self.last_render = now - FRAME_INTERVAL
        self.last_hud = now
        self.frame_counter = 0
        self.fps = 60.0

        self.yaw = 0.0
        self.pitch = 0.0
        self.pupil = 0.82
        self.glitch = 0.0
        self.overdrive = False
        self.mouse_xy = (0, 0)
        self.mouse_inside = False
        self.manual_blink_start = -100.0
        self.auto_blink_start = -100.0
        self.next_blink = random.uniform(3.0, 6.0)
        self.saccade = (0.0, 0.0, 0.88)
        self.next_saccade = random.uniform(0.9, 2.2)
        self.running = True
        self.after_id = None
        self.last_frame_buffer = None
        self.low_fps_since = None
        self.auto_quality = True
        self.render_time_ema = 0.0

        self.root.bind("<KeyPress>", self.on_key)
        self.canvas.bind("<Motion>", self.on_mouse_motion)
        self.canvas.bind("<Enter>", self.on_mouse_enter)
        self.canvas.bind("<Leave>", self.on_mouse_leave)
        self.canvas.bind("<Expose>", self.on_expose)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def _set_dpi_awareness():
        if not hasattr(ctypes, "windll"):
            return
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    @staticmethod
    def _begin_timer_period():
        if not hasattr(ctypes, "windll"):
            return None
        try:
            winmm = ctypes.windll.winmm
            winmm.timeBeginPeriod(1)
            return winmm
        except Exception:
            return None

    def _make_presenter(self):
        if sys.platform.startswith("win") and hasattr(ctypes, "WinDLL"):
            try:
                return GDIPresenter(self.canvas)
            except Exception as exc:
                print(f"[GDI] Presenter fallback: {exc}", file=sys.stderr, flush=True)
        return PNGPresenter(self.canvas)

    def set_preset(self, number: int):
        self.renderer.preset = number
        g = self.renderer.geometries[number]
        self.canvas.configure(width=g.width, height=g.height)
        self.root.geometry(f"{g.width}x{g.height}")
        self.canvas.focus_set()

    def on_mouse_motion(self, event):
        self.mouse_inside = True

    def on_mouse_enter(self, event):
        self.mouse_inside = True

    def on_mouse_leave(self, event):
        self.mouse_inside = False

    def on_expose(self, event):
        if self.last_frame_buffer is not None and self.presenter is not None:
            try:
                self.presenter.present(self.last_frame_buffer)
            except Exception:
                pass

    def on_key(self, event):
        key = str(event.keysym).lower()
        if sys.platform.startswith("win"):
            key = {
                27: "escape", 32: "space", 71: "g", 79: "o",
                49: "1", 50: "2", 51: "3",
            }.get(int(getattr(event, "keycode", -1)), key)
        if key == "escape":
            self.close()
        elif key == "space":
            self.manual_blink_start = time.perf_counter() - self.start_time
        elif key == "g":
            self.glitch = 1.0
        elif key == "o":
            self.overdrive = not self.overdrive
        elif key in ("1", "2", "3"):
            self.set_preset(int(key))

    @staticmethod
    def blink_curve(age: float) -> float:
        if age < 0.0 or age >= 0.42:
            return 0.0
        if age < 0.085:
            x = age / 0.085
        elif age < 0.135:
            x = 1.0
        else:
            x = 1.0 - (age - 0.135) / 0.285
        x = float(np.clip(x, 0.0, 1.0))
        return x * x * (3.0 - 2.0 * x)

    def step(self, now: float, dt: float):
        t = now - self.start_time
        g = self.renderer.geometries[self.renderer.preset]

        # Use the Canvas client rectangle as the reference frame. This avoids
        # title-bar offsets and Windows screen scaling mistakes.
        pointer_x, pointer_y = self.root.winfo_pointerxy()
        self.mouse_xy = (pointer_x, pointer_y)
        canvas_x = self.canvas.winfo_rootx()
        canvas_y = self.canvas.winfo_rooty()
        mx = pointer_x - canvas_x
        my = pointer_y - canvas_y
        inside = 0 <= mx < g.width and 0 <= my < g.height
        self.mouse_inside = inside

        if inside:
            nx = (mx / max(1, g.width - 1)) * 2.0 - 1.0
            ny = (my / max(1, g.height - 1)) * 2.0 - 1.0
            # Positive X => positive yaw => positive screen-space iris offset.
            target_yaw = float(np.clip(nx * 0.48, -0.53, 0.53))
            target_pitch = float(np.clip(ny * 0.34, -0.38, 0.38))
            distance = min(1.0, math.hypot(nx * 0.92, ny * 0.98))
            pupil_target = 0.72 + 0.52 * (1.0 - distance) ** 2.0
            follow_rate = 13.0
        else:
            if t >= self.next_saccade:
                self.saccade = (
                    random.uniform(-0.22, 0.22),
                    random.uniform(-0.15, 0.15),
                    random.uniform(0.78, 0.98),
                )
                self.next_saccade = t + random.uniform(0.9, 2.2)
            target_yaw, target_pitch, pupil_target = self.saccade
            follow_rate = 10.0

        if self.overdrive:
            pupil_target = 1.38

        ease = 1.0 - math.exp(-dt * follow_rate)
        self.yaw += (target_yaw - self.yaw) * ease
        self.pitch += (target_pitch - self.pitch) * ease
        self.pupil += (pupil_target - self.pupil) * (1.0 - math.exp(-dt * 4.8))
        self.pupil = float(np.clip(self.pupil, 0.48, 1.45))

        if t >= self.next_blink:
            self.auto_blink_start = t
            self.next_blink = t + random.uniform(3.0, 6.0)
        blink = max(
            self.blink_curve(t - self.auto_blink_start),
            self.blink_curve(t - self.manual_blink_start),
        )
        threat = float(np.clip((self.pupil - 1.05) / 0.40, 0.0, 1.0))
        base_open = 0.78 + 0.025 * math.sin(t * 0.85) + 0.055 * threat
        lid_open = float(np.clip(base_open * (1.0 - blink), 0.02, 0.88))

        self.glitch = max(0.0, self.glitch - dt * 1.65)
        if self.pupil > 1.05 and random.random() < dt * 0.9:
            self.glitch = max(self.glitch, random.uniform(0.18, 0.42))

        frame = self.renderer.render(
            t, self.yaw, self.pitch, self.pupil,
            lid_open, threat, self.glitch,
        )
        self.last_frame_buffer = frame
        self.presenter.present(frame)
        self.frame_counter += 1

        if now - self.last_hud >= 0.5:
            measured = self.frame_counter / max(now - self.last_hud, 1e-6)
            # Keep the display meaningful even when the machine cannot sustain
            # the requested rate; never report 0 after a successfully drawn frame.
            self.fps = max(0.1, measured)
            if self.auto_quality and self.fps < 10.0 and self.renderer.preset != 3:
                if self.low_fps_since is None:
                    self.low_fps_since = now
                elif now - self.low_fps_since >= 1.2:
                    self.set_preset(self.renderer.preset + 1)
                    self.low_fps_since = None
            else:
                self.low_fps_since = None
            self.print_hud()
            self.frame_counter = 0
            self.last_hud = now

    def print_hud(self):
        if sys.stdout is None:
            return
        g = self.renderer.geometries[self.renderer.preset]
        x, y = self.mouse_xy
        label = " [OVERDRIVE]" if self.pupil > 1.05 else ""
        print(
            f"[ENGINE] Eye - Azure :: Cathedral Optics ({g.cols * g.rows:,} glyphs)\n"
            f"[SHADER] Layered Sapphire / Cyan Engraving | {self.fps:0.1f} FPS | Cursor Hook: ON\n"
            f"[MOUSE] x={x:04d} y={y:04d} | yaw={self.yaw:+0.2f} "
            f"pitch={self.pitch:+0.2f} | pupil={self.pupil:0.2f}{label} | {self.fps:0.1f} FPS",
            flush=True,
        )

    def tick(self):
        if not self.running:
            return
        now = time.perf_counter()
        elapsed = now - self.last_render
        if elapsed >= FRAME_INTERVAL:
            dt = min(0.1, now - self.last_frame)
            self.last_frame = now
            self.last_render = now
            frame_started = time.perf_counter()
            try:
                self.step(now, dt)
                spent = time.perf_counter() - frame_started
                self.render_time_ema = spent if self.render_time_ema <= 0.0 else (
                    self.render_time_ema * 0.86 + spent * 0.14
                )
            except tk.TclError:
                self.close()
                return
            except Exception as exc:
                print(f"[RENDER ERROR] {type(exc).__name__}: {exc}",
                      file=sys.stderr, flush=True)
            if self.auto_quality and self.renderer.preset == 1 and self.render_time_ema > 0.080:
                self.set_preset(2)
                self.render_time_ema = 0.0
            elif self.auto_quality and self.renderer.preset == 2 and self.render_time_ema > 0.055:
                self.set_preset(3)
                self.render_time_ema = 0.0
        if self.running:
            self.after_id = self.root.after(1, self.tick)

    def close(self):
        if not self.running:
            return
        self.running = False
        if self.after_id is not None:
            try:
                self.root.after_cancel(self.after_id)
            except tk.TclError:
                pass
            self.after_id = None
        if self.presenter is not None:
            try:
                self.presenter.close()
            except Exception:
                pass
            self.presenter = None
        if self.timer_api is not None:
            try:
                self.timer_api.timeEndPeriod(1)
            except Exception:
                pass
            self.timer_api = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self):
        self.tick()
        self.root.mainloop()


def main() -> int:
    try:
        app = AzureEyeApp()
        app.run()
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"AZURE EYE startup error: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
