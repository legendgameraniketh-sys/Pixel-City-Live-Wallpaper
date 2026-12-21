"""First inhabitants: citizen data, needs, lifecycle clock, daily activities, and relationships.

Pure simulation code: never imports rendering libraries and never calls an LLM.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from ..mind.names import make_full_name
from ..mind.personality import affinity, make_traits, weigh_activity
from ..world.defs import Biome
from ..world.world import World
from . import clock
from .pathfinding import find_nearest, find_path

STEP = 120.0                     # simulated seconds per citizen step
WALK_SPEED = 0.6                 # tiles per simulated second
PACE = {"child": 0.92, "adult": 1.0, "elder": 0.78}
MAX_PLACES = 6                   # food spots one person keeps in mind
MAX_CARRY = 3.0
# What a person has set their heart on for now, and how it leans their everyday choices.
DRIVES = {
    "befriend": {"socialize": 0.30}, "explore": {"wander": 0.35}, "gather": {"forage": 0.30},
    "rest": {"rest": 0.25, "sleep": 0.10}, "help": {"socialize": 0.15, "forage": 0.20},
    "learn": {"wander": 0.15, "socialize": 0.20}}
INITIAL_POPULATION = 14
ACTIVITIES = ("sleep", "eat", "forage", "socialize", "wander", "rest")
HABITABLE_BIOMES = (Biome.GRASSLAND, Biome.MEADOW, Biome.FOREST, Biome.HEATH)
CLOTHES_PALETTE_COUNT = 6        # matches render/palette.py cloth_0 .. cloth_5
HAIR_PALETTE_COUNT = 4           # matches render/palette.py hair_0 .. hair_3
SKIN_PALETTE_COUNT = 4           # matches render/palette.py skin_0 .. skin_3


def age_stage(age_days: float) -> str:
    years = age_days / clock.DAYS_PER_YEAR
    if years < 16:
        return "child"
    if years < 60:
        return "adult"
    return "elder"


@dataclass(frozen=True)
class CitizenView:
    """Immutable snapshot of a citizen for rendering and HUD."""
    id: int
    name: str
    x: float
    y: float
    facing: float
    stage: str
    activity: str
    moving: bool
    walk_phase: float
    cloth: int
    hair: int
    skin: int
    trail: tuple = ()          # points walked during the latest step, so drawing can replay them
    trail_t: float = 0.0

    def at(self, t: float) -> tuple[float, float, float, bool, float]:
        """Where this person is seen at time t: x, y, facing, moving, walk phase."""
        left = max(0.0, t - self.trail_t) * WALK_SPEED * PACE[self.stage]
        walked = left
        for (ax, ay), (bx, by) in zip(self.trail, self.trail[1:]):
            d = math.hypot(bx - ax, by - ay)
            if left < d:
                k = left / d
                return ax + (bx - ax) * k, ay + (by - ay) * k, math.atan2(bx - ax, by - ay), True, walked * 7.0
            left -= d
        return self.x, self.y, self.facing, False, 0.0


@dataclass
class Citizen:
    id: int
    given: str
    family: str
    x: float
    y: float
    home_x: int
    home_y: int
    age_days: float
    traits: dict[str, float]
    cloth: int
    hair: int
    skin: int
    food: float = 0.85
    energy: float = 0.90
    social: float = 0.70
    health: float = 1.0
    carrying_food: float = 0.0
    activity: str = "rest"
    facing: float = 0.0
    walk_phase: float = 0.0
    activity_until: float = 0.0
    path: list[tuple[int, int]] = field(default_factory=list)
    relations: dict[int, float] = field(default_factory=dict)
    alive: bool = True
    places: list[tuple[int, int]] = field(default_factory=list)      # food spots this person knows of
    drive: str = ""
    drive_until: float = 0.0
    trail: tuple = ()          # for drawing only, never saved
    trail_t: float = 0.0

    def warm_to(self, other: int, delta: float) -> None:
        """Feelings move slowly and ever more slowly towards the extremes."""
        now = self.relations.get(other, 0.0)
        if delta * now > 0:
            delta *= 1.0 - abs(now)
        self.relations[other] = max(-1.0, min(1.0, now + delta))

    def learn_place(self, x: int, y: int) -> None:
        self.places = [p for p in self.places if math.hypot(p[0] - x, p[1] - y) > 3][-(MAX_PLACES - 1):] + [(x, y)]

    @property
    def name(self) -> str:
        return f"{self.given} {self.family}"

    @property
    def stage(self) -> str:
        return age_stage(self.age_days)

    @property
    def needs(self) -> dict[str, float]:
        return {"food": self.food, "energy": self.energy, "social": self.social}

    def view(self) -> CitizenView:
        return CitizenView(
            id=self.id,
            name=self.name,
            x=self.x,
            y=self.y,
            facing=self.facing,
            stage=self.stage,
            activity=self.activity,
            moving=bool(self.path),
            walk_phase=self.walk_phase,
            cloth=self.cloth,
            hair=self.hair,
            skin=self.skin,
            trail=self.trail,
            trail_t=self.trail_t,
        )

    def dump(self) -> dict:
        return {
            "id": self.id,
            "given": self.given,
            "family": self.family,
            "x": self.x,
            "y": self.y,
            "home_x": self.home_x,
            "home_y": self.home_y,
            "age_days": self.age_days,
            "traits": self.traits,
            "cloth": self.cloth,
            "hair": self.hair,
            "skin": self.skin,
            "food": self.food,
            "energy": self.energy,
            "social": self.social,
            "health": self.health,
            "carrying_food": self.carrying_food,
            "activity": self.activity,
            "facing": self.facing,
            "walk_phase": self.walk_phase,
            "activity_until": self.activity_until,
            "path": [[px, py] for px, py in self.path],
            "relations": {str(k): v for k, v in self.relations.items()},
            "alive": self.alive,
            "places": [list(p) for p in self.places],
            "drive": self.drive,
            "drive_until": self.drive_until,
        }

    @classmethod
    def load(cls, data: dict) -> "Citizen":
        return cls(
            id=int(data["id"]),
            given=str(data["given"]),
            family=str(data["family"]),
            x=float(data["x"]),
            y=float(data["y"]),
            home_x=int(data["home_x"]),
            home_y=int(data["home_y"]),
            age_days=float(data["age_days"]),
            traits=dict(data["traits"]),
            cloth=int(data.get("cloth", 0)),
            hair=int(data.get("hair", 0)),
            skin=int(data.get("skin", 0)),
            food=float(data.get("food", 0.8)),
            energy=float(data.get("energy", 0.8)),
            social=float(data.get("social", 0.7)),
            health=float(data.get("health", 1.0)),
            carrying_food=float(data.get("carrying_food", 0.0)),
            activity=str(data.get("activity", "rest")),
            facing=float(data.get("facing", 0.0)),
            walk_phase=float(data.get("walk_phase", 0.0)),
            activity_until=float(data.get("activity_until", 0.0)),
            path=[(int(px), int(py)) for px, py in data.get("path", ())],
            relations={int(k): float(v) for k, v in data.get("relations", {}).items()},
            alive=bool(data.get("alive", True)),
            places=[(int(px), int(py)) for px, py in data.get("places", ())],
            drive=str(data.get("drive", "")),
            drive_until=float(data.get("drive_until", 0.0)),
        )


def _find_landing(world: World, rng: random.Random) -> tuple[int, int]:
    """Pick a pleasant habitable tile near the center of the world with food nearby."""
    size = world.size
    cx = cy = size // 2
    candidates = []
    # Prefer walkable habitable tiles near the center where food exists
    mask = (~world.is_water) & np.isin(world.biome, HABITABLE_BIOMES)
    ys, xs = np.nonzero(mask)
    if not len(xs):
        ys, xs = np.nonzero(~world.is_water)
    if not len(xs):
        return cx, cy

    food = world.resources["food"]
    dist = np.hypot(xs - cx, ys - cy)
    order = np.argsort(dist)
    sample = order[:min(len(order), 1200)]
    best_score = -1e9
    best_pt = (int(xs[sample[0]]), int(ys[sample[0]]))
    for idx in sample[::max(1, len(sample) // 80)]:
        x, y = int(xs[idx]), int(ys[idx])
        r = 6
        x0, x1 = max(0, x - r), min(size, x + r + 1)
        y0, y1 = max(0, y - r), min(size, y + r + 1)
        local_food = float(food[y0:y1, x0:x1].sum())
        d = float(dist[idx])
        score = local_food * 0.25 - d * 0.12 + rng.uniform(-0.5, 0.5)
        if score > best_score:
            best_score = score
            best_pt = (x, y)
    return best_pt


class CitizensSystem:
    """Simulation system managing all inhabitants."""

    name = "citizens"
    period = STEP

    def __init__(self, world: World, seed: int, initial_count: int = INITIAL_POPULATION):
        self.world = world
        self.rng = random.Random(seed ^ 0x51C17E)
        self.citizens: list[Citizen] = []
        self._next_id = 1
        self._spawned = False
        self._initial_count = initial_count
        self.anchor: tuple[int, int] | None = None

    def ensure_spawned(self, engine=None) -> None:
        if self._spawned:
            return
        self._spawned = True
        self.anchor = _find_landing(self.world, self.rng)
        ax, ay = self.anchor
        # Group into a few small families
        families = []
        for _ in range(max(2, self._initial_count // 3)):
            _, fam = make_full_name(self.rng)
            families.append(fam)

        for i in range(self._initial_count):
            fam = families[i % len(families)]
            taken = {c.given for c in self.citizens}
            for _ in range(40):          # in a small camp everybody has their own name
                given, _ = make_full_name(self.rng, family=fam)
                if given not in taken:
                    break
            # Spread slightly around the anchor on walkable land
            px, py = self._nearby_walkable(ax, ay, radius=5)
            # Mix of children, adults, and elders
            roll = self.rng.random()
            if roll < 0.22:
                age_years = self.rng.uniform(4.0, 14.0)
            elif roll < 0.82:
                age_years = self.rng.uniform(18.0, 48.0)
            else:
                age_years = self.rng.uniform(61.0, 74.0)
            c = Citizen(
                id=self._next_id,
                given=given,
                family=fam,
                x=px + 0.5,
                y=py + 0.5,
                home_x=px,
                home_y=py,
                age_days=age_years * clock.DAYS_PER_YEAR,
                traits=make_traits(self.rng),
                cloth=self.rng.randrange(CLOTHES_PALETTE_COUNT),
                hair=self.rng.randrange(HAIR_PALETTE_COUNT),
                skin=self.rng.randrange(SKIN_PALETTE_COUNT),
                facing=self.rng.uniform(0.0, math.tau),
                food=self.rng.uniform(0.7, 0.95),
                energy=self.rng.uniform(0.75, 0.98),
                social=self.rng.uniform(0.55, 0.90),
            )
            self._next_id += 1
            self.citizens.append(c)

        # Initialize subtle familiarity between family members
        for a in self.citizens:
            for b in self.citizens:
                if a.id != b.id and a.family == b.family:
                    a.relations[b.id] = round(0.35 + self.rng.uniform(0.0, 0.25), 3)

        if engine is not None and self.citizens:
            engine.record(
                "population",
                f"{len(self.citizens)} inhabitants arrived",
                "Small bands of settlers have made camp on open ground.",
                3,
            )

    def _nearby_walkable(self, cx: int, cy: int, radius: int = 6) -> tuple[int, int]:
        for _ in range(25):
            nx = cx + self.rng.randint(-radius, radius)
            ny = cy + self.rng.randint(-radius, radius)
            if self.world.walkable(nx, ny):
                return nx, ny
        return cx, cy

    def _food_map(self, c: Citizen, alive: list[Citizen]) -> np.ndarray:
        """Where something edible can be gathered, leaving out spots others are already heading for."""
        fish = self.world.resources["fish"] > 0.5
        food = self.world.resources["food"] > 0.2
        food[1:] |= fish[:-1]
        food[:-1] |= fish[1:]
        food[:, 1:] |= fish[:, :-1]
        food[:, :-1] |= fish[:, 1:]
        for o in alive:
            if o.id != c.id and o.activity == "forage":
                x, y = o.path[-1] if o.path else (int(o.x), int(o.y))
                food[y, x] = False
        return food

    def _catch_fish(self, x: int, y: int, want: float) -> float:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if self.world.inside(x + dx, y + dy):
                got = self.world.take("fish", x + dx, y + dy, want)
                if got > 0:
                    return got
        return 0.0

    def way_to_food(self, c: Citizen) -> list[tuple[int, int]]:
        """The nearest food by foot; failing that a remembered place, or unknown country."""
        start, alive = (int(c.x), int(c.y)), [o for o in self.citizens if o.alive]
        way = find_nearest(self.world, start, self._food_map(c, alive))
        if way is not None:
            return way
        for place in sorted(c.places, key=lambda p: math.hypot(p[0] - start[0], p[1] - start[1])):
            way = find_path(self.world, start, place, max_nodes=3000)
            if way:
                return way
            c.places.remove(place)
        return self.way_outwards(c)

    def way_outwards(self, c: Citizen) -> list[tuple[int, int]]:
        """Into unknown country."""
        start = int(c.x), int(c.y)
        for _ in range(6):
            a, r = self.rng.uniform(0, math.tau), self.rng.uniform(14, 26)
            goal = int(start[0] + math.cos(a) * r), int(start[1] + math.sin(a) * r)
            way = find_path(self.world, start, goal, max_nodes=1000)
            if way:
                return way
        return []

    def step(self, engine, t: float) -> None:
        if not self._spawned:
            self.ensure_spawned(engine)
        dt = self.period
        h = clock.hour(t)
        rise, fall = clock.sun_times(t)
        is_night = h < rise or h > max(fall, 21.0)
        weather = engine.weather.state
        raining = weather.precipitation > 0.25
        cold = weather.temperature < 4.0

        # Build quick spatial list of alive citizens for socializing
        alive = [c for c in self.citizens if c.alive]
        if not alive:
            return

        for c in alive:
            # Lifecycle clock
            c.age_days += dt / clock.DAY

            # Needs decay smoothly with time
            active_mult = 1.25 if c.path else (0.55 if c.activity == "sleep" else 0.9)
            c.food = max(0.0, c.food - (0.000018 * dt * active_mult))
            if c.activity == "sleep":
                c.energy = min(1.0, c.energy + 0.00006 * dt)
            elif c.activity == "rest":
                c.energy = min(1.0, c.energy + 0.000022 * dt)
            else:
                c.energy = max(0.0, c.energy - 0.000020 * dt * active_mult)
            c.social = max(0.0, c.social - 0.000010 * dt)

            # Follow current path if any
            if c.path:
                self._advance_walk(c, dt, t)

            # Execute ongoing activity effects
            if c.activity == "eat" and not c.path:
                if c.carrying_food > 0.01:
                    bite = min(c.carrying_food, 0.35)
                    c.carrying_food -= bite
                    c.food = min(1.0, c.food + bite * 0.95)
                else:
                    # Opportunistically nibble from current tile if finite food is there
                    got = self.world.take("food", int(c.x), int(c.y), 0.25)
                    if got > 0:
                        c.food = min(1.0, c.food + got * 0.85)
            elif c.activity == "forage" and not c.path:
                tx, ty = int(c.x), int(c.y)
                want = min(0.5, max(0.0, MAX_CARRY - c.carrying_food))
                got = self.world.take("food", tx, ty, want) or self._catch_fish(tx, ty, want * 0.4)
                if got > 0:
                    c.carrying_food += got
                    if self.world.resources["food"][ty, tx] > 0.5 and (tx, ty) not in c.places:
                        c.learn_place(tx, ty)
                    c.food = min(1.0, c.food + got * 0.2)
            elif c.activity == "socialize" and not c.path:
                self._socialize(c, alive, dt)

            # Choose next activity when finished or urgent
            urgent = c.food < 0.25 or c.energy < 0.18
            if (t >= c.activity_until and not c.path) or (urgent and c.activity not in ("eat", "forage", "sleep")):
                self._choose_activity(c, alive, t, is_night, raining, cold)

    def _advance_walk(self, c: Citizen, dt: float, t: float) -> None:
        budget = WALK_SPEED * dt * PACE[c.stage]
        trail = [(c.x, c.y)]
        while budget > 1e-4 and c.path:
            tx, ty = c.path[0]
            gx, gy = tx + 0.5, ty + 0.5
            dx, dy = gx - c.x, gy - c.y
            dist = math.hypot(dx, dy)
            if dist <= budget:
                c.x, c.y = gx, gy
                c.facing = math.atan2(dx, dy)
                c.walk_phase = (c.walk_phase + dist * 3.8) % math.tau
                c.path.pop(0)
                trail.append((c.x, c.y))
                budget -= dist
            else:
                nx = c.x + dx / dist * budget
                ny = c.y + dy / dist * budget
                c.x, c.y = nx, ny
                c.facing = math.atan2(dx, dy)
                c.walk_phase = (c.walk_phase + budget * 3.8) % math.tau
                budget = 0.0
                trail.append((c.x, c.y))
        c.trail, c.trail_t = tuple(trail), t

    def _socialize(self, c: Citizen, alive: list[Citizen], dt: float) -> None:
        for other in alive:
            if other.id == c.id:
                continue
            d = math.hypot(other.x - c.x, other.y - c.y)
            if d <= 3.5:
                c.social = min(1.0, c.social + 0.00008 * dt)
                other.social = min(1.0, other.social + 0.00006 * dt)
                aff = affinity(c.traits, other.traits)
                c.warm_to(other.id, aff * 0.003)
                other.warm_to(c.id, aff * 0.003)
                break

    def _choose_activity(
        self,
        c: Citizen,
        alive: list[Citizen],
        t: float,
        is_night: bool,
        raining: bool,
        cold: bool,
    ) -> None:
        scores = {}
        for act in ACTIVITIES:
            s = weigh_activity(act, c.traits, c.needs, is_night=is_night, raining=raining, cold=cold)
            if act == "eat" and c.carrying_food <= 0.05:
                s -= 1.0     # can't eat without carried food; forage instead
            if t < c.drive_until:
                s += DRIVES.get(c.drive, {}).get(act, 0.0)
            s += self.rng.uniform(-0.12, 0.12)
            scores[act] = s
        choice = max(ACTIVITIES, key=lambda a: scores[a])
        c.activity = choice
        c.path = []

        start = (int(c.x), int(c.y))
        if choice == "sleep":
            c.activity_until = t + self.rng.uniform(3600, 14400)
            away = math.hypot(c.home_x - start[0], c.home_y - start[1])
            if away > 2:
                c.path = find_path(self.world, start, (c.home_x, c.home_y)) if away < 30 else []
                if not c.path:             # too far to go back: this is where they live now
                    c.home_x, c.home_y = start
        elif choice == "eat":
            c.activity_until = t + self.rng.uniform(600, 1200)
        elif choice == "forage":
            c.activity_until = t + self.rng.uniform(1200, 2400)
            c.path = self.way_to_food(c)
        elif choice == "socialize":
            c.activity_until = t + self.rng.uniform(1200, 2400)
            others = [o for o in alive if o.id != c.id]
            if others:
                partner = min(others, key=lambda o: math.hypot(o.x - c.x, o.y - c.y))
                goal = self._nearby_walkable(int(partner.x), int(partner.y), radius=2)
                if goal != start:
                    c.path = find_path(self.world, start, goal)
        elif choice == "wander":
            c.activity_until = t + self.rng.uniform(1200, 3000)
            exploring = c.drive == "explore" and t < c.drive_until
            goal = self._nearby_walkable(start[0], start[1], radius=20 if exploring else 10)
            if goal != start:
                c.path = find_path(self.world, start, goal)
        else:  # rest
            c.activity_until = t + self.rng.uniform(900, 2400)

    def views(self) -> tuple[CitizenView, ...]:
        return tuple(c.view() for c in self.citizens if c.alive)

    def count(self) -> int:
        return sum(1 for c in self.citizens if c.alive)

    def dump(self) -> dict:
        ver, internal, gauss = self.rng.getstate()
        return {
            "spawned": self._spawned,
            "next_id": self._next_id,
            "anchor": list(self.anchor) if self.anchor else None,
            "rng": [ver, list(internal), gauss],
            "citizens": [c.dump() for c in self.citizens],
        }

    def load(self, data: dict) -> None:
        self._spawned = bool(data.get("spawned", False))
        self._next_id = int(data.get("next_id", 1))
        anchor = data.get("anchor")
        self.anchor = (int(anchor[0]), int(anchor[1])) if anchor else None
        if "rng" in data:
            ver, internal, gauss = data["rng"]
            self.rng.setstate((ver, tuple(internal), gauss))
        self.citizens = [Citizen.load(item) for item in data.get("citizens", ())]
