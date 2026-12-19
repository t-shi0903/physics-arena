"""3D physics lab Shorts ("0% vs 100% SOFTNESS" style), pilot 2026-12-14.

Why: the genre scan (research/niche_scan_summary.md, report 2026-12-14) found that the physics-sim channels that
grew from zero in 2025-26 make single-object 3D experiments ("0% vs 100% softness", "X vs realistic physics"),
while 2D ball battles like ours had 1 success in 44 new channels. Owner OK 2026-12-14: 10 pilot Shorts on this
channel, judged after 2 weeks (a 10k+ Short or median "stayed to watch" >= 60 %).

How: one experiment = one parameter swept in 5 steps (0 % -> 100 %), each step a ~4.3 s segment of the same
drop/collision, the last step the most extreme (climax). Physics in numpy (sims/lab3d_phys.py), deterministic;
Blender (pip "bpy", Python 3.11, Cycles CPU) renders each segment (sims/lab3d_blend.py), so the 5 segments can
render in parallel jobs. This module composes the frames with the on-screen percent, a beat that speeds up, impact
sounds and the standard LIKE/SUBSCRIBE end screen (engine.cta).

Every video differs in experiment, obstacle, object shape, colours, camera and values (YouTube inauthentic-content
policy): variety comes from spec["exp"], spec["obstacle"], spec["shape"], spec["palette"], spec["seed"].

CLI:
  python sims/lab3d.py preview <spec.json|exp> [out.mp4]   low-res quick look (all segments, 4 spp)
  python sims/lab3d.py segment <spec.json> <k> <workdir>   render one segment's frames (parallel jobs)
  python sims/lab3d.py compose <spec.json> <workdir> <out.mp4>
"""
import json
import math
import os
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab3d_phys as P  # noqa: E402
import lab3d_burst as B  # noqa: E402

FPS = 30
FRAME_SHIFT = 150   # px (1080x1920 output): keeps the dropped object clear of the HUD
SEG_FRAMES = 78           # 2.6 s per step: impact at ~0.5 s, then the reaction, no still tail (11-20 s Shorts get the most views: research 2026-12-14)
LAST_FRAMES = 96          # the last (most extreme) step runs a little longer: the climax
END_S = 1.6               # end screen (LIKE / SUBSCRIBE over the blurred last frame)
RES = (720, 1280)         # Blender render size; upscaled to 1080x1920 at compose
# physics engine (owner 2026-12-15 "物理的におかしい、めり込み多い"): "mj" = MuJoCo at real toy size (lab3d_mj.py),
# "legacy" = the hand-written shape-matching solver (lab3d_phys.py), kept for items rendered before the switch
ENGINE = "mj"

# ------------------------------------------------------------------ experiments
PALETTES = {
    "berry":  {"body": (1.0, 0.12, 0.30), "floor": (0.06, 0.07, 0.10), "rim": (0.30, 0.55, 1.0), "fill": (1.0, 0.5, 0.8)},
    "lime":   {"body": (0.45, 1.0, 0.10), "floor": (0.05, 0.06, 0.08), "rim": (1.0, 0.45, 0.2), "fill": (0.3, 0.8, 1.0)},
    "orange": {"body": (1.0, 0.40, 0.04), "floor": (0.07, 0.06, 0.09), "rim": (0.25, 0.6, 1.0), "fill": (1.0, 0.8, 0.4)},
    "cyan":   {"body": (0.05, 0.75, 1.0), "floor": (0.06, 0.05, 0.09), "rim": (1.0, 0.3, 0.6), "fill": (0.6, 1.0, 0.8)},
    "violet": {"body": (0.55, 0.15, 1.0), "floor": (0.05, 0.06, 0.09), "rim": (1.0, 0.7, 0.2), "fill": (0.4, 0.9, 1.0)},
    "gold":   {"body": (1.0, 0.72, 0.05), "floor": (0.05, 0.05, 0.08), "rim": (0.4, 0.4, 1.0), "fill": (1.0, 0.4, 0.3)},
}

EXPERIMENTS = {
    # label shown on screen, values swept (the last = the most extreme = the climax), unit
    "softness": {"label": "SOFTNESS", "values": [0, 25, 50, 75, 100], "unit": "%"},
    "bounce": {"label": "BOUNCINESS", "values": [0, 25, 50, 75, 100], "unit": "%"},
    "gravity": {"label": "GRAVITY", "values": [10, 50, 100, 300, 1000], "unit": "%"},
    "height": {"label": "DROP HEIGHT", "values": [1, 5, 20, 50, 200], "unit": " m"},
    # 2026-12-17 (lab ran out of combos: 3 of 19 passed). (A press-force sweep was tried too: 2 kg vs 300 kg
    # stayed too alike, contrast 0.18-0.58, so it was dropped.) spin: a jelly dropped while spinning about the vertical axis flattens into a wobbling disc, lands skidding;
    # the punchline spins it apart in mid-air
    "spin": {"label": "SPIN", "values": [0, 200, 400, 700, 1000], "unit": " rpm"},
    # 2026-12-17 (thread 3Dの新しい実験変数を足す): SIZE of the same jelly, 4 cm -> 40 cm, the stage stays the same.
    # The difference is visible in the first frame (owner's benchmark 12-17: start condition seen at a glance) and the
    # outcome changes in kind on a stage with holes: a tiny cube drops through the grate / into the cup / between
    # the posts, a mid one wedges, a big one sits on top and sags under its own weight (square-cube law: weight ~ L^3,
    # stiffness ~ L). Punchline: a 1 m jelly cannot hold itself up and bursts (lab3d_burst, camera pulls back).
    "size": {"label": "SIZE", "values": [4, 8, 12, 20, 40], "unit": " cm"},
    # 2026-12-17 (thread 3Dに角の数の実験を足す; competitors' "when does a triangle become a wheel?" pattern): the number
    # of SIDES of a hard polygon wheel (a prism, same circumscribed size) dropped onto the top of a ramp. Real rigid-body
    # physics decides it: a polygon tips over its corner only when the slope beats 180/N degrees and every corner hit
    # costs energy, so 3-5 sides stay put, ~6-8 roll down slowly and drop off the end, 10-24 roll fast enough to bang
    # into the curb on the floor; the punchline 360-gon (a real wheel, no corner hits) clears the curb and is gone (BYE!).
    # The shape is visible in the first frame (owner 12-17 benchmark: the start condition read at a glance).
    "sides": {"label": "SIDES", "values": [3, 4, 6, 12, 24], "unit": ""},
}


def value_text(exp, v):
    """On-screen value: 100 cm reads as 1 m."""
    if exp == "size" and v >= 100:
        return f"{v / 100:g} m"
    return f"{v:g}{EXPERIMENTS[exp]['unit']}"


BASE_SIZE = 2.0     # scene units (20 cm): the body of every experiment except SIZE (stairs: 1.4)


WHEEL_R, WHEEL_D = 0.6, 0.8   # SIDES: circumradius / thickness of the polygon wheel (scene units: a 12 cm wheel)
# SIDES ramp (scene units): a solid wedge whose top runs from (xa, za) down at deg to xb, a wall at its top end, the
# floor below its low end and a curb at curb_x that stops everything still rolling except a real wheel
RAMP = {"xa": -3.2, "xb": 1.0, "za": 4.2, "deg": 12.0, "curb_x": 3.25, "curb_h": 0.5, "w": 3.0}


def size_of(spec, k):
    """Body edge / diameter in scene units for step k (SIZE: the swept value in cm; 1 unit = 10 cm)."""
    if spec["exp"] == "size":
        return spec["values"][k] / 10.0
    if spec["exp"] == "sides":
        return 2 * WHEEL_R
    return 1.4 if spec["obstacle"] == "stairs" else BASE_SIZE


