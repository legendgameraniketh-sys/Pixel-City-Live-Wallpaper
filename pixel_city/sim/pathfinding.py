"""Bounded A* pathfinding over the tile grid. Pure Python, no rendering imports."""
from __future__ import annotations

import heapq
import math

import numpy as np

from ..world.world import World

DIRS = (
    (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
    (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414),
)
EAGER = 1.3             # how strongly a search leans towards its goal: a little less exact, far less searching
MAX_STEP_CLIMB = 2      # tiles steeper than this are impassable


class NavMap:
    """Terrain as flat lists (much faster than numpy for single tiles), plus connected regions."""

    def __init__(self, world: World):
        n = self.size = world.size
        self.dry = (~world.is_water).ravel().tolist()
        self.ground = world.ground.ravel().tolist()
        region, label = [0] * (n * n), 0            # 0 = water
        for start in range(n * n):
            if region[start] or not self.dry[start]:
                continue
            label += 1
            region[start] = label
            todo = [start]
            while todo:
                i = todo.pop()
                x, h = i % n, self.ground[i]
                for j in (i - 1 if x else -1, i + 1 if x < n - 1 else -1, i - n, i + n):
                    if 0 <= j < n * n and not region[j] and self.dry[j] and abs(self.ground[j] - h) <= MAX_STEP_CLIMB:
                        region[j] = label
                        todo.append(j)
        self.region = region
        self.hopeless: set[tuple] = set()          # exact questions already answered with "no way"
        self.steps: list[tuple | None] = [None] * (n * n)
        self.region_map = np.array(region, np.int32).reshape(n, n)

    def steps_from(self, i: int) -> tuple[tuple[int, float], ...]:
        """Where one can walk to from a tile, with the effort. Worked out once per tile, when first needed."""
        n, dry, ground = self.size, self.dry, self.ground
        x, y, out = i % n, i // n, []
        for dx, dy, dist in DIRS:
            if not (0 <= x + dx < n and 0 <= y + dy < n):
                continue
            j = i + dy * n + dx
            climb = abs(ground[j] - ground[i])
            # Diagonals must not cut a corner through water.
            if dry[j] and climb <= MAX_STEP_CLIMB and not (dx and dy and not (dry[i + dx] and dry[i + dy * n])):
                out.append((j, dist + climb * 0.65))
        self.steps[i] = tuple(out)
        return self.steps[i]

    def connected(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        return self.region[a[1] * self.size + a[0]] == self.region[b[1] * self.size + b[0]] != 0


def nav(world: World) -> NavMap:
    """Cached until the shape of the land changes."""
    if world.nav is None:
        world.nav = NavMap(world)
    return world.nav


def can_step(world: World, ax: int, ay: int, bx: int, by: int) -> bool:
    if not world.walkable(bx, by):
        return False
    return abs(int(world.ground[by, bx]) - int(world.ground[ay, ax])) <= MAX_STEP_CLIMB


def find_path(world: World, start: tuple[int, int], goal: tuple[int, int],
              max_nodes: int = 350) -> list[tuple[int, int]]:
    """Tiles from after start to goal, or [] if unreachable or farther than the search limit."""
    if start == goal or not world.walkable(*goal) or not world.walkable(*start):
        return []
    m = nav(world)
    if not m.connected(start, goal):
        return []
    last = goal[1] * m.size + goal[0]
    question = (start, goal, max_nodes)
    if question in m.hopeless:          # somebody at home may ask for the same unreachable friend all day
        return []
    way = _search(m, start, lambda i: i == last, goal, max_nodes)
    if not way:
        if len(m.hopeless) > 20000:
            m.hopeless.clear()
        m.hopeless.add(question)
    return way


def find_nearest(world: World, start: tuple[int, int], wanted: np.ndarray,
                 max_nodes: int = 3000) -> list[tuple[int, int]] | None:
    """Way to the closest tile where `wanted` is true, measured by walking. None if there is none."""
    if not world.walkable(*start):
        return None
    if wanted[start[1], start[0]]:
        return []
    m = nav(world)
    if not (wanted & (m.region_map == m.region_map[start[1], start[0]])).any():
        return None                     # nothing on this side of the water: no need to walk it all
    flags = wanted.tobytes()
    return _search(m, start, lambda i: flags[i], None, max_nodes) or None


def _search(m: NavMap, start, is_goal, towards, max_nodes) -> list[tuple[int, int]]:
    """A* when `towards` is known, otherwise it spreads evenly (Dijkstra)."""
    n, steps = m.size, m.steps
    first = start[1] * n + start[0]
    heap = [(0.0, first)]
    came: dict[int, int] = {}
    best = {first: 0.0}
    closed: set[int] = set()
    push, pop, hypot = heapq.heappush, heapq.heappop, math.hypot
    gx, gy = towards or (0, 0)
    while heap and len(closed) < max_nodes:
        _, i = pop(heap)
        if i in closed:
            continue
        if is_goal(i):
            path = []
            while i != first:
                path.append((i % n, i // n))
                i = came[i]
            path.reverse()
            return path
        closed.add(i)
        g = best[i]
        for j, dist in steps[i] or m.steps_from(i):
            if j in closed:
                continue
            cost = g + dist
            if j not in best or cost < best[j]:
                came[j], best[j] = i, cost
                push(heap, (cost + hypot(gx - j % n, gy - j // n) * EAGER if towards else cost, j))
    return []
