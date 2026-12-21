"""Calendar and astronomy. Time is one number: simulated seconds since the world's first midnight."""
from __future__ import annotations

import math

DAY = 86400.0
DAYS_PER_SEASON = 28
DAYS_PER_YEAR = DAYS_PER_SEASON * 4
SEASONS = ("Spring", "Summer", "Autumn", "Winter")
LATITUDE = math.radians(44)
TILT = math.radians(21)


def day_number(t: float) -> int:
    return int(t // DAY)


def hour(t: float) -> float:
    return (t % DAY) / 3600.0


def year_phase(t: float) -> float:
    """0 = first day of spring, 0.25 summer, 0.5 autumn, 0.75 winter."""
    return (t / DAY / DAYS_PER_YEAR) % 1.0


def season(t: float) -> str:
    return SEASONS[int(year_phase(t) * 4) % 4]


def season_weights(t: float) -> tuple[float, float, float, float]:
    """Smooth blend of the four seasons (sums to 1), fading across the last part of each."""
    p = year_phase(t) * 4
    i, f = int(p) % 4, p % 1.0
    k = min(1.0, max(0.0, (f - 0.7) / 0.3))
    k = k * k * (3 - 2 * k)
    w = [0.0] * 4
    w[i], w[(i + 1) % 4] = 1 - k, k
    return tuple(w)


def _declination(t: float) -> float:
    return TILT * math.sin(2 * math.pi * (year_phase(t) - 0.0))


def sun_direction(t: float) -> tuple[float, float, float]:
    """Unit vector towards the sun: x east, y up, z south."""
    d, a = _declination(t), (hour(t) - 12) / 24 * 2 * math.pi
    up = math.sin(LATITUDE) * math.sin(d) + math.cos(LATITUDE) * math.cos(d) * math.cos(a)
    west = math.cos(d) * math.sin(a)
    south = math.sin(LATITUDE) * math.cos(d) * math.cos(a) - math.cos(LATITUDE) * math.sin(d)
    return -west, up, south


def sun_times(t: float) -> tuple[float, float]:
    c = -math.tan(LATITUDE) * math.tan(_declination(t))
    half = math.acos(max(-1.0, min(1.0, c))) / (2 * math.pi) * 24
    return 12 - half, 12 + half


def part_of_day(t: float) -> str:
    h = hour(t)
    rise, fall = sun_times(t)
    if abs(h - rise) < 0.75:
        return "Sunrise"
    if abs(h - fall) < 0.75:
        return "Sunset"
    if h < rise or h > 22:
        return "Night"
    if h > fall:
        return "Evening"
    return "Morning" if h < 12 else "Afternoon"


def label(t: float) -> str:
    h = hour(t)
    d = day_number(t)
    return (f"Year {d // DAYS_PER_YEAR + 1}, {season(t)} {d % DAYS_PER_SEASON + 1}, "
            f"{int(h):02d}:{int(h % 1 * 60):02d}")
