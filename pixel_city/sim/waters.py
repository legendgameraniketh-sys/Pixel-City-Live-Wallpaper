"""Fish move through connected water towards emptier places. None are created or lost."""
import numpy as np


class WatersSystem:
    name = "waters"
    period = 6 * 3600.0
    RATE = 0.12

    def __init__(self, world):
        self.world = world

    def step(self, engine, t: float) -> None:
        fish = self.world.resources["fish"]
        wet = self.world.is_water
        for axis in (0, 1):
            a, b = (np.s_[:-1, :], np.s_[1:, :]) if axis == 0 else (np.s_[:, :-1], np.s_[:, 1:])
            flow = np.where(wet[a] & wet[b], (fish[a] - fish[b]) * self.RATE, 0).astype(np.float32)
            fish[a] -= flow
            fish[b] += flow
        np.maximum(fish, 0, out=fish)          # rounding only: a tile never gives away more than half
        self.world.dirty.add("res_fish")

    def dump(self) -> dict:
        return {}

    def load(self, data: dict) -> None:
        pass
