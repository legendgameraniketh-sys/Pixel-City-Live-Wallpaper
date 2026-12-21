from dataclasses import replace

import moderngl
import numpy as np

from pixel_city.config import Settings
from pixel_city.render.models.animal import FRAMES, SPECIES, animal_library
from pixel_city.render.renderer import Renderer
from pixel_city.render.voxels import model_mesh
from pixel_city.session import Session
from pixel_city.sim import clock
from pixel_city.sim.ecosystem import INITIAL_ANIMALS
from pixel_city.sim.engine import Engine
from pixel_city.sim.settlements import BUILDING_COSTS
from pixel_city.sim.weather import WeatherState
from pixel_city.world.generator import generate


def test_wildlife_spawns_and_stays_on_walkable_land():
    w = generate(80, 11)
    e = Engine(w)
    e.ecosystem.ensure_spawned()
    assert len(e.ecosystem.animals) == INITIAL_ANIMALS
    assert all(w.walkable(int(a.x), int(a.y)) for a in e.ecosystem.animals)
    e.advance(clock.DAY)
    assert all(w.walkable(int(a.x), int(a.y)) for a in e.ecosystem.animals)


def test_seasonal_regrowth_is_bounded_and_pauses_in_winter():
    w = generate(64, 17)
    e = Engine(w)
    e.ecosystem.ensure_spawned()
    cap = max(1.2, float(w.resources["food"].max()) * 0.25)
    # Deplete food heavily in fertile areas
    w.resources["food"][:] *= 0.25
    depleted = float(w.resources["food"].sum())

    e.ecosystem._regrow("Spring", rain=0.5, drought=False)
    after_spring = float(w.resources["food"].sum())
    assert after_spring > depleted
    assert float(w.resources["food"].max()) <= cap + 1e-5

    # Pauses in winter and during drought
    e.ecosystem._regrow("Winter", rain=0.5, drought=False)
    assert float(w.resources["food"].sum()) == after_spring
    e.ecosystem._regrow("Summer", rain=0.0, drought=True)
    assert float(w.resources["food"].sum()) == after_spring


def test_disasters_apply_consequences_and_create_memories():
    w = generate(80, 5)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    # Build a finished hut and farm so storm_damage and drought have real targets
    hut_site = e.settlements.find_site(ax, ay, "hut", radius=14)
    if hut_site:
        hut = e.settlements.start_building("hut", hut_site[0], hut_site[1], 1, e.t)
        hut.progress = 1.0
        hut.paid = dict(BUILDING_COSTS["hut"])
    else:
        hut = None

    e.ecosystem.trigger_disaster(e, "wildfire", ax, ay, duration=3600.0)
    assert any(d.kind == "wildfire" for d in e.ecosystem.disasters)
    m = e.minds.mind(e.citizens.citizens[0].id)
    assert m.mood == "worried"
    assert any("smoke" in item.text.lower() or "fire" in item.text.lower() for item in m.memory.short)

    if hut is not None:
        e.ecosystem.trigger_disaster(e, "storm_damage", ax, ay, duration=3600.0)
        assert hut.progress < 1.0


def test_long_run_balance_two_weeks():
    w = generate(80, 23)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    e.ecosystem.ensure_spawned()
    e.advance(14 * clock.DAY)
    assert e.citizens.count() > 0
    assert float(w.resources["food"].sum()) >= 0.0
    assert np.isfinite(w.resources["food"]).all()
    assert np.isfinite(w.resources["wood"]).all()
    assert all(w.walkable(int(a.x), int(a.y)) for a in e.ecosystem.animals)


def test_ecosystem_save_reload_exact(tmp_path):
    settings = Settings(world_size="small", catchup_max_days=0, ai_enabled=False)
    s = Session.create(settings, root=tmp_path, seed=19, size=64, start_hour=10.0)
    folder = s.store.folder
    try:
        s.ecosystem = s.engine.ecosystem
        s.ecosystem.ensure_spawned()
        s.engine.advance(clock.DAY)
        s.save()
        before = s.engine.dump()
    finally:
        s.close()

    s2 = Session.open(settings, folder)
    try:
        assert s2.engine.dump() == before
        assert len(s2.engine.snapshot.animals) == INITIAL_ANIMALS
    finally:
        s2.close()


def test_animal_voxel_models_and_render():
    lib = animal_library()
    assert len(lib) == len(SPECIES) * len(FRAMES)
    for model in lib.values():
        verts = model_mesh(model)
        assert len(verts) > 0 and len(verts) % 4 == 0

    w = generate(96, 3)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    e.ecosystem.ensure_spawned()
    ax, ay = e.citizens.anchor
    # Place one of each species right near camp so the camera sees them clearly
    for idx, sp in enumerate(SPECIES):
        a = e.ecosystem.animals[idx]
        a.species = sp
        a.x = ax + 0.5 + (idx - 1) * 2.2
        a.y = ay + 1.5
    e.refresh()

    ctx = moderngl.create_standalone_context()
    try:
        r = Renderer(ctx, w)
        r.camera.goal[:2] = (ax + 0.5, ay + 1.0)
        r.camera.goal[3:] = (0.48, 16.0)
        r.camera.settle()
        fbo = ctx.simple_framebuffer((320, 180))
        snap = replace(e.snapshot, t=20 * clock.DAY + 10.5 * 3600,
                       weather=WeatherState(cloud=0.2, wind=0.3, temperature=18), paused=True)
        r.render(fbo, (320, 180), snap)
        ctx.finish()
        img = np.frombuffer(fbo.read(), np.uint8).reshape(180, 320, 3)
        assert img.std() > 5.0
        assert r.stats["animals"] == INITIAL_ANIMALS
    finally:
        ctx.release()