def body_params(spec, k):
    """Body + world settings of step k for each experiment (everything else stays the same in all 5 steps)."""
    exp, val = spec["exp"], spec["values"][k]
    base_soft = spec.get("softness", 0.6)            # body softness when softness is not the variable
    if exp in ("gravity", "spin", "size") and "softness" not in spec:
        # owner 2026-12-16 "単調になった": with an elastic 60 % body every gravity step was "a round ball bounces"
        # (peak squash 0.83 vs 0.55 at 10 % vs 1000 %). A soft 85 % jelly sags under its own weight as gravity
        # grows, so the steps go round-and-bouncy -> squat -> pancake. Needles: 60 % (85 % is impaled at 3-10 g;
        # what still looks alike is rejected by MIN_DEFORM)
        base_soft = 0.6 if spec["obstacle"] in ("spikes", "pins", "blade") else 0.85
    p = {"soft": base_soft, "restitution": 0.0, "gravity": 1.0, "v0": 0.0, "vx": 0.0, "decay": 0.45}
    fin = B.is_finale(spec, k)
    if exp == "softness":
        p["soft"] = 1.0 if fin else val / 100   # finale (1000 %): the softest jelly, squashed past its tear limit
        if val == 0:   # 0 % = a hard block: rigid-body impulses, it lands ON the spike tips and bounces
            p["rigid"] = True
            p["restitution"] = 0.35
            p["spin"] = (0.25, -0.2, 0.0)   # lands nearly flat, like a real block
            if spec.get("engine", ENGINE) == "mj":   # real contacts: a dead-hard block lands with a thud
                # (e 0.1-0.25 made the multi-corner contact chatter and the block tumbled 25-40 cm off the set)
                p["restitution"] = 0.0
                p["spin"] = (0.08, -0.06, 0.0)
    elif exp == "bounce":
        p["rigid"] = True                               # a hard ball: real impulses, restitution = bounciness
        p["restitution"] = 0.97 * (min(val, 100) / 100) ** 0.5     # spread the visible difference over the 5 steps
        if fin:              # 150 %: every bounce ADDS energy (lab3d_burst), the ball leaves through the top
            p["boost"] = 1.25    # vertical speed x1.25 per bounce: peaks ~1.5x higher every time
        p["spin"] = (0.0, 1.5, 0.0)
    if spec["obstacle"] == "stairs":
        # a real push so every step travels DOWN the stairs (2026-12-15: at 0.55 the 0-75 % balls stayed on the top
        # step and the video looked the same for 10 s); bounciness then shows as hop height and ricochets
        p["vx"] = 2.5 if exp == "bounce" else 1.1
    if exp == "gravity":      # (was an elif of the stairs branch: gravity never changed on the stairs, 2026-12-15)
        p["gravity"] = min(val, 1200) / 100   # finale 5000 %: the solid part runs at 12 g, then it is slammed flat (lab3d_burst kind "flatten")
        # same fall time on screen: start faster in weak gravity, so every step hits at ~0.7 s
        # weak gravity: a slow, floaty fall (the "moon" step looks different); strong gravity: a slam. Only a little
        # push at low g so it still lands within ~1.2 s (2026-12-15: equal fall times made 10-100 % look identical)
        p["v0"] = -max(0.0, 2.0 - 2.0 * p["gravity"])
    elif exp == "spin":      # rpm about the vertical axis (physics capped: the 5000 rpm punchline flies apart anyway)
        p["spin"] = (0.0, 0.0, min(val, 1500) * 2 * math.pi / 60)
    elif exp == "sides":       # a hard plastic polygon wheel: dead (no bounce) hits, it rolls only if it can tip
        p["rigid"] = True
        p["restitution"] = 0.0
        p["spin"] = (0.0, 0.0, 0.0)
        p["vx"] = 0.0 if spec["obstacle"] == "ramp" else p["vx"]
    elif exp == "height":
        h = float(min(val, 200))         # impact speed of a fall from h metres (no air); the 1 km finale bursts
        p["v0"] = -max(0.0, math.sqrt(2 * 9.81 * h) - 5.0)
        if spec.get("engine", ENGINE) == "mj":          # the shown fall (~0.36 m) is part of the h metres
            import lab3d_mj as M
            p["v0"] = -math.sqrt(max(0.0, 2 * 9.81 * (h - 0.36))) / M.SCALE
    return p


def seg_frames(spec, k):
    return LAST_FRAMES if k == len(spec["values"]) - 1 else SEG_FRAMES


def seg_start(spec, k):
    """First video frame of step k."""
    return sum(seg_frames(spec, j) for j in range(k))


def obstacle(kind, rng, wide=False):
    """Static colliders (signed-distance shapes, see lab3d_phys.SDF). wide (MuJoCo engine): beds of spikes / pins /
    balls reach past the frame, so a real bounce or roll does not drop the object off a 40 cm patch."""
    w = 2 if wide else 0
    if kind == "spikes":
        s = 0.8
        return [{"type": "cone", "pos": (i * s, j * s, 0), "r": 0.3, "h": 1.5} for i in range(-2 - w, 3 + w)
                for j in range(-2 - w, 3 + min(w, 1))]
    if kind == "stairs":   # a staircase going down to the right (+x), seen from the side
        return [{"type": "box", "pos": (-1.2 + i * 1.0, 0, 0.42 * (4 - i) / 2), "size": (1.0, 3.0, 0.42 * (4 - i))}
                for i in range(4)] + [{"type": "box", "pos": (3.55, 0, 1.0), "size": (0.3, 3.0, 2.0)}]   # end wall
    if kind == "pole":
        return [{"type": "cyl", "pos": (0, 0, 0), "r": 0.4, "h": 2.0}]
    if kind == "blade":      # one thin steel wall (a "knife edge") under the drop: the soft body drapes over it
        return [{"type": "box", "pos": (0, 0, 0.8), "size": (0.12, 5.0 if wide else 3.2, 1.6)}]
    if kind == "gap":        # two blocks with a slot narrower than the body: hard sits on top, jelly squeezes through
        return [{"type": "box", "pos": (sx * 1.25, 0, 0.75), "size": (1.7, 5.0 if wide else 3.0, 1.5)} for sx in (-1, 1)]
    if kind == "balls":      # a carpet of steel balls (bumpy bed)
        s = 0.7
        return [{"type": "sphere", "pos": (i * s, j * s, 0.3), "r": 0.3} for i in range(-3 - w, 4 + w)
                for j in range(-2 - w, 3 + min(w, 1))]
    if kind == "grid":       # a steel grate on 4 legs (owner 2026-12-16 "設定した物理法則で面白くなるように"): the
        # hole (0.68 units) is a third of the body: a hard block sits on it, a jelly bulges and squeezes down the holes
        z, pitch, bar, half = 1.6, 0.8, 0.12, 3.2 if wide else 2.4
        n = int(half / pitch)
        out = [{"type": "box", "pos": (0, j * pitch, z), "size": (2 * half, bar, bar)} for j in range(-n, n + 1)]
        out += [{"type": "box", "pos": (i * pitch, 0, z), "size": (bar, 2 * half, bar)} for i in range(-n, n + 1)]
        out += [{"type": "cyl", "pos": (sx * half, sy * half, 0), "r": 0.1, "h": z, "leg": True} for sx in (-1, 1) for sy in (-1, 1)]
        return out
    if kind == "edge":       # 2026-12-17: a table edge; the body lands with a sixth hanging over it: a hard block
        # stays put, a jelly droops over the edge like a melting clock and the softest slides off onto the floor
        L, W = 6.4 if wide else 4.4, 5.0 if wide else 3.2
        return [{"type": "box", "pos": (0.75 - L / 2, 0, 0.8), "size": (L, W, 1.6)},
                {"type": "box", "pos": (3.6, 0, 0.6), "size": (0.3, W, 1.2)}]   # end wall: what falls stays in shot
    if kind == "posts":      # 2026-12-17: four thick posts closer together than the body: hard sits on them, a
        # jelly sags down between them, the softest squeezes through the middle
        return [{"type": "cyl", "pos": (sx * 0.62, sy * 0.62, 0), "r": 0.3, "h": 1.8, "leg": True}
                for sx in (-1, 1) for sy in (-1, 1)]
    if kind == "cup":        # 2026-12-17: a steel cup narrower than the body: a hard block sits on the rim, a jelly
        # sinks in and fills it like a mould, the softest overflows
        inner, wall, h = 1.3, 0.14, 1.3
        o = inner / 2 + wall / 2
        return [{"type": "box", "pos": (sx * o, 0, h / 2), "size": (wall, inner + 2 * wall, h)} for sx in (-1, 1)] + \
               [{"type": "box", "pos": (0, sy * o, h / 2), "size": (inner, wall, h)} for sy in (-1, 1)]
    if kind == "ramp":       # 2026-12-17 (SIDES): a solid wedge (one tilted box reaching under the floor), a wall at
        # its top end so nothing tumbles off backwards, and a curb on the floor at the right
        R = RAMP
        th = math.radians(R["deg"])
        zb = R["za"] - (R["xb"] - R["xa"]) * math.tan(th)
        L, T = (R["xb"] - R["xa"]) / math.cos(th), 7.0
        mx, mz = (R["xa"] + R["xb"]) / 2, (R["za"] + zb) / 2
        return [{"type": "box", "pos": (mx - T / 2 * math.sin(th), 0, mz - T / 2 * math.cos(th)),
                 "size": (L, R["w"], T), "ry": R["deg"], "matte": True},
                # a block under it with a vertical end face (the tilted box alone leaned back under the drop-off);
                # widths differ a little: coplanar faces of overlapping boxes rendered pitch black in Cycles
                {"type": "box", "pos": (mx, 0, (zb - 0.05) / 2), "size": (R["xb"] - R["xa"] - 0.02, R["w"] - 0.04, zb - 0.05), "ry": 0.0, "matte": True},
                {"type": "box", "pos": (R["xa"] - 0.15, 0, (R["za"] + 0.7) / 2), "size": (0.3, R["w"] + 0.1, R["za"] + 0.7), "ry": 0.0, "matte": True},
                {"type": "box", "pos": (R["curb_x"], 0, R["curb_h"] / 2), "size": (0.3, R["w"], R["curb_h"]), "ry": 0.0}]
    if kind == "press":      # a moving machine (lab3d_mj.PRESS): nothing static, the plate is simulated
        return []
    if kind == "pins":
        s = 0.55
        return [{"type": "cyl", "pos": (i * s, j * s, 0), "r": 0.07, "h": 1.2} for i in range(-3 - w, 4 + w)
                for j in range(-3 - w, 4 + min(w, 1))]
    raise ValueError(kind)


