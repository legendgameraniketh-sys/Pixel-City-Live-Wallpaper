"""3D voxel building models by kind and construction stage, plus night windows and road slabs.

Grid axes are [x, y(up), z]; values are part ids:
  0 = empty, 1 = wood, 2 = stone, 3 = clay/plaster, 4 = thatch/roof,
  5 = soil/grain, 6 = window (glows warm at night), 7 = fire/ember, 8 = green crop
"""
from __future__ import annotations

import numpy as np

from ..voxels import Model

PART_WOOD = 1
PART_STONE = 2
PART_CLAY = 3
PART_ROOF = 4
PART_SOIL = 5
PART_WINDOW = 6
PART_FIRE = 7
PART_CROP = 8

KINDS = ("campfire", "shelter", "hut", "storage", "farm", "well")
STAGES = ("site", "frame", "done")


def _hex_linear(h: str) -> tuple[float, float, float]:
    return tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))


PART_COLOURS = {
    PART_WOOD: _hex_linear("7a5130"),
    PART_STONE: _hex_linear("8f8b88"),
    PART_CLAY: _hex_linear("d9c7a3"),
    PART_ROOF: _hex_linear("b87b3d"),
    PART_SOIL: _hex_linear("5e432d"),
    PART_WINDOW: _hex_linear("243144"),   # unlit daytime glass
    PART_FIRE: _hex_linear("ff8c24"),
    PART_CROP: _hex_linear("88b846"),
}
WINDOW_LIT = (2.6, 1.75, 0.72)            # warm lantern glow at night
FIRE_LIT = (3.0, 1.35, 0.32)              # bright hearth glow
ROAD_COLOUR = _hex_linear("8a7152")


def _campfire(stage: str) -> Model:
    g = np.zeros((7, 5, 7), np.uint8)
    # Ring of stones
    for x, z in ((2, 1), (3, 1), (4, 1), (1, 2), (5, 2), (1, 3), (5, 3), (1, 4), (5, 4), (2, 5), (3, 5), (4, 5)):
        g[x, 0, z] = PART_STONE
    if stage in ("frame", "done"):
        g[2:5, 0, 3] = PART_WOOD
        g[3, 0, 2:5] = PART_WOOD
        g[2, 1, 2] = g[4, 1, 4] = PART_WOOD
    if stage == "done":
        g[3, 1, 3] = PART_FIRE
        g[2, 1, 3] = g[4, 1, 3] = g[3, 1, 2] = g[3, 1, 4] = PART_FIRE
        g[3, 2:4, 3] = PART_FIRE
    return Model(f"campfire_{stage}", g, 0.12)


