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
    # 2026-12-09: target markets (Canada, Australia) + countries our viewers come from / name in comments
    # ("comment your country to enter", pipeline/entries.py). focus = horizontal centre of the disc crop (0.5 default).
    "CA": {"name": "CANADA", "ratio": 2.0, "kind": "ca", "colors": ["#d52b1e", "#ffffff"], "accent": "#d52b1e"},
    "AU": {"name": "AUSTRALIA", "ratio": 2.0, "kind": "au", "focus": 0.36, "colors": ["#012169", "#ffffff", "#e4002b"], "accent": "#012169"},
    "BR": {"name": "BRAZIL", "ratio": 10 / 7, "kind": "br", "colors": ["#009c3b", "#ffdf00", "#002776"], "accent": "#009c3b"},
    "VN": {"name": "VIETNAM", "ratio": 1.5, "kind": "vn", "colors": ["#da251d", "#ffff00"], "accent": "#da251d"},
    "PH": {"name": "PHILIPPINES", "ratio": 2.0, "kind": "ph", "focus": 0.3, "colors": ["#0038a8", "#ce1126", "#fcd116", "#ffffff"], "accent": "#0038a8"},
    "IN": {"name": "INDIA", "ratio": 1.5, "kind": "in", "colors": ["#ff9933", "#ffffff", "#138808"], "accent": "#ff9933"},
    "ES": {"name": "SPAIN", "ratio": 1.5, "kind": "h", "colors": ["#aa151b", "#f1bf00", "#aa151b"], "weights": [1, 2, 1], "accent": "#f1bf00"},
    "GR": {"name": "GREECE", "ratio": 1.5, "kind": "gr", "focus": 0.42, "colors": ["#0d5eaf", "#ffffff"], "accent": "#0d5eaf"},
    "TR": {"name": "TÜRKIYE", "ratio": 1.5, "kind": "tr", "focus": 0.45, "colors": ["#e30a17", "#ffffff"], "accent": "#e30a17"},
    "CZ": {"name": "CZECHIA", "ratio": 1.5, "kind": "cz", "focus": 0.4, "colors": ["#11457e", "#ffffff", "#d7141a"], "accent": "#11457e"},
    "RO": {"name": "ROMANIA", "ratio": 1.5, "kind": "v", "colors": ["#002b7f", "#fcd116", "#ce1126"], "accent": "#fcd116"},
    "AR": {"name": "ARGENTINA", "ratio": 14 / 9, "kind": "ar", "colors": ["#74acdf", "#ffffff", "#f6b40e"], "accent": "#74acdf"},
}

# Canada's 11-point maple leaf (Wikimedia "Flag of Canada" path, arcs of the notches drawn as straight lines;
# units: the white square is 2400 wide, origin at its centre, y down).
_LEAF = "m-90 2030 45-863 -111-98 -859 151 116-320 -20-73 -941-762 212-99 34-79 -186-572 542 115 73-38 105-247 " \
        "423 454 111-57 -204-1052 327 189 91-27 332-652 332 652 91 27 327-189 -204 1052 111 57 423-454 105 247 " \
        "73 38 542-115 -186 572 34 79 212 99 -941 762 -20 73 116 320 -859-151 -111 98 45 863z"


def _leaf_points():
    import re
    nums = [int(v) for v in re.findall(r"-?\d+", _LEAF)]
    x, y = nums[0], nums[1]
    pts = [(x, y)]
    for i in range(2, len(nums) - 1, 2):
        x, y = x + nums[i], y + nums[i + 1]
        pts.append((x, y))
    return pts


# Flags that look alike when drawn small inside a moving disc: never use two from one group in the same video.
# Since 2026-12-10 flags are always drawn upright (flag respect rule), so the pairs that only looked alike while
# the discs spun (vertical vs horizontal tricolours: AT/PE, FR/NL, IE/IN, HU/IT, CZ/PH, AU/GB, TR/VN) were dropped
# after a side-by-side check at disc size; FR+NL and GB+AU (all high-RPM markets) can meet again.
SIMILAR = [{"IT", "IE"}, {"ID", "PL"}, {"DK", "CH"}, {"RO", "BE"}]


