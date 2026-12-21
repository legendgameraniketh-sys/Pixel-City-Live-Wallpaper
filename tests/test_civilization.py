import sqlite3
from dataclasses import replace

import moderngl
import numpy as np
import pytest

from pixel_city.config import Settings
from pixel_city.dashboard import format_dashboard
from pixel_city.persistence.store import MIGRATIONS, Store
from pixel_city.render.models.banner import BANNER_STYLES, banner_model
from pixel_city.render.renderer import Renderer
from pixel_city.render.voxels import model_mesh
from pixel_city.session import Session
from pixel_city.sim import clock
from pixel_city.sim.civilization import PROFESSIONS, swap_goods, transfer_good
from pixel_city.sim.engine import Engine
from pixel_city.sim.settlements import BUILDING_COSTS
from pixel_city.sim.weather import WeatherState
from pixel_city.world.generator import generate


def _total_goods(e: Engine) -> dict[str, float]:
    food = sum(c.carrying_food for c in e.citizens.citizens) + sum(
        b.stock.get("food", 0.0) for b in e.settlements.buildings
    )
    wood = sum(inv.get("wood", 0.0) for inv in e.settlements.stockpiles.values())
    stone = sum(inv.get("stone", 0.0) for inv in e.settlements.stockpiles.values())
    clay = sum(inv.get("clay", 0.0) for inv in e.settlements.stockpiles.values())
    return {"food": food, "wood": wood, "stone": stone, "clay": clay}


def test_economy_transfers_and_swaps_are_strictly_conserved():
    w = generate(64, 15)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    a, b = e.citizens.citizens[0], e.citizens.citizens[1]
    a.carrying_food = 2.0
    b.carrying_food = 0.5
    e.settlements.stockpiles[a.id] = {"wood": 1.0, "stone": 2.0, "clay": 0.0}
    e.settlements.stockpiles[b.id] = {"wood": 3.0, "stone": 0.0, "clay": 1.5}

    before = _total_goods(e)
    moved = transfer_good(a, b, e.settlements, "stone", 1.25)
    assert moved == pytest.approx(1.25)
    assert _total_goods(e) == pytest.approx(before)

    # Atomic barter swap
    assert swap_goods(a, b, e.settlements, "food", 0.75, "wood", 0.75)
    assert _total_goods(e) == pytest.approx(before)

    # Failed swap moves nothing
    assert not swap_goods(a, b, e.settlements, "clay", 5.0, "food", 0.5)
    assert _total_goods(e) == pytest.approx(before)

    # Direct step trading also preserves exact totals
    a.x, a.y = 32.5, 32.5
    b.x, b.y = 33.5, 32.5
    a.carrying_food = 2.5
    b.carrying_food = 0.2
    e.settlements.stockpiles[b.id]["wood"] = 2.5
    e.settlements.stockpiles[a.id]["wood"] = 0.2
    mid = _total_goods(e)
    e.civilization._run_trades(e.citizens.citizens, e.settlements, e.t)
    assert _total_goods(e) == pytest.approx(mid)
    assert e.civilization.trades_total >= 1


def test_culture_leadership_government_laws_and_territory():
    w = generate(80, 17)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    for kind in ("campfire", "shelter", "hut", "farm"):
        site = e.settlements.find_site(ax, ay, kind, radius=14)
        if site:
            b = e.settlements.start_building(kind, site[0], site[1], 1, e.t)
            b.progress = 1.0
            b.paid = dict(BUILDING_COSTS[kind])
    e.settlements._detect_settlements(e.citizens.citizens)
    assert len(e.settlements.settlements) == 1

    e.advance(600.0)
    assert len(e.civilization.polities) == 1
    pol = next(iter(e.civilization.polities.values()))
    assert pol.government in ("band", "council", "chiefdom")
    assert pol.leader_id is not None and pol.leader_name != "none"
    assert len(pol.laws) >= 1
    assert len(pol.customs) >= 1
    assert 0 <= pol.style < len(BANNER_STYLES)
    assert e.civilization.owner_at(e.settlements.settlements, ax + 0.5, ay + 0.5) == pol.settlement_id
    assert e.civilization.owner_at(e.settlements.settlements, 1.0, 1.0) is None
    assert all(role in PROFESSIONS for role in e.civilization.professions.values())


