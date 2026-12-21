"""A hidden window on its own thread: the tray icon with its menu, and Windows' word that it is about to shut down."""
from __future__ import annotations

import ctypes
import logging
import threading
import uuid
from collections.abc import Callable
from ctypes import wintypes as w
from pathlib import Path

from .winapi import LRESULT, WNDPROC, _declare, kernel, shell, user

log = logging.getLogger(__name__)
ICON = Path(__file__).with_name("icon.ico")
WM_DESTROY, WM_CLOSE, WM_QUERYENDSESSION, WM_ENDSESSION = 0x2, 0x10, 0x11, 0x16
WM_POWERBROADCAST, SUSPEND, TRAY, TELL, REFRESH = 0x218, 4, 0x8001, 0x8002, 0x8003
LEFT_DOUBLE, RIGHT_UP, KEY_MENU = 0x203, 0x205, 0x7B
GRAYED, CHECKED, POPUP, SEPARATOR, DEFAULT = 0x1, 0x8, 0x10, 0x800, 0x1000


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("extra", ctypes.c_int), ("window_extra", ctypes.c_int),
                ("instance", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("brush", w.HANDLE),
                ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class NOTIFYICON(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT), ("message", w.UINT),
                ("icon", w.HANDLE), ("tip", w.WCHAR * 128), ("state", w.DWORD), ("mask", w.DWORD),
                ("info", w.WCHAR * 256), ("version", w.UINT), ("title", w.WCHAR * 64), ("info_flags", w.DWORD),
                ("guid", ctypes.c_byte * 16), ("balloon", w.HANDLE)]