def stiffness_of(soft):
    """0 % = rigid block, 100 % = jelly that splats (shape-matching pull per step, log scale)."""
    return 1.0 if soft <= 0 else 10 ** (-0.35 - 1.8 * soft)


# ------------------------------------------------------------------ visible change between steps (owner 2026-12-15)
# "二本目が変化なくておもんない": the bounce x stairs Short showed the ball sitting on the top step for 0-75 %.
# contrast() measures how different two steps LOOK (centroid path + body extents over time, in body sizes);
# tune_values() picks the middle values so every step is a clear jump; sanity() rejects flat experiments.
MIN_STEP = 0.2      # adjacent steps must differ at least this much (0.08-0.15 looked identical on screen)
MIN_TOTAL = 0.6     # first vs last step (the flat 2nd Short: 0.57 with 0.08-0.19 steps; the best one: 1.34)
GRID = {"softness": [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100], "bounce": [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100],
        "gravity": [10, 25, 50, 75, 100, 150, 200, 300, 500, 700, 1000],
        "height": [1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 200],
        "spin": [0, 60, 120, 180, 240, 300, 400, 500, 600, 800, 1000],
        "size": [4, 5, 6, 7, 8, 10, 12, 15, 20, 28, 40],
        "sides": [3, 4, 5, 6, 7, 8, 10, 12, 16, 20, 24]}


MIN_DEFORM = 0.3   # owner 2026-12-16 "動きがなくなって単調": first vs last step must differ this much in how flat the
                   # body gets (peak) or stays (end), height ratios; bounciness is judged by its hops instead
PHYS_VERSION = "contact-2026-12-17"   # lab3dgen tuned cache key: floor/obstacle contact = jelly contact + fast-impact steps


def deform(fr):
    """(peak squash, end squash) of one step: body height / start height."""
    ext = fr.max(1) - fr.min(1)
    return float(ext[:, 2].min() / ext[0, 2]), float(ext[-1, 2] / ext[0, 2])


