import random
import sqlite3
import time

import moderngl
import numpy as np
import pytest

from pixel_city.config import Settings
from pixel_city.mind.names import make_full_name
from pixel_city.mind.personality import TRAITS, affinity, describe, make_traits, weigh_activity
from pixel_city.persistence.store import MIGRATIONS, Store
from pixel_city.render.models.person import FRAMES, STAGES, people_library
from pixel_city.render.renderer import Renderer
from pixel_city.render.voxels import model_mesh
from pixel_city.session import Session
from pixel_city.sim import clock
from pixel_city.sim.citizens import INITIAL_POPULATION, CitizensSystem, age_stage
from pixel_city.sim.engine import Engine
from pixel_city.sim.pathfinding import can_step, find_path
from pixel_city.world.generator import generate


@pytest.fixture(scope="module")
def world():
    return generate(64, 11)


def test_names_and_personality():
    rng = random.Random(7)
    given, family = make_full_name(rng)
    assert given and family and given[0].isupper() and family[0].isupper()

    traits = make_traits(rng)
    assert set(traits) == set(TRAITS)
    assert all(0.0 <= v <= 1.0 for v in traits.values())
    words = describe(traits)
    assert words and all("simulat" not in w.lower() for w in words)

    warm = {k: 0.9 if k == "warmth" else 0.5 for k in TRAITS}
    cold = {k: 0.1 if k == "warmth" else 0.5 for k in TRAITS}
    assert affinity(warm, warm) > affinity(warm, cold)

    tired = {"food": 0.9, "energy": 0.05, "social": 0.8}
    hungry = {"food": 0.05, "energy": 0.9, "social": 0.8}
    assert weigh_activity("sleep", traits, tired, is_night=True) > weigh_activity("wander", traits, tired, is_night=True)
    assert weigh_activity("forage", traits, hungry, is_night=False) > weigh_activity("rest", traits, hungry, is_night=False)


def test_age_stages():
    assert age_stage(5 * clock.DAYS_PER_YEAR) == "child"
    assert age_stage(25 * clock.DAYS_PER_YEAR) == "adult"
    assert age_stage(65 * clock.DAYS_PER_YEAR) == "elder"


def test_pathfinding_stays_on_walkable_land(world):
    e = Engine(world)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    # Find a nearby walkable goal at least 3 tiles away
    goal = None
    for dx in range(-8, 9):
        for dy in range(-8, 9):
            if abs(dx) + abs(dy) >= 4 and world.walkable(ax + dx, ay + dy):
                goal = (ax + dx, ay + dy)
                break
        if goal:
            break
    assert goal is not None
    path = find_path(world, (ax, ay), goal)
    prev = (ax, ay)
    for step in path:
        assert world.walkable(*step)
        assert can_step(world, prev[0], prev[1], step[0], step[1])
        prev = step


def test_citizens_live_consume_finite_food_and_age(world):
    w = generate(64, 19)
    food_before = float(w.resources["food"].sum())
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    assert e.citizens.count() == INITIAL_POPULATION
    ages_before = [c.age_days for c in e.citizens.citizens]

    e.advance(2 * clock.DAY)
    food_after = float(w.resources["food"].sum())
    ages_after = [c.age_days for c in e.citizens.citizens]

    assert food_after <= food_before
    assert all(b == pytest.approx(a + 2.0, abs=0.05) for a, b in zip(ages_before, ages_after))
    assert all(w.walkable(int(c.x), int(c.y)) for c in e.citizens.citizens if c.alive)
    assert all(0.0 <= c.food <= 1.0 and 0.0 <= c.energy <= 1.0 and 0.0 <= c.social <= 1.0
               for c in e.citizens.citizens)


def test_citizens_save_reload_and_tables(tmp_path):
    settings = Settings(world_size="small", catchup_max_days=0)
    s = Session.create(settings, root=tmp_path, seed=23, size=64, start_hour=9.0)
    folder = s.store.folder
    try:
        s.engine.advance(6 * 3600)
        s.save()
        rows = s.store.citizen_rows()
        assert len(rows) == INITIAL_POPULATION
        dump_before = s.engine.dump()
        rels_count = s.store.db.execute("SELECT COUNT(*) FROM relationships").fetchone()[0]
        assert rels_count > 0
    finally:
        s.close()

    s2 = Session.open(settings, folder)
    try:
        assert s2.engine.dump() == dump_before
        assert len(s2.engine.snapshot.citizens) == INITIAL_POPULATION
    finally:
        s2.close()


def test_v1_database_migrates_to_v2(tmp_path):
    folder = tmp_path / "old-world"
    folder.mkdir()
    db = sqlite3.connect(folder / "world.db")
    db.executescript(f"BEGIN;{MIGRATIONS[0]};PRAGMA user_version=1;COMMIT;")
    db.close()

    store = Store(folder)
    try:
        version = store.db.execute("PRAGMA user_version").fetchone()[0]
        assert version == len(MIGRATIONS)
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"citizens", "relationships"} <= tables
        assert any("before-migration" in b.name for b in store.list_backups())
    finally:
        store.close()


def test_people_voxel_models_and_render(world):
    lib = people_library()
    assert len(lib) == len(STAGES) * len(FRAMES)
    for model in lib.values():
        verts = model_mesh(model)
        assert len(verts) > 0 and len(verts) % 4 == 0

    ctx = moderngl.create_standalone_context()
    try:
        e = Engine(world)
        e.citizens.ensure_spawned(e)
        e.snapshot = e._snap()
        r = Renderer(ctx, world)
        ax, ay = e.citizens.anchor
        r.camera.goal[:2] = (ax + 0.5, ay + 0.5)
        r.camera.goal[3:] = (0.55, 22.0)
        r.camera.settle()
        fbo = ctx.simple_framebuffer((320, 180))
        r.render(fbo, (320, 180), e.snapshot)
        ctx.finish()
        img = np.frombuffer(fbo.read(), np.uint8).reshape(180, 320, 3)
        assert img.std() > 5.0
        assert r.stats["citizens"] == INITIAL_POPULATION
    finally:
        ctx.release()


def test_population_performance_smoke():
    w = generate(96, 31)
    e = Engine(w)
    e.citizens = CitizensSystem(w, w.seed, initial_count=120)
    e.systems = [s for s in e.systems if s.name != "citizens"]
    e.add(e.citizens)
    e.citizens.ensure_spawned(e)
    began = time.perf_counter()
    e.advance(6 * 3600)
    elapsed = time.perf_counter() - began
    assert e.citizens.count() == 120
    assert elapsed < 5.0, f"120 citizens for 6h took too long: {elapsed:.2f}s"
