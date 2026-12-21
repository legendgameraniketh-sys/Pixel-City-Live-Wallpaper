"""Phase 9: crash recovery, light saves, resting model, sleep, installer."""
import time
from types import SimpleNamespace

import pytest

from pixel_city.ai.thinker import RELEASE, Thinker
from pixel_city.desktop import autostart, keeper, shortcuts
from pixel_city.desktop.link import LinkServer, RemoteSession
from pixel_city.persistence.store import Store
from pixel_city.sim import engine as engine_module
from pixel_city.sim.civilization import TradeRecord
from pixel_city.sim.clock import DAY
from pixel_city.sim.engine import Runner
from pixel_city.sim.pathfinding import find_path, nav


# ---- the keeper -----------------------------------------------------------------
def test_keeper_restarts_a_crashed_host_and_opens_the_same_world():
    codes, seen = iter([1, 0xC0000005, 0]), []

    def run(arguments):
        seen.append(arguments)
        return next(codes)
    assert keeper.keep(["--wallpaper", "--new", "--seed", "12", "--saves", "x"], run, lambda s: None) == 0
    assert seen == [["--wallpaper", "--new", "--seed", "12", "--saves", "x"]] + [["--wallpaper", "--saves", "x"]] * 2


def test_keeper_stops_after_too_many_crashes_but_forgets_old_ones():
    clock, runs = [0.0], []

    def now():
        return clock[0]
    assert keeper.keep([], lambda a: runs.append(1) or keeper.CRASHED, lambda s: None, now) == keeper.CRASHED
    assert len(runs) == keeper.LIMIT
    runs.clear()

    def rare(arguments):
        clock[0] += 400
        runs.append(1)
        return 1 if len(runs) < 20 else 0
    assert keeper.keep([], rare, lambda s: None, now) == 0


@pytest.mark.parametrize("code", [keeper.FINE, keeper.WRONG_WORDS, keeper.GIVE_UP])
def test_keeper_respects_a_proper_end(code):
    runs = []
    assert keeper.keep([], lambda a: runs.append(1) or code, None) == code and len(runs) == 1


# ---- saves ------------------------------------------------------------------------
def test_unchanged_tables_are_not_written_again(session):
    session.save()
    statements = []
    session.store.db.set_trace_callback(statements.append)
    session.save()
    session.store.db.set_trace_callback(None)
    assert not any("DELETE FROM citizens" in s for s in statements)
    session.engine.advance(3600)
    session.save()
    row = session.store.db.execute("SELECT x, food FROM citizens WHERE id=?", (session.engine.citizens.citizens[0].id,))
    c = session.engine.citizens.citizens[0]
    assert row.fetchone() == (c.x, c.food)


def test_a_failed_save_loses_nothing(session, monkeypatch):
    session.save()
    session.engine.civilization.pending_trades.append(TradeRecord(1.0, 1, 2, "wood", .5, "food", .5))
    before = session.store.db.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    monkeypatch.setattr(session.engine.generations, "take_pending_stories", lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        session.save()
    monkeypatch.undo()
    session.save()
    assert session.store.db.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == before + 1


def test_old_trades_are_thinned_out(session, tmp_path, monkeypatch):
    session.store.db.executemany("INSERT INTO trades (t,a_id,b_id,give_res,give_amt,recv_res,recv_amt) "
                                 "VALUES (?,1,2,'wood',1,'food',1)", [(i,) for i in range(50)])
    session.store.close()
    monkeypatch.setattr("pixel_city.persistence.store.KEEP_TRADES", 10)
    again = Store(session.store.folder)
    assert [r[0] for r in again.db.execute("SELECT t FROM trades ORDER BY id")] == list(range(40, 50))
    again.close()


# ---- time ---------------------------------------------------------------------------
def test_the_world_catches_up_after_the_computer_slept(session, monkeypatch):
    clock = [time.perf_counter()]
    monkeypatch.setattr(engine_module.time, "perf_counter", lambda: clock[0])
    runner, before = Runner(session.engine, lambda: None), session.engine.t
    runner.start()
    time.sleep(0.4)
    clock[0] += 2 * 3600
    for _ in range(100):
        time.sleep(0.05)
        if session.engine.t > before + 7000:
            break
    runner.stop()
    assert session.engine.t - before == pytest.approx(7200, abs=5)


def test_a_paused_world_is_saved_once(session):
    saves = []
    session.engine.set_paused(True)
    runner = Runner(session.engine, lambda: saves.append(1), autosave=0.1)
    runner.start()
    time.sleep(1.5)
    runner.stop()
    assert len(saves) == 1


def test_an_old_world_stays_quick(session):
    session.engine.advance(20 * DAY)
    began = time.perf_counter()
    session.engine.advance(5 * DAY)
    assert (time.perf_counter() - began) / 5 < 2.0              # about 0.2 s on the development PC


def test_a_hopeless_way_is_only_searched_once(session):
    world, c = session.world, session.engine.citizens.citizens[0]
    start = int(c.x), int(c.y)
    far = next((x, y) for y in range(world.size) for x in range(world.size)
               if abs(x - start[0]) + abs(y - start[1]) > 20 and nav(world).connected(start, (x, y)))
    assert find_path(world, start, far, max_nodes=5) == []
    assert (start, far, 5) in world.nav.hopeless
    assert find_path(world, start, far, max_nodes=5000)          # a longer search is another question


# ---- the model ----------------------------------------------------------------------
def test_a_resting_model_gives_its_memory_back_once(session, monkeypatch):
    freed = []
    thinker = Thinker(session.engine, SimpleNamespace(release=freed.append))
    thinker.model, thinker._loaded, thinker.hushed = "gemma3:4b", True, "resting"
    thinker.turn()
    assert freed == []                                           # a short rest is not worth it
    thinker._rested -= RELEASE + 1
    thinker.turn(), thinker.turn()
    assert freed == ["gemma3:4b"]


# ---- desktop --------------------------------------------------------------------------
def test_pictures_learn_that_the_screen_is_off(session, tmp_path):
    server = LinkServer(session, tmp_path)
    remote = RemoteSession.join(tmp_path, "wallpaper")
    assert not remote.dark
    server.dark = True
    for _ in range(100):
        time.sleep(0.03)
        if remote.dark:
            break
    assert remote.dark
    remote.close(), server.close()


def test_start_menu_entries_come_and_go(tmp_path):
    links = shortcuts.install(tmp_path)
    assert len(links) == 2 and all(p.stat().st_size > 100 for p in links)
    shortcuts.uninstall(tmp_path, "PixelCityTestInstall")
    assert not list(tmp_path.iterdir())
    assert autostart._read(autostart.RUN, "PixelCityTestInstall") is None


def test_a_real_quit_ends_with_zero_through_the_keeper(tmp_path):
    """Real processes, started without any console, as by a double-click."""
    import subprocess
    import sys
    from pathlib import Path

    from pixel_city.config import ROOT
    quiet = Path(sys.executable).with_name("pythonw.exe")
    code = subprocess.call([str(quiet), "-m", "pixel_city", "--wallpaper", "--hidden", "--no-ai", "--size", "small",
                            "--seconds", "1", "--saves", str(tmp_path)], cwd=ROOT, creationflags=0x08000000, timeout=60)
    assert code == 0
    assert len(list(tmp_path.glob("*/world.db"))) == 1
