"""Headless screenshots for judging the art. Usage: python tools/shots.py [seed] [name ...]"""
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import moderngl
from PIL import Image

from pixel_city.render.renderer import Renderer
from pixel_city.sim.clock import DAY
from pixel_city.sim.engine import Engine
from pixel_city.sim.weather import WeatherState
from pixel_city.world.generator import generate

FAIR = WeatherState(cloud=.3, wind=.3, temperature=18)
# name: (day of year, hour, weather, camera distance, pitch in radians)
SCENES = {
    "noon": (20, 10.0, FAIR, 44, .63), "close": (20, 9.0, FAIR, 20, .5), "wide": (35, 10.5, FAIR, 120, .7),
    "sunset": (40, 18.3, FAIR, 50, .42), "night": (40, 0.5, replace(FAIR, cloud=.1), 44, .6),
    "rain": (12, 14, replace(FAIR, front="rain", cloud=1., precipitation=.8, fog=.15, wetness=1.), 44, .6),
    "autumn": (66, 15, FAIR, 44, .6),
    "winter": (98, 12, replace(FAIR, snow=.8, ice=1., temperature=-5., precipitation=.5, cloud=.6), 44, .6),
    "fog": (60, 7.5, replace(FAIR, fog=1., cloud=.5), 44, .5),
}


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    size = (1440, 810)
    ctx = moderngl.create_standalone_context()
    engine = Engine(generate(224, seed))
    began = time.time()
    r = Renderer(ctx, engine.world)
    print("renderer ready in %.2fs" % (time.time() - began))
    fbo = ctx.simple_framebuffer(size)
    Path("screenshots").mkdir(exist_ok=True)
    for name in sys.argv[2:] or SCENES:
        day, hour, weather, dist, pitch = SCENES[name]
        cam = r.camera
        cam.goal[3:] = pitch, dist
        cam.settle()
        snap = replace(engine.snapshot, t=day * DAY + hour * 3600, weather=weather, paused=True)
        r.render(fbo, size, snap)
        ctx.finish()
        began = time.perf_counter()
        for _ in range(20):
            r.advance(1 / 30, weather, False)
            r.render(fbo, size, snap)
        ctx.finish()
        ms = (time.perf_counter() - began) * 50
        Image.frombytes("RGB", size, fbo.read()).transpose(Image.FLIP_TOP_BOTTOM).save(f"screenshots/{name}.png")
        print(f"{name}: {ms:.1f} ms/frame, {r.stats}")


main()
