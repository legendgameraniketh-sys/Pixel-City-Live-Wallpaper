"""Every colour in the world, per season. Shaders receive the blended result each frame."""
import numpy as np


def _c(h):
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


# name: one colour all year, or (spring, summer, autumn, winter)
COLOURS = {
    # ground tops: the first 13 follow Biome ids exactly
    "ocean": "c9b88a", "beach": "ecd9a0",
    "grassland": ("86bf52", "7db548", "a9a64c", "8f9c62"),
    "meadow": ("9bd05c", "8fc653", "bdb157", "99a46a"),
    "forest": ("5f9f48", "549442", "94893f", "6f7f52"),
    "conifer": ("4f8a56", "488453", "5f8052", "587a5e"),
    "marsh": ("6d9550", "668f4b", "85854a", "73805a"),
    "heath": ("b9b05e", "c4b45c", "b99a52", "a39a6e"),
    "rock": "9a948f", "alpine": ("93ab72", "90ab6c", "a39d6c", "949a80"),
    "snowcap": "f0f4fb", "river": "a89a72", "lake": "97906c",
    # cliff sides
    "dirt": "9a6f48", "dirt_dark": "7a5539", "cliff": "8a8285", "cliff_dark": "6d676f", "sand_side": "d4bb80",
    # wood
    "bark": "6e4c33", "bark_dark": "553927", "birch_bark": "e6e0d2", "birch_mark": "4b4340", "wood_cut": "c79a62",
    # evergreen
    "pine_light": ("4f9a5c", "478f56", "4a8a55", "4a8460"), "pine": ("38794c", "327146", "357046", "366c4d"),
    "pine_dark": ("2a5f40", "265839", "28573a", "29553f"),
    # deciduous (these fall): keep contiguous from oak_light to blossom_dark
    "oak_light": ("93cf58", "7fc04c", "eda23c", "a98552"), "oak": ("6fb34a", "5ba03f", "d97a2e", "8d6c45"),
    "oak_dark": ("4f8e3d", "417f36", "b3552a", "74573a"),
    "birch_light": ("b8dd6c", "a5d35c", "f7d553", "b79c62"), "birch": ("93c455", "7fb748", "e8b53a", "9c8352"),
    "willow_light": ("b2d471", "9cc760", "d9c95a", "a3955f"), "willow": ("86b257", "70a24b", "b9a748", "877b50"),
    "blossom_light": ("ffd3e2", "8fca62", "f08a5a", "a98663"), "blossom": ("f7a8c6", "6cae50", "d9643f", "8c6b50"),
    "blossom_dark": ("dd7fa8", "4f8f42", "b04832", "70543f"),
    # undergrowth
    "bush_light": ("84bd56", "73b04c", "b5a247", "7f8a5c"), "bush": ("5d9645", "4d883d", "8f7f3b", "63704b"),
    "berry": ("d8566a", "d23350", "8b3157", "7b5a52"),
    "blade": ("9dd45f", "93c552", "c8b75a", "a9a678"), "reed": ("93b35a", "86a850", "c2a658", "b09c6a"),
    "reed_head": "7d4f30", "stem": ("6faa4a", "62a042", "90903f", "85805a"),
    "stone_light": "b9b4b0", "stone": "96918f", "stone_dark": "75717a", "moss": ("7fa653", "76a04c", "8d914c", "7f8a66"),
    "lily": ("62ad62", "559f58", "85964e", "6a8060"), "lily_flower": ("fbe9f3", "ffd9ec", "d9c7a8", "8a8468"),
    "cap": "d9503f", "cap_spot": "fbeedd", "cloud": "ffffff",
    "petal": "ffffff",        # recoloured per plant in the shader
}
NAMES = list(COLOURS)
M = {n: i for i, n in enumerate(NAMES)}
COUNT = 64
assert len(NAMES) <= COUNT

_table = np.zeros((4, COUNT, 3), np.float32)
for _i, _v in enumerate(COLOURS.values()):
    for _s in range(4):
        _table[_s, _i] = _c(_v if isinstance(_v, str) else _v[_s])
_table = _table ** 2.2       # shading happens in linear light


def blended(weights) -> np.ndarray:
    return np.tensordot(np.asarray(weights, np.float32), _table, 1).astype(np.float32)
