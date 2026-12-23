"""Regenerate pbip_documenter/assets/default_logo.png: the wordmark of "NewCo", an invented company.

It stands in the header until the owner supplies a logo. Run `python scripts/make_default_logo.py` after changing the
design. Needs Pillow (a development tool only) and Arial or Liberation Sans.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCALE = 4  # drawn at 4x and reduced, for smooth edges
HEIGHT, GAP = 240, 56  # pixels in the finished picture; the header cell shows it about 0.48 in high
INK, ACCENT = "#1B4298", "#009DDC"  # the document palette: Pacific and Sky
FONTS = (r"C:\Windows\Fonts\arialbd.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf")
OUT = Path(__file__).resolve().parent.parent / "pbip_documenter" / "assets" / "default_logo.png"


def draw() -> Image.Image:
    h = HEIGHT * SCALE
    font = ImageFont.truetype(next(f for f in FONTS if Path(f).is_file()), int(h * 0.74))
    left, top, right, bottom = font.getbbox("NewCo")
    mark = int(h * 0.86)
    text_x = mark + GAP * SCALE
    image = Image.new("RGBA", (text_x + right - left, h), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    # The mark: an N of two posts and a falling band.
    y0, y1 = (h - mark) // 2, (h + mark) // 2
    post = int(mark * 0.27)
    pen.rectangle((0, y0, post, y1), fill=INK)
    pen.rectangle((mark - post, y0, mark, y1), fill=INK)
    pen.polygon([(0, y0), (post, y0), (mark, y1), (mark - post, y1)], fill=ACCENT)
    y = (h - (bottom - top)) // 2 - top
    pen.text((text_x - left, y), "NewCo", font=font, fill=INK)
    return image.resize((image.width // SCALE, HEIGHT), Image.LANCZOS)


if __name__ == "__main__":
    draw().save(OUT, optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