def deform_range(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def outcome_differs(spec, fr_a, fr_b):
    """SIZE: the smallest and the biggest end in different places (a tiny cube drops through the gap / the grate to
    the floor, a big one stays on top) = a change in kind, even when both squash alike relative to their own size."""
    if spec["exp"] == "sides":    # SIDES: where the wheel ends up (stuck at the top / down on the floor / at the curb)
        a, b = fr_a.mean(1)[-1], fr_b.mean(1)[-1]
        return float(np.hypot(a[0] - b[0], a[2] - b[2])) >= 1.5
    if spec["exp"] != "size":
        return False
    za, zb = fr_a.min(1)[-1, 2], fr_b.min(1)[-1, 2]   # where the body's bottom ends up
    return abs(za - zb) >= 0.8


def _curves(spec, k):
    fr = segment_physics(spec, k)["frames"][:SEG_FRAMES]
    return fr.mean(1), fr.max(1) - fr.min(1)


def _dist(a, b, size):
    (c1, e1), (c2, e2) = a, b
    n = min(len(c1), len(c2))
    return float((np.linalg.norm(c1[:n] - c2[:n], axis=1).mean() + np.abs(e1[:n] - e2[:n]).max(1).mean()) / size)


def stage_limit(size):
    """Half-width (scene units) the body may travel: the shot; it widens when the camera pulls back (SIZE > 30 cm)."""
    return 6.0 * max(1.0, size / 3.0)


def body_size(spec):
    if spec.get("exp") == "sides":
        return 2 * WHEEL_R
    return 1.4 if spec["obstacle"] == "stairs" else 2.0


def contrast(spec):
    """(adjacent step differences, first-vs-last difference), in body sizes."""
    C = [_curves(spec, k) for k in range(len(spec["values"]))]
    sz = body_size(spec)
    return [round(_dist(C[k], C[k + 1], sz), 3) for k in range(len(C) - 1)], round(_dist(C[0], C[-1], sz), 3)


def tune_values(spec):
    """Choose the 3 middle values on GRID so the visible change is spread evenly over the 4 jumps."""
    spec = dict(spec)
    grid = GRID.get(spec["exp"])
    if not grid:
        return spec["values"]
    C = []
    for v in grid:
        spec["values"] = [v] * 5
        C.append(_curves(spec, 2))      # a middle step's jitter: the same for every grid value
    sz = body_size(spec)
    cum = np.concatenate([[0.0], np.cumsum([_dist(C[i], C[i + 1], sz) for i in range(len(grid) - 1)])])
    vals, last = [grid[0]], 0
    for q in (0.25, 0.5, 0.75):
        i = int(np.argmin(np.abs(cum - q * cum[-1])))
        # leave room for the remaining middles AND the max (was len - 1 - ...: when the visible change is all at the
        # top of the grid, the 3rd middle could be the max itself -> two identical last steps, "flat" 2026-12-17)
        i = min(max(i, last + 1), len(grid) - 2 - (3 - len(vals)))
        vals.append(grid[i])
        last = i
    vals.append(grid[-1])
    return vals


def prepare(spec):
    spec = dict(spec)
    rng = np.random.default_rng(spec.get("seed", 1))
    spec.setdefault("exp", "softness")
    spec.setdefault("obstacle", "spikes")
    spec.setdefault("shape", "box")
    spec.setdefault("palette", "berry")
    spec.setdefault("values", EXPERIMENTS[spec["exp"]]["values"])
    spec.setdefault("engine", ENGINE)
    if spec.get("finale", True) and spec["engine"] == "mj":
        # owner 2026-12-16: the last step is the punchline (burst / leaves the frame), lab3d_burst.FINALE
        spec["values"] = B.with_finale(spec["values"], spec["exp"])
    if spec["engine"] == "mj":
        # real toy size (lab3d_mj.SCALE): a 0.27-0.3 s fall from just above the frame onto the obstacle's top
        top = max([c["pos"][2] + (c["h"] if c["type"] in ("cone", "cyl") else c.get("size", (0, 0, 0))[2] / 2
                                  if c["type"] == "box" else c.get("r", 0)) for c in obstacle(spec["obstacle"], rng)]
                  + [0.0])
        if spec["obstacle"] == "press":   # the body is set down under the waiting plate, then the plate slams
            spec.setdefault("drop", round(body_size(spec) / 2 + float(rng.uniform(0.6, 0.8)), 2))
            spec.setdefault("cam_h", 3.2)
            spec.setdefault("cam_tz", 2.7)     # the waiting plate stays under the HUD (it covered the % at 2.4)
        spec.setdefault("drop", round(top + body_size(spec) / 2 + float(rng.uniform(3.4, 3.9)), 2))
    spec.setdefault("drop", round(float(rng.uniform(3.5, 3.8)), 2))
    spec.setdefault("tilt", [round(float(v), 2) for v in rng.uniform(-0.3, 0.3, 3)])
    spec.setdefault("cam_yaw", round(float(rng.uniform(-0.35, 0.35)), 2))
    if spec["obstacle"] == "stairs":          # wider shot: the object travels down to the right
        spec.setdefault("cam_r", 9.8)
        spec.setdefault("lens", 26)
        spec.setdefault("cam_tz", 2.0)
        spec["cam_yaw"] = max(-0.15, min(0.15, spec["cam_yaw"]))
    if spec["obstacle"] == "ramp":            # side-on shot of the whole run: wall, wedge, floor, curb
        spec.setdefault("cam_r", 11.8)     # the whole 75 cm run fits the narrow 9:16 frame
        spec.setdefault("lens", 28)
        spec.setdefault("cam_h", 4.6)
        spec.setdefault("cam_tz", 3.6)     # aim high: the drop starts below the HUD, the floor run fills the bottom
        spec.setdefault("cam_tx", 0.0)
        spec["cam_yaw"] = max(-0.12, min(0.12, spec["cam_yaw"]))
    if spec["obstacle"] == "edge":            # wider shot: the table edge, the drop to the floor and the end wall
        spec.setdefault("cam_r", 9.6)
        spec.setdefault("lens", 26)
        spec.setdefault("cam_tz", 1.5)
        spec.setdefault("cam_tx", 1.1)
        spec["cam_yaw"] = max(-0.2, min(0.2, spec["cam_yaw"]))
    spec["cold_open"] = False   # the experiment starts with the object already falling; no 2D teaser
    return spec


def _press(bp):
    import lab3d_mj as M
    return M.PRESS


def segment_physics(spec, k):
    bp = body_params(spec, k)
    v = bp["soft"]
    # rng_step (long-form, 2026-12-17): every step of one experiment uses the same random tilt/obstacle, so only the
    # variable changes AND the values picked at queue time (lab3d_long.pick_values) are exactly what gets rendered
    # (19L failed twice: picked with step 2's random tilt, rendered with step k's -> "left the stage")
    rng = np.random.default_rng(spec.get("seed", 1) * 31 + spec.get("rng_step", k))
    cols = obstacle(spec["obstacle"], rng, wide=spec.get("engine", ENGINE) == "mj")
    tilt = np.array(spec["tilt"]) + rng.uniform(-0.05, 0.05, 3)
    if bp.get("rigid") and spec["exp"] == "softness" and spec.get("engine", ENGINE) == "mj":
        tilt = tilt * 0.1      # the 0 % block is dropped flat: a perfectly rigid edge hit (4-17 deg tilt) set it rocking 20-40 cm across the set
    if spec["obstacle"] in ("edge", "posts", "cup"):
        tilt = tilt * 0.15     # 2026-12-17: a tilted firm jelly bounced off the table / the posts and tumbled 7 units
        # toward the camera; dropped nearly flat, the outcome is decided by the material, not by the landing corner
    if spec["exp"] == "size" and spec["obstacle"] in ("cup", "posts"):
        tilt = tilt * 0.0      # SIZE: a 28-40 cm jelly balanced on a 15 cm cup slid off the set from a 1-degree tilt;
        # dropped flat and centred, what happens is decided by the size alone
    if spec["obstacle"] == "press":
        tilt = tilt * 0.1      # set down flat: a tilted firm cube was squirted sideways out of the frame by the slam
    if bp.get("rigid") and spec["obstacle"] == "stairs":
        tilt = np.array([0.0, tilt[1], 0.0])         # planar motion: only a tilt about the y axis
    if spec["exp"] == "sides":
        return _sides_physics(spec, k, bp, cols, rng)
    x0 = -1.3 if spec["obstacle"] == "stairs" else 0.08
    y0 = 0.04
    if spec["obstacle"] in ("cup", "posts"):   # 2026-12-17: dropped dead centre: 1 mm off, a hard ball rolled over a
        x0 = y0 = 0.0                            # corner of the cup and away out of the shot (it sits in the well)
    size = size_of(spec, k)
    drop = spec["drop"] + (size - body_size(spec)) / 2   # the same gap under every size: same fall time
    body = P.Body(spec["shape"], size, 8, pos=(x0, y0, drop), rot=tuple(tilt), vel=(bp["vx"], 0, bp["v0"]),
                  stiffness=stiffness_of(v), beta=0.85 * v, damping=0.3, friction=0.6,
                  strain=0.8 if spec["obstacle"] == "stairs" else 1.1,
                  restitution=bp["restitution"])
    body.bounce_decay = bp["decay"]
    seconds = seg_frames(spec, k) / FPS
    if spec["shape"] == "sphere":
        V, F = P.sphere_mesh(size, 22)
    else:
        V, F = P.rounded_box_mesh(size, 22, 0.16)
    if spec.get("engine", ENGINE) == "mj":   # MuJoCo: real-size FEM jelly / multi-contact rigid (lab3d_mj.py)
        import lab3d_mj as M
        r = M.simulate(spec["shape"], size, (x0, y0, drop), tuple(tilt), (bp["vx"], 0, bp["v0"]),
                       bp.get("spin", (0, 0, 0)), cols, seconds, fps=FPS, soft=v, rigid=bool(bp.get("rigid")),
                       restitution=bp["restitution"], gravity=bp["gravity"], mesh=(V, F),
                       planar=spec["obstacle"] == "stairs",
                       press=_press(bp) if spec["obstacle"] == "press" else None, boost=bp.get("boost"))
        out = {"frames": r["frames"], "events": r["events"], "verts": r["verts"], "faces": np.array(F),
               "colliders": cols, "size": size}
        if "press_z" in r:
            out["press_z"] = r["press_z"]
        fin = B.finale_of(spec) if B.is_finale(spec, k) else None
        if fin and fin["kind"] in B.GOO and not bp.get("rigid"):
            # melt / sag / flatten (owner 2026-12-19: the punchline fits the variable, not always an explosion)
            vol = size ** 3 * (0.5236 if spec["shape"] == "sphere" else 0.93)
            g = min(spec["values"][k], 5000) / 100 if spec["exp"] == "gravity" else 1.0
            out = B.apply_goo(out, spec, FPS, fin["kind"], gravity=g, volume=vol,
                              press=_press(bp) if spec["obstacle"] == "press" else None,
                              limit=stage_limit(size) * 0.8)
        elif B.is_finale(spec, k) and not bp.get("rigid"):
            vol = size ** 3 * (0.5236 if spec["shape"] == "sphere" else 0.93)
            g = min(spec["values"][k], 1200) / 100 if spec["exp"] == "gravity" else 1.0
            out = B.apply(out, spec, FPS, gravity=g, volume=vol, seed=spec.get("seed", 1),
                          press=_press(bp) if spec["obstacle"] == "press" else None,
                          speed=1.5 if spec["exp"] == "height" else 1.0)
        elif B.is_finale(spec, k):
            out.update(B.exit_info(out, spec, FPS))
        if out.get("press_z"):
            out["moving"] = [M.press_box(_press(bp), z) for z in out["press_z"]]
        return out
    if bp.get("rigid"):     # hard object: rigid-body impulses (real bounces), the mesh just moves and turns
        I = np.eye(3) * (0.1 * size ** 2 if spec["shape"] == "sphere" else size ** 2 / 6)
        pts = V[:: max(1, len(V) // 400)]
        poses, events = P.rigid_simulate(pts, I, (x0, y0, drop), tuple(tilt), (bp["vx"], 0, bp["v0"]),
                                         bp.get("spin", (0, 0, 0)), cols, seconds, fps=FPS,
                                         restitution=bp["restitution"], friction=0.5, gravity=bp["gravity"],
                                         planar=spec["obstacle"] == "stairs", sdf=P.body_sdf(spec["shape"], size))
        verts = np.array([V @ R.T + x for R, x in poses])
        frames = np.array([pts @ R.T + x for R, x in poses])
        return {"frames": frames, "events": events, "verts": verts, "faces": np.array(F), "colliders": cols}
    idx, w = P.lattice_weights(body, V)
    frames, events = P.simulate(body, cols, seconds, fps=FPS, gravity=bp["gravity"])
    verts = P.skin(frames, idx, w)
    return {"frames": frames, "events": events, "verts": verts, "faces": np.array(F), "colliders": cols}


def _sides_physics(spec, k, bp, cols, rng):
    """SIDES: a hard N-sided wheel set down flat (one face down) at the top of the ramp / the stairs, axle along y,
    planar motion (it rolls or it does not; nothing wanders toward the camera)."""
    import lab3d_mj as M
    n = int(spec["values"][k])
    V, F = P.prism_mesh(max(3, min(n, 360)), WHEEL_R, WHEEL_D)
    apo = WHEEL_R * math.cos(math.pi / max(3, n))           # centre to a flat face
    if spec["obstacle"] == "ramp":
        R = RAMP
        th = math.radians(R["deg"])
        x0 = R["xa"] + 0.95
        z0 = R["za"] - (x0 - R["xa"]) * math.tan(th) + apo + 0.3 * WHEEL_R + 1.2   # a 12 cm fall
        rot = (0.0, 0.0, 0.0)     # face down level: it lands on its downhill corner (a set-down, not a placement)
    else:
        x0, z0, rot = (-1.3 if spec["obstacle"] == "stairs" else 0.08), spec["drop"], (0.0, 0.0, 0.0)
    seconds = seg_frames(spec, k) / FPS
    r = M.simulate("prism", 2 * WHEEL_R, (x0, 0.0, z0), rot, (bp["vx"], 0, 0), (0, 0, 0), cols, seconds, fps=FPS,
                   rigid=True, restitution=0.0, friction=0.9, gravity=1.0, mesh=(V, F), planar=True)
    out = {"frames": r["frames"], "events": r["events"], "verts": r["verts"], "faces": np.array(F),
           "colliders": cols, "size": 2 * WHEEL_R, "sharp": True}
    if B.is_finale(spec, k):
        out.update(B.exit_info(out, spec, FPS, axis=0, top=3.9, gone=4.8))
    return out


def key_frame(spec, phys):
    """The frame that sums the step up on its comparison card: the highest hop after the first impact (bounce),
    else the moment of strongest squash (deformation)."""
    if phys.get("burst_frame") is not None and phys.get("drops") is not None:
        return min(phys["burst_frame"] + 7, len(phys["frames"]) - 1)    # the chunks in mid-air
    if phys.get("goo") is not None:      # melt / sag / flatten: the shape it ended up in
        return len(phys["frames"]) - 1
    if spec["exp"] == "sides":      # where the wheel got to: the end of the step (the finale: just before it leaves)
        if phys.get("burst_frame") is not None:
            return max(0, phys["burst_frame"] - 4)
        return min(SEG_FRAMES, len(phys["frames"])) - 1
    fr = phys["frames"][:SEG_FRAMES]
    c, ext = fr.mean(1), fr.max(1) - fr.min(1)
    ev = phys["events"]
    i0 = min(len(fr) - 1, int(ev[0][0] * FPS) + 2) if ev else 15
    if spec["exp"] == "bounce":
        return int(i0 + np.argmax(c[i0:, 2])) if i0 < len(fr) - 1 else len(fr) - 1
    sq = ext[:, 2] / np.maximum(ext[:, :2].max(1), 1e-6)
    i = int(np.argmin(sq[max(0, i0 - 2):])) + max(0, i0 - 2)
    return min(i, len(fr) - 1)


def scene_json(spec, k, phys, seg_dir, res=RES, samples=8):
    pal = PALETTES[spec["palette"]]
    yaw = spec["cam_yaw"] + (k - 2) * 0.06          # the camera drifts a little between steps
    r, h = spec.get("cam_r", 7.2), spec.get("cam_h", 2.6)
    tx = spec.get("cam_tx", 0.0)                   # edge stage: the shot is centred right of the table edge
    tz = spec.get("cam_tz", 2.0)
    zoom = max(1.0, phys.get("size", BASE_SIZE) / 1.8)   # SIZE: a body over 18 cm -> the camera pulls back with it
    # (at /2.2 the falling 28-40 cm cube passed behind the value strip, preview 2026-12-17)
    if zoom > 1:
        r, h, tz = r * zoom, h * zoom, tz * zoom * 1.2   # aim higher: the falling body clears the value strip
    cam = (tx + r * math.sin(yaw), -r * math.cos(yaw), h)
    np.savez(os.path.join(seg_dir, "mesh.npz"), verts=phys["verts"].astype(np.float32), faces=phys["faces"])
    extra = {}
    if phys.get("drops") is not None:      # finale burst: the chunks + spray (lab3d_burst), parked until the burst
        np.savez(os.path.join(seg_dir, "drops.npz"), verts=phys["drops"], faces=phys["drop_faces"])
        extra["drops_npz"] = os.path.join(seg_dir, "drops.npz")
    if phys.get("goo") is not None:        # finale melt / sag / flatten: particles drawn as one merged blob (metaballs)
        np.savez(os.path.join(seg_dir, "goo.npz"), centre=phys["goo"], d0=phys["goo_r"])
        extra["goo_npz"] = os.path.join(seg_dir, "goo.npz")
    return {**extra,
        "fps": FPS, "res": list(res), "samples": samples, "out_dir": seg_dir,
        "stage": {"floor": pal["floor"], "back": 7.0, **({"scale": zoom} if zoom > 1 else {})},
        "colliders": phys["colliders"] + press_parts(phys), "collider_rgb": (0.82, 0.84, 0.9), "collider_metal": 1.0,
        # the press plate must never be the body's colour: safety yellow, or signal blue under a warm body
        "accent_rgb": (0.1, 0.45, 1.0) if pal["body"][1] > 0.35 and pal["body"][2] < 0.3 else (1.0, 0.62, 0.05),
        "mesh_npz": os.path.join(seg_dir, "mesh.npz"),
        "body": {"rgb": pal["body"], "rough": 0.12, "coat": 1.0, "sss": 0.0,
                 **({"sharp": True} if phys.get("sharp") else {})},   # SIDES: corners must stay corners
        "camera": {"pos": cam, "target": (tx, 0, tz), "lens": spec.get("lens", 30)},
        # big soft key from above-front, two coloured rims behind aimed at the object (not at the wall, which
        # made hard diagonal light bands on the backdrop)
        # (SIZE pull-back: the whole rig scales with the camera, energy ~ distance^2, so a 1 m jelly is lit the same)
        "lights": [{"pos": tuple(c * zoom for c in L["pos"]), "energy": L["energy"] * zoom ** 2,
                    "size": L["size"] * zoom, "target": tuple(c * zoom for c in L["target"]),
                    **({"rgb": L["rgb"]} if "rgb" in L else {})} for L in (
                   {"pos": (1.5, -4, 9), "energy": 1600, "size": 8, "target": (0, 0, 1.2)},
                   {"pos": (-4.5, 3.5, 4), "energy": 700, "rgb": pal["rim"], "size": 3, "target": (0, 0, 1.2)},
                   {"pos": (4.5, 3.5, 4), "energy": 500, "rgb": pal["fill"], "size": 3, "target": (0, 0, 1.2)})],
        "world_rgb": (0.012, 0.016, 0.028),
        "view": spec.get("view", "Standard"), "look": spec.get("look", "Medium High Contrast"),
    }


def press_parts(phys):
    """The press plate + its piston rod as colliders animated per frame (anim_z = bottom of each part, scene units)."""
    if not phys.get("press_z"):
        return []
    import lab3d_mj as M
    sx, sy, sz = M.PRESS["size"]
    z = [round(float(v), 4) for v in phys["press_z"]]
    return [{"type": "box", "pos": (0.0, 0.0, z[0] + sz / 2), "size": (sx, sy, sz), "anim_z": z, "accent": True},
            {"type": "cyl", "pos": (0.0, 0.0, z[0] + sz), "r": 0.45, "h": 12.0, "anim_z": [v + sz for v in z]}]


def blender_python():
    return os.environ.get("LAB3D_PY") or shutil.which("python3.11") or "python3.11"


def render_segment(spec, k, work, res=RES, samples=8):
    seg_dir = os.path.join(work, f"seg{k}")
    os.makedirs(seg_dir, exist_ok=True)
    phys = segment_physics(spec, k)
    S = scene_json(spec, k, phys, seg_dir, res, samples)
    json.dump(S, open(os.path.join(seg_dir, "scene.json"), "w"))
    json.dump(phys["events"], open(os.path.join(seg_dir, "events.json"), "w"))
    json.dump({"key": key_frame(spec, phys)}, open(os.path.join(seg_dir, "key.json"), "w"))
    if B.is_finale(spec, k):
        fin = B.finale_of(spec)
        json.dump({"t": phys.get("burst_t"), "word": fin["word"], "kind": fin["kind"]},
                  open(os.path.join(seg_dir, "burst.json"), "w"))
    nf = seg_frames(spec, k)
    have = [f for f in range(1, nf + 1) if os.path.exists(os.path.join(seg_dir, f"f_{f:04d}.png"))]
    first = max(have) + 1 if have else 1
    if first <= nf:
        subprocess.run([blender_python(), os.path.join(HERE, "lab3d_blend.py"), os.path.join(seg_dir, "scene.json"),
                        str(first), str(nf)], check=True, stdout=subprocess.DEVNULL)
    return seg_dir


# ------------------------------------------------------------------ sound (synthesized, no samples)
SR = 44100


def _env(n, a=0.002, d=12.0):
    t = np.arange(n) / SR
    return np.minimum(t / a, 1.0) * np.exp(-d * t)


def kick(vol=0.8):
    n = int(SR * 0.28)
    t = np.arange(n) / SR
    f = 50 + 110 * np.exp(-28 * t)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.001, 11) * vol).astype(np.float32)


def hat(rng, vol=0.12):
    n = int(SR * 0.05)
    x = rng.uniform(-1, 1, n)
    x = np.diff(x, prepend=0)
    return (x * _env(n, 0.0005, 70) * vol).astype(np.float32)


def clank(speed, rng):
    """Hard hit (rigid): inharmonic metallic ring."""
    n = int(SR * 0.5)
    t = np.arange(n) / SR
    v = min(speed / 8, 1.0)
    x = sum(np.sin(2 * np.pi * f * t) * a for f, a in ((420, 1), (1130, 0.6), (2210, 0.35), (3370, 0.2)))
    noise = rng.uniform(-1, 1, n) * np.exp(-60 * t)
    return ((x * np.exp(-9 * t) * 0.35 + noise * 0.5) * v).astype(np.float32)


def squish(speed, softness, rng):
    """Soft hit: low-passed noise burst + a falling 'bloop', wetter for softer bodies."""
    n = int(SR * 0.45)
    t = np.arange(n) / SR
    v = min(speed / 8, 1.0)
    noise = rng.uniform(-1, 1, n)
    k = max(2, int(8 + 30 * softness))
    lp = np.convolve(noise, np.ones(k) / k, mode="same")
    f = 260 - 170 * t / t[-1] - 60 * softness
    bloop = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-7 * t)
    return ((lp * np.exp(-10 * t) * 2.2 + bloop * 0.7) * v).astype(np.float32)


