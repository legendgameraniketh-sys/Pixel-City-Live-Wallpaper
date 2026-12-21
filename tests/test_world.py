import numpy as np
import pytest

from pixel_city.world.defs import Biome, Veg
from pixel_city.world.generator import generate
from pixel_city.world.world import NO_WATER


@pytest.mark.parametrize("seed", range(12))
def test_every_seed_is_a_valid_varied_land(seed):
    w = generate(128, seed)          # generate() also runs World.validate()
    c = w.counts()
    assert 0.2 < w.land_fraction < 0.85
    assert w.tree_count() > 100
    assert c["beach"] and c["river"] and c["grassland"] and c["forest"]
    edge = np.concatenate([w.biome[0], w.biome[-1], w.biome[:, 0], w.biome[:, -1]])
    assert (edge == Biome.OCEAN).all()


def test_same_seed_same_world_and_other_seed_other_world():
    a, b, c = generate(96, 9), generate(96, 9), generate(96, 10)
    assert a.name == b.name and all((a.layers[k] == b.layers[k]).all() for k in a.layers)
    assert all((a.resources[k] == b.resources[k]).all() for k in a.resources)
    assert (a.ground != c.ground).mean() > 0.2


@pytest.mark.parametrize("seed", range(6))
def test_rivers_run_downhill_to_the_sea_and_stay_in_their_banks(seed):
    w = generate(128, seed)
    wet = w.water != NO_WATER
    sea = w.biome == Biome.OCEAN
    reached, grown = sea.copy(), True
    while grown:            # walk upstream from the sea, never stepping down
        grown = False
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            new = wet & ~reached & np.roll(reached, shift, axis) & (w.water >= np.roll(w.water, shift, axis))
            if new.any():
                reached |= new
                grown = True
    river = w.biome == Biome.RIVER
    assert (reached | ~river).all()
    for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
        bank = np.roll(w.ground, shift, axis)
        dry = ~np.roll(wet, shift, axis)
        assert (bank[river & dry] >= w.water[river & dry]).all()


def test_nothing_is_built_and_nothing_grows_in_the_sea():
    w = generate(128, 4)
    assert set(np.unique(w.veg)) <= {int(v) for v in Veg}
    assert (w.veg[w.biome == Biome.OCEAN] == 0).all()
    assert (w.resources["wood"][w.is_water] == 0).all()


def test_resources_are_finite():
    w = generate(64, 5)
    y, x = np.argwhere(w.resources["wood"] > 0)[0]
    stock = float(w.resources["wood"][y, x])
    assert w.take("wood", x, y, 1e9) == pytest.approx(stock)
    assert w.take("wood", x, y, 1) == 0
    with pytest.raises(ValueError):
        w.take("wood", x, y, -5)
    with pytest.raises(ValueError):
        w.take("wood", -1, 0, 1)


def test_changing_a_border_tile_marks_both_chunks():
    w = generate(64, 5)
    w.set_veg(15, 8, Veg.OAK)
    assert w.chunk_version[0, 0] == 1 and w.chunk_version[0, 1] == 1 and w.chunk_version[1].sum() == 0
    assert "veg" in w.dirty
