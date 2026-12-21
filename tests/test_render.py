import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from pixel_city.render import terrain, voxels
from pixel_city.render.camera import Camera
from pixel_city.render.lighting import light_at
from pixel_city.sim.engine import Engine
from pixel_city.sim.weather import WeatherState
from pixel_city.world.defs import Veg
from pixel_city.world.generator import generate

ROOT = Path(__file__).resolve().parent.parent
moderngl = pytest.importorskip("moderngl")


@pytest.fixture(scope="module")
def world():
    return generate(96, 5)


@pytest.fixture(scope="module")
def stage(world):
    ctx = moderngl.create_standalone_context()
    from pixel_city.render.renderer import Renderer
    return ctx, Renderer(ctx, world), ctx.simple_framebuffer((640, 360)), Engine(world)


def picture(stage, hour=11.0, **weather):
    ctx, r, fbo, e = stage
    r.camera.settle()
    snap = replace(e.snapshot, t=(20 + hour / 24) * 86400, paused=True, weather=WeatherState(**weather))
    r.render(fbo, (640, 360), snap)
    assert ctx.error == "GL_NO_ERROR"
    return np.frombuffer(fbo.read(), np.uint8).reshape(360, 640, 3).astype(float)


def quads(v):
    p = v["pos"].reshape(-1, 4, 3)
    return np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), voxels.NORMALS[v["normal"][::4] if "normal" in v.dtype.names else v["data"][::4, 0]]


def test_every_face_points_outwards(world):
    models, index = voxels.library()
    assert set(index) >= {int(v) for v in Veg if v}
    for v in [voxels.model_mesh(m) for m in models] + [voxels.model_mesh(voxels.halve(m)) for m in models] \
            + [m for c in range(6) for m in terrain.chunk_mesh(world, c, 3) if len(m)] + [terrain.open_sea(96)]:
        made, said = quads(v)
        assert ((made * said).sum(1) > 0).all()


def test_distant_models_are_much_lighter():
    models, _ = voxels.library()
    full = sum(len(voxels.model_mesh(m)) for m in models[:8])
    assert sum(len(voxels.model_mesh(voxels.halve(m))) for m in models[:8]) < full * 0.45


def test_light_never_jumps_during_the_day():
    last = None
    for second in range(0, 86401, 10):
        lit = light_at(20 * 86400 + second, WeatherState())
        now = np.concatenate([lit.colour, lit.sky, lit.horizon])
        assert np.isfinite(now).all() and (now >= 0).all()
        if last is not None:
            assert np.abs(now - last).max() < 0.02
        last = now


def test_camera_never_enters_the_ground():
    w = generate(128, 3)
    cam = Camera(w)
    r = np.random.default_rng(0)
    for _ in range(150):
        cam.goal = [r.uniform(0, 128), r.uniform(0, 128), r.uniform(0, 6.3), r.uniform(.28, 1.3), r.uniform(12, 60)]
        cam.settle()
        x, y, z = cam.eye
        if 0 <= x < 128 and 0 <= z < 128:
            assert y > w.ground[int(z), int(x)] * terrain.LEVEL + .5


def test_pictures_respond_to_time_and_weather(stage):
    day = picture(stage)
    assert day.std() > 20                                       # an actual scene, not a blank screen
    assert picture(stage, hour=0.5).mean() < day.mean() * 0.65
    assert picture(stage, snow=1.0, temperature=-4.0).mean() > day.mean() + 8
    assert np.abs(picture(stage, cloud=1.0, precipitation=1.0, fog=.3) - day).mean() > 5


def test_drawing_does_not_change_the_world(stage, world):
    before = {k: v.copy() for k, v in world.layers.items()}
    picture(stage)
    assert all((before[k] == world.layers[k]).all() for k in before) and not world.dirty


def test_new_growth_appears(stage, world):
    ctx, r, fbo, e = stage
    before = picture(stage)
    x, y = int(r.camera.x), int(r.camera.z)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if world.walkable(x + dx, y + dy):
                world.set_veg(x + dx, y + dy, Veg.BLOSSOM, 1.2)
    assert np.abs(picture(stage) - before).mean() > 0.5
    world.dirty.clear()


@pytest.mark.parametrize("run", ["first start", "second start"])
def test_application_starts_saves_and_restarts(run, tmp_path_factory):
    saves = tmp_path_factory.getbasetemp() / "app-saves"
    out = subprocess.run([sys.executable, "-m", "pixel_city", "--hidden", "--seconds", "3", "--saves", str(saves),
                          "--size", "small", "--no-ai", "--speed", "600"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "Traceback" not in out.stderr and "ERROR" not in out.stderr
    assert len(list(saves.glob("*/world.db"))) == 1          # the second start reopens the same world
