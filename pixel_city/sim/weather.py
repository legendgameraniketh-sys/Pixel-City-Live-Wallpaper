"""Weather: fronts drift in and out; measurable values ease towards them.

A front sets targets (cloud, rain, wind...). Temperature, humidity, ground wetness and snow
cover are then simulated from those, so they can have real consequences for later engines.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

from . import clock

STEP = 600.0   # simulated seconds per weather step


@dataclass(frozen=True)
class Front:
    cloud: float
    rain: float        # precipitation, 0..1
    wind: float        # 0..1
    fog: float
    hours: tuple[float, float]
    weights: tuple[float, float, float, float]   # likelihood in spring..winter
    warming: float = 0.0


FRONTS = {
    "clear":    Front(0.08, 0.0, 0.15, 0.0, (6, 30), (5, 8, 4, 4), 1.0),
    "fair":     Front(0.35, 0.0, 0.25, 0.0, (6, 24), (6, 6, 5, 4)),
    "overcast": Front(0.85, 0.0, 0.30, 0.05, (4, 16), (3, 1.5, 4, 4), -1.5),
    "breezy":   Front(0.45, 0.0, 0.75, 0.0, (4, 14), (2, 1.5, 3, 2), -1.0),
    "fog":      Front(0.55, 0.0, 0.05, 1.0, (2, 7), (1, 0.2, 2.2, 1.2), -1.0),
    "showers":  Front(0.70, 0.35, 0.35, 0.05, (2, 9), (4, 1.5, 3, 2.5), -2.0),
    "rain":     Front(0.95, 0.75, 0.40, 0.15, (3, 14), (2.5, 1, 3.5, 2.5), -3.0),
    "storm":    Front(1.00, 1.0, 0.90, 0.10, (1, 5), (0.7, 1.4, 0.7, 0.25), -3.5),
}
SEASON_TEMP = (11.0, 23.0, 11.0, -1.0)


@dataclass
class WeatherState:
    front: str = "fair"
    front_ends: float = 0.0
    cloud: float = 0.3
    precipitation: float = 0.0
    wind: float = 0.2
    wind_dir: float = 0.6        # radians
    fog: float = 0.0
    temperature: float = 10.0    # at sea level
    humidity: float = 0.55
    wetness: float = 0.2         # of the ground
    snow: float = 0.0            # lying snow at sea level, 0..1
    ice: float = 0.0             # on still water, 0..1
    anomaly: float = 0.0         # slow warm or cold spells, degrees C

    @property
    def snowing(self) -> bool:
        return self.precipitation > 0.05 and self.temperature < 0.8

    @property
    def description(self) -> str:
        if self.precipitation > 0.05:
            if self.snowing:
                return "Heavy snow" if self.precipitation > 0.6 else "Snow"
            if self.front == "storm" and self.precipitation > 0.5:
                return "Thunderstorm"
            return "Rain" if self.precipitation > 0.45 else "Light rain"
        if self.fog > 0.45:
            return "Fog"
        if self.wind > 0.6:
            return "Windy"
        return "Overcast" if self.cloud > 0.7 else "Partly cloudy" if self.cloud > 0.25 else "Clear"


class Weather:
    def __init__(self, seed: int):
        self.rng = np.random.default_rng([seed, 11])
        self.state = WeatherState()

    def step(self, t: float) -> None:
        """Advance one fixed STEP ending at time t."""
        s, rng = self.state, self.rng
        if t >= s.front_ends:
            self._next_front(t)
        f = FRONTS[s.front]
        ease = 1 - math.exp(-STEP / 2400)
        gust = float(rng.normal(0, 0.02))
        s.cloud += (f.cloud - s.cloud) * ease
        # Rain needs cloud first, so it never falls from a blue sky.
        s.precipitation += (f.rain * min(1.0, max(0.0, (s.cloud - 0.45) * 4)) - s.precipitation) * ease
        s.precipitation = min(s.precipitation, max(0.0, (s.cloud - 0.4) * 3))
        s.wind = min(1.0, max(0.0, s.wind + (f.wind - s.wind) * ease + gust))
        s.wind_dir = (s.wind_dir + float(rng.normal(0, 0.03))) % (2 * math.pi)
        s.anomaly = s.anomaly * 0.9985 + float(rng.normal(0, 0.16))

        h = clock.hour(t)
        rise, _ = clock.sun_times(t)
        # Fog forms on cool mornings and the sun burns it away.
        burn = 1.0 if h < rise + 3 or h > 20 else 0.35
        s.fog += (f.fog * burn - s.fog) * ease

        season = sum(w * c for w, c in zip(clock.season_weights(t), SEASON_TEMP))
        swing = 5.5 * (1 - 0.6 * s.cloud) * math.cos((h - 15) / 24 * 2 * math.pi)
        target = season + swing + s.anomaly + f.warming
        s.temperature += (target - s.temperature) * (1 - math.exp(-STEP / 7200))

        wet_air = min(1.0, 0.35 + 0.3 * s.cloud + 0.35 * s.precipitation + 0.4 * s.fog)
        s.humidity += (wet_air - s.humidity) * ease

        hours = STEP / 3600
        warm = max(0.0, s.temperature)
        if s.snowing:
            s.snow += 0.16 * s.precipitation * hours
        else:
            s.wetness += 0.5 * s.precipitation * hours
            s.snow -= 0.25 * s.precipitation * hours
        melt = min(max(s.snow, 0.0), 0.010 * warm * hours)
        s.snow = min(1.0, max(0.0, s.snow - melt))
        drying = (0.006 + 0.0035 * warm) * (1.2 - s.humidity) * (1 + s.wind)
        s.wetness = min(1.0, max(0.0, s.wetness + melt * 0.5 - drying * hours))
        s.ice = min(1.0, max(0.0, s.ice - 0.012 * s.temperature * hours))

    def _next_front(self, t: float) -> None:
        sw = clock.season_weights(t)
        names = [n for n in FRONTS if n != self.state.front]
        p = np.array([sum(a * b for a, b in zip(FRONTS[n].weights, sw)) for n in names])
        # Storms build out of cloud; they do not burst from a clear sky.
        if self.state.cloud < 0.5:
            p[names.index("storm")] *= 0.15
        self.state.front = names[int(self.rng.choice(len(names), p=p / p.sum()))]
        lo, hi = FRONTS[self.state.front].hours
        self.state.front_ends = t + float(self.rng.uniform(lo, hi)) * 3600

    # ---- persistence -----------------------------------------------------
    def dump(self) -> dict:
        return {"state": asdict(self.state), "rng": self.rng.bit_generator.state}

    def load(self, data: dict) -> None:
        self.state = WeatherState(**data["state"])
        self.rng.bit_generator.state = data["rng"]
