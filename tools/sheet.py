"""Combine named screenshots into screenshots/sheet.png."""
import sys
from PIL import Image
names = sys.argv[1:]
out = Image.new("RGB", (1920, 540 * ((len(names) + 1) // 2)))
for i, n in enumerate(names):
    out.paste(Image.open(f"screenshots/{n}.png").resize((960, 540)), ((i % 2) * 960, (i // 2) * 540))
out.save("screenshots/sheet.png")
