"""Lets the observer drag the wallpaper with the left mouse button, on any empty spot of the desktop.

The wallpaper lies behind the icons and never gets clicks itself. So this small process watches the mouse, but only
while the pointer is over the desktop. It is a process of its own because Windows waits for its answer on every mouse
event: a busy drawing or simulating process would make the pointer stutter.

A press on an empty spot is held back until it is clear what it is: a drag moves the view (without Explorer's selection
frame), anything else is given to Explorer as an ordinary click. With Ctrl, Shift or Alt nothing is touched.
"""
from __future__ import annotations

import ctypes
import logging
import mmap
import struct
from ctypes import wintypes as w

from . import winapi as api
from .winapi import LRESULT, _declare, kernel, user

log = logging.getLogger(__name__)
LAYOUT = struct.Struct("<4q")                    # where the drag began (x, y), all movement so far (x, y)
SLACK = 5                                        # pixels a hand may shake during a click
OURS = 0x50495843                                # marks the clicks this process gives back
MOVE, DOWN, UP = 0x200, 0x201, 0x202


class Channel:
    """A scrap of shared memory; the drawing processes look at it before every picture."""

    def __init__(self, name: str):
        self.memory = mmap.mmap(-1, LAYOUT.size, tagname=name)

    def write(self, start: tuple[int, int], total: tuple[int, int]) -> None:
        self.memory[:] = LAYOUT.pack(*start, *total)

    def read(self) -> tuple[int, int, int, int]:
        return LAYOUT.unpack(self.memory[:])

    def close(self) -> None:
        self.memory.close()


class Follower:
    """The drawing side: how far to move since the last picture, for drags that began on this area."""

    def __init__(self, channel: Channel, area: api.Rect):
        self.channel, self.area = channel, area
        self.last = channel.read()[2:]

    def moved(self) -> tuple[int, int]:
        x, y, *total = self.channel.read()
        dx, dy = total[0] - self.last[0], total[1] - self.last[1]
        self.last = tuple(total)
        a = self.area
        inside = a.x <= x < a.x + a.w and a.y <= y < a.y + a.h
        return (dx, dy) if inside else (0, 0)


class Grip:
    """Decides what a press is. Knows nothing about Windows, so it can be tested."""

    def __init__(self, tell, click):
        self.tell, self.click = tell, click      # tell(start, total), click(): give a click to Explorer
        self.start = self.last = None
        self.dragging, self.total = False, [0, 0]

    def event(self, kind: int, x: int, y: int, free: bool) -> bool:
        """True when Explorer must not see this event. `free`: an empty spot of the desktop, no key held."""
        if kind == DOWN:
            self.start = self.last = (x, y) if free else None
            self.dragging = False
            return free
        if self.start is None:
            return False
        if kind == MOVE:
            if not self.dragging and max(abs(x - self.start[0]), abs(y - self.start[1])) > SLACK:
                self.dragging = True
            if self.dragging:
                self.total[0] += x - self.last[0]
                self.total[1] += y - self.last[1]
                self.last = (x, y)
                self.tell(self.start, tuple(self.total))
            return False                         # the pointer itself always moves
        if kind == UP:
            self.start = None
            if not self.dragging:
                self.click()
            return True
        return False


# ---- Windows ---------------------------------------------------------------------
class MOUSE(ctypes.Structure):
    _fields_ = [("pt", w.POINT), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD),
                ("extra", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("mouse", MOUSEINPUT)]


