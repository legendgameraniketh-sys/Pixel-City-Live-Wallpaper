import dataclasses
import sqlite3

import pytest

from pixel_city.config import Settings
from pixel_city.dashboard import format_history
from pixel_city.persistence.store import MIGRATIONS, Store
from pixel_city.session import Session
from pixel_city.sim import clock
from pixel_city.sim.engine import Engine
from pixel_city.sim.settlements import BUILDING_COSTS
from pixel_city.world.generator import generate


def _total_stock(e: Engine) -> dict[str, float]:
    food = sum(c.carrying_food for c in e.citizens.citizens if c.alive)
    wood = sum(inv.get("wood", 0.0) for inv in e.settlements.stockpiles.values())
    stone = sum(inv.get("stone", 0.0) for inv in e.settlements.stockpiles.values())
    clay = sum(inv.get("clay", 0.0) for inv in e.settlements.stockpiles.values())
    return {"food": food, "wood": wood, "stone": stone, "clay": clay}


def test_birth_lineage_and_blended_traits():
    w = generate(64, 13)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    pa, pb = e.citizens.citizens[0], e.citizens.citizens[1]
    child = e.generations.give_birth(pa, pb, e.t, e)
    assert child.alive and child.age_days == 0.0
    assert child.family == pa.family
    node = e.generations.lineages[child.id]
    assert node.generation == 2
    assert node.parent_ids == (pa.id, pb.id)
    assert e.generations.births_total == 1
    assert any("born" in s.text for s in e.generations.chronicle)


def test_death_strictly_conserves_inheritance():
    w = generate(64, 17)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    deceased = e.citizens.citizens[0]
    deceased.carrying_food = 2.25
    e.settlements.stockpiles[deceased.id] = {"wood": 4.0, "stone": 2.0, "clay": 1.0}
    ax, ay = e.citizens.anchor
    site = e.settlements.find_site(ax, ay, "campfire", radius=12)
    b = None
    if site:
        b = e.settlements.start_building("campfire", site[0], site[1], deceased.id, e.t)
        b.progress = 1.0
        b.paid = dict(BUILDING_COSTS["campfire"])

    before = _total_stock(e)
    heir = e.generations.pass_away(deceased, "old_age", e.t, e)
    assert heir is not None and heir.alive
    assert not deceased.alive
    assert _total_stock(e) == pytest.approx(before)
    assert deceased.id not in e.settlements.stockpiles
    if b is not None:
        assert b.owner_id == heir.id
    node = e.generations.lineages[deceased.id]
    assert node.died_day is not None and node.cause == "old_age"


def test_hundred_year_generations_run():
    """Fast 100-year generational turnover test (no rendering, no LLM)."""
    w = generate(64, 29)
    e = Engine(w)
    e.citizens.ensure_spawned(e)
    for c in e.citizens.citizens:
        c.food = 0.85
        c.health = 1.0
    t = e.t
    for day in range(100 * clock.DAYS_PER_YEAR):
        t += clock.DAY
        for c in e.citizens.citizens:
            if c.alive:
                c.age_days += 1.0
                c.food = 0.85
        e.generations.step(e, t)

    assert e.generations.deaths_total > 0
    assert e.generations.births_total > 0
    hv = e.generations.history_view()
    assert hv.max_generation >= 3
    assert len(hv.recent_stories) > 0
    lines = format_history(w.name, dataclasses.replace(e.snapshot, history=hv))
    assert any("Generation:" in line for line in lines)
    assert any("Chronicle:" in line for line in lines)


def test_generations_save_reload_and_tables(tmp_path):
    settings = Settings(world_size="small", catchup_max_days=0, ai_enabled=False)
    s = Session.create(settings, root=tmp_path, seed=31, size=64, start_hour=9.0)
    folder = s.store.folder
    try:
        pa, pb = s.engine.citizens.citizens[0], s.engine.citizens.citizens[1]
        s.engine.generations.give_birth(pa, pb, s.engine.t, s.engine)
        s.engine.generations.pass_away(s.engine.citizens.citizens[2], "old_age", s.engine.t, s.engine)
        s.save()
        before = s.engine.dump()
        assert len(s.store.lineage_rows()) >= 15
        assert len(s.store.chronicle_rows()) == 2
    finally:
        s.close()

    s2 = Session.open(settings, folder)
    try:
        assert s2.engine.dump() == before
        assert s2.engine.snapshot.history.births_total == 1
        assert s2.engine.snapshot.history.deaths_total == 1
    finally:
        s2.close()


def test_v5_database_migrates_to_v6(tmp_path):
    folder = tmp_path / "v5-world"
    folder.mkdir()
    db = sqlite3.connect(folder / "world.db")
    script = ";".join(MIGRATIONS[:5])
    db.executescript(f"BEGIN;{script};PRAGMA user_version=5;COMMIT;")
    db.close()

    store = Store(folder)
    try:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"lineage", "chronicle"} <= tables
        assert any("before-migration" in b.name for b in store.list_backups())
    finally:
        store.close()
