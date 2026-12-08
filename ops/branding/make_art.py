"""Channel art (icon 800x800, banner 2560x1440) drawn in code, in the videos' visual style."""
import math
import os
import sys

import cairo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sims"))
from flags import draw_flag  # noqa: E402

BG = (0.035, 0.045, 0.09)
RING = (0.92, 0.94, 1.0)


def text(ctx, s, x, y, size, rgb=(1, 1, 1), bold=True):
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    e = ctx.text_extents(s)
    ctx.set_source_rgb(*rgb)
    ctx.move_to(x - e.width / 2 - e.x_bearing, y)
    ctx.show_text(s)


def ring(ctx, cx, cy, r, w, gap_at=-0.6, gap=0.55):
    ctx.set_source_rgb(*RING)
    ctx.set_line_width(w)
    ctx.new_path()
    ctx.arc(cx, cy, r, gap_at + gap / 2, gap_at - gap / 2 + 2 * math.pi)
    ctx.stroke()


def flag_ball(ctx, key, x, y, r):
    ctx.save()
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.clip()
    draw_flag(ctx, key, x - r, y - r, 2 * r, 2 * r)
    ctx.restore()
    ctx.set_source_rgb(1, 1, 1)
    ctx.set_line_width(max(2, r * 0.09))
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.stroke()


def color_ball(ctx, rgb, x, y, r):
    ctx.set_source_rgb(*rgb)
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.fill()
    ctx.set_source_rgba(1, 1, 1, 0.9)
    ctx.set_line_width(r * 0.09)
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.stroke()


def glow(ctx, x, y, r, rgb, a=0.35):
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    g.add_color_stop_rgba(0, *rgb, a)
    g.add_color_stop_rgba(1, *rgb, 0)
    ctx.set_source(g)
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.fill()


def icon(path):
    S = 800
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, S, S)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(*BG)
    ctx.paint()
    glow(ctx, 400, 400, 420, (0.25, 0.35, 0.9), 0.35)
    ring(ctx, 400, 400, 270, 34, gap_at=-0.75, gap=0.62)
    color_ball(ctx, (0.9, 0.16, 0.2), 305, 470, 92)     # red
    color_ball(ctx, (0.15, 0.45, 0.95), 480, 420, 78)   # blue
    # the yellow ball escapes through the gap, with a fading trail behind it
    ex, ey = 400 + 330 * math.cos(-0.75), 400 + 330 * math.sin(-0.75)
    for k, a in ((0.55, 0.12), (0.68, 0.22), (0.81, 0.4)):
        ctx.set_source_rgba(0.98, 0.78, 0.15, a)
        ctx.arc(400 + (ex - 400) * k, 400 + (ey - 400) * k, 40, 0, 2 * math.pi)
        ctx.fill()
    color_ball(ctx, (0.98, 0.78, 0.15), ex, ey, 48)
    surf.write_to_png(path)


def banner(path):
    W, H = 2560, 1440
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(*BG)
    ctx.paint()
    glow(ctx, W / 2, H / 2, 1100, (0.22, 0.3, 0.85), 0.28)
    # big arenas outside the mobile-safe area (seen on desktop/TV), flag balls inside its side margins
    ring(ctx, 230, 720, 250, 14, gap_at=0.0, gap=0.6)
    ring(ctx, 2330, 720, 250, 14, gap_at=3.14, gap=0.6)
    for key, x, y, r in (("US", 600, 650, 62), ("GB", 650, 800, 52), ("DE", 1960, 650, 58), ("FR", 1910, 800, 50),
                         ("SE", 180, 640, 50), ("NL", 280, 800, 44), ("JP", 2380, 650, 48), ("NO", 2290, 790, 44)):
        flag_ball(ctx, key, x, y, r)
    # text inside the safe area (1546x423 centred), clear of the balls
    text(ctx, "PHYSICS ARENA", W / 2, H / 2 + 25, 128)
    text(ctx, "Real physics. Real battles. A new one every day.", W / 2, H / 2 + 105, 44, (0.8, 0.85, 1.0), bold=False)
    surf.write_to_png(path)


if __name__ == "__main__":
    icon(os.path.join(HERE, "icon.png"))
    banner(os.path.join(HERE, "banner.png"))
    print("ok")
