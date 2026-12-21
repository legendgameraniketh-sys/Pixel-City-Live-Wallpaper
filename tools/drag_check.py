"""Drags the real desktop with a throwaway world. Waits until nobody uses the PC; puts windows and pointer back."""
import ctypes
import json
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
code = (ROOT / "tools" / "wallpaper_check.py").read_text("utf-8").split("def shown")[0]
exec(code.replace("__file__", repr(str(ROOT / "tools" / "x.py"))))      # its helpers: photograph, ours, wait, picture
from pixel_city.desktop import hand  # noqa: E402

ctypes.OleDLL("ole32").CoInitialize(None)
user = api.user


class LAST(ctypes.Structure):
    _fields_ = [("size", w.UINT), ("tick", w.UINT)]


def idle():
    last = LAST(8)
    user.GetLastInputInfo(ctypes.byref(last))
    return (ctypes.windll.kernel32.GetTickCount() - last.tick) / 1000


def toggle_desktop():
    subprocess.run(["powershell", "-NoProfile", "-Command", "(New-Object -ComObject Shell.Application).ToggleDesktop()"])


def mouse(flags):
    hand.SendInput(1, (hand.INPUT * 1)(hand.INPUT(0, hand.MOUSEINPUT(flags=flags))), ctypes.sizeof(hand.INPUT))


def move(x, y):
    user.SetCursorPos(x, y)
    # SetCursorPos alone is not seen by mouse hooks; a tiny real movement is
    hand.SendInput(1, (hand.INPUT * 1)(hand.INPUT(0, hand.MOUSEINPUT(dx=1, dy=0, flags=1))), ctypes.sizeof(hand.INPUT))
    time.sleep(0.03)


subprocess.run([str(ROOT / "PixelCityWallpaper.bat"), "--saves", "saves-test", "--seed", "12", "--no-ai"], cwd=ROOT)
wait(picture)
name = f"pixel-city-hand-{json.loads((SAVES / 'host.json').read_text())['pid']}"
channel, home, shown, ok = hand.Channel(name), w.POINT(), False, True
progman, shots = api.FindWindow("Progman", None), ROOT / "screenshots"
try:
    end = time.time() + 25
    while idle() < 6 and time.time() < end:
        time.sleep(0.5)
    if idle() < 6:
        sys.exit("somebody is using the PC; try again later")
    hand.GetCursor(ctypes.byref(home))
    toggle_desktop()
    shown = True
    time.sleep(3)
    spots = [w.POINT(x, y) for y in range(60, 1000, 60) for x in range(40, 1900, 60)]
    desk = [p for p in spots if hand.over_desktop(p)]
    icons = [p for p in desk if hand.on_icon(p)]
    print(f"{len(desk)} of {len(spots)} spots are desktop, {len(icons)} of them icons")
    empty = [p for p in desk if p.x > 1000 and not hand.on_icon(p)]
    p = min(empty, key=lambda q: abs(q.x - 1400) + abs(q.y - 500))
    before = photograph(progman, shots / "drag-before.png")
    move(p.x, p.y)
    time.sleep(0.3)
    mouse(0x2)
    for i in range(30):
        move(p.x - 12 * i, p.y + 4 * i)
    during = photograph(progman, shots / "drag-during.png")
    mouse(0x4)
    time.sleep(1)
    total = channel.read()
    print("drag reported:", total, "picture changed by", round(np.abs(during - before).mean()))
    move(p.x, p.y)
    time.sleep(0.3)
    mouse(0x2), mouse(0x4)
    time.sleep(0.4)
    print("a click moved nothing:", channel.read() == total)
    ok = total[2] < -250 and total[3] > 80 and channel.read() == total and len(icons) < len(desk)
finally:
    if shown:
        user.SetCursorPos(home.x, home.y)
        toggle_desktop()
    link = RemoteSession.join(SAVES, "check")
    link.ask("quit")
    end = time.time() + 15
    while (SAVES / "host.json").exists() and time.time() < end:
        time.sleep(0.2)
    time.sleep(2)
    shutil.rmtree(SAVES, ignore_errors=True)
print("OK" if ok else "DRAGGING DOES NOT WORK")
