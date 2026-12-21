"""Seeded, vectorised gradient noise."""
import numpy as np


def perlin(x: np.ndarray, y: np.ndarray, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed & 0xFFFFFFFF)
    perm = rng.permutation(256)
    ang = rng.random(256) * 2 * np.pi
    gx, gy = np.cos(ang), np.sin(ang)
    xi, yi = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    xf, yf = x - xi, y - yi
    u, v = (t * t * t * (t * (t * 6 - 15) + 10) for t in (xf, yf))

    def corner(dx, dy):
        h = perm[(perm[(xi + dx) & 255] + yi + dy) & 255]
        return gx[h] * (xf - dx) + gy[h] * (yf - dy)

    top = corner(0, 0) * (1 - u) + corner(1, 0) * u
    bot = corner(0, 1) * (1 - u) + corner(1, 1) * u
    return (top * (1 - v) + bot * v) * 1.5


def fbm(x, y, seed, octaves=5, gain=0.5):
    total, amp, norm = 0.0, 1.0, 0.0
    for o in range(octaves):
        # Irrational-ish offsets stop the octaves' zero lattice points from lining up.
        total = total + amp * perlin(x * 2**o + o * 17.37, y * 2**o + o * 9.71, seed + o * 101)
        norm += amp
        amp *= gain
    return total / norm


def ridged(x, y, seed, octaves=4):
    total, amp, norm = 0.0, 1.0, 0.0
    for o in range(octaves):
        n = 1 - np.abs(perlin(x * 2**o + o * 5.13, y * 2**o + o * 3.77, seed + o * 77))
        total = total + amp * n * n
        norm += amp
        amp *= 0.5
    return total / norm
