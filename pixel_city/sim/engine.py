"""The simulation. Runs without a window; renderers only ever receive immutable snapshots.

Future engines (citizens, ecosystem...) implement `System` and are passed to Engine.add().
"""
from __future__ import annotations

import dataclasses
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from ..world.world import World
from . import clock
from .citizens import CitizensSystem, CitizenView
from .civilization import BannerView, CivilizationSystem, CivSummary
from .ecosystem import AnimalView, DisasterView, EcosystemSystem
from .generations import GenerationsSystem, HistoryView
from .minds import MindsSystem, Speech
from .settlements import BuildingView, SettlementsSystem, SettlementView
from .waters import WatersSystem
from .weather import STEP, Weather, WeatherState

log = logging.getLogger(__name__)
MAX_STEPS_PER_PUMP = 400
ASLEEP = 60.0                 # a longer gap between two moments means that the computer slept


class System(Protocol):
    name: str                                   # key under which its state is saved
    period: float                               # simulated seconds between steps
    def step(self, engine: "Engine", t: float) -> None: ...
    def dump(self) -> dict: ...
    def load(self, data: dict) -> None: ...


@dataclass(frozen=True)
class Event:
    t: float
    kind: str
    title: str
    detail: str = ""
    importance: int = 1       # 1 note, 2 notable, 3 historic


@dataclass(frozen=True)
class Snapshot:
    t: float
    speed: float
    paused: bool
    weather: WeatherState
    taken: float              # time.perf_counter() when made
    citizens: tuple[CitizenView, ...] = ()
    speeches: tuple[Speech, ...] = ()
    buildings: tuple[BuildingView, ...] = ()
    settlements: tuple[SettlementView, ...] = ()
    roads: tuple[tuple[int, int], ...] = ()
    banners: tuple[BannerView, ...] = ()
    civ: CivSummary | None = None
    animals: tuple[AnimalView, ...] = ()
    disasters: tuple[DisasterView, ...] = ()
    history: HistoryView | None = None

    def now(self) -> float:
        """Smooth time for drawing; never more than half a second ahead of the simulation."""
        if self.paused:
            return self.t
        return self.t + min(0.5, time.perf_counter() - self.taken) * self.speed


class _WeatherSystem:
    name, period = "weather", STEP

    def __init__(self, weather: Weather):
        self.weather = weather
        self._front = None

    def step(self, engine, t):
        before = self.weather.state.front
        self.weather.step(t)
        if self.weather.state.front == "storm" != before:
            engine.record("weather", "A storm rolls in", importance=1)

    def dump(self):
        return self.weather.dump()

    def load(self, data):
        self.weather.load(data)


