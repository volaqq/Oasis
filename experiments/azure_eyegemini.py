#!/usr/bin/env python3
"""
azure_eye.py - Autonomous 3D Spherical Ink ASCII Eye (Gothic Blue Xerox Shader)
Grid: 168 x 74 = 12,432 glyphs | Target: ~60 FPS on Windows (Python 3.14 + NumPy + Tkinter/GDI)
"""

from __future__ import annotations

import ctypes
import math
import os
import sys
import time
import tkinter as tk
from dataclasses import dataclass
from typing import Dict, Tuple

import numpy as np

COLS = 168
ROWS = 74
GLYPH_COUNT = COLS * ROWS  # 12,432

PRESETS: Dict[str, Tuple[int, int, str]] = {
    "1": (6, 8, "default"),
    "2": (8, 10, "ultra"),
    "3": (4, 6, "compact"),
}

# Coarse high-contrast Xerox ramp so 168x74 reads like ink blocks, not noise
ASCII_RAMP = " .:-=+*#%@"
RAMP_ARR = np.frombuffer(ASCII_RAMP.encode("ascii"), dtype=np.uint8)
RAMP_LEN = len(RAMP_ARR)

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    from ctypes import wintypes

    winmm = ctypes.WinDLL("winmm")
    gdi32 = ctypes.WinDLL("gdi32")
    user32 = ctypes.WinDLL("user32")

    SRCCOPY = 0x00CC0020
    BI_RGB = 0
    DIB_RGB_COLORS = 0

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

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
    winmm.timeEndPeriod.argtypes = [wintypes.UINT]

    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateFontW.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPCWSTR,
    ]
    gdi32.CreateFontW.restype = wintypes.HGDIOBJ
    gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
    gdi32.SetBkColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
    gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int]

    def enable_dpi_awareness() -> None:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


class Blitter:
    def __init__(self, canvas: tk.Canvas, width: int, height: int) -> None:
        self.canvas = canvas
        self.width = width
        self.height = height
        self._hwnd = 0
        self._hdc_mem = None
        self._hbmp = None
        self._old_bmp = None
        self._bits_ptr = ctypes.c_void_p()
        self._view: np.ndarray | None = None
        self._photo: tk.PhotoImage | None = None
        self._init_surface()

    def _init_surface(self) -> None:
        self.release()
        if IS_WINDOWS:
            self._hwnd = int(self.canvas.winfo_id())
            hdc_screen = user32.GetDC(self._hwnd)
            self._hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = self.width
            bmi.bmiHeader.biHeight = -self.height
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = BI_RGB

            self._bits_ptr = ctypes.c_void_p()
            self._hbmp = gdi32.CreateDIBSection(
                hdc_screen,
                ctypes.byref(bmi),
                DIB_RGB_COLORS,
                ctypes.byref(self._bits_ptr),
                None,
                0,
            )
            user32.ReleaseDC(self._hwnd, hdc_screen)

            if self._hbmp and self._bits_ptr.value:
                self._old_bmp = gdi32.SelectObject(self._hdc_mem, self._hbmp)
                buf_type = ctypes.c_uint8 * (self.width * self.height * 4)
                raw = buf_type.from_address(self._bits_ptr.value)
                self._view = np.ndarray(
                    (self.height, self.width, 4), dtype=np.uint8, buffer=raw
                )
                return

        self._photo = tk.PhotoImage(width=self.width, height=self.height)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

    def resize(self, width: int, height: int) -> None:
        if width == self.width and height == self.height:
            return
        self.width = max(1, width)
        self.height = max(1, height)
        self._init_surface()

    def blit_bgra(self, bgra: np.ndarray) -> None:
        if IS_WINDOWS and self._view is not None and self._hdc_mem:
            np.copyto(self._view, bgra)
            hdc_dst = user32.GetDC(self._hwnd)
            gdi32.BitBlt(
                hdc_dst,
                0,
                0,
                self.width,
                self.height,
                self._hdc_mem,
                0,
                0,
                SRCCOPY,
            )
            user32.ReleaseDC(self._hwnd, hdc_dst)
            return

        if self._photo is not None:
            rgb = bgra[:, :, :3][:, :, ::-1]
            header = f"P6\n{self.width} {self.height}\n255\n".encode("ascii")
            self._photo.put(header + rgb.tobytes(), format="ppm")

    def release(self) -> None:
        if IS_WINDOWS:
            if self._hdc_mem:
                if self._old_bmp:
                    gdi32.SelectObject(self._hdc_mem, self._old_bmp)
                    self._old_bmp = None
                if self._hbmp:
                    gdi32.DeleteObject(self._hbmp)
                    self._hbmp = None
                gdi32.DeleteDC(self._hdc_mem)
                self._hdc_mem = None
            self._view = None


