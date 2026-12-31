#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10.1", "numpy"]
# ///
"""Mockups of the Inkwell home screen as a digital-watch LCD: seven-segment
digits, dot-matrix words and a bar graph, all drawn from shapes (no font files
for them), at the Kindle's real size (1072x1448) and in its 16 grey levels.

This is the sketch the look was agreed on before kindle/home/home.c was
written; the C is the truth now, and this may drift from it. To try a new
look, change this first: it takes seconds, a build and install take minutes.

    kindle/home/dev/mockup.py FONTS OUT

FONTS is the fonts/ folder of a clone of the Inkwell source
(https://github.com/pragyaangaur/inkwell); OUT is where the PNGs go."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONTS = Path(sys.argv[1])
OUT = Path(sys.argv[2])
W, H, S = 1072, 1448, 3

BAYER = np.array([
    0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
    3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25, 15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21,
]).reshape(8, 8)

# The classic 5x7 dot-matrix alphabet: five column bytes a character, bit 0 on top.
DOTS = {
    " ": "0000000000", "%": "2313086462", "'": "0005030000", "-": "0808080808", ".": "0060600000", "/": "2010080402",
    "0": "3E5149453E", "1": "00427F4000", "2": "4261514946", "3": "2141454B31", "4": "1814127F10", "5": "2745454539",
    "6": "3C4A494930", "7": "0171090503", "8": "3649494936", "9": "064949291E", ":": "0036360000",
    "A": "7E1111117E", "B": "7F49494936", "C": "3E41414122", "D": "7F4141221C", "E": "7F49494941", "F": "7F09090901",
    "G": "3E4149497A", "H": "7F0808087F", "I": "00417F4100", "J": "2040413F01", "K": "7F08142241", "L": "7F40404040",
    "M": "7F020C027F", "N": "7F0408107F", "O": "3E4141413E", "P": "7F09090906", "Q": "3E4151215E", "R": "7F09192946",
    "S": "4649494931", "T": "01017F0101", "U": "3F4040403F", "V": "1F2040201F", "W": "3F4038403F", "X": "6314081463",
    "Y": "0708700807", "Z": "6151494543",
}
SEGS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg"}

FACE, LCD, GHOST, INK = 0x00, 0xDD, 0xBB, 0x00  # the face, the LCD's ground, a segment's shadow on it, a lit segment
SH = (4, 4)  # how far a segment's shadow falls behind it


class Page:
    def __init__(self):
        self.im = Image.new("L", (W * S, H * S), FACE)
        self.d = ImageDraw.Draw(self.im)

    def box(self, x, y, w, h):
        return [round(x * S), round(y * S), round((x + w) * S) - 1, round((y + h) * S) - 1]

    def rect(self, x, y, w, h, fill):
        self.d.rectangle(self.box(x, y, w, h), fill=fill)

    def rr(self, x, y, w, h, r, fill=None, outline=None, width=0):
        self.d.rounded_rectangle(self.box(x, y, w, h), round(r * S), fill=fill, outline=outline, width=round(width * S))

    def poly(self, pts, fill):
        self.d.polygon([(px * S, py * S) for px, py in pts], fill=fill)

    def vgrad(self, x, y, w, h, top, bottom):
        g = np.linspace(top, bottom, round(h * S)).astype(np.uint8)[:, None].repeat(round(w * S), axis=1)
        self.im.paste(Image.fromarray(g, "L"), (round(x * S), round(y * S)))

    def label(self, px, x, y, s, fill=INK, anchor="ls", track=2):
        """The small printed-looking words an LCD has for its flags."""
        f = ImageFont.truetype(str(FONTS / "Inter-ExtraBold.ttf"), round(px * S))
        widths = [f.getlength(c) / S + track for c in s]
        total = sum(widths) - track
        x -= total / 2 if anchor[0] == "m" else total if anchor[0] == "r" else 0
        for c, w in zip(s, widths):
            self.d.text((x * S, y * S), c, font=f, fill=fill, anchor="l" + anchor[1])
            x += w
        return total

    def finish(self):
        a = np.asarray(self.im.resize((W, H), Image.LANCZOS)).astype(np.int32)
        t = np.tile(BAYER * 4, (H // 8 + 1, W // 8 + 1))[:H, :W]
        return Image.fromarray((np.clip((a * 15 + t) // 255, 0, 15) * 17).astype(np.uint8), "L")


def lit(draw, shadow=True):
    """Draws a lit LCD shape: its faint shadow on the ground behind, then the shape."""
    if shadow:
        draw(SH[0], SH[1], GHOST)
    draw(0, 0, None)


def dm_width(text, pitch):
    return len(text) * 6 * pitch - pitch


def dm(p, text, x, y, pitch, fill=INK, shadow=True):
    """Dot-matrix words, each dot a small square."""
    d = pitch * 0.86

    def draw(dx, dy, col):
        for i, ch in enumerate(text):
            cols = bytes.fromhex(DOTS[ch])
            for c in range(5):
                for r in range(7):
                    if cols[c] >> r & 1:
                        p.rr(x + dx + (i * 6 + c) * pitch, y + dy + r * pitch, d, d, pitch * 0.1, col if col is not None else fill)

    lit(draw, shadow)
    return dm_width(text, pitch)


def seg_digit(p, ch, x, y, w, h, t, fill, slant=0.085):
    g = t * 0.11
    sk = lambda X, Y: (X + (y + h - Y) * slant, Y)

    def hseg(yc):
        x0, x1, k = x + t / 2 + g, x + w - t / 2 - g, t / 2
        p.poly([sk(*q) for q in [(x0, yc), (x0 + k, yc - k), (x1 - k, yc - k), (x1, yc), (x1 - k, yc + k), (x0 + k, yc + k)]], fill)

    def vseg(xc, y0, y1):
        k = t / 2
        p.poly([sk(*q) for q in [(xc, y0), (xc + k, y0 + k), (xc + k, y1 - k), (xc, y1), (xc - k, y1 - k), (xc - k, y0 + k)]], fill)

    top, mid, bot, left, right = y + t / 2, y + h / 2, y + h - t / 2, x + t / 2, x + w - t / 2
    if ch == ":":
        for yc in (y + h * 0.32, y + h * 0.68):
            k = t * 0.5
            p.poly([sk(*q) for q in [(x + w / 2 - k, yc - k), (x + w / 2 + k, yc - k), (x + w / 2 + k, yc + k), (x + w / 2 - k, yc + k)]], fill)
        return
    on = SEGS[ch]
    if "a" in on: hseg(top)
    if "g" in on: hseg(mid)
    if "d" in on: hseg(bot)
    if "f" in on: vseg(left, top + g, mid - g)
    if "e" in on: vseg(left, mid + g, bot - g)
    if "b" in on: vseg(right, top + g, mid - g)
    if "c" in on: vseg(right, mid + g, bot - g)


def seg(p, text, x, y, w, h, t, gap, fill=INK, shadow=True):
    """Seven-segment digits. A colon takes a narrow cell."""
    def draw(dx, dy, col):
        cx = x
        for ch in text:
            cw = w * 0.42 if ch == ":" else w
            seg_digit(p, ch, cx + dx, y + dy, cw, h, t, col if col is not None else fill)
            cx += cw + gap

    lit(draw, shadow)


def seg_width(text, w, gap):
    return sum((w * 0.42 if c == ":" else w) + gap for c in text) - gap


def bar(p, x, y, w, h, n, on, fill=INK):
    """A bar graph of n thin bars, the first `on` of them lit."""
    pitch = w / n
    bw = pitch * 0.62

    def draw(dx, dy, col):
        for i in range(on):
            p.rect(x + dx + i * pitch, y + dy, bw, h, col if col is not None else fill)

    for i in range(on, n):  # the unlit bars show faintly, as on a real LCD
        p.rect(x + i * pitch, y, bw, h, 0xCC)
    lit(draw)


# ---- the screen ----------------------------------------------------------------

EDGE = 30            # the empty black face around the LCD
LX, LY = EDGE, EDGE  # the LCD window
LW, LH = W - 2 * EDGE, H - 2 * EDGE
PAD = 46             # from the LCD's edge to what is shown on it
X0, X1 = LX + PAD, LX + LW - PAD
RULE1, RULE2, RULE3 = 152, 272, 606
ROW_H = (LY + LH - RULE3) / 6
APPS = ["BOOKS", "KOREADER", "FILES", "DASHBOARD", "ARXIV", "TERMINAL"]


def glass(p):
    """The face and the LCD behind its window, with the shadow of the window's upper lip."""
    c = 22
    p.rr(11, 11, W - 22, H - 22, 26, outline=0x77, width=2.5)  # the trim line a watch face has, left plain
    p.poly([(LX + c, LY), (LX + LW - c, LY), (LX + LW, LY + c), (LX + LW, LY + LH - c), (LX + LW - c, LY + LH),
            (LX + c, LY + LH), (LX, LY + LH - c), (LX, LY + c)], LCD)
    p.vgrad(LX + c, LY, LW - 2 * c, 20, 0x88, LCD)


