"""Editorial repository hero composed only from authentic generated Word screenshots.

Requires Pillow. The screenshot cards use cropped parts of real pages from
docs/images/showcase; all non-document elements are decorative presentation.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parents[1] / "docs" / "images"
NAVY = (10, 19, 37)
TEXT = (244, 248, 253)
MUTED = (180, 204, 222)
MINT = (64, 218, 198)
BLUE = (70, 139, 229)
AMBER = (221, 161, 60)
DETAILS = {  # crop: the full page it is cut from, and the part of that page
    "detail-lineage.jpg": ("model-lineage.jpg", (0.075, 0.552, 0.935, 0.868)),
    "detail-wireframe.jpg": ("report-wireframe.jpg", (0.113, 0.1785, 0.902, 0.4475)),
    "detail-measures.jpg": ("dax-measures.jpg", (0.065, 0.137, 0.945, 0.38)),
    "detail-hierarchy.jpg": ("hierarchies.jpg", (0.065, 0.2, 0.945, 0.624)),
    "detail-security.jpg": ("technical-observations.jpg", (0.065, 0.137, 0.945, 0.292)),
}


def typography(size: int, bold: bool = False) -> ImageFont.ImageFont:
    style = "Bold" if bold else "Regular"
    paths = (  # Arial has the same widths, for a local look at the result
        f"/usr/share/fonts/truetype/liberation/LiberationSans-{style}.ttf",
        f"/usr/share/fonts/truetype/liberation2/LiberationSans-{style}.ttf",
        rf"C:\Windows\Fonts\{'arialbd' if bold else 'arial'}.ttf",
    )
    for candidate in paths:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def detail_images(root: Path = BASE) -> dict[str, Path]:
    shots = root / "showcase"
    result = {}
    for target, (source, fractions) in DETAILS.items():
        im = Image.open(shots / source).convert("RGB")
        w, h = im.size
        bounds = (
            round(w * fractions[0]), round(h * fractions[1]),
            round(w * fractions[2]), round(h * fractions[3]),
        )
        out = shots / target
        im.crop(bounds).save(out, "JPEG", quality=87, subsampling=0, optimize=True)
        result[target] = out
    return result


def gradient(w: int, h: int) -> Image.Image:
    base = Image.new("RGB", (w, h))
    pixels = base.load()
    for y in range(h):
        fy = y / h
        for x in range(w):
            fx = x / w
            glow = max(0, 1.0 - ((fx - 0.88) ** 2 + (fy - 0.25) ** 2) * 1.8)
            pixels[x, y] = (
                int(8 + 9 * fx + 6 * glow),
                int(18 + 12 * fx + 12 * glow),
                int(37 + 27 * fx + 27 * glow),
            )
    return base


def card(base: Image.Image, source: Path, part: float, rect: tuple[int, int, int], title: str) -> int:
    """Show the upper ``part`` of a screenshot across the whole card; returns the card's bottom edge."""
    x, y, w = rect
    shot = Image.open(source).convert("RGB")
    shot = shot.crop((0, 0, shot.width, round(shot.height * part)))
    shot = shot.resize((w - 32, round(shot.height * (w - 32) / shot.width)), Image.Resampling.LANCZOS)
    h = shot.height + 45 + 24
    layer = Image.new("RGBA", base.size)
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((x + 6, y + 12, x + w + 9, y + h + 13),
                         radius=20, fill=(0, 0, 0, 115))
    layer = layer.filter(ImageFilter.GaussianBlur(18))
    base.paste(layer, mask=layer.getchannel("A"))

    draw = ImageDraw.Draw(base)
    draw.rounded_rectangle((x, y, x + w, y + h), radius=14, fill=(249, 251, 254))
    header = 45
    draw.rounded_rectangle((x, y, x + w, y + header),
                           radius=14, fill=(231, 237, 246))
    draw.rectangle((x, y + 24, x + w, y + header), fill=(231, 237, 246))
    draw.ellipse((x + 21, y + 17, x + 32, y + 28), fill=MINT)
    draw.text((x + 46, y + 13), title, font=typography(17, True), fill=(25, 47, 78))
    base.paste(shot, (x + 16, y + header + 12))
    return y + h


def create(root: Path = BASE) -> dict[str, Path]:
    details = detail_images(root)
    width, height = (1440, 720)
    canvas = gradient(width, height)
    draw = ImageDraw.Draw(canvas)

    # Subtle grid on the graphic side; do not imply a fabricated software UI.
    for x in range(675, 1450, 105):
        draw.line((x, 0, x - 190, 720), fill=(28, 50, 79), width=1)
    draw.text((60, 186), "PBIP", font=typography(74, True), fill=TEXT)
    draw.text((60, 264), "Documenter", font=typography(74, True), fill=TEXT)
    draw.rectangle((64, 372, 384, 377), fill=MINT)
    draw.rectangle((384, 372, 494, 377), fill=AMBER)
    draw.text((62, 404), "Power BI projects become", font=typography(32), fill=(229, 239, 250))
    draw.text((62, 446), "editable Word documents.", font=typography(32), fill=(229, 239, 250))
    draw.text((62, 520), "Real output from the Contoso sample", font=typography(20), fill=MUTED)

    # Whole rows only: the first figure of the crop, and the wireframe down to its first row of charts.
    bottom = card(canvas, details["detail-lineage.jpg"], 0.5, (560, 38, 830), "Model relationships")
    card(canvas, details["detail-wireframe.jpg"], 0.677, (560, bottom + 26, 830), "Report pages")

    hero = root / "hero-product.png"
    # Use indexed PNG: sharp UI typography, small repo download, no external assets.
    canvas.quantize(colors=255, method=Image.Quantize.MEDIANCUT).save(
        hero, optimize=True,
    )
    social = root / "social-preview.png"
    canvas.resize((1280, 640), Image.Resampling.LANCZOS).quantize(
        colors=224, method=Image.Quantize.MEDIANCUT
    ).save(social, optimize=True)
    return {"hero-product.png": hero, "social-preview.png": social,
            **{f"showcase/{name}": path for name, path in details.items()}}


if __name__ == "__main__":
    for name, path in create().items():
        print(name, path.stat().st_size)
