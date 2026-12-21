"""Turns chunks of the world into quads and plant instances (pure numpy, no GPU)."""
import numpy as np

from ..world.defs import Veg
from ..world.world import CHUNK, NO_WATER, World

LEVEL = 0.5             # height of one terrain level, in tiles
WATER_DROP = 0.16       # water sits slightly below its bank
VERTEX = np.dtype([("pos", "<f4", 3), ("top", "<f4"), ("data", "u1", 4)])     # data: normal, biome, ao, depth
INSTANCE = np.dtype([("pos", "<f4", 3), ("scale", "<f4"), ("turn", "<f4"), ("hue", "<f4")])
SMALL = (Veg.FLOWERS, Veg.GRASS, Veg.MUSHROOM, Veg.ROCK, Veg.LOG, Veg.LILY)
CORNERS = ((0, 0), (0, 1), (1, 1), (1, 0))
SIDES = (  # dx, dy, normal, the wall's two bottom corners (counter-clockwise from outside)
    (1, 0, 0, (1, 1), (1, 0)), (-1, 0, 1, (0, 0), (0, 1)),
    (0, 1, 4, (0, 1), (1, 1)), (0, -1, 5, (1, 0), (0, 0)))


def surface_height(world: World, x: float, y: float) -> float:
    i, j = int(min(max(y, 0), world.size - 1)), int(min(max(x, 0), world.size - 1))
    return max(float(world.ground[i, j]), float(max(world.water[i, j], -1))) * LEVEL


def _window(a, x0, y0, x1, y1):
    """Chunk slice with a one-tile border; off-world tiles repeat the edge."""
    n = a.shape[0]
    ys, xs = np.arange(y0 - 1, y1 + 1), np.arange(x0 - 1, x1 + 1)
    return a[np.clip(ys, 0, n - 1)[:, None], np.clip(xs, 0, n - 1)].astype(np.int32)


def _walls(upper, lower, xs, ys, side, biome, ao_low, depth=0):
    """Vertical quads from lower to upper for the tiles given."""
    _, _, normal, a, b = side
    v = np.zeros((len(xs), 4), VERTEX)
    for k, (c, h) in enumerate(((a, lower), (b, lower), (b, upper), (a, upper))):
        v["pos"][:, k] = np.stack([xs + c[0], h, ys + c[1]], 1)
        v["data"][:, k, 2] = ao_low if k < 2 else 255
    v["top"] = upper[:, None]
    v["data"][..., 0], v["data"][..., 1], v["data"][..., 3] = normal, biome[:, None], depth
    return v


def chunk_mesh(world: World, cx: int, cy: int):
    """Returns (land vertices, water vertices); every four vertices make one quad."""
    x0, y0 = cx * CHUNK, cy * CHUNK
    x1, y1 = min(x0 + CHUNK, world.size), min(y0 + CHUNK, world.size)
    g = _window(world.ground, x0, y0, x1, y1)
    w = _window(world.water, x0, y0, x1, y1)
    biome = world.biome[y0:y1, x0:x1].ravel()
    ny, nx = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:ny, 0:nx]
    xs, ys = (xx.ravel() + x0).astype(np.float32), (yy.ravel() + y0).astype(np.float32)

    def near(a, dx, dy):
        return a[1 + dy:1 + dy + ny, 1 + dx:1 + dx + nx]

    mid, mw = near(g, 0, 0), near(w, 0, 0)
    ground = mid.ravel() * LEVEL
    land = np.zeros((nx * ny, 4), VERTEX)
    for k, (ox, oy) in enumerate(CORNERS):
        land["pos"][:, k] = np.stack([xs + ox, ground, ys + oy], 1)
        sx, sy = ox * 2 - 1, oy * 2 - 1
        blocked = sum((near(g, dx, dy) > mid).astype(int) for dx, dy in ((sx, 0), (0, sy), (sx, sy)))
        land["data"][:, k, 2] = (255 - blocked * 46).ravel()
    land["top"] = ground[:, None]
    land["data"][..., 0], land["data"][..., 1] = 2, biome[:, None]
    land_parts, water_parts = [land], []

    wet = (mw != NO_WATER).ravel()
    surface = mw.ravel() * LEVEL - WATER_DROP
    if wet.any():
        v = np.zeros((int(wet.sum()), 4), VERTEX)
        for k, (ox, oy) in enumerate(CORNERS):
            v["pos"][:, k] = np.stack([xs[wet] + ox, surface[wet], ys[wet] + oy], 1)
        v["top"] = surface[wet][:, None]
        v["data"][..., 0], v["data"][..., 1], v["data"][..., 2] = 2, biome[wet][:, None], 255
        v["data"][..., 3] = np.clip(mw - mid, 0, 255).ravel()[wet][:, None]
        water_parts.append(v)

    for side in SIDES:
        ng, nw = near(g, *side[:2]), near(w, *side[:2])
        s = (mid > ng).ravel()
        if s.any():
            land_parts.append(_walls(ground[s], ng.ravel()[s] * LEVEL, xs[s], ys[s], side, biome[s], 150))
        s = (wet.reshape(ny, nx) & (nw != NO_WATER) & (nw < mw)).ravel()
        if s.any():        # waterfalls
            water_parts.append(_walls(surface[s], nw.ravel()[s] * LEVEL - WATER_DROP, xs[s], ys[s], side, biome[s], 255))
    return (np.concatenate(land_parts).ravel(),
            np.concatenate(water_parts).ravel() if water_parts else np.zeros(0, VERTEX))


def open_sea(size: int, reach: float = 900.0) -> np.ndarray:
    """Ocean from the world's edge to the horizon."""
    a, b, y = -reach, size + reach, -WATER_DROP
    v = np.zeros((4, 4), VERTEX)
    for q, (x0, z0, x1, z1) in enumerate(((a, a, b, 0), (a, size, b, b), (a, 0, 0, size), (size, 0, b, size))):
        v["pos"][q] = [(x0, y, z0), (x0, y, z1), (x1, y, z1), (x1, y, z0)]
    v["top"], v["data"] = y, (2, 0, 255, 9)
    return v.ravel()


def chunk_plants(world: World, cx: int, cy: int, index: dict[int, list[int]]) -> dict[int, np.ndarray]:
    """Plant instances by model id. Placement is a pure function of the seed and tile."""
    x0, y0 = cx * CHUNK, cy * CHUNK
    s = np.s_[y0:y0 + CHUNK, x0:x0 + CHUNK]
    veg = world.veg[s]
    rnd = np.random.default_rng([world.seed, cx, cy]).random((4, CHUNK, CHUNK))[:, :veg.shape[0], :veg.shape[1]]
    out = {}
    for kind in np.unique(veg):
        if not kind:
            continue
        ids = index[int(kind)]
        choice = (rnd[0] * len(ids)).astype(int)
        for k, model in enumerate(ids):
            y, x = np.nonzero((veg == kind) & (choice == k))
            if not len(x):
                continue
            a = np.zeros(len(x), INSTANCE)
            r = rnd[:, y, x]
            h = world.ground[s][y, x] * LEVEL
            if kind == Veg.LILY:
                h = world.water[s][y, x] * LEVEL - WATER_DROP + 0.01
            a["pos"] = np.stack([x + x0 + .5 + (r[1] - .5) * .42, h, y + y0 + .5 + (r[2] - .5) * .42], 1)
            a["scale"] = world.veg_size[s][y, x]
            a["turn"] = np.floor(r[3] * 4) * np.pi / 2
            a["hue"] = (r[3] * 4) % 1
            out[model] = a
    return out
