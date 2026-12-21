"""The background worker between minds and model: one question at a time, rate limited, never in anyone's way.

The engine lock is held only to pick a job and to apply an answer, never while the model is writing.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

from ..sim import clock
from ..sim.minds import Job, Rejected
from . import prompts
from .ollama import BadAnswer, Ollama, OllamaError

log = logging.getLogger(__name__)
ATTEMPTS = 2                     # per job
MAX_SPEED = 600.0                # faster than this, words would arrive long after the moment
TOKENS = {"talk": 700, "decide": 300, "digest": 140}
CACHE = 64
RELEASE = 60.0                   # seconds of rest after which the model leaves the graphics card


class Thinker(threading.Thread):
    def __init__(self, engine, client: Ollama, model: str = "", pause: float = 12.0):
        super().__init__(name="thinker", daemon=True)
        self.engine, self.client, self.wanted, self.pause = engine, client, model, pause
        self.model = ""                     # what is really in use
        self.status = "waking up"
        self._rested, self._loaded = 0.0, False
        self.hushed = ""                    # why no questions should be asked right now
        self.stats = {"asked": 0, "accepted": 0, "rejected": 0, "cached": 0, "errors": 0, "seconds": 0.0}
        self._cache: OrderedDict = OrderedDict()
        self._halt = threading.Event()
        self._wake = threading.Event()
        self._failures = 0
        self._switch = False
        self.on_choice = None               # called with the model the observer picked

    # ---- control ------------------------------------------------------------
    def next_model(self) -> None:
        """The observer asked for another installed model; the worker does the looking up."""
        self._switch = True
        self.status = "changing model"
        self._wake.set()

    def _change(self) -> None:
        self._switch, self._failures = False, 0
        try:
            models = self.client.models()
        except OllamaError:
            models = []
        if models:
            now = self.model or self.wanted
            self.wanted = models[(models.index(now) + 1) % len(models)] if now in models else models[0]
            if self.on_choice:
                self.on_choice(self.wanted)
        self.model = ""

    def stop(self) -> None:
        """Returns quickly even if the model is still writing; that answer is then dropped."""
        self._halt.set()
        self._wake.set()
        self.join(timeout=1.5)

    def line(self) -> str:
        return self.status if not self.model else f"{self.model}, {self.status}"

    def run(self) -> None:
        wait = 0.0
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            if self._halt.is_set():
                return
            try:
                wait = self.turn()
            except Exception:
                log.exception("thinker error")
                wait = 30.0

    # ---- one turn ---------------------------------------------------------------
    def turn(self) -> float:
        """Think about at most one thing. Returns how long to wait before the next."""
        if self._switch:
            self._change()
        if self.hushed:                     # Ollama then unloads the model by itself
            self.status = self.hushed
            self._rested = self._rested or time.perf_counter()
            if self._loaded and time.perf_counter() - self._rested > RELEASE:
                self._loaded = False
                try:
                    self.client.release(self.model)
                    log.info("gave the graphics memory of %s back", self.model)
                except (OllamaError, BadAnswer):
                    pass
            return 2.0
        self._rested = 0.0
        if not self.model:
            try:
                self.model = self.client.ready_model(self.wanted)
                log.info("thinking with %s", self.model)
            except OllamaError as exc:
                return self._trouble(str(exc))
        if self.engine.paused or self.engine.speed > MAX_SPEED:
            self.status = "quiet while time is paused" if self.engine.paused else "quiet at this speed"
            return 1.0
        with self.engine.lock:
            job = self.engine.minds.next_job(self.engine)
            if job is None:
                self.status = "at ease"
                return 2.0
            system, user, schema = prompts.build(self.engine, job)
            key = self._key(job)
        if key in self._cache and self._apply(job, self._cache[key]) is None:
            self._cache.move_to_end(key)
            self.stats["cached"] += 1
            return self.pause
        self.status = {"talk": "listening to a conversation", "decide": "weighing a choice", "digest": "remembering"}[job.kind]
        problem, busy = "", time.perf_counter()
        for attempt in range(ATTEMPTS):
            began = time.perf_counter()
            self.stats["asked"] += 1
            self._loaded = True
            try:
                hint = f"\nYour last answer was not usable: {problem}." if problem else ""
                answer = self.client.ask(self.model, system, user + hint, schema, max_tokens=TOKENS[job.kind],
                                         temperature=0.4 if job.kind == "digest" else 0.85)
            except OllamaError as exc:
                self._give_up(job)
                self.model = ""
                return self._trouble(str(exc))
            except BadAnswer as exc:
                problem = str(exc)
            else:
                problem = self._apply(job, answer)
                if problem is None:
                    self._keep(key, answer)
            finally:
                self.stats["seconds"] += time.perf_counter() - began
            self._failures = 0
            if self._halt.is_set() or problem is None:
                break
            self.stats["rejected"] += 1
            log.info("%s rejected (attempt %d): %s", job.kind, attempt + 1, problem)
        if problem is not None:
            self._give_up(job)
        self.status = "at ease"
        # A slow PC gets longer rests, so that thinking never takes more than a quarter of the time.
        return max(self.pause, 3 * min(60.0, time.perf_counter() - busy))

    def _apply(self, job: Job, answer: dict) -> str | None:
        """None on success, otherwise the reason it was refused."""
        with self.engine.lock:
            if self._halt.is_set():
                return "closing"
            try:
                self.engine.minds.apply(self.engine, job, answer, self.model)
            except Rejected as exc:
                return str(exc)
            self.engine.refresh()
            self.stats["accepted"] += 1
            return None

    def _give_up(self, job: Job) -> None:
        with self.engine.lock:
            self.engine.minds.abandon(self.engine, job)
            self.engine.refresh()

    def _trouble(self, message: str) -> float:
        self._failures += 1
        self.stats["errors"] += 1
        self.status = message
        if self._failures == 1:
            log.warning("no thinking for now: %s", message)
        return min(120.0, 5.0 * 2 ** (self._failures - 1))

    # ---- cache: the same person in the same situation decides the same ----------------
    def _key(self, job: Job):
        if job.kind != "decide":                 # talk must never repeat, digests happen once
            return None
        c = self.engine.minds.citizen(job.who[0])
        mind, w = self.engine.minds.mind(c.id), self.engine.weather.state
        lately = tuple(m.text for m in mind.memory.short if m.kind != "choice")
        return (self.model, c.id, round(c.food * 4), round(c.energy * 4), round(c.social * 4), w.description,
                clock.part_of_day(self.engine.t), job.info["options"], tuple(job.info["people"]), lately)

    def _keep(self, key, answer: dict) -> None:
        if key is not None:
            self._cache[key] = answer
            while len(self._cache) > CACHE:
                self._cache.popitem(last=False)
