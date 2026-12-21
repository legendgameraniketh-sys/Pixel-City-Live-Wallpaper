"""The standalone viewer: a window onto a world. It observes; it never instructs."""
from __future__ import annotations

import ctypes
import faulthandler
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import moderngl
import psutil
import pygame

from .config import LOGS, ROOT, Settings
from .dashboard import format_dashboard, format_history
from .render import shaders
from .render.bubbles import Bubbles
from .render.renderer import Renderer
from .session import Session
from .sim import clock

log = logging.getLogger(__name__)
ICON = Path(__file__).parent / "desktop" / "icon.png"
SPEEDS = {pygame.K_1: 1.0, pygame.K_2: 60.0, pygame.K_3: 600.0, pygame.K_4: 3600.0}
HELP = ("drag / WASD  move      right-drag / QE  turn      wheel  zoom",
        "1-4  time speed      space  pause      F3  performance      F4  dashboard      F5  history",
        "M  change model      F9  live wallpaper      F11  fullscreen      F12  screenshot      H  hide text")


def setup_logging(name: str = "pixel_city") -> None:
    """Every kind of process has its own file, because Windows cannot rotate a file that is open twice."""
    LOGS.mkdir(exist_ok=True)
    handler = RotatingFileHandler(LOGS / f"{name}.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    crashes = open(LOGS / f"{name}-crash.log", "a", encoding="utf-8")     # for crashes Python cannot report itself
    faulthandler.enable(crashes)
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler()],
                        format="%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s")


class Hud:
    """A few lines of pixel text, uploaded only when they change."""

    def __init__(self, ctx):
        self.ctx = ctx
        pygame.font.init()
        self.font = pygame.font.Font(None, 16)
        self.program = ctx.program(vertex_shader=shaders.SCREEN_VS, fragment_shader=shaders.HUD_FS)
        self.vao = ctx.vertex_array(self.program, [])
        self.texture, self.key = None, None

    def draw(self, lines, size) -> None:
        if not lines:
            return
        if lines != self.key:
            self.key = lines
            images = [self.font.render(t, False, (255, 250, 235)) for t in lines]
            shades = [self.font.render(t, False, (18, 22, 40)) for t in lines]
            surface = pygame.Surface((max(i.get_width() for i in images) + 2, 13 * len(lines) + 2), pygame.SRCALPHA)
            for n, (image, shade) in enumerate(zip(images, shades)):
                for d in ((1, 1), (1, 0), (0, 1)):
                    surface.blit(shade, (d[0], 13 * n + d[1]))
                surface.blit(image, (0, 13 * n))
            if self.texture:
                self.texture.release()
            self.texture = self.ctx.texture(surface.get_size(), 4, pygame.image.tobytes(surface, "RGBA"))
            self.texture.filter = (moderngl.NEAREST, moderngl.NEAREST)
        w, h = (d * 2 for d in self.texture.size)
        self.ctx.viewport = (18, size[1] - 16 - h, w, h)
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        self.texture.use(0)
        self.vao.render(moderngl.TRIANGLES, 3)
        self.ctx.disable(moderngl.BLEND)


def open_gl(size, flags: int) -> None:
    pygame.display.init()
    for attribute, value in ((pygame.GL_CONTEXT_MAJOR_VERSION, 3), (pygame.GL_CONTEXT_MINOR_VERSION, 3),
                             (pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE)):
        pygame.display.gl_set_attribute(attribute, value)
    if ICON.exists():
        pygame.display.set_icon(pygame.image.load(ICON))
    pygame.display.set_mode(size, pygame.OPENGL | pygame.DOUBLEBUF | flags)


def company(snap) -> tuple[float, float] | None:
    """Where life is happening: a conversation, otherwise the person with the most others around."""
    people, now = {c.id: c for c in snap.citizens}, time.perf_counter()
    for s in reversed(snap.speeches):
        here = [people[i] for i in set(s.speakers) if i in people]
        if s.current(now) is not None and here:
            return sum(c.x for c in here) / len(here), sum(c.y for c in here) / len(here)
    if not people:
        return None

    def neighbours(c):
        return sum((o.x - c.x) ** 2 + (o.y - c.y) ** 2 < 64 for o in people.values()), -c.id
    best = max(people.values(), key=neighbours)
    return best.x, best.y


