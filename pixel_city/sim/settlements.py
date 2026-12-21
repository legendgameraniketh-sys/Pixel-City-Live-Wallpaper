"""Settlements: resource gathering, construction rules, farming, community detection, and roads.

Pure simulation code: never imports rendering libraries and never calls an LLM.
Nothing about civilization is scripted: buildings, farms, roads, and communities emerge only
from inhabitants gathering finite local resources with World.take() and building where they live.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from ..mind.names import make_family_name
from ..world.defs import Veg
from ..world.world import World
from . import clock

STEP = 300.0                      # simulated seconds per settlement step (5 min)
ROAD_THRESHOLD = 4.0              # foot traffic visits before a tile becomes a worn road
ROAD_FADE = 0.96                  # share of the wear left after a day without feet; grass takes the rest
ROAD_LOST = 2.0                   # below this a road has grown over
TRAFFIC_LIMIT = 12.0
CLUSTER_RADIUS = 14.0             # max distance between buildings in the same community
MIN_FARM_FERTILITY = 0.40
MAX_BUILD_SLOPE = 1               # prefer flat tiles for foundations

BUILDING_KINDS = ("campfire", "shelter", "hut", "storage", "farm", "well")

# Finite material costs drawn via World.take() before/during construction.
BUILDING_COSTS: dict[str, dict[str, float]] = {
    "campfire": {"wood": 2.0},
    "shelter": {"wood": 5.0},
    "hut": {"wood": 8.0, "stone": 4.0, "clay": 2.0},
    "storage": {"wood": 7.0, "stone": 3.0},
    "farm": {"wood": 3.0},
    "well": {"stone": 6.0, "wood": 2.0},
}

# Primary material id used for rendering variants.
BUILDING_MATERIAL: dict[str, str] = {
    "campfire": "wood",
    "shelter": "wood",
    "hut": "clay",
    "storage": "wood",
    "farm": "wood",
    "well": "stone",
}

# How many simulated seconds of work a single builder needs to finish a building.
BUILD_HOURS: dict[str, float] = {
    "campfire": 2.0,
    "shelter": 5.0,
    "hut": 12.0,
    "storage": 8.0,
    "farm": 6.0,
    "well": 9.0,
}


def build_stage(progress: float) -> str:
    if progress >= 1.0:
        return "done"
    if progress >= 0.4:
        return "frame"
    return "site"


@dataclass(frozen=True)
class BuildingView:
    """Immutable snapshot of a building for rendering and HUD."""
    id: int
    kind: str
    x: int
    y: int
    material: str
    stage: str
    progress: float
    lit: bool


@dataclass(frozen=True)
class SettlementView:
    """Immutable snapshot of an emergent community."""
    id: int
    name: str
    x: float
    y: float
    buildings: int
    population: int


@dataclass
class Building:
    id: int
    kind: str
    x: int
    y: int
    material: str
    progress: float = 0.0
    paid: dict[str, float] = field(default_factory=dict)
    built_by: list[int] = field(default_factory=list)
    owner_id: int | None = None
    stock: dict[str, float] = field(default_factory=dict)
    crop: float = 0.0
    created_t: float = 0.0
    finished_t: float | None = None

    @property
    def done(self) -> bool:
        return self.progress >= 1.0

    @property
    def stage(self) -> str:
        return build_stage(self.progress)

    def missing_materials(self) -> dict[str, float]:
        cost = BUILDING_COSTS[self.kind]
        out = {}
        for res, need in cost.items():
            left = need - self.paid.get(res, 0.0)
            if left > 1e-6:
                out[res] = left
        return out

    def view(self, lit: bool) -> BuildingView:
        return BuildingView(
            id=self.id,
            kind=self.kind,
            x=self.x,
            y=self.y,
            material=self.material,
            stage=self.stage,
            progress=min(1.0, max(0.0, self.progress)),
            lit=lit,
        )

    def dump(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "material": self.material,
            "progress": self.progress,
            "paid": dict(self.paid),
            "built_by": list(self.built_by),
            "owner_id": self.owner_id,
            "stock": dict(self.stock),
            "crop": self.crop,
            "created_t": self.created_t,
            "finished_t": self.finished_t,
        }

    @classmethod
    def load(cls, data: dict) -> "Building":
        return cls(
            id=int(data["id"]),
            kind=str(data["kind"]),
            x=int(data["x"]),
            y=int(data["y"]),
            material=str(data.get("material", BUILDING_MATERIAL.get(data["kind"], "wood"))),
            progress=float(data.get("progress", 0.0)),
            paid={str(k): float(v) for k, v in data.get("paid", {}).items()},
            built_by=[int(i) for i in data.get("built_by", ())],
            owner_id=int(data["owner_id"]) if data.get("owner_id") is not None else None,
            stock={str(k): float(v) for k, v in data.get("stock", {}).items()},
            crop=float(data.get("crop", 0.0)),
            created_t=float(data.get("created_t", 0.0)),
            finished_t=float(data["finished_t"]) if data.get("finished_t") is not None else None,
        )


@dataclass
class Settlement:
    id: int
    name: str
    center_x: float
    center_y: float
    building_ids: list[int] = field(default_factory=list)
    population: int = 0

    def view(self) -> SettlementView:
        return SettlementView(
            id=self.id,
            name=self.name,
            x=self.center_x,
            y=self.center_y,
            buildings=len(self.building_ids),
            population=self.population,
        )

    def dump(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "center_x": self.center_x,
            "center_y": self.center_y,
            "building_ids": list(self.building_ids),
            "population": self.population,
        }

    @classmethod
    def load(cls, data: dict) -> "Settlement":
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            center_x=float(data["center_x"]),
            center_y=float(data["center_y"]),
            building_ids=[int(i) for i in data.get("building_ids", ())],
            population=int(data.get("population", 0)),
        )


class SettlementsSystem:
    """Drives gathering, construction, farming, emergent roads, and community detection."""

    name = "settlements"
    period = STEP

    def __init__(self, world: World, seed: int):
        self.world = world
        self.rng = random.Random(seed ^ 0x5E771E)
        self.buildings: list[Building] = []
        self.settlements: list[Settlement] = []
        self.traffic: dict[tuple[int, int], float] = {}
        self.roads: set[tuple[int, int]] = set()
        self.stockpiles: dict[int, dict[str, float]] = {}   # citizen_id -> {wood, stone, clay}
        self._next_building_id = 1
        self._next_settlement_id = 1
        self._cluster_names: dict[int, str] = {}

    # ---- queries -------------------------------------------------------------
    def building_at(self, x: int, y: int) -> Building | None:
        for b in self.buildings:
            if b.x == x and b.y == y:
                return b
        return None

    def is_occupied(self, x: int, y: int) -> bool:
        return any(abs(b.x - x) <= 1 and abs(b.y - y) <= 1 for b in self.buildings)

    def _is_flat_site(self, x: int, y: int, require_fertile: bool = False) -> bool:
        if not self.world.walkable(x, y):
            return False
        if self.is_occupied(x, y):
            return False
        if require_fertile and float(self.world.fertility[y, x]) < MIN_FARM_FERTILITY:
            return False
        h = int(self.world.ground[y, x])
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if not self.world.inside(nx, ny):
                return False
            if self.world.is_water[ny, nx]:
                return False
            if abs(int(self.world.ground[ny, nx]) - h) > MAX_BUILD_SLOPE:
                return False
        return True

    def find_site(self, cx: int, cy: int, kind: str, radius: int = 12) -> tuple[int, int] | None:
        require_fertile = kind == "farm"
        best = None
        best_dist = 1e9
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                d = math.hypot(dx, dy)
                if d < 2.0 or d > radius:
                    continue
                x, y = cx + dx, cy + dy
                if self._is_flat_site(x, y, require_fertile=require_fertile):
                    score = d + self.rng.uniform(0.0, 1.5)
                    if score < best_dist:
                        best_dist = score
                        best = (x, y)
        return best

    # ---- finite gathering ----------------------------------------------------
    def gather_near(self, citizen_id: int, cx: int, cy: int, resource: str, amount: float, radius: int = 8) -> float:
        """Take up to `amount` of a finite resource near (cx, cy) via World.take()."""
        if amount <= 0:
            return 0.0
        size = self.world.size
        x0, x1 = max(0, cx - radius), min(size, cx + radius + 1)
        y0, y1 = max(0, cy - radius), min(size, cy + radius + 1)
        layer = self.world.resources[resource]
        ys, xs = np.nonzero(layer[y0:y1, x0:x1] > 0.05)
        if not len(xs):
            return 0.0
        # Pick nearest available tile
        dists = (xs + x0 - cx) ** 2 + (ys + y0 - cy) ** 2
        idx = int(np.argmin(dists))
        tx, ty = x0 + int(xs[idx]), y0 + int(ys[idx])
        got = self.world.take(resource, tx, ty, amount)
        if got > 0:
            inv = self.stockpiles.setdefault(citizen_id, {})
            inv[resource] = inv.get(resource, 0.0) + got
            # If wood was fully cleared from a tile holding vegetation, clear small stump/log lightly
            if resource == "wood" and float(layer[ty, tx]) <= 0.01 and int(self.world.veg[ty, tx]) in (Veg.LOG,):
                self.world.set_veg(tx, ty, Veg.NONE, 0.0)
        return got

    # ---- construction --------------------------------------------------------
    def start_building(
        self,
        kind: str,
        x: int,
        y: int,
        owner_id: int | None,
        t: float,
        engine=None,
    ) -> Building | None:
        if kind not in BUILDING_KINDS:
            return None
        if not self._is_flat_site(x, y, require_fertile=(kind == "farm")):
            return None
        mat = BUILDING_MATERIAL[kind]
        b = Building(
            id=self._next_building_id,
            kind=kind,
            x=x,
            y=y,
            material=mat,
            progress=0.0,
            owner_id=owner_id,
            built_by=[owner_id] if owner_id is not None else [],
            created_t=t,
        )
        self._next_building_id += 1
        self.buildings.append(b)
        # Clear low clutter on the building tile so voxels sit cleanly
        if int(self.world.veg[y, x]) != Veg.NONE:
            self.world.set_veg(x, y, Veg.NONE, 0.0)
        if engine is not None:
            engine.record("building", f"Started a {kind}", f"Work began at ({x}, {y}).", 1)
        return b

    def contribute(self, b: Building, citizen_id: int, dt: float, t: float, engine=None) -> bool:
        """Pay missing finite materials from citizen/local stock and advance construction."""
        if b.done:
            return True
        inv = self.stockpiles.setdefault(citizen_id, {})
        missing = b.missing_materials()
        for res, need in missing.items():
            have = inv.get(res, 0.0)
            use = min(have, need)
            if use > 0:
                inv[res] = have - use
                b.paid[res] = b.paid.get(res, 0.0) + use
            still = need - use
            if still > 0:
                got = self.gather_near(citizen_id, b.x, b.y, res, min(still, 1.5), radius=10)
                if got > 0:
                    use2 = min(inv.get(res, 0.0), still)
                    inv[res] -= use2
                    b.paid[res] = b.paid.get(res, 0.0) + use2

        total_cost = sum(BUILDING_COSTS[b.kind].values())
        paid_total = sum(b.paid.values())
        # Progress cannot exceed the share of materials actually paid!
        paid_ratio = min(1.0, paid_total / max(total_cost, 1e-6))
        work_delta = dt / (BUILD_HOURS[b.kind] * 3600.0)
        if citizen_id not in b.built_by:
            b.built_by.append(citizen_id)
        was_done = b.done
        b.progress = min(paid_ratio, b.progress + work_delta)
        if not was_done and b.progress >= 0.9999 and paid_ratio >= 0.9999:
            b.progress = 1.0
            b.finished_t = t
            if engine is not None:
                engine.record("building", f"Finished a {b.kind}", f"Completed at ({b.x}, {b.y}).", 2)
        return b.done

    # ---- simulation step -----------------------------------------------------
    def step(self, engine, t: float) -> None:
        alive = [c for c in engine.citizens.citizens if c.alive]
        if not alive:
            return
        dt = self.period
        weather = engine.weather.state
        h = clock.hour(t)
        rise, fall = clock.sun_times(t)
        is_day = rise <= h <= max(fall, 18.0)

        # 1. Accumulate emergent road foot traffic from moving citizens
        for c in alive:
            tx, ty = int(c.x), int(c.y)
            if self.world.walkable(tx, ty):
                key = (tx, ty)
                val = min(TRAFFIC_LIMIT, self.traffic.get(key, 0.0) + (0.45 if c.path else 0.05))
                self.traffic[key] = val
                if val >= ROAD_THRESHOLD:
                    self.roads.add(key)
        if t // clock.DAY != (t - dt) // clock.DAY:
            self._fade_roads()

        # 2. Grow crops on finished farms (weather & season aware)
        season = clock.season(t)
        growth_mult = 1.0 if season in ("Spring", "Summer") else 0.55 if season == "Autumn" else 0.10
        if weather.precipitation > 0.1:
            growth_mult *= 1.25
        for b in self.buildings:
            if b.kind == "farm" and b.done:
                fert = float(self.world.fertility[b.y, b.x])
                b.crop = min(1.0, b.crop + (dt / (clock.DAY * 3.0)) * max(0.3, fert) * growth_mult)

        # 3. Daytime construction & farming work by reasonably fed/rested adults & elders
        if is_day and weather.precipitation < 0.7:
            workers = [c for c in alive if c.stage != "child" and c.food > 0.35 and c.energy > 0.3]
            # First harvest ripe farms & top up any nearby storage
            for b in self.buildings:
                if b.kind == "farm" and b.done and b.crop >= 0.95:
                    tenders = [c for c in workers if math.hypot(c.x - b.x, c.y - b.y) <= 10.0]
                    if tenders:
                        picker = min(tenders, key=lambda c: c.food)
                        harvest = 1.4
                        b.crop = 0.0
                        picker.carrying_food = min(3.0, picker.carrying_food + harvest * 0.5)
                        store = next((s for s in self.buildings if s.kind == "storage" and s.done
                                      and math.hypot(s.x - b.x, s.y - b.y) <= CLUSTER_RADIUS), None)
                        if store is not None:
                            store.stock["food"] = store.stock.get("food", 0.0) + harvest * 0.5
                        else:
                            picker.carrying_food = min(3.0, picker.carrying_food + harvest * 0.5)

            # Advance any unfinished buildings
            unfinished = [b for b in self.buildings if not b.done]
            for c in workers:
                if unfinished:
                    target = min(unfinished, key=lambda b: math.hypot(b.x - c.x, b.y - c.y))
                    if math.hypot(target.x - c.x, target.y - c.y) <= 14.0:
                        self.contribute(target, c.id, dt, t, engine=engine)
                        continue
                # Gentle ambient gathering when idle/resting near camp
                if c.activity in ("rest", "wander", "socialize"):
                    inv = self.stockpiles.setdefault(c.id, {})
                    if inv.get("wood", 0.0) < 4.0:
                        self.gather_near(c.id, int(c.x), int(c.y), "wood", 0.35, radius=8)
                    elif inv.get("stone", 0.0) < 2.0:
                        self.gather_near(c.id, int(c.x), int(c.y), "stone", 0.25, radius=8)
                    elif inv.get("clay", 0.0) < 1.5:
                        self.gather_near(c.id, int(c.x), int(c.y), "clay", 0.2, radius=8)

            # Consider starting a new structure naturally (max 1 per tick)
            if len(unfinished) < max(1, len(workers) // 4):
                self._maybe_start_project(workers, t, engine)

        # 4. Community detection from spatial clustering of buildings
        self._detect_settlements(alive)

    def _maybe_start_project(self, workers: list, t: float, engine) -> None:
        if not workers:
            return
        anchor = engine.citizens.anchor
        if anchor is None:
            return
        ax, ay = anchor
        pop = len(engine.citizens.citizens)
        counts: dict[str, int] = {k: 0 for k in BUILDING_KINDS}
        for b in self.buildings:
            counts[b.kind] = counts.get(b.kind, 0) + 1

        max_dwellings = max(2, pop // 2)
        desired: str | None = None
        if counts["campfire"] == 0:
            desired = "campfire"
        elif counts["shelter"] == 0:
            desired = "shelter"
        elif counts["hut"] + counts["shelter"] < max_dwellings:
            desired = "hut" if counts["shelter"] >= 1 else "shelter"
        elif counts["storage"] == 0 and counts["hut"] >= 1:
            desired = "storage"
        elif counts["farm"] < max(1, pop // 4):
            desired = "farm"
        elif counts["well"] == 0 and counts["hut"] >= 2:
            desired = "well"

        if desired is None:
            return
        site = self.find_site(ax, ay, desired, radius=14)
        if site is None:
            return
        builder = self.rng.choice(workers)
        self.start_building(desired, site[0], site[1], builder.id, t, engine=engine)

    def _detect_settlements(self, alive: list) -> None:
        if len(self.buildings) < 2:
            self.settlements = []
            return
        n = len(self.buildings)
        visited = [False] * n
        clusters: list[list[Building]] = []
        for i in range(n):
            if visited[i]:
                continue
            comp = []
            stack = [i]
            visited[i] = True
            while stack:
                u = stack.pop()
                bu = self.buildings[u]
                comp.append(bu)
                for v in range(n):
                    if not visited[v]:
                        bv = self.buildings[v]
                        if math.hypot(bu.x - bv.x, bu.y - bv.y) <= CLUSTER_RADIUS:
                            visited[v] = True
                            stack.append(v)
            if len(comp) >= 2:
                clusters.append(comp)

        new_settlements = []
        for idx, comp in enumerate(clusters, start=1):
            cx = sum(b.x + 0.5 for b in comp) / len(comp)
            cy = sum(b.y + 0.5 for b in comp) / len(comp)
            key = min(b.id for b in comp)
            if key not in self._cluster_names:
                self._cluster_names[key] = make_family_name(random.Random(key * 9973 + 17))
            pop = sum(1 for c in alive if math.hypot(c.x - cx, c.y - cy) <= CLUSTER_RADIUS)
            new_settlements.append(Settlement(
                id=idx,
                name=self._cluster_names[key],
                center_x=cx,
                center_y=cy,
                building_ids=[b.id for b in comp],
                population=pop,
            ))
        self.settlements = new_settlements

    # ---- views & persistence -------------------------------------------------
    def building_views(self, t: float) -> tuple[BuildingView, ...]:
        h = clock.hour(t)
        rise, fall = clock.sun_times(t)
        is_dark = h < rise + 0.4 or h > fall - 0.5
        return tuple(
            b.view(lit=(b.kind == "campfire" and b.done) or (is_dark and b.done and b.kind in ("hut", "shelter", "storage")))
            for b in self.buildings
        )

    def settlement_views(self) -> tuple[SettlementView, ...]:
        return tuple(s.view() for s in self.settlements)

    def _fade_roads(self) -> None:
        """Once a day: paths nobody uses any more turn back into grass."""
        self.traffic = {k: v * ROAD_FADE for k, v in self.traffic.items() if v * ROAD_FADE > 0.05}
        self.roads = {k for k in self.roads if self.traffic.get(k, 0.0) >= ROAD_LOST}

    def road_tuples(self) -> tuple[tuple[int, int], ...]:
        return tuple(sorted(self.roads))

    def dump(self) -> dict:
        ver, internal, gauss = self.rng.getstate()
        return {
            "next_building_id": self._next_building_id,
            "next_settlement_id": self._next_settlement_id,
            "rng": [ver, list(internal), gauss],
            "buildings": [b.dump() for b in self.buildings],
            "settlements": [s.dump() for s in self.settlements],
            "cluster_names": {str(k): v for k, v in self._cluster_names.items()},
            "traffic": [[x, y, v] for (x, y), v in sorted(self.traffic.items())],
            "roads": [[x, y] for x, y in sorted(self.roads)],
            "stockpiles": {str(k): dict(v) for k, v in sorted(self.stockpiles.items())},
        }

    def load(self, data: dict) -> None:
        self._next_building_id = int(data.get("next_building_id", 1))
        self._next_settlement_id = int(data.get("next_settlement_id", 1))
        if "rng" in data:
            ver, internal, gauss = data["rng"]
            self.rng.setstate((ver, tuple(internal), gauss))
        self.buildings = [Building.load(item) for item in data.get("buildings", ())]
        self.settlements = [Settlement.load(item) for item in data.get("settlements", ())]
        self._cluster_names = {int(k): str(v) for k, v in data.get("cluster_names", {}).items()}
        self.traffic = {(int(x), int(y)): float(v) for x, y, v in data.get("traffic", ())}
        self.roads = {(int(x), int(y)) for x, y in data.get("roads", ())}
        self.stockpiles = {int(k): {str(rk): float(rv) for rk, rv in d.items()}
                           for k, d in data.get("stockpiles", {}).items()}
