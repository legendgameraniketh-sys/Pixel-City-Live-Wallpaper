"""The few Windows calls PIXEL CITY needs, through ctypes, so nothing extra has to be installed."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as w
from dataclasses import dataclass

user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
shell = ctypes.WinDLL("shell32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
ENUMWINDOWS = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
ENUMMONITORS = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)


def _declare(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args
    return f


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class POWER(ctypes.Structure):
    _fields_ = [("line", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte), ("life", w.DWORD), ("full", w.DWORD)]


FindWindow = _declare(user, "FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR)
FindWindowEx = _declare(user, "FindWindowExW", w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR)
GetWindow = _declare(user, "GetWindow", w.HWND, w.HWND, w.UINT)
IsWindow = _declare(user, "IsWindow", w.BOOL, w.HWND)
IsWindowVisible = _declare(user, "IsWindowVisible", w.BOOL, w.HWND)
IsIconic = _declare(user, "IsIconic", w.BOOL, w.HWND)
GetAncestor = _declare(user, "GetAncestor", w.HWND, w.HWND, w.UINT)
SetParent = _declare(user, "SetParent", w.HWND, w.HWND, w.HWND)
ShowWindow = _declare(user, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int)
GetLong = _declare(user, "GetWindowLongPtrW", LRESULT, w.HWND, ctypes.c_int)
SetLong = _declare(user, "SetWindowLongPtrW", LRESULT, w.HWND, ctypes.c_int, LRESULT)
SetWindowPos = _declare(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
                        ctypes.c_int, ctypes.c_int, w.UINT)
SetLayered = _declare(user, "SetLayeredWindowAttributes", w.BOOL, w.HWND, w.COLORREF, w.BYTE, w.DWORD)
GetLayered = _declare(user, "GetLayeredWindowAttributes", w.BOOL, w.HWND, ctypes.POINTER(w.COLORREF),
                      ctypes.POINTER(w.BYTE), ctypes.POINTER(w.DWORD))
GetClassName = _declare(user, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
GetWindowRect = _declare(user, "GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
ScreenToClient = _declare(user, "ScreenToClient", w.BOOL, w.HWND, ctypes.POINTER(w.POINT))
SendTimeout = _declare(user, "SendMessageTimeoutW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT,
                       ctypes.POINTER(ctypes.c_size_t))
EnumWindows = _declare(user, "EnumWindows", w.BOOL, ENUMWINDOWS, w.LPARAM)
EnumMonitors = _declare(user, "EnumDisplayMonitors", w.BOOL, w.HDC, ctypes.c_void_p, ENUMMONITORS, w.LPARAM)
GetMonitorInfo = _declare(user, "GetMonitorInfoW", w.BOOL, w.HMONITOR, ctypes.POINTER(MONITORINFO))
OpenInputDesktop = _declare(user, "OpenInputDesktop", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
CloseDesktop = _declare(user, "CloseDesktop", w.BOOL, w.HANDLE)
RedrawWindow = _declare(user, "RedrawWindow", w.BOOL, w.HWND, ctypes.c_void_p, w.HANDLE, w.UINT)
SetDpiContext = _declare(user, "SetProcessDpiAwarenessContext", w.BOOL, ctypes.c_void_p)
DwmGet = _declare(dwm, "DwmGetWindowAttribute", ctypes.c_long, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)
GetPower = _declare(kernel, "GetSystemPowerStatus", w.BOOL, ctypes.POINTER(POWER))

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_CAPTION, WS_THICKFRAME = 0x40000000, 0x80000000, 0xC00000, 0x40000
WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_TOOLWINDOW = 0x20, 0x80000, 0x80
WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_NOREDIRECTIONBITMAP = 0x40000, 0x8000000, 0x200000


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int
    primary: bool = False

    @classmethod
    def of(cls, r: w.RECT, primary: bool = False) -> "Rect":
        return cls(r.left, r.top, r.right - r.left, r.bottom - r.top, primary)


def real_pixels() -> None:
    """Without this Windows hands out scaled coordinates and blurs the picture."""
    SetDpiContext(ctypes.c_void_p(-4))          # per monitor, version 2


def class_name(hwnd) -> str:
    text = ctypes.create_unicode_buffer(128)
    GetClassName(hwnd, text, 128)
    return text.value


def window_rect(hwnd) -> Rect:
    r = w.RECT()
    if DwmGet(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:      # the visible frame, without its shadow
        GetWindowRect(hwnd, ctypes.byref(r))
    return Rect.of(r)


def monitors(work_area: bool = False) -> list[Rect]:
    """Every screen in desktop pixels, the main one first."""
    found: list[Rect] = []

    @ENUMMONITORS
    def visit(monitor, _dc, _rect, _data):
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if GetMonitorInfo(monitor, ctypes.byref(info)):
            found.append(Rect.of(info.rcWork if work_area else info.rcMonitor, bool(info.dwFlags & 1)))
        return True
    EnumMonitors(None, None, visit, 0)
    return sorted(found, key=lambda r: (not r.primary, r.x, r.y))


def on_battery() -> bool:
    p = POWER()
    return bool(GetPower(ctypes.byref(p))) and p.line == 0


def locked() -> bool:
    """The lock screen (or a password prompt) is in front, so nobody sees the desktop."""
    desktop = OpenInputDesktop(0, False, 0x1)
    if desktop:
        CloseDesktop(desktop)
    return not desktop


class _Throttling(ctypes.Structure):
    _fields_ = [("version", w.ULONG), ("control", w.ULONG), ("state", w.ULONG)]


SetProcessInformation = _declare(kernel, "SetProcessInformation", w.BOOL, w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
CurrentProcess = _declare(kernel, "GetCurrentProcess", w.HANDLE)
CreateTimer = _declare(kernel, "CreateWaitableTimerExW", w.HANDLE, ctypes.c_void_p, w.LPCWSTR, w.DWORD, w.DWORD)
SetTimer = _declare(kernel, "SetWaitableTimer", w.BOOL, w.HANDLE, ctypes.POINTER(ctypes.c_longlong), w.LONG,
                    ctypes.c_void_p, ctypes.c_void_p, w.BOOL)
WaitFor = _declare(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)


def full_speed(on: bool) -> bool:
    """A process without a window of its own counts as background work, which Windows slows down. `on` opts out."""
    # 1: slow processor cores, 4: coarse timers. Bits in control but not in state are switched off for us.
    wish = _Throttling(1, 0x1 | 0x4 if on else 0, 0)
    return bool(SetProcessInformation(CurrentProcess(), 4, ctypes.byref(wish), ctypes.sizeof(wish)))


class Pace:
    """Evenly spaced pictures. Ordinary sleeping is only exact to 1/64 second, which shows as stutter."""

    def __init__(self):
        self._timer = CreateTimer(None, None, 0x2, 0x1F0003)          # high resolution
        self._next = self._last = time.perf_counter()

    def wait(self, per_second: float) -> float:
        """Sleeps until the next picture is due; returns the seconds since the previous one."""
        self._next += 1 / per_second
        now = time.perf_counter()
        if self._next < now:                      # late: go on from here instead of hurrying to catch up
            self._next = now
        elif self._timer:
            due = ctypes.c_longlong(-int((self._next - now) * 1e7))
            SetTimer(self._timer, ctypes.byref(due), 0, None, None, False)
            WaitFor(self._timer, 1000)
        else:
            time.sleep(self._next - now)
        now = time.perf_counter()
        passed, self._last = now - self._last, now
        return passed