def make_renderer(ctx, session, pixel_size: int, shadow_size: int) -> Renderer:
    """A renderer that already looks at the people."""
    renderer = Renderer(ctx, session.world, pixel_size, shadow_size)
    anchor, goal = session.engine.citizens.anchor, renderer.camera.goal
    if anchor:
        goal[:2] = company(session.engine.snapshot) or (anchor[0] + 0.5, anchor[1] + 0.5)
        goal[4] = 27.0
        renderer.camera.settle()
    return renderer


class Viewer:
    def __init__(self, session: Session, settings: Settings, hidden=False):
        self.session, self.settings = session, settings
        self.engine = session.engine
        self.remote = hasattr(session, "lost")     # the world lives in the wallpaper's process
        self.to_wallpaper = False
        try:
            ctypes.windll.user32.SetProcessDPIAware()       # otherwise Windows blurs the pixels
        except (AttributeError, OSError):
            pass
        open_gl((settings.width, settings.height), pygame.RESIZABLE | (pygame.HIDDEN if hidden else 0))
        pygame.display.set_caption(f"PIXEL CITY - {session.world.name}")
        self.ctx = moderngl.create_context()
        log.info("OpenGL: %s", self.ctx.info["GL_RENDERER"])
        self.renderer = make_renderer(self.ctx, session, settings.pixel_size, settings.shadow_size)
        self.hud, self.bubbles = Hud(self.ctx), Bubbles(self.ctx)
        self.show_hud, self.show_perf, self.show_dash, self.show_hist, self.show_help = True, False, False, False, 12.0
        self.show_model = 0.0
        self.process = psutil.Process()
        self.process.cpu_percent()
        self.perf_line, self.perf_at, self.frames = "", time.perf_counter(), 0
        self.running, self.hidden = True, hidden

    def handle(self, e) -> None:
        cam = self.renderer.camera
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.MOUSEWHEEL:
            cam.nudge(zoom=0.88 ** e.y)
        elif e.type == pygame.MOUSEMOTION and any(e.buttons):
            if e.buttons[0]:
                k = cam.dist * 0.5 / max(1, pygame.display.get_window_size()[1])
                cam.nudge(right=-e.rel[0] * k, forward=e.rel[1] * k * 1.6)
            else:
                cam.nudge(turn=-e.rel[0] * 0.005, tilt=e.rel[1] * 0.004)
        elif e.type == pygame.KEYDOWN:
            if e.key in SPEEDS:
                self.engine.set_speed(SPEEDS[e.key])
                self.engine.set_paused(False)
            elif e.key == pygame.K_SPACE:
                self.engine.set_paused(not self.engine.paused)
            elif e.key == pygame.K_h:
                self.show_hud = not self.show_hud
            elif e.key == pygame.K_m and self.session.thinker:
                self.session.thinker.next_model()
                self.show_model = 8.0
            elif e.key == pygame.K_F3:
                self.show_perf = not self.show_perf
            elif e.key == pygame.K_F4:
                self.show_dash = not self.show_dash
            elif e.key == pygame.K_F5:
                self.show_hist = not self.show_hist
            elif e.key == pygame.K_F9:
                if self.remote:
                    self.session.ask("wallpaper")          # shows or hides it
                else:
                    self.to_wallpaper, self.running = True, False
            elif e.key == pygame.K_F11:
                pygame.display.toggle_fullscreen()
            elif e.key == pygame.K_F12:
                self.screenshot()
            elif e.key == pygame.K_ESCAPE:
                if pygame.display.is_fullscreen():
                    pygame.display.toggle_fullscreen()
                else:
                    self.running = False

    def steer(self, dt: float) -> None:
        keys, cam = pygame.key.get_pressed(), self.renderer.camera

        def axis(plus, minus):
            return any(keys[k] for k in plus) - any(keys[k] for k in minus)
        right = axis((pygame.K_d, pygame.K_RIGHT), (pygame.K_a, pygame.K_LEFT))
        ahead = axis((pygame.K_w, pygame.K_UP), (pygame.K_s, pygame.K_DOWN))
        turn = axis((pygame.K_e,), (pygame.K_q,))
        if right or ahead or turn:
            step = cam.dist * 0.6 * dt
            cam.nudge(right * step, ahead * step, turn * 1.4 * dt)

    def screenshot(self) -> None:
        folder = ROOT / "screenshots"
        folder.mkdir(exist_ok=True)
        size = self.renderer.low
        image = pygame.image.frombytes(self.renderer.final_fbo.read(components=3, alignment=1), size, "RGB", True)
        path = folder / time.strftime("pixel-city-%Y%m%d-%H%M%S.png")
        pygame.image.save(pygame.transform.scale_by(image, self.settings.pixel_size), path)
        log.info("saved %s", path.name)

    def lines(self, snap) -> tuple[str, ...]:
        if not self.show_hud:
            return ()
        w, t = snap.weather, snap.now()
        pace = "paused" if snap.paused else "real time" if snap.speed == 1 else f"{snap.speed:g}x"
        built = f"    {len(snap.buildings)} built" if snap.buildings else ""
        town = f"    {snap.settlements[0].name}" if snap.settlements else ""
        out = [self.session.world.name, clock.label(t),
               f"{clock.part_of_day(t)}, {w.description.lower()}, {w.temperature:.0f} C    "
               f"{len(snap.citizens)} people{built}{town}    {pace}"]
        # The state of the model is shown when it matters: on trouble, on request, after a change.
        thinker = self.session.thinker
        if thinker and (self.show_perf or self.show_model > 0 or self.show_help > 0 or not thinker.model):
            out += [f"minds: {thinker.line()}"]
        if self.show_perf:
            out += [self.perf_line]
            if thinker:
                s = thinker.stats
                out += [f"asked {s['asked']}   accepted {s['accepted']}   refused {s['rejected']}   "
                        f"{s['seconds'] / max(1, s['asked']):.1f} s each"]
        if self.show_dash:
            out += ["", *format_dashboard(self.session.world.name, snap)]
        if self.show_hist:
            out += ["", *format_history(self.session.world.name, snap)]
        if self.show_help > 0:
            out += ["", *HELP]
        return tuple(out)

    def measure(self) -> None:
        self.frames += 1
        now = time.perf_counter()
        if now - self.perf_at >= 1:
            s = self.renderer.stats
            cpu = self.process.cpu_percent() / (psutil.cpu_count() or 1)
            self.perf_line = (f"{self.frames / (now - self.perf_at):.0f} fps   cpu {cpu:.1f}%   "
                              f"{self.process.memory_info().rss / 2**20:.0f} MB   {s.get('triangles', 0) // 1000}k triangles")
            self.frames, self.perf_at = 0, now

    def run(self, seconds: float | None = None) -> None:
        ticker, began = pygame.time.Clock(), time.perf_counter()
        while self.running and not getattr(self.session, "lost", False) and (
                seconds is None or time.perf_counter() - began < seconds):
            # A minimised window costs nothing; the simulation carries on in its own thread.
            awake = self.hidden or pygame.display.get_active()
            dt = min(0.1, ticker.tick(self.settings.fps if awake else 4) / 1000)
            for e in pygame.event.get():
                self.handle(e)
            if self.remote:
                self.session.seen = awake
            if not awake:
                continue
            self.steer(dt)
            self.show_help -= dt
            self.show_model -= dt
            snap = self.engine.snapshot
            size = pygame.display.get_window_size()
            if min(size) < 1:
                continue
            self.renderer.advance(dt, snap.weather, self.settings.cinematic, company(snap))
            self.renderer.render(self.ctx.screen, size, snap)
            if self.show_hud:
                self.bubbles.draw(self.renderer, snap, size)
            self.hud.draw(self.lines(snap), size)
            pygame.display.flip()
            self.measure()
        log.info("viewer closed: %s", self.perf_line)
