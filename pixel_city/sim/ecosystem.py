"""Living environment: wildlife, seasonal regrowth, natural disasters, and consequences.

Pure simulation code: never imports rendering libraries and never calls an LLM.
Rules:
  - Nothing is scripted by date: disasters arise from real weather/conditions.
  - Resources stay finite and bounded by natural carrying capacity.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

import numpy as np

from ..mind.memory import Memory
from ..world.defs import TREES, Biome, Veg
from ..world.world import World
from . import clock

STEP = 600.0                       # simulated seconds per ecosystem step (10 min)
SPECIES = ("deer", "sheep", "fox")
ANIMAL_BIOMES = {
    "deer": (Biome.MEADOW, Biome.GRASSLAND, Biome.FOREST),
    "sheep": (Biome.MEADOW, Biome.GRASSLAND, Biome.HEATH),
    "fox": (Biome.FOREST, Biome.CONIFER, Biome.MEADOW),
}
INITIAL_ANIMALS = 16
MAX_DISASTERS = 2

# Plain first-person memory impressions citizens form when they witness a disaster.
DISASTER_MEMORIES = {
    "wildfire": "I smelled smoke and saw orange fire lick through the dry trees.",
    "drought": "The ground cracked dry for days and the plants drooped without rain.",
    "cold_snap": "A biting freeze settled over the land and made everyone huddle close.",
    "storm_damage": "A fierce gust rattled our timber walls and tore loose part of the roof.",
}


@dataclass(frozen=True)
class AnimalView:
    """Immutable snapshot of a wild animal for rendering."""
    id: int
    species: str
    x: float
    y: float
    facing: float
    moving: bool
    walk_phase: float


@dataclass(frozen=True)
class DisasterView:
    """Immutable snapshot of an active natural disaster for rendering and dashboard."""
    kind: str
    x: int
    y: int
    radius: float
    intensity: float


@dataclass
class Animal:
    id: int
    species: str
    x: float
    y: float
    facing: float = 0.0
    moving: bool = False
    walk_phase: float = 0.0
    rest_until: float = 0.0

    def view(self) -> AnimalView:
        return AnimalView(
            id=self.id,
            species=self.species,
            x=self.x,
            y=self.y,
            facing=self.facing,
            moving=self.moving,
            walk_phase=self.walk_phase,
        )

    def dump(self) -> dict:
        return {
            "id": self.id,
            "species": self.species,
            "x": self.x,
            "y": self.y,
            "facing": self.facing,
            "moving": self.moving,
            "walk_phase": self.walk_phase,
            "rest_until": self.rest_until,
        }

    @classmethod
    def load(cls, d: dict) -> "Animal":
        return cls(
            id=int(d["id"]),
            species=str(d["species"]),
            x=float(d["x"]),
            y=float(d["y"]),
            facing=float(d.get("facing", 0.0)),
            moving=bool(d.get("moving", False)),
            walk_phase=float(d.get("walk_phase", 0.0)),
            rest_until=float(d.get("rest_until", 0.0)),
        )


@dataclass
class Disaster:
    kind: str
    x: int
    y: int
    radius: float
    started_t: float
    ends_t: float
    intensity: float = 1.0

    def view(self) -> DisasterView:
        return DisasterView(self.kind, self.x, self.y, self.radius, self.intensity)

    def dump(self) -> dict:
        return {
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "radius": self.radius,
            "started_t": self.started_t,
            "ends_t": self.ends_t,
            "intensity": self.intensity,
        }

    @classmethod
    def load(cls, d: dict) -> "Disaster":
        return cls(
            kind=str(d["kind"]),
            x=int(d["x"]),
            y=int(d["y"]),
            radius=float(d.get("radius", 6.0)),
            started_t=float(d.get("started_t", 0.0)),
            ends_t=float(d.get("ends_t", 0.0)),
            intensity=float(d.get("intensity", 1.0)),
        )


class EcosystemSystem:
    """Manages wildlife, bounded seasonal regrowth, natural disasters, and citizen reactions."""

    name = "ecosystem"
    period = STEP

    def __init__(self, world: World, seed: int, initial_animals: int = INITIAL_ANIMALS):
        self.world = world
        self.rng = random.Random(seed ^ 0xEC0575)
        self.animals: list[Animal] = []
        self.disasters: list[Disaster] = []
        self._next_id = 1
        self._spawned = False
        self._initial_animals = initial_animals
        self._regrow_tick = 0

    def ensure_spawned(self) -> None:
        if self._spawned:
            return
        self._spawned = True
        land = ~self.world.is_water
        for i in range(self._initial_animals):
            sp = SPECIES[i % len(SPECIES)]
            mask = land & np.isin(self.world.biome, ANIMAL_BIOMES[sp])
            ys, xs = np.nonzero(mask)
            if not len(xs):
                ys, xs = np.nonzero(land)
            if not len(xs):
                return
            k = self.rng.randrange(len(xs))
            x, y = int(xs[k]), int(ys[k])
            self.animals.append(Animal(
                id=self._next_id,
                species=sp,
                x=x + 0.5,
                y=y + 0.5,
                facing=self.rng.uniform(0.0, math.tau),
            ))
            self._next_id += 1

    # ---- step ----------------------------------------------------------------
    def step(self, engine, t: float) -> None:
        if not self._spawned:
            self.ensure_spawned()
        dt = self.period
        weather = engine.weather.state
        season = clock.season(t)

        # 1. Retire finished disasters
        self.disasters = [d for d in self.disasters if t < d.ends_t]

        # 2. Gentle bounded seasonal regrowth (once every 6 steps = 1 sim hour)
        self._regrow_tick += 1
        if self._regrow_tick >= 6:
            self._regrow_tick = 0
            drought = any(d.kind == "drought" for d in self.disasters)
            self._regrow(season, weather.precipitation, drought)

        # 3. Wildlife autonomous wandering over walkable land
        self._step_animals(t, dt)

        # 4. Rare unscripted disasters driven by real weather/season
        if len(self.disasters) < MAX_DISASTERS:
            self._maybe_disaster(engine, t, season, weather)

    def _regrow(self, season: str, rain: float, drought: bool) -> None:
        if season == "Winter" or drought:
            return
        rate = 0.004 if season in ("Spring", "Summer") else 0.002
        if rain > 0.15:
            rate *= 1.4
        food = self.world.resources["food"]
        fert = self.world.fertility
        mask = (food > 0.05) & (food < 1.2) & (fert > 0.25)
        if np.any(mask):
            food[mask] = np.minimum(1.2, food[mask] + rate * fert[mask]).astype(np.float32)
            self.world.dirty.add("res_food")
        wood = self.world.resources["wood"]
        tree_mask = (wood > 0.05) & np.isin(self.world.veg, TREES) & (wood < 4.0)
        if np.any(tree_mask):
            wood[tree_mask] = np.minimum(4.0, wood[tree_mask] + rate * 0.4).astype(np.float32)
            self.world.dirty.add("res_wood")

    def _step_animals(self, t: float, dt: float) -> None:
        for a in self.animals:
            if t < a.rest_until:
                a.moving = False
                continue
            if self.rng.random() < 0.32:
                a.moving = False
                a.rest_until = t + self.rng.uniform(600, 1800)
                continue
            # Try a few small steps onto walkable land
            moved = False
            for _ in range(4):
                ang = a.facing + self.rng.uniform(-1.1, 1.1)
                dist = 0.9 if a.species == "sheep" else 1.4
                nx = a.x + math.cos(ang) * dist
                ny = a.y + math.sin(ang) * dist
                tx, ty = int(nx), int(ny)
                if self.world.walkable(tx, ty):
                    dh = abs(int(self.world.ground[ty, tx]) - int(self.world.ground[int(a.y), int(a.x)]))
                    if dh <= 1:
                        a.x, a.y = nx, ny
                        a.facing = math.atan2(math.cos(ang), math.sin(ang))
                        a.walk_phase = (a.walk_phase + dist * 4.0) % math.tau
                        a.moving = True
                        moved = True
                        break
            if not moved:
                a.facing = (a.facing + math.pi * 0.7) % math.tau
                a.moving = False

    def trigger_disaster(self, engine, kind: str, x: int, y: int, duration: float = 10800.0) -> Disaster:
        """Apply a natural disaster, its world consequences, and citizen memories."""
        t = engine.t
        radius = 5.0 if kind == "wildfire" else 18.0
        d = Disaster(kind=kind, x=x, y=y, radius=radius, started_t=t, ends_t=t + duration, intensity=1.0)
        self.disasters.append(d)

        # Real world consequences
        if kind == "wildfire":
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    tx, ty = x + dx, y + dy
                    if self.world.inside(tx, ty) and not self.world.is_water[ty, tx]:
                        if self.world.resources["wood"][ty, tx] > 0:
                            self.world.take("wood", tx, ty, 1.5)
                        if int(self.world.veg[ty, tx]) in (Veg.GRASS, Veg.BUSH, Veg.FLOWERS):
                            self.world.set_veg(tx, ty, Veg.NONE, 0.0)
        elif kind == "storm_damage" and hasattr(engine, "settlements"):
            exposed = [b for b in engine.settlements.buildings if b.done and b.kind in ("shelter", "hut")]
            if exposed:
                victim = self.rng.choice(exposed)
                victim.progress = max(0.55, victim.progress - 0.25)
                victim.finished_t = None
        elif kind == "drought" and hasattr(engine, "settlements"):
            for b in engine.settlements.buildings:
                if b.kind == "farm" and b.done:
                    b.crop = max(0.0, b.crop - 0.20)
        elif kind == "cold_snap":
            for c in engine.citizens.citizens:
                if c.alive:
                    c.energy = max(0.15, c.energy - 0.12)

        # Record event in world history
        titles = {
            "wildfire": "A wildfire broke out",
            "drought": "A dry drought settled in",
            "cold_snap": "A bitter cold snap arrived",
            "storm_damage": "A fierce storm damaged a building",
        }
        engine.record("disaster", titles.get(kind, kind), DISASTER_MEMORIES.get(kind, ""), 2)

        # Citizens interpret and remember the disaster (first-person memories, no LLM needed)
        mem_text = DISASTER_MEMORIES.get(kind, "")
        if mem_text and hasattr(engine, "minds"):
            for c in engine.citizens.citizens:
                if not c.alive:
                    continue
                if kind in ("drought", "cold_snap") or math.hypot(c.x - x, c.y - y) <= 28.0:
                    m = engine.minds.mind(c.id)
                    m.memory.add(Memory(t, mem_text, "disaster", 4, []))
                    m.mood = "worried"
        return d

    def _maybe_disaster(self, engine, t: float, season: str, weather) -> None:
        roll = self.rng.random()
        anchor = engine.citizens.anchor or (self.world.size // 2, self.world.size // 2)
        if season == "Summer" and weather.temperature > 24.0 and weather.precipitation < 0.05 and roll < 0.004:
            self.trigger_disaster(engine, "drought", anchor[0], anchor[1], duration=clock.DAY * 2.0)
        elif season == "Summer" and weather.temperature > 25.0 and weather.wetness < 0.1 and roll < 0.0012:
            fx = max(2, min(self.world.size - 3, anchor[0] + self.rng.randint(-12, 12)))
            fy = max(2, min(self.world.size - 3, anchor[1] + self.rng.randint(-12, 12)))
            if self.world.walkable(fx, fy):
                self.trigger_disaster(engine, "wildfire", fx, fy, duration=7200.0)
        elif season == "Winter" and weather.temperature < -8.0 and roll < 0.004:
            self.trigger_disaster(engine, "cold_snap", anchor[0], anchor[1], duration=clock.DAY * 1.0)
        elif weather.front == "storm" and weather.wind > 0.78 and roll < 0.006:
            self.trigger_disaster(engine, "storm_damage", anchor[0], anchor[1], duration=3600.0)

    # ---- views & persistence -------------------------------------------------
    def animal_views(self) -> tuple[AnimalView, ...]:
        return tuple(a.view() for a in self.animals)

    def disaster_views(self) -> tuple[DisasterView, ...]:
        return tuple(d.view() for d in self.disasters)

    def dump(self) -> dict:
        ver, internal, gauss = self.rng.getstate()
        return {
            "spawned": self._spawned,
            "next_id": self._next_id,
            "regrow_tick": self._regrow_tick,
            "rng": [ver, list(internal), gauss],
            "animals": [a.dump() for a in self.animals],
            "disasters": [d.dump() for d in self.disasters],
        }

    def load(self, data: dict) -> None:
        self._spawned = bool(data.get("spawned", False))
        self._next_id = int(data.get("next_id", 1))
        self._regrow_tick = int(data.get("regrow_tick", 0))
        if "rng" in data:
            ver, internal, gauss = data["rng"]
            self.rng.setstate((ver, tuple(internal), gauss))
        self.animals = [Animal.load(item) for item in data.get("animals", ())]
        self.disasters = [Disaster.load(item) for item in data.get("disasters", ())]
