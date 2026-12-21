"""Starts the real launcher with a throwaway world, measures it, captures the window and closes it."""
import ctypes
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import psutil
from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
WARM = float(sys.argv[1]) if len(sys.argv) > 1 else 4      # seconds to watch before measuring
SAVES = ROOT / "saves-test"
user = ctypes.windll.user32
user.SetProcessDPIAware()


def find():
    """Windows of processes that were started for this test only."""
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def visit(h, _):
        text = ctypes.create_unicode_buffer(200)
        user.GetWindowTextW(h, text, 200)
        if text.value.startswith("PIXEL CITY - "):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if "saves-test" in psutil.Process(pid.value).cmdline():
                found.append((h, psutil.Process(pid.value)))
        return True
    user.EnumWindows(visit, 0)
    return found


began = time.time()
subprocess.run([str(ROOT / "PixelCity.bat"), "--saves", "saves-test", "--seed", "12"], cwd=ROOT, timeout=30)
while not find():
    if time.time() - began > 30:
        sys.exit("no window appeared; see logs/pixel_city.log")
    time.sleep(0.1)
print(f"window after {time.time() - began:.1f}s")
window, process = find()[0]
user.SetForegroundWindow(window)
time.sleep(WARM)
process.cpu_percent()
time.sleep(12)
print(f"cpu {process.cpu_percent() / psutil.cpu_count():.2f}% of the machine, {process.memory_info().rss >> 20} MB")
r, p = wintypes.RECT(), wintypes.POINT(0, 0)
user.GetClientRect(window, ctypes.byref(r))
user.ClientToScreen(window, ctypes.byref(p))
(ROOT / "screenshots").mkdir(exist_ok=True)
ImageGrab.grab((p.x, p.y, p.x + r.right, p.y + r.bottom)).save(ROOT / "screenshots" / "window.png")
user.PostMessageW(window, 0x10, 0, 0)          # the same message as clicking the X
process.wait(15)
print("closed cleanly; saved:", [w.name for w in SAVES.glob("*/world.db") for w in [w.parent]])
shutil.rmtree(SAVES)
