"""Puts a window behind the desktop icons, and tells when nobody can see it there.

Explorer has two layouts. Since Windows 11 24H2 the icons (SHELLDLL_DefView) live inside Progman and a wallpaper
has to be a layered child of Progman just below them. Before that, a separate WorkerW window was the place.
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes as w

import numpy as np

from . import winapi as api
from .winapi import Rect

log = logging.getLogger(__name__)
SPAWN_WORKER = 0x052C                 # asks Progman to make room between icons and wallpaper
NO_ACTIVATE, FRAME_CHANGED, SHOW = 0x10, 0x20, 0x40
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
COVERED = 0.97                        # share of a screen that must be hidden before drawing stops


class NoDesktop(RuntimeError):
    """Explorer is not running (yet), or it offers no place for a wallpaper."""


def find_place() -> tuple[int, int | None]:
    """(parent window, window to stay directly below or None)."""
    progman = api.FindWindow("Progman", None)
    if not progman:
        raise NoDesktop("Windows Explorer is not running")
    done = ctypes.c_size_t()
    api.SendTimeout(progman, SPAWN_WORKER, 0xD, 0, 0, 1000, ctypes.byref(done))
    api.SendTimeout(progman, SPAWN_WORKER, 0xD, 1, 0, 1000, ctypes.byref(done))
    icons = api.FindWindowEx(progman, None, "SHELLDLL_DefView", None)
    if icons and api.GetLong(progman, api.GWL_EXSTYLE) & api.WS_EX_NOREDIRECTIONBITMAP:
        return progman, icons
    place = None

    @api.ENUMWINDOWS
    def visit(h, _):
        nonlocal place
        if api.FindWindowEx(h, None, "SHELLDLL_DefView", None):
            place = api.FindWindowEx(None, h, "WorkerW", None) or place
        return True
    api.EnumWindows(visit, 0)
    if place:
        return place, None
    if icons:
        return progman, icons
    raise NoDesktop("Explorer offers no place behind the icons")


def place_at(hwnd: int, parent: int, below: int | None, rect: Rect) -> None:
    corner = w.POINT(rect.x, rect.y)
    api.ScreenToClient(parent, ctypes.byref(corner))
    api.SetWindowPos(hwnd, below, corner.x, corner.y, rect.w, rect.h, NO_ACTIVATE | FRAME_CHANGED | SHOW)


def attach(hwnd: int, rect: Rect) -> tuple[int, int | None]:
    """Turn an ordinary window into wallpaper on one area of the desktop."""
    parent, below = find_place()
    style = api.GetLong(hwnd, api.GWL_STYLE)
    style &= ~(api.WS_POPUP | api.WS_CAPTION | api.WS_THICKFRAME)
    extra = api.GetLong(hwnd, api.GWL_EXSTYLE) & ~api.WS_EX_APPWINDOW
    extra |= api.WS_EX_TOOLWINDOW | api.WS_EX_NOACTIVATE
    api.SetLong(hwnd, api.GWL_STYLE, style | api.WS_CHILD)
    api.SetLong(hwnd, api.GWL_EXSTYLE, extra & ~api.WS_EX_LAYERED)
    if not api.SetParent(hwnd, parent):
        raise NoDesktop(f"Explorer refused the wallpaper (error {ctypes.get_last_error()})")
    place_at(hwnd, parent, below, rect)
    if below:          # only now: a window that was layered before it moved in is never shown by Windows
        api.SetLong(hwnd, api.GWL_EXSTYLE, extra | api.WS_EX_LAYERED)
        api.SetLayered(hwnd, 0, 255, 2)
    log.info("wallpaper behind the icons of %s at %s", api.class_name(parent), rect)
    return parent, below


def alive(hwnd: int, parent: int) -> bool:
    """False once Explorer restarted: it takes everything inside its windows with it."""
    return bool(api.IsWindow(hwnd) and api.IsWindow(parent))


def repaint() -> None:
    """Leave the ordinary wallpaper clean behind us."""
    progman = api.FindWindow("Progman", None)
    if progman:
        api.RedrawWindow(progman, None, None, 0x1 | 0x4 | 0x80)


# ---- can anybody see it? -------------------------------------------------------
def solid_windows() -> list[Rect]:
    """Windows that really hide what is behind them."""
    out: list[Rect] = []

    @api.ENUMWINDOWS
    def visit(h, _):
        if not api.IsWindowVisible(h) or api.IsIconic(h):
            return True
        extra = api.GetLong(h, api.GWL_EXSTYLE)
        if extra & api.WS_EX_TRANSPARENT or api.class_name(h) in SHELL:
            return True
        if extra & api.WS_EX_LAYERED:
            key, alpha, flags = w.COLORREF(), w.BYTE(), w.DWORD()
            if (not api.GetLayered(h, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags))
                    or flags.value & 1 or (flags.value & 2 and alpha.value < 250)):
                return True                             # gadgets and overlays you can look through
        cloaked = w.DWORD()
        api.DwmGet(h, 14, ctypes.byref(cloaked), 4)     # on another virtual desktop, or a sleeping store app
        if not cloaked.value:
            out.append(api.window_rect(h))
        return True
    api.EnumWindows(visit, 0)
    return out


def hidden_share(screen: Rect, windows: list[Rect]) -> float:
    """How much of a screen is behind windows, measured on a coarse grid."""
    grid = np.zeros((36, 64), bool)
    ys = screen.y + (np.arange(36) + 0.5) * screen.h / 36
    xs = screen.x + (np.arange(64) + 0.5) * screen.w / 64
    for r in windows:
        grid[np.ix_((ys >= r.y) & (ys < r.y + r.h), (xs >= r.x) & (xs < r.x + r.w))] = True
    return float(grid.mean())


def unseen(area: Rect) -> bool:
    """True when every screen under this area is covered, or the PC is locked."""
    if api.locked():
        return True
    windows = solid_windows()
    inside = [m for m in api.monitors(work_area=True)
              if m.x < area.x + area.w and area.x < m.x + m.w and m.y < area.y + area.h and area.y < m.y + m.h]
    return bool(inside) and all(hidden_share(m, windows) >= COVERED for m in inside)


def buried(hwnd: int, icons: int | None) -> bool:
    """Explorer slipped one of its own pictures between the icons and us (it does so after a wallpaper change)."""
    h = api.GetWindow(icons, 2) if icons else None
    while h and h != hwnd:
        if api.class_name(h) == "WorkerW" and api.IsWindowVisible(h):
            return True
        h = api.GetWindow(h, 2)
    return bool(icons) and not h


def areas(mode: str, screens: list[Rect]) -> list[Rect]:
    """Which rectangles get a picture of their own: every screen, only the main one, or one across all."""
    if not screens:
        return []
    if mode == "main":
        return screens[:1]
    if mode == "wide":
        x, y = min(r.x for r in screens), min(r.y for r in screens)
        return [Rect(x, y, max(r.x + r.w for r in screens) - x, max(r.y + r.h for r in screens) - y, True)]
    return list(screens)
