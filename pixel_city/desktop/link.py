"""The link between the process that owns the world and the processes that draw it.

A drawing process gets a copy of the land once, then asks for news a few times per second: the newest Snapshot and
the chunks that changed. It can crash, freeze or be killed without any effect on the world.

A local named pipe carries it. Both ends prove that they know the key in `host.json`, which is new for every start.
"""
from __future__ import annotations

import json
import logging
import os
import pickle
import secrets
import threading
import time
from dataclasses import dataclass
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Connection, Listener
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ..world.world import CHUNK, World

log = logging.getLogger(__name__)
NOTE = "host.json"
LOST = (EOFError, OSError, AuthenticationError)


@dataclass
class Guest:
    """One drawing process, as the owner of the world sees it."""
    role: str
    pid: int
    seen: bool = True                     # can anybody see its picture?
    leave: bool = False                   # asked to close


class LinkServer:
    def __init__(self, session, root: Path, on_command=None):
        self.session, self.root, self.on_command = session, root, on_command or (lambda name, value: None)
        self.guests: list[Guest] = []
        self.key = secrets.token_bytes(32)
        self.address = rf"\\.\pipe\pixel-city-{os.getpid()}-{secrets.token_hex(4)}"
        self._listener = Listener(self.address, "AF_PIPE", authkey=self.key)
        self._open, self.dark = True, False           # dark: the screen is switched off
        self._packed = (None, b"")
        note = root / NOTE
        note.with_suffix(".tmp").write_text(json.dumps(
            {"pid": os.getpid(), "address": self.address, "key": self.key.hex()}), "utf-8")
        os.replace(note.with_suffix(".tmp"), note)
        threading.Thread(target=self._accept, name="link", daemon=True).start()

    def _accept(self) -> None:
        while self._open:
            try:
                connection = self._listener.accept()
            except LOST:                           # a stranger, or somebody who hung up at once
                time.sleep(0.05)
                continue
            if self._open:
                threading.Thread(target=self._serve, args=(connection,), name="link-guest", daemon=True).start()

    def _serve(self, connection: Connection) -> None:
        guest = None
        try:
            with connection:
                role, pid = connection.recv()
                guest = Guest(str(role), int(pid))
                self.guests.append(guest)
                log.info("%s joined (process %d)", guest.role, guest.pid)
                world = self.session.world
                with self.session.engine.lock:
                    known = world.chunk_version.copy()
                    hello = pickle.dumps((world.name, world.seed, world.size, world.layers, known,
                                          self.session.engine.citizens.anchor), 5)
                connection.send_bytes(hello)
                while True:
                    guest.seen, commands = connection.recv()
                    for name, value in commands:
                        self.obey(name, value)
                    connection.send_bytes(self.news(known, guest))
        except LOST:
            pass
        except Exception:
            log.exception("a drawing process was dropped")
        finally:
            if guest in self.guests:
                self.guests.remove(guest)
                log.info("%s left (process %d)", guest.role, guest.pid)

    def obey(self, name: str, value) -> None:
        """Only what an observer may do: the pace of time, the model, and the wallpaper itself."""
        engine, thinker = self.session.engine, self.session.thinker
        if name == "speed":
            engine.set_speed(float(value))
        elif name == "pause":
            engine.set_paused(bool(value))
        elif name == "model":
            if thinker:
                thinker.next_model()
        else:
            self.on_command(name, value)

    def news(self, known: np.ndarray, guest: Guest) -> bytes:
        world, thinker = self.session.world, self.session.thinker
        patches = []
        if (known != world.chunk_version).any():
            with self.session.engine.lock:
                for cy, cx in np.argwhere(known != world.chunk_version):
                    part = np.s_[cy * CHUNK:(cy + 1) * CHUNK, cx * CHUNK:(cx + 1) * CHUNK]
                    patches.append((int(cy), int(cx), int(world.chunk_version[cy, cx]),
                                    {n: a[part].copy() for n, a in world.layers.items()}))
                known[:] = world.chunk_version
        snapshot = self.session.engine.snapshot
        if self._packed[0] is not snapshot:
            self._packed = (snapshot, pickle.dumps(snapshot, 5))
        minds = (thinker.line(), thinker.model, dict(thinker.stats)) if thinker else None
        return pickle.dumps((self._packed[1], patches, minds, guest.leave, self.dark), 5)

    @property
    def seen(self) -> bool:
        return any(g.seen for g in list(self.guests))

    def dismiss(self, role: str | None = None) -> None:
        for g in list(self.guests):
            g.leave = g.leave or role in (None, g.role)

    def close(self) -> None:
        self._open = False
        (self.root / NOTE).unlink(missing_ok=True)
        try:
            Client(self.address, "AF_PIPE", authkey=self.key).close()       # wakes the waiting accept()
        except LOST:
            pass
        self._listener.close()


