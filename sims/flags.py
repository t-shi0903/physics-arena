"""Country flags drawn with cairo (simple, geometrically accurate designs only).

Each flag is drawn at its real aspect ratio, centered on the given square box
(the caller clips it to a circle). Only flags whose design can be drawn exactly
with stripes, crosses and discs are included; add more carefully.
Avoid adding flags in ways that could read as political statements.
"""
import math

import cairo


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


# kind: v = vertical stripes, h = horizontal stripes (with optional weights),
#       disc = field + disc, nordic = Nordic cross, swiss = Swiss cross
FLAGS = {
    "JP": {"name": "JAPAN", "ratio": 1.5, "kind": "disc", "field": "#ffffff", "disc": "#bc002d", "dx": 0.5, "dr": 0.3, "accent": "#bc002d"},
    "BD": {"name": "BANGLADESH", "ratio": 5 / 3, "kind": "disc", "field": "#006a4e", "disc": "#f42a41", "dx": 0.45, "dr": 0.333, "accent": "#006a4e"},
    "FR": {"name": "FRANCE", "ratio": 1.5, "kind": "v", "colors": ["#0055a4", "#ffffff", "#ef4135"], "accent": "#0055a4"},
    "IT": {"name": "ITALY", "ratio": 1.5, "kind": "v", "colors": ["#009246", "#ffffff", "#ce2b37"], "accent": "#009246"},
    "IE": {"name": "IRELAND", "ratio": 2.0, "kind": "v", "colors": ["#169b62", "#ffffff", "#ff883e"], "accent": "#169b62"},
    "BE": {"name": "BELGIUM", "ratio": 15 / 13, "kind": "v", "colors": ["#000000", "#fdda24", "#ef3340"], "accent": "#fdda24"},
    "NG": {"name": "NIGERIA", "ratio": 2.0, "kind": "v", "colors": ["#008751", "#ffffff", "#008751"], "accent": "#008751"},
    "PE": {"name": "PERU", "ratio": 1.5, "kind": "v", "colors": ["#d91023", "#ffffff", "#d91023"], "accent": "#d91023"},
    "DE": {"name": "GERMANY", "ratio": 5 / 3, "kind": "h", "colors": ["#000000", "#dd0000", "#ffce00"], "accent": "#ffce00"},
    "NL": {"name": "NETHERLANDS", "ratio": 1.5, "kind": "h", "colors": ["#ae1c28", "#ffffff", "#21468b"], "accent": "#21468b"},
    "AT": {"name": "AUSTRIA", "ratio": 1.5, "kind": "h", "colors": ["#c8102e", "#ffffff", "#c8102e"], "accent": "#c8102e"},
    "HU": {"name": "HUNGARY", "ratio": 2.0, "kind": "h", "colors": ["#ce2939", "#ffffff", "#477050"], "accent": "#477050"},
    "EE": {"name": "ESTONIA", "ratio": 11 / 7, "kind": "h", "colors": ["#0072ce", "#000000", "#ffffff"], "accent": "#0072ce"},
    "LT": {"name": "LITHUANIA", "ratio": 5 / 3, "kind": "h", "colors": ["#fdb913", "#006a44", "#c1272d"], "accent": "#fdb913"},
    "PL": {"name": "POLAND", "ratio": 1.6, "kind": "h", "colors": ["#ffffff", "#dc143c"], "accent": "#dc143c"},
    "ID": {"name": "INDONESIA", "ratio": 1.5, "kind": "h", "colors": ["#ff0000", "#ffffff"], "accent": "#ff0000"},
    "CO": {"name": "COLOMBIA", "ratio": 1.5, "kind": "h", "colors": ["#fcd116", "#003893", "#ce1126"], "weights": [2, 1, 1], "accent": "#fcd116"},
    "TH": {"name": "THAILAND", "ratio": 1.5, "kind": "h", "colors": ["#a51931", "#f4f5f8", "#2d2a4a", "#f4f5f8", "#a51931"], "weights": [1, 1, 2, 1, 1], "accent": "#a51931"},
    "SE": {"name": "SWEDEN", "ratio": 1.6, "kind": "nordic", "field": "#006aa7", "cross": "#fecc02", "accent": "#fecc02"},
    "FI": {"name": "FINLAND", "ratio": 18 / 11, "kind": "nordic", "field": "#ffffff", "cross": "#002f6c", "accent": "#002f6c"},
    "DK": {"name": "DENMARK", "ratio": 37 / 28, "kind": "nordic", "field": "#c8102e", "cross": "#ffffff", "accent": "#c8102e"},
    "NO": {"name": "NORWAY", "ratio": 22 / 16, "kind": "nordic", "field": "#ba0c2f", "cross": "#00205b", "border": "#ffffff", "accent": "#ba0c2f"},
    "IS": {"name": "ICELAND", "ratio": 25 / 18, "kind": "nordic", "field": "#02529c", "cross": "#dc1e35", "border": "#ffffff", "accent": "#02529c"},
    "US": {"name": "USA", "ratio": 1.9, "kind": "us", "accent": "#3c3b6e"},
    "GB": {"name": "UK", "ratio": 2.0, "kind": "uk", "accent": "#012169"},
    "CH": {"name": "SWITZERLAND", "ratio": 1.0, "kind": "swiss", "field": "#da291c", "cross": "#ffffff", "accent": "#da291c"},
}


