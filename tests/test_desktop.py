"""The live wallpaper: link between processes, host, places on the desktop, tray, autostart."""
import ctypes
import os
import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from pixel_city.config import ROOT, Settings
from pixel_city.desktop import autostart, host as host_module, tray, wall, wallpaper
from pixel_city.desktop import winapi as api
from pixel_city.desktop.host import Host
from pixel_city.desktop.link import NOTE, LinkServer, RemoteSession
from pixel_city.desktop.winapi import Rect
from pixel_city.persistence.store import Store
from pixel_city.world.defs import Veg

MAIN = Rect(0, 0, 1920, 1080, True)
SIDE = Rect(-1280, 200, 1280, 1024)


def until(check, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.03)
    return False


@pytest.fixture
def server(session, tmp_path):
    s = LinkServer(session, tmp_path)
    yield s
    s.close()


# ---- link ----------------------------------------------------------------------
def test_a_remote_viewer_sees_the_same_world_and_follows_changes(session, server, tmp_path):
    remote = RemoteSession.join(tmp_path, "window")
    assert remote.world.name == session.world.name
    assert all((remote.world.layers[n] == a).all() for n, a in session.world.layers.items())
    assert remote.engine.snapshot.citizens == session.engine.snapshot.citizens
    y, x = np.argwhere(~session.world.is_water)[40]
    with session.engine.lock:
        session.world.set_veg(int(x), int(y), Veg.NONE, 0.0)
        session.world.set_veg(int(x), int(y), Veg.OAK, 0.7)
        session.engine.advance(600)
    assert until(lambda: remote.engine.snapshot.t == session.engine.t)
    assert until(lambda: (remote.world.chunk_version == session.world.chunk_version).all())
    assert remote.world.veg[y, x] == Veg.OAK
    remote.close()
    assert until(lambda: not server.guests)


def test_remote_wishes_are_only_an_observers(session, tmp_path):
    asked = []
    server = LinkServer(session, tmp_path, lambda name, value: asked.append((name, value)))
    remote = RemoteSession.join(tmp_path, "window")
    remote.engine.set_speed(60)
    remote.engine.set_paused(True)
    remote.ask("kill_everyone", 1)
    assert until(lambda: session.engine.paused and session.engine.speed == 60 and asked)
    assert asked == [("kill_everyone", 1)]                  # goes to the host, which knows no such wish
    remote.close()
    server.close()
    assert not (tmp_path / NOTE).exists()


def test_strangers_without_the_key_stay_out_and_do_no_harm(session, server, tmp_path):
    from multiprocessing import AuthenticationError
    from multiprocessing.connection import Client
    with pytest.raises((AuthenticationError, OSError, EOFError)):
        Client(server.address, "AF_PIPE", authkey=b"wrong").recv()
    remote = RemoteSession.join(tmp_path, "window")
    assert remote is not None
    remote.close()


def test_no_host_or_a_stale_note_means_no_remote_world(tmp_path):
    assert RemoteSession.join(tmp_path, "window") is None
    (tmp_path / NOTE).write_text('{"pid": 1, "address": "\\\\\\\\.\\\\pipe\\\\pixel-city-gone", "key": "00"}')
    assert RemoteSession.join(tmp_path, "window") is None
    (tmp_path / NOTE).write_text("nonsense")
    assert RemoteSession.join(tmp_path, "window") is None


def test_viewer_notices_when_the_host_is_gone(session, tmp_path):
    server = LinkServer(session, tmp_path)
    remote = RemoteSession.join(tmp_path, "wallpaper")
    server.dismiss("wallpaper")
    assert until(lambda: remote.lost)
    remote.close()
    server.close()


def test_clocks_agree_between_processes():
    """Snapshots and speech carry perf_counter times, so it must be one clock for the whole PC."""
    before = time.perf_counter()
    there = float(subprocess.check_output([sys.executable, "-c", "import time; print(time.perf_counter())"]))
    assert before < there < time.perf_counter()


# ---- places ----------------------------------------------------------------------
def test_screens_become_areas():
    assert wallpaper.areas("all", [MAIN, SIDE]) == [MAIN, SIDE]
    assert wallpaper.areas("main", [MAIN, SIDE]) == [MAIN]
    assert wallpaper.areas("wide", [MAIN, SIDE]) == [Rect(-1280, 0, 3200, 1224, True)]
    assert wallpaper.areas("all", []) == []