# Pairs that must never meet in one video (owner 2026-12-10: no country may feel insulted): current wars,
# territorial/historical disputes and non-recognition. Not drawn by us yet = harmless, but listed so that a flag
# added later is covered. Head-to-head pairs of these turn comment sections into fights and hurt ad suitability.
SENSITIVE = [{"RU", "UA"}, {"IL", "PS"}, {"IL", "IR"}, {"IL", "LB"}, {"IL", "SY"}, {"IN", "PK"}, {"IN", "CN"},
             {"AF", "PK"}, {"CN", "TW"}, {"CN", "HK"}, {"CN", "JP"}, {"JP", "KR"}, {"KR", "KP"}, {"US", "KP"},
             {"US", "IR"}, {"SA", "IR"}, {"AM", "AZ"}, {"AM", "TR"}, {"GR", "TR"}, {"CY", "TR"}, {"RS", "XK"},
             {"GE", "RU"}, {"AR", "GB"}, {"ET", "ER"}, {"SD", "SS"}, {"MA", "DZ"}, {"VE", "GY"}, {"KH", "TH"},
             {"PE", "CL"}, {"BO", "CL"}]

AVOID = SIMILAR + SENSITIVE   # every participant picker and gate uses this


def sensitive(keys):
    """Sensitive pairs found in a participant list (empty list = OK)."""
    ks = set(keys)
    return [sorted(g & ks) for g in SENSITIVE if len(g & ks) > 1]


def conflicts(keys):
    """Return the look-alike or sensitive pairs found in a participant list (empty list = OK)."""
    ks = set(keys)
    return [sorted(g & ks) for g in AVOID if len(g & ks) > 1]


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


