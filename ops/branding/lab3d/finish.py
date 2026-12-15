"""Adds the text to the Blender renders of make_art.py and writes ops/branding/lab3d/{icon,banner}.png.

    python3 ops/branding/lab3d/finish.py <icon_raw.png> <banner_raw.png>
Banner: everything that matters stays inside the 1546x423 centre band (visible on every device).
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Black.otf"
FONT_B = "/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf"
STEP_RGB = [(40, 150, 240), (60, 190, 70), (245, 175, 20), (245, 100, 25), (240, 40, 110)]


def centred(d, cx, y, s, font, fill):
    w = d.textlength(s, font=font)
    d.text((cx - w / 2, y), s, font=font, fill=fill)
    return w


def banner(raw, out):
    im = Image.open(raw).convert("RGB")
    d = ImageDraw.Draw(im)
    cx = im.width // 2
    title = ImageFont.truetype(FONT, 104)
    # "PHYSICS LAB" white + "3D" in the jelly pink
    a, b = "PHYSICS LAB ", "3D"
    wa, wb = d.textlength(a, font=title), d.textlength(b, font=title)
    x0, y0 = cx - (wa + wb) / 2, 522
    for dx, dy in ((0, 5),):                               # soft drop shadow for contrast
        d.text((x0 + dx, y0 + dy), a + b, font=title, fill=(0, 0, 0))
    d.text((x0, y0), a, font=title, fill=(255, 255, 255))
    d.text((x0 + wa, y0), b, font=title, fill=(255, 70, 140))
    sub = ImageFont.truetype(FONT_B, 40)
    s = "SAME TEST  ·  0% TO 100%  ·  NEW 3D EXPERIMENTS DAILY"
    centred(d, cx, 642 + 2, s, sub, (0, 0, 0))
    centred(d, cx, 642, s, sub, (225, 230, 245))
    # 0 % .. 100 % under the cubes, in the videos' HUD step colours
    import json
    lab = ImageFont.truetype(FONT, 46)
    for (x, y), pct, rgb in zip(json.load(open(raw + ".json")), (0, 25, 50, 75, 100), STEP_RGB):
        centred(d, x, y + 12 + 3, f"{pct}%", lab, (0, 0, 0))
        centred(d, x, y + 12, f"{pct}%", lab, rgb)
    im.save(out, optimize=True)


def icon(raw, out):
    Image.open(raw).convert("RGB").save(out, optimize=True)


if __name__ == "__main__":
    icon(sys.argv[1], os.path.join(HERE, "icon.png"))
    banner(sys.argv[2], os.path.join(HERE, "banner.png"))
