#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Eye · Azure — 3D Spherical Gothic Xerox-Ink ASCII Eye (Blue Edition, 60 FPS Optimized)
--------------------------------------------------------------------------------------
Оптимизировано под 60 FPS:
- uint8-композитинг с предвычисленным фоном и glow-атласом (без full-res float/roll)
- np.searchsorted вместо цепочки np.where
- кэш геометрии и зерна
- Win32 GDI BitBlt + timeBeginPeriod(1) + DPI awareness
"""

import base64
import ctypes
from ctypes import wintypes
import math
import random
import struct
import sys
import time
import zlib
from typing import Dict, List, Tuple

import numpy as np

try:
    import tkinter as tk
except Exception:
    tk = None


# =====================================================================
#  WINDOWS: DPI AWARENESS + 1ms ТАЙМЕР
# =====================================================================
if sys.platform.startswith("win"):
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


# =====================================================================
#  КОНФИГУРАЦИЯ СЕТКИ И ГОЛУБОЙ ПАЛИТРЫ
# =====================================================================
GRID_W = 168
GRID_H = 74

SCALE_PRESETS = [
    (6, 8),    # 1008 x 592 (по умолчанию, как в макете)
    (8, 10),   # 1344 x 740 (ultra)
    (4, 6),    # 672 x 444 (compact)
]

PALETTE_DARK  = np.array([0.004, 0.008, 0.018], dtype=np.float32)
PALETTE_DEEP  = np.array([0.015, 0.065, 0.190], dtype=np.float32)
PALETTE_AZURE = np.array([0.060, 0.420, 0.950], dtype=np.float32)
PALETTE_CYAN  = np.array([0.280, 0.840, 1.000], dtype=np.float32)
PALETTE_ICE   = np.array([0.820, 0.960, 1.000], dtype=np.float32)
PALETTE_WHITE = np.array([1.000, 1.000, 1.000], dtype=np.float32)


# =====================================================================
#  5x7 БИТМАПНЫЕ ASCII-ГЛИФЫ
# =====================================================================
ASCII_GLYPHS: Dict[str, List[str]] = {
    ' ': ["     ", "     ", "     ", "     ", "     ", "     ", "     "],
    '.': ["     ", "     ", "     ", "     ", "     ", "     ", "  #  "],
    ',': ["     ", "     ", "     ", "     ", "     ", "  #  ", " #   "],
    ':': ["     ", "     ", "  #  ", "     ", "     ", "  #  ", "     "],
    ';': ["     ", "     ", "  #  ", "     ", "     ", "  #  ", " #   "],
    '-': ["     ", "     ", "     ", " ### ", "     ", "     ", "     "],
    '_': ["     ", "     ", "     ", "     ", "     ", "     ", "#####"],
    '~': ["     ", "     ", " ##  ", "#  ##", "     ", "     ", "     "],
    '=': ["     ", "     ", " ### ", "     ", " ### ", "     ", "     "],
    '+': ["     ", "  #  ", "  #  ", "#####", "  #  ", "  #  ", "     "],
    '*': ["     ", " # # ", "  #  ", "#####", "  #  ", " # # ", "     "],
    '/': ["    #", "    #", "   # ", "  #  ", " #   ", "#    ", "#    "],
    '\\': ["#    ", "#    ", " #   ", "  #  ", "   # ", "    #", "    #"],
    '|': ["  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "],
    'o': ["     ", "     ", " ### ", "#   #", "#   #", "#   #", " ### "],
    'O': [" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "],
    'x': ["     ", "     ", "#   #", " # # ", "  #  ", " # # ", "#   #"],
    'X': ["#   #", " # # ", "  #  ", "  #  ", "  #  ", " # # ", "#   #"],
    '#': [" # # ", " # # ", "#####", " # # ", "#####", " # # ", " # # "],
    '%': ["##  #", "## # ", "   # ", "  #  ", " #   ", " # ##", "#  ##"],
    '&': [" ##  ", "#  # ", "# #  ", " #   ", "# ## ", "#  # ", " ## #"],
    '@': [" ### ", "#   #", "# ###", "# # #", "# ###", "#    ", " ####"],
    '$': ["  #  ", " ####", "# #  ", " ### ", "  # #", "#### ", "  #  "],
    'M': ["#   #", "## ##", "# # #", "# # #", "#   #", "#   #", "#   #"],
    'W': ["#   #", "#   #", "#   #", "# # #", "# # #", "## ##", "#   #"],
    'N': ["#   #", "##  #", "# # #", "#  ##", "#   #", "#   #", "#   #"],
    'H': ["#   #", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"],
}


def build_glyph_atlases(cell_w: int, cell_h: int):
    """Строит uint8-атлас глифов (0/255) и предвычисленный glow-атлас."""
    names = list(ASCII_GLYPHS.keys())
    n = len(names)
    atlas = np.zeros((n, cell_h, cell_w), dtype=np.uint8)
    pad_x = max(0, (cell_w - 5) // 2)
    pad_y = max(0, (cell_h - 7) // 2)

    for idx, ch in enumerate(names):
        rows = ASCII_GLYPHS[ch]
        for r in range(7):
            ry = r + pad_y
            if ry >= cell_h:
                break
            row_str = rows[r]
            for c in range(5):
                if row_str[c] == '#':
                    cx = c + pad_x
                    if cx < cell_w:
                        atlas[idx, ry, cx] = 255

    # Предвычисленный ореол (дилатация 3x3)
    glow = np.zeros_like(atlas)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            sh = np.roll(np.roll(atlas, dy, axis=1), dx, axis=2)
            if dy == 1:
                sh[:, 0, :] = 0
            elif dy == -1:
                sh[:, -1, :] = 0
            if dx == 1:
                sh[:, :, 0] = 0
            elif dx == -1:
                sh[:, :, -1] = 0
            glow = np.maximum(glow, sh)
    # Яркость ореола ~35%
    glow = ((glow.astype(np.float32) * 0.35)).astype(np.uint8)

    name_to_idx = {name: i for i, name in enumerate(names)}
    return atlas, glow, names, name_to_idx


def encode_png_rgb(rgb_u8: np.ndarray) -> bytes:
    """PNG-фолбэк для не-Windows систем."""
    h, w, _ = rgb_u8.shape
    raw = np.zeros((h, 1 + w * 3), dtype=np.uint8)
    raw[:, 1:] = rgb_u8.reshape(h, w * 3)
    compressed = zlib.compress(raw.tobytes(), level=1)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


# =====================================================================
#  ПРОЦЕДУРНЫЕ ТЕКСТУРЫ
# =====================================================================
def _hash_noise2d(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.mod(np.sin(x * 127.1 + y * 311.7) * 43758.5453, 1.0)


def _value_noise2d(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    xi = np.floor(x).astype(np.int32)
    yi = np.floor(y).astype(np.int32)
    xf = x - xi
    yf = y - yi
    u = xf * xf * (3.0 - 2.0 * xf)
    v = yf * yf * (3.0 - 2.0 * yf)
    n00 = _hash_noise2d(xi.astype(np.float32), yi.astype(np.float32))
    n10 = _hash_noise2d((xi + 1).astype(np.float32), yi.astype(np.float32))
    n01 = _hash_noise2d(xi.astype(np.float32), (yi + 1).astype(np.float32))
    n11 = _hash_noise2d((xi + 1).astype(np.float32), (yi + 1).astype(np.float32))
    nx0 = n00 * (1.0 - u) + n10 * u
    nx1 = n01 * (1.0 - u) + n11 * u
    return nx0 * (1.0 - v) + nx1 * v


def _fbm(x: np.ndarray, y: np.ndarray, octaves: int = 5) -> np.ndarray:
    val = np.zeros_like(x, dtype=np.float32)
    amp = 0.5
    freq = 1.0
    for _ in range(octaves):
        val += amp * _value_noise2d(x * freq, y * freq)
        freq *= 2.03
        amp *= 0.5
    return val


def build_iris_texture(size: int = 768) -> np.ndarray:
    lin = np.linspace(-1.0, 1.0, size, dtype=np.float32)
    gx, gy = np.meshgrid(lin, lin)
    r = np.sqrt(gx * gx + gy * gy)
    ang = np.arctan2(gy, gx)
    ca, sa = np.cos(ang), np.sin(ang)

    warp = _fbm(gx * 6.0 + 1.3, gy * 6.0 - 2.1, octaves=4)
    ca_w = ca + (warp - 0.5) * 0.16
    sa_w = sa + (warp - 0.5) * 0.16

    fiber1 = _fbm(ca_w * 10.0 + r * 4.0, sa_w * 10.0 + r * 4.0, octaves=4)
    fiber2 = _fbm(ca_w * 32.0 + fiber1 * 2.4, sa_w * 32.0 + fiber1 * 2.4, octaves=4)
    fine = _fbm(ca_w * 76.0, sa_w * 76.0, octaves=3)

    colla_r = 0.42 + 0.05 * np.sin(ang * 15.0 + fiber1 * 5.0) + 0.025 * np.cos(ang * 33.0)
    colla_band = np.exp(-((r - colla_r) / 0.032) ** 2)

    crypt_n = _fbm(gx * 16.0 + 3.1, gy * 16.0 - 1.7, octaves=4)
    crypt_mask = np.clip((crypt_n - 0.54) * 5.5, 0.0, 1.0)
    crypt_zone = np.exp(-((r - 0.62) / 0.17) ** 2)
    crypts = crypt_mask * crypt_zone

    furrow = 0.5 + 0.5 * np.sin(r * 46.0 + fiber1 * 6.0)
    furrow *= np.exp(-((r - 0.74) / 0.15) ** 2)

    t_mid = np.clip((r - 0.16) / 0.68, 0.0, 1.0)
    col = (
        PALETTE_ICE * (1.0 - t_mid)[..., None] * 0.72
        + PALETTE_CYAN * (0.45 + 0.55 * np.sin(t_mid * math.pi))[..., None] * 0.85
        + PALETTE_AZURE * (t_mid ** 1.1)[..., None] * 1.05
        + PALETTE_DEEP * (t_mid ** 2.0)[..., None] * 0.75
    )

    strands = fiber1 * 0.42 + fiber2 * 0.38 + fine * 0.20
    col += (
        PALETTE_ICE * 0.55 * np.clip(strands - 0.42, 0.0, 1.0)[..., None]
        + PALETTE_CYAN * 0.45 * strands[..., None]
        - PALETTE_DARK * 0.65 * np.clip(0.48 - strands, 0.0, 1.0)[..., None]
    )

    col += PALETTE_ICE * (colla_band * (0.4 + 0.6 * fiber2))[..., None] * 0.75
    col *= 1.0 - 0.82 * crypts[..., None]

    spots = np.clip((_fbm(gx * 26.0, gy * 26.0, 3) - 0.66) * 9.0, 0.0, 1.0)
    col *= 1.0 - 0.65 * spots[..., None]
    col *= 1.0 - 0.30 * furrow[..., None]

    limbal = np.clip((r - 0.82) / 0.15, 0.0, 1.0) ** 1.4
    col = col * (1.0 - 0.92 * limbal[..., None]) + PALETTE_DARK * (0.92 * limbal[..., None])

    inner_rim = np.clip((0.24 - r) / 0.13, 0.0, 1.0)
    col *= 1.0 - 0.55 * inner_rim[..., None]

    return np.clip(col, 0.0, 1.0).astype(np.float32)


def build_sclera_texture(w: int = 768, h: int = 384) -> np.ndarray:
    x = np.linspace(-1.0, 1.0, w, dtype=np.float32)
    y = np.linspace(-0.5, 0.5, h, dtype=np.float32)
    gx, gy = np.meshgrid(x, y)

    base_n = _fbm(gx * 6.0 + 2.0, gy * 6.0 + 4.0, octaves=4)
    fine_n = _fbm(gx * 30.0, gy * 30.0, octaves=3)

    sclera = (
        np.array([0.52, 0.70, 0.84], dtype=np.float32)
        * (0.76 + 0.30 * base_n)[..., None]
    )

    warp_x = gx + 0.20 * _fbm(gx * 4.0, gy * 4.0, 3)
    warp_y = gy + 0.20 * _fbm(gx * 4.0 + 7.0, gy * 4.0 - 3.0, 3)

    n1 = _fbm(warp_x * 8.0, warp_y * 8.0, octaves=5)
    ridge1 = 1.0 - np.abs(n1 * 2.0 - 1.0)
    veins = np.clip((ridge1 - 0.82) * 7.5, 0.0, 1.0) ** 1.3

    n2 = _fbm(warp_x * 20.0 + 5.0, warp_y * 20.0 + 2.0, octaves=4)
    ridge2 = 1.0 - np.abs(n2 * 2.0 - 1.0)
    veins += np.clip((ridge2 - 0.86) * 9.5, 0.0, 1.0) ** 1.5 * 0.7
    veins = np.clip(veins, 0.0, 1.0)

    vein_col = np.array([0.06, 0.14, 0.36], dtype=np.float32)
    sclera = sclera * (1.0 - 0.78 * veins[..., None]) + vein_col * (0.78 * veins[..., None])

    vign = np.clip((np.abs(gx) - 0.30) / 0.70, 0.0, 1.0) ** 1.35
    sclera *= 1.0 - 0.68 * vign[..., None]
    sclera *= 0.86 + 0.28 * fine_n[..., None]

    return np.clip(sclera, 0.0, 1.0).astype(np.float32)


# =====================================================================
#  ДВИЖОК 3D-РЕНДЕРА (ОПТИМИЗИРОВАН)
# =====================================================================
class AzureEyeEngine:
    def __init__(self, cell_w: int = 6, cell_h: int = 8):
        self.cell_w = cell_w
        self.cell_h = cell_h
        self.img_w = GRID_W * cell_w
        self.img_h = GRID_H * cell_h

        self.glyph_atlas_u8, self.glyph_glow_u8, self.glyph_names, self.name_to_idx = (
            build_glyph_atlases(cell_w, cell_h)
        )
        self.iris_tex = build_iris_texture(768)
        self.sclera_tex = build_sclera_texture(768, 384)

        self.xs = np.arange(GRID_W, dtype=np.float32)
        self.ys = np.arange(GRID_H, dtype=np.float32)
        self.gx, self.gy = np.meshgrid(self.xs, self.ys)

        self.u = (self.gx - GRID_W * 0.5) / (GRID_W * 0.44)
        self.v_metric = (
            (self.gy - GRID_H * 0.5) * (cell_h / cell_w) / (GRID_W * 0.44)
        )

        # Кэш базовой геометрии (когда нет glitch-сдвига)
        self.base_arch = np.sqrt(np.clip(1.0 - (self.u / 1.10) ** 2, 0.0, 1.0))
        self.base_tilt = -0.09 * self.u
        self.base_u2 = self.u * self.u
        sx_b = self.u * 0.92
        sy_b = self.v_metric * 1.04
        self.base_nz = np.sqrt(np.clip(1.0 - (sx_b * sx_b + sy_b * sy_b) * 0.70, 0.06, 1.0))

        self.bg_hash = _hash_noise2d(self.gx * 1.7, self.gy * 2.3)
        self.bg_hash2 = _hash_noise2d(self.gx * 4.3 + 11.0, self.gy * 5.1 - 7.0)
        self.bg_grunge = _fbm(self.gx * 0.14 + 2.1, self.gy * 0.19 - 1.4, octaves=4)
        self.twinkle_phase = self.bg_hash * 31.4

        # Предвычисленный фон пиксельного уровня (uint8)
        bg_cell = np.repeat(
            np.repeat((PALETTE_DARK[None, None, :] * 0.55), GRID_H, axis=0),
            GRID_W,
            axis=1,
        )
        self.bg_full_u8 = np.repeat(
            np.repeat(bg_cell * 255.0, cell_h, axis=0),
            cell_w,
            axis=1,
        ).astype(np.uint8)

        # LUT для ореола (uint8 -> ~35%)
        self.glow_lut = (np.arange(256, dtype=np.float32) * 0.35).astype(np.uint8)

        # Предвычисленные 4 кадра зерна
        self.grain_frames = []
        for p in range(4):
            g = 0.90 + 0.20 * _hash_noise2d(
                self.gx + p * 31.0, self.gy - p * 17.0
            )
            self.grain_frames.append(g.astype(np.float32))

        # Тоновая шкала: пороги и LUT индексов глифов
        ramp_chars = [
            '.', ',', ':', ';', '-', '~', '+', '=',
            '*', 'x', 'X', 'o', '#', '%', '&', 'M', 'W', '@',
        ]
        self.ramp_thresholds = np.array([
            0.045, 0.11, 0.17, 0.23, 0.29, 0.35,
            0.41, 0.47, 0.53, 0.59, 0.65, 0.71,
            0.76, 0.81, 0.86, 0.90, 0.94, 0.97,
        ], dtype=np.float32)
        self.ramp_lut = np.array(
            [self.name_to_idx[' ']] + [self.name_to_idx[c] for c in ramp_chars],
            dtype=np.int32,
        )

        # Индексы для направленных глифов
        self.idx_dash = self.name_to_idx['-']
        self.idx_slash = self.name_to_idx['/']
        self.idx_bslash = self.name_to_idx['\\']
        self.idx_pipe = self.name_to_idx['|']
        self.idx_space = self.name_to_idx[' ']
        self.idx_hash = self.name_to_idx['#']
        self.idx_at = self.name_to_idx['@']

        # Кэш координат сетки для сэмплинга
        self._th_i, self._tw_i = self.iris_tex.shape[:2]
        self._th_s, self._tw_s = self.sclera_tex.shape[:2]

    def _sample_iris(self, u_samp: np.ndarray, v_samp: np.ndarray) -> np.ndarray:
        ix = np.clip((u_samp * (self._tw_i - 1)).astype(np.int32), 0, self._tw_i - 1)
        iy = np.clip((v_samp * (self._th_i - 1)).astype(np.int32), 0, self._th_i - 1)
        return self.iris_tex[iy, ix]

    def _sample_sclera(self, u_norm: np.ndarray, v_norm: np.ndarray) -> np.ndarray:
        ix = np.clip((u_norm * 0.5 + 0.5) * (self._tw_s - 1), 0, self._tw_s - 1).astype(np.int32)
        iy = np.clip((v_norm * 0.5 + 0.5) * (self._th_s - 1), 0, self._th_s - 1).astype(np.int32)
        return self.sclera_tex[iy, ix]

    def render_frame(
        self,
        t: float,
        yaw: float,
        pitch: float,
        pupil_scale: float,
        lid_open: float,
        threat: float,
        glitch: float = 0.0,
        frame_idx: int = 0,
    ) -> Tuple[np.ndarray, np.ndarray]:
        if glitch > 0.01:
            row_shift = np.where(
                self.bg_hash > 0.80,
                (self.bg_hash2 - 0.5) * glitch * 14.0,
                0.0,
            ).astype(np.float32)
            u = self.u + row_shift
            arch = np.sqrt(np.clip(1.0 - (u / 1.10) ** 2, 0.0, 1.0))
            tilt = -0.09 * u
            u2 = u * u
            sx = u * 0.92
            sy = self.v_metric * 1.04
            nz = np.sqrt(np.clip(1.0 - (sx * sx + sy * sy) * 0.70, 0.06, 1.0))
        else:
            u = self.u
            arch = self.base_arch
            tilt = self.base_tilt
            u2 = self.base_u2
            nz = self.base_nz

        v_met = self.v_metric

        # Форма век
        y_top = -(0.84 * arch * lid_open) + 0.05 * u2 + tilt
        y_bot = +(0.74 * arch * lid_open) + 0.09 * u2 + tilt

        inside = (np.abs(u) < 1.10) & (v_met >= y_top) & (v_met <= y_bot)
        d_top = v_met - y_top
        d_bot = y_bot - v_met

        yaw_off = float(np.clip(yaw * 0.36, -0.44, 0.44))
        pitch_off = float(np.clip(pitch * 0.32, -0.38, 0.38))

        ix = u - yaw_off
        iy = v_met - pitch_off

        persp = 1.0 / (1.0 + 0.20 * (ix * yaw_off + iy * pitch_off))
        rx = ix * persp
        ry = iy * persp * 1.12

        rad = np.sqrt(rx * rx + ry * ry)
        ang = np.arctan2(ry, rx)

        ps = max(0.48, pupil_scale)
        warp_cone = 0.28
        pupil_r = 0.36 * ps
        rad_warped = rad * (1.0 + warp_cone * (1.0 / ps - 1.0) * 0.52)

        u_samp = 0.50 + np.cos(ang) * rad_warped
        v_samp = 0.50 + np.sin(ang) * rad_warped
        ref_iris_rgb = self._sample_iris(u_samp, v_samp)
        ref_lum = (
            0.30 * ref_iris_rgb[..., 0]
            + 0.59 * ref_iris_rgb[..., 1]
            + 0.11 * ref_iris_rgb[..., 2]
        )

        iris_radius = 0.78
        limbus_width = 0.12
        pupil_edge = pupil_r * (1.0 + 0.055 * np.sin(ang * 26.0 + t * 0.4))

        is_iris = rad < iris_radius
        is_pupil = rad < pupil_edge
        is_limbus = (rad >= iris_radius - limbus_width) & (rad < iris_radius)

        # Фон + звёзды
        rgb = np.zeros((GRID_H, GRID_W, 3), dtype=np.float32)

        stars = np.where(
            (self.bg_hash > 0.952) & (self.bg_hash2 > 0.38),
            (self.bg_hash2 - 0.38) * 1.8,
            0.0,
        ).astype(np.float32)
        stars += np.where(self.bg_hash2 > 0.980, 0.9, 0.0).astype(np.float32)
        stars *= 0.55 + 0.45 * np.sin(t * 2.2 + self.twinkle_phase)
        rgb += stars[..., None] * (PALETTE_AZURE * 0.65 + PALETTE_ICE * 0.35)

        bg_vign = np.exp(-((u * 0.62) ** 2 + (v_met * 0.52) ** 2))
        rgb += (PALETTE_DEEP * 0.14)[None, None, :] * bg_vign[..., None]

        # Склера
        sclera_col = self._sample_sclera(u * 0.9, v_met * 0.9)
        ndotl = np.clip(0.52 + 0.48 * (0.62 * nz - 0.35 * u - 0.25 * v_met), 0.12, 1.15)
        lid_ao = np.clip((v_met - y_top) / 0.26, 0.0, 1.0) ** 0.60
        sclera_col *= ndotl[..., None] * (0.32 + 0.68 * lid_ao[..., None])

        near_limbus = np.exp(-((rad - iris_radius) / 0.13) ** 2)
        sclera_col += PALETTE_CYAN * (near_limbus * 0.16)[..., None]

        # Радужка
        iris_shade = np.clip(0.84 + 0.30 * nz - 0.18 * ry, 0.28, 1.25)
        iris_ao = np.clip((v_met - y_top) / 0.20, 0.0, 1.0) ** 0.55
        iris_col = ref_iris_rgb * iris_shade[..., None] * (0.40 + 0.60 * iris_ao[..., None])

        iris_glow = np.exp(-((rad - 0.50) / 0.22) ** 2) * (0.55 + 0.45 * ref_lum)
        iris_col += PALETTE_CYAN * (iris_glow * 0.48)[..., None]
        iris_col += PALETTE_AZURE * (iris_glow * 0.28 * (1.0 - ref_lum))[..., None]

        limb_mask = np.clip((rad - (iris_radius - limbus_width)) / limbus_width, 0.0, 1.0)
        iris_col = (
            iris_col * (1.0 - 0.86 * limb_mask[..., None])
            + PALETTE_DARK * (0.86 * limb_mask[..., None])
        )

        # Зрачок
        pupil_rim = np.exp(-((rad - pupil_edge) / 0.032) ** 2)
        pupil_col = np.zeros_like(iris_col) + PALETTE_DARK * 0.22
        pupil_col += PALETTE_DEEP * (
            0.08 * (1.0 - np.clip(rad / np.maximum(pupil_edge, 1e-4), 0.0, 1.0))
        )[..., None]
        pupil_col += PALETTE_AZURE * (pupil_rim * 0.28)[..., None]

        # Блик
        hl_x = -0.19 - yaw_off * 0.24
        hl_y = -0.16 - pitch_off * 0.24
        d_hl = np.sqrt((u - hl_x) ** 2 + (v_met - hl_y) ** 2)
        spec_main = np.exp(-(d_hl / 0.090) ** 2.2)
        spec_core = np.exp(-(d_hl / 0.042) ** 2.0)

        d_hl2 = np.sqrt(
            (u - (0.24 - yaw_off * 0.20)) ** 2
            + (v_met - (0.18 - pitch_off * 0.20)) ** 2
        )
        spec_sec = np.exp(-(d_hl2 / 0.11) ** 2.2) * 0.30

        # Сборка глаза in-place
        eye_col = sclera_col
        np.copyto(eye_col, iris_col, where=is_iris[..., None])
        limbus_col = iris_col * 0.30 + PALETTE_DARK * 0.70
        np.copyto(eye_col, limbus_col, where=is_limbus[..., None])
        np.copyto(eye_col, pupil_col, where=is_pupil[..., None])

        eye_col += PALETTE_ICE * (spec_main * 0.98)[..., None]
        eye_col += PALETTE_WHITE * (spec_core * 1.15)[..., None]
        eye_col += PALETTE_CYAN * spec_sec[..., None]

        # Веки и ресницы
        upper_lash = np.exp(-((d_top - 0.012) / 0.036) ** 2) * (np.abs(u) < 1.14)
        lash_teeth = 0.5 + 0.5 * np.sin(u * 72.0 + 1.3) * np.cos(u * 27.0)
        lash_mask = (
            (d_top > -0.12) & (d_top < 0.055) & (np.abs(u) < 1.08) & (lash_teeth > 0.28)
        )
        upper_shadow = np.clip((0.20 - d_top) / 0.20, 0.0, 1.0) * (d_top < 0.20)

        lower_rim = np.exp(-((d_bot - 0.010) / 0.028) ** 2) * (np.abs(u) < 1.07)
        lower_wet = (
            np.exp(-((d_bot - 0.042) / 0.042) ** 2)
            * np.clip(0.55 + 0.45 * np.cos(u * 2.5), 0.0, 1.0)
        )

        eye_col *= 1.0 - 0.62 * upper_shadow[..., None]
        eye_col *= 1.0 - 0.88 * upper_lash[..., None]
        eye_col *= 1.0 - 0.68 * lash_mask[..., None]
        eye_col *= 1.0 - 0.82 * lower_rim[..., None]
        eye_col += PALETTE_CYAN * (lower_wet * 0.18)[..., None]

        outer_glow = np.exp(-((rad - iris_radius) / 0.34) ** 2) * 0.11
        eye_col += PALETTE_AZURE * outer_glow[..., None]

        np.copyto(rgb, eye_col, where=inside[..., None])

        # Контур века
        contour_top = (np.abs(d_top) < 0.040) & (np.abs(u) < 1.10) & (~inside)
        contour_bot = (np.abs(d_bot) < 0.034) & (np.abs(u) < 1.10) & (~inside)
        contour = contour_top | contour_bot
        np.copyto(rgb, PALETTE_DARK * 0.45, where=contour[..., None])

        # Гранж вне глаза
        grunge_thresh = 0.56 - 0.07 * np.exp(-((u * 0.7) ** 2 + (v_met * 0.6) ** 2))
        grunge = (
            (~inside)
            & (self.bg_grunge > grunge_thresh)
            & (np.abs(u) < 1.12)
            & (np.abs(v_met) < 1.08)
        )
        if np.any(grunge):
            grunge_fade = np.clip((self.bg_grunge[grunge] - grunge_thresh[grunge]) * 6.0, 0.0, 1.0)
            grunge_col = PALETTE_AZURE * 0.45 + PALETTE_DEEP * 0.55
            rgb[grunge] += grunge_fade[:, None] * 0.65 * grunge_col[None, :]

        if threat > 0.01:
            rgb += PALETTE_CYAN * (threat * 0.10 * np.exp(-(rad * 1.4) ** 2))[..., None]

        # Хроматическая аберрация
        chroma = max(glitch * 0.9, max(0.0, pupil_scale - 1.00) * 0.8)
        if chroma > 0.02:
            shift_px = int(round(chroma * 3.0))
            if shift_px > 0:
                r_shift = np.roll(rgb[..., 0], -shift_px, axis=1)
                b_shift = np.roll(rgb[..., 2], shift_px, axis=1)
                rgb[..., 0] = rgb[..., 0] * (1.0 - chroma * 0.4) + r_shift * (chroma * 0.4)
                rgb[..., 2] = rgb[..., 2] * (1.0 - chroma * 0.4) + b_shift * (chroma * 0.4)

        # --- Квантование в глифы ---
        lum = 0.25 * rgb[..., 0] + 0.55 * rgb[..., 1] + 0.20 * rgb[..., 2]
        tone = np.clip((lum - 0.035) * 1.65, 0.0, 1.0)
        tone = tone * tone * (3.0 - 2.0 * tone)

        # Быстрый выбор базового глифа через searchsorted
        pos = np.searchsorted(self.ramp_thresholds, tone, side='right')
        glyph_idx = self.ramp_lut[pos].copy()

        # Контуры и направления (без np.gradient)
        sx_diff = np.diff(lum, axis=1, prepend=lum[:, :1])
        sy_diff = np.diff(lum, axis=0, prepend=lum[:1, :]) * (self.cell_h / self.cell_w)
        dx_g = np.abs(sx_diff)
        dy_g = np.abs(sy_diff)
        edge_strength = np.hypot(dx_g, dy_g)

        strong = (edge_strength > 0.065) & (tone > 0.16)
        if np.any(strong):
            ang_edge = np.arctan2(sy_diff, sx_diff)
            aa = np.abs(ang_edge)
            glyph_idx[strong & (aa < 0.62)] = self.idx_dash
            glyph_idx[strong & (ang_edge >= 0.62) & (ang_edge < 2.15)] = self.idx_slash
            glyph_idx[strong & (ang_edge <= -0.62) & (ang_edge > -2.15)] = self.idx_bslash
            glyph_idx[strong & (aa >= 2.15)] = self.idx_pipe

        deep_pupil = is_pupil & (spec_core < 0.12) & (spec_main < 0.25)
        glyph_idx[deep_pupil] = self.idx_space
        glyph_idx[spec_core > 0.34] = self.idx_at
        glyph_idx[(spec_main > 0.42) & (spec_core <= 0.34) & (spec_core > 0.12)] = self.idx_hash

        # Цвет глифов (in-place)
        rgb *= 1.42
        np.clip(rgb, 0.0, 1.0, out=rgb)

        rgb[spec_core > 0.30] = PALETTE_WHITE
        mask_ice = (spec_main > 0.30) & (spec_core <= 0.30)
        rgb[mask_ice] = PALETTE_ICE

        dark_mask = (tone > 0.04) & (tone < 0.40)
        if np.any(dark_mask):
            rgb[dark_mask] = rgb[dark_mask] * 0.78 + PALETTE_AZURE * 0.22

        grain = self.grain_frames[frame_idx & 3]
        rgb *= grain[..., None]
        np.clip(rgb, 0.0, 1.0, out=rgb)

        return rgb, glyph_idx

    def composite_to_image(self, glyph_rgb: np.ndarray, glyph_idx: np.ndarray) -> np.ndarray:
        """
        Быстрый uint8-композитинг:
        - фон предвычислен;
        - маска глифа копирует цвет только в активные пиксели;
        - ореол берётся из предвычисленного glow-атласа.
        """
        glyph_rgb_u8 = (glyph_rgb * 255.0 + 0.5).astype(np.uint8)

        masks = self.glyph_atlas_u8[glyph_idx]
        mask_full = masks.transpose(0, 2, 1, 3).reshape(self.img_h, self.img_w)
        mask_bool = mask_full > 127

        col_full = np.repeat(
            np.repeat(glyph_rgb_u8, self.cell_h, axis=0),
            self.cell_w,
            axis=1,
        )

        img = self.bg_full_u8.copy()
        np.copyto(img, col_full, where=mask_bool[..., None])

        # Ореол вокруг активных пикселей (без full-res roll)
        gmasks = self.glyph_glow_u8[glyph_idx]
        gmask_full = gmasks.transpose(0, 2, 1, 3).reshape(self.img_h, self.img_w)
        gmask_bool = (gmask_full > 15) & (~mask_bool)
        if np.any(gmask_bool):
            glow_col = self.glow_lut[glyph_rgb_u8]
            glow_full = np.repeat(
                np.repeat(glow_col, self.cell_h, axis=0),
                self.cell_w,
                axis=1,
            )
            np.copyto(img, glow_full, where=gmask_bool[..., None])

        return img


# =====================================================================
#  WIN32 GDI BLITTER
# =====================================================================
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class Win32GdiBlitter:
    def __init__(self, hwnd: int, width: int, height: int):
        self.hwnd = hwnd
        self.w = width
        self.h = height

        self.gdi32 = ctypes.windll.gdi32
        self.user32 = ctypes.windll.user32

        self.gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self.gdi32.CreateCompatibleDC.restype = wintypes.HDC

        self.gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.c_void_p,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        self.gdi32.CreateDIBSection.restype = wintypes.HBITMAP

        self.gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        self.gdi32.SelectObject.restype = wintypes.HGDIOBJ

        self.gdi32.BitBlt.argtypes = [
            wintypes.HDC,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC,
            ctypes.c_int, ctypes.c_int,
            wintypes.DWORD,
        ]
        self.gdi32.BitBlt.restype = wintypes.BOOL

        self.user32.GetDC.argtypes = [wintypes.HWND]
        self.user32.GetDC.restype = wintypes.HDC
        self.user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.user32.ReleaseDC.restype = ctypes.c_int

        self.mem_dc = self.gdi32.CreateCompatibleDC(0)

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = width
        bmi.biHeight = -height
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0
        bmi.biSizeImage = width * height * 4

        bits_ptr = ctypes.c_void_p()
        self.hbitmap = self.gdi32.CreateDIBSection(
            self.mem_dc,
            ctypes.byref(bmi),
            0,
            ctypes.byref(bits_ptr),
            None,
            0,
        )
        self.old_bmp = self.gdi32.SelectObject(self.mem_dc, self.hbitmap)

        buf_type = ctypes.c_uint8 * (width * height * 4)
        self.buf = buf_type.from_address(bits_ptr.value)
        self.bgra = np.frombuffer(self.buf, dtype=np.uint8).reshape(height, width, 4)
        self.bgra[..., 3] = 255

    def present(self, rgb_u8: np.ndarray):
        self.bgra[..., 0] = rgb_u8[..., 2]
        self.bgra[..., 1] = rgb_u8[..., 1]
        self.bgra[..., 2] = rgb_u8[..., 0]

        hdc = self.user32.GetDC(self.hwnd)
        if hdc:
            self.gdi32.BitBlt(hdc, 0, 0, self.w, self.h, self.mem_dc, 0, 0, 0x00CC0020)
            self.user32.ReleaseDC(self.hwnd, hdc)

    def close(self):
        try:
            self.gdi32.SelectObject(self.mem_dc, self.old_bmp)
            self.gdi32.DeleteObject(self.hbitmap)
            self.gdi32.DeleteDC(self.mem_dc)
        except Exception:
            pass


# =====================================================================
#  GUI-ПРИЛОЖЕНИЕ
# =====================================================================
class EyeApp:
    def __init__(self, root: tk.Tk, scale_idx: int = 0):
        self.root = root
        self.scale_idx = scale_idx
        self.cell_w, self.cell_h = SCALE_PRESETS[scale_idx]
        self.engine = AzureEyeEngine(self.cell_w, self.cell_h)

        self.root.title("Eye · Azure [Gothic 3D ASCII]")
        self.root.configure(bg="#000000")
        self.root.resizable(False, False)

        self.img_w = self.engine.img_w
        self.img_h = self.engine.img_h

        self.canvas = tk.Canvas(
            root,
            width=self.img_w,
            height=self.img_h,
            bg="#000000",
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.root.update_idletasks()

        self.blitter = None
        self._photo = None
        self._img_item = None

        if sys.platform.startswith("win"):
            try:
                hwnd = self.canvas.winfo_id()
                self.blitter = Win32GdiBlitter(hwnd, self.img_w, self.img_h)
            except Exception as e:
                print(f"[WARN] Win32 GDI init failed: {e}")

        if self.blitter is None:
            self._photo = tk.PhotoImage(width=self.img_w, height=self.img_h)
            self._img_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

        self.mouse_x = self.img_w * 0.5
        self.mouse_y = self.img_h * 0.5
        self.mouse_inside = False
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.yaw = 0.0
        self.pitch = 0.0
        self.pupil_scale = 0.86
        self.target_pupil = 0.86
        self.threat = 0.0
        self.glitch = 0.0
        self.force_overdrive = False

        self.next_blink = time.perf_counter() + random.uniform(2.5, 4.5)
        self.blink_start = -1.0
        self.blink_duration = 0.22
        self.lid_open = 0.88

        self.next_wander = time.perf_counter() + 0.8

        self.t0 = time.perf_counter()
        self.last_render = self.t0
        self.frames = 0
        self.fps = 60.0
        self.last_hud = 0.0
        self.auto_glitch_at = time.perf_counter() + 4.5
        self.frame_counter = 0

        self.root.bind("<Motion>", self._on_mouse_move)
        self.root.bind("<Leave>", self._on_mouse_leave)
        self.root.bind("<Enter>", self._on_mouse_enter)
        self.root.bind("<space>", self._trigger_blink)
        self.root.bind("<KeyPress-g>", self._trigger_glitch)
        self.root.bind("<KeyPress-o>", self._toggle_overdrive)
        self.root.bind("<KeyPress-1>", lambda e: self._set_scale(0))
        self.root.bind("<KeyPress-2>", lambda e: self._set_scale(1))
        self.root.bind("<KeyPress-3>", lambda e: self._set_scale(2))
        self.root.bind("<Escape>", lambda e: self._on_close())

        total_glyphs = GRID_W * GRID_H
        print(f"[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII ({total_glyphs:,} glyphs)")
        print("[SHADER] Gothic 3-Tone Blue Xerox Ramp | 60.0 FPS | Cursor Hook: ON")

        self.root.after(1, self._loop)

    def _rebuild_engine(self, scale_idx: int):
        if scale_idx == self.scale_idx:
            return
        if self.blitter is not None:
            self.blitter.close()
            self.blitter = None

        self.canvas.pack_forget()
        self.canvas.destroy()

        self.scale_idx = scale_idx
        self.cell_w, self.cell_h = SCALE_PRESETS[scale_idx]
        self.engine = AzureEyeEngine(self.cell_w, self.cell_h)
        self.img_w = self.engine.img_w
        self.img_h = self.engine.img_h

        self.canvas = tk.Canvas(
            self.root,
            width=self.img_w,
            height=self.img_h,
            bg="#000000",
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.root.update_idletasks()

        if sys.platform.startswith("win"):
            try:
                self.blitter = Win32GdiBlitter(
                    self.canvas.winfo_id(), self.img_w, self.img_h
                )
            except Exception:
                self.blitter = None

        if self.blitter is None:
            self._photo = tk.PhotoImage(width=self.img_w, height=self.img_h)
            self._img_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

    def _set_scale(self, idx: int):
        if 0 <= idx < len(SCALE_PRESETS):
            self._rebuild_engine(idx)

    def _on_mouse_move(self, event):
        self.mouse_x = float(event.x)
        self.mouse_y = float(event.y)
        self.mouse_inside = True

    def _on_mouse_leave(self, _event):
        self.mouse_inside = False

    def _on_mouse_enter(self, _event):
        self.mouse_inside = True

    def _trigger_blink(self, _event):
        if self.blink_start < 0.0:
            self.blink_start = time.perf_counter()

    def _trigger_glitch(self, _event):
        self.glitch = 1.0

    def _toggle_overdrive(self, _event):
        self.force_overdrive = not self.force_overdrive

    def _present(self, rgb_u8: np.ndarray):
        if self.blitter is not None:
            self.blitter.present(rgb_u8)
        elif self._photo is not None:
            png_bytes = encode_png_rgb(rgb_u8)
            b64 = base64.b64encode(png_bytes).decode("ascii")
            try:
                self._photo.configure(data=b64)
            except tk.TclError:
                self._photo = tk.PhotoImage(data=b64)
                self.canvas.itemconfig(self._img_item, image=self._photo)

    def _loop(self):
        now = time.perf_counter()
        target_dt = 1.0 / 60.0

        # Ограничение частоты: не рендерим чаще 60 FPS
        if now - self.last_render < target_dt - 0.0015:
            self.root.after(1, self._loop)
            return

        dt = min(0.08, now - self.last_render)
        self.last_render = now
        t = now - self.t0
        self.frame_counter += 1

        if self.mouse_inside:
            nx = (self.mouse_x - self.img_w * 0.5) / (self.img_w * 0.48)
            ny = (self.mouse_y - self.img_h * 0.5) / (self.img_h * 0.48)
            nx = max(-1.0, min(1.0, nx))
            ny = max(-1.0, min(1.0, ny))

            self.target_yaw = nx * 1.15
            self.target_pitch = ny * 1.05

            center_dist = math.hypot(nx, ny)
            self.target_pupil = 0.88 + 0.28 * max(0.0, 1.0 - center_dist * 1.15)
            self.threat = max(0.0, 0.35 - center_dist * 0.5)
            self.next_wander = now + 1.4
        else:
            if now >= self.next_wander:
                self.target_yaw = random.uniform(-0.65, 0.65)
                self.target_pitch = random.uniform(-0.48, 0.48)
                self.target_pupil = random.uniform(0.78, 0.98)
                self.threat = 0.0
                self.next_wander = now + random.uniform(0.9, 2.2)

        if self.force_overdrive:
            self.target_pupil = 1.11
            self.threat = 0.6

        smooth = 1.0 - math.exp(-9.0 * dt)
        self.yaw += (self.target_yaw - self.yaw) * smooth
        self.pitch += (self.target_pitch - self.pitch) * smooth
        self.pupil_scale += (self.target_pupil - self.pupil_scale) * smooth

        self.glitch = max(0.0, self.glitch - dt * 2.5)

        if self.pupil_scale > 1.05 and now >= self.auto_glitch_at:
            self.glitch = max(self.glitch, 0.75)
            self.auto_glitch_at = now + random.uniform(1.6, 3.2)

        if self.blink_start < 0.0 and now >= self.next_blink:
            self.blink_start = now
            self.next_blink = now + random.uniform(3.0, 6.0)

        if self.blink_start >= 0.0:
            p = (now - self.blink_start) / self.blink_duration
            if p >= 1.0:
                self.blink_start = -1.0
                manual_blink = 0.0
            else:
                if p < 0.36:
                    m = p / 0.36
                else:
                    m = 1.0 - (p - 0.36) / 0.64
                m = max(0.0, min(1.0, m))
                manual_blink = m * m * (3.0 - 2.0 * m)
        else:
            manual_blink = 0.0

        base_open = 0.88 + 0.015 * math.sin(t * 1.6)
        lid_open = float(np.clip(base_open * (1.0 - manual_blink), 0.02, 0.88))

        glyph_rgb, glyph_idx = self.engine.render_frame(
            t=t,
            yaw=self.yaw,
            pitch=self.pitch,
            pupil_scale=self.pupil_scale,
            lid_open=lid_open,
            threat=self.threat,
            glitch=self.glitch,
            frame_idx=self.frame_counter,
        )
        rgb_u8 = self.engine.composite_to_image(glyph_rgb, glyph_idx)
        self._present(rgb_u8)

        self.frames += 1
        if now - self.last_hud >= 0.5:
            self.fps = self.frames / (now - self.last_hud)
            self.frames = 0
            self.last_hud = now
            overdrive = " [OVERDRIVE]" if self.pupil_scale > 1.02 else ""
            print(
                f"[MOUSE] x={int(self.mouse_x):04d} y={int(self.mouse_y):04d} | "
                f"yaw={self.yaw:+.2f} pitch={self.pitch:+.2f} | "
                f"pupil={self.pupil_scale:.2f}{overdrive} | {self.fps:.1f} FPS"
            )

        self.root.after(1, self._loop)

    def _on_close(self):
        if self.blitter is not None:
            self.blitter.close()
        self.root.destroy()


def main():
    if tk is None:
        print("Ошибка: tkinter недоступен.", file=sys.stderr)
        sys.exit(1)
    root = tk.Tk()
    EyeApp(root, scale_idx=0)
    root.protocol("WM_DELETE_WINDOW", lambda: (root.event_generate("<Escape>"), None))
    root.mainloop()


if __name__ == "__main__":
    main()
