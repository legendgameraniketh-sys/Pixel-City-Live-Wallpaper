import sqlite3
from dataclasses import replace

import moderngl
import numpy as np
import pytest

from pixel_city.config import Settings
from pixel_city.persistence.store import MIGRATIONS, Store
from pixel_city.render.models.building import KINDS, STAGES, building_library
from pixel_city.render.renderer import Renderer
from pixel_city.render.voxels import model_mesh
from pixel_city.session import Session
from pixel_city.sim import clock
from pixel_city.sim.engine import Engine
from pixel_city.sim.settlements import BUILDING_COSTS, ROAD_THRESHOLD
from pixel_city.sim.weather import WeatherState
from pixel_city.world.generator import generate


@pytest.fixture(scope="module")
def world():
    return generate(64, 17)


def test_finite_gathering_and_construction():
    w = generate(64, 21)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    site = e.settlements.find_site(ax, ay, "campfire", radius=12)
    assert site is not None

    wood_before = float(w.resources["wood"].sum())
    b = e.settlements.start_building("campfire", site[0], site[1], e.citizens.citizens[0].id, e.t, e)
    assert b is not None and b.stage == "site"

    # Give the builder plenty of finite wood by gathering locally or verify World.take reduces world stock
    for _ in range(10):
        e.settlements.contribute(b, e.citizens.citizens[0].id, 1800.0, e.t, e)
        if b.done:
            break
    wood_after = float(w.resources["wood"].sum())
    assert wood_after <= wood_before
    # Cannot finish without paying materials
    total_cost = sum(BUILDING_COSTS["campfire"].values())
    assert sum(b.paid.values()) <= total_cost + 1e-6
    if sum(b.paid.values()) >= total_cost - 1e-6:
        assert b.done and b.stage == "done"


def test_settlements_emerge_and_form_roads():
    w = generate(80, 7)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    e.advance(3 * clock.DAY)
    assert len(e.settlements.buildings) >= 1
    assert len(e.settlements.traffic) > 0
    assert len(e.settlements.roads) > 0


def test_community_detection_clusters_nearby_buildings(world):
    w = generate(80, 9)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    s1 = e.settlements.find_site(ax, ay, "campfire", radius=12)
    b1 = e.settlements.start_building("campfire", s1[0], s1[1], 1, e.t)
    s2 = e.settlements.find_site(s1[0], s1[1], "shelter", radius=8)
    b2 = e.settlements.start_building("shelter", s2[0], s2[1], 1, e.t)
    assert b1 and b2
    e.settlements._detect_settlements(e.citizens.citizens)
    assert len(e.settlements.settlements) == 1
    assert e.settlements.settlements[0].view().buildings == 2


def test_farming_grows_crops_on_fertile_land():
    w = generate(80, 5)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    site = e.settlements.find_site(ax, ay, "farm", radius=24)
    if site is None:
        pytest.skip("no fertile flat tile near anchor for this seed")
    b = e.settlements.start_building("farm", site[0], site[1], 1, e.t)
    b.paid = dict(BUILDING_COSTS["farm"])
    b.progress = 1.0
    crop_before = b.crop
    e.advance(clock.DAY)
    assert b.crop > crop_before


def test_settlements_save_reload_and_tables(tmp_path):
    settings = Settings(world_size="small", catchup_max_days=0, ai_enabled=False)
    s = Session.create(settings, root=tmp_path, seed=13, size=64, start_hour=9.0)
    folder = s.store.folder
    try:
        ax, ay = s.engine.citizens.anchor
        site = s.engine.settlements.find_site(ax, ay, "campfire", radius=12)
        assert site is not None
        b = s.engine.settlements.start_building("campfire", site[0], site[1], 1, s.engine.t, s.engine)
        b.paid = dict(BUILDING_COSTS["campfire"])
        b.progress = 1.0
        s.engine.settlements.roads.add(site)
        s.engine.settlements.traffic[site] = ROAD_THRESHOLD + 1.0
        s.save()
        assert len(s.store.building_rows()) == 1
        dump_before = s.engine.dump()
    finally:
        s.close()

    s2 = Session.open(settings, folder)
    try:
        assert s2.engine.dump() == dump_before
        assert len(s2.engine.snapshot.buildings) == 1
        assert site in s2.engine.snapshot.roads
    finally:
        s2.close()


def test_v3_database_migrates_to_v4(tmp_path):
    folder = tmp_path / "v3-world"
    folder.mkdir()
    db = sqlite3.connect(folder / "world.db")
    script = ";".join(MIGRATIONS[:3])
    db.executescript(f"BEGIN;{script};PRAGMA user_version=3;COMMIT;")
    db.close()

    store = Store(folder)
    try:
        version = store.db.execute("PRAGMA user_version").fetchone()[0]
        assert version == len(MIGRATIONS)
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"buildings", "roads", "settlements"} <= tables
        assert any("before-migration" in b.name for b in store.list_backups())
    finally:
        store.close()


def test_building_voxel_models_and_render_day_and_night():
    lib = building_library()
    assert len(lib) == len(KINDS) * len(STAGES) + 1   # +1 for road slab
    for m in lib.values():
        verts = model_mesh(m)
        assert len(verts) > 0 and len(verts) % 4 == 0

    w = generate(96, 3)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    for kind, prog in (("campfire", 1.0), ("hut", 1.0), ("shelter", 1.0), ("storage", 0.6), ("farm", 1.0), ("well", 1.0)):
        site = e.settlements.find_site(ax, ay, kind, radius=18)
        if site:
            b = e.settlements.start_building(kind, site[0], site[1], 1, e.t)
            b.progress = prog
            b.paid = dict(BUILDING_COSTS[kind])
    e.settlements.roads.add((ax, ay))
    e.settlements._detect_settlements(e.citizens.citizens)
    e.refresh()

    ctx = moderngl.create_standalone_context()
    try:
        r = Renderer(ctx, w)
        r.camera.goal[:2] = (ax + 0.5, ay + 0.5)
        r.camera.goal[3:] = (0.55, 22.0)
        r.camera.settle()
        fbo = ctx.simple_framebuffer((320, 180))
        night_snap = replace(
            e.snapshot,
            t=20 * clock.DAY + 23.0 * 3600,
            weather=WeatherState(cloud=0.1, wind=0.2, temperature=12),
            buildings=e.settlements.building_views(20 * clock.DAY + 23.0 * 3600),
            paused=True,
        )
        r.render(fbo, (320, 180), night_snap)
        ctx.finish()
        img = np.frombuffer(fbo.read(), np.uint8).reshape(180, 320, 3)
        assert img.std() > 5.0
        assert r.stats["buildings"] == len(e.settlements.buildings)
        assert r.stats["roads"] == 1
    finally:
        ctx.release()


def test_unused_roads_grow_over_and_used_ones_stay(session):
    st = session.engine.settlements
    st.roads, st.traffic = {(1, 1), (2, 2)}, {(1, 1): 5.0, (2, 2): 5.0, (3, 3): 0.051}
    for _ in range(40):
        st.traffic[2, 2] = min(12.0, st.traffic[2, 2] + 0.45)
        st._fade_roads()
    assert st.roads == {(2, 2)} and (3, 3) not in st.traffic