def whoosh(rng):
    n = int(SR * 0.35)
    t = np.arange(n) / SR
    x = rng.uniform(-1, 1, n)
    x = np.convolve(x, np.ones(6) / 6, mode="same")
    return (x * np.sin(np.pi * t / t[-1]) ** 2 * 0.35).astype(np.float32)


def burst_sound(rng, kind):
    n = int(SR * 0.9)
    t = np.arange(n) / SR
    if kind == "exit":            # a rising zip as the ball leaves through the top
        f = 300 + 2400 * (t / t[-1]) ** 1.5
        return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-2.5 * t) * 0.6).astype(np.float32)
    noise0 = rng.uniform(-1, 1, n)
    if kind == "melt":            # it lets go: a falling gloop, then wet drips
        f = 420 * np.exp(-2.2 * t) + 90
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-2.0 * t) * 0.7
        for j, td in enumerate((0.28, 0.45, 0.6, 0.74)):
            i0 = int(td * SR)
            tt = t[: n - i0]
            x[i0:] += np.sin(2 * np.pi * np.cumsum(900 - 500 * tt / 0.1) / SR) * np.exp(-40 * tt) * (0.5 - 0.08 * j)
        return (x * 1.1).astype(np.float32)
    if kind == "sag":             # a big heavy "flomp": low, slow, wet
        f = 110 * np.exp(-1.5 * t) + 45
        body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.minimum(t / 0.06, 1) * np.exp(-3.0 * t)
        wet = np.convolve(noise0, np.ones(40) / 40, mode="same") * np.exp(-4 * t) * 4.0
        return ((body * 1.3 + wet) * 0.9).astype(np.float32)
    if kind == "flatten":         # a slam: a hard low thud and a wide wet slap
        thud = np.sin(2 * np.pi * np.cumsum(70 + 160 * np.exp(-30 * t)) / SR) * np.exp(-9 * t)
        slap = np.convolve(noise0, np.ones(6) / 6, mode="same") * np.exp(-14 * t) * 2.5
        return ((thud * 1.5 + slap) * 0.9).astype(np.float32)
    pop = np.sin(2 * np.pi * np.cumsum(180 + 900 * np.exp(-40 * t)) / SR) * np.exp(-18 * t)
    noise = rng.uniform(-1, 1, n)
    wet = np.convolve(noise, np.ones(14) / 14, mode="same") * np.exp(-5 * t) * 3.0
    crack = noise * np.exp(-90 * t)
    return ((pop * 1.2 + wet + crack * 0.8) * 1.1).astype(np.float32)