@dataclass
class Assets:
    cell_w: int
    cell_h: int
    img_w: int
    img_h: int
    u: np.ndarray
    v: np.ndarray
    nz: np.ndarray
    lid_upper_base: np.ndarray
    lid_lower_base: np.ndarray
    shard_mask: np.ndarray
    iris_rays: np.ndarray
    sclera_veins: np.ndarray
    glyph_masks: np.ndarray
    ramp_bgra: np.ndarray
    star_xy: np.ndarray
    star_phases: np.ndarray


def _build_glyph_atlas(cell_w: int, cell_h: int) -> np.ndarray:
    masks = np.zeros((RAMP_LEN, cell_h, cell_w), dtype=np.float32)
    used_gdi = False

    if IS_WINDOWS:
        hdc_screen = user32.GetDC(0)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = cell_w
        bmi.bmiHeader.biHeight = -cell_h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0
        )
        user32.ReleaseDC(0, hdc_screen)

        if hbmp and bits_ptr.value:
            old_bmp = gdi32.SelectObject(hdc_mem, hbmp)
            hfont = gdi32.CreateFontW(
                -cell_h, 0, 0, 0, 900, 0, 0, 0, 1, 0, 0, 3, 0, "Consolas"
            )
            old_font = gdi32.SelectObject(hdc_mem, hfont)
            gdi32.SetBkMode(hdc_mem, 2)
            gdi32.SetBkColor(hdc_mem, 0x00000000)
            gdi32.SetTextColor(hdc_mem, 0x00FFFFFF)

            buf_type = ctypes.c_uint8 * (cell_w * cell_h * 4)
            view = np.ndarray(
                (cell_h, cell_w, 4), dtype=np.uint8, buffer=buf_type.from_address(bits_ptr.value)
            )

            for idx, ch in enumerate(ASCII_RAMP):
                if idx == 0:
                    continue
                view.fill(0)
                gdi32.TextOutW(hdc_mem, 0, 0, ch, 1)
                m = view[:, :, 0].astype(np.float32) / 255.0
                if float(m.max()) > 0.15:
                    used_gdi = True
                    masks[idx] = np.clip(m * 1.25, 0.0, 1.0)

            gdi32.SelectObject(hdc_mem, old_font)
            gdi32.DeleteObject(hfont)
            gdi32.SelectObject(hdc_mem, old_bmp)
            gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)

    if not used_gdi:
        # Crisp block fallback so glyphs never vanish on non-Windows or unusual DPI
        yy, xx = np.mgrid[0:cell_h, 0:cell_w].astype(np.float32)
        yn = (yy + 0.5) / cell_h
        xn = (xx + 0.5) / cell_w
        for idx in range(1, RAMP_LEN):
            t = idx / (RAMP_LEN - 1)
            box = (np.abs(xn - 0.5) < (0.12 + 0.34 * t)) & (np.abs(yn - 0.5) < (0.14 + 0.32 * t))
            masks[idx] = box.astype(np.float32) * (0.45 + 0.55 * t)

    return masks


def _build_textures(size: int = 512) -> Tuple[np.ndarray, np.ndarray]:
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    dx = (x - size * 0.5) / (size * 0.5)
    dy = (y - size * 0.5) / (size * 0.5)
    r = np.hypot(dx, dy)
    theta = np.arctan2(dy, dx)

    # Bold radial iris wedges (matches reference's chunky ink spokes)
    wedges = 0.5 + 0.5 * np.cos(theta * 16.0 + np.sin(r * 7.0) * 0.35)
    fine = 0.5 + 0.5 * np.sin(theta * 48.0 - r * 10.0)
    collarette = np.exp(-((r - 0.48) ** 2) / 0.006)
    limbal = np.clip((r - 0.75) / 0.25, 0.0, 1.0) ** 1.8

    iris_rays = np.clip(
        0.15 + 0.65 * (wedges ** 1.4) + 0.22 * fine + 0.25 * collarette - 0.65 * limbal,
        0.0,
        1.0,
    ).astype(np.float32)

    veins = (
        np.exp(-((np.sin(theta * 11.0 + r * 6.0) * 6.5) ** 2)) * 0.75
        + np.exp(-((np.cos(theta * 29.0 - r * 14.0) * 10.0) ** 2)) * 0.45
    ).astype(np.float32)
    return iris_rays, veins


