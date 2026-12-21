"""Hand-written voxel models for everything that grows. Grid axes are [x, y(up), z]; 0 is empty."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..world.defs import Veg
from .palette import M

VERTEX = np.dtype([("pos", "<f4", 3), ("normal", "u1"), ("mat", "u1"), ("sway", "u1"), ("rnd", "u1")])
# +x -x +y -y +z -z, counter-clockwise seen from outside
NORMALS = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
QUADS = np.array([
    [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)], [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)],
    [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)], [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],
    [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)]], np.float32)


@dataclass
class Model:
    name: str
    grid: np.ndarray
    voxel: float
    sway: float = 0.0
    core: np.ndarray | None = None     # trunk meshed apart, so it shows when leaves have fallen


def filled(solid: np.ndarray) -> np.ndarray:
    """Hollows nobody can look into count as solid, so their walls are not drawn."""
    outside = np.zeros_like(solid)
    outside[0, 0, 0] = True
    while True:
        grown = outside.copy()
        for axis in range(3):
            for step in (1, -1):
                grown |= np.roll(outside, step, axis)       # wraps around only through the empty border
        grown &= ~solid
        if (grown == outside).all():
            return ~outside
        outside = grown


def mesh(grid, voxel, sway=0.0, underside=False) -> np.ndarray:
    """Exposed faces only, four vertices each."""
    solid = filled(np.pad(grid > 0, 1))
    rnd = np.random.default_rng(5).integers(0, 255, grid.shape)
    sx, sy, sz = grid.shape
    out = []
    for f, (dx, dy, dz) in enumerate(NORMALS):
        if f == 3 and not underside:
            continue
        hidden = solid[1 + dx:1 + dx + sx, 1 + dy:1 + dy + sy, 1 + dz:1 + dz + sz]
        cells = np.argwhere((grid > 0) & ~hidden)
        if not len(cells):
            continue
        v = np.zeros((len(cells), 4), VERTEX)
        p = (cells[:, None, :] + QUADS[f][None]).astype(np.float32)
        v["pos"] = (p - (sx / 2, 0, sz / 2)) * voxel
        i = tuple(cells.T)
        v["normal"], v["mat"], v["rnd"] = f, (grid[i] - 1)[:, None], rnd[i][:, None]
        v["sway"] = np.clip(p[..., 1] / max(sy, 1) * 255 * sway, 0, 255)
        out.append(v)
    return np.concatenate(out).ravel()


def model_mesh(m: Model) -> np.ndarray:
    parts = [mesh(m.grid, m.voxel, m.sway, m.name.startswith("cloud"))]
    if m.core is not None:
        parts.append(mesh(m.core, m.voxel, m.sway))
    return np.concatenate(parts)


def halve(m: Model) -> Model:
    """Distant version: voxels twice the size, so roughly a quarter of the faces."""
    def down(g):
        g = np.pad(g, [(0, s % 2) for s in g.shape])
        a, b, c = (s // 2 for s in g.shape)
        cells = g.reshape(a, 2, b, 2, c, 2).transpose(0, 2, 4, 1, 3, 5).reshape(a, b, c, 8)
        s = np.sort(cells, -1)
        return np.where((cells > 0).sum(-1) >= 3, s[..., 6], 0).astype(np.uint8)
    core = m.core
    if core is not None:          # one-voxel trunks would vanish: thicken first
        core = down(np.maximum.reduce([core, np.roll(core, 1, 0), np.roll(core, 1, 2)]))
    return Model(m.name, down(m.grid), m.voxel * 2, m.sway, core)


# ---- building blocks -----------------------------------------------------------
def _grid(x, y, z=None):
    return np.zeros((x, y, z or x), np.uint8)


def _blob(g, c, r, shades, rng, rough=0.16, flat=0.0):
    """Leafy ellipsoid; shades run from dark underside to sunlit top."""
    x, y, z = np.ogrid[:g.shape[0], :g.shape[1], :g.shape[2]]
    d = np.sqrt(((x - c[0]) / r[0])**2 + ((y - c[1]) / r[1])**2 + ((z - c[2]) / r[2])**2)
    inside = d + rng.normal(0, rough, g.shape) * (d > 0.7) < 1
    if flat:
        inside &= (y - c[1]) > -r[1] * flat
    level = np.clip(((y - c[1]) / r[1] * 0.5 + 0.5) + rng.normal(0, 0.13, g.shape), 0, 0.999)
    g[inside] = np.array([M[s] + 1 for s in shades], np.uint8)[(level * len(shades)).astype(int)][inside]


def _line(g, a, b, mat):
    n = int(max(abs(np.subtract(a, b)))) + 1
    for p in np.linspace(a, b, n).round().astype(int):
        if all(0 <= q < s for q, s in zip(p, g.shape)):
            g[tuple(p)] = M[mat] + 1


def _broadleaf(name, rng, shades, bark, trunk, spread, height, blobs, v, mark=None):
    n = 17
    top = trunk + height + 3
    leaves, wood = _grid(n, top), _grid(n, top)
    c = n // 2
    wood[c:c + 2, :trunk + 2, c:c + 2] = M[bark] + 1
    for dx, dz in ((-1, 0), (2, 1), (0, 2), (1, -1)):
        wood[c + dx, 0, c + dz] = M[bark] + 1
    if mark:
        for y in range(1, trunk + 2, 2):
            wood[c + rng.integers(2), y, c + rng.integers(2)] = M[mark] + 1
    else:
        wood[c, :trunk, c] = M["bark_dark"] + 1
    mid = trunk + height * 0.5
    _blob(leaves, (c + .5, mid, c + .5), (spread * .86, height * .5, spread * .86), shades, rng)
    for k in range(blobs):
        a = 2 * np.pi * (k + rng.random() * .5) / blobs
        o = spread * .48
        p = (c + .5 + np.cos(a) * o, mid + rng.uniform(-.14, .22) * height, c + .5 + np.sin(a) * o)
        _blob(leaves, p, (spread * .56, height * .34, spread * .56), shades, rng)
        bough = tuple(int(q) for q in p)
        _line(wood, (c, trunk, c), bough, bark)
        _line(wood, bough, (int(p[0] + np.cos(a)), int(p[1] + 2), int(p[2] + np.sin(a))), bark)
    return Model(name, leaves, v, 0.5, wood)


def _pine(name, rng, tall, v):
    g, wood = _grid(13, tall), _grid(13, tall)
    c = 6
    wood[c, :tall - 4, c] = M["bark"] + 1
    wood[c, 0, c - 1] = wood[c + 1, 0, c] = wood[c - 1, 0, c] = M["bark_dark"] + 1
    x, z = np.ogrid[:13, :13]
    d = np.hypot(x - c, z - c)
    for y in range(3, tall):
        tier = (y - 3) % 4
        f = (tall - y) / (tall - 3)
        r = 0.4 + 5.6 * f ** 0.85 * (1 - 0.40 * tier / 4)
        ring = d + rng.normal(0, .28, d.shape) < r
        shade = "pine_dark" if tier == 0 else "pine" if tier < 3 else "pine_light"
        layer = g[:, y]
        layer[ring] = M[shade] + 1
        layer[ring & (rng.random(d.shape) < .14)] = M["pine_light"] + 1
    return Model(name, g, v, 0.35, wood)


def _willow(rng):
    m = _broadleaf("willow", rng, ("willow", "willow", "willow_light"), "bark", 6, 8.2, 7, 5, .16)
    g = m.grid
    for x in range(17):
        for z in range(17):
            col = np.flatnonzero(g[x, :, z])
            if len(col) and np.hypot(x - 8.5, z - 8.5) > 4.5 and rng.random() < .62:
                g[x, max(1, col[0] - rng.integers(3, 7)):col[0], z] = M[["willow", "willow_light"][rng.integers(2)]] + 1
    return m


def _bush(name, rng, berries=False):
    g = _grid(9, 7)
    _blob(g, (4, 2.2, 4), (4.1, 3.6, 4.1), ("bush", "bush", "bush_light"), rng, .2)
    if berries:
        g[(g > 0) & (rng.random(g.shape) < .17)] = M["berry"] + 1
    return Model(name, g, .105, .25)


def _tuft(name, rng, mat, n, tall, v, head=None, flower=False):
    g = _grid(9, tall + 2)
    for _ in range(n):
        x, z, h = int(rng.integers(1, 8)), int(rng.integers(1, 8)), int(rng.integers(max(2, tall // 2), tall + 1))
        g[x, :h, z] = M[mat] + 1
        if flower:
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                g[x + dx, h, z + dz] = M["petal"] + 1
            g[x, h, z] = M["birch_light"] + 1
        elif head:
            g[x, h - 2:h + 1, z] = M[head] + 1
    return Model(name, g, v, 0.9)


def _stone(name, rng, n, v):
    g = _grid(n, n)
    h = n * .36
    shades = ("stone_dark", "stone", "stone_light")
    _blob(g, (n / 2 - .5, h * .5, n / 2 - .5), (n * .46, h * 1.25, n * .4), shades, rng, .09)
    _blob(g, (n * .68, h * .2, n * .62), (n * .27, h * .9, n * .27), shades, rng, .09)
    top = (g > 0) & ~np.pad(g > 0, ((0, 0), (0, 1), (0, 0)))[:, 1:, :]
    g[top & (rng.random(g.shape) < .22)] = M["moss"] + 1
    return Model(name, g, v)


def _log():
    g = _grid(14, 4, 4)
    g[:, 0:3, 0:3] = M["bark"] + 1
    g[:, 2, 1] = M["moss"] + 1
    g[[0, -1], 0:3, 0:3] = M["wood_cut"] + 1
    g[[0, -1], 1, 1] = M["bark"] + 1
    g[4, 3, 1] = g[9, 1, 3] = M["bark_dark"] + 1
    return Model("log", g, .11)


def _mushroom():
    g = _grid(9, 6)
    for x, z, h in ((3, 3, 3), (6, 6, 2), (6, 2, 1)):
        g[x, :h, z] = M["birch_bark"] + 1
        g[x - 1:x + 2, h, z - 1:z + 2] = M["cap"] + 1
        g[x, h + 1, z] = M["cap"] + 1
        g[x - 1, h, z] = g[x + 1, h, z + 1] = M["cap_spot"] + 1
    return Model("mushroom", g, .075)


def _lily():
    g = _grid(12, 3)
    x, z = np.ogrid[:12, :12]
    for cx, cz, r in ((3, 4, 2.7), (8.5, 8, 2.4), (9, 2.5, 1.7)):
        g[:, 0][np.hypot(x - cx, z - cz) < r] = M["lily"] + 1
    for fx, fz in ((3, 4), (2, 4), (4, 4), (3, 3), (3, 5)):
        g[fx, 1, fz] = M["lily_flower"] + 1
    g[3, 2, 4] = M["birch_light"] + 1
    return Model("lily", g, .08)


def _cloud(i, rng):
    g = _grid(26, 7, 16)
    for _ in range(6):
        r = rng.uniform(3, 5.5)
        _blob(g, (rng.uniform(6, 20), 1.5, rng.uniform(5, 11)), (r * 1.35, r * .8, r), ("cloud",), rng, .05, .3)
    return Model(f"cloud{i}", g, .55)


def library() -> tuple[list[Model], dict[int, list[int]]]:
    """All models, and which models each plant kind may use. Key -1 holds the clouds."""
    r = np.random.default_rng(42)
    oak, birch = ("oak_dark", "oak", "oak_light"), ("birch", "birch", "birch_light")
    blossom = ("blossom_dark", "blossom", "blossom_light")
    by_kind = {
        Veg.OAK: [_broadleaf("oak1", r, oak, "bark", 5, 7.4, 10, 5, .155),
                  _broadleaf("oak2", r, oak, "bark", 4, 6.8, 9, 4, .15)],
        Veg.BIRCH: [_broadleaf("birch1", r, birch, "birch_bark", 7, 4.8, 11, 3, .15, "birch_mark"),
                    _broadleaf("birch2", r, birch, "birch_bark", 6, 4.4, 9, 3, .15, "birch_mark")],
        Veg.PINE: [_pine("pine1", r, 20, .15), _pine("pine2", r, 16, .15)],
        Veg.WILLOW: [_willow(r)],
        Veg.BLOSSOM: [_broadleaf("blossom", r, blossom, "bark", 5, 7, 8, 5, .145)],
        Veg.BUSH: [_bush("bush", r)], Veg.BERRY: [_bush("berry", r, True)],
        Veg.FLOWERS: [_tuft("flowers1", r, "stem", 6, 4, .075, flower=True),
                      _tuft("flowers2", r, "stem", 4, 3, .085, flower=True)],
        Veg.GRASS: [_tuft("grass1", r, "blade", 15, 4, .08), _tuft("grass2", r, "blade", 10, 3, .08)],
        Veg.REEDS: [_tuft("reeds", r, "reed", 13, 10, .085, "reed_head")],
        Veg.ROCK: [_stone("rock", r, 7, .085)], Veg.BOULDER: [_stone("boulder", r, 12, .12)],
        Veg.LILY: [_lily()], Veg.LOG: [_log()], Veg.MUSHROOM: [_mushroom()],
    }
    models, index = [], {}
    for kind, ms in by_kind.items():
        index[int(kind)] = list(range(len(models), len(models) + len(ms)))
        models += ms
    index[-1] = list(range(len(models), len(models) + 4))
    models += [_cloud(i, r) for i in range(4)]
    return models, index
