"""Generations and history: birth, ageing, death, conserved inheritance, family tree, chronicle.

Pure simulation code: never imports rendering libraries and never calls an LLM.
Rules:
  - Nothing is scripted by date: births and deaths arise from age, health, food, and population cap.
  - Inheritance is strictly conserved: goods and buildings transfer to an heir, never duplicated.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..mind.memory import Memory
from ..mind.names import make_given_name
from ..mind.personality import TRAITS
from . import clock
from .citizens import (CLOTHES_PALETTE_COUNT, HAIR_PALETTE_COUNT,
                       SKIN_PALETTE_COUNT, Citizen)

STEP = clock.DAY                  # once per simulated day (keeps 100-year runs blazing fast)
MAX_CHRONICLE = 60
ADULT_MIN_YEARS = 19.0
ADULT_MAX_YEARS = 44.0
ELDER_MORTALITY_START = 72.0
HARD_MAX_AGE = 96.0


@dataclass(frozen=True)
class StoryEntry:
    t: float
    kind: str
    text: str

    def dump(self) -> dict:
        return {"t": self.t, "kind": self.kind, "text": self.text}

    @classmethod
    def load(cls, d: dict) -> "StoryEntry":
        return cls(float(d["t"]), str(d["kind"]), str(d["text"]))


@dataclass
class LineageNode:
    citizen_id: int
    name: str
    family: str
    parent_ids: tuple[int, ...] = ()
    born_day: int = 0
    died_day: int | None = None
    cause: str = ""
    generation: int = 1

    def dump(self) -> dict:
        return {
            "citizen_id": self.citizen_id,
            "name": self.name,
            "family": self.family,
            "parent_ids": list(self.parent_ids),
            "born_day": self.born_day,
            "died_day": self.died_day,
            "cause": self.cause,
            "generation": self.generation,
        }

    @classmethod
    def load(cls, d: dict) -> "LineageNode":
        return cls(
            citizen_id=int(d["citizen_id"]),
            name=str(d["name"]),
            family=str(d["family"]),
            parent_ids=tuple(int(i) for i in d.get("parent_ids", ())),
            born_day=int(d.get("born_day", 0)),
            died_day=int(d["died_day"]) if d.get("died_day") is not None else None,
            cause=str(d.get("cause", "")),
            generation=int(d.get("generation", 1)),
        )


@dataclass(frozen=True)
class HistoryView:
    """Immutable summary for the history & family-tree observer view."""
    births_total: int = 0
    deaths_total: int = 0
    max_generation: int = 1
    recent_stories: tuple[tuple[float, str, str], ...] = ()
    lineages: tuple[tuple[int, str, str, tuple[int, ...], int, int | None, int], ...] = ()


class GenerationsSystem:
    """Drives births, natural deaths, strict inheritance, family lineages, and collective memory."""

    name = "generations"
    period = STEP

    def __init__(self, world, seed: int):
        self.world = world
        self.rng = random.Random(seed ^ 0x6E1E4A71)
        self.lineages: dict[int, LineageNode] = {}
        self.chronicle: list[StoryEntry] = []
        self.pending_stories: list[StoryEntry] = []
        self.births_total = 0
        self.deaths_total = 0

    def _sync_founders(self, citizens: list[Citizen], today: int) -> None:
        for c in citizens:
            if c.id not in self.lineages:
                born_day = int(today - c.age_days)
                self.lineages[c.id] = LineageNode(
                    citizen_id=c.id,
                    name=c.name,
                    family=c.family,
                    parent_ids=(),
                    born_day=born_day,
                    died_day=None if c.alive else today,
                    cause="" if c.alive else "unknown",
                    generation=1,
                )

    def _note_story(self, t: float, kind: str, text: str) -> None:
        entry = StoryEntry(t, kind, text)
        self.chronicle.append(entry)
        self.pending_stories.append(entry)
        if len(self.chronicle) > MAX_CHRONICLE:
            self.chronicle = self.chronicle[-MAX_CHRONICLE:]

    def _choose_heir(self, deceased: Citizen, alive: list[Citizen]) -> Citizen | None:
        others = [c for c in alive if c.id != deceased.id]
        if not others:
            return None
        kin = [c for c in others if c.family == deceased.family]
        pool = kin or others
        # Prefer closest living relationship
        return max(pool, key=lambda c: deceased.relations.get(c.id, 0.0))

    def pass_away(
        self,
        deceased: Citizen,
        cause: str,
        t: float,
        engine,
    ) -> Citizen | None:
        """Mark a citizen deceased and transfer all goods/buildings strictly to an heir."""
        if not deceased.alive:
            return None
        today = clock.day_number(t)
        self._sync_founders(engine.citizens.citizens, today)
        deceased.alive = False
        self.deaths_total += 1

        node = self.lineages.get(deceased.id)
        if node is not None:
            node.died_day = today
            node.cause = cause

        alive = [c for c in engine.citizens.citizens if c.alive]
        heir = self._choose_heir(deceased, alive)

        # Strict conservation: transfer food, materials, and building ownership to heir
        if heir is not None:
            if deceased.carrying_food > 0.0:
                heir.carrying_food += deceased.carrying_food
                deceased.carrying_food = 0.0
            if hasattr(engine, "settlements"):
                st = engine.settlements
                dec_inv = st.stockpiles.pop(deceased.id, {})
                if dec_inv:
                    heir_inv = st.stockpiles.setdefault(heir.id, {})
                    for res, amt in dec_inv.items():
                        heir_inv[res] = heir_inv.get(res, 0.0) + amt
                for b in st.buildings:
                    if b.owner_id == deceased.id:
                        b.owner_id = heir.id
        else:
            deceased.carrying_food = 0.0

        age_y = int(deceased.age_days / clock.DAYS_PER_YEAR)
        text = f"{deceased.name} passed away at {age_y} ({cause.replace('_', ' ')})."
        if heir is not None:
            text += f" {heir.given} inherited what they left."
        self._note_story(t, "death", text)
        engine.record("generation", f"{deceased.name} died", text, 2)

        if hasattr(engine, "minds"):
            for c in alive:
                if c.family == deceased.family or c.relations.get(deceased.id, 0.0) > 0.3:
                    m = engine.minds.mind(c.id)
                    m.memory.add(Memory(t, f"I remember {deceased.name}, who passed away.", "loss", 4, [deceased.id]))
                    m.mood = "sad"
        return heir

    def give_birth(
        self,
        parent_a: Citizen,
        parent_b: Citizen,
        t: float,
        engine,
    ) -> Citizen:
        """Bring a new child into the world inheriting blended traits and family lineage."""
        today = clock.day_number(t)
        self._sync_founders(engine.citizens.citizens, today)

        fam = parent_a.family
        taken = {c.given for c in engine.citizens.citizens if c.alive}
        given = make_given_name(self.rng)
        for _ in range(30):
            cand = make_given_name(self.rng)
            if cand not in taken:
                given = cand
                break

        traits = {}
        for k in TRAITS:
            base = (parent_a.traits.get(k, 0.5) + parent_b.traits.get(k, 0.5)) * 0.5
            traits[k] = round(min(1.0, max(0.0, base + self.rng.gauss(0.0, 0.12))), 3)

        child_id = engine.citizens._next_id
        engine.citizens._next_id += 1
        child = Citizen(
            id=child_id,
            given=given,
            family=fam,
            x=parent_a.x,
            y=parent_a.y,
            home_x=parent_a.home_x,
            home_y=parent_a.home_y,
            age_days=0.0,
            traits=traits,
            cloth=self.rng.randrange(CLOTHES_PALETTE_COUNT),
            hair=self.rng.choice((parent_a.hair, parent_b.hair)),
            skin=self.rng.choice((parent_a.skin, parent_b.skin)),
            food=0.85,
            energy=0.95,
            social=0.80,
            health=1.0,
        )
        # Strong family ties
        for p in (parent_a, parent_b):
            child.relations[p.id] = 0.75
            p.relations[child.id] = 0.80
        engine.citizens.citizens.append(child)
        self.births_total += 1

        gen_a = self.lineages.get(parent_a.id, LineageNode(parent_a.id, parent_a.name, parent_a.family)).generation
        gen_b = self.lineages.get(parent_b.id, LineageNode(parent_b.id, parent_b.name, parent_b.family)).generation
        self.lineages[child.id] = LineageNode(
            citizen_id=child.id,
            name=child.name,
            family=child.family,
            parent_ids=(parent_a.id, parent_b.id),
            born_day=today,
            died_day=None,
            cause="",
            generation=max(gen_a, gen_b) + 1,
        )

        text = f"{child.name} was born to {parent_a.given} and {parent_b.given}."
        self._note_story(t, "birth", text)
        engine.record("generation", f"{child.name} was born", text, 2)

        if hasattr(engine, "minds"):
            for p in (parent_a, parent_b):
                m = engine.minds.mind(p.id)
                m.memory.add(Memory(t, f"I welcomed our child {child.given} into the world.", "birth", 5, [child.id]))
                m.mood = "cheerful"
        return child

    # ---- daily step ----------------------------------------------------------
    def step(self, engine, t: float) -> None:
        today = clock.day_number(t)
        all_citizens = engine.citizens.citizens
        self._sync_founders(all_citizens, today)
        alive = [c for c in all_citizens if c.alive]
        if not alive:
            return

        # 1. Health & natural mortality check
        for c in list(alive):
            if c.food <= 0.01:
                c.health = max(0.0, c.health - 0.08)
            else:
                c.health = min(1.0, c.health + 0.02)
            years = c.age_days / clock.DAYS_PER_YEAR
            if c.health <= 0.0:
                self.pass_away(c, "starvation", t, engine)
            elif years >= HARD_MAX_AGE:
                self.pass_away(c, "old_age", t, engine)
            elif years >= ELDER_MORTALITY_START:
                chance = 0.002 + (years - ELDER_MORTALITY_START) * 0.0012
                if self.rng.random() < chance:
                    self.pass_away(c, "old_age", t, engine)

        # 2. Natural birth check (gentle, bounded by settlement carrying capacity)
        alive = [c for c in all_citizens if c.alive]
        n_towns = len(engine.settlements.settlements) if hasattr(engine, "settlements") else 0
        pop_cap = max(24, n_towns * 16 + 18)
        if len(alive) < pop_cap:
            eligible = [
                c for c in alive
                if ADULT_MIN_YEARS <= c.age_days / clock.DAYS_PER_YEAR <= ADULT_MAX_YEARS
                and c.food > 0.55 and c.health > 0.7
            ]
            if len(eligible) >= 2 and self.rng.random() < 0.012:
                pa, pb = self.rng.sample(eligible, 2)
                if pa.family != pb.family or len(alive) < 6:
                    self.give_birth(pa, pb, t, engine)

    # ---- views & persistence -------------------------------------------------
    def take_pending_stories(self) -> list[StoryEntry]:
        out, self.pending_stories = self.pending_stories, []
        return out

    def history_view(self) -> HistoryView:
        max_gen = max((n.generation for n in self.lineages.values()), default=1)
        stories = tuple((s.t, s.kind, s.text) for s in self.chronicle[-12:])
        nodes = tuple(
            (n.citizen_id, n.name, n.family, n.parent_ids, n.born_day, n.died_day, n.generation)
            for n in sorted(self.lineages.values(), key=lambda x: (-x.generation, x.born_day, x.citizen_id))[:12]
        )
        return HistoryView(
            births_total=self.births_total,
            deaths_total=self.deaths_total,
            max_generation=max_gen,
            recent_stories=stories,
            lineages=nodes,
        )

    def dump(self) -> dict:
        ver, internal, gauss = self.rng.getstate()
        return {
            "rng": [ver, list(internal), gauss],
            "births_total": self.births_total,
            "deaths_total": self.deaths_total,
            "lineages": {str(k): v.dump() for k, v in sorted(self.lineages.items())},
            "chronicle": [s.dump() for s in self.chronicle],
        }

    def load(self, data: dict) -> None:
        if "rng" in data:
            ver, internal, gauss = data["rng"]
            self.rng.setstate((ver, tuple(internal), gauss))
        self.births_total = int(data.get("births_total", 0))
        self.deaths_total = int(data.get("deaths_total", 0))
        self.lineages = {int(k): LineageNode.load(v) for k, v in data.get("lineages", {}).items()}
        self.chronicle = [StoryEntry.load(s) for s in data.get("chronicle", ())]
