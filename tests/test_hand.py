"""Dragging the wallpaper on the desktop."""
import os
import subprocess
import sys
import time

from pixel_city.config import ROOT, Settings
from pixel_city.desktop.hand import DOWN, MOVE, SLACK, UP, Channel, Follower, Grip
from pixel_city.desktop.winapi import Rect


def grip():
    told, clicks = [], []
    return Grip(lambda start, total: told.append((start, total)), lambda: clicks.append(1)), told, clicks


def test_a_drag_moves_the_view_and_explorer_sees_nothing():
    g, told, clicks = grip()
    assert g.event(DOWN, 100, 100, True)
    assert not g.event(MOVE, 130, 110, True)               # the pointer itself keeps moving
    assert not g.event(MOVE, 150, 90, False)               # over an icon by now: still the same drag
    assert g.event(UP, 150, 90, False)
    assert told[-1] == ((100, 100), (50, -10)) and not clicks
    assert not g.event(MOVE, 300, 300, True) and len(told) == 2


def test_a_click_stays_a_click():
    g, told, clicks = grip()
    assert g.event(DOWN, 100, 100, True)
    g.event(MOVE, 100 + SLACK, 100, True)
    assert g.event(UP, 100 + SLACK, 100, True)
    assert clicks == [1] and not told


def test_icons_and_held_keys_are_left_alone():
    g, told, clicks = grip()
    for e in ((DOWN, 5, 5), (MOVE, 90, 90), (UP, 90, 90)):
        assert not g.event(*e, False)
    assert not told and not clicks


def test_only_the_screen_where_it_began_follows():
    name = f"pixel-city-test-{os.getpid()}"
    writer = Channel(name)
    left, right = (Follower(Channel(name), Rect(x, 0, 1000, 800)) for x in (0, 1000))
    writer.write((1200, 50), (30, -4))
    assert right.moved() == (30, -4) and left.moved() == (0, 0)
    assert right.moved() == (0, 0)
    writer.write((10, 50), (35, -4))
    assert left.moved() == (5, 0) and right.moved() == (0, 0)


def test_helper_is_small_and_leaves_with_its_owner():
    import psutil
    owner = subprocess.Popen([sys._base_executable, "-c", "import time; time.sleep(60)"])
    helper = subprocess.Popen([sys.executable, "-m", "pixel_city", "--view", "hand", "--hand=pixel-city-test-x",
                               f"--owner={owner.pid}"], cwd=ROOT)
    try:
        time.sleep(2)
        assert helper.poll() is None
        family = [psutil.Process(helper.pid), *psutil.Process(helper.pid).children()]
        assert max(p.memory_info().rss for p in family) < 45 << 20
        owner.kill()
        assert helper.wait(5) == 0
    finally:
        owner.kill(), helper.kill()


def test_host_lends_a_hand_only_when_wanted(session, tmp_path):
    from pixel_city.desktop.host import Host
    host = Host(session, Settings(), tmp_path, tmp_path / "s.json", tray=False)
    started = []

    class P:
        gone = None
        def poll(self): return self.gone
        def terminate(self): self.gone = 1
    host._start = lambda *o: started.append(o) or P()
    host.lend_hand(), host.lend_hand()
    assert len(started) == 1 and "hand" in started[0]
    host.settings.wallpaper_drag = False
    host.lend_hand()
    assert host.hand is None and len(started) == 1
    host.close()


LIST_WITH_ICON = """
import ctypes, sys, time
from ctypes import wintypes as w
from pixel_city.desktop import winapi as api
from pixel_city.desktop.tray import CreateWindow, GetMessage, Dispatch
api.real_pixels()
ctypes.windll.comctl32.InitCommonControls()
class ITEM(ctypes.Structure):
    _fields_ = [("mask", w.UINT), ("item", ctypes.c_int), ("sub", ctypes.c_int), ("state", w.UINT), ("smask", w.UINT),
                ("text", w.LPWSTR), ("size", ctypes.c_int), ("image", ctypes.c_int), ("param", w.LPARAM)]
class RECT(w.RECT): pass
h = CreateWindow(0x08000088, "SysListView32", "", 0x90000000, 40, 40, 320, 240, None, None, None, None)
send = api.user.SendMessageW
send.argtypes = [w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p]
item = ITEM(mask=1, text="A test icon")
send(h, 0x104D, 0, ctypes.byref(item))
r = w.RECT(left=0)
send(h, 0x100E, 0, ctypes.byref(r))
print((r.left + r.right) // 2 + 40, r.bottom - 8 + 40, flush=True)
m = w.MSG()
while GetMessage(ctypes.byref(m), None, 0, 0) > 0:
    Dispatch(ctypes.byref(m))
"""


def test_a_real_icon_is_told_from_an_empty_spot():
    """The same Windows control as the desktop's, in another process, small and never in the foreground."""
    import ctypes
    from ctypes import wintypes as w

    from pixel_city.desktop import hand, winapi
    winapi.real_pixels()
    ctypes.OleDLL("ole32").CoInitialize(None)
    other = subprocess.Popen([sys.executable, "-c", LIST_WITH_ICON], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        x, y = map(int, other.stdout.readline().split())
        time.sleep(0.3)
        icon, bare = w.POINT(x, y), w.POINT(330, 250)
        assert winapi.class_name(hand.WindowAt(icon)) == "SysListView32"
        assert hand.on_icon(icon) and not hand.on_icon(bare)
        assert not hand.over_desktop(icon)                      # an ordinary window is never touched
    finally:
        other.kill()
