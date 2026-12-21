"""Speech bubbles: the line being spoken, floating over the speaker's head."""
from __future__ import annotations

import time

import moderngl
import pygame

from . import shaders
from .terrain import surface_height

SCALE = 2
WRAP = 190           # widest line, in unscaled pixels
HEAD = 1.45          # tiles above the ground
PAPER, INK, NAME, EDGE = (255, 249, 232), (44, 38, 52), (176, 84, 52), (44, 38, 52)


class Bubbles:
    def __init__(self, ctx):
        self.ctx = ctx
        pygame.font.init()
        self.font = pygame.font.Font(None, 16)
        self.program = ctx.program(vertex_shader=shaders.SCREEN_VS, fragment_shader=shaders.HUD_FS)
        self.vao = ctx.vertex_array(self.program, [])
        self.cache: dict[tuple[str, str], moderngl.Texture] = {}

    def wrap(self, text: str) -> list[str]:
        rows, row = [], ""
        for word in text.split():
            trial = f"{row} {word}".strip()
            if row and self.font.size(trial)[0] > WRAP:
                rows.append(row)
                row = word
            else:
                row = trial
        return rows + [row]

    def picture(self, name: str, text: str) -> pygame.Surface:
        rows = [self.font.render(name, False, NAME)] + [self.font.render(r, False, INK) for r in self.wrap(text)]
        w, h = max(r.get_width() for r in rows) + 12, 12 * len(rows) + 8
        s = pygame.Surface((w, h + 5), pygame.SRCALPHA)
        for colour, d in ((EDGE, 0), (PAPER, 1)):           # stepped corners keep it pixel art
            pygame.draw.rect(s, colour, (2 + d, d, w - 4 - 2 * d, h - 2 * d))
            pygame.draw.rect(s, colour, (d, 2 + d, w - 2 * d, h - 4 - 2 * d))
        for i in range(5):                                  # the tail
            pygame.draw.line(s, EDGE, (w // 2 - 4 + i, h - 1 + i), (w // 2 + 4 - i, h - 1 + i))
            if i < 4:
                pygame.draw.line(s, PAPER, (w // 2 - 3 + i, h - 1 + i), (w // 2 + 3 - i, h - 1 + i))
        for i, r in enumerate(rows):
            s.blit(r, (6, 4 + 12 * i))
        return s

    def texture(self, name, text) -> moderngl.Texture:
        key = (name, text)
        if key not in self.cache:
            while len(self.cache) >= 8:
                self.cache.pop(next(iter(self.cache))).release()
            s = self.picture(name, text)
            tex = self.cache[key] = self.ctx.texture(s.get_size(), 4, pygame.image.tobytes(s, "RGBA"))
            tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        return self.cache[key]

    def draw(self, renderer, snap, size) -> int:
        """Draws the current line of each live conversation. Far away, the land stays quiet."""
        if renderer.camera.dist > 75 or not snap.speeches:
            return 0
        people, now, taken = {c.id: c for c in snap.citizens}, time.perf_counter(), []
        for speech in reversed(snap.speeches):           # the newest talk gets the best place
            i = speech.current(now)
            c = people.get(speech.speakers[i]) if i is not None else None
            if c is None:
                continue
            x, z, *_ = c.at(snap.now())
            p = renderer.project(x, surface_height(renderer.world, x, z) + HEAD, z, size)
            if p is None or not (-40 < p[0] < size[0] + 40 and -20 < p[1] < size[1] + 40):
                continue
            tex = self.texture(speech.names[i], speech.lines[i])
            w, h = tex.width * SCALE, tex.height * SCALE
            left = min(max(6, int(p[0] - w / 2)), max(6, size[0] - w - 6))
            top = min(max(6, int(p[1] - h)), max(6, size[1] - h - 6))
            for (l, t, r, b) in taken:
                if left < r and left + w > l and top < b and top + h > t:
                    top = t - h - 4 if t - h - 4 >= 6 else b + 4
            if any(left < r and left + w > l and top < b and top + h > t for (l, t, r, b) in taken):
                continue
            taken.append((left, top, left + w, top + h))
            self.ctx.viewport = (left, size[1] - top - h, w, h)
            self.ctx.enable(moderngl.BLEND)
            self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
            tex.use(0)
            self.vao.render(moderngl.TRIANGLES, 3)
            self.ctx.disable(moderngl.BLEND)
        return len(taken)