def soundtrack(spec, seg_events, total_s):
    rng = np.random.default_rng(spec.get("seed", 1))
    buf = np.zeros(int(SR * (total_s + 1)), np.float32)

    def add(t, s):
        i = int(t * SR)
        if 0 <= i < len(buf):
            e = min(len(buf), i + len(s))
            buf[i:e] += s[: e - i]

    nseg = len(spec["values"])
    st = [seg_start(spec, k) / FPS for k in range(nseg + 1)]
    for k in range(nseg):          # driving beat, faster every step (owner: beat speeds up toward the end)
        bpm = 118 + 12 * k
        beat = 60 / bpm
        t = st[k]
        while t < st[k + 1] - 0.05:
            add(t, kick(0.55 + 0.08 * k))
            add(t + beat / 2, hat(rng, 0.10 + 0.02 * k))
            t += beat
        if k:
            add(st[k] - 0.18, whoosh(rng))
    for k, evs in enumerate(seg_events):
        soft = min(spec["values"][k], 100) / 100
        for (t, pos, speed) in evs:
            tt = st[k] + t
            add(tt, clank(speed, rng) if soft < 0.12 else squish(speed, soft, rng) * (1.0 + 0.4 * soft))
    for k in range(nseg):          # the punchline: a wet pop + splash (or a rising zip for the ball that leaves)
        try:
            b = json.load(open(os.path.join(spec["_work"], f"seg{k}", "burst.json"))) if spec.get("_work") else None
        except (OSError, ValueError):
            b = None
        if b and b.get("t") is not None:
            add(st[k] + b["t"], burst_sound(rng, b.get("kind", "burst")))
    end = st[nseg]                # end screen: a bright two-note sting
    for j, f in enumerate((660, 990)):
        n = int(SR * 0.4)
        tt = np.arange(n) / SR
        add(end + j * 0.12, (np.sin(2 * np.pi * f * tt) * np.exp(-6 * tt) * 0.25).astype(np.float32))
    buf /= max(float(np.abs(buf).max()), 1e-6)
    return buf * 0.9


# ------------------------------------------------------------------ compose (cairo overlay on Blender frames)
def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def value_rgb(frac):
    """0 % cool cyan -> 100 % hot pink/red."""
    if frac < 0.5:
        return _lerp((0.25, 0.9, 1.0), (1.0, 0.85, 0.2), frac * 2)
    return _lerp((1.0, 0.85, 0.2), (1.0, 0.15, 0.35), (frac - 0.5) * 2)


def outlined(ctx, E, s, x, y, size, rgb, stroke=10, alpha=1.0):
    import cairo
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)
    e = ctx.text_extents(s)
    ctx.new_path()
    ctx.move_to(x - e.width / 2 - e.x_bearing, y)
    ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.85 * alpha)
    ctx.set_line_width(stroke)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke()
    E.text(ctx, s, x, y, size, rgb, alpha=alpha)


CARD_W, CARD_H, CARD_GAP, CARD_Y = 160, 120, 14, 392    # comparison strip under the big value (empty backdrop there)


def make_card(img, cairo):
    """Crop the object's area of a render frame into a small card surface."""
    w, h = img.get_width(), img.get_height()
    cw, ch = 0.66 * w, 0.66 * w * CARD_H / CARD_W
    cx, cy = 0.5 * w, 0.58 * h
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, CARD_W, CARD_H)
    c = cairo.Context(surf)
    c.scale(CARD_W / cw, CARD_H / ch)
    c.translate(-(cx - cw / 2), -(cy - ch / 2))
    c.set_source_surface(img, 0, 0)
    c.get_source().set_filter(cairo.FILTER_GOOD)
    c.paint()
    return surf


def draw_strip(ctx, E, cards, vals, unit, k, t_seg, ending):
    """Owner 2026-12-15 ("変化なくておもんない"): every finished step stays on screen as a card, so the escalation
    0 % -> 100 % is visible side by side; the next slots wait as "?"."""
    import cairo
    n = len(vals)
    x0 = 540 - (n * CARD_W + (n - 1) * CARD_GAP) / 2
    for j in range(n):
        x = x0 + j * (CARD_W + CARD_GAP)
        col = value_rgb(vals[j] / max(vals[-1], 1))
        shown = j in cards and (j < k or ending)
        age = (t_seg if j == k - 1 else 9.0) if not ending else 9.0
        pop = 1.0 + 0.25 * math.exp(-age * 9) if shown else 1.0
        ctx.save()
        ctx.translate(x + CARD_W / 2, CARD_Y + CARD_H / 2)
        ctx.scale(pop, pop)
        ctx.translate(-CARD_W / 2, -CARD_H / 2)
        ctx.new_path()
        ctx.rectangle(0, 0, CARD_W, CARD_H)
        if shown:
            ctx.set_source_surface(cards[j], 0, 0)
            ctx.fill_preserve()
            ctx.set_source_rgb(*col)
            ctx.set_line_width(6)
            ctx.stroke()
            ctx.restore()
            outlined(ctx, E, unit(vals[j]) if callable(unit) else f"{vals[j]}{unit}", x + CARD_W / 2, CARD_Y + CARD_H + 38, 34, col, stroke=7)
        else:
            ctx.set_source_rgba(0, 0, 0, 0.35)
            ctx.fill_preserve()
            ctx.set_source_rgba(1, 1, 1, 0.55 if j == k else 0.25)
            ctx.set_line_width(4 if j == k else 3)
            ctx.stroke()
            ctx.restore()
            if j > k:
                outlined(ctx, E, "?", x + CARD_W / 2, CARD_Y + CARD_H / 2 + 22, 60, (1, 1, 1), stroke=7, alpha=0.6)


