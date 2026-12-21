"""Start menu entries, made and removed by Setup.bat. Worlds are never touched."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ..config import ROOT
from . import autostart

ICON = Path(__file__).with_name("icon.ico")
ENTRIES = {"PIXEL CITY": "", "PIXEL CITY Wallpaper": " --wallpaper"}
SCRIPT = """$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:PC_LINK)
$s.TargetPath = $env:PC_TARGET; $s.Arguments = $env:PC_ARGS; $s.WorkingDirectory = $env:PC_FOLDER
$s.IconLocation = $env:PC_ICON; $s.Save()"""


def start_menu() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def install(folder: Path | None = None) -> list[Path]:
    made = []
    for name, options in ENTRIES.items():
        link = (folder or start_menu()) / f"{name}.lnk"
        subprocess.run(["powershell", "-NoProfile", "-Command", SCRIPT], check=True, creationflags=0x08000000,
                       env={**os.environ, "PC_LINK": str(link), "PC_FOLDER": str(ROOT), "PC_ICON": str(ICON),
                            "PC_TARGET": str(ROOT / ".venv" / "Scripts" / "pythonw.exe"),
                            "PC_ARGS": f'"{ROOT / "PixelCity.pyw"}"{options}'})
        if not link.exists():
            raise OSError(f"{link} was not created")
        made.append(link)
    return made


def uninstall(folder: Path | None = None, name: str = autostart.NAME) -> None:
    for entry in ENTRIES:
        ((folder or start_menu()) / f"{entry}.lnk").unlink(missing_ok=True)
    autostart.switch(False, name)
