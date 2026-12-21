"""Draws the app icon: a voxel hut on a block of land, as icon.ico (tray) and icon.png (window)."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "pixel_city" / "desktop"
image = Image.new("RGBA", (32, 32))
draw = ImageDraw.Draw(image)


def box(x, y, z, w, d, h, colour):
    """An isometric box; x to the right and down, y to the left and down, z up."""
    def at(a, b, c):
        return 16 + a - b, 14 + (a + b) / 2 - c
    def shade(k):
        return tuple(min(255, int(c * k)) for c in colour)
    draw.polygon([at(x, y + d, z), at(x + w, y + d, z), at(x + w, y + d, z + h), at(x, y + d, z + h)], shade(0.86))
    draw.polygon([at(x + w, y, z), at(x + w, y + d, z), at(x + w, y + d, z + h), at(x + w, y, z + h)], shade(0.62))
    draw.polygon([at(x, y, z + h), at(x + w, y, z + h), at(x + w, y + d, z + h), at(x, y + d, z + h)], shade(1.1))


box(0, 0, -9, 15, 15, 6, (134, 92, 62))
box(0, 0, -3, 15, 15, 3, (104, 170, 76))
box(3, 3, 0, 9, 9, 6, (226, 196, 146))
box(2, 2, 6, 11, 11, 2, (196, 84, 58))
box(4, 4, 8, 7, 7, 2, (206, 94, 64))
box(6, 6, 10, 3, 3, 2, (216, 104, 70))
draw.rectangle((11, 20, 13, 23), (84, 54, 44, 255))
draw.rectangle((19, 19, 21, 21), (255, 222, 120, 255))
sizes = [16, 20, 24, 32, 48, 64]
image.resize((64, 64), Image.NEAREST).save(OUT / "icon.ico", sizes=[(s, s) for s in sizes])
image.resize((64, 64), Image.NEAREST).save(OUT / "icon.png")
