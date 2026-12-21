"""Sun, moon, sky and haze for a moment in time. Colours are linear RGB."""
from dataclasses import dataclass

import numpy as np

from ..sim import clock


@dataclass
class Light:
    direction: np.ndarray
    colour: np.ndarray
    sky: np.ndarray          # ambient from above
    bounce: np.ndarray       # ambient from below
    horizon: np.ndarray      # haze and sky near the horizon
    zenith: np.ndarray
    night: float             # 0 day .. 1 night


def _smooth(a, b, x):
    k = np.clip((x - a) / (b - a), 0, 1)
    return float(k * k * (3 - 2 * k))


def _mix(a, b, k):
    return np.asarray(a, float) * (1 - k) + np.asarray(b, float) * k


def light_at(t: float, weather) -> Light:
    sun = np.array(clock.sun_direction(t))
    up = sun[1]
    day, gold = _smooth(-0.12, 0.22, up), _smooth(-0.16, 0.02, up) * (1 - _smooth(0.10, 0.42, up))
    cover = _smooth(0.3, 1.0, weather.cloud)

    # The two powers never overlap, so the light can switch source while it is dark.
    sun_power = _smooth(0.0, 0.16, up) * (1 - 0.82 * cover)
    moon_power = _smooth(0.03, 0.16, -up) * (1 - 0.7 * cover)
    if up > 0:
        direction, colour = sun.copy(), _mix((1.95, 1.74, 1.42), (2.7, 1.12, 0.38), gold) * sun_power
    else:
        direction, colour = np.array((-sun[0], -up * .9 + .25, 0.45)), np.array((0.26, 0.38, 0.72)) * moon_power
    direction /= np.linalg.norm(direction)
    direction[1] = max(direction[1], 0.24)             # keep dawn shadows long but finite
    direction /= np.linalg.norm(direction)

    sky = _mix((0.075, 0.105, 0.23), (0.34, 0.45, 0.68), day)
    sky = _mix(sky, (0.56, 0.42, 0.52), gold * 0.7 * (1 - cover))
    sky = _mix(sky, np.array((0.50, 0.55, 0.64)) * (0.12 + 0.88 * day), cover * 0.75)
    bounce = _mix((0.035, 0.045, 0.09), (0.20, 0.19, 0.16), day)
    horizon = _mix((0.030, 0.050, 0.125), (0.42, 0.63, 0.84), day)
    horizon = _mix(horizon, (1.0, 0.52, 0.30), gold * 0.85 * (1 - 0.8 * cover))
    horizon = _mix(horizon, np.array((0.50, 0.56, 0.64)) * (0.08 + 0.92 * day), cover * 0.8)
    zenith = _mix((0.010, 0.018, 0.06), (0.14, 0.34, 0.74), day)
    zenith = _mix(zenith, np.array((0.36, 0.41, 0.50)) * (0.05 + 0.95 * day), cover * 0.8)
    return Light(direction, colour, sky, bounce, horizon, zenith, 1 - day)
