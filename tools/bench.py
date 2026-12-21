"""How long one picture takes, and which part of it. Usage: python tools/bench.py [seed] [width height]"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import moderngl

from pixel_city.config import QUALITY
from pixel_city.render.renderer import Renderer
from pixel_city.sim.engine import Engine
from pixel_city.world.generator import generate


class Clocked:
    """Finishes the graphics card's work around a method, so its real cost shows."""

    def __init__(self, ctx, r, names):
        self.spent = dict.fromkeys(names, 0.0)
        for n in names:
            setattr(r, n, self.wrap(ctx, n, getattr(r, n)))

    def wrap(self, ctx, name, f):
        def g(*a, **k):
            ctx.finish()
            began = time.perf_counter()
            out = f(*a, **k)
            ctx.finish()
            self.spent[name] += (time.perf_counter() - began) * 1000
            return out
        return g


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    size = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (1920, 1080)
    engine = Engine(generate(224, seed), 10 * 3600)
    engine.citizens.ensure_spawned(engine)
    engine.refresh()
    ctx = moderngl.create_standalone_context()
    print(ctx.info["GL_RENDERER"], size)
    fbo = ctx.simple_framebuffer(size)
    snap, where = engine.snapshot, engine.citizens.anchor
    for name, (pixel, shadow) in QUALITY.items():
        for split in (False, True):
            r = Renderer(ctx, engine.world, pixel, shadow)
            r.camera.goal[:2], r.camera.goal[4] = where, 27.0
            r.camera.settle()
            r.camera.idle = 100
            clocked = Clocked(ctx, r, ("_shadows", "_draw_plants", "_particles")) if split else None
            times = []
            for n in range(90):
                began = time.perf_counter()
                r.advance(1 / 30, snap.weather, True, where)
                r.render(fbo, size, snap)
                ctx.finish()
                if n >= 10:
                    times.append((time.perf_counter() - began) * 1000)
            if split:
                print("   parts, ms:", {k: round(v / 90, 1) for k, v in clocked.spent.items()})
            else:
                times.sort()
                usual = statistics.median(times)
                print(f"{name}: {usual:.1f} ms (best {times[4]:.1f}), worst {times[-3]:.1f} "
                      f"({1000 / usual:.0f}/s), cpu {r.stats['cpu_ms']:.1f} ms, {r.stats['triangles'] // 1000}k triangles")


main()