class VARIANT(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("number", ctypes.c_longlong),
                ("more", ctypes.c_void_p)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
SetHook = _declare(user, "SetWindowsHookExW", w.HANDLE, ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD)
Unhook = _declare(user, "UnhookWindowsHookEx", w.BOOL, w.HANDLE)
NextHook = _declare(user, "CallNextHookEx", LRESULT, w.HANDLE, ctypes.c_int, w.WPARAM, w.LPARAM)
SendInput = _declare(user, "SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
GetCursor = _declare(user, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
WindowAt = _declare(user, "WindowFromPoint", w.HWND, w.POINT)
KeyState = _declare(user, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
WaitMessages = _declare(user, "MsgWaitForMultipleObjects", w.DWORD, w.DWORD, ctypes.POINTER(w.HANDLE), w.BOOL,
                        w.DWORD, w.DWORD)
Peek = _declare(user, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
OpenProcess = _declare(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
ModuleHandle = _declare(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
_ole = ctypes.OleDLL("oleacc")
_ole.AccessibleObjectFromPoint.argtypes = [w.POINT, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(VARIANT)]


# A VARIANT is handed over by reference on 64-bit Windows.
_GetRole = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(VARIANT), ctypes.POINTER(VARIANT))
_Release = ctypes.WINFUNCTYPE(w.ULONG, ctypes.c_void_p)
EMPTY = (9, 10, 33)                              # window, client area, list; an icon is a list item (34)


def over_desktop(point: w.POINT) -> bool:
    h = WindowAt(point)
    if not h or api.class_name(h) == "Edit":     # somebody is renaming an icon
        return False
    return api.class_name(api.GetAncestor(h, 2)) in ("Progman", "WorkerW")


def on_icon(point: w.POINT) -> bool:
    """Asks Explorer the way a screen reader does. When it does not say, the click is better left alone."""
    thing, child, role = ctypes.c_void_p(), VARIANT(), VARIANT()
    try:
        _ole.AccessibleObjectFromPoint(point, ctypes.byref(thing), ctypes.byref(child))
        if not thing:
            return True
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        try:
            _GetRole(table[13])(thing, ctypes.byref(child), ctypes.byref(role))        # IAccessible::get_accRole
        finally:
            _Release(table[2])(thing)
    except OSError:
        return True
    return role.kind != 3 or role.number & 0xFFFFFFFF not in EMPTY


def give_click() -> None:
    both = (INPUT * 2)(INPUT(0, MOUSEINPUT(flags=0x2, extra=OURS)), INPUT(0, MOUSEINPUT(flags=0x4, extra=OURS)))
    SendInput(2, both, ctypes.sizeof(INPUT))


class Watcher:
    def __init__(self, channel: Channel):
        self.grip = Grip(channel.write, give_click)
        self.hook, self._proc = None, HOOKPROC(self._event)
        self.empty, self.at = False, (0, 0)      # is the spot last looked at empty?

    def _event(self, code, message, lparam):
        try:
            if code == 0 and message in (MOVE, DOWN, UP):
                m = ctypes.cast(lparam, ctypes.POINTER(MOUSE))[0]
                if m.extra != OURS:
                    near = abs(m.pt.x - self.at[0]) < 4 and abs(m.pt.y - self.at[1]) < 4
                    keys = message == DOWN and any(KeyState(k) & 0x8000 for k in (0x10, 0x11, 0x12))
                    if self.grip.event(message, m.pt.x, m.pt.y, self.empty and near and not keys):
                        return 1
        except Exception:
            log.exception("mouse event")
        return NextHook(None, code, message, lparam)

    def look(self) -> bool:
        """Where is the pointer? Returns whether it matters to us."""
        p = w.POINT()
        GetCursor(ctypes.byref(p))
        if self.grip.start is not None:
            if api.locked():                     # the button was released where we cannot see it
                self.grip.start = None
            return True
        here = over_desktop(p)
        if here and not self.hook:
            self.hook = SetHook(14, self._proc, ModuleHandle(None), 0)
        elif not here and self.hook:
            Unhook(self.hook)
            self.hook = None
        if not here:
            self.empty = False
        elif not self.empty or (p.x, p.y) != self.at:
            self.empty = not on_icon(p)
        self.at = (p.x, p.y)
        return here


def run(name: str, owner: int) -> int:
    api.real_pixels()
    ctypes.OleDLL("ole32").CoInitialize(None)
    parent = OpenProcess(0x100000, False, owner)
    if not parent:
        return 1
    watcher, handles, message = Watcher(Channel(name)), (w.HANDLE * 1)(parent), w.MSG()
    log.info("the desktop can be dragged")
    pause = 60
    while WaitMessages(1, handles, False, pause, 0x4FF) != 0:         # 0: the host is gone
        while Peek(ctypes.byref(message), None, 0, 0, 1):
            pass
        pause = 12 if watcher.look() else 60
    if watcher.hook:
        Unhook(watcher.hook)
    return 0