def test_covered_screens_are_recognised(monkeypatch):
    assert wallpaper.hidden_share(MAIN, []) == 0
    assert wallpaper.hidden_share(MAIN, [Rect(-8, -8, 1936, 1096)]) == 1
    assert wallpaper.hidden_share(MAIN, [Rect(0, 0, 960, 1080), Rect(960, 0, 960, 1080)]) == 1
    assert 0.4 < wallpaper.hidden_share(MAIN, [Rect(0, 0, 960, 1080)]) < 0.6
    monkeypatch.setattr(api, "locked", lambda: False)
    monkeypatch.setattr(api, "monitors", lambda work_area=False: [MAIN, SIDE])
    monkeypatch.setattr(wallpaper, "solid_windows", lambda: [MAIN])
    assert wallpaper.unseen(MAIN) and not wallpaper.unseen(SIDE)
    assert not wallpaper.unseen(wallpaper.areas("wide", [MAIN, SIDE])[0])
    monkeypatch.setattr(api, "locked", lambda: True)
    assert wallpaper.unseen(SIDE)


def test_real_monitors_are_found():
    screens = api.monitors()
    assert screens and screens[0].primary and screens[0].w >= 640


# ---- host -------------------------------------------------------------------------
class Process:
    """Stands in for a drawing process."""
    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        self.returncode = 0

    def terminate(self):
        raise AssertionError("not needed")


@pytest.fixture
def host(session, settings, tmp_path, monkeypatch):
    h = Host(session, settings, tmp_path, tmp_path / "settings.json", tray=False)
    h.started, h.code = [], None

    def start(*options):
        h.started.append(options)
        return Process(h.code)
    h._start = start
    h.screens = [MAIN]
    monkeypatch.setattr(api, "monitors", lambda work_area=False: h.screens)
    monkeypatch.setattr(wallpaper, "repaint", lambda: None)
    yield h
    h.close()


def test_host_follows_the_screens(host):
    host.look_after()
    assert [p.area for p in host.pictures] == [MAIN] and "--area=0,0,1920,1080" in host.started[0]
    host.look_after()
    assert len(host.started) == 1
    host.screens, host._looked = [replace(MAIN, w=2560, h=1440), SIDE], 0
    host.look_after()
    assert len(host.started) == 3 and "--area=-1280,200,1280,1024" in host.started[2]
    host.obey("wallpaper", False)
    host.look_after()
    assert host.pictures == []


