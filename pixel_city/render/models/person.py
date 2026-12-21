"""3D voxel people models: ages (child, adult, elder) and walk frames.

Grid axes are [x, y(up), z]; values are part ids:
  0 = empty, 1 = skin, 2 = hair, 3 = cloth, 4 = boots/trousers, 5 = wood (walking stick)
"""
from __future__ import annotations

import numpy as np

from ..voxels import Model

PART_SKIN = 1
PART_HAIR = 2
PART_CLOTH = 3
PART_BOOTS = 4
PART_WOOD = 5

# Linear-ready sRGB hex palettes matching citizens.py counts
SKIN_HEX = ("f3cfb0", "dfad88", "b67c52", "7d5034")
HAIR_HEX = ("2e211a", "6b4426", "b88a44", "96422b")
HAIR_ELDER_HEX = ("c8cbd1", "b2b5bc", "dcdde0", "9ea2aa")
CLOTH_HEX = ("3b6ea5", "b84a42", "5a8f4d", "c98a36", "7c5491", "468e8f")
BOOTS_HEX = "4a3a2f"


def _hex_linear(h: str) -> tuple[float, float, float]:
    return tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))


SKIN_COLOURS = [_hex_linear(h) for h in SKIN_HEX]
HAIR_COLOURS = [_hex_linear(h) for h in HAIR_HEX]
HAIR_ELDER_COLOURS = [_hex_linear(h) for h in HAIR_ELDER_HEX]
CLOTH_COLOURS = [_hex_linear(h) for h in CLOTH_HEX]
BOOTS_COLOUR = _hex_linear(BOOTS_HEX)

STAGES = ("child", "adult", "elder")
FRAMES = ("idle", "left", "right")


def _build_adult(step: int) -> Model:
    """step: 0 idle, -1 left leg forward, +1 right leg forward."""
    g = np.zeros((6, 13, 5), np.uint8)
    # Legs (z=2 centered)
    left_z = 2 + step
    right_z = 2 - step
    # Left leg (x=1..2)
    g[1:3, 0, left_z] = PART_BOOTS
    g[1:3, 1:4, max(1, min(3, left_z))] = PART_BOOTS
    # Right leg (x=3..4)
    g[3:5, 0, right_z] = PART_BOOTS
    g[3:5, 1:4, max(1, min(3, right_z))] = PART_BOOTS
    # Torso / tunic
    g[1:5, 4:8, 1:4] = PART_CLOTH
    # Arms swing opposite to legs
    la_z = 2 - step
    ra_z = 2 + step
    g[0, 5:8, max(1, min(3, la_z))] = PART_CLOTH
    g[0, 4, max(1, min(3, la_z))] = PART_SKIN
    g[5, 5:8, max(1, min(3, ra_z))] = PART_CLOTH
    g[5, 4, max(1, min(3, ra_z))] = PART_SKIN
    # Neck & head
    g[2:4, 8, 2] = PART_SKIN
    g[1:5, 9:12, 1:4] = PART_SKIN
    # Hair cap (back and top)
    g[1:5, 12, 1:4] = PART_HAIR
    g[1:5, 10:12, 1] = PART_HAIR
    g[1, 11, 2] = PART_HAIR
    g[4, 11, 2] = PART_HAIR
    return Model(f"adult_{step}", g, 0.095)


def _build_child(step: int) -> Model:
    """Smaller, slightly larger head proportion."""
    g = np.zeros((6, 10, 5), np.uint8)
    lz = max(1, min(3, 2 + step))
    rz = max(1, min(3, 2 - step))
    g[1:3, 0:2, lz] = PART_BOOTS
    g[3:5, 0:2, rz] = PART_BOOTS
    g[1:5, 2:5, 1:4] = PART_CLOTH
    g[0, 3:5, max(1, min(3, 2 - step))] = PART_CLOTH
    g[0, 2, max(1, min(3, 2 - step))] = PART_SKIN
    g[5, 3:5, max(1, min(3, 2 + step))] = PART_CLOTH
    g[5, 2, max(1, min(3, 2 + step))] = PART_SKIN
    g[1:5, 5:9, 1:4] = PART_SKIN
    g[1:5, 9, 1:4] = PART_HAIR
    g[1:5, 7:9, 1] = PART_HAIR
    return Model(f"child_{step}", g, 0.088)


def _build_elder(step: int) -> Model:
    """Slightly hunched adult with a wooden walking stick."""
    g = np.zeros((7, 12, 5), np.uint8)
    lz = max(1, min(3, 2 + step))
    rz = max(1, min(3, 2 - step))
    g[1:3, 0, lz] = PART_BOOTS
    g[1:3, 1:3, 2] = PART_BOOTS
    g[3:5, 0, rz] = PART_BOOTS
    g[3:5, 1:3, 2] = PART_BOOTS
    g[1:5, 3:7, 1:4] = PART_CLOTH
    g[0, 4:7, 2] = PART_CLOTH
    g[0, 3, 2] = PART_SKIN
    # Right arm holds cane
    g[5, 4:7, 2] = PART_CLOTH
    g[5, 4, 3] = PART_SKIN
    g[6, 0:5, 3] = PART_WOOD
    # Slightly forward head
    g[1:5, 7:10, 1:4] = PART_SKIN
    g[1:5, 10, 1:4] = PART_HAIR
    g[1:5, 8:10, 1] = PART_HAIR
    return Model(f"elder_{step}", g, 0.092)


def people_library() -> dict[tuple[str, str], Model]:
    """Return voxel models keyed by (stage, frame)."""
    builders = {"child": _build_child, "adult": _build_adult, "elder": _build_elder}
    step_map = {"idle": 0, "left": -1, "right": 1}
    return {
        (stage, frame): builders[stage](step_map[frame])
        for stage in STAGES
        for frame in FRAMES
    }
