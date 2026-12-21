"""Write a flat top-down contact sheet of several seeds (generator debugging only)."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from PIL import Image
from pixel_city.world.generator import generate
PAL = np.array([(40,90,150),(225,205,150),(120,175,80),(150,195,90),(60,125,60),(40,95,75),(95,120,70),(170,160,90),(130,125,125),(150,165,130),(240,240,250),(70,150,210),(60,130,200)], float)
tiles = []
for seed in range(1, 7):
    t = time.time(); w = generate(int(sys.argv[1]) if len(sys.argv) > 1 else 224, seed); dt = time.time() - t
    im = PAL[w.biome] * (0.75 + 0.02 * np.clip(w.ground, -8, 22))[..., None]
    im[(w.veg >= 1) & (w.veg <= 5)] *= 0.75
    tiles.append(np.clip(im, 0, 255).astype(np.uint8))
    print(seed, w.name, f"{dt:.2f}s land {w.land_fraction:.2f} trees {w.tree_count()} max {w.ground.max()}", w.counts())
out = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:])])
Path("screenshots").mkdir(exist_ok=True)
Image.fromarray(out).resize((out.shape[1]*2, out.shape[0]*2), 0).save("screenshots/maps.png")
