"""Draws the app icon and writes packaging/icon.icns and docs/icon.png.

Run with the project's Python:  ./.venv/bin/python packaging/make_icon.py
"""

import os

from PIL import Image, ImageDraw, ImageFilter

S = 4  # supersampling
N = 1024 * S
HERE = os.path.dirname(os.path.abspath(__file__))


def rounded(draw, box, radius, **kw):
    draw.rounded_rectangle([int(v) for v in box], radius=int(radius), **kw)


def main():
    u = N / 1024.0
    icon = Image.new("RGBA", (N, N), (0, 0, 0, 0))

    # Background tile: vertical navy gradient inside the macOS icon shape.
    grad = Image.new("RGBA", (N, N))
    gd = ImageDraw.Draw(grad)
    top, bottom = (44, 104, 176), (18, 52, 104)
    for y in range(N):
        t = y / (N - 1)
        gd.line([(0, y), (N, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    mask = Image.new("L", (N, N), 0)
    rounded(ImageDraw.Draw(mask), (100 * u, 100 * u, 924 * u, 924 * u), 185 * u, fill=255)
    icon.paste(grad, (0, 0), mask)

    # Soft shadow under the page.
    shadow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    rounded(ImageDraw.Draw(shadow), (296 * u, 236 * u, 748 * u, 816 * u), 34 * u, fill=(0, 0, 0, 110))
    icon = Image.alpha_composite(icon, shadow.filter(ImageFilter.GaussianBlur(22 * u)))

    d = ImageDraw.Draw(icon)
    # The page, with a folded corner.
    px0, py0, px1, py1 = 286 * u, 212 * u, 738 * u, 792 * u
    fold = 96 * u
    rounded(d, (px0, py0, px1, py1), 30 * u, fill=(255, 255, 255, 255))
    d.polygon([(px1 - fold, py0 - 2), (px1 + 2, py0 - 2), (px1 + 2, py0 + fold)], fill=(34, 86, 150, 255))
    d.polygon([(px1 - fold, py0), (px1 - fold, py0 + fold), (px1, py0 + fold)], fill=(203, 215, 232, 255))

    # Text lines.
    line = (190, 199, 214, 255)
    for i, width in enumerate((250, 330, 330, 290, 330, 210)):
        y = (318 + i * 52) * u
        rounded(d, (336 * u, y, (336 + width) * u, y + 20 * u), 10 * u, fill=line)

    # Signature stroke.
    ink = (24, 64, 124, 255)
    pts = [(338, 716), (368, 668), (392, 722), (424, 664), (446, 718), (478, 690), (520, 716), (566, 700)]
    d.line([(x * u, y * u) for x, y in pts], fill=ink, width=int(15 * u), joint="curve")

    # Seal with a tick, overlapping the page's lower right corner.
    cx, cy, r = 688 * u, 742 * u, 132 * u
    seal_shadow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(seal_shadow).ellipse((cx - r, cy - r + 10 * u, cx + r, cy + r + 10 * u), fill=(0, 0, 0, 120))
    icon = Image.alpha_composite(icon, seal_shadow.filter(ImageFilter.GaussianBlur(16 * u)))
    d = ImageDraw.Draw(icon)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(245, 166, 35, 255))
    d.ellipse((cx - r + 20 * u, cy - r + 20 * u, cx + r - 20 * u, cy + r - 20 * u), outline=(255, 255, 255, 255), width=int(9 * u))
    tick = [(cx - 54 * u, cy + 2 * u), (cx - 14 * u, cy + 42 * u), (cx + 58 * u, cy - 40 * u)]
    d.line(tick, fill=(255, 255, 255, 255), width=int(30 * u), joint="curve")
    for x, y in (tick[0], tick[2]):
        d.ellipse((x - 15 * u, y - 15 * u, x + 15 * u, y + 15 * u), fill=(255, 255, 255, 255))

    final = icon.resize((1024, 1024), Image.LANCZOS)
    final.save(os.path.join(HERE, "icon.icns"), format="ICNS")
    os.makedirs(os.path.join(HERE, "..", "docs"), exist_ok=True)
    final.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "..", "docs", "icon.png"))


if __name__ == "__main__":
    main()
