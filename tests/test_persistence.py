import sqlite3
import time

import numpy as np
import pytest

from pixel_city.persistence.store import Store, WorldInUse, list_worlds
from pixel_city.session import Session
from pixel_city.world.defs import Veg


def test_world_survives_restart_exactly(session, settings, tmp_path):
    w, e = session.world, session.engine
    e.advance(3 * 86400)
    w.set_veg(20, 20, Veg.PINE, 0.7)
    w.take("stone", 1, 1, 3)
    before = e.dump()
    session.close()
    settings.catchup_max_days = 0
    again = Session.open(settings, tmp_path / session.store.folder.name)
    try:
        assert again.engine.dump() == before
        for k in w.layers:
            assert (again.world.layers[k] == w.layers[k]).all(), k
        for k in w.resources:
            assert (again.world.resources[k] == w.resources[k]).all(), k
        again.engine.advance(2 * 86400), e.advance(2 * 86400)
        assert again.engine.dump() == e.dump()          # even the future is the same
        assert again.store.history()[-1][2] == f"{w.name} exists"
    finally:
        again.store.close()


def test_offline_time_is_caught_up(session, settings, tmp_path):
    t = session.engine.t
    session.save()
    session.store.db.execute("UPDATE state SET value=? WHERE key='saved_at'", (str(time.time() - 7200),))
    session.store.close()
    again = Session.open(settings, session.store.folder)
    try:
        assert again.engine.t - t == pytest.approx(7200, abs=30)
    finally:
        again.store.close()


def test_failed_save_keeps_previous_save_and_events(session):
    session.save()
    old = session.store.get_state("engine")
    session.engine.advance(7200)
    session.engine.record("test", "must not be lost")
    session.world.dirty.add("no_such_layer")
    with pytest.raises(KeyError):
        session.save()
    assert session.store.get_state("engine") == old
    session.world.dirty.clear()
    session.save()
    assert "must not be lost" in [h[2] for h in session.store.history()]


def test_damaged_database_is_restored_from_backup(session, settings):
    path = session.store.path
    name = session.world.name
    session.close()
    path.write_bytes(b"garbage" * 5000)
    again = Session.open(settings, path.parent)
    try:
        assert again.store.recovered and again.world.name == name
        assert list(path.parent.glob("damaged-*"))
        assert (again.world.ground == session.world.ground).all()
    finally:
        again.store.close()


def test_backups_rotate_and_are_complete(session):
    for _ in range(8):
        session.store.backup()
    backups = session.store.list_backups()
    assert len(backups) == 5
    db = sqlite3.connect(backups[0])
    assert db.execute("SELECT count(*) FROM layers").fetchone()[0] == 19
    db.close()


def test_one_world_cannot_be_opened_twice(session):
    with pytest.raises(WorldInUse):
        Store(session.store.folder)


def test_half_created_save_is_skipped(settings, tmp_path):
    Store(tmp_path / "broken").close()
    s = Session.latest(settings, tmp_path)
    assert s.store.folder.name != "broken"
    s.close()
    assert len(list_worlds(tmp_path)) == 2


def test_background_runner_advances_and_saves(session):
    session.settings.autosave_seconds = 0.3
    session.engine.set_speed(3600)
    t = session.engine.t
    session.start()
    time.sleep(1.2)
    session.runner.stop()
    assert session.engine.t - t > 1800
    assert session.store.get_state("engine")["t"] > t