class _RemoteEngine:
    """Looks like an Engine to the viewer, but only passes wishes on."""

    def __init__(self, link: "RemoteSession", anchor):
        self._link, self.snapshot = link, None
        self.citizens = SimpleNamespace(anchor=anchor)

    @property
    def paused(self) -> bool:
        return self.snapshot.paused

    def set_speed(self, speed: float) -> None:
        self._link.ask("speed", speed)

    def set_paused(self, paused: bool) -> None:
        self._link.ask("pause", paused)


class RemoteSession:
    """Has the parts of a Session that a viewer uses; the world itself lives in another process."""

    def __init__(self, note: Path, role: str):
        found = json.loads(note.read_text("utf-8"))
        self._connection = Client(found["address"], "AF_PIPE", authkey=bytes.fromhex(found["key"]))
        self._connection.send((role, os.getpid()))
        name, seed, size, layers, versions, anchor = pickle.loads(self._connection.recv_bytes())
        self.world = World(name, seed, size, layers, {})
        self.world.chunk_version[:] = versions
        self.engine, self.thinker = _RemoteEngine(self, anchor), None
        self.seen, self.lost, self.dark = True, False, False
        self._wishes: list[tuple[str, object]] = []
        self._wake = threading.Event()
        self._update()
        threading.Thread(target=self._listen, name="news", daemon=True).start()

    @classmethod
    def join(cls, root: Path, role: str) -> "RemoteSession | None":
        """None when no other process is running a world here."""
        try:
            return cls(root / NOTE, role)
        except (*LOST, ValueError, KeyError) as exc:
            log.debug("no running world to join: %s", exc)
            return None

    def ask(self, name: str, value=None) -> None:
        self._wishes.append((name, value))
        self._wake.set()

    def _update(self) -> None:
        wishes, self._wishes = self._wishes, []
        self._connection.send((self.seen, wishes))
        snapshot, patches, minds, leave, self.dark = pickle.loads(self._connection.recv_bytes())
        for cy, cx, version, layers in patches:
            part = np.s_[cy * CHUNK:(cy + 1) * CHUNK, cx * CHUNK:(cx + 1) * CHUNK]
            for name, values in layers.items():
                self.world.layers[name][part] = values
            self.world.chunk_version[cy, cx] = version          # last: the renderer looks at this first
        self.engine.snapshot = pickle.loads(snapshot)
        if minds:
            line, model, stats = minds
            self.thinker = SimpleNamespace(line=lambda: line, model=model, stats=stats,
                                           next_model=lambda: self.ask("model"))
        self.lost = self.lost or leave

    def _listen(self) -> None:
        while not self.lost:
            # As often as the simulation makes news; hardly ever while nobody is looking.
            self._wake.wait(1.0 if not self.seen else 0.05 if self.engine.snapshot.speed > 30 else 0.2)
            self._wake.clear()
            try:
                self._update()
            except LOST:
                self.lost = True

    def close(self) -> None:
        self.lost = True
        self._wake.set()
        self._connection.close()
