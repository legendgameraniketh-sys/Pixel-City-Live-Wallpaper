"""Personality traits and how they weigh everyday choices. Pure Python, offline."""
from __future__ import annotations

import random

TRAITS = ("warmth", "boldness", "diligence", "curiosity", "calm")

_LABELS = {
    "warmth": ("warm", "reserved"),
    "boldness": ("bold", "cautious"),
    "diligence": ("diligent", "easygoing"),
    "curiosity": ("curious", "settled"),
    "calm": ("calm", "restless"),
}


def make_traits(rng: random.Random) -> dict[str, float]:
    """Sample balanced traits in [0.0, 1.0] centered around 0.5."""
    return {
        k: round(min(1.0, max(0.0, rng.gauss(0.5, 0.22))), 3)
        for k in TRAITS
    }


def describe(traits: dict[str, float]) -> list[str]:
    """Short human words for the strongest traits."""
    out = []
    for k in TRAITS:
        v = traits.get(k, 0.5)
        if v >= 0.68:
            out.append(_LABELS[k][0])
        elif v <= 0.32:
            out.append(_LABELS[k][1])
    return out or ["even-tempered"]


def affinity(a: dict[str, float], b: dict[str, float]) -> float:
    """How naturally two people get along, in [-1.0, 1.0]."""
    warm = (a.get("warmth", 0.5) + b.get("warmth", 0.5)) * 0.5
    diff = sum(abs(a.get(k, 0.5) - b.get(k, 0.5)) for k in TRAITS) / len(TRAITS)
    return max(-1.0, min(1.0, (warm - 0.35) * 1.4 + (0.35 - diff) * 1.2))


def weigh_activity(
    activity: str,
    traits: dict[str, float],
    needs: dict[str, float],
    *,
    is_night: bool = False,
    raining: bool = False,
    cold: bool = False,
) -> float:
    """Score an everyday activity from needs, personality traits, and conditions.

    Needs are 0 (depleted/urgent) to 1 (satisfied). Higher score wins.
    """
    hunger = 1.0 - needs.get("food", 1.0)
    tired = 1.0 - needs.get("energy", 1.0)
    lonely = 1.0 - needs.get("social", 1.0)
    warmth = traits.get("warmth", 0.5)
    bold = traits.get("boldness", 0.5)
    diligent = traits.get("diligence", 0.5)
    curious = traits.get("curiosity", 0.5)
    calm = traits.get("calm", 0.5)

    if activity == "sleep":
        score = tired * 1.8 + (0.55 if is_night else -0.25)
        if raining and is_night:
            score += 0.2
        return score
    if activity == "eat":
        return hunger * 1.9 + (0.1 if not is_night else -0.2)
    if activity == "forage":
        score = hunger * 1.15 + diligent * 0.45 + bold * 0.15
        if is_night:
            score -= 0.7
        if raining:
            score -= 0.25 * (1.0 - bold)
        return score
    if activity == "socialize":
        score = lonely * 1.2 + warmth * 0.55
        if is_night:
            score -= 0.5
        if raining:
            score -= 0.2
        return score
    if activity == "wander":
        score = 0.25 + curious * 0.5 + bold * 0.25
        if is_night:
            score -= 0.85
        if raining or cold:
            score -= 0.35 * (1.0 - bold)
        return score
    if activity == "rest":
        score = tired * 0.75 + calm * 0.35
        if raining or cold:
            score += 0.3
        return score
    return 0.0