DefWindowProc = _declare(user, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
RegisterClass = _declare(user, "RegisterClassW", w.ATOM, ctypes.POINTER(WNDCLASS))
UnregisterClass = _declare(user, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
CreateWindow = _declare(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int,
                        ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
DestroyWindow = _declare(user, "DestroyWindow", w.BOOL, w.HWND)
PostMessage = _declare(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
PostQuit = _declare(user, "PostQuitMessage", None, ctypes.c_int)
GetMessage = _declare(user, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
Dispatch = _declare(user, "DispatchMessageW", LRESULT, ctypes.POINTER(w.MSG))
Registered = _declare(user, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
LoadImage = _declare(user, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT)
CreatePopup = _declare(user, "CreatePopupMenu", w.HMENU)
AppendMenu = _declare(user, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
TrackPopup = _declare(user, "TrackPopupMenu", ctypes.c_int, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int,
                      ctypes.c_int, w.HWND, ctypes.c_void_p)
DestroyMenu = _declare(user, "DestroyMenu", w.BOOL, w.HMENU)
SetForeground = _declare(user, "SetForegroundWindow", w.BOOL, w.HWND)
GetCursor = _declare(user, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
BlockReason = _declare(user, "ShutdownBlockReasonCreate", w.BOOL, w.HWND, w.LPCWSTR)
NotifyIcon = _declare(shell, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICON))
ModuleHandle = _declare(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)

PowerNotice = _declare(user, "RegisterPowerSettingNotification", w.HANDLE, w.HANDLE, ctypes.c_char_p, w.DWORD)
SETTING_CHANGED = 0x8013
SCREEN_STATE = uuid.UUID("6fe69556-704a-47a0-8f24-c28d936fda47").bytes_le


class DISPLAY(ctypes.Structure):
    _fields_ = [("setting", ctypes.c_ubyte * 16), ("length", w.DWORD), ("state", w.DWORD)]      # 0 off, 1 on, 2 dimmed


# A menu entry: (text, action, ticked, enabled), (text, [entries]) or None for a line.
Entry = tuple | None


class Desk(threading.Thread):
    """`on_sleep` saves the world; it runs when Windows shuts down, logs off or goes to sleep."""

    def __init__(self, on_sleep: Callable[[], None], menu: Callable[[], list[Entry]] | None = None,
                 on_open: Callable[[], None] = lambda: None, tip: str = "PIXEL CITY"):
        super().__init__(name="tray", daemon=True)
        self.on_sleep, self.menu, self.on_open, self.tip = on_sleep, menu, on_open, tip
        self.hwnd, self.ready, self.shown = None, threading.Event(), False
        self._message = ("", "")
        self.screen_on = True

    # ---- used from other threads ---------------------------------------------
    def tell(self, title: str, text: str) -> None:
        """A short notice from the tray icon."""
        self._message = (title, text)
        PostMessage(self.hwnd, TELL, 0, 0)

    def describe(self, tip: str) -> None:
        """Also puts the icon back if Windows did not take it earlier."""
        if tip != self.tip or not self.shown:
            self.tip = tip
            PostMessage(self.hwnd, REFRESH, 0, 0)

    def stop(self) -> None:
        if self.hwnd:
            PostMessage(self.hwnd, WM_CLOSE, 0, 0)
            self.join(3)

    # ---- the window's own thread ------------------------------------------------
    def run(self) -> None:
        try:
            instance, name = ModuleHandle(None), f"PixelCityDesk{id(self):x}"
            self._proc = WNDPROC(self._handle)                   # kept, or Python would collect it
            kind = WNDCLASS(proc=self._proc, instance=instance, name=name)
            RegisterClass(ctypes.byref(kind))
            self._explorer = Registered("TaskbarCreated")
            self._icon = LoadImage(None, str(ICON), 1, 0, 0, 0x10 | 0x40)
            # A real (never shown) window: message-only windows are not told about shutdown.
            self.hwnd = CreateWindow(0, name, "PIXEL CITY", 0, 0, 0, 0, 0, None, None, instance, None)
            PowerNotice(self.hwnd, SCREEN_STATE, 0)
            if self.menu:
                self._icon_call(0)
            self.ready.set()
            message = w.MSG()
            while GetMessage(ctypes.byref(message), None, 0, 0) > 0:
                Dispatch(ctypes.byref(message))
            UnregisterClass(name, instance)
        except Exception:
            log.exception("the tray icon failed")
        finally:
            self.hwnd = None
            self.ready.set()

    def _icon_call(self, action: int, title: str = "", text: str = "") -> bool:
        data = NOTIFYICON(cbSize=ctypes.sizeof(NOTIFYICON), hwnd=self.hwnd, id=1, flags=0x1 | 0x2 | 0x4,
                          message=TRAY, icon=self._icon, tip=self.tip[:127])
        if text:
            data.flags |= 0x10
            data.title, data.info, data.info_flags = title[:63], text[:255], 0x1
        done = bool(NotifyIcon(action, ctypes.byref(data)))
        self.shown = done and action != 2
        return done

    def _handle(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_QUERYENDSESSION:
                BlockReason(hwnd, "Saving your world")
                return 1
            if (message == WM_ENDSESSION and wparam) or (message == WM_POWERBROADCAST and wparam == SUSPEND):
                log.info("Windows is %s; saving", "shutting down" if message == WM_ENDSESSION else "going to sleep")
                self.on_sleep()
                return 0
            if message == WM_POWERBROADCAST and wparam == SETTING_CHANGED:
                self.screen_on = ctypes.cast(lparam, ctypes.POINTER(DISPLAY))[0].state != 0
                return 1
            if self.menu:
                if message == TRAY and lparam == LEFT_DOUBLE:
                    self.on_open()
                elif message == TRAY and lparam in (RIGHT_UP, KEY_MENU):
                    self._popup()
                elif message == self._explorer:
                    self._icon_call(0)
                elif message == REFRESH:
                    self._icon_call(1) or self._icon_call(0)
                elif message == TELL:
                    self._icon_call(1, *self._message)
            if message == WM_CLOSE:
                if self.menu:
                    self._icon_call(2)
                DestroyWindow(hwnd)
                return 0
            if message == WM_DESTROY:
                PostQuit(0)
                return 0
        except Exception:
            log.exception("tray message %#x", message)
        return DefWindowProc(hwnd, message, wparam, lparam)

    def _popup(self) -> None:
        actions: list[Callable] = []
        menu = self._build(self.menu(), actions)
        spot = w.POINT()
        GetCursor(ctypes.byref(spot))
        SetForeground(self.hwnd)                                 # otherwise a click elsewhere leaves the menu open
        chosen = TrackPopup(menu, 0x100 | 0x80 | 0x2, spot.x, spot.y, 0, self.hwnd, None)
        PostMessage(self.hwnd, 0, 0, 0)
        DestroyMenu(menu)
        if chosen:
            actions[chosen - 1]()

    def _build(self, entries: list[Entry], actions: list[Callable]):
        menu = CreatePopup()
        for e in entries:
            if e is None:
                AppendMenu(menu, SEPARATOR, 0, None)
            elif isinstance(e[1], list):
                AppendMenu(menu, POPUP, self._build(e[1], actions), e[0])
            else:
                text, action, *rest = e
                ticked, enabled = (*rest, *(False, True)[len(rest):])
                actions.append(action)
                AppendMenu(menu, CHECKED * ticked | GRAYED * (not enabled), len(actions), text)
        return menu
