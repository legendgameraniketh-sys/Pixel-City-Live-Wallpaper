"""One SQLite file per world, with migrations, rotating backups and automatic recovery."""
from __future__ import annotations

import json
import logging
import msvcrt
import re
import sqlite3
import threading
import time
import zlib
from pathlib import Path

import numpy as np

from ..world.defs import RESOURCES
from ..world.world import LAYERS, World

log = logging.getLogger(__name__)
KEEP_BACKUPS = 5
KEEP_TRADES = 20_000

# Append only. Entry N upgrades a database from version N to N+1.
MIGRATIONS = [
    """
    CREATE TABLE world (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT NOT NULL,
                        seed INTEGER NOT NULL, size INTEGER NOT NULL, created REAL NOT NULL);
    CREATE TABLE layers (name TEXT PRIMARY KEY, dtype TEXT NOT NULL, data BLOB NOT NULL);
    CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE history (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL,
                          title TEXT NOT NULL, detail TEXT NOT NULL, importance INTEGER NOT NULL);
    CREATE INDEX history_time ON history (t);
    CREATE INDEX history_kind ON history (kind, importance);
    """,
    """
    CREATE TABLE citizens (
        id INTEGER PRIMARY KEY,
        given TEXT NOT NULL,
        family TEXT NOT NULL,
        x REAL NOT NULL,
        y REAL NOT NULL,
        home_x INTEGER NOT NULL,
        home_y INTEGER NOT NULL,
        age_days REAL NOT NULL,
        traits TEXT NOT NULL,
        cloth INTEGER NOT NULL,
        hair INTEGER NOT NULL,
        skin INTEGER NOT NULL,
        food REAL NOT NULL,
        energy REAL NOT NULL,
        social REAL NOT NULL,
        health REAL NOT NULL,
        carrying_food REAL NOT NULL,
        activity TEXT NOT NULL,
        alive INTEGER NOT NULL
    );
    CREATE INDEX citizens_alive ON citizens (alive);
    CREATE INDEX citizens_family ON citizens (family);
    CREATE TABLE relationships (
        a_id INTEGER NOT NULL,
        b_id INTEGER NOT NULL,
        score REAL NOT NULL,
        PRIMARY KEY (a_id, b_id)
    );
    """,
    """
    CREATE TABLE conversations (id INTEGER PRIMARY KEY, t REAL NOT NULL, a_id INTEGER NOT NULL, b_id INTEGER NOT NULL,
                                kind TEXT NOT NULL, topic TEXT NOT NULL, lines TEXT NOT NULL, model TEXT NOT NULL);
    CREATE INDEX conversations_time ON conversations (t);
    CREATE INDEX conversations_a ON conversations (a_id, t);
    CREATE INDEX conversations_b ON conversations (b_id, t);
    CREATE TABLE thoughts (id INTEGER PRIMARY KEY, t REAL NOT NULL, citizen_id INTEGER NOT NULL, action TEXT NOT NULL,
                           wish TEXT NOT NULL, goal TEXT NOT NULL, reason TEXT NOT NULL, model TEXT NOT NULL);
    CREATE INDEX thoughts_citizen ON thoughts (citizen_id, t);
    """,
    """
    CREATE TABLE buildings (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        x INTEGER NOT NULL,
        y INTEGER NOT NULL,
        material TEXT NOT NULL,
        progress REAL NOT NULL,
        owner_id INTEGER,
        crop REAL NOT NULL,
        created_t REAL NOT NULL,
        finished_t REAL
    );
    CREATE INDEX buildings_kind ON buildings (kind);
    CREATE INDEX buildings_pos ON buildings (x, y);
    CREATE TABLE roads (
        x INTEGER NOT NULL,
        y INTEGER NOT NULL,
        traffic REAL NOT NULL,
        PRIMARY KEY (x, y)
    );
    CREATE TABLE settlements (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        center_x REAL NOT NULL,
        center_y REAL NOT NULL,
        buildings_count INTEGER NOT NULL,
        population INTEGER NOT NULL
    );
    """,
    """
    CREATE TABLE cultures (
        settlement_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        style INTEGER NOT NULL,
        government TEXT NOT NULL,
        leader_id INTEGER,
        leader_name TEXT NOT NULL,
        radius REAL NOT NULL,
        values_json TEXT NOT NULL,
        customs_json TEXT NOT NULL,
        laws_json TEXT NOT NULL
    );
    CREATE TABLE professions (
        citizen_id INTEGER PRIMARY KEY,
        role TEXT NOT NULL
    );
    CREATE TABLE trades (
        id INTEGER PRIMARY KEY,
        t REAL NOT NULL,
        a_id INTEGER NOT NULL,
        b_id INTEGER NOT NULL,
        give_res TEXT NOT NULL,
        give_amt REAL NOT NULL,
        recv_res TEXT NOT NULL,
        recv_amt REAL NOT NULL
    );
    CREATE INDEX trades_time ON trades (t);
    """,
    """
    CREATE TABLE lineage (
        citizen_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        family TEXT NOT NULL,
        parent_a INTEGER,
        parent_b INTEGER,
        born_day INTEGER NOT NULL,
        died_day INTEGER,
        cause TEXT NOT NULL,
        generation INTEGER NOT NULL
    );
    CREATE INDEX lineage_family ON lineage (family);
    CREATE INDEX lineage_generation ON lineage (generation);
    CREATE TABLE chronicle (
        id INTEGER PRIMARY KEY,
        t REAL NOT NULL,
        kind TEXT NOT NULL,
        text TEXT NOT NULL
    );
    CREATE INDEX chronicle_time ON chronicle (t);
    """,
]