def _build_ramp_bgra() -> np.ndarray:
    """Strictly blue-dominant Xerox ramp (no red/crimson in iris)."""
    t = np.linspace(0.0, 1.0, RAMP_LEN, dtype=np.float32)
    pos = np.array([0.0, 0.25, 0.55, 0.82, 1.0], dtype=np.float32)
    r = np.interp(t, pos, np.array([2.0, 10.0, 26.0, 96.0, 220.0], dtype=np.float32))
    g = np.interp(t, pos, np.array([8.0, 56.0, 152.0, 222.0, 248.0], dtype=np.float32))
    b = np.interp(t, pos, np.array([24.0, 172.0, 255.0, 255.0, 255.0], dtype=np.float32))
    a = np.full(RAMP_LEN, 255.0, dtype=np.float32)
    return np.stack([b, g, r, a], axis=-1).astype(np.uint8)


def build_assets(cell_w: int, cell_h: int) -> Assets:
    img_w = COLS * cell_w
    img_h = ROWS * cell_h

    yy, xx = np.mgrid[0:ROWS, 0:COLS].astype(np.float32)
    u = (xx + 0.5) / COLS * 2.0 - 1.0
    v = (yy + 0.5) / ROWS * 2.0 - 1.0

    # Wide gothic almond aperture
    u_c = np.clip(u * 1.02, -1.0, 1.0)
    arch = np.sqrt(np.clip(1.0 - u_c * u_c, 0.0, 1.0))
    lid_upper_base = -0.78 * (arch ** 0.92)
    lid_lower_base = 0.66 * (arch ** 1.08)

    aspect = (COLS * cell_w) / max(1.0, ROWS * cell_h)
    nx = u * aspect * 0.66
    ny = v * 1.04
    nz = np.sqrt(np.clip(1.0 - (nx * nx + ny * ny), 0.0, 1.0))

    # Torn ASCII shards around the outer eyelids (like reference screenshots)
    rng = np.random.default_rng(777)
    r_noise = rng.uniform(0.0, 1.0, size=(ROWS, COLS)).astype(np.float32)
    dist_u = np.abs(u)
    shard_zone = (dist_u > 0.35) & (dist_u < 1.06) & (np.abs(v) < 0.95)
    edge_prox = np.exp(-((np.minimum(np.abs(v - lid_upper_base), np.abs(v - lid_lower_base))) ** 2) / 0.055)
    shard_mask = (shard_zone & (r_noise < (0.34 * edge_prox + 0.06))).astype(np.float32)

    iris_rays, sclera_veins = _build_textures(512)
    glyph_masks = _build_glyph_atlas(cell_w, cell_h)
    ramp_bgra = _build_ramp_bgra()

    star_xy = np.stack(
        [rng.integers(0, img_w, size=75), rng.integers(0, img_h, size=75)],
        axis=-1,
    )
    star_phases = rng.uniform(0.0, 2.0 * math.pi, size=75).astype(np.float32)

    return Assets(
        cell_w=cell_w,
        cell_h=cell_h,
        img_w=img_w,
        img_h=img_h,
        u=u,
        v=v,
        nz=nz,
        lid_upper_base=lid_upper_base,
        lid_lower_base=lid_lower_base,
        shard_mask=shard_mask,
        iris_rays=iris_rays,
        sclera_veins=sclera_veins,
        glyph_masks=glyph_masks,
        ramp_bgra=ramp_bgra,
        star_xy=star_xy,
        star_phases=star_phases,
    )


