"""Regenerate pbip_documenter/assets/default_logo.png: a neutral mark (rising bars on a rounded badge), no text.

Run `python scripts/make_default_logo.py` after changing the design. Needs Pillow (a development tool only).
"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE, SCALE = 360, 4  # drawn at 4x and reduced, for smooth edges
BADGE, BAR, ACCENT = "#1B4298", "#FFFFFF", "#009DDC"  # the document palette: Pacific, white, Sky
OUT = Path(__file__).resolve().parent.parent / "pbip_documenter" / "assets" / "default_logo.png"


def draw() -> Image.Image:
    s = SIZE * SCALE
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=BADGE)
    width, gap, floor = int(s * 0.15), int(s * 0.065), int(s * 0.74)
    left = (s - (3 * width + 2 * gap)) // 2
    for i, (height, colour) in enumerate(((0.26, BAR), (0.40, BAR), (0.54, ACCENT))):
        x = left + i * (width + gap)
        pen.rounded_rectangle((x, floor - int(s * height), x + width, floor), radius=int(width * 0.28), fill=colour)
    pen.rounded_rectangle((left, floor + int(s * 0.045), s - left, floor + int(s * 0.07)), radius=s, fill=BAR)
    return image.resize((SIZE, SIZE), Image.LANCZOS)


if __name__ == "__main__":
    draw().save(OUT, optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