def test_civilization_save_reload_and_tables(tmp_path):
    settings = Settings(world_size="small", catchup_max_days=0, ai_enabled=False)
    s = Session.create(settings, root=tmp_path, seed=29, size=64, start_hour=9.0)
    folder = s.store.folder
    try:
        ax, ay = s.engine.citizens.anchor
        for kind in ("campfire", "shelter"):
            site = s.engine.settlements.find_site(ax, ay, kind, radius=12)
            if site:
                b = s.engine.settlements.start_building(kind, site[0], site[1], 1, s.engine.t)
                b.progress = 1.0
                b.paid = dict(BUILDING_COSTS[kind])
        s.engine.settlements._detect_settlements(s.engine.citizens.citizens)
        # Trigger a conserved trade so trades table gets populated
        a, b = s.engine.citizens.citizens[0], s.engine.citizens.citizens[1]
        a.x, a.y = ax + 0.5, ay + 0.5
        b.x, b.y = ax + 1.5, ay + 0.5
        a.carrying_food, b.carrying_food = 2.0, 0.2
        s.engine.settlements.stockpiles[b.id] = {"wood": 2.0}
        s.engine.settlements.stockpiles[a.id] = {"wood": 0.2}
        s.engine.advance(600.0)
        a.x, a.y = ax + 0.5, ay + 0.5
        b.x, b.y = ax + 1.5, ay + 0.5
        a.carrying_food, b.carrying_food = 2.0, 0.2
        s.engine.settlements.stockpiles[b.id] = {"wood": 2.0}
        s.engine.settlements.stockpiles[a.id] = {"wood": 0.2}
        s.engine.civilization._run_trades(s.engine.citizens.citizens, s.engine.settlements, s.engine.t)
        s.save()
        dump_before = s.engine.dump()
        assert s.store.db.execute("SELECT COUNT(*) FROM cultures").fetchone()[0] >= 1
        assert s.store.db.execute("SELECT COUNT(*) FROM professions").fetchone()[0] >= 1
        assert len(s.store.trade_rows()) >= 1
    finally:
        s.close()

    s2 = Session.open(settings, folder)
    try:
        assert s2.engine.dump() == dump_before
        assert len(s2.engine.snapshot.banners) >= 1
    finally:
        s2.close()


def test_v4_database_migrates_to_v5(tmp_path):
    folder = tmp_path / "v4-world"
    folder.mkdir()
    db = sqlite3.connect(folder / "world.db")
    script = ";".join(MIGRATIONS[:4])
    db.executescript(f"BEGIN;{script};PRAGMA user_version=4;COMMIT;")
    db.close()

    store = Store(folder)
    try:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"cultures", "professions", "trades"} <= tables
        assert any("before-migration" in b.name for b in store.list_backups())
    finally:
        store.close()


def test_banners_and_dashboard_render():
    for frame in (0, 1):
        verts = model_mesh(banner_model(frame))
        assert len(verts) > 0 and len(verts) % 4 == 0

    w = generate(96, 3)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    ax, ay = e.citizens.anchor
    for kind in ("campfire", "hut", "shelter"):
        site = e.settlements.find_site(ax, ay, kind, radius=14)
        if site:
            b = e.settlements.start_building(kind, site[0], site[1], 1, e.t)
            b.progress = 1.0
            b.paid = dict(BUILDING_COSTS[kind])
    e.settlements._detect_settlements(e.citizens.citizens)
    e.advance(600.0)
    lines = format_dashboard(w.name, e.snapshot)
    assert any("observer view" in line for line in lines)
    assert any("Roles:" in line for line in lines)

    ctx = moderngl.create_standalone_context()
    try:
        r = Renderer(ctx, w)
        r.camera.goal[:2] = (ax + 0.5, ay + 0.5)
        r.camera.goal[3:] = (0.50, 22.0)
        r.camera.settle()
        fbo = ctx.simple_framebuffer((320, 180))
        snap = replace(e.snapshot, t=20 * clock.DAY + 11 * 3600,
                       weather=WeatherState(cloud=0.2, wind=0.4, temperature=18), paused=True)
        r.render(fbo, (320, 180), snap)
        ctx.finish()
        img = np.frombuffer(fbo.read(), np.uint8).reshape(180, 320, 3)
        assert img.std() > 5.0
        assert r.stats["banners"] == len(e.snapshot.banners) >= 1
    finally:
        ctx.release()