class AzureEyeEngine:
    def __init__(self) -> None:
        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.title("Eye · Azure [3D Spherical Ink ASCII]")
        self.root.configure(bg="#000000")

        self.preset_key = "1"
        cell_w, cell_h, _ = PRESETS[self.preset_key]
        self.assets = build_assets(cell_w, cell_h)

        self.canvas = tk.Canvas(
            self.root,
            width=self.assets.img_w,
            height=self.assets.img_h,
            bg="#000000",
            highlightthickness=0,
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.blitter = Blitter(self.canvas, self.assets.img_w, self.assets.img_h)

        self.yaw = 0.0
        self.pitch = 0.0
        self.pupil_scale = 0.72
        self.threat = 0.0
        self.glitch = 0.0
        self.manual_blink = 0.0
        self.force_overdrive = False
        self.mouse_inside = False
        self.mouse_x = self.assets.img_w // 2
        self.mouse_y = self.assets.img_h // 2

        now = time.perf_counter()
        self.last_time = now
        self.next_blink_time = now + 4.0
        self.blink_start = -10.0
        self.saccade_target = (0.0, 0.0)
        self.next_saccade_time = now + 1.0
        self.fps = 60.0
        self.hud_last_print = 0.0

        self._bind_events()
        self._print_hud_header()

    def _bind_events(self) -> None:
        self.root.bind("<space>", self._on_blink)
        self.root.bind("<KeyPress-g>", self._on_glitch)
        self.root.bind("<KeyPress-G>", self._on_glitch)
        self.root.bind("<KeyPress-o>", self._on_overdrive)
        self.root.bind("<KeyPress-O>", self._on_overdrive)
        self.root.bind("<Escape>", lambda _e: self.root.destroy())
        for k in ("1", "2", "3"):
            self.root.bind(f"<KeyPress-{k}>", lambda e, key=k: self._switch_preset(key))
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Enter>", lambda _e: setattr(self, "mouse_inside", True))
        self.canvas.bind("<Leave>", lambda _e: setattr(self, "mouse_inside", False))
        self.canvas.bind("<Configure>", self._on_resize)

    def _on_blink(self, _event: object) -> None:
        self.blink_start = time.perf_counter()

    def _on_glitch(self, _event: object) -> None:
        self.glitch = min(1.0, self.glitch + 0.95)

    def _on_overdrive(self, _event: object) -> None:
        self.force_overdrive = not self.force_overdrive

    def _switch_preset(self, key: str) -> None:
        if key == self.preset_key or key not in PRESETS:
            return
        self.preset_key = key
        cw, ch, _ = PRESETS[key]
        self.assets = build_assets(cw, ch)
        self.root.geometry(f"{self.assets.img_w}x{self.assets.img_h}")
        self.blitter.resize(self.assets.img_w, self.assets.img_h)

    def _on_resize(self, event: tk.Event) -> None:
        if event.width > 1 and event.height > 1:
            self.blitter.resize(event.width, event.height)

    def _on_motion(self, event: tk.Event) -> None:
        self.mouse_x = int(event.x)
        self.mouse_y = int(event.y)
        self.mouse_inside = True

    def _poll_cursor(self) -> None:
        if IS_WINDOWS:
            pt = POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                lx = pt.x - self.root.winfo_rootx()
                ly = pt.y - self.root.winfo_rooty()
                if 0 <= lx < self.assets.img_w and 0 <= ly < self.assets.img_h:
                    self.mouse_x = lx
                    self.mouse_y = ly
                    self.mouse_inside = True
                else:
                    self.mouse_inside = False

    def _print_hud_header(self) -> None:
        print(f"[ENGINE] Eye - Azure :: 3D Spherical Ink ASCII ({GLYPH_COUNT:,} glyphs)")
        print("[SHADER] Gothic 3-Tone Blue Xerox Ramp | 60.0 FPS | Cursor Hook: ON")

    def _print_hud_tick(self, now: float) -> None:
        if now - self.hud_last_print < 0.25:
            return
        self.hud_last_print = now
        tag = " [OVERDRIVE]" if (self.force_overdrive or self.pupil_scale >= 0.92) else ""
        print(
            f"[MOUSE] x={self.mouse_x:04d} y={self.mouse_y:04d} | "
            f"yaw={self.yaw:+.2f} pitch={self.pitch:+.2f} | "
            f"pupil={self.pupil_scale:.2f}{tag} | {self.fps:4.1f} FPS",
            end="\r",
            flush=True,
        )

    def _update_state(self, now: float, dt: float) -> float:
        self._poll_cursor()
        w = max(1, self.assets.img_w)
        h = max(1, self.assets.img_h)

        if self.mouse_inside:
            nx = (self.mouse_x / w) * 2.0 - 1.0
            ny = (self.mouse_y / h) * 2.0 - 1.0
            target_yaw = float(np.clip(nx * 0.62, -0.72, 0.72))
            target_pitch = float(np.clip(ny * 0.52, -0.62, 0.62))
            prox = max(0.0, 1.0 - math.hypot(nx, ny) * 1.15)
        else:
            if now >= self.next_saccade_time:
                ang = math.sin(now * 7.3) * math.pi
                mag = 0.26 + 0.22 * abs(math.cos(now * 3.1))
                self.saccade_target = (math.cos(ang) * mag, math.sin(ang) * mag * 0.7)
                self.next_saccade_time = now + 0.9 + (math.sin(now * 13.7) * 0.5 + 0.5) * 1.4
            target_yaw, target_pitch = self.saccade_target
            prox = 0.15

        alpha = min(1.0, dt * 10.0)
        self.yaw += (target_yaw - self.yaw) * alpha
        self.pitch += (target_pitch - self.pitch) * alpha

        target_pupil = 1.11 if self.force_overdrive else (0.64 + 0.47 * prox)
        self.pupil_scale += (target_pupil - self.pupil_scale) * min(1.0, dt * 7.5)
        self.threat += (
            (1.0 if (self.force_overdrive or self.pupil_scale >= 0.95) else prox * 0.5) - self.threat
        ) * min(1.0, dt * 6.0)

        if now >= self.next_blink_time:
            self.blink_start = now
            self.next_blink_time = now + 3.2 + (abs(math.sin(now * 1.9)) * 2.8)

        blink_elapsed = now - self.blink_start
        self.manual_blink = math.sin((blink_elapsed / 0.24) * math.pi) if 0.0 <= blink_elapsed <= 0.24 else 0.0

        base_open = 0.88 - 0.08 * self.threat
        lid_open = float(np.clip(base_open * (1.0 - self.manual_blink), 0.02, 0.90))

        if self.force_overdrive:
            self.glitch = max(self.glitch, 0.45 + 0.25 * math.sin(now * 32.0))
        self.glitch = max(0.0, self.glitch - dt * 2.2)
        return lid_open

    def _render_frame(self, lid_open: float, now: float) -> np.ndarray:
        a = self.assets
        u, v, nz = a.u, a.v, a.nz

        upper_lid = a.lid_upper_base * lid_open
        lower_lid = a.lid_lower_base * lid_open
        in_aperture = (v >= upper_lid) & (v <= lower_lid) & (nz > 0.02)

        gaze_u = self.yaw * 0.36
        gaze_v = self.pitch * 0.32
        du = (u - gaze_u) * 1.05
        dv = (v - gaze_v) * 1.55
        rad = np.hypot(du, dv)
        ang = np.arctan2(dv, du)

        pupil_r = 0.23 * self.pupil_scale
        iris_r = 0.60
        warp_cone = np.exp(-((rad / max(0.08, iris_r)) ** 2) * 2.6)
        rad_warped = rad * (1.0 + warp_cone * (1.0 / max(0.48, self.pupil_scale) - 1.0) * 0.52)

        r_tex = np.clip(rad_warped / iris_r, 0.0, 1.2)
        u_samp = np.clip(0.50 + np.cos(ang) * r_tex * 0.48, 0.0, 0.999)
        v_samp = np.clip(0.50 + np.sin(ang) * r_tex * 0.48, 0.0, 0.999)
        tex_x = (u_samp * 511).astype(np.int32)
        tex_y = (v_samp * 511).astype(np.int32)

        iris_tex = a.iris_rays[tex_y, tex_x]
        vein_tex = a.sclera_veins[tex_y, tex_x]

        # Harsh Xerox shading: bright sclera, chunky dark/azure iris spokes, pitch-black pupil
        lid_shadow = np.exp(-np.maximum(0.0, v - upper_lid) * 9.5) * 0.58
        sclera_lum = np.clip(0.92 - 0.32 * vein_tex - lid_shadow, 0.12, 1.0)
        iris_lum = np.clip(iris_tex * (1.0 - 0.55 * lid_shadow), 0.08, 0.92)

        is_pupil = rad < pupil_r
        is_iris = (~is_pupil) & (rad < iris_r)
        ref_lum = np.where(is_pupil, 0.0, np.where(is_iris, iris_lum, sclera_lum))

        # Crisp corneal specular catchlight
        glint = np.exp(-((((u - (gaze_u - 0.12)) * 5.5) ** 2) + (((v - (gaze_v - 0.14)) * 6.5) ** 2)))
        ref_lum = np.clip(ref_lum + glint * 0.95, 0.0, 1.0)

        # Outside aperture: torn ASCII shards only (no full-screen blur)
        shards = a.shard_mask * (0.35 + 0.45 * np.abs(np.sin(u * 17.0 + v * 11.0)))
        ref_lum = np.where(in_aperture, ref_lum, np.clip(shards, 0.0, 0.85))

        bins = np.linspace(0.0, 1.0, RAMP_LEN + 1)[1:-1]
        ramp_idx = np.searchsorted(bins, ref_lum).astype(np.int32)

        if self.glitch > 0.03:
            row_wave = np.sin(np.arange(ROWS, dtype=np.float32) * 2.1 + now * 52.0)
            row_shift = np.where(
                np.abs(row_wave) > (1.0 - 0.48 * self.glitch),
                (row_wave * 14.0 * self.glitch).astype(np.int32),
                0,
            )
            cols_idx = (np.arange(COLS)[None, :] + row_shift[:, None]) % COLS
            ramp_idx = ramp_idx[np.arange(ROWS)[:, None], cols_idx]

        glyph_block = a.glyph_masks[ramp_idx]
        glyph_img = np.transpose(glyph_block, (0, 2, 1, 3)).reshape(a.img_h, a.img_w)

        cell_bgra = a.ramp_bgra[ramp_idx]
        color_img = np.repeat(np.repeat(cell_bgra, a.cell_h, axis=0), a.cell_w, axis=1)

        bgra = np.zeros((a.img_h, a.img_w, 4), dtype=np.uint8)
        bgra[:, :, 3] = 255
        active = glyph_img > 0.12
        bgra[:, :, 0] = np.where(active, (color_img[:, :, 0].astype(np.float32) * np.clip(glyph_img * 1.2, 0.0, 1.0)).astype(np.uint8), 0)
        bgra[:, :, 1] = np.where(active, (color_img[:, :, 1].astype(np.float32) * np.clip(glyph_img * 1.2, 0.0, 1.0)).astype(np.uint8), 0)
        bgra[:, :, 2] = np.where(active, (color_img[:, :, 2].astype(np.float32) * np.clip(glyph_img * 1.2, 0.0, 1.0)).astype(np.uint8), 0)

        # Blue/cyan glitch smear on OVERDRIVE or G
        if self.glitch > 0.05:
            shift_px = max(1, int(self.glitch * 7))
            bgra[:, shift_px:, 0] = np.maximum(bgra[:, shift_px:, 0], bgra[:, :-shift_px, 0])
            bgra[:, :-shift_px, 2] = (bgra[:, :-shift_px, 2].astype(np.uint16) // 3).astype(np.uint8)

        twinkle = 0.5 + 0.5 * np.sin(now * 4.5 + a.star_phases)
        sx = a.star_xy[:, 0]
        sy = a.star_xy[:, 1]
        bgra[sy, sx, 0] = 255
        bgra[sy, sx, 1] = (140 + 110 * twinkle).astype(np.uint8)
        bgra[sy, sx, 2] = (20 * twinkle).astype(np.uint8)

        return bgra

    def run(self) -> None:
        if IS_WINDOWS:
            winmm.timeBeginPeriod(1)
        target_dt = 1.0 / 60.0
        try:
            while True:
                if not self.root.winfo_exists():
                    break
                now = time.perf_counter()
                dt = min(0.05, max(1e-4, now - self.last_time))
                self.last_time = now
                self.fps = self.fps * 0.9 + (1.0 / dt) * 0.1

                lid_open = self._update_state(now, dt)
                frame = self._render_frame(lid_open, now)
                self.blitter.blit_bgra(frame)
                self._print_hud_tick(now)

                self.root.update_idletasks()
                self.root.update()

                elapsed = time.perf_counter() - now
                sleep_s = target_dt - elapsed
                if sleep_s > 0.001:
                    time.sleep(sleep_s * 0.85)
        except tk.TclError:
            pass
        finally:
            self.blitter.release()
            if IS_WINDOWS:
                winmm.timeEndPeriod(1)
            print()


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    AzureEyeEngine().run()