def rule(p, y, t=3):
    p.rect(X0, y, X1 - X0, t, INK)


def strip(p, battery=95):
    """Battery as a bar graph from 0 to 100, and the flags."""
    y = LY + 44
    p.label(26, X0, y + 36, "0")
    bx = X0 + 34
    bar(p, bx, y, 560, 40, 28, round(battery * 28 / 100))
    p.label(26, bx + 560 + 8, y + 36, "100")
    p.label(26, X1, y + 36, "WIFI", anchor="rs")
    p.label(26, X1 - 110, y + 36, "USB", anchor="rs")


def clock(p):
    rule(p, RULE1)
    dm(p, "TUE 29 DEC", X0, RULE1 + 30, 9)
    p.label(26, X1, RULE1 + 30 + 63, "CHG", anchor="rs")
    rule(p, RULE2)
    w, h, t, gap = 172, 262, 34, 34
    tw = seg_width("21:55", w, gap)
    seg(p, "21:55", (W - tw) / 2 - 10, RULE2 + 36, w, h, t, gap)


def rows(p, pressed=-1, first=0):
    rule(p, RULE3, 4)
    for i, name in enumerate(APPS):
        if i < first:
            continue
        y = RULE3 + i * ROW_H
        ty = y + (ROW_H - 7 * 12) / 2 + 2
        if i == pressed:  # held down: the row's segments reverse
            p.rect(LX, y + 4, LW, ROW_H - 4, INK)
            dm(p, name, X0, ty, 12, fill=LCD, shadow=False)
        else:
            dm(p, name, X0, ty, 12)
        if i and i - 1 != pressed and i != pressed:
            p.rect(X0, y, X1 - X0, 2, 0x44)