def _fill(ctx, col, x, y, w, h):
    ctx.new_path()
    ctx.set_source_rgb(*_rgb(col))
    ctx.rectangle(x, y, w, h)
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
    fx = x + w / 2 - fw * f.get("focus", 0.5)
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
    elif k == "ca":   # 1:2:1 pale (red, white square, red), red maple leaf
        _fill(ctx, "#d52b1e", fx, fy, fw, fh)
        _fill(ctx, "#ffffff", fx + fw / 4, fy, fw / 2, fh)
        sc = fh / 4800   # flag 9600 x 4800 units
        cx, cy = fx + fw / 2, fy + fh / 2
        pts = _leaf_points()
        ys = [p[1] for p in pts]
        oy = (max(ys) + min(ys)) / 2
        ctx.set_source_rgb(*_rgb("#d52b1e"))
        ctx.new_path()
        for px, py in pts:
            ctx.line_to(cx + px * sc, cy + (py - oy) * sc)
        ctx.close_path(); ctx.fill()
    elif k == "au":   # Union Flag canton, Commonwealth Star (7 points), Southern Cross
        _fill(ctx, "#012169", fx, fy, fw, fh)
        _union(ctx, fx, fy, fw / 2, fh / 2)
        ctx.set_source_rgb(1, 1, 1)
        _star(ctx, fx + fw / 4, fy + fh * 0.75, fh * 0.15, points=7, inner=0.4444)
        for sx, sy, r, n in ((0.75, 1 / 6, 1 / 14, 7), (0.75, 5 / 6, 1 / 14, 7), (0.6333, 0.4089, 1 / 14, 7),
                             (0.8667, 0.3611, 1 / 14, 7), (0.8167, 0.5556, 1 / 24, 5)):
            _star(ctx, fx + fw * sx, fy + fh * sy, fh * r, points=n, inner=0.4444 if n == 7 else 0.382)
    elif k == "br":   # green field, yellow rhombus, blue globe with white band (stars as dots, motto omitted)
        _fill(ctx, "#009c3b", fx, fy, fw, fh)
        m = fw * 1.7 / 20
        ctx.set_source_rgb(*_rgb("#ffdf00"))
        ctx.move_to(fx + m, fy + fh / 2); ctx.line_to(fx + fw / 2, fy + m)
        ctx.line_to(fx + fw - m, fy + fh / 2); ctx.line_to(fx + fw / 2, fy + fh - m); ctx.close_path(); ctx.fill()
        cx, cy, r = fx + fw / 2, fy + fh / 2, fw * 3.5 / 20
        ctx.save(); ctx.arc(cx, cy, r, 0, 2 * math.pi); ctx.clip()
        _fill(ctx, "#002776", cx - r, cy - r, 2 * r, 2 * r)
        ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(r * 0.5 / 3.5)
        # Lei 5.700: arcs centred 2 modules left of where the globe's vertical axis meets the base, radii 8 / 8.5 m
        ctx.new_path(); ctx.arc(cx - r * 2 / 3.5, cy + r * 2, r * 8.25 / 3.5, -math.pi, 0); ctx.stroke()
        for ax, ay, rr in ((0.1, 0.45, 0.05), (-0.3, 0.55, 0.04), (0.45, 0.3, 0.04), (-0.05, 0.75, 0.035),
                           (0.3, 0.65, 0.035), (-0.5, 0.25, 0.03), (0.6, 0.2, 0.03), (0.0, -0.45, 0.045)):
            ctx.new_path(); ctx.arc(cx + ax * r, cy + ay * r, rr * r, 0, 2 * math.pi); ctx.fill()
        ctx.restore()
    elif k == "vn":   # red field, yellow five-pointed star (radius 1/5 of the length)
        _fill(ctx, "#da251d", fx, fy, fw, fh)
        ctx.set_source_rgb(*_rgb("#ffff00"))
        _star(ctx, fx + fw / 2, fy + fh / 2 + fh * 0.02, fw / 5)
    elif k == "ph":   # blue over red, white equilateral triangle at the hoist, golden sun and three stars
        _fill(ctx, "#0038a8", fx, fy, fw, fh / 2)
        _fill(ctx, "#ce1126", fx, fy + fh / 2, fw, fh / 2)
        tx = fh * math.sqrt(3) / 2
        ctx.set_source_rgb(1, 1, 1)
        ctx.move_to(fx, fy); ctx.line_to(fx + tx, fy + fh / 2); ctx.line_to(fx, fy + fh); ctx.close_path(); ctx.fill()
        gold = _rgb("#fcd116")
        ctx.set_source_rgb(*gold)
        sx, sy = fx + tx / 3, fy + fh / 2
        ctx.new_path(); ctx.arc(sx, sy, fh * 0.1, 0, 2 * math.pi); ctx.fill()
        for i in range(8):
            a = i * math.pi / 4
            for d in (-0.1, 0, 0.1):
                aa = a + d
                ctx.new_path()
                ctx.move_to(sx + fh * 0.11 * math.cos(aa - 0.06), sy + fh * 0.11 * math.sin(aa - 0.06))
                ctx.line_to(sx + fh * (0.24 if d == 0 else 0.2) * math.cos(aa), sy + fh * (0.24 if d == 0 else 0.2) * math.sin(aa))
                ctx.line_to(sx + fh * 0.11 * math.cos(aa + 0.06), sy + fh * 0.11 * math.sin(aa + 0.06))
                ctx.close_path(); ctx.fill()
        for px, py in ((fx + fh * 0.09, fy + fh * 0.1), (fx + fh * 0.09, fy + fh * 0.9), (fx + tx - fh * 0.13, fy + fh / 2)):
            _star(ctx, px, py, fh * 0.05)
    elif k == "in":   # saffron, white, green; navy Ashoka Chakra with 24 spokes
        for i, c in enumerate(("#ff9933", "#ffffff", "#138808")):
            _fill(ctx, c, fx, fy + fh * i / 3, fw, fh / 3 + 0.5)
        cx, cy, r = fx + fw / 2, fy + fh / 2, fh * 0.125
        ctx.set_source_rgb(*_rgb("#000080")); ctx.set_line_width(max(1, r * 0.12))
        ctx.new_path(); ctx.arc(cx, cy, r, 0, 2 * math.pi); ctx.stroke()
        ctx.set_line_width(max(0.6, r * 0.05))
        for i in range(24):
            a = i * math.pi / 12
            ctx.move_to(cx, cy); ctx.line_to(cx + r * math.cos(a), cy + r * math.sin(a))
        ctx.stroke()
        ctx.new_path(); ctx.arc(cx, cy, r * 0.18, 0, 2 * math.pi); ctx.fill()
    elif k == "gr":   # nine blue/white stripes, blue canton (5 stripes) with a white cross
        for i in range(9):
            _fill(ctx, "#0d5eaf" if i % 2 == 0 else "#ffffff", fx, fy + fh * i / 9, fw, fh / 9 + 0.5)
        c = fh * 5 / 9
        _fill(ctx, "#0d5eaf", fx, fy, c, c)
        _fill(ctx, "#ffffff", fx + c * 2 / 5, fy, c / 5, c)
        _fill(ctx, "#ffffff", fx, fy + c * 2 / 5, c, c / 5)
    elif k == "tr":   # red field, white crescent and star (Turkish Flag Law proportions, G = height)
        g = fh
        _fill(ctx, "#e30a17", fx, fy, fw, fh)
        cy = fy + g / 2
        ctx.set_source_rgb(1, 1, 1)
        ctx.new_path(); ctx.arc(fx + g / 2, cy, g / 4, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgb(*_rgb("#e30a17"))
        ctx.new_path(); ctx.arc(fx + g / 2 + g / 16, cy, g * 0.2, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgb(1, 1, 1)
        # E = 1/3 G from the inner crescent circle to the star's circle (diameter 1/4 G)
        ctx.save(); ctx.translate(fx + g / 2 + g / 16 - g * 0.2 + g / 3 + g / 8, cy); ctx.rotate(-math.pi / 2)
        _star(ctx, 0, 0, g / 8)
        ctx.restore()
    elif k == "cz":   # white over red, blue isosceles triangle reaching half the length
        _fill(ctx, "#ffffff", fx, fy, fw, fh / 2)
        _fill(ctx, "#d7141a", fx, fy + fh / 2, fw, fh / 2)
        ctx.set_source_rgb(*_rgb("#11457e"))
        ctx.move_to(fx, fy); ctx.line_to(fx + fw / 2, fy + fh / 2); ctx.line_to(fx, fy + fh); ctx.close_path(); ctx.fill()
    elif k == "ar":   # light blue, white, light blue; Sun of May (disc + 32 alternating rays)
        for i, c in enumerate(("#74acdf", "#ffffff", "#74acdf")):
            _fill(ctx, c, fx, fy + fh * i / 3, fw, fh / 3 + 0.5)
        cx, cy, r = fx + fw / 2, fy + fh / 2, fh * 0.065
        ctx.set_source_rgb(*_rgb("#f6b40e"))
        for i in range(32):
            a = i * math.pi / 16
            L = r * (2.2 if i % 2 == 0 else 1.85)
            ctx.new_path()
            ctx.move_to(cx + r * math.cos(a - 0.1), cy + r * math.sin(a - 0.1))
            ctx.line_to(cx + L * math.cos(a), cy + L * math.sin(a))
            ctx.line_to(cx + r * math.cos(a + 0.1), cy + r * math.sin(a + 0.1))
            ctx.close_path(); ctx.fill()
        ctx.new_path(); ctx.arc(cx, cy, r, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgb(*_rgb("#85340a")); ctx.set_line_width(max(0.5, r * 0.06))
        ctx.new_path(); ctx.arc(cx, cy, r, 0, 2 * math.pi); ctx.stroke()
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
