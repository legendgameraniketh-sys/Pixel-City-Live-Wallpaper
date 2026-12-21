"""Start with Windows. Off until the user switches it on; switching it off removes every trace.

It is one value under the current user's own Run key, the same place Task Manager shows under "Startup apps".
"""
from __future__ import annotations

import sys
import winreg
from pathlib import Path

from ..config import ROOT

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager notes here that the user switched an entry off.
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
NAME = "PixelCity"


def command() -> str:
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python}" "{ROOT / "PixelCity.pyw"}" --wallpaper'


def _read(path: str, name: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def enabled(name: str = NAME) -> bool:
    approved = _read(APPROVED, name)
    return _read(RUN, name) is not None and not (approved and approved[0] & 1)


def switch(on: bool, name: str = NAME) -> None:
    if on and len(command()) > 260:
        raise OSError("the project folder's path is too long for Windows autostart")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        if on:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command())
        else:
            _remove(key, name)
    try:                                              # our own old mark only, so the new choice counts
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED, 0, winreg.KEY_SET_VALUE) as key:
            _remove(key, name)
    except OSError:
        pass


def _remove(key, name: str) -> None:
    try:
        winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass
