"""Lets a world live for years at full speed and shows what grows. Usage: python tools/soak.py [years] [seed]"""
import pickle
import sys
import tempfile
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixel_city.config import Settings
from pixel_city.session import Session
from pixel_city.sim.clock import DAY

YEAR = 112 * DAY


def main():
    years, seed = float(sys.argv[1]) if len(sys.argv) > 1 else 4, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        s = Session.create(Settings(ai_enabled=False), Path(d), seed=seed, start_hour=8)
        spent = {}
        for system in s.engine.systems:
            def timed(engine, t, step=system.step, name=system.name):
                began = time.perf_counter()
                step(engine, t)
                spent[name] = spent.get(name, 0) + time.perf_counter() - began
            system.step = timed
        half = 0
        while half < years * 2:
            half += 1
            spent.clear()
            began = time.perf_counter()
            for _ in range(56):
                s.engine.advance(DAY)
            ran = time.perf_counter() - began
            began = time.perf_counter()
            s.save()
            saved = time.perf_counter() - began
            snap = s.engine.snapshot
            size = (s.store.folder / "world.db").stat().st_size
            top = sorted(spent.items(), key=lambda x: -x[1])[:3]
            print(f"year {half / 2:4.1f}: {len(snap.citizens):3} people {len(snap.buildings):3} built {len(snap.roads):4} roads "
                  f"{len(snap.animals):3} animals | {ran * 1000 / 56:.0f} ms/day | save {saved * 1000:.0f} ms, "
                  f"{size >> 10} KB | news {len(pickle.dumps(snap)) >> 10} KB | {psutil.Process().memory_info().rss >> 20} MB | "
                  + ", ".join(f"{n} {v * 1000 / 56:.0f}" for n, v in top), flush=True)
        s.close()


main()
