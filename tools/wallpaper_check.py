"""Runs the real live wallpaper with a throwaway world: measures it, breaks it, photographs it, closes it.

Your desktop shows the test world for about a minute. Add --covered to test resting behind windows instead.
"""
import ctypes
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

import numpy as np
import psutil
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pixel_city.desktop import winapi as api  # noqa: E402
from pixel_city.desktop.link import RemoteSession  # noqa: E402

SAVES = ROOT / "saves-test"
api.real_pixels()
gdi = ctypes.WinDLL("gdi32")


def photograph(hwnd, path):
    """The desktop layer; only its right half, because the icons on the left are private."""
    for lib, name in ((api.user, "GetDC"), (gdi, "CreateCompatibleDC"), (gdi, "CreateCompatibleBitmap"), (gdi, "SelectObject")):
        getattr(lib, name).restype = w.HANDLE
    r = api.window_rect(hwnd)
    screen = w.HANDLE(api.user.GetDC(None))
    dc = w.HANDLE(gdi.CreateCompatibleDC(screen))
    bitmap = w.HANDLE(gdi.CreateCompatibleBitmap(screen, r.w, r.h))
    gdi.SelectObject(dc, bitmap)
    api.user.PrintWindow(w.HWND(hwnd), dc, 2)
    data = ctypes.create_string_buffer(r.w * r.h * 4)
    gdi.GetBitmapBits(bitmap, len(data), data)
    gdi.DeleteObject(bitmap), gdi.DeleteDC(dc), api.user.ReleaseDC(None, screen)
    Image.frombuffer("RGB", (r.w, r.h), data, "raw", "BGRX", 0, 1).crop((r.w // 2, 0, r.w, r.h)).save(path)
    return np.asarray(Image.open(path).convert("RGB"), float)


def ours(*words):
    """Processes of this test only (a venv start has a small launcher and the real one; take the real one)."""
    found = []
    for p in psutil.process_iter(["cmdline", "name"]):
        line = " ".join(p.info["cmdline"] or ())
        if "pixel_city" in line and "saves-test" in line and all(x in line for x in words) and "python" in p.info["name"]:
            found.append(p)
    return [p for p in found if p.memory_info().rss > 30 << 20]


def wait(check, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        got = check()
        if got:
            return got
        time.sleep(0.2)
    sys.exit("nothing happened; see logs/")


def picture():
    parent = api.FindWindow("Progman", None)
    return api.FindWindowEx(parent, None, None, "PIXEL CITY wallpaper")


def shown(text):
    """Really on the desktop, not just drawn somewhere."""
    time.sleep(2)
    change = np.abs(photograph(api.FindWindow("Progman", None), PHOTO) - usual).mean()
    print(f"{text}: the desktop differs from usual by {change:.0f}")
    if change < 8:
        sys.exit("THE WALLPAPER IS NOT VISIBLE (the test world may still be running: quit it from the tray)")


PHOTO = ROOT / "screenshots" / "wallpaper.png"
PHOTO.parent.mkdir(exist_ok=True)
usual = photograph(api.FindWindow("Progman", None), PHOTO)
covered = "--covered" in sys.argv
began = time.time()
subprocess.run([str(ROOT / "PixelCityWallpaper.bat"), "--saves", "saves-test", "--seed", "12",
                *([] if covered else ["--always"])], cwd=ROOT, timeout=30)
hwnd = wait(picture)
print(f"wallpaper after {time.time() - began:.1f} s: {api.window_rect(hwnd)}")
time.sleep(6)
host, wall = wait(lambda: ours("--host"))[0], wait(lambda: ours("--view wallpaper"))[0]
for p in (host, wall):
    p.cpu_percent()
time.sleep(20)
for name, p in (("world", host), ("picture", wall)):
    print(f"{name}: cpu {p.cpu_percent() / psutil.cpu_count():.2f}% of the machine, {p.memory_info().rss >> 20} MB")
covered or shown("first picture")

wall.kill()
wait(lambda: not wall.is_running())
again = wait(lambda: [p for p in ours("--view wallpaper") if p.pid != wall.pid])[0]
wait(picture)
covered or shown("second picture")
print("killed the picture; it came back, the world never stopped:", host.is_running())
worlds = len(list(SAVES.glob("*/world.db")))
host.kill()                                     # the worst case: the process that owns the world dies
again.wait(20)
host = wait(lambda: [p for p in ours("--host") if p.pid != host.pid])[0]
again = wait(lambda: [p for p in ours("--view wallpaper") if p.pid != again.pid])[0]
wait(picture)
covered or shown("after a crash of the world's process")
print("still the same single world:", worlds == len(list(SAVES.glob("*/world.db"))) == 1)
link = wait(lambda: RemoteSession.join(SAVES, "check"))
print("state:", link.engine.snapshot.t, "s,", len(link.engine.snapshot.citizens), "people, model:",
      link.thinker and link.thinker.line())
link.ask("open")
window = wait(lambda: ours("--view window"))[0]
time.sleep(3)
print("full window open beside it:", window.is_running())
link.ask("quit")
for p in (host, again, window):
    p.wait(20)
time.sleep(9)                                   # long enough for the keeper to restart something by mistake
left = [p.pid for p in psutil.process_iter(["cmdline", "name"]) if "python" in p.info["name"]
        and p.pid != psutil.Process().pid and "saves-test" in (p.info["cmdline"] or ())]
if left:
    sys.exit(f"QUIT DID NOT QUIT: processes {left} are still there")
print("all closed; saved:", [p.parent.name for p in SAVES.glob("*/world.db")], "note left:", (SAVES / "host.json").exists())
time.sleep(1)
print("window left on the desktop:", bool(picture()),
      "/ usual wallpaper back:", np.abs(photograph(api.FindWindow("Progman", None), PHOTO.with_name("after.png")) - usual).mean() < 1)
PHOTO.with_name("after.png").unlink()
shutil.rmtree(SAVES)
