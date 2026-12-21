"""Perspective orbit camera with easing, and a slow cinematic drift for wallpaper use."""
from __future__ import annotations

import math

import numpy as np

from ..world.defs import Biome
from .terrain import LEVEL, surface_height


def look_at(eye, target, up=(0, 1, 0)):
    f = np.subtract(target, eye).astype(float)
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= np.linalg.norm(s)
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = s, np.cross(s, f), -f
    m[:3, 3] = -m[:3, :3] @ np.asarray(eye, float)
    return m


def perspective(fov, aspect, near, far):
    f = 1 / math.tan(fov / 2)
    m = np.zeros((4, 4))
    m[0, 0], m[1, 1] = f / aspect, f
    m[2, 2], m[2, 3], m[3, 2] = (far + near) / (near - far), 2 * far * near / (near - far), -1
    return m


def ortho(r, near, far):
    m = np.eye(4)
    m[0, 0] = m[1, 1] = 1 / r
    m[2, 2], m[2, 3] = -2 / (far - near), -(far + near) / (far - near)
    return m


class Camera:
    FOV = math.radians(28)
    NEAREST, FARTHEST = 12.0, 190.0

    def __init__(self, world):
        self.world = world
        self.x, self.z = scenic_spot(world)
        self.y = surface_height(world, self.x, self.z)
        self.yaw, self.pitch, self.dist = math.radians(38), math.radians(36), 44.0
        self.goal = [self.x, self.z, self.yaw, self.pitch, self.dist]
        self.idle, self.phase = 1e9, 0.0
        self.patience = 20.0         # seconds without steering before the camera moves by itself
        self.lift = self._needed_lift()

    def nudge(self, right=0.0, forward=0.0, turn=0.0, tilt=0.0, zoom=1.0):
        g = self.goal
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        g[0] = min(self.world.size, max(0, g[0] + right * c - forward * s))
        g[1] = min(self.world.size, max(0, g[1] - right * s - forward * c))
        g[2] += turn
        g[3] = min(math.radians(80), max(math.radians(16), g[3] + tilt))
        g[4] = min(self.FARTHEST, max(self.NEAREST, g[4] * zoom))
        self.idle = 0.0

    def _needed_lift(self) -> float:
        """Extra tilt so that no mountain stands between the viewer and what they are looking at."""
        steps = np.linspace(0.12, 1.0, 24) * self.dist
        for lift in np.arange(0, 1.0, 0.06):
            pitch = min(math.radians(82), self.pitch + lift)
            run = steps * math.cos(pitch)
            x = (self.x + math.sin(self.yaw) * run).astype(int)
            z = (self.z + math.cos(self.yaw) * run).astype(int)
            ok = (x >= 0) & (z >= 0) & (x < self.world.size) & (z < self.world.size)
            land = np.where(ok, self.world.ground[np.where(ok, z, 0), np.where(ok, x, 0)], 0) * LEVEL
            if (self.y + steps * math.sin(pitch) > land + 1.0 + steps * 0.16).all():
                return float(lift)
        return 1.0

    def settle(self):
        """Jump to the goal at once."""
        self.x, self.z, self.yaw, self.pitch, self.dist = self.goal
        self.y = surface_height(self.world, self.x, self.z)
        self.lift = self._needed_lift()

    def update(self, dt: float, cinematic: bool, focus=None):
        self.idle += dt
        if cinematic and self.idle > self.patience and focus is not None:
            # Glide towards the people, then circle them slowly.
            self.goal[2] += dt * 0.012
            dx, dz = focus[0] - self.goal[0], focus[1] - self.goal[1]
            away = math.hypot(dx, dz)
            if away > 0.5:
                step = min(away, dt * min(6.0, 0.4 + away * 0.25))
                self.goal[0] += dx / away * step
                self.goal[1] += dz / away * step
        elif cinematic and self.idle > self.patience:
            # Wander in a wide lazy loop, turning back towards the middle at the open sea.
            self.phase += dt
            self.goal[2] += dt * 0.006
            a, step, n = self.phase * 0.021, 0.35 * dt, self.world.size
            nx, nz = self.goal[0] + math.cos(a) * step, self.goal[1] + math.sin(a * 1.3) * step
            if not (0 <= nx < n and 0 <= nz < n) or self.world.biome[int(nz), int(nx)] == Biome.OCEAN:
                d = math.hypot(n / 2 - nx, n / 2 - nz) or 1
                nx, nz = self.goal[0] + (n / 2 - nx) / d * step, self.goal[1] + (n / 2 - nz) / d * step
            self.goal[0], self.goal[1] = nx, nz
        k = 1 - math.exp(-dt * 7)
        self.x += (self.goal[0] - self.x) * k
        self.z += (self.goal[1] - self.z) * k
        self.yaw += (self.goal[2] - self.yaw) * k
        self.pitch += (self.goal[3] - self.pitch) * k
        self.dist += (self.goal[4] - self.dist) * k
        self.y += (surface_height(self.world, self.x, self.z) - self.y) * (1 - math.exp(-dt * 1.5))
        self.lift += (self._needed_lift() - self.lift) * (1 - math.exp(-dt * 2))

    @property
    def target(self):
        return np.array([self.x, self.y, self.z])

    @property
    def eye(self):
        pitch = min(math.radians(82), self.pitch + self.lift)
        cp = math.cos(pitch)
        return self.target + self.dist * np.array([math.sin(self.yaw) * cp, math.sin(pitch), math.cos(self.yaw) * cp])

    @property
    def planes(self):
        return max(0.5, self.dist * 0.08), self.dist * 4 + 320

    def matrix(self, aspect):
        return perspective(self.FOV, aspect, *self.planes) @ look_at(self.eye, self.target)


def scenic_spot(world) -> tuple[float, float]:
    """The most varied place: water, woods and height differences together."""
    n, r, best = world.size, 11, (-1.0, world.size / 2, world.size / 2)
    for y in range(r, n - r, 5):
        for x in range(r, n - r, 5):
            s = np.s_[y - r:y + r, x - r:x + r]
            b = np.bincount(world.biome[s].ravel(), minlength=len(Biome)) / (4 * r * r)
            if b[Biome.OCEAN] > 0.3:
                continue
            score = (min(b[Biome.RIVER] + b[Biome.LAKE], .25) * 5 + min(b[Biome.FOREST] + b[Biome.CONIFER], .4) * 2
                     + min(b[Biome.MEADOW], .2) * 3 + min(float(world.ground[s].std()), 3) * .3 - float((b**2).sum()))
            if score > best[0]:
                best = (score, x, y)
    return float(best[1]), float(best[2])
