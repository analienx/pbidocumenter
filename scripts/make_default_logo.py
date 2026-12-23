"""Regenerate pbip_documenter/assets/default_logo.png: the logo of "MyCorp", an invented company.

It stands in the header until the owner supplies a logo. Run `python scripts/make_default_logo.py` after changing the
design. Needs Pillow (a development tool only) and Segoe UI Semibold, or Liberation Sans.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCALE = 4  # drawn at 4x and reduced, for smooth edges
HEIGHT = 240  # pixels in the finished picture; the header shows it 0.27 in high
NAVY, TEAL, OVERLAP = "#1F3B5C", "#2A9D94", "#8CCBC4"
FONTS = (r"C:\Windows\Fonts\seguisb.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
OUT = Path(__file__).resolve().parent.parent / "pbip_documenter" / "assets" / "default_logo.png"


def draw() -> Image.Image:
    h = HEIGHT * SCALE
    font = ImageFont.truetype(next(f for f in FONTS if Path(f).is_file()), int(h * 0.74))
    _, _, _, baseline = font.getbbox("M")
    left, _, right, bottom = font.getbbox("MyCorp")
    base = h - (bottom - baseline)  # the mark stands on the line of the text
    top, w = int(h * 0.02), int(h * 0.94)
    text_x = w + int(h * 0.2)
    image = Image.new("RGBA", (text_x + right - left, h), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    # The mark: an M of two flat peaks, each 64 % of the width, and the triangle they share.
    pen.polygon([(0, base), (w * 0.32, top), (w * 0.64, base)], fill=NAVY)
    pen.polygon([(w * 0.36, base), (w * 0.68, top), (w, base)], fill=TEAL)
    pen.polygon([(w * 0.36, base), (w * 0.5, base - (base - top) * 0.14 / 0.32), (w * 0.64, base)], fill=OVERLAP)
    pen.text((text_x - left, base - baseline), "MyCorp", font=font, fill=NAVY)
    return image.resize((image.width // SCALE, HEIGHT), Image.LANCZOS)


if __name__ == "__main__":
    draw().save(OUT, optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
