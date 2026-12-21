"""Procedural geography: land, drainage, climate, soils, plants and finite resources."""
from __future__ import annotations

import heapq

import numpy as np

from .defs import RESOURCES, SOIL_FERTILITY, WATER_BIOMES, Biome, Soil, Veg
from .noise import fbm, ridged
from .world import LAYERS, NO_WATER, World

LEVELS = 26          # height levels between sea and the highest possible peak
SEA = 0              # sea surface level


def make_name(seed: int) -> str:
    r = np.random.default_rng([seed, 7])
    a = "El Va Mor Ash Thal Ny Ori Sel Bra Wyn Cae Lu Iso Fen Har Tir".split()
    b = "a o e i ae ora eli ana una".split()
    c = "ra wen dor lia th nor mere vale ris len via ska".split()
    return str(r.choice(a)) + str(r.choice(b)) + str(r.choice(c))


def _neighbours(a, fill):
    p = np.pad(a, 1, constant_values=fill)
    return p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]


def distance_to(mask: np.ndarray, limit: int) -> np.ndarray:
    """Grid distance to the nearest True tile, capped at limit."""
    dist = np.where(mask, 0, limit).astype(np.float32)
    reach = mask.copy()
    for d in range(1, limit):
        n, s, w, e = _neighbours(reach, False)
        grown = reach | n | s | w | e
        dist[grown & ~reach] = d
        reach = grown
    return dist


def _elevation(size, seed, rng):
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    u, v = xx / size * 2 - 1, yy / size * 2 - 1
    f = size / 64.0 * 0.55     # feature size stays constant, so big worlds hold more of them
    gx, gy = (u + 1) * f, (v + 1) * f
    wx = gx + 0.55 * fbm(gx * 0.9, gy * 0.9, seed + 1, 3)
    wy = gy + 0.55 * fbm(gx * 0.9, gy * 0.9, seed + 2, 3)

    # Several overlapping landmasses at random places: an island, a gulf, an archipelago...
    mass = np.full((size, size), -1.0)
    for i in range(int(rng.integers(1, 6))):
        spread = 0.18 if i == 0 else 0.55
        cx, cy = rng.uniform(-spread, spread, 2)
        r = rng.uniform(0.72, 0.95) if i == 0 else rng.uniform(0.25, 0.5)
        th, sq = rng.uniform(0, np.pi), rng.uniform(0.7, 1.0)
        a = (u - cx) * np.cos(th) + (v - cy) * np.sin(th)
        b = (-(u - cx) * np.sin(th) + (v - cy) * np.cos(th)) / sq
        mass = np.maximum(mass, 1 - np.sqrt(a * a + b * b) / r)
    # Always sea at the border, with a ragged limit so no coast is ever a straight line.
    ragged = 0.5 + 0.5 * np.clip(fbm(gx * 1.4, gy * 1.4, seed + 7, 4) * 1.8, -1, 1)
    edge = np.clip((1 - (u**6 + v**6) ** (1 / 6)) * 5 - 0.85 * ragged, -0.2, 1)
    land = mass * 1.25 + 0.5 * fbm(wx, wy, seed + 3, 5)
    land = np.minimum(land, edge * 1.5 - 0.35)

    rise = np.clip(land, 0, None)
    inland = np.clip(land * 2.4, 0, 1)
    hills = np.clip(fbm(wx * 1.3, wy * 1.3, seed + 4, 4) + 0.15, 0, None)
    where = np.clip(fbm(wx * 0.45, wy * 0.45, seed + 5, 2) * 2.6 + 0.35, 0, 1)
    peaks = np.clip(ridged(wx * 0.8, wy * 0.8, seed + 6, 4) - 0.42, 0, None) / 0.58
    h = 0.11 * np.sqrt(rise) + 0.17 * hills**1.3 * inland + 1.05 * peaks**1.5 * where * inland
    return np.where(land > 0, 0.02 + h, np.clip(land * 0.5, -0.35, -0.02))


