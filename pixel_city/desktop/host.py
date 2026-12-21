"""The process behind the live wallpaper. It owns the world, draws nothing, and looks after the processes that draw."""
from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import time
from ctypes import byref
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path

from ..config import QUALITY, ROOT, SETTINGS_FILE, Settings
from ..sim import clock
from . import autostart, wall, wallpaper
from . import winapi as api
from .link import LinkServer
from .tray import Desk, SetForeground

log = logging.getLogger(__name__)
QUICK, TRIES = 20.0, 4                # a picture that dies this soon, this often, is given up
NO_WINDOW = 0x08000000
SPEEDS = {"Real time": 1.0, "A minute per second": 60.0, "Ten minutes per second": 600.0, "An hour per second": 3600.0}
SCREENS = {"all": "Every screen", "main": "Only the main screen", "wide": "One picture across all"}


@dataclass
class Picture:
    area: api.Rect
    process: subprocess.Popen | None = None
    began: float = 0.0
    failures: int = 0
    retry: float = 0.0


class Host:
    def __init__(self, session, settings: Settings, root: Path, settings_file: Path = SETTINGS_FILE,
                 always: bool = False, tray: bool = True):
        self.session, self.settings, self.root, self.file, self.always = session, settings, root, settings_file, always
        self.todo: queue.Queue = queue.Queue()
        self.pictures: list[Picture] = []
        self.shown, self.running, self._looked = True, True, 0.0
        self.channel = f"pixel-city-hand-{os.getpid()}"
        self.hand, self._hand_at = None, -1e9
        self.server = LinkServer(session, root, lambda name, value: self.todo.put((name, value)))
        self.desk = Desk(session.save, self.menu if tray else None, lambda: self.todo.put(("open", None)),
                         self.describe())
        self.desk.start()
        self.desk.ready.wait(5)

    # ---- words ------------------------------------------------------------------
    def describe(self) -> str:
        snap = self.session.engine.snapshot
        return f"{self.session.world.name}: {len(snap.citizens)} people\n{clock.label(snap.now())}"

    def menu(self) -> list:
        def do(name, value=None):
            return lambda: self.todo.put((name, value))
        s, engine = self.settings, self.session.engine
        name = self.session.world.name
        return [
            (f"Open {name}", do("open")), None,
            ("Show the wallpaper", do("wallpaper", not self.shown), self.shown),
            ("Pause time", do("pause", not engine.paused), engine.paused),
            ("Speed of time", [(text, do("speed", v), engine.speed == v) for text, v in SPEEDS.items()]), None,
            ("Picture", [(q.capitalize(), do("set", {"wallpaper_quality": q}), s.wallpaper_quality == q)
                         for q in QUALITY]),
            ("Pictures per second", [(str(n), do("set", {"wallpaper_fps": n}), s.wallpaper_fps == n)
                                     for n in (10, 15, 24, 30, 60)]),
            ("Screens", [(text, do("set", {"wallpaper_screens": v}), s.wallpaper_screens == v)
                         for v, text in SCREENS.items()]),
            ("Show conversations", do("set", {"wallpaper_bubbles": not s.wallpaper_bubbles}), s.wallpaper_bubbles),
            ("Drag the view with the left button", do("set", {"wallpaper_drag": not s.wallpaper_drag}), s.wallpaper_drag),
            None,
            ("Start with Windows", do("autostart", not autostart.enabled()), autostart.enabled()),
            ("Save and quit", do("quit"))]

    # ---- wishes -----------------------------------------------------------------
    def obey(self, name: str, value) -> None:
        if name in ("pause", "speed"):
            self.server.obey(name, value)
            if name == "speed":
                self.session.engine.set_paused(False)
        elif name == "open":
            self.open_window()
        elif name == "wallpaper":
            self.shown = not self.shown if value is None else bool(value)
            self.restart_pictures()
        elif name == "set":
            stored = Settings.load(self.file)              # other choices on disk stay as they are
            for k, v in value.items():
                setattr(self.settings, k, v)
                setattr(stored, k, v)
            self.settings.clean()
            stored.clean().save(self.file)
            self.restart_pictures()
        elif name == "autostart":
            try:
                autostart.switch(bool(value))
            except OSError as exc:
                self.desk.tell("Start with Windows", f"That did not work: {exc}")
        elif name == "quit":
            self.running = False
        else:
            log.warning("unknown wish %r", name)

    # ---- the processes that draw ---------------------------------------------------
    def _start(self, *options: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", "pixel_city", "--saves", str(self.root.resolve()), *options],
                                cwd=ROOT, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_window(self) -> None:
        pids = {g.pid for g in list(self.server.guests) if g.role == "window"}
        if not pids:
            self._start("--view", "window")
            return

        @api.ENUMWINDOWS
        def visit(h, _):
            pid = w.DWORD()
            api.user.GetWindowThreadProcessId(w.HWND(h), byref(pid))
            if pid.value in pids and api.IsWindowVisible(h):
                api.ShowWindow(h, 9)
                SetForeground(h)
            return True
        api.EnumWindows(visit, 0)

    def restart_pictures(self) -> None:
        self.server.dismiss("wallpaper")
        self._finish([p.process for p in self.pictures if p.process])
        self.pictures, self._looked = [], 0.0

    @staticmethod
    def _finish(processes, patience: float = 4.0) -> None:
        """They were asked to close; whoever is stuck is ended. Only processes this host started."""
        until = time.perf_counter() + patience
        for p in processes:
            try:
                p.wait(max(0.1, until - time.perf_counter()))
            except subprocess.TimeoutExpired:
                log.warning("a drawing process did not answer; ending it")
                p.terminate()

    def lend_hand(self) -> None:
        """One helper watches the mouse for all pictures, as long as there are any."""
        wanted, alive = self.shown and self.settings.wallpaper_drag, self.hand and self.hand.poll() is None
        if wanted and not alive and time.perf_counter() - self._hand_at > 30:
            self._hand_at = time.perf_counter()
            self.hand = self._start("--view", "hand", f"--hand={self.channel}", f"--owner={os.getpid()}")
        elif alive and not wanted:
            self.hand.terminate()                          # holds nothing; Windows takes its mouse hook back
            self.hand, self._hand_at = None, -1e9

    def look_after(self) -> None:
        """Right number of pictures in the right places; dead ones come back, hopeless ones do not."""
        now = time.perf_counter()
        if now - self._looked > 2:
            self._looked = now
            wanted = wallpaper.areas(self.settings.wallpaper_screens, api.monitors()) if self.shown else []
            if wanted and wanted != [p.area for p in self.pictures]:          # new resolution or screen
                self.restart_pictures()
                self.pictures, self._looked = [Picture(a) for a in wanted], now
        for n, p in enumerate(self.pictures):
            if p.process and p.process.poll() is not None:
                code, p.process = p.process.returncode, None
                p.failures = 0 if code == wall.NO_PLACE or now - p.began > QUICK else p.failures + 1
                p.retry = now + (2 if p.failures < 2 else 4 * p.failures)
                log.warning("picture %d ended with code %s", n, code)
                if p.failures >= TRIES:
                    log.error("the wallpaper cannot be drawn; opening the window instead")
                    self.desk.tell("The wallpaper could not be shown", "Your world is safe. It opens in a window.")
                    self.shown = False
                    self.restart_pictures()
                    self.open_window()
                    return
            if not p.process and now >= p.retry:
                a, p.began = p.area, now
                pixel, shadow = QUALITY[self.settings.wallpaper_quality]
                p.process = self._start(
                    "--view", "wallpaper", f"--area={a.x},{a.y},{a.w},{a.h}", f"--turn={n * 1.6}",
                    f"--hand={self.channel if self.settings.wallpaper_drag else ''}",
                    f"--look={self.settings.wallpaper_fps},{pixel},{shadow},{int(self.settings.wallpaper_bubbles)}",
                    *(["--always"] if self.always else []))

    def hush(self) -> None:
        """The model rests while nobody can see the world, and on battery. Life itself goes on."""
        self.server.dark = not self.desk.screen_on
        thinker = self.session.thinker
        if thinker:
            window = any(g.role == "window" for g in list(self.server.guests))
            thinker.pause = self.settings.ai_pause_seconds if window else self.settings.wallpaper_ai_pause_seconds
            thinker.hushed = ("resting, nobody is watching" if not self.server.seen
                              else "resting on battery" if api.on_battery() else "")

    # ---- life ---------------------------------------------------------------------
    def run(self, seconds: float | None = None) -> None:
        log.info("host %d keeps %s alive", os.getpid(), self.session.world.name)
        began = described = time.perf_counter()
        while self.running and (seconds is None or time.perf_counter() - began < seconds):
            try:
                try:
                    self.obey(*self.todo.get(timeout=0.5))
                except queue.Empty:
                    pass
                self.look_after()
                self.lend_hand()
                self.hush()
                if self.desk.menu and time.perf_counter() - described > 5:
                    described = time.perf_counter()
                    self.desk.describe(self.describe())
            except Exception:
                log.exception("host trouble")
                time.sleep(1)

    def close(self) -> None:
        self.server.dismiss()
        if self.hand and self.hand.poll() is None:
            self.hand.terminate()
        self._finish([p.process for p in self.pictures if p.process])
        self.desk.stop()
        self.server.close()
        wallpaper.repaint()
