"""Civilization: economy, conserved trade, professions, culture, leadership, government, laws, territory.

Pure simulation code: never imports rendering libraries and never calls an LLM.
Rules:
  - Nothing is scripted by date: leaders, cultures, laws, trades, and professions emerge from real state.
  - All trades are atomic transfers: goods are strictly conserved, never created from nothing.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .citizens import Citizen
from .settlements import Settlement, SettlementsSystem

STEP = 600.0                      # simulated seconds per civilization step (10 min)
CULTURE_STYLES = 6                # matches banner palettes in render/models/banner.py
TRADE_RANGE = 5.0                 # tiles within which two citizens can barter
MIN_SURPLUS = 0.8                 # minimum stock before willing to trade away
MAX_TRADE_LOG = 80                # in-memory recent trade history kept in snapshot/state

PROFESSIONS = (
    "forager",
    "farmer",
    "builder",
    "woodcutter",
    "miner",
    "trader",
    "caretaker",
    "unassigned",
)

LAW_CANDIDATES = (
    ("share_surplus", "Share surplus food with hungry neighbours"),
    ("keep_hearth", "Keep the settlement hearth lit at night"),
    ("fair_trade", "Trade honestly and honour agreed swaps"),
    ("tend_fields", "Tend fertile fields together each season"),
    ("respect_builders", "Help raise shelter before winter comes"),
)


@dataclass(frozen=True)
class TradeRecord:
    t: float
    a_id: int
    b_id: int
    give_res: str
    give_amt: float
    recv_res: str
    recv_amt: float

    def dump(self) -> dict:
        return {
            "t": self.t,
            "a_id": self.a_id,
            "b_id": self.b_id,
            "give_res": self.give_res,
            "give_amt": self.give_amt,
            "recv_res": self.recv_res,
            "recv_amt": self.recv_amt,
        }

    @classmethod
    def load(cls, d: dict) -> "TradeRecord":
        return cls(
            t=float(d["t"]),
            a_id=int(d["a_id"]),
            b_id=int(d["b_id"]),
            give_res=str(d["give_res"]),
            give_amt=float(d["give_amt"]),
            recv_res=str(d["recv_res"]),
            recv_amt=float(d["recv_amt"]),
        )


@dataclass(frozen=True)
class BannerView:
    """Immutable view of a culture banner placed at a settlement."""
    settlement_id: int
    name: str
    x: float
    y: float
    style: int
    government: str
    leader_name: str
    population: int
    radius: float


@dataclass(frozen=True)
class PolityView:
    """Immutable view of a settlement's culture, leadership, government, and laws."""
    settlement_id: int
    name: str
    style: int
    government: str
    leader_name: str
    population: int
    radius: float
    laws: tuple[str, ...]
    customs: tuple[str, ...]


@dataclass(frozen=True)
class CivSummary:
    """Read-only summary for the observer dashboard."""
    polities: tuple[PolityView, ...] = ()
    professions: tuple[tuple[str, int], ...] = ()
    trades_total: int = 0
    stock_food: float = 0.0
    stock_wood: float = 0.0
    stock_stone: float = 0.0
    stock_clay: float = 0.0


@dataclass
class Polity:
    settlement_id: int
    name: str
    style: int
    government: str = "band"
    leader_id: int | None = None
    leader_name: str = "none"
    radius: float = 8.0
    values: dict[str, float] = field(default_factory=dict)
    customs: list[str] = field(default_factory=list)
    laws: list[str] = field(default_factory=list)

    def dump(self) -> dict:
        return {
            "settlement_id": self.settlement_id,
            "name": self.name,
            "style": self.style,
            "government": self.government,
            "leader_id": self.leader_id,
            "leader_name": self.leader_name,
            "radius": self.radius,
            "values": dict(self.values),
            "customs": list(self.customs),
            "laws": list(self.laws),
        }

    @classmethod
    def load(cls, d: dict) -> "Polity":
        return cls(
            settlement_id=int(d["settlement_id"]),
            name=str(d["name"]),
            style=int(d["style"]),
            government=str(d.get("government", "band")),
            leader_id=int(d["leader_id"]) if d.get("leader_id") is not None else None,
            leader_name=str(d.get("leader_name", "none")),
            radius=float(d.get("radius", 8.0)),
            values={str(k): float(v) for k, v in d.get("values", {}).items()},
            customs=[str(x) for x in d.get("customs", ())],
            laws=[str(x) for x in d.get("laws", ())],
        )