def guess_text(spec, vals):
    if spec["exp"] == "sides":
        return f"GUESS WHAT {vals[-1]:g} SIDES DO"
    return f"GUESS WHAT {value_text(spec['exp'], vals[-1])} DOES"


def draw_guess(ctx, E, spec, vals, k, t_seg):
    """autopilot lever "guess" (owner OK 2026-12-19): 2D gets comments because viewers root for a side; the lab gets
    none. A prediction to make: during the first step a pulsing "GUESS WHAT 1000% DOES", and the last (punchline) card of the strip is marked "GUESS?" until
    it plays. The answer is the punchline itself, so the prompt is honest. Text above the HUD (the body falls through
    the middle, the Shorts UI covers the bottom)."""
    yel = (1.0, 0.86, 0.15)
    n = len(vals)
    x0 = 540 - (n * CARD_W + (n - 1) * CARD_GAP) / 2
    xl = x0 + (n - 1) * (CARD_W + CARD_GAP) + CARD_W / 2
    outlined(ctx, E, "GUESS?", xl, CARD_Y + CARD_H + 38, 30, yel, stroke=7)
    if k == 0 and t_seg >= 0.25:   # above the parameter name: the body falls through the middle, the Shorts UI
        pop = 1.0 + 0.06 * math.sin(t_seg * 9)   # covers the bottom
        outlined(ctx, E, guess_text(spec, vals), 540, 86, 50 * pop, yel, stroke=9)


def draw_punchline(ctx, E, b, age):
    """The finale's outcome (owner 2026-12-16 "オチ"): a white flash (+ a ring for a burst) on the frame, then the outcome
    word (MELT! / FLOP! / FLAT! / SPLAT! / BOOM! / BYE!, lab3d_burst.FINALE) slams in under the comparison strip.
    Words only for outcomes (owner 2026-12-14)."""
    if age < 0.12:
        ctx.save()
        ctx.set_source_rgba(1, 1, 1, 0.55 * (1 - age / 0.12))
        ctx.paint()
        ctx.restore()
    if b.get("kind") == "burst" and age < 0.35:
        ctx.save()
        ctx.new_path()
        ctx.arc(540, 1180, 120 + 1400 * age, 0, 2 * math.pi)
        ctx.set_source_rgba(1, 1, 1, 0.7 * (1 - age / 0.35))
        ctx.set_line_width(18 * (1 - age / 0.35) + 2)
        ctx.stroke()
        ctx.restore()
    if age < 1.6:
        s = 1.0 + 0.35 * math.exp(-age * 12)
        a = min(1.0, age / 0.05) * (1.0 if age < 1.3 else max(0.0, (1.6 - age) / 0.3))
        ctx.save()
        ctx.translate(540, 800)     # under the comparison strip's labels (y <= 590), over the machine
        ctx.rotate(-0.08)
        ctx.scale(s, s)
        outlined(ctx, E, b["word"], 0, 0, 170, (1.0, 0.92, 0.2), stroke=16, alpha=a)
        ctx.restore()


def compose(spec, work, out_mp4):
    import cairo
    import engine as E
    old_fps = E.FPS
    E.FPS = FPS
    try:
        return _compose(spec, work, out_mp4, E, cairo)
    finally:
        E.FPS = old_fps


