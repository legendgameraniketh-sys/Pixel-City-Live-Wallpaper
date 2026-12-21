"""Read-only observer dashboard lines for the HUD overlay (F4 in the viewer).

Pure formatting module: never mutates the simulation and exposes no controls.
"""
from __future__ import annotations

from .sim.engine import Snapshot


def format_dashboard(world_name: str, snap: Snapshot) -> list[str]:
    """Return crisp, read-only text lines describing settlements, culture, laws, professions, and economy."""
    civ = snap.civ
    if civ is None:
        return [f"=== {world_name} ===", "No civilization data yet."]

    lines = [
        f"=== {world_name} (observer view) ===",
        f"People: {len(snap.citizens)}    Buildings: {len(snap.buildings)}    "
        f"Roads: {len(snap.roads)}    Wildlife: {len(snap.animals)}",
        f"Stock: food {civ.stock_food:.1f}  wood {civ.stock_wood:.1f}  "
        f"stone {civ.stock_stone:.1f}  clay {civ.stock_clay:.1f}    Trades: {civ.trades_total}",
    ]
    if snap.disasters:
        kinds = ", ".join(sorted({d.kind.replace("_", " ") for d in snap.disasters}))
        lines.append(f"Active weather/hazard: {kinds}")

    if civ.professions:
        roles = "  ".join(f"{role}: {n}" for role, n in civ.professions[:6])
        lines.append(f"Roles: {roles}")

    if civ.polities:
        lines.append("")
        for p in civ.polities[:4]:
            lines.append(f"{p.name} ({p.government})  leader: {p.leader_name}  pop: {p.population}")
            if p.customs:
                lines.append(f"  customs: {', '.join(p.customs)}")
            if p.laws:
                lines.append(f"  laws: {p.laws[0]}" + (f" (+{len(p.laws) - 1})" if len(p.laws) > 1 else ""))
    else:
        lines.append("")
        lines.append("No settlements have formed yet.")

    return lines


def format_history(world_name: str, snap: Snapshot) -> list[str]:
    """Read-only chronicle and family-tree view (F5 in the viewer)."""
    h = snap.history
    if h is None:
        return [f"=== {world_name} history ===", "No history recorded yet."]

    lines = [
        f"=== {world_name} chronicle & lineages ===",
        f"Births: {h.births_total}    Deaths: {h.deaths_total}    "
        f"Living: {len(snap.citizens)}    Generation: {h.max_generation}",
    ]
    if h.lineages:
        lines.append("")
        lines.append("Family lines (newest first):")
        for cid, name, fam, parents, born_d, died_d, gen in h.lineages[:6]:
            span = f"d{born_d}" + (f"-d{died_d}" if died_d is not None else "+")
            p_txt = f"parents {parents}" if parents else "founder"
            lines.append(f"  gen {gen}: {name} ({span}, {p_txt})")
    if h.recent_stories:
        lines.append("")
        lines.append("Chronicle:")
        for _, kind, text in reversed(h.recent_stories[-5:]):
            lines.append(f"  [{kind}] {text}")
    else:
        lines.append("")
        lines.append("The chronicle has only just begun.")
    return lines