class WorldInUse(RuntimeError):
    pass


class Store:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "world.db"
        self.backups = self.folder / "backups"
        self.lock = threading.RLock()
        self._written: dict[str, list[tuple]] = {}
        self._guard = open(self.folder / "lock", "a+b")
        try:
            self._guard.seek(0)
            msvcrt.locking(self._guard.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self._guard.close()
            raise WorldInUse(f"{self.folder.name} is already open in another window") from None
        try:
            self.recovered = self._recover_if_damaged()
            self.db = self._connect(self.path)
            self._migrate()
            self._tidy()
        except BaseException:
            self._release()
            raise

    # ---- opening -----------------------------------------------------------
    @staticmethod
    def _connect(path) -> sqlite3.Connection:
        db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _healthy(path) -> bool:
        db = None
        try:
            db = sqlite3.connect(path)
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.DatabaseError:
            return False
        finally:
            if db:
                db.close()

    def _recover_if_damaged(self) -> bool:
        if self.path.exists() and self._healthy(self.path):
            return False
        good = next((b for b in self.list_backups() if self._healthy(b)), None)
        if not self.path.exists() and good is None:
            return False
        if good is None:
            raise RuntimeError(f"{self.path} is damaged and there is no usable backup. It was left untouched.")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):      # keep the evidence; never delete it
            p = Path(str(self.path) + suffix)
            if p.exists():
                p.replace(self.folder / f"damaged-{stamp}.db{suffix}")
        src, dst = sqlite3.connect(good), sqlite3.connect(self.path)
        src.backup(dst)
        src.close(), dst.close()
        log.error("world database was damaged; restored %s", good.name)
        return True

    def _migrate(self):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("this world was saved by a newer version of PIXEL CITY")
        if 0 < version < len(MIGRATIONS):
            self.backup("before-migration")
        for v in range(version, len(MIGRATIONS)):
            self.db.executescript(f"BEGIN;{MIGRATIONS[v]};PRAGMA user_version={v + 1};COMMIT;")

    def _tidy(self) -> None:
        """Every little trade is noted, but only the last ones are worth keeping for a hundred years."""
        self.db.execute("DELETE FROM trades WHERE id <= (SELECT MAX(id) FROM trades) - ?", (KEEP_TRADES,))

    # ---- saving --------------------------------------------------------------
    def exists(self) -> bool:
        return self.db.execute("SELECT 1 FROM world").fetchone() is not None

    def save(self, world: World, engine, full: bool = False) -> None:
        """Atomic: either the whole moment is stored or the previous save stays intact."""
        with self.lock, engine.lock:
            names = [*LAYERS, *("res_" + r for r in RESOURCES)] if full else sorted(world.dirty)
            events, state = engine.take_events(), engine.dump()
            said, engine.minds.outbox = engine.minds.outbox, []
            new_trades, new_stories = [], []
            try:
                self.db.execute("BEGIN IMMEDIATE")
                if full:
                    self.db.execute("INSERT OR IGNORE INTO world VALUES (1,?,?,?,?)",
                                    (world.name, world.seed, world.size, time.time()))
                for n in names:
                    a = world.resources[n[4:]] if n.startswith("res_") else world.layers[n]
                    self.db.execute("INSERT OR REPLACE INTO layers VALUES (?,?,?)",
                                    (n, a.dtype.str, zlib.compress(a.tobytes(), 4)))
                self.db.executemany("INSERT OR REPLACE INTO state VALUES (?,?)",
                                    [("engine", json.dumps(state)), ("saved_at", json.dumps(time.time()))])
                self.db.executemany(
                    "INSERT INTO history (t,kind,title,detail,importance) VALUES (?,?,?,?,?)",
                    [(e.t, e.kind, e.title, e.detail, e.importance) for e in events])
                if hasattr(engine, "citizens"):
                    cs = engine.citizens.citizens
                    self._replace(
                        "citizens",
                        [(c.id, c.given, c.family, c.x, c.y, c.home_x, c.home_y, c.age_days,
                          json.dumps(c.traits), c.cloth, c.hair, c.skin, c.food, c.energy,
                          c.social, c.health, c.carrying_food, c.activity, int(c.alive))
                         for c in cs])
                    rels = []
                    for c in cs:
                        for other_id, score in c.relations.items():
                            if c.id < other_id:
                                rels.append((c.id, other_id, score))
                    self._replace("relationships", rels)
                self.db.executemany(
                    "INSERT INTO conversations (t,a_id,b_id,kind,topic,lines,model) VALUES (?,?,?,?,?,?,?)",
                    [(t, a, b, kind, topic, json.dumps(lines), model)
                     for tag, t, a, b, kind, topic, lines, model in (r for r in said if r[0] == "talk")])
                self.db.executemany(
                    "INSERT INTO thoughts (t,citizen_id,action,wish,goal,reason,model) VALUES (?,?,?,?,?,?,?)",
                    [r[1:] for r in said if r[0] == "thought"])
                if hasattr(engine, "settlements"):
                    st = engine.settlements
                    self._replace(
                        "buildings",
                        [(b.id, b.kind, b.x, b.y, b.material, b.progress,
                          b.owner_id, b.crop, b.created_t, b.finished_t)
                         for b in st.buildings])
                    self._replace(
                        "roads",
                        [(x, y, st.traffic.get((x, y), 0.0)) for x, y in sorted(st.roads)])
                    self._replace(
                        "settlements",
                        [(s.id, s.name, s.center_x, s.center_y, len(s.building_ids), s.population)
                         for s in st.settlements])
                if hasattr(engine, "civilization"):
                    civ = engine.civilization
                    self._replace(
                        "cultures",
                        [(p.settlement_id, p.name, p.style, p.government, p.leader_id,
                          p.leader_name, p.radius, json.dumps(p.values),
                          json.dumps(p.customs), json.dumps(p.laws))
                         for p in civ.polities.values()])
                    self._replace(
                        "professions",
                        list(civ.professions.items()))
                    new_trades = civ.take_pending_trades()
                    if new_trades:
                        self.db.executemany(
                            "INSERT INTO trades (t,a_id,b_id,give_res,give_amt,recv_res,recv_amt) "
                            "VALUES (?,?,?,?,?,?,?)",
                            [(tr.t, tr.a_id, tr.b_id, tr.give_res, tr.give_amt, tr.recv_res, tr.recv_amt)
                             for tr in new_trades])
                if hasattr(engine, "generations"):
                    gen = engine.generations
                    self._replace(
                        "lineage",
                        [(n.citizen_id, n.name, n.family,
                          n.parent_ids[0] if len(n.parent_ids) > 0 else None,
                          n.parent_ids[1] if len(n.parent_ids) > 1 else None,
                          n.born_day, n.died_day, n.cause, n.generation)
                         for n in gen.lineages.values()])
                    new_stories = gen.take_pending_stories()
                    if new_stories:
                        self.db.executemany(
                            "INSERT INTO chronicle (t,kind,text) VALUES (?,?,?)",
                            [(s.t, s.kind, s.text) for s in new_stories])
                self.db.execute("COMMIT")
                world.dirty.clear()
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                self._written.clear()
                engine.restore_events(events)
                engine.minds.outbox = said + engine.minds.outbox
                if new_trades:
                    engine.civilization.pending_trades = new_trades + engine.civilization.pending_trades
                if new_stories:
                    engine.generations.pending_stories = new_stories + engine.generations.pending_stories
                raise

    def _replace(self, table: str, rows: list[tuple]) -> None:
        """Makes a table hold exactly these rows. Does nothing if they are the ones written last time."""
        if self._written.get(table) == rows:
            return
        self.db.execute(f"DELETE FROM {table}")
        if rows:
            self.db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
        self._written[table] = rows

    # ---- loading ---------------------------------------------------------------
    def load_world(self) -> World:
        name, seed, size = self.db.execute("SELECT name, seed, size FROM world").fetchone()
        layers, resources = {}, {}
        for key, dtype, blob in self.db.execute("SELECT name, dtype, data FROM layers"):
            a = np.frombuffer(zlib.decompress(blob), dtype).reshape(size, size).copy()
            if key.startswith("res_"):
                resources[key[4:]] = a
            else:
                layers[key] = a
        world = World(name, seed, size, layers, resources)
        world.validate()
        return world

    def get_state(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def history(self, limit: int = 100, min_importance: int = 1) -> list[tuple]:
        with self.lock:
            return self.db.execute(
                "SELECT t,kind,title,detail,importance FROM history WHERE importance>=? "
                "ORDER BY t DESC, id DESC LIMIT ?", (min_importance, limit)).fetchall()

    def conversations(self, limit: int = 50) -> list[tuple]:
        """Newest first: t, a_id, b_id, kind, topic, [[name, line], ...]."""
        with self.lock:
            rows = self.db.execute("SELECT t,a_id,b_id,kind,topic,lines FROM conversations "
                                   "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [(*r[:5], json.loads(r[5])) for r in rows]

    def citizen_rows(self, alive_only: bool = True) -> list[tuple]:
        with self.lock:
            sql = ("SELECT id,given,family,x,y,age_days,food,energy,social,activity,alive "
                   "FROM citizens")
            if alive_only:
                sql += " WHERE alive=1"
            return self.db.execute(sql + " ORDER BY id").fetchall()

    def building_rows(self) -> list[tuple]:
        with self.lock:
            return self.db.execute(
                "SELECT id,kind,x,y,material,progress,owner_id,crop,finished_t "
                "FROM buildings ORDER BY id").fetchall()

    def trade_rows(self, limit: int = 50) -> list[tuple]:
        with self.lock:
            return self.db.execute(
                "SELECT t,a_id,b_id,give_res,give_amt,recv_res,recv_amt "
                "FROM trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def lineage_rows(self) -> list[tuple]:
        with self.lock:
            return self.db.execute(
                "SELECT citizen_id,name,family,parent_a,parent_b,born_day,died_day,cause,generation "
                "FROM lineage ORDER BY generation DESC, citizen_id").fetchall()

    def chronicle_rows(self, limit: int = 50) -> list[tuple]:
        with self.lock:
            return self.db.execute(
                "SELECT t,kind,text FROM chronicle ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    # ---- backups -----------------------------------------------------------------
    def list_backups(self) -> list[Path]:
        return sorted(self.backups.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)

    def backup(self, tag: str = "auto") -> Path:
        self.backups.mkdir(exist_ok=True)
        path = self.backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}-{tag}.db"
        tmp = path.with_suffix(".part")
        with self.lock:
            dst = sqlite3.connect(tmp)
            self.db.backup(dst)
            dst.close()
        tmp.replace(path)
        for old in [b for b in self.list_backups() if b.stem.endswith("-auto")][KEEP_BACKUPS:]:
            old.unlink()
        return path

    def _release(self):
        if not self._guard.closed:
            self._guard.seek(0)
            msvcrt.locking(self._guard.fileno(), msvcrt.LK_UNLCK, 1)
            self._guard.close()

    def close(self) -> None:
        with self.lock:
            try:
                self.db.execute("PRAGMA optimize")
            except sqlite3.Error:                     # already closed, or the disk is full: closing matters more
                pass
            self.db.close()
            self._release()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "world"


def list_worlds(root: Path) -> list[Path]:
    """World folders, most recently saved first."""
    found = [p for p in root.glob("*/") if (p / "world.db").exists() or any(p.glob("backups/*.db"))]

    def stamp(p):
        files = [f for f in (p / "world.db", p / "world.db-wal") if f.exists()]
        return max((f.stat().st_mtime for f in files), default=0)
    return sorted(found, key=stamp, reverse=True)
