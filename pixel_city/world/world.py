"""The physical world: plain arrays indexed [y, x]. Knows nothing about rendering or saving."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .defs import RESOURCES, TREES, WATER_BIOMES, Biome, Veg

CHUNK = 16
NO_WATER = -128

LAYERS = {
    "ground": np.int16,       # terrain height in whole levels (river/lake bed under water)
    "water": np.int16,        # water surface level, NO_WATER when dry
    "biome": np.uint8,
    "soil": np.uint8,
    "fertility": np.float32,
    "moisture": np.float32,
    "warmth": np.float32,     # local climate offset in degrees C
    "veg": np.uint8,
    "veg_size": np.float32,   # 0..1.4 growth
    "flow": np.float32,       # upstream catchment, in tiles
}


@dataclass
class World:
    name: str
    seed: int
    size: int
    layers: dict[str, np.ndarray]
    resources: dict[str, np.ndarray]
    chunk_version: np.ndarray = field(init=False)
    dirty: set[str] = field(default_factory=set)

    def __post_init__(self):
        n = (self.size + CHUNK - 1) // CHUNK
        self.chunk_version = np.zeros((n, n), np.int32)
        self.nav = None          # walking map, built on demand by sim/pathfinding.py

    def __getattr__(self, name):
        layers = self.__dict__.get("layers")
        if layers is not None and name in layers:
            return layers[name]
        raise AttributeError(name)

    # ---- queries -------------------------------------------------------
    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.size and 0 <= y < self.size

    @property
    def is_water(self) -> np.ndarray:
        return self.layers["water"] != NO_WATER

    @property
    def land_fraction(self) -> float:
        return float(1 - self.is_water.mean())

    def walkable(self, x: int, y: int) -> bool:
        return self.inside(x, y) and bool(self.layers["water"][y, x] == NO_WATER)

    def counts(self) -> dict[str, int]:
        c = np.bincount(self.layers["biome"].ravel(), minlength=len(Biome))
        return {b.name.lower(): int(c[b]) for b in Biome}

    def tree_count(self) -> int:
        return int(np.isin(self.layers["veg"], TREES).sum())

    # ---- mutation: the only legal way for engines to change the land -----
    def touch(self, x: int, y: int, *layers: str) -> None:
        """Mark a tile's chunk (and bordering chunks) for re-meshing and its layers for saving."""
        for cy, cx in {((y + dy) // CHUNK, (x + dx) // CHUNK)
                       for dy in (-1, 0, 1) for dx in (-1, 0, 1) if self.inside(x + dx, y + dy)}:
            self.chunk_version[cy, cx] += 1
        self.dirty.update(layers)
        if "ground" in layers or "water" in layers:
            self.nav = None

    def set_veg(self, x: int, y: int, kind: Veg, size: float = 1.0) -> None:
        if not self.inside(x, y):
            raise ValueError(f"tile {x},{y} is outside the world")
        self.layers["veg"][y, x] = int(kind)
        self.layers["veg_size"][y, x] = float(np.clip(size, 0, 1.4))
        self.touch(x, y, "veg", "veg_size")

    def take(self, resource: str, x: int, y: int, amount: float) -> float:
        """Remove up to `amount` from a tile and return what was really there."""
        if amount < 0 or not self.inside(x, y):
            raise ValueError("bad resource request")
        layer = self.resources[resource]
        got = min(float(layer[y, x]), amount)
        layer[y, x] -= got
        self.dirty.add("res_" + resource)
        return got

    def validate(self) -> None:
        shape = (self.size, self.size)
        for name, dtype in LAYERS.items():
            a = self.layers[name]
            if a.shape != shape or a.dtype != dtype:
                raise ValueError(f"layer {name} is malformed: {a.shape} {a.dtype}")
            if a.dtype.kind == "f" and not np.isfinite(a).all():
                raise ValueError(f"layer {name} has non-finite values")
        for name in RESOURCES:
            r = self.resources[name]
            if r.shape != shape or not (r >= 0).all():
                raise ValueError(f"resource {name} is malformed")
        wet = np.isin(self.layers["biome"], WATER_BIOMES)
        if (wet != self.is_water).any():
            raise ValueError("water biome and water level disagree")
        if (self.layers["ground"][wet] >= self.layers["water"][wet]).any():
            raise ValueError("water without depth")
