import ast
import math
from pathlib import Path

import pytest

from pixel_city.sim import clock
from pixel_city.sim.engine import Engine
from pixel_city.world.generator import generate

YEAR = clock.DAYS_PER_YEAR * clock.DAY


@pytest.fixture(scope="module")
def world():
    return generate(64, 5)


def test_calendar():
    assert [clock.season((28 * i + 3) * clock.DAY) for i in range(4)] == list(clock.SEASONS)
    for t in range(0, int(YEAR), 50000):
        assert sum(clock.season_weights(t)) == pytest.approx(1)
        assert math.hypot(*clock.sun_direction(t)) == pytest.approx(1)


def test_sun_is_up_exactly_between_sunrise_and_sunset():
    for day in (5, 35, 60, 98):
        rise, fall = clock.sun_times(day * clock.DAY)
        for h in (rise + .3, 12, fall - .3):
            assert clock.sun_direction((day + h / 24) * clock.DAY)[1] > 0
        for h in (rise - .3, 0, fall + .3):
            assert clock.sun_direction((day + h / 24) * clock.DAY)[1] < 0


def test_summer_days_are_longer():
    def length(day):
        a, b = clock.sun_times(day * clock.DAY)
        return b - a
    assert length(28) > 14 and length(84) < 10


def test_result_does_not_depend_on_how_time_is_sliced():
    wa, wb = generate(64, 5), generate(64, 5)
    a, b = Engine(wa), Engine(wb)
    a.advance(5 * clock.DAY)
    for _ in range(5 * 24 * 12):
        b.advance(300)
    assert a.dump() == b.dump()


def test_weather_obeys_physics_through_three_years(world):
    e, seen, winter, summer, ice = Engine(world), set(), [], [], 0
    e.systems = [s for s in e.systems if s.name == "weather"]
    for _ in range(3 * 112 * 8):
        e.advance(3 * 3600)
        s = e.weather.state
        seen.add(s.description)
        for v in (s.cloud, s.precipitation, s.wind, s.fog, s.humidity, s.wetness, s.snow, s.ice):
            assert 0 <= v <= 1
        assert -35 < s.temperature < 48
        if s.precipitation > 0.1:
            assert s.cloud > 0.4
        if s.snowing:
            assert s.temperature < 0.8
        (winter if clock.season(e.t) == "Winter" else summer if clock.season(e.t) == "Summer" else []).append(s.temperature)
        ice = max(ice, s.ice)
    assert sum(summer) / len(summer) > sum(winter) / len(winter) + 10
    assert {"Clear", "Rain", "Fog", "Windy", "Thunderstorm"} <= seen and seen & {"Snow", "Heavy snow"}
    assert ice > 0.5


def test_catch_up_is_bounded_and_recorded(world):
    e = Engine(world)
    start = e.t
    assert e.catch_up(400 * clock.DAY, 30) == 30 * clock.DAY
    assert e.t == start + 30 * clock.DAY
    assert any(v.title == "The world was resumed" and "limited" in v.detail for v in e.take_events())
    assert e.catch_up(-500, 30) == 0


def test_a_broken_engine_does_not_stop_the_world(world):
    class Broken:
        name, period = "broken", 3600.0
        def step(self, engine, t): raise RuntimeError("boom")
        def dump(self): return {}
        def load(self, data): pass
    e = Engine(world)
    e.add(Broken())
    e.advance(clock.DAY)
    assert e.t == 6 * 3600 + clock.DAY


def test_simulation_never_imports_the_renderer():
    root = Path(__file__).resolve().parent.parent / "pixel_city"
    files = [*root.glob("sim/*.py"), *root.glob("world/*.py"), *root.glob("persistence/*.py"), root / "session.py"]
    assert len(files) > 8
    for f in files:
        for node in ast.walk(ast.parse(f.read_text("utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n.split(".")[0] in ("pygame", "moderngl", "render") for n in names), f