# Flags that look alike when drawn small inside a moving disc: never use two from one group in the same video.
SIMILAR = [{"IT", "IE"}, {"ID", "PL"}, {"AT", "PE"}, {"FR", "NL"}, {"DK", "CH"}]


def conflicts(keys):
    """Return the look-alike pairs found in a participant list (empty list = OK)."""
    ks = set(keys)
    return [sorted(g & ks) for g in SIMILAR if len(g & ks) > 1]


def pick_distinct(rng, n, pool=None):
    pool = sorted(pool or FLAGS)
    out = []
    for k in rng.permutation(pool):
        if not conflicts(out + [str(k)]):
            out.append(str(k))
        if len(out) == n:
            break
    return out


def _star(ctx, cx, cy, r, points=5, inner=0.382):
    ctx.new_path()
    for i in range(points * 2):
        a = -math.pi / 2 + i * math.pi / points
        rr = r if i % 2 == 0 else r * inner
        ctx.line_to(cx + rr * math.cos(a), cy + rr * math.sin(a))
    ctx.close_path()
    ctx.fill()


def _union(ctx, fx, fy, fw, fh):
    """Union Flag, 2:1 (60x30 units): saltires counterchanged with 180-degree rotational symmetry."""
    u = fh / 30
    cx, cy = fx + fw / 2, fy + fh / 2
    ctx.set_source_rgb(*_rgb("#012169"))
    ctx.rectangle(fx, fy, fw, fh)
    ctx.fill()
    ctx.save()
    ctx.rectangle(fx, fy, fw, fh)
    ctx.clip()
    ctx.set_source_rgb(1, 1, 1)
    ctx.set_line_width(6 * u)
    ctx.move_to(fx, fy); ctx.line_to(fx + fw, fy + fh); ctx.stroke()
    ctx.move_to(fx + fw, fy); ctx.line_to(fx, fy + fh); ctx.stroke()
    ctx.set_source_rgb(*_rgb("#c8102e"))
    for qx, qy in ((0, 0), (1, 0), (1, 1), (0, 1)):
        ex, ey = fx + qx * fw, fy + qy * fh
        dx, dy = ex - cx, ey - cy
        L = math.hypot(dx, dy)
        dx, dy = dx / L, dy / L
        nx, ny = dy, -dx  # red band lies on this side of the white diagonal's centre line
        ctx.save()
        ctx.rectangle(min(cx, ex), min(cy, ey), fw / 2, fh / 2)
        ctx.clip()
        ctx.move_to(cx, cy)
        ctx.line_to(ex, ey)
        ctx.line_to(ex + nx * 2 * u, ey + ny * 2 * u)
        ctx.line_to(cx + nx * 2 * u, cy + ny * 2 * u)
        ctx.close_path()
        ctx.fill()
        ctx.restore()
    ctx.set_source_rgb(1, 1, 1)
    ctx.rectangle(cx - 5 * u, fy, 10 * u, fh); ctx.fill()
    ctx.rectangle(fx, cy - 5 * u, fw, 10 * u); ctx.fill()
    ctx.set_source_rgb(*_rgb("#c8102e"))
    ctx.rectangle(cx - 3 * u, fy, 6 * u, fh); ctx.fill()
    ctx.rectangle(fx, cy - 3 * u, fw, 6 * u); ctx.fill()
    ctx.restore()