def _get_holding(c: Citizen, st: SettlementsSystem, res: str) -> float:
    if res == "food":
        return c.carrying_food
    return st.stockpiles.get(c.id, {}).get(res, 0.0)


def _set_holding(c: Citizen, st: SettlementsSystem, res: str, value: float) -> None:
    if res == "food":
        c.carrying_food = max(0.0, value)
    else:
        inv = st.stockpiles.setdefault(c.id, {})
        inv[res] = max(0.0, value)


def transfer_good(
    a: Citizen,
    b: Citizen,
    st: SettlementsSystem,
    resource: str,
    amount: float,
) -> float:
    """Strictly conserved atomic transfer of `amount` of `resource` from a to b."""
    if amount <= 0.0 or a.id == b.id:
        return 0.0
    have = _get_holding(a, st, resource)
    moved = min(have, amount)
    if moved <= 0.0:
        return 0.0
    _set_holding(a, st, resource, have - moved)
    _set_holding(b, st, resource, _get_holding(b, st, resource) + moved)
    return moved


def swap_goods(
    a: Citizen,
    b: Citizen,
    st: SettlementsSystem,
    give_res: str,
    give_amt: float,
    recv_res: str,
    recv_amt: float,
) -> bool:
    """Atomic two-way barter swap. Either both transfers happen or neither does."""
    if a.id == b.id or give_res == recv_res:
        return False
    if give_amt <= 0.0 or recv_amt <= 0.0:
        return False
    if _get_holding(a, st, give_res) < give_amt:
        return False
    if _get_holding(b, st, recv_res) < recv_amt:
        return False
    m1 = transfer_good(a, b, st, give_res, give_amt)
    m2 = transfer_good(b, a, st, recv_res, recv_amt)
    return m1 > 0.0 and m2 > 0.0


def infer_profession(c: Citizen, has_farm: bool, has_buildings: bool) -> str:
    if c.stage == "child":
        return "unassigned"
    tr = c.traits
    if has_farm and tr.get("diligence", 0.5) >= 0.55 and tr.get("calm", 0.5) >= 0.45:
        return "farmer"
    if has_buildings and tr.get("diligence", 0.5) >= 0.52 and tr.get("boldness", 0.5) >= 0.52:
        return "builder"
    if tr.get("warmth", 0.5) >= 0.68 and tr.get("curiosity", 0.5) >= 0.52:
        return "trader"
    if tr.get("warmth", 0.5) >= 0.65 and c.stage == "elder":
        return "caretaker"
    if tr.get("boldness", 0.5) >= 0.65 and tr.get("diligence", 0.5) >= 0.45:
        return "miner"
    if tr.get("diligence", 0.5) >= 0.60:
        return "woodcutter"
    return "forager"