def _shelter(stage: str) -> Model:
    g = np.zeros((10, 9, 9), np.uint8)
    # Corner stakes
    for x, z in ((1, 1), (8, 1), (1, 7), (8, 7)):
        g[x, 0:2 if stage == "site" else 5, z] = PART_WOOD
    if stage == "frame":
        g[1:9, 4, 1] = PART_WOOD
        g[1:9, 2, 7] = PART_WOOD
        for x in (1, 4, 5, 8):
            g[x, 4, 1:4] = PART_WOOD
            g[x, 3, 4:7] = PART_WOOD
    elif stage == "done":
        # Timber back wall
        g[1:9, 0:5, 1] = PART_WOOD
        g[1:9, 0:2, 2] = PART_WOOD
        # Side uprights
        g[1, 0:4, 1:7] = PART_WOOD
        g[8, 0:4, 1:7] = PART_WOOD
        # Sloped thatch/wood lean-to roof
        for z in range(0, 9):
            y = min(7, max(3, 7 - (z // 2)))
            g[0:10, y, z] = PART_ROOF
    return Model(f"shelter_{stage}", g, 0.14)


def _hut(stage: str) -> Model:
    g = np.zeros((12, 13, 12), np.uint8)
    # Stone foundation ring
    g[1:11, 0, 1:11] = PART_STONE
    g[2:10, 0, 2:10] = 0
    if stage == "site":
        g[1:11, 1, 1] = PART_STONE
        g[1:11, 1, 10] = PART_STONE
        return Model("hut_site", g, 0.145)

    # Timber corner posts
    for x, z in ((1, 1), (10, 1), (1, 10), (10, 10)):
        g[x, 1:7, z] = PART_WOOD
    # Wall beams
    g[1:11, 6, 1] = g[1:11, 6, 10] = PART_WOOD
    g[1, 6, 1:11] = g[10, 6, 1:11] = PART_WOOD
    if stage == "frame":
        # Rafters
        for x in (1, 5, 6, 10):
            for step in range(6):
                g[x, 6 + step, 1 + step] = PART_WOOD
                g[x, 6 + step, 10 - step] = PART_WOOD
        return Model("hut_frame", g, 0.145)

    # Finished walls (clay/plaster with dark wood corners)
    g[2:10, 1:6, 1] = PART_CLAY
    g[2:10, 1:6, 10] = PART_CLAY
    g[1, 1:6, 2:10] = PART_CLAY
    g[10, 1:6, 2:10] = PART_CLAY
    # Doorway on +z side
    g[5:7, 1:4, 10] = PART_WOOD
    # Warm glowing night windows on three sides!
    g[3:4, 3:5, 10] = PART_WINDOW
    g[8:9, 3:5, 10] = PART_WINDOW
    g[1, 3:5, 5:7] = PART_WINDOW
    g[10, 3:5, 5:7] = PART_WINDOW
    g[5:7, 3:5, 1] = PART_WINDOW
    # Pitched gable roof
    for step in range(6):
        y = 6 + step
        z0 = max(0, step)
        z1 = min(11, 11 - step)
        g[0:12, y, z0] = PART_ROOF
        g[0:12, y, z1] = PART_ROOF
        if step > 0 and z0 + 1 < z1:
            g[1, y, z0 + 1:z1] = PART_CLAY
            g[10, y, z0 + 1:z1] = PART_CLAY
    g[0:12, 11, 5:7] = PART_ROOF
    # Stone chimney
    g[8:10, 7:13, 2:4] = PART_STONE
    return Model("hut_done", g, 0.145)


def _storage(stage: str) -> Model:
    g = np.zeros((11, 10, 10), np.uint8)
    g[1:10, 0, 1:9] = PART_STONE
    if stage == "site":
        return Model("storage_site", g, 0.145)
    for x, z in ((1, 1), (9, 1), (1, 8), (9, 8)):
        g[x, 1:6, z] = PART_WOOD
    if stage == "frame":
        g[1:10, 5, 1] = g[1:10, 5, 8] = PART_WOOD
        g[1, 5, 1:9] = g[9, 5, 1:9] = PART_WOOD
        return Model("storage_frame", g, 0.145)
    # Sturdy timber walls
    g[1:10, 1:6, 1] = PART_WOOD
    g[1:10, 1:6, 8] = PART_WOOD
    g[1, 1:6, 1:9] = PART_WOOD
    g[9, 1:6, 1:9] = PART_WOOD
    # Door & small glowing vent window
    g[4:7, 1:4, 8] = PART_CLAY
    g[2, 3:4, 8] = PART_WINDOW
    # Low pitched roof
    for step in range(4):
        g[0:11, 6 + step, step:10 - step] = PART_ROOF
    return Model("storage_done", g, 0.145)


def _farm(stage: str) -> Model:
    g = np.zeros((12, 4, 12), np.uint8)
    # Furrowed soil bed
    g[1:11, 0, 1:11] = PART_SOIL
    # Corner fence posts
    for x in (0, 11):
        for z in (0, 11):
            g[x, 0:2, z] = PART_WOOD
    if stage in ("frame", "done"):
        # Side fence rails
        g[1:11, 1, 0] = g[1:11, 1, 11] = PART_WOOD
        g[0, 1, 1:11] = g[11, 1, 1:11] = PART_WOOD
    if stage == "frame":
        for z in (2, 4, 6, 8, 10):
            g[2:10, 1, z] = PART_CROP
    elif stage == "done":
        for z in (2, 4, 6, 8, 10):
            g[2:10, 1:3, z] = PART_CROP
            g[2:10:2, 2, z] = PART_SOIL
    return Model(f"farm_{stage}", g, 0.125)


def _well(stage: str) -> Model:
    g = np.zeros((8, 10, 8), np.uint8)
    for x in range(2, 6):
        for z in range(2, 6):
            if x in (2, 5) or z in (2, 5):
                g[x, 0:1 if stage == "site" else 2, z] = PART_STONE
    if stage == "done":
        g[2, 2:7, 3] = PART_WOOD
        g[5, 2:7, 3] = PART_WOOD
        g[1:7, 7, 2:6] = PART_ROOF
        g[2:6, 8, 3:5] = PART_ROOF
    return Model(f"well_{stage}", g, 0.125)


def _road_slab() -> Model:
    g = np.zeros((8, 1, 8), np.uint8)
    g[:, 0, :] = PART_SOIL
    return Model("road_slab", g, 0.125)


def building_library() -> dict[tuple[str, str], Model]:
    """Return voxel models keyed by (kind, stage), plus ('road', 'done')."""
    builders = {
        "campfire": _campfire,
        "shelter": _shelter,
        "hut": _hut,
        "storage": _storage,
        "farm": _farm,
        "well": _well,
    }
    out = {
        (kind, stage): builders[kind](stage)
        for kind in KINDS
        for stage in STAGES
    }
    out[("road", "done")] = _road_slab()
    return out