def test_host_gives_up_on_a_hopeless_picture_and_opens_the_window(host, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(host_module.time, "perf_counter", lambda: now[0])
    host.code = 1
    for _ in range(60):
        now[0] += 3
        host.look_after()
    walls = [o for o in host.started if "wallpaper" in o]
    assert len(walls) == host_module.TRIES and not host.shown
    assert [o for o in host.started if "window" in o] == [("--view", "window")]


def test_host_keeps_waiting_for_explorer(host, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(host_module.time, "perf_counter", lambda: now[0])
    host.code = wall.NO_PLACE
    for _ in range(60):
        now[0] += 3
        host.look_after()
    assert host.shown and len(host.started) > 20


def test_choices_are_stored_without_touching_others(host, tmp_path):
    Settings(ai_model="kept").save(tmp_path / "settings.json")
    host.obey("set", {"wallpaper_quality": "high", "wallpaper_fps": 999})
    stored = Settings.load(tmp_path / "settings.json")
    assert (stored.wallpaper_quality, stored.wallpaper_fps, stored.ai_model) == ("high", 60, "kept")
    host.look_after()
    assert "--look=60,2,3072,1" in host.started[-1]


def test_the_model_rests_when_nobody_watches(host, session, monkeypatch):
    monkeypatch.setattr(api, "on_battery", lambda: False)
    session.thinker = SimpleNamespace(pause=0, hushed="", stop=lambda: None)
    host.hush()
    assert "nobody" in session.thinker.hushed and session.thinker.pause == 45
    host.server.guests.append(SimpleNamespace(role="window", seen=True, leave=False, pid=0))
    host.hush()
    assert session.thinker.hushed == "" and session.thinker.pause == 12
    monkeypatch.setattr(api, "on_battery", lambda: True)
    host.hush()
    assert "battery" in session.thinker.hushed
    session.thinker = None


def test_hushed_thinker_asks_nothing(session):
    from pixel_city.ai.thinker import Thinker
    thinker = Thinker(session.engine, SimpleNamespace())           # any call to the model would fail
    thinker.hushed = "resting"
    assert thinker.turn() > 0 and thinker.status == "resting" and thinker.stats["asked"] == 0


def test_menu_offers_no_power_over_the_world(host):
    words = " ".join(e[0].lower() for e in host.menu() if e)
    assert "start with windows" in words and "quit" in words
    assert not any(bad in words for bad in ("spawn", "build", "kill", "command", "create"))


def test_governor_finds_an_even_rate():
    g = wall.Governor(60)
    for _ in range(400):
        g.note(0.025)
    assert g.rate == 30
    for _ in range(400):
        g.note(0.004)
    assert g.rate == 60
    for _ in range(400):
        g.note(0.5)
    assert g.rate == 10


def test_pictures_are_evenly_spaced():
    pace = api.Pace()
    pace.wait(60)
    gaps = [pace.wait(60) for _ in range(40)]
    assert 0.0155 < sum(gaps) / len(gaps) < 0.0185


# ---- Windows itself -------------------------------------------------------------------
def test_shutdown_message_saves_the_world(session):
    saved = []
    desk = tray.Desk(lambda: saved.append(session.save()))
    desk.start()
    assert desk.ready.wait(5) and desk.hwnd
    done = ctypes.c_size_t()
    send = lambda m, p: api.SendTimeout(desk.hwnd, m, p, 0, 0, 5000, ctypes.byref(done))     # noqa: E731
    assert send(tray.WM_QUERYENDSESSION, 0) and done.value == 1          # never stands in the way
    send(tray.WM_ENDSESSION, 0)
    assert saved == []                                                   # somebody cancelled the shutdown
    send(tray.WM_ENDSESSION, 1)
    assert len(saved) == 1
    send(tray.WM_POWERBROADCAST, tray.SUSPEND)
    assert len(saved) == 2
    desk.stop()
    assert not desk.is_alive()


def test_tray_menu_builds_every_entry(host):
    actions = []
    desk = tray.Desk(lambda: None)
    menu = desk._build(host.menu(), actions)
    count = api.user.GetMenuItemCount
    count.argtypes = [ctypes.c_void_p]
    assert count(menu) == len(host.menu()) and len(actions) > 15
    tray.DestroyMenu(menu)


def test_autostart_goes_on_and_off_without_a_trace():
    name = f"PixelCityTest{os.getpid()}"                                 # never the user's own entry
    assert not autostart.enabled(name)
    try:
        autostart.switch(True, name)
        assert autostart.enabled(name)
        assert autostart._read(autostart.RUN, name) == autostart.command()
    finally:
        autostart.switch(False, name)
    assert autostart._read(autostart.RUN, name) is None
    autostart.switch(False, name)                                        # twice does no harm
    assert (ROOT / "PixelCity.pyw").exists()


def test_killing_the_drawing_process_leaves_the_world_alone(tmp_path, settings):
    """Real processes: a host that owns a world, a window that draws it and dies."""
    from pixel_city.session import Session
    session = Session.create(settings, tmp_path, seed=5, size=64, start_hour=8)
    session.start()
    server = LinkServer(session, tmp_path)
    window = subprocess.Popen([sys.executable, "-m", "pixel_city", "--view", "window", "--hidden",
                               "--saves", str(tmp_path)], cwd=ROOT)
    try:
        assert until(lambda: server.guests, 30)
        time.sleep(1.5)
        assert window.poll() is None
        window.kill()
        assert until(lambda: not server.guests, 10)
        before = session.engine.t
        assert until(lambda: session.engine.t > before)
    finally:
        window.kill()
        server.close()
        session.close()
    again = Store(tmp_path / next(p.name for p in tmp_path.iterdir() if p.is_dir()))
    assert again.load_world().name == session.world.name
    again.close()
