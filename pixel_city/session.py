"""Opens or creates a world and keeps it saved. Used by the viewer, and later by the wallpaper."""
from __future__ import annotations

import logging
import secrets
import time
from pathlib import Path

from .ai.ollama import Ollama
from .ai.thinker import Thinker
from .config import SAVES, WORLD_SIZES, Settings
from .persistence.store import Store, list_worlds, slug
from .sim.engine import Engine, Runner
from .world.generator import generate, make_name

log = logging.getLogger(__name__)


class EmptySave(RuntimeError):
    """The app was killed in the instant between making a save file and filling it."""


class Session:
    def __init__(self, store: Store, engine: Engine, settings: Settings):
        self.store, self.engine, self.settings = store, engine, settings
        self.world = engine.world
        self.runner: Runner | None = None
        self.thinker: Thinker | None = None

    @classmethod
    def create(cls, settings: Settings, root: Path = SAVES, seed: int | None = None,
               size: int | None = None, start_hour: float | None = None) -> "Session":
        seed = secrets.randbelow(2**31) if seed is None else seed & 0x7FFFFFFF
        world = generate(size or WORLD_SIZES[settings.world_size], seed)
        base, n = slug(make_name(seed)), 2
        folder = root / base
        while folder.exists():
            folder, n = root / f"{base}-{n}", n + 1
        if start_hour is None:            # by default the world shares the observer's time of day
            now = time.localtime()
            start_hour = now.tm_hour + now.tm_min / 60
        engine = Engine(world, start_hour * 3600, settings.speed)
        engine.record("world", f"{world.name} exists",
                      f"A living land of {world.tree_count()} trees.", 3)
        engine.citizens.ensure_spawned(engine)
        engine.snapshot = engine._snap()
        store = Store(folder)
        store.save(world, engine, full=True)
        store.backup()
        log.info("created %s seed=%d size=%d", world.name, seed, world.size)
        return cls(store, engine, settings)

    @classmethod
    def open(cls, settings: Settings, folder: Path) -> "Session":
        store = Store(folder)
        try:
            if not store.exists():
                raise EmptySave(folder.name)
            world = store.load_world()
            engine = Engine(world, speed=settings.speed)
            engine.load(store.get_state("engine"))
            away = time.time() - store.get_state("saved_at", time.time())
            if store.recovered:
                engine.record("system", "Restored from a backup", "The save file was damaged.", 2)
            store.backup()
            span = engine.catch_up(away, settings.catchup_max_days)
            store.save(world, engine)
        except BaseException:
            store.close()
            raise
        log.info("opened %s, caught up %.1f h", world.name, span / 3600)
        return cls(store, engine, settings)

    @classmethod
    def latest(cls, settings: Settings, root: Path = SAVES) -> "Session":
        for folder in list_worlds(root):
            try:
                return cls.open(settings, folder)
            except EmptySave:
                log.warning("%s was never finished being created; skipping it", folder.name)
        return cls.create(settings, root)

    def save(self) -> None:
        self.store.save(self.world, self.engine)

    def start(self) -> None:
        self.runner = Runner(self.engine, self.save, self.settings.autosave_seconds,
                             self.settings.catchup_max_days)
        self.runner.start()
        if self.settings.ai_enabled:
            self.thinker = Thinker(self.engine, Ollama(), self.settings.ai_model, self.settings.ai_pause_seconds)
            self.thinker.on_choice = _remember_model
            self.thinker.start()

    def close(self) -> None:
        if self.thinker:
            self.thinker.stop()
        if self.runner:
            self.runner.stop()
        try:
            self.save()
        finally:
            self.store.close()


def _remember_model(model: str) -> None:
    """Stores only this choice, not options given for a single run."""
    stored = Settings.load()
    stored.ai_model = model
    stored.save()
