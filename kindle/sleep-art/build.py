#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10.1", "numpy"]
# ///
"""Builds the Kindle's sleep screens: a Claude Monet painting over the words
Inkwell's own sleep screen shows.

    kindle/sleep-art/build.py            every painting in PAINTINGS
    kindle/sleep-art/build.py magpie     just that one

For each painting it writes, into screens/:
    NN-name.raw   the screen exactly as the Kindle's framebuffer wants it:
                  1448 rows of 1088 bytes (1072 visible), one grey byte per
                  pixel, only the panel's 16 levels. The hook copies it to
                  /dev/fb0 as it is.
    NN-name.png   the same picture, to look at on the Mac

The text is drawn the way Inkwell draws it (src/ui/sleep.h in its repository):
same fonts, sizes and places, so "SSH over Wi-Fi stays on", which Inkwell
still adds itself under ours, lines up as before.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
W, H, PITCH = 1072, 1448, 1088

# The painting fills the screen down to PAINT_BOTTOM and sinks into black from
# FADE_TOP on, so the words sit on black as they did on the night sky's hills.
PAINT_BOTTOM = 1196
FADE_TOP = 930

# name, title, year, then how to fit it:
#   focus  which part of the painting to keep when it is cropped to the
#          screen's shape: 0 keeps the left or top, 1 the right or bottom
#   gamma  below 1 lifts the middle greys. E-ink shows them darker than a
#          monitor does.
#   trim   how much of each edge to cut off first, as a fraction. Most scans
#          show a sliver of the canvas edge, so a little comes off by default.
PAINTINGS = [
    ("parasol", "Woman with a Parasol", "1875", dict(focus=(0.5, 0.0), gamma=0.95)),
    ("magpie", "The Magpie", "1868\u201369", dict(focus=(0.0, 0.5), gamma=1.05)),
    ("bridge", "Bridge over a Pond of Water Lilies", "1899", dict(focus=(0.5, 0.25), gamma=0.85, trim=0.012)),
    ("san-giorgio", "San Giorgio Maggiore by Twilight", "1908", dict(focus=(0.0, 0.5), gamma=0.9)),
    ("four-trees", "The Four Trees", "1891", dict(focus=(0.45, 0.5), gamma=1.0)),
    ("parliament", "Houses of Parliament, Sunset", "1902", dict(focus=(0.78, 0.5), gamma=0.85)),
    ("rouen", "Rouen Cathedral, West Fa\u00e7ade, Sunlight", "1894", dict(focus=(0.5, 0.12), gamma=1.15)),
    ("parasol-left", "Woman with a Parasol, Facing Left", "1886", dict(focus=(0.5, 0.08), gamma=0.95)),
]

SERIF_ITALIC = HERE / "fonts" / "Cormorant-Italic.ttf"
SANS = HERE / "fonts" / "Inter-Regular.ttf"


def inkwell_font(path, px):
    """The font at Inkwell's size `px`, and how far its baseline sits below
    the top Inkwell positions text by. Inkwell sizes text so that ascent to
    descent spans px (stb_truetype's ScaleForPixelHeight); Pillow sizes by
    the em square."""
    asc, desc = ImageFont.truetype(str(path), 1000).getmetrics()
    return ImageFont.truetype(str(path), px * 1000 / (asc + desc)), round(px * asc / (asc + desc))


def draw_text(page, font_path, px, cx, top, words, ink, spacing=0):
    """Blends centred text onto the page, top edge at `top` as in Inkwell's
    text_center(), and keeps the result on the panel's 16 greys."""
    font, ascent = inkwell_font(font_path, px)
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    if spacing:
        widths = [d.textlength(c, font=font) for c in words]
        x = cx - (sum(widths) + spacing * (len(words) - 1)) / 2
        for c, cw in zip(words, widths):
            d.text((x, top + ascent), c, font=font, fill=255, anchor="ls")
            x += cw + spacing
    else:
        d.text((cx, top + ascent), words, font=font, fill=255, anchor="ms")
    a = np.asarray(mask, dtype=np.float32) / 255
    blended = page + (ink - page) * a
    # The panel shows the top four bits of each byte.
    page[a > 0] = (blended[a > 0].astype(np.uint8) >> 4) * 17


def painting_layer(name, focus=(0.5, 0.5), gamma=1.0, trim=0.008):
    im = Image.open(HERE / "paintings" / f"{name}.jpg").convert("L")
    im = ImageOps.crop(im, (round(im.width * trim), round(im.height * trim)))
    im = ImageOps.fit(im, (W, PAINT_BOTTOM), Image.LANCZOS, centering=focus)
    im = ImageOps.autocontrast(im, cutoff=(0.5, 0.3))
    v = np.asarray(im, dtype=np.float32) / 255
    v = v ** gamma
    v = v - 0.25 * np.sin(2 * np.pi * v) / (2 * np.pi)  # a gentle S: a little more contrast in the middle greys
    im = Image.fromarray((np.clip(v, 0, 1) * 255).astype(np.uint8))
    im = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))  # keeps the brushwork crisp
    v = np.asarray(im, dtype=np.float32)
    # Sink into black towards the bottom.
    t = np.clip((np.arange(PAINT_BOTTOM) - FADE_TOP) / (PAINT_BOTTOM - FADE_TOP), 0, 1)
    v *= (1 - t * t * (3 - 2 * t))[:, None]
    return Image.fromarray(v.astype(np.uint8))


def to_16_greys(im):
    """Floyd-Steinberg dithering down to the panel's 16 levels, so the
    painting's soft tones don't band."""
    pal = Image.new("P", (1, 1))
    pal.putpalette([g for l in range(16) for g in (l * 17,) * 3] + [0] * (256 - 16) * 3)
    idx = im.convert("RGB").quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
    return np.asarray(idx, dtype=np.float32) * 17


def build(n, name, title, year, fit):
    page = np.zeros((H, W), dtype=np.float32)
    page[:PAINT_BOTTOM] = to_16_greys(painting_layer(name, **fit))
    # Inkwell's two lines, where and how sleep.h draws them. (0xF0 and 0xB0
    # there; the panel shows those as its levels 15 and 11.)
    draw_text(page, SERIF_ITALIC, 78, W // 2, H - 250, "Inkwell is asleep", 0xFF)
    draw_text(page, SANS, 32, W // 2, H - 140, "press the power button to wake", 0xBB)
    # Inkwell adds "SSH over Wi-Fi stays on" at H - 86 itself, when it applies.
    # The painting's name goes last, as the small print.
    draw_text(page, SANS, 20, W // 2, H - 44, f"CLAUDE MONET  \u00b7  {title.upper()}, {year}", 0x77, spacing=2.2)
    out = page.astype(np.uint8)
    assert set(np.unique(out)) <= {l * 17 for l in range(16)}
    stem = HERE / "screens" / f"{n:02d}-{name}"
    Image.fromarray(out).save(stem.with_suffix(".png"))
    raw = np.zeros((H, PITCH), dtype=np.uint8)
    raw[:, :W] = out
    stem.with_suffix(".raw").write_bytes(raw.tobytes())
    print(f"{stem.name}: {title}, {year}")


def main():
    only = set(sys.argv[1:])
    unknown = only - {p[0] for p in PAINTINGS}
    if unknown:
        sys.exit(f"no such painting: {', '.join(sorted(unknown))}")
    (HERE / "screens").mkdir(exist_ok=True)
    for n, (name, title, year, fit) in enumerate(PAINTINGS, 1):
        if not only or name in only:
            build(n, name, title, year, fit)


if __name__ == "__main__":
    main()
