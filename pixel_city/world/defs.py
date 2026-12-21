"""Shared vocabulary of the natural world. Numeric ids are saved to disk: append, never renumber."""
from enum import IntEnum


class Biome(IntEnum):
    OCEAN = 0
    BEACH = 1
    GRASSLAND = 2
    MEADOW = 3
    FOREST = 4
    CONIFER = 5
    MARSH = 6
    HEATH = 7
    ROCK = 8
    ALPINE = 9
    SNOWCAP = 10
    RIVER = 11
    LAKE = 12


class Soil(IntEnum):
    NONE = 0
    SAND = 1
    LOAM = 2
    CLAY = 3
    PEAT = 4
    SILT = 5
    STONY = 6


class Veg(IntEnum):
    NONE = 0
    OAK = 1
    BIRCH = 2
    PINE = 3
    WILLOW = 4
    BLOSSOM = 5
    BUSH = 6
    BERRY = 7
    FLOWERS = 8
    GRASS = 9
    REEDS = 10
    ROCK = 11
    BOULDER = 12
    LILY = 13
    LOG = 14
    MUSHROOM = 15


TREES = (Veg.OAK, Veg.BIRCH, Veg.PINE, Veg.WILLOW, Veg.BLOSSOM)
WATER_BIOMES = (Biome.OCEAN, Biome.RIVER, Biome.LAKE)

# Finite natural stock per tile; nothing here is ever created from nothing.
RESOURCES = ("wood", "stone", "clay", "iron", "copper", "coal", "food", "fish", "herbs")

# Fertility of each soil, indexed by Soil.
SOIL_FERTILITY = (0.0, 0.12, 0.85, 0.55, 0.65, 1.0, 0.2)
