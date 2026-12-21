"""Deterministic procedural names for inhabitants."""
from __future__ import annotations

import random

FIRST = (
    "Alder", "Bram", "Cora", "Dara", "Ewan", "Fern", "Garr", "Hana",
    "Ivo", "Juno", "Kael", "Lina", "Milo", "Nora", "Orin", "Pipa",
    "Quin", "Rowan", "Sera", "Tams", "Una", "Vero", "Wren", "Yara",
    "Ansel", "Betsy", "Cedric", "Edith", "Fenn", "Greta", "Hal", "Iris",
    "Jonas", "Klara", "Lukas", "Marta", "Niels", "Opal", "Petra", "Rolf",
    "Signe", "Tomas", "Ursa", "Willem",
)

SYLLABLES_A = (
    "Ash", "Briar", "Brook", "Cedar", "Clover", "Dale", "Elm", "Fern",
    "Flint", "Glen", "Haw", "Heath", "Hill", "Lark", "Moss", "Oak",
    "Pine", "Reed", "Ridge", "River", "Row", "Stone", "Thorn", "Vale",
    "Willow", "Wood",
)

SYLLABLES_B = (
    "beck", "brook", "crest", "croft", "dale", "dell", "field", "ford",
    "gate", "hall", "hurst", "land", "ley", "mere", "mill", "ridge",
    "shaw", "stead", "ton", "vale", "ward", "well", "wick", "wood",
)


def make_given_name(rng: random.Random) -> str:
    return rng.choice(FIRST)


def make_family_name(rng: random.Random) -> str:
    return rng.choice(SYLLABLES_A) + rng.choice(SYLLABLES_B)


def make_full_name(rng: random.Random, family: str | None = None) -> tuple[str, str]:
    given = make_given_name(rng)
    fam = family or make_family_name(rng)
    return given, fam