class Engine:
    def __init__(self, world: World, start_time: float = 6 * 3600.0, speed: float = 1.0):
        self.world = world
        self.t = start_time
        self.speed = speed
        self.paused = False
        self.weather = Weather(world.seed)
        self.citizens = CitizensSystem(world, world.seed)
        self.settlements = SettlementsSystem(world, world.seed)
        self.civilization = CivilizationSystem(world, world.seed)
        self.ecosystem = EcosystemSystem(world, world.seed)
        self.generations = GenerationsSystem(world, world.seed)
        self.minds = MindsSystem(self.citizens)
        self.systems: list[System] = []
        self._due: dict[str, float] = {}
        self._pending: list[Event] = []
        self.lock = threading.RLock()
        self.add(_WeatherSystem(self.weather))
        self.add(self.citizens)
        self.add(self.settlements)
        self.add(self.civilization)
        self.add(self.ecosystem)
        self.add(self.generations)
        self.add(self.minds)
        self.add(WatersSystem(world))
        self.weather.state.front_ends = start_time + 4 * 3600
        self.snapshot = self._snap()

    def add(self, system: System) -> None:
        self.systems.append(system)
        self._due[system.name] = (self.t // system.period + 1) * system.period

    def record(self, kind: str, title: str, detail: str = "", importance: int = 1) -> None:
        self._pending.append(Event(self.t, kind, title, detail, importance))

    def take_events(self) -> list[Event]:
        with self.lock:
            out, self._pending = self._pending, []
            return out

    def restore_events(self, events: list[Event]) -> None:
        with self.lock:
            self._pending = events + self._pending

    # ---- time ------------------------------------------------------------
    def advance(self, sim_seconds: float, max_steps: int | None = None) -> float:
        """Run every step due in the interval, in time order. Returns the time really covered.

        Results depend only on simulated time, never on frame rate or speed setting.
        """
        if sim_seconds < 0:
            raise ValueError("time only runs forwards")
        with self.lock:
            start, end, steps = self.t, self.t + sim_seconds, 0
            while True:
                system = min(self.systems, key=lambda s: self._due[s.name])
                due = self._due[system.name]
                if due > end:
                    self.t = end
                    break
                if max_steps is not None and steps >= max_steps:
                    break
                self.t = due
                try:
                    system.step(self, due)
                except Exception:
                    # One faulty engine must not take the world down with it.
                    log.exception("system %s failed at t=%.0f", system.name, due)
                self._due[system.name] = due + system.period
                steps += 1
            self.snapshot = self._snap()
            return self.t - start

    def catch_up(self, real_seconds_away: float, max_days: float) -> float:
        """Bounded progress for time the PC was off. The world slept; this is not pretended life."""
        away = max(0.0, real_seconds_away)
        span = min(away, max_days * clock.DAY)
        if span < 60:
            return 0.0
        self.advance(span)
        capped = " (limited by settings)" if span < away else ""
        with self.lock:
            self.record("system", "The world was resumed",
                        f"Simulated {span / 3600:.1f} h to cover time the computer was off{capped}.")
        return span

    def _snap(self) -> Snapshot:
        return Snapshot(self.t, self.speed, self.paused,
                        dataclasses.replace(self.weather.state), time.perf_counter(),
                        self.citizens.views(), self.minds.speeches,
                        self.settlements.building_views(self.t),
                        self.settlements.settlement_views(),
                        self.settlements.road_tuples(),
                        self.civilization.banner_views(self.settlements.settlements),
                        self.civilization.summary(self.citizens.citizens, self.settlements),
                        self.ecosystem.animal_views(),
                        self.ecosystem.disaster_views(),
                        self.generations.history_view())

    def refresh(self) -> None:
        """Show a change made between steps."""
        with self.lock:
            self.snapshot = self._snap()

    def set_speed(self, speed: float) -> None:
        with self.lock:
            self.speed = min(7200.0, max(0.0, speed))
            self.snapshot = self._snap()

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            self.paused = paused
            self.snapshot = self._snap()

    # ---- persistence -------------------------------------------------------
    def dump(self) -> dict:
        with self.lock:
            return {"t": self.t, "due": dict(self._due),
                    "systems": {s.name: s.dump() for s in self.systems}}

    def load(self, data: dict) -> None:
        with self.lock:
            self.t = float(data["t"])
            for s in self.systems:
                if s.name in data["systems"]:     # systems newer than the save start fresh
                    s.load(data["systems"][s.name])
                self._due[s.name] = data["due"].get(s.name, (self.t // s.period + 1) * s.period)
            self.snapshot = self._snap()


class Runner(threading.Thread):
    """Drives an engine in the background and autosaves, independent of any renderer."""

    def __init__(self, engine: Engine, save: Callable[[], None], autosave: float = 60, max_days: float = 30):
        super().__init__(name="simulation", daemon=True)
        self.engine, self.save, self.autosave, self.max_days = engine, save, autosave, max_days
        self._halt = threading.Event()

    def run(self):
        last = saved = time.perf_counter()
        kept = None                                # a paused world is saved once
        while not self._halt.wait(0.05 if self.engine.speed > 30 else 0.25):
            now = time.perf_counter()
            away, last = now - last, now
            dt = min(away, 5.0)
            try:
                if away > ASLEEP and not self.engine.paused:      # the PC slept; same rule as after a restart
                    self.engine.catch_up(away, self.max_days)
                    dt = 0.0
                if not self.engine.paused:
                    self.engine.advance(dt * self.engine.speed, MAX_STEPS_PER_PUMP)
                if now - saved > self.autosave and (not self.engine.paused or self.engine.t != kept):
                    saved, kept = now, self.engine.t
                    self.save()
            except Exception:
                log.exception("simulation loop error")

    def stop(self):
        self._halt.set()
        self.join(timeout=10)
