"""3D voxel culture banner models, reusing the instanced part-tint shader (PEOPLE_VS / PEOPLE_FS).

Part ids match PEOPLE_FS:
  1 = trim/emblem (skin_col)
  2 = finial/cap  (hair_col)
  3 = banner cloth (cloth_col)
  4 = stone base  (boots_col)
  5 = wooden pole (wood_col)
"""
from __future__ import annotations

import numpy as np

from ..voxels import Model

PART_TRIM = 1
PART_FINIAL = 2
PART_CLOTH = 3
PART_BASE = 4
PART_POLE = 5


def _hex_linear(h: str) -> tuple[float, float, float]:
    return tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))


# (cloth, trim/emblem, finial) — 6 distinct heraldic palettes per culture style
BANNER_STYLES = (
    (_hex_linear("2d5ea8"), _hex_linear("f2c94c"), _hex_linear("d9a738")),   # cobalt & gold
    (_hex_linear("b03b35"), _hex_linear("f5ead2"), _hex_linear("c9b38c")),   # crimson & cream
    (_hex_linear("3a7846"), _hex_linear("e5b84b"), _hex_linear("b58c36")),   # forest & amber
    (_hex_linear("c4852d"), _hex_linear("2e2a28"), _hex_linear("7c736b")),   # ochre & charcoal
    (_hex_linear("6d4587"), _hex_linear("dce0ea"), _hex_linear("9ea5b8")),   # plum & silver
    (_hex_linear("2e8082"), _hex_linear("f7f2e3"), _hex_linear("c8beaa")),   # teal & ivory
)


def banner_model(frame: int = 0) -> Model:
    """Tall wooden banner pole on a stone plinth with a gently fluttering flag (frame 0 or 1)."""
    g = np.zeros((10, 20, 5), np.uint8)
    # Stone plinth
    g[1:4, 0:2, 1:4] = PART_BASE
    g[2, 2, 2] = PART_BASE
    # Wooden pole
    g[2, 2:19, 2] = PART_POLE
    # Gold/metal finial
    g[2, 19, 2] = PART_FINIAL
    # Top crossbar
    g[2:9, 17, 2] = PART_POLE
    # Hanging/fluttering banner cloth
    wave = 1 if frame else 0
    for x in range(3, 9):
        z = 2 + (wave if x >= 6 else 0)
        g[x, 11:17, z] = PART_CLOTH
        # Swallowtail bottom
        if x in (3, 4, 7, 8):
            g[x, 10, z] = PART_CLOTH
    # Emblem / trim stripe
    g[5:7, 13:15, 2 + wave] = PART_TRIM
    g[3:9, 16, 2] = PART_TRIM
    return Model(f"banner_{frame}", g, 0.12)