def draw_flag(ctx, key, x, y, w, h):
    f = FLAGS[key]
    fh = h
    fw = h * f["ratio"]
    fx = x + w / 2 - fw / 2
    fy = y
    ctx.new_path()
    k = f["kind"]
    if k in ("v", "h"):
        cols = f["colors"]
        wts = f.get("weights", [1] * len(cols))
        tot = sum(wts)
        acc = 0
        for c, wt in zip(cols, wts):
            ctx.set_source_rgb(*_rgb(c))
            if k == "v":
                ctx.rectangle(fx + fw * acc / tot, fy, fw * wt / tot + 0.5, fh)
            else:
                ctx.rectangle(fx, fy + fh * acc / tot, fw, fh * wt / tot + 0.5)
            ctx.fill()
            acc += wt
    elif k == "disc":
        ctx.set_source_rgb(*_rgb(f["field"]))
        ctx.rectangle(fx, fy, fw, fh)
        ctx.fill()
        ctx.set_source_rgb(*_rgb(f["disc"]))
        ctx.arc(fx + fw * f["dx"], fy + fh / 2, fh * f["dr"], 0, 2 * math.pi)
        ctx.fill()
    elif k == "nordic":
        ctx.set_source_rgb(*_rgb(f["field"]))
        ctx.rectangle(fx, fy, fw, fh)
        ctx.fill()
        # cross centered vertically, vertical bar at 3/8 of the width (approx. for all Nordic flags)
        bx = fx + fw * 0.375
        by = fy + fh / 2
        if "border" in f:
            t = fh * 0.25
            ctx.set_source_rgb(*_rgb(f["border"]))
            ctx.rectangle(bx - t / 2, fy, t, fh); ctx.fill()
            ctx.rectangle(fx, by - t / 2, fw, t); ctx.fill()
            t2 = fh * 0.125
        else:
            t2 = fh * 0.2
        ctx.set_source_rgb(*_rgb(f["cross"]))
        ctx.rectangle(bx - t2 / 2, fy, t2, fh); ctx.fill()
        ctx.rectangle(fx, by - t2 / 2, fw, t2); ctx.fill()
    elif k == "us":
        # official proportions (Executive Order 10834): 13 stripes, canton 7 stripes x 0.76 hoist, 50 stars
        for i in range(13):
            ctx.set_source_rgb(*_rgb("#b22234" if i % 2 == 0 else "#ffffff"))
            ctx.rectangle(fx, fy + fh * i / 13, fw, fh / 13 + 0.5)
            ctx.fill()
        ctx.set_source_rgb(*_rgb("#3c3b6e"))
        ctx.rectangle(fx, fy, fh * 0.76, fh * 7 / 13)
        ctx.fill()
        ctx.set_source_rgb(1, 1, 1)
        for row in range(9):
            cols = range(1, 12, 2) if row % 2 == 0 else range(2, 11, 2)
            for c in cols:
                _star(ctx, fx + fh * 0.063 * c, fy + fh * 0.054 * (row + 1), fh * 0.0308)
    elif k == "uk":
        _union(ctx, fx, fy, fw, fh)
    elif k == "swiss":
        ctx.set_source_rgb(*_rgb(f["field"]))
        ctx.rectangle(fx, fy, fw, fh)
        ctx.fill()
        u = fh / 32
        cx, cy = fx + fw / 2, fy + fh / 2
        ctx.set_source_rgb(*_rgb(f["cross"]))
        ctx.rectangle(cx - 3 * u, cy - 10 * u, 6 * u, 20 * u); ctx.fill()
        ctx.rectangle(cx - 10 * u, cy - 3 * u, 20 * u, 6 * u); ctx.fill()
    ctx.new_path()


if __name__ == "__main__":
    # preview sheet: python sims/flags.py out.png
    import sys
    keys = sorted(FLAGS)
    cols = 6
    rows = math.ceil(len(keys) / cols)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, cols * 200, rows * 230)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(0.04, 0.05, 0.1)
    ctx.paint()
    for i, k in enumerate(keys):
        r, c = divmod(i, cols)
        x, y = c * 200 + 100, r * 230 + 100
        ctx.save()
        ctx.arc(x, y, 70, 0, 2 * math.pi)
        ctx.clip()
        draw_flag(ctx, k, x - 70, y - 70, 140, 140)
        ctx.restore()
        ctx.set_source_rgb(1, 1, 1)
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(20)
        e = ctx.text_extents(FLAGS[k]["name"])
        ctx.move_to(x - e.width / 2, y + 100)
        ctx.show_text(FLAGS[k]["name"])
    surf.write_to_png(sys.argv[1] if len(sys.argv) > 1 else "flags.png")