def home(pressed=-1):
    p = Page()
    glass(p)
    strip(p)
    clock(p)
    rows(p, pressed)
    return p


def soft_key(p, x, y, w, h, name):
    p.rr(x + SH[0], y + SH[1], w, h, 16, outline=GHOST, width=5)
    p.rr(x, y, w, h, 16, outline=INK, width=5)
    dm(p, name, x + (w - dm_width(name, 8)) / 2, y + (h - 56) / 2, 8)


def panel():
    """The pull-down panel: light, Wi-Fi, battery, Settings and Sleep."""
    p = Page()
    glass(p)
    strip(p)
    rule(p, RULE1)
    y = RULE1 + 44
    p.label(28, X0, y + 52, "LIGHT")
    bar(p, X0 + 150, y, 600, 70, 20, 8)
    seg(p, "40", X1 - seg_width("40", 50, 12) - 8, y - 4, 50, 78, 11, 12)
    y += 128
    p.rect(X0, y - 28, X1 - X0, 2, 0x44)
    p.label(28, X0, y + 50, "WIFI")
    dm(p, "HOME NETWORK", X0 + 150, y + 2, 7)
    p.label(26, X1, y + 50, "ON", anchor="rs")
    y += 108
    p.rect(X0, y - 28, X1 - X0, 2, 0x44)
    p.label(28, X0, y + 50, "BATT")
    dm(p, "95% CHARGING", X0 + 150, y + 2, 7)
    y += 104
    gap = 30
    kw = (X1 - X0 - gap) / 2
    soft_key(p, X0, y, kw, 112, "SETTINGS")
    soft_key(p, X0 + kw + gap, y, kw, 112, "SLEEP")
    bottom = RULE3 + ROW_H
    p.rect(LX, bottom - 6, LW, 6, INK)  # the panel's lower edge
    for i in range(3):
        p.rect(W / 2 - 40, bottom - 40 + i * 10, 80, 4, 0x44)
    rows_below = Page()
    glass(rows_below)
    rows(rows_below, first=1)
    crop = (0, round(bottom * S), W * S, H * S)
    p.im.paste(rows_below.im.crop(crop), crop[:2])
    p.d = ImageDraw.Draw(p.im)
    p.rect(X0, bottom, X1 - X0, 3, LCD)
    return p


def sheet(panels, captions):
    pad, gap, cap = 70, 70, 110
    out = Image.new("L", (pad * 2 + len(panels) * W + (len(panels) - 1) * gap, pad + H + cap), 0x9A)
    d = ImageDraw.Draw(out)
    f = ImageFont.truetype(str(FONTS / "Inter-SemiBold.ttf"), 44)
    for i, (im, c) in enumerate(zip(panels, captions)):
        x = pad + i * (W + gap)
        d.rounded_rectangle([x - 10, pad - 10, x + W + 9, pad + H + 9], 20, fill=0x30)
        out.paste(im, (x, pad))
        d.text((x + W / 2, pad + H + 62), c, font=f, fill=0x10, anchor="mm")
    return out


OUT.mkdir(parents=True, exist_ok=True)
a, b, c = home().finish(), home(pressed=0).finish(), panel().finish()
a.save(OUT / "home.png")
b.save(OUT / "home-pressed.png")
c.save(OUT / "panel.png")
s = sheet([a, b, c], ["Home", "A row held down", "Pull-down panel"])
s.resize((s.width // 2, s.height // 2), Image.LANCZOS).save(OUT / "inkwell-lcd-mockup.png")
print("wrote", sorted(q.name for q in OUT.iterdir()))