def _drain(h, rain):
    """Priority-flood: fills hollows (lakes) and gives each tile its way down to the sea."""
    size = h.shape[0]
    n = size * size
    flat = h.ravel().tolist()
    filled, parent, order = flat[:], [-1] * n, []
    seen = bytearray(n)
    heap = []
    for i, z in enumerate(flat):
        if z < 0:
            seen[i] = 1
            x, y = i % size, i // size
            if any(0 <= x + dx < size and 0 <= y + dy < size and flat[(y + dy) * size + x + dx] >= 0
                   for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                heap.append((z, i))
    heapq.heapify(heap)
    while heap:
        z, i = heapq.heappop(heap)
        order.append(i)
        x = i % size
        for j in ((i - 1) if x else -1, (i + 1) if x < size - 1 else -1, i - size, i + size):
            if 0 <= j < n and not seen[j]:
                seen[j] = 1
                parent[j] = i
                filled[j] = max(flat[j], z)
                heapq.heappush(heap, (filled[j], j))
    flow = rain.ravel().tolist()
    for i in reversed(order):
        if parent[i] >= 0:
            flow[parent[i]] += flow[i]
    shape = h.shape
    return np.array(filled).reshape(shape), np.array(parent).reshape(shape), np.array(flow).reshape(shape)


def generate(size: int, seed: int, name: str | None = None) -> World:
    if not 48 <= size <= 1024:
        raise ValueError("world size must be between 48 and 1024")
    # A few seeds drown their own continents; step deterministically until there is enough land.
    for attempt in range(12):
        s = (seed + attempt * 7919) & 0x7FFFFFFF
        rng = np.random.default_rng(s)
        h = _elevation(size, s, rng)
        if 0.30 <= (h >= 0).mean() <= 0.82:
            break
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    nx, ny = xx / 64, yy / 64

    wetness = np.clip(0.5 + 0.75 * fbm(nx * 1.3, ny * 1.3, s + 20, 4), 0, 1)
    filled, parent, flow = _drain(h, 0.4 + 1.2 * wetness)

    level = np.floor(filled * LEVELS).astype(np.int16)
    ground = np.floor(h * LEVELS).astype(np.int16)
    water = np.full((size, size), NO_WATER, np.int16)
    biome = np.full((size, size), Biome.GRASSLAND, np.uint8)

    sea = h < 0
    water[sea] = SEA
    ground[sea] = np.minimum(ground[sea], -1)
    ground[~sea] = np.maximum(ground[~sea], 1)
    level = np.maximum(level, 1)
    biome[sea] = Biome.OCEAN

    # Rivers sit at their downstream tile's height, so the banks always hold them.
    down = np.where(sea, SEA, level)
    flat_parent = parent.ravel()
    surf = np.where(flat_parent >= 0, down.ravel()[np.maximum(flat_parent, 0)], SEA).reshape(size, size)
    lake = ~sea & (filled - h > 0.011)
    river = ~sea & ~lake & (flow > 130)
    ground = np.where(sea | lake, ground, level)      # silt up hollows too shallow to be lakes
    water[river] = surf[river]
    water[lake] = level[lake]
    biome[river], biome[lake] = Biome.RIVER, Biome.LAKE
    # Big rivers widen wherever the neighbouring bank can contain the same water level.
    for threshold in (420, 1100):
        big = np.where(river & (flow > threshold), water, NO_WATER)
        for axis, shift in ((0, 1), (1, 1), (0, -1), (1, -1)):
            src = np.roll(big, shift, axis)
            dry = water == NO_WATER
            hold = np.ones_like(dry)
            for g, w in zip(_neighbours(ground, 999), _neighbours(water, NO_WATER)):
                hold &= np.where(w == NO_WATER, g >= src, w == src)
            widen = dry & (src != NO_WATER) & hold & (ground >= src) & (ground - src <= 2)
            water[widen], biome[widen], river[widen] = src[widen], Biome.RIVER, True
            flow = np.where(widen, threshold, flow)
            if threshold > 420:
                big = np.where(river & (flow > threshold), water, NO_WATER)
    inland_water = river | lake
    ground[river] = water[river] - 1
    ground[lake] = np.minimum(ground[lake], water[lake] - 1)

    # ---- climate -----------------------------------------------------------
    wet = water != NO_WATER
    fresh = np.exp(-distance_to(inland_water, 14) / 4.5) * (1 if inland_water.any() else 0)
    coast = distance_to(sea, 16)
    moisture = np.clip(0.72 * wetness + 0.38 * fresh - 0.08, 0, 1)
    high = np.where(wet, 0, ground)
    warmth = 5 * (yy / size - 0.5) + 2.5 * fbm(nx, ny, s + 30, 3) - 0.62 * np.maximum(high - 3, 0)
    gy, gx = np.gradient(high.astype(float))
    slope = np.hypot(gx, gy)

    # ---- biomes: thresholds wobble so that borders look natural ----------------
    wob = fbm(nx * 7, ny * 7, s + 40, 2)
    m, t, z = moisture + 0.10 * wob, warmth + 1.4 * wob, high + 2.2 * wob
    land = ~wet
    woods = fbm(nx * 2.6, ny * 2.6, s + 41, 3) + 0.9 * (m - 0.45)
    biome[land & (m < 0.30)] = Biome.HEATH
    biome[land & (m > 0.48) & (woods < 0.02)] = Biome.MEADOW
    biome[land & (woods > 0.06) & (m > 0.28)] = Biome.FOREST
    biome[land & (woods > -0.04) & (t < -1.6)] = Biome.CONIFER
    biome[land & (fresh > 0.45) & (m > 0.74) & (slope < 0.6) & (high < 7)] = Biome.MARSH
    biome[land & (z > 10.5)] = Biome.ALPINE
    biome[land & ((z > 13) | (slope > 1.9))] = Biome.ROCK
    biome[land & (z > 16.5)] = Biome.SNOWCAP
    shore = land & (high <= 2) & (coast <= 2.5 + 2.5 * wob)
    biome[shore] = Biome.BEACH

    # ---- soil ------------------------------------------------------------------
    grain = fbm(nx * 3.2, ny * 3.2, s + 50, 3)
    soil = np.full((size, size), Soil.LOAM, np.uint8)
    soil[grain > 0.2] = Soil.CLAY
    soil[(fresh > 0.4) & (slope < 1)] = Soil.SILT
    soil[(biome == Biome.HEATH) | (grain < -0.35)] = Soil.SAND
    soil[biome == Biome.MARSH] = Soil.PEAT
    soil[biome == Biome.BEACH] = Soil.SAND
    soil[np.isin(biome, (Biome.ROCK, Biome.ALPINE, Biome.SNOWCAP))] = Soil.STONY
    soil[wet] = Soil.NONE
    fertility = np.array(SOIL_FERTILITY)[soil] * (0.45 + 0.55 * moisture)

    veg, veg_size = _plants(rng, biome, moisture, warmth, water, ground, sea, nx, ny, s)
    layers = dict(ground=ground, water=water, biome=biome, soil=soil, fertility=fertility,
                  moisture=moisture, warmth=warmth, veg=veg, veg_size=veg_size, flow=flow)
    layers = {k: np.ascontiguousarray(v, dtype=LAYERS[k]) for k, v in layers.items()}
    world = World(name or make_name(seed), seed, size, layers,
                  _resources(rng, layers, nx, ny, s, slope))
    world.validate()
    return world


def _plants(rng, biome, moisture, warmth, water, ground, sea, nx, ny, s):
    """Weighted choice of plant per tile, by biome, with noise-driven clumps and clearings."""
    V, B = Veg, Biome
    table = {
        B.GRASSLAND: {V.OAK: .018, V.BIRCH: .008, V.BUSH: .02, V.BERRY: .007, V.FLOWERS: .05, V.GRASS: .24, V.ROCK: .012},
        B.MEADOW: {V.OAK: .008, V.BLOSSOM: .016, V.BUSH: .012, V.BERRY: .010, V.FLOWERS: .25, V.GRASS: .26, V.ROCK: .004},
        B.FOREST: {V.OAK: .20, V.BIRCH: .11, V.BLOSSOM: .006, V.PINE: .02, V.BUSH: .06, V.BERRY: .022, V.GRASS: .15, V.MUSHROOM: .02, V.LOG: .010, V.ROCK: .01, V.FLOWERS: .03},
        B.CONIFER: {V.PINE: .33, V.BIRCH: .025, V.BUSH: .03, V.BERRY: .012, V.GRASS: .10, V.MUSHROOM: .015, V.LOG: .010, V.ROCK: .03},
        B.MARSH: {V.WILLOW: .07, V.REEDS: .30, V.GRASS: .20, V.BUSH: .03, V.LOG: .01},
        B.HEATH: {V.PINE: .012, V.OAK: .004, V.BUSH: .06, V.GRASS: .22, V.ROCK: .035, V.BOULDER: .008, V.FLOWERS: .05},
        B.BEACH: {V.GRASS: .035, V.ROCK: .02},
        B.ROCK: {V.PINE: .012, V.ROCK: .09, V.BOULDER: .05},
        B.ALPINE: {V.PINE: .05, V.GRASS: .12, V.ROCK: .07, V.BOULDER: .025, V.FLOWERS: .04},
        B.SNOWCAP: {V.ROCK: .03, V.BOULDER: .02},
    }
    size = biome.shape[0]
    roll = rng.random((size, size))
    clump = np.clip(1 + 1.5 * fbm(nx * 6, ny * 6, s + 60, 3), 0.25, 1.9)
    roll = roll / clump
    veg = np.zeros((size, size), np.uint8)
    for b, weights in table.items():
        here, lo = biome == b, 0.0
        for kind, p in weights.items():
            veg[here & (roll >= lo) & (roll < lo + p)] = kind
            lo += p
    # Fresh water edges: willows and reeds on the banks, lilies on calm shallow lakes.
    fresh = (water != NO_WATER) & ~sea
    n, so, w, e = _neighbours(fresh, False)
    bank = ~fresh & ~sea & (n | so | w | e) & np.isin(biome, (B.GRASSLAND, B.MEADOW, B.FOREST, B.MARSH))
    r2 = rng.random((size, size))
    veg[bank & (r2 < 0.05)] = V.WILLOW
    veg[bank & (r2 > 0.80)] = V.REEDS
    veg[(biome == B.LAKE) & (water - ground <= 1) & (r2 < 0.14)] = V.LILY
    size_ = np.clip(rng.normal(0.95, 0.17, (size, size)), 0.5, 1.4)
    return veg, np.where(veg > 0, size_, 0)


def _resources(rng, L, nx, ny, s, slope):
    veg, biome, size = L["veg"], L["biome"], L["veg_size"]
    shape = veg.shape
    wood = np.zeros(shape)
    for kind, amount in ((Veg.OAK, 14), (Veg.BIRCH, 9), (Veg.PINE, 12), (Veg.WILLOW, 10), (Veg.BLOSSOM, 7),
                         (Veg.LOG, 5), (Veg.BUSH, 1)):
        wood[veg == kind] = amount
    wood *= size
    stone = np.where(veg == Veg.ROCK, 8, 0) + np.where(veg == Veg.BOULDER, 25, 0) \
        + np.where(L["soil"] == Soil.STONY, 60, 0) + np.where(slope > 1.4, 20, 0)
    food = np.where(veg == Veg.BERRY, 10, 0) + np.where(veg == Veg.MUSHROOM, 3, 0) \
        + np.where((veg == Veg.OAK), 2, 0)
    herbs = np.where(veg == Veg.FLOWERS, 2, 0) + np.where(veg == Veg.REEDS, 1, 0)
    rocky = np.isin(biome, (Biome.ROCK, Biome.ALPINE, Biome.SNOWCAP, Biome.HEATH))

    def vein(offset, cut, amount):
        n = fbm(nx * 6, ny * 6, s + offset, 2)
        return np.where(rocky & (n > cut), (n - cut) * amount, 0)

    wet = np.isin(biome, WATER_BIOMES)
    fish = np.where(wet, rng.random(shape) ** 3 * np.where(biome == Biome.OCEAN, 10, 16), 0)
    out = dict(wood=wood, stone=stone, food=food, herbs=herbs, fish=fish,
               clay=np.where(np.isin(L["soil"], (Soil.CLAY, Soil.SILT)), 20, 0),
               copper=vein(70, .18, 160), iron=vein(71, .24, 180), coal=vein(72, .22, 200))
    out = {k: np.ascontiguousarray(np.where(wet & (k != "fish"), 0, v), np.float32) for k, v in out.items()}
    assert set(out) == set(RESOURCES)
    return out