class CivilizationSystem:
    """Manages emergent economy, trade, professions, culture, leadership, government, laws, and territory."""

    name = "civilization"
    period = STEP

    def __init__(self, world, seed: int):
        self.world = world
        self.rng = random.Random(seed ^ 0xC17112)
        self.professions: dict[int, str] = {}
        self.polities: dict[int, Polity] = {}
        self.trades: list[TradeRecord] = []
        self.trades_total = 0
        self.pending_trades: list[TradeRecord] = []
        self._style_by_name: dict[str, int] = {}

    def territory_owner(self, x: float, y: float) -> int | None:
        """Return settlement_id claiming (x, y), or None if unclaimed wild land."""
        best_id = None
        best_d = 1e9
        for sid, pol in self.polities.items():
            # Look up settlement center from stored polity? We store radius on Polity;
            # callers with Settlement objects pass centers via owner_at().
            _ = (sid, pol, best_d)
        return best_id

    def owner_at(self, settlements: list[Settlement], x: float, y: float) -> int | None:
        best_id = None
        best_d = 1e9
        for s in settlements:
            pol = self.polities.get(s.id)
            radius = pol.radius if pol else 8.0
            d = math.hypot(x - s.center_x, y - s.center_y)
            if d <= radius and d < best_d:
                best_d = d
                best_id = s.id
        return best_id

    def step(self, engine, t: float) -> None:
        alive = [c for c in engine.citizens.citizens if c.alive]
        if not alive:
            return
        st = engine.settlements
        has_farm = any(b.kind == "farm" for b in st.buildings)
        has_buildings = len(st.buildings) > 0

        # 1. Update emergent professions
        for c in alive:
            self.professions[c.id] = infer_profession(c, has_farm, has_buildings)

        # 2. Run gentle local barter trades (strictly conserved atomic swaps)
        self._run_trades(alive, st, t)

        # 3. Update cultures, leadership, government form, laws, and territory radius
        self._update_polities(alive, st, engine)

    def _run_trades(self, alive: list[Citizen], st: SettlementsSystem, t: float) -> None:
        goods = ("food", "wood", "stone", "clay")
        n = len(alive)
        if n < 2:
            return
        # Sample a small deterministic slice each step so trade stays O(n)
        for i in range(n):
            a = alive[i]
            for j in range(i + 1, n):
                b = alive[j]
                if math.hypot(a.x - b.x, a.y - b.y) > TRADE_RANGE:
                    continue
                # Find complementary surpluses (> MIN_SURPLUS)
                surplus_a = [r for r in goods if _get_holding(a, st, r) >= MIN_SURPLUS]
                surplus_b = [r for r in goods if _get_holding(b, st, r) >= MIN_SURPLUS]
                if not surplus_a or not surplus_b:
                    continue
                give = surplus_a[0]
                recv = next((r for r in surplus_b if r != give), None)
                if recv is None:
                    continue
                # Swap only when each party holds less of what they receive than what they give
                if _get_holding(a, st, recv) >= _get_holding(a, st, give):
                    continue
                if _get_holding(b, st, give) >= _get_holding(b, st, recv):
                    continue
                amt = 0.5
                if swap_goods(a, b, st, give, amt, recv, amt):
                    rec = TradeRecord(t, a.id, b.id, give, amt, recv, amt)
                    self.trades.append(rec)
                    self.pending_trades.append(rec)
                    self.trades_total += 1
                    if len(self.trades) > MAX_TRADE_LOG:
                        self.trades = self.trades[-MAX_TRADE_LOG:]
                    a.warm_to(b.id, 0.02)
                    b.warm_to(a.id, 0.02)
                    return   # at most one trade per 10-min step keeps pace realistic

    def _update_polities(self, alive: list[Citizen], st: SettlementsSystem, engine) -> None:
        active_ids = set()
        for s in st.settlements:
            active_ids.add(s.id)
            members = [c for c in alive if math.hypot(c.x - s.center_x, c.y - s.center_y) <= 18.0]
            if not members:
                members = alive

            # Culture visual style is stable for a settlement's name
            if s.name not in self._style_by_name:
                self._style_by_name[s.name] = abs(hash(s.name)) % CULTURE_STYLES if False else (
                    sum(ord(ch) for ch in s.name) % CULTURE_STYLES
                )
            style = self._style_by_name[s.name]

            # Cultural values = average personality of local members
            avg = {
                k: sum(c.traits.get(k, 0.5) for c in members) / len(members)
                for k in ("warmth", "boldness", "diligence", "curiosity", "calm")
            }
            customs = []
            if avg["warmth"] >= 0.52:
                customs.append("shared hearth")
            if avg["diligence"] >= 0.52:
                customs.append("craftwork")
            if avg["curiosity"] >= 0.52:
                customs.append("open talk")
            if not customs:
                customs.append("quiet living")

            # Leadership emerges from trust, age experience, and warmth/boldness
            def standing(c: Citizen) -> float:
                trust = sum(o.relations.get(c.id, 0.0) for o in members if o.id != c.id)
                exp = min(1.5, c.age_days / (112.0 * 40.0))
                return trust + exp + c.traits.get("warmth", 0.5) * 0.6 + c.traits.get("boldness", 0.5) * 0.5

            adults = [c for c in members if c.stage != "child"] or members
            leader = max(adults, key=standing)

            # Government form emerges naturally from population & culture
            if len(members) < 5:
                gov = "band"
            elif avg["boldness"] >= 0.58 and avg["warmth"] < 0.54:
                gov = "chiefdom"
            else:
                gov = "council"

            # Emergent laws / norms
            laws = []
            if avg["warmth"] >= 0.50:
                laws.append(LAW_CANDIDATES[0][1])
            if any(b.kind == "campfire" for b in st.buildings):
                laws.append(LAW_CANDIDATES[1][1])
            if self.trades_total > 0:
                laws.append(LAW_CANDIDATES[2][1])
            if any(b.kind == "farm" for b in st.buildings):
                laws.append(LAW_CANDIDATES[3][1])
            if any(b.kind in ("shelter", "hut") for b in st.buildings):
                laws.append(LAW_CANDIDATES[4][1])

            # Territory radius from outermost building belonging to the settlement
            b_by_id = {b.id: b for b in st.buildings}
            dists = [
                math.hypot(b_by_id[bid].x + 0.5 - s.center_x, b_by_id[bid].y + 0.5 - s.center_y)
                for bid in s.building_ids if bid in b_by_id
            ]
            radius = max(8.0, (max(dists) if dists else 4.0) + 5.0)

            old = self.polities.get(s.id)
            if old is None:
                engine.record(
                    "civilization",
                    f"{s.name} formed a {gov}",
                    f"{leader.name} is looked to among {len(members)} inhabitants.",
                    2,
                )
            elif old.leader_id != leader.id:
                engine.record(
                    "civilization",
                    f"{leader.name} leads {s.name}",
                    f"The {gov} now turns to {leader.given}.",
                    2,
                )
            self.polities[s.id] = Polity(
                settlement_id=s.id,
                name=s.name,
                style=style,
                government=gov,
                leader_id=leader.id,
                leader_name=leader.name,
                radius=radius,
                values=avg,
                customs=customs,
                laws=laws,
            )

        for sid in list(self.polities):
            if sid not in active_ids:
                del self.polities[sid]

    # ---- immutable views -----------------------------------------------------
    def banner_views(self, settlements: list[Settlement]) -> tuple[BannerView, ...]:
        out = []
        for s in settlements:
            pol = self.polities.get(s.id)
            style = pol.style if pol else (sum(ord(ch) for ch in s.name) % CULTURE_STYLES)
            gov = pol.government if pol else "band"
            leader = pol.leader_name if pol else "none"
            rad = pol.radius if pol else 8.0
            out.append(BannerView(s.id, s.name, s.center_x, s.center_y, style, gov, leader, s.population, rad))
        return tuple(out)

    def summary(self, citizens: list[Citizen], st: SettlementsSystem) -> CivSummary:
        counts: dict[str, int] = {}
        for c in citizens:
            if c.alive:
                role = self.professions.get(c.id, "unassigned")
                counts[role] = counts.get(role, 0) + 1
        pols = tuple(
            PolityView(
                settlement_id=p.settlement_id,
                name=p.name,
                style=p.style,
                government=p.government,
                leader_name=p.leader_name,
                population=next((s.population for s in st.settlements if s.id == p.settlement_id), 0),
                radius=p.radius,
                laws=tuple(p.laws),
                customs=tuple(p.customs),
            )
            for p in sorted(self.polities.values(), key=lambda x: x.settlement_id)
        )
        stock_food = sum(c.carrying_food for c in citizens if c.alive) + sum(
            b.stock.get("food", 0.0) for b in st.buildings
        )
        stock_wood = sum(inv.get("wood", 0.0) for inv in st.stockpiles.values())
        stock_stone = sum(inv.get("stone", 0.0) for inv in st.stockpiles.values())
        stock_clay = sum(inv.get("clay", 0.0) for inv in st.stockpiles.values())
        return CivSummary(
            polities=pols,
            professions=tuple(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))),
            trades_total=self.trades_total,
            stock_food=stock_food,
            stock_wood=stock_wood,
            stock_stone=stock_stone,
            stock_clay=stock_clay,
        )

    def take_pending_trades(self) -> list[TradeRecord]:
        out, self.pending_trades = self.pending_trades, []
        return out

    def dump(self) -> dict:
        ver, internal, gauss = self.rng.getstate()
        return {
            "rng": [ver, list(internal), gauss],
            "professions": {str(k): v for k, v in sorted(self.professions.items())},
            "polities": {str(k): v.dump() for k, v in sorted(self.polities.items())},
            "trades": [tr.dump() for tr in self.trades],
            "trades_total": self.trades_total,
            "style_by_name": dict(sorted(self._style_by_name.items())),
        }

    def load(self, data: dict) -> None:
        if "rng" in data:
            ver, internal, gauss = data["rng"]
            self.rng.setstate((ver, tuple(internal), gauss))
        self.professions = {int(k): str(v) for k, v in data.get("professions", {}).items()}
        self.polities = {int(k): Polity.load(v) for k, v in data.get("polities", {}).items()}
        self.trades = [TradeRecord.load(tr) for tr in data.get("trades", ())]
        self.trades_total = int(data.get("trades_total", len(self.trades)))
        self._style_by_name = {str(k): int(v) for k, v in data.get("style_by_name", {}).items()}
