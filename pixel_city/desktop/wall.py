"""A process that only draws: the world as wallpaper on one area of the desktop. It holds nothing worth saving."""
from __future__ import annotations

import logging
import os
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import moderngl
import pygame

from ..app import company, make_renderer, open_gl
from ..render.bubbles import Bubbles
from . import wallpaper
from . import winapi as api
from .hand import Channel, Follower
from .link import RemoteSession
from .winapi import Rect

log = logging.getLogger(__name__)
DONE, NO_PLACE = 0, 3                  # exit codes; anything else is a crash


BATTERY = 30                          # pictures per second at most without a charger
STEPS = (60, 48, 40, 30, 24, 20, 15, 12, 10)


class Governor:
    """Settles on a rate this PC can hold. An even 30 looks smoother than something between 35 and 60."""

    def __init__(self, wanted: int):
        self.wanted, self.rate = wanted, wanted
        self._cost, self._calm = 0.0, 0

    def note(self, seconds: float) -> int:
        """Tell what one picture cost; returns the rate to use."""
        self._cost = seconds if not self._cost else self._cost * 0.95 + seconds * 0.05
        self._calm += 1
        if self._calm < 45:                        # one look every second or two
            return self.rate
        self._calm = 0
        steps = [self.wanted, *(s for s in STEPS if s < self.wanted)]
        fits = next((s for s in steps if self._cost * s < 0.88), steps[-1])
        if fits < self.rate:
            self.rate = fits
        elif fits > self.rate and self._cost * steps[steps.index(self.rate) - 1] < 0.72:
            self.rate = steps[steps.index(self.rate) - 1]            # up one step only with room to spare
        return self.rate


def run(session: RemoteSession, area: Rect, fps: int, pixel_size: int, shadow_size: int, bubbles: bool,
        turn: float = 0.0, always: bool = False, hand: str = "") -> int:
    api.real_pixels()
    open_gl((area.w, area.h), pygame.NOFRAME | pygame.HIDDEN)
    pygame.display.set_caption("PIXEL CITY wallpaper")
    ctx = moderngl.create_context()
    log.info("OpenGL: %s", ctx.info["GL_RENDERER"])
    renderer = make_renderer(ctx, session, pixel_size, shadow_size)
    renderer.camera.goal[2] += turn                       # every screen looks from another side
    renderer.camera.settle()
    renderer.camera.patience = 60.0                       # look around in peace before it goes back to the people
    follower = Follower(Channel(hand), area) if hand else None
    talk = Bubbles(ctx) if bubbles else None
    size, hwnd = (area.w, area.h), pygame.display.get_wm_info()["window"]

    def draw(dt):
        began = time.perf_counter()
        snap = session.engine.snapshot
        dx, dy = follower.moved() if follower else (0, 0)
        if dx or dy:                                      # the ground stays under the pointer
            k = renderer.camera.dist * 0.5 / area.h
            renderer.camera.nudge(right=-dx * k, forward=dy * k * 1.6)
        renderer.advance(dt, snap.weather, True, company(snap))
        renderer.render(ctx.screen, size, snap)
        if talk:
            talk.draw(renderer, snap, size)
        ctx.finish()                                      # so that the governor sees the real cost
        spent = time.perf_counter() - began
        pygame.display.flip()
        return spent

    try:
        draw(0.0)                                         # no black flash when it appears
        parent, icons = wallpaper.attach(hwnd, area)
    except wallpaper.NoDesktop as exc:
        log.warning("%s", exc)
        return NO_PLACE
    pygame.display.gl_set_attribute(pygame.GL_SWAP_CONTROL, 0)
    pace, governor, battery, awake = api.Pace(), Governor(fps), False, None
    checked, frames, late, spent = 0.0, 0, 0, 0.0
    began = told = time.perf_counter()
    while not session.lost:
        rate = 4 if not session.seen else min(BATTERY, governor.rate) if battery else governor.rate
        passed = pace.wait(rate)
        pygame.event.pump()
        now = time.perf_counter()
        if now - checked > 1:
            checked = now
            if not wallpaper.alive(hwnd, parent):
                log.info("Explorer restarted")
                return NO_PLACE
            if wallpaper.buried(hwnd, icons):
                wallpaper.place_at(hwnd, parent, icons, area)
            session.seen = always or not (session.dark or wallpaper.unseen(area))
            battery = api.on_battery()
            if awake != session.seen:
                awake = session.seen
                api.full_speed(awake)
        if session.seen:
            cost = draw(min(0.1, passed))
            governor.note(cost)
            frames, spent, late = frames + 1, spent + cost, late + (passed > 1.5 / rate)
        if now - told > 60 and frames:
            log.info("%.0f pictures per second wanted, %d chosen, %.1f ms each, %d of %d late",
                     fps, governor.rate, spent / frames * 1000, late, frames)
            told, frames, late, spent = now, 0, 0, 0.0
    log.info("wallpaper closed after %.0f s; last: %d per second, %.1f ms each, %d of %d late",
             time.perf_counter() - began, governor.rate, spent / max(1, frames) * 1000, late, frames)
    return DONE
