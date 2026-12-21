"""3D voxel animal models (deer, sheep, fox) with idle/walk gait frames.

Reuses PEOPLE_VS / PEOPLE_FS part ids:
  1 = accent/belly/tail tip (skin_col)
  2 = ears/face/muzzle      (hair_col)
  3 = main body coat        (cloth_col)
  4 = hooves/dark legs      (boots_col)
  5 = antlers               (wood_col)
"""
from __future__ import annotations

import numpy as np

from ..voxels import Model

PART_ACCENT = 1
PART_FACE = 2
PART_BODY = 3
PART_LEG = 4
PART_ANTLER = 5

SPECIES = ("deer", "sheep", "fox")
FRAMES = ("idle", "walk")


def _hex_linear(h: str) -> tuple[float, float, float]:
    return tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))


# (body, accent, face)
ANIMAL_COLOURS = {
    "deer": (_hex_linear("a67449"), _hex_linear("ede4d3"), _hex_linear("6e4a2d")),
    "sheep": (_hex_linear("ece8dc"), _hex_linear("d5cfc0"), _hex_linear("3d3835")),
    "fox": (_hex_linear("cc5a24"), _hex_linear("f2ece1"), _hex_linear("33231c")),
}


def _build_deer(walk: bool) -> Model:
    g = np.zeros((5, 10, 9), np.uint8)
    s = 1 if walk else 0
    # Four slender legs
    g[1, 0:4, 2 + s] = PART_LEG
    g[3, 0:4, 2 - s] = PART_LEG
    g[1, 0:4, 6 - s] = PART_LEG
    g[3, 0:4, 6 + s] = PART_LEG
    # Body
    g[1:4, 4:6, 2:7] = PART_BODY
    g[1:4, 4, 3:6] = PART_ACCENT
    # Pale tail
    g[2, 5, 1] = PART_ACCENT
    # Neck & head
    g[2, 6:8, 6:8] = PART_BODY
    g[1:4, 7:9, 6:8] = PART_BODY
    g[2, 7, 8] = PART_FACE
    # Antlers
    g[1, 9, 6] = PART_ANTLER
    g[3, 9, 6] = PART_ANTLER
    return Model(f"deer_{int(walk)}", g, 0.095)


def _build_sheep(walk: bool) -> Model:
    g = np.zeros((6, 7, 8), np.uint8)
    s = 1 if walk else 0
    g[1, 0:2, 2 + s] = PART_LEG
    g[4, 0:2, 2 - s] = PART_LEG
    g[1, 0:2, 5 - s] = PART_LEG
    g[4, 0:2, 5 + s] = PART_LEG
    # Fluffy wool body
    g[1:5, 2:5, 1:7] = PART_BODY
    g[2:4, 5, 2:6] = PART_ACCENT
    # Dark face
    g[2:4, 3:5, 7] = PART_FACE
    return Model(f"sheep_{int(walk)}", g, 0.095)


def _build_fox(walk: bool) -> Model:
    g = np.zeros((5, 6, 9), np.uint8)
    s = 1 if walk else 0
    g[1, 0:2, 3] = PART_LEG
    g[3, 0:2, 3 + s] = PART_LEG
    g[1, 0:2, 6 - s] = PART_LEG
    g[3, 0:2, 6] = PART_LEG
    # Body
    g[1:4, 2:4, 3:7] = PART_BODY
    # Fluffy white-tipped tail
    g[2, 2:4, 1:3] = PART_BODY
    g[2, 3, 0] = PART_ACCENT
    # Head & pointed ears
    g[1:4, 3:5, 6:8] = PART_BODY
    g[2, 3, 8] = PART_ACCENT
    g[1, 5, 7] = PART_FACE
    g[3, 5, 7] = PART_FACE
    return Model(f"fox_{int(walk)}", g, 0.090)


def animal_library() -> dict[tuple[str, str], Model]:
    builders = {"deer": _build_deer, "sheep": _build_sheep, "fox": _build_fox}
    return {
        (sp, frame): builders[sp](frame == "walk")
        for sp in SPECIES
        for frame in FRAMES
    }