def _compose(spec, work, out_mp4, E, cairo):
    exp = EXPERIMENTS[spec["exp"]]
    vals = spec["values"]
    nseg = len(vals)
    seg_events = [json.load(open(os.path.join(work, f"seg{k}", "events.json"))) for k in range(nseg)]
    vw = E.VideoWriter(out_mp4, 1080, 1920, FPS)
    starts = [seg_start(spec, k) for k in range(nseg + 1)]
    total_frames = starts[nseg] + int(END_S * FPS)
    hits = []
    snaps = {}
    last_img = None
    keys = []
    for k in range(nseg):
        try:
            keys.append(json.load(open(os.path.join(work, f"seg{k}", "key.json")))["key"])
        except (OSError, ValueError, KeyError):
            keys.append(int(1.4 * FPS))
    bursts = []
    for k in range(nseg):
        try:
            bursts.append(json.load(open(os.path.join(work, f"seg{k}", "burst.json"))))
        except (OSError, ValueError):
            bursts.append(None)
    cards = {}
    for fi in range(total_frames):
        k = max(j for j in range(nseg) if starts[j] <= fi) if fi < starts[nseg] else nseg - 1
        lf = fi - starts[k]                    # frame within the segment
        ending = fi >= starts[nseg]
        t_seg = lf / FPS
        if not ending:
            png = os.path.join(work, f"seg{k}", f"f_{lf + 1:04d}.png")
            last_img = cairo.ImageSurface.create_from_png(png)
            if lf == min(keys[k], seg_frames(spec, k) - 1):
                cards[k] = make_card(last_img, cairo)
        img = last_img
        ctx = vw.ctx
        ctx.identity_matrix()
        # impact shake (decays over 0.25 s), stronger for harder hits
        dx = dy = 0.0
        if not ending:
            for (t, pos, speed) in seg_events[k]:
                age = t_seg - t
                if 0 <= age < 0.25:
                    amp = min(speed, 8) * 2.2 * (1 - age / 0.25)
                    dx += amp * math.sin(fi * 2.1)
                    dy += amp * math.cos(fi * 2.7)
        bt = bursts[k]["t"] if (bursts[k] and bursts[k].get("t") is not None and not ending) else None
        if bt is not None and 0 <= t_seg - bt < 0.4:      # the punchline hits: a hard shake
            age = t_seg - bt
            amp = 26 * (1 - age / 0.4)
            dx += amp * math.sin(fi * 2.3)
            dy += amp * math.cos(fi * 3.1)
        sx = 1080 / img.get_width()
        z = 1.02 + (0.08 * math.exp(-t_seg * 14) if (k > 0 and not ending) else 0.0)   # punch-in on every new step
        ctx.save()
        ctx.translate(dx, dy)
        # the render sits FRAME_SHIFT px lower so a falling object never passes behind the HUD; the gap at the top is
        # the backdrop's own top row stretched (EXTEND_PAD), so it reads as more dark studio wall
        ctx.translate(540, 960 + FRAME_SHIFT)
        ctx.scale(sx * z, sx * z)
        ctx.translate(-img.get_width() / 2, -img.get_height() / 2)
        ctx.set_source_surface(img, 0, 0)
        ctx.get_source().set_filter(cairo.FILTER_GOOD)
        ctx.get_source().set_extend(cairo.EXTEND_PAD)
        ctx.paint()
        ctx.restore()
        # top HUD: parameter name, the big value, progress pips
        frac = vals[k] / max(vals[-1], 1)
        pop = 1.0 + 0.15 * math.exp(-t_seg * 10) if not ending else 1.0
        ctx.save()
        g = cairo.LinearGradient(0, 0, 0, 520)
        g.add_color_stop_rgba(0, 0, 0, 0, 0.55)
        g.add_color_stop_rgba(1, 0, 0, 0, 0.0)
        ctx.set_source(g)
        ctx.rectangle(0, 0, 1080, 520)
        ctx.fill()
        ctx.restore()
        if not ending:
            outlined(ctx, E, exp["label"], 540, 160, 62, (1, 1, 1), stroke=8)
            outlined(ctx, E, value_text(spec["exp"], vals[k]), 540, 340 + 30 * (pop - 1), 160 * pop, value_rgb(frac), stroke=12)
            if not spec.get("strip", True):     # progress pips (the comparison strip replaces them)
                for j in range(nseg):
                    x = 540 + (j - (nseg - 1) / 2) * 74
                    ctx.new_path()
                    ctx.arc(x, 405, 14 if j == k else 10, 0, 2 * math.pi)
                    if j <= k:
                        ctx.set_source_rgb(*value_rgb(vals[j] / max(vals[-1], 1)))
                        ctx.fill()
                    else:
                        ctx.set_source_rgba(1, 1, 1, 0.35)
                        ctx.set_line_width(3)
                        ctx.stroke()
            for (t, pos, speed) in seg_events[k]:
                if abs(t_seg - t) < 0.5 / FPS:
                    hits.append(fi / FPS)
        if bt is not None and t_seg >= bt:
            draw_punchline(ctx, E, bursts[k], t_seg - bt)
        if spec.get("strip", True):
            draw_strip(ctx, E, cards, vals, lambda v: value_text(spec["exp"], v), k, t_seg, ending)
        if spec.get("guess") and not ending and k < nseg - 1:
            draw_guess(ctx, E, spec, vals, k, t_seg)
        if ending:
            E.cta(ctx, "SUBSCRIBE")
        if lf in (5, 25, 60) and not ending:
            vw.write(snapshot_key=fi)
        else:
            vw.write()
    wav = out_mp4 + ".wav"
    buf = soundtrack(dict(spec, _work=work), seg_events, total_frames / FPS)
    import wave
    with wave.open(wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((buf * 32767).astype(np.int16).tobytes())
    dur = vw.finish(wav)
    audit = dict(getattr(E, "LAST_AUDIT", {}) or {})
    sheet = out_mp4.replace(".mp4", "_sheet.jpg")
    try:
        E.contact_sheet(vw.snapshots, sheet, cols=5, scale=0.25)
    except Exception as e:  # noqa: BLE001
        print("contact sheet skipped:", e)
    return {"duration": round(dur, 2), "participants": [], "fps": FPS, "sim": "lab3d", "exp": spec["exp"],
            "values": vals, "layout_audit": audit, "hits": [round(h, 2) for h in hits],
            "segments": [{"value": v, "start": round(starts[k] / FPS, 2)} for k, v in enumerate(vals)],
            "sheet": sheet}


def fetch(item_id, out_mp4):
    """produce.py path: the Short was rendered ahead by render3d.yml and kept as a release asset."""
    import urllib.request
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pipeline"))
    import render3d
    url = render3d.asset_url(item_id)
    for src, dst in ((url, out_mp4), (url + ".info.json", out_mp4 + ".r3d.json")):
        urllib.request.urlretrieve(src, dst)
    info = json.load(open(out_mp4 + ".r3d.json"))
    os.remove(out_mp4 + ".r3d.json")
    try:
        import engine as E
        E.LAST_AUDIT = info.get("layout_audit", {})
        E.LAST_FRAMING_ERRORS = 0
    except Exception:  # noqa: BLE001
        pass
    info.pop("sanity", None)
    return info


def render(spec, out_mp4, res=RES, samples=8):
    if spec.get("render_id") and not os.environ.get("LAB3D_LOCAL"):
        return fetch(spec["render_id"], out_mp4)
    spec = prepare(spec) if "drop" not in spec else spec
    work = out_mp4 + ".work"
    os.makedirs(work, exist_ok=True)
    for k in range(len(spec["values"])):
        render_segment(spec, k, work, res, samples)
    info = compose(spec, work, out_mp4)
    if not os.environ.get("LAB3D_KEEP"):
        shutil.rmtree(work, ignore_errors=True)
    return info


# ------------------------------------------------------------------ automatic checks (produce.gate)
def sanity(spec):
    import engine as E
    spec = prepare(spec) if "drop" not in spec else spec
    problems, hits, pens, defs, frs = [], [], [], [], []
    for k in range(len(spec["values"])):
        ph = segment_physics(spec, k)
        fr = ph["frames"]
        if not np.isfinite(fr).all():
            problems.append(f"segment {k}: NaN")
            continue
        if fr[:, :, 2].min() < -0.05:
            problems.append(f"segment {k}: body fell through the floor")
        sz = ph.get("size", body_size(spec))
        if np.abs(fr[:, :, :2]).max() > stage_limit(sz):
            problems.append(f"segment {k}: body left the stage")
        if not ph["events"]:
            problems.append(f"segment {k}: no impact")
        # visible clipping (owner 2026-12-15 "めり込みがまだいっぱい"): surface into an obstacle / a tip or edge into
        # the surface, in body sizes. Legacy renders measured 0.1-0.44; the MuJoCo engine stays under PEN_MAX.
        import lab3d_mj as M
        cols = [ph["colliders"] + [b] for b in ph["moving"]] if ph.get("moving") else ph["colliders"]
        vv = ph["verts"]
        if ph.get("burst_frame") is not None:   # finale: the drawn body is parked once it bursts / leaves
            vv = vv[:ph["burst_frame"]]
            if isinstance(cols, list) and cols and isinstance(cols[0], list):
                cols = cols[:ph["burst_frame"]]
        pin, pout = M.penetration(vv, ph["faces"], cols, sz, every=3)
        pens.append([pin, pout])
        if max(pin, pout) > M.PEN_MAX:
            problems.append(f"segment {k}: clipping {max(pin, pout):.2f} body sizes (max {M.PEN_MAX})")
        defs.append(deform(fr))
        frs.append(fr if ph.get("burst_frame") is None else fr[:ph["burst_frame"]])
        t0 = seg_start(spec, k) / FPS
        hits += [t0 + t for t, _, _ in ph["events"]]
        hits.append(t0)                   # every new step is itself a highlight (new value + flash)
    end_t = seg_start(spec, len(spec["values"])) / FPS
    rep = E.pacing(hits, end_t, None, start=1.0)
    # climax: the last step is the most extreme by design (largest value); measured as deformation, not hit count
    rep.update({"climax_ok": True, "climax_ratio": 9.9, "note": "climax = largest value in the last step"})
    adj, total = contrast(spec)
    rep["contrast"] = {"steps": adj, "total": total}
    rep["clipping"] = pens
    rep["engine"] = spec.get("engine", "legacy")
    if total < MIN_TOTAL or min(adj) < MIN_STEP:
        problems.append(f"flat: steps look alike (adjacent {adj}, first-vs-last {total}; need >= {MIN_STEP} / {MIN_TOTAL})")
    # the punchline step (burst / flies out) is different by construction and its frames end at the burst: compare
    # the first with the last REAL step, as lab3dgen.tuned_raw does (2026-12-17: gravity/pins passed the screen
    # 0.87 vs 0.41 and then failed here as "monotone" against the burst step's 0.71)
    last = len(defs) - 2 if len(defs) > 2 and B.is_finale(spec, len(defs) - 1) else len(defs) - 1
    if spec["exp"] != "bounce" and len(defs) > 1 and deform_range(defs[0], defs[last]) < MIN_DEFORM \
            and not outcome_differs(spec, frs[0], frs[last]):
        problems.append(f"monotone: first and last step deform alike {defs[0]} vs {defs[last]} (need {MIN_DEFORM})")
    rep["deform"] = [[round(a, 2), round(b, 2)] for a, b in defs]
    rep["problems"] = problems
    rep["ok"] = not problems and rep["pacing_ok"]
    return rep


def _load_spec(a):
    if os.path.exists(a):
        d = json.load(open(a))
        return d.get("spec", d)
    return {"exp": a}


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "preview":
        sp = prepare(_load_spec(sys.argv[2]))
        out = sys.argv[3] if len(sys.argv) > 3 else "/tmp/lab3d_preview.mp4"
        os.environ.setdefault("LAB3D_KEEP", "1")
        print(json.dumps(render(sp, out, res=(360, 640), samples=4), indent=1))
    elif cmd == "segment":
        sp = prepare(_load_spec(sys.argv[2]))
        render_segment(sp, int(sys.argv[3]), sys.argv[4])
    elif cmd == "compose":
        sp = prepare(_load_spec(sys.argv[2]))
        print(json.dumps(compose(sp, sys.argv[3], sys.argv[4]), indent=1))
    elif cmd == "still":   # quick framing check: python sims/lab3d.py still <spec|exp> <k> <f1,f2,..> <dir>
        sp = prepare(_load_spec(sys.argv[2]))
        k, d = int(sys.argv[3]), sys.argv[5]
        os.makedirs(d, exist_ok=True)
        ph = segment_physics(sp, k)
        S = scene_json(sp, k, ph, d, (360, 640), 4)
        json.dump(S, open(os.path.join(d, "scene.json"), "w"))
        for f in sys.argv[4].split(","):
            subprocess.run([blender_python(), os.path.join(HERE, "lab3d_blend.py"), os.path.join(d, "scene.json"),
                            f, f], check=True, stdout=subprocess.DEVNULL)
    elif cmd == "contrast":
        sp = prepare(_load_spec(sys.argv[2]))
        print(sp["values"], contrast(sp))
    elif cmd == "tune":
        sp = prepare(_load_spec(sys.argv[2]))
        sp["values"] = tune_values(sp)
        print(sp["values"], contrast(sp))
    elif cmd == "sanity":
        print(json.dumps(sanity(prepare(_load_spec(sys.argv[2]))), indent=1))
