"""Shared engine for Physics Arena sims built on pymunk (2D rigid-body physics).

Provides:
  - World: pymunk space + participants + static/kinematic geometry + sound events
  - WorldMonitor: automatic "is the world behaving?" checks (tunneling through walls, leaving
    the world, NaN/explosions, stuck participants, timeouts, leader off-camera)
  - Camera: follows a target smoothly in a world larger than the screen
  - drawing helpers (participants with flags/colors, text), video writer, synthesized audio
  - contact_sheet(): frames at chosen times in one image, for visual review before queueing

New sims should use this module so they automatically get the quality checks.
"""
import json
import math
import os
import subprocess
import sys
import wave

import cairo
import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
from flags import FLAGS, conflicts, draw_flag, pick_distinct  # noqa: E402

W, H, FPS = 1080, 1920, 60
SR = 44100
BG = (0.04, 0.055, 0.1)

COLORS = [
    ("RED", "#ff3b3b"), ("ORANGE", "#ff9417"), ("YELLOW", "#ffe11a"), ("GREEN", "#2fd85a"),
    ("CYAN", "#2ee6f0"), ("BLUE", "#3d6bff"), ("PURPLE", "#a64dff"), ("PINK", "#ff5cb8"),
    ("WHITE", "#f2f2f2"), ("LIME", "#b6f23a"), ("BROWN", "#a8673a"), ("TEAL", "#13a89e"),
]


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def participants(spec, rng):
    kind = spec.get("participants", "colors")
    if kind == "countries":
        keys = spec.get("countries")
        if not keys:
            keys = pick_distinct(rng, spec.get("n", 8))
        if conflicts(keys):
            raise ValueError(f"look-alike or sensitive flag pair in one video: {conflicts(keys)}")
        return [{"name": FLAGS[k]["name"], "flag": k, "rgb": hex2rgb(FLAGS[k]["accent"])} for k in keys]
    if spec.get("colors"):  # explicit colour names, e.g. ["RED", "BLUE"] for a "RED vs BLUE" title
        lut = {c[0]: c for c in COLORS}
        return [{"name": lut[k][0], "flag": None, "rgb": hex2rgb(lut[k][1])} for k in spec["colors"]]
    n = min(spec.get("n", 8), len(COLORS))
    return [{"name": c[0], "flag": None, "rgb": hex2rgb(c[1])} for c in COLORS[:n]]


# ------------------------------------------------------------------ world
class World:
    def __init__(self, gravity=(0, 1400), bounds=(0, 0, W, 10000)):
        self.space = pymunk.Space()
        self.space.gravity = gravity
        self.space.iterations = 20
        self.bounds = bounds  # xmin, ymin, xmax, ymax (world units = px)
        self.t = 0.0
        self.events = []  # (t, kind, idx, strength)
        self.balls = []   # dicts: body, shape, part, idx, r, done
        self.statics = []  # (a, b, radius) segments for drawing + tunneling checks
        self.kinematics = []  # (body, shape) moving obstacles
        self._last_sound = {}
        self.tw = None   # active twists (see apply_twists); processed in step()
        self.unjam = None   # optional Unjam guard (anti-stall), ticked in step()
        if hasattr(self.space, "on_collision"):  # pymunk >= 7
            self.space.on_collision(1, None, post_solve=self._on_hit)
        else:  # pymunk 6
            handler = self.space.add_wildcard_collision_handler(1)
            handler.post_solve = lambda arb, sp, data: self._on_hit(arb, sp, data)

    def _on_hit(self, arb, space, data):
        imp = arb.total_impulse.length
        if imp < 60:
            return
        for s in arb.shapes:
            idx = getattr(s, "pa_idx", None)
            if idx is not None:
                last = self._last_sound.get(idx, -1)
                if self.t - last > 0.06:
                    self._last_sound[idx] = self.t
                    self.events.append((self.t, "hit", idx, min(1.0, imp / 1500)))
                break

    def add_ball(self, part, idx, pos, r, mass=1.0, elasticity=0.55, friction=0.5, vel=(0, 0)):
        if self.tw:
            r *= self.tw["radius_mul"]
            elasticity = self.tw.get("elasticity", elasticity)
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, r))
        body.position = pos
        body.velocity = vel
        shape = pymunk.Circle(body, r)
        shape.elasticity, shape.friction = elasticity, friction
        shape.collision_type = 1
        shape.pa_idx = idx
        self.space.add(body, shape)
        b = {"body": body, "shape": shape, "part": part, "idx": idx, "r": r, "done": False, "finish_t": None}
        self.balls.append(b)
        return b

    def add_segment(self, a, b, radius=6, elasticity=0.6, friction=0.6):
        seg = pymunk.Segment(self.space.static_body, a, b, radius)
        seg.elasticity, seg.friction = elasticity, friction
        self.space.add(seg)
        self.statics.append((a, b, radius))
        return seg

    def add_peg(self, center, radius=10, elasticity=0.7):
        c = pymunk.Circle(self.space.static_body, radius, center)
        c.elasticity, c.friction = elasticity, 0.3
        self.space.add(c)
        self.pegs = getattr(self, "pegs", [])
        self.pegs.append((center, radius))
        return c

    def add_spinner(self, center, length, omega, radius=8):
        body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        body.position = center
        body.angular_velocity = omega
        seg = pymunk.Segment(body, (-length / 2, 0), (length / 2, 0), radius)
        seg.elasticity, seg.friction = 0.7, 0.4
        self.space.add(body, seg)
        self.kinematics.append((body, seg))
        return body

    # ---- generic building blocks (use these to realise any idea) ----
    def add_poly(self, verts, pos=(0, 0), dynamic=False, mass=1.0, angle=0.0, elasticity=0.5, friction=0.6):
        """Static (dynamic=False) or dynamic polygon. verts are local coordinates."""
        if dynamic:
            body = pymunk.Body(mass, pymunk.moment_for_poly(mass, verts))
        else:
            body = pymunk.Body(body_type=pymunk.Body.STATIC)
        body.position, body.angle = pos, angle
        shape = pymunk.Poly(body, verts)
        shape.elasticity, shape.friction = elasticity, friction
        self.space.add(body, shape)
        self.polys = getattr(self, "polys", [])
        self.polys.append((body, shape))
        return body, shape

    def attach(self, ball, shape_factory):
        """Attach an extra shape (e.g. a weapon/blade) to a participant's body.
        shape_factory(body) -> pymunk.Shape. The shape gets collision_type 2 and pa_idx of the owner."""
        s = shape_factory(ball["body"])
        s.collision_type = 2
        s.pa_idx = ball["idx"]
        self.space.add(s)
        ball.setdefault("attachments", []).append(s)
        return s

    def pin(self, body_a, body_b, anchor_a=(0, 0), anchor_b=(0, 0)):
        j = pymunk.PinJoint(body_a, body_b, anchor_a, anchor_b)
        self.space.add(j)
        return j

    def pivot(self, body_a, body_b, world_point):
        j = pymunk.PivotJoint(body_a, body_b, world_point)
        self.space.add(j)
        return j

    def motor(self, body_a, body_b, rate):
        m = pymunk.SimpleMotor(body_a, body_b, rate)
        self.space.add(m)
        return m

    def on_contact(self, type_a, type_b, fn):
        """Call fn(arbiter, world) when shapes of the two collision types touch (e.g. weapon hits ball).
        Return value of fn is ignored; collisions still happen physically."""
        def begin(arb, space, data):
            fn(arb, self)
            return True if not hasattr(space, "on_collision") else None
        if hasattr(self.space, "on_collision"):
            self.space.on_collision(type_a, type_b, begin=lambda arb, sp, d: fn(arb, self))
        else:
            h = self.space.add_collision_handler(type_a, type_b)
            h.begin = begin

    def remove_ball(self, ball):
        """Eliminate a participant (keeps its record; removes its physics)."""
        self.space.remove(ball["body"], ball["shape"], *ball.get("attachments", []))
        ball["done"] = True
        ball["finish_t"] = self.t

    def step(self, dt, substeps=4):
        h = dt / substeps
        for _ in range(substeps):
            if self.tw:
                _twist_tick(self, h)
            self.space.step(h)
            self.t += h
            if self.unjam:
                self.unjam.tick(self)


# ------------------------------------------------------------------ twists (rule / stage / gimmick variations)
# A "twist" changes the rules or the stage of any World-based sim, so every video can be different
# (owner 2026-12-08: "毎回違うネタ"). spec["twists"] = ["magnet", ...]; the sim calls
# apply_twists(world, spec, arena=(cx, cy, R)) right after creating the World (before add_ball), shows
# ("twist", -1, label) events with twist_fx(fx, label) / twist_sound(au, t), and draws draw_twists(ctx, world).
# Physics changes are real (forces/impulses/obstacles in the simulation), never only drawn.
# kinds: "arena" = closed zero-g arena (bomb_tag, sword_battle), "course" = gravity race (marble_race).
# Each event fires at a fraction of the expected duration T (spec target_seconds), so tuning/sanity see it too.
TWISTS = {
    # --- arena ---
    "bumpers":   {"kinds": ("arena",), "name": "BUMPER ARENA", "title": "with bumpers everywhere",
                  "events": [(0.04, "announce", "BUMPERS!")]},
    "shockwave": {"kinds": ("arena",), "name": "SHOCKWAVES", "title": "but shockwaves keep hitting",
                  "events": [(0.30, "shock", "SHOCKWAVE!"), (0.55, "shock", "SHOCKWAVE!"), (0.78, "shock", "MEGA SHOCKWAVE!")]},
    "magnet":    {"kinds": ("arena",), "name": "MAGNET CORE", "title": "but the center is a magnet",
                  "events": [(0.45, "announce", "MAGNET ON!")], "pull": (0.45, 900.0)},
    "vortex":    {"kinds": ("arena",), "name": "VORTEX", "title": "inside a spinning vortex",
                  "events": [(0.35, "announce", "VORTEX!"), (0.72, "announce", "VORTEX x2!")], "swirl": (0.35, 520.0, 0.72)},
    # 2026-12-16 (owner: obstacles inside the arena read at once; keep the effect to the END): a solid bar turning
    # round the centre. It shortens with a closing ring and turns faster as the ring closes (built-in climax).
    "spinner":   {"kinds": ("arena",), "name": "SPINNER", "title": "but a spinning bar guards the middle",
                  "events": [(0.04, "announce", "SPINNER!")], "spinner": (1.35, 0.60)},
    # two big bumpers circling the arena on one arm; the arm shortens with the ring, so at the end they orbit tight
    # round the middle like one double bumper
    "orbit":     {"kinds": ("arena",), "name": "ORBIT BUMPERS", "title": "but two bumpers orbit the arena",
                  "events": [(0.04, "announce", "ORBIT!")], "orbit": (0.95, 0.52)},
    "giant":     {"kinds": ("arena",), "name": "GIANT MODE", "title": "but everyone is GIANT",
                  "events": [(0.02, "announce", "GIANT MODE!")], "radius_mul": 1.22},
    "items":     {"kinds": ("arena",), "name": "MYSTERY ITEMS", "title": "but mystery items drop in",
                  "events": [(0.04, "announce", "ITEMS INCOMING!")], "items": (0.18, 0.40, 0.60, 0.80)},
    "chaos":     {"kinds": ("arena",), "name": "CHAOS KICKS", "title": "with random chaos kicks",
                  "events": [(0.33, "kick", "CHAOS KICK!"), (0.52, "kick", "CHAOS KICK!"), (0.70, "kick", "CHAOS KICK!"),
                             (0.86, "kick", "FINAL CHAOS!")]},
    # rotating laser beam through the centre: touching it knocks a ball sideways (a chasing hazard that
    # hits leaders and trailers alike); spins faster for the final stretch (climax).
    "laser":     {"kinds": ("arena",), "name": "LASER SWEEP", "title": "but a laser sweeps the arena",
                  "events": [(0.20, "announce", "LASER ON!"), (0.70, "announce", "LASER x2!")], "laser": (0.20, 1.3, 0.70)},
    # fair comeback rule (same for everyone, shown with a swap pictogram + a glowing link): the ball nearest the
    # wall trades places with the ball nearest the centre; the final MEGA SWAP does it for two pairs.
    "swap":      {"kinds": ("arena",), "name": "EDGE SWAP", "title": "but the edge swaps with the center",
                  "events": [(0.30, "swap", "SWAP!", 1), (0.52, "swap", "SWAP!!", 1), (0.76, "swap", "MEGA SWAP!", 2)]},
    # --- course (gravity race) ---
    "bouncy":    {"kinds": ("course",), "name": "BOUNCY MARBLES", "title": "but the marbles are super bouncy",
                  "events": [(0.03, "announce", "SUPER BOUNCY!")], "elasticity": 0.86},
    "low_gravity": {"kinds": ("course",), "name": "LOW GRAVITY ZONE", "title": "but gravity switches off",
                    "events": [(0.30, "grav", "LOW GRAVITY!", 0.45), (0.58, "grav", "GRAVITY BACK!", 1.0)]},
    "heavy_end": {"kinds": ("course",), "name": "HEAVY FINISH", "title": "and gravity doubles at the end",
                  "events": [(0.68, "grav", "HEAVY GRAVITY!", 1.7)]},
    "wind":      {"kinds": ("course",), "name": "WIND GUSTS", "title": "in crazy wind",
                  "events": [(0.30, "wind", "WIND ->", 1), (0.50, "wind", "<- WIND", -1), (0.72, "wind", "STORM ->", 1.4)]},
    "tiny":      {"kinds": ("course",), "name": "TINY MARBLES", "title": "with tiny marbles",
                  "events": [(0.02, "announce", "TINY MODE!")], "radius_mul": 0.8},
    # visible comeback device (2026-12-13): the marble nearest the lava gets a rocket -- ~0.9 s of thrust along its
    # own path with a flame trail; the final one fires for the last two (same rule for everyone, no words needed)
    # 2026-12-16 (owner: an effect should run through to the end): a 4th rocket for the final stretch
    "rocket":    {"kinds": ("course",), "name": "LAST-PLACE ROCKET", "title": "but last place gets a rocket",
                  "events": [(0.22, "rocket", "ROCKET!", 1), (0.44, "rocket", "ROCKET!!", 1),
                             (0.66, "rocket", "DOUBLE ROCKET!", 2), (0.84, "rocket", "FINAL ROCKET!", 1)]},
}
ROCKET_S, ROCKET_A, ROCKET_VMAX = 0.9, 2600.0, 1900.0
# Owner 2026-12-16 ("特別効果が何してるかわからん。わからんならなくていい。シンプルでわかりやすい効果を大きく"): only
# twists you can SEE from the first frame (a different stage or different balls) or whose cause and effect sit on one
# token (the last marble catches fire and shoots forward) stay. Invisible forces (magnet, vortex, wind, gravity
# switches), teleports (swap), random powers (items, chaos) and pushes from off-screen (shockwave, laser) are retired:
# never planned again (variety/longgen), re-planned by produce (distinct R5) and replaced in long-form events
# (grand_prix_long.prepare). Data 2026-12-16: 7 twist Shorts median 856 views / 36 % stayed vs 24 no-twist 1,200 / 48 %.
RETIRED_TWISTS = {"chaos", "shockwave", "magnet", "vortex", "items", "laser", "swap", "low_gravity", "heavy_end", "wind"}


# Owner 2026-12-10: gimmicks must read on first watch WITHOUT words: each twist has a pictogram (draw_icon) shown
# as its banner and as a badge while active, plus the force drawn while it acts.
LABEL_KEY = {ev[2]: k for k, v in TWISTS.items() for ev in v["events"]}   # banner label -> twist key
WIND_S, WIND_A = 1.1, 430.0   # a gust blows for WIND_S seconds (a real force, so the push is visible as it happens)


def burst_start(n, cx, cy, r, rng, jitter=0.25):
    """Owner 2026-12-11: the colour ring that starts with every ball bursting cleanly out of the centre at once felt
    great; random starts don't ("おー" ってならへん). Every arena format starts this way: tokens packed on a small
    ring at the centre, evenly spaced, each flying straight outward (+/- jitter rad). Returns [(x, y, angle)]."""
    ring_r = max(2.5 * r, n * 2.3 * r / (2 * math.pi))
    off = float(rng.uniform(0, 2 * math.pi))
    out = []
    for k in range(n):
        a = off + 2 * math.pi * k / n
        out.append((cx + ring_r * math.cos(a), cy + ring_r * math.sin(a), a + float(rng.uniform(-jitter, jitter))))
    return out



# Owner 2026-12-12: the centre burst grabs the eye, but the same opening every time gets stale. What makes it work is
# (1) everyone starts moving at the same instant, (2) a clean, symmetric picture that (3) breaks into chaos you
# can't predict. Every style below keeps those three and changes the picture. produce picks the style least used
# recently (spec["start"], labels.start); sims fall back to one derived from the seed.
# Owner 2026-12-14: the openings are liked -> more of them so they never get stale (spiral, counter, slingshot, rain).
START_STYLES = ("burst", "crash", "pinwheel", "charge", "fountain", "spiral", "counter", "slingshot", "rain")
RADIAL_STARTS = ("burst", "crash", "pinwheel")   # styles where token k starts in direction off + k*2pi/n


def start_style(spec, allowed=START_STYLES):
    st = spec.get("start")
    if st in allowed:
        return st
    return allowed[int(spec.get("seed", 0)) % len(allowed)]


def start_layout(style, n, cx, cy, r, rng, R, jitter=0.25, off=None):
    """Start positions + launch directions [(x, y, angle)] inside a circular arena (centre cx, cy, radius R).
    burst    = packed ring at the centre, everyone flies outward.
    crash    = wide ring, everyone aims at the centre: one big pile-up after ~0.4 s.
    pinwheel = mid ring, everyone moves the same way round, tilted outward: a spinning star that flies apart.
    charge   = two lines facing each other charge across the arena.
    fountain = packed fan low in the arena, everyone sprays upward like fireworks.
    Falls back to burst when the tokens would not fit."""
    off = float(rng.uniform(0, 2 * math.pi)) if off is None else off
    ring_r = max(2.5 * r, n * 2.3 * r / (2 * math.pi))
    out = []
    if style == "crash":
        rr = max(0.6 * R, ring_r)
        for k in range(n):
            a = off + 2 * math.pi * k / n
            out.append((cx + rr * math.cos(a), cy + rr * math.sin(a), a + math.pi + float(rng.uniform(-0.1, 0.1))))
    elif style == "pinwheel":
        rr = max(0.4 * R, ring_r)
        sense = 1 if rng.uniform() < 0.5 else -1
        for k in range(n):
            a = off + 2 * math.pi * k / n
            out.append((cx + rr * math.cos(a), cy + rr * math.sin(a),
                        a + sense * (math.pi / 2 - 0.45) + float(rng.uniform(-0.08, 0.08))))
    elif style == "charge":
        left = (n + 1) // 2
        for side, cnt in ((-1, left), (1, n - left)):
            span = min(0.9 * R, cnt * 2.6 * r)
            for k in range(cnt):
                y = cy + (k - (cnt - 1) / 2) * (span / max(cnt - 1, 1) if cnt > 1 else 0)
                x = cx + side * 0.55 * R
                ang = (0.0 if side < 0 else math.pi) + float(rng.uniform(-0.12, 0.12))
                out.append((x, y, ang))
        order = rng.permutation(n)
        out = [out[i] for i in order]
    elif style == "fountain":
        fr = max(2.5 * r, n * 2.4 * r / math.pi)
        fy = cy + 0.5 * R
        for k in range(n):
            a = math.pi + math.pi * (k + 0.5) / n          # upper half circle, left -> right
            out.append((cx + fr * math.cos(a), fy + fr * math.sin(a), a + float(rng.uniform(-0.1, 0.1))))
        order = rng.permutation(n)
        out = [out[i] for i in order]
    elif style == "spiral":
        # one spiral arm from the centre outward; everyone launches along the arm's tangent at once: the galaxy
        # spins apart (inner tokens first, outer ones whip round)
        sense = 1 if rng.uniform() < 0.5 else -1
        step = 2.35 * r
        rr, a = 2.2 * r, off
        for k in range(n):
            out.append((cx + rr * math.cos(a), cy + rr * math.sin(a),
                        a + sense * (math.pi / 2 - 0.25) + float(rng.uniform(-0.08, 0.08))))
            da = step / max(rr, 1e-6)
            a += sense * da
            rr += 2.5 * r / (2 * math.pi) * da * 1.6   # Archimedean arm: turns never touch
    elif style == "counter":
        # two rings, the inner one spins one way and the outer one the other: two wheels grinding into a pile-up
        if n < 4:
            return burst_start(n, cx, cy, r, rng, jitter)
        ni = n // 2
        ri = max(2.6 * r, ni * 2.4 * r / (2 * math.pi))
        ro = max(ri + 3.0 * r, (n - ni) * 2.4 * r / (2 * math.pi), 0.55 * R)
        for k in range(n):
            inner = k < ni
            m, kk = (ni, k) if inner else (n - ni, k - ni)
            a = off + 2 * math.pi * kk / m + (0 if inner else math.pi / m)
            rr = ri if inner else ro
            out.append((cx + rr * math.cos(a), cy + rr * math.sin(a),
                        a + (1 if inner else -1) * (math.pi / 2 - 0.2) + float(rng.uniform(-0.08, 0.08))))
        order = rng.permutation(n)
        out = [out[i] for i in order]
    elif style == "slingshot":
        # everyone packed in a tight hex cluster against one side, fired across the arena in a fan
        side = float(rng.uniform(0, 2 * math.pi))
        ux, uy = math.cos(side), math.sin(side)
        bx, by = cx - ux * 0.55 * R, cy - uy * 0.55 * R
        pts, ring = [(0.0, 0.0)], 1
        while len(pts) < n:
            for k in range(6 * ring):
                a = 2 * math.pi * k / (6 * ring)
                pts.append((ring * 2.25 * r * math.cos(a), ring * 2.25 * r * math.sin(a)))
            ring += 1
        pts = pts[:n]
        for (px, py) in pts:
            spread = math.atan2(py, px) - side
            fan = math.atan2(math.sin(spread), math.cos(spread)) * 0.35
            out.append((bx + px, by + py, side + fan + float(rng.uniform(-0.1, 0.1))))
        order = rng.permutation(n)
        out = [out[i] for i in order]
    elif style == "rain":
        # a straight row across the top of the arena, everyone dives down at once in a staggered V
        span = min(1.3 * R, n * 2.6 * r)
        y0 = cy - 0.5 * R
        for k in range(n):
            x = cx + (k - (n - 1) / 2) * (span / max(n - 1, 1))
            tilt = (k - (n - 1) / 2) / max(n - 1, 1) * 0.9
            out.append((x, y0, math.pi / 2 - tilt + float(rng.uniform(-0.08, 0.08))))
        order = rng.permutation(n)
        out = [out[i] for i in order]
    else:
        return burst_start(n, cx, cy, r, rng, jitter)
    ok = all(math.hypot(x - cx, y - cy) <= R - 1.4 * r for x, y, _ in out)
    ok = ok and all(math.hypot(a[0] - b[0], a[1] - b[1]) >= 2.1 * r for i, a in enumerate(out) for b in out[i + 1:])
    return out if ok else burst_start(n, cx, cy, r, rng, jitter)


def twists_for(kind):
    return [k for k, v in TWISTS.items() if kind in v["kinds"]]


def apply_twists(w, spec, arena=None, T=None):
    keys = [k for k in (spec.get("twists") or []) if k in TWISTS]
    if not keys:
        return
    T = float(T or spec.get("target_seconds") or 22)
    tw = {"keys": keys, "radius_mul": 1.0, "sched": [], "pull": None, "swirl": None, "arena": arena,
          "g0": tuple(w.space.gravity), "pegs": [], "items": [], "item_sched": [],
          "telegraph": spec.get("telegraph", True)}   # autopilot lever "telegraph" (2026-12-15)
    for k in keys:
        d = TWISTS[k]
        tw["radius_mul"] *= d.get("radius_mul", 1.0)
        if "elasticity" in d:
            tw["elasticity"] = d["elasticity"]
        if "pull" in d:
            tw["pull"] = (d["pull"][0] * T, d["pull"][1])
        if "laser" in d:
            tw["laser"] = {"t0": d["laser"][0] * T, "w": d["laser"][1], "tf": d["laser"][2] * T, "ang": 0.0, "cool": {}}
        if "swirl" in d:
            tw["swirl"] = (d["swirl"][0] * T, d["swirl"][1], d["swirl"][2] * T)
        for f in d.get("items", ()):
            tw["item_sched"].append(f * T)
        for ev in d["events"]:
            tw["sched"].append([ev[0] * T, ev[1], ev[2], ev[3] if len(ev) > 3 else None, False])
    tw["sched"].sort(key=lambda e: e[0])
    if "bumpers" in keys and arena:
        cx, cy, R = arena
        spots = [(0, 0)] + [(0.5 * R * math.cos(a), 0.5 * R * math.sin(a))
                            for a in (math.pi / 4, 3 * math.pi / 4, 5 * math.pi / 4, 7 * math.pi / 4)]
        for k, (dx, dy) in enumerate(spots):
            c = pymunk.Circle(w.space.static_body, BUMPER_R, (cx + dx, cy + dy))
            c.elasticity, c.friction = 1.1, 0.0
            w.space.add(c)
            tw["pegs"].append({"shape": c, "pos": (cx + dx, cy + dy), "r": BUMPER_R, "hit": -9.0, "outer": k > 0})
    T_ = T
    for key, kind in (("spinner", "bar"), ("orbit", "pair")):
        if key in keys and arena:
            cx, cy, R = arena
            omega, frac = TWISTS[key][key]
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = (cx, cy)
            body.angular_velocity = omega * (1 if (spec.get("seed", 0) % 2) else -1)
            L = frac * R
            if kind == "bar":
                shapes = [pymunk.Segment(body, (-L, 0), (L, 0), SPINNER_W)]
            else:
                shapes = [pymunk.Circle(body, ORBIT_R, (L, 0)), pymunk.Circle(body, ORBIT_R, (-L, 0))]
            for sh in shapes:
                sh.elasticity, sh.friction = 1.05, 0.0
            w.space.add(body, *shapes)
            tw.setdefault("movers", []).append({"key": key, "kind": kind, "body": body, "shapes": shapes, "L": L,
                                                "L0": L, "frac": frac, "omega": omega, "hit": -9.0})
    tw["R0"] = arena[2] if arena else None
    w.tw = tw


BUMPER_R = 46   # 2026-12-16: was 30 -- big enough to read as a stage piece at phone size
MEGA_R = 62     # the centre bumper after the outer four merged into it (owner 12-16: "真ん中に1個残る")
MERGE_S = 0.55  # the outer bumpers slide into the centre over this long
SPINNER_W = 16  # half thickness of the SPINNER bar
ORBIT_R = 44    # ORBIT BUMPERS radius


def _live(w):
    return [b for b in w.balls if not b["done"] and not b.get("out")]


def _twist_tick(w, h):
    tw = w.tw
    t = w.t
    for ev in tw["sched"]:
        if ev[4] or t < ev[0]:
            continue
        ev[4] = True
        at, kind, label, arg = ev[:4]
        w.events.append((t, "twist", -1, label))
        live = _live(w)
        if kind == "shock" and tw["arena"]:
            cx, cy, _ = tw["arena"]
            for b in live:
                d = b["body"].position - (cx, cy)
                n = d / max(d.length, 1.0)
                b["body"].velocity += n * 650
        elif kind == "kick":
            rng = np.random.default_rng(int(at * 1000) + len(live))
            for b in live:
                a = rng.uniform(0, 2 * math.pi)
                b["body"].velocity += (520 * math.cos(a), 520 * math.sin(a))
        elif kind == "swap" and tw["arena"] and len(live) >= 2:
            cx, cy, _ = tw["arena"]
            order = sorted(live, key=lambda b: (b["body"].position - (cx, cy)).length)
            for k in range(min(int(arg or 1), len(order) // 2)):
                a, b = order[-1 - k], order[k]          # nearest the wall <-> nearest the centre
                pa, pb = a["body"].position, b["body"].position
                a["body"].position, b["body"].position = pb, pa
                tw.setdefault("swaps", []).append((t, (pa.x, pa.y), (pb.x, pb.y)))
                w.events.append((t, "twist", a["idx"], f"{a['part']['name']}: SWAP!"))
        elif kind == "grav":
            g0 = tw["g0"]
            w.space.gravity = (g0[0] * arg, g0[1] * arg)
        elif kind == "rocket":
            order = sorted(live, key=lambda b: b["body"].position.y)   # course: progress = y; smallest = nearest the lava
            for b in order[:min(int(arg or 1), max(0, len(order) - 1))]:
                b["rkt_until"] = t + ROCKET_S
                tw.setdefault("rockets", []).append((t, b["idx"]))
        elif kind == "wind":
            tw["wind"] = (t + WIND_S, arg)
            for b in live:
                b["body"].velocity += (0, -60)
    if tw.get("rockets"):
        for b in _live(w):
            if b.get("rkt_until", -1) > t:
                v = b["body"].velocity
                vl = v.length
                d = v / vl if vl > 60 else pymunk.Vec2d(0, 1)
                if vl < ROCKET_VMAX:
                    b["body"].velocity = v + d * ROCKET_A * h
    if tw.get("wind") and t < tw["wind"][0]:
        for b in _live(w):
            b["body"].velocity += (WIND_A * tw["wind"][1] * h, 0)
    if tw["item_sched"] or tw["items"]:
        _items_tick(w, tw, t)
    if tw.get("laser") and tw["arena"] and t >= tw["laser"]["t0"]:
        _laser_tick(w, tw, t, h)
    if tw["arena"] and (tw["pull"] or tw["swirl"]):
        cx, cy, _ = tw["arena"]
        for b in _live(w):
            d = b["body"].position - (cx, cy)
            dist = max(d.length, 1.0)
            n = d / dist
            if tw["pull"] and t >= tw["pull"][0]:
                b["body"].velocity -= n * tw["pull"][1] * h
            if tw["swirl"] and t >= tw["swirl"][0]:
                k = 2.0 if t >= tw["swirl"][2] else 1.0
                b["body"].velocity += (-n.y * tw["swirl"][1] * k * h, n.x * tw["swirl"][1] * k * h)
    for p in tw["pegs"]:   # remember hits so the bumper flashes (cause -> effect on the spot)
        if p["shape"] is None:
            continue
        for b in _live(w):
            q = b["body"].position
            if math.hypot(q.x - p["pos"][0], q.y - p["pos"][1]) < p["r"] + b["r"] + 3:
                p["hit"] = t
    if tw["arena"] and hasattr(w, "R"):
        _stage_follow_ring(w, tw, t)


def _ball_room(w):
    """Free width a ball needs to get past an obstacle (diameter of the biggest live ball + a margin)."""
    live = _live(w)
    return 2.0 * max((b["r"] for b in live), default=36) + 26


def _stage_follow_ring(w, tw, t):
    """Owner 2026-12-16: a stage effect must not just vanish when the ring closes; it stays to the end.
    BUMPERS: when the closing wall reaches the outer four, they slide into the centre one, which grows into a MEGA
    bumper that stays to the last ball (the merge is the visible event). SPINNER / ORBIT: the arm shortens with the
    ring so a ball always fits between its tip and the wall, and turns faster as the ring closes (climax)."""
    cx, cy, R0 = tw["arena"]
    room = _ball_room(w)
    outer = [p for p in tw["pegs"] if p.get("outer") and p["shape"] is not None]
    if outer and any(math.hypot(p["pos"][0] - cx, p["pos"][1] - cy) + p["r"] + room > w.R for p in outer):
        for p in outer:
            w.space.remove(p["shape"])
            p["shape"] = None
            p["merge_t"] = t
        tw["merge_t"] = t
        w.events.append((t, "twist", -4, "MERGE"))
    if tw.get("merge_t") is not None:
        f = min(1.0, (t - tw["merge_t"]) / MERGE_S)
        for p in tw["pegs"]:
            if not p.get("outer") and p["shape"] is not None:
                r_new = BUMPER_R + (MEGA_R - BUMPER_R) * f
                r_new = min(r_new, max(BUMPER_R, w.R - room - 4))
                if abs(r_new - p["r"]) > 0.5:
                    p["shape"].unsafe_set_radius(r_new)
                    p["r"] = r_new
                    w.space.reindex_static()
    shrink = max(0.0, 1.0 - w.R / R0)          # 0 at the start, ~0.4-0.6 at the end
    for m in tw.get("movers", ()):
        if m["kind"] == "bar":
            L = min(m["L0"], w.R - room - SPINNER_W)
        else:
            L = min(m["L0"], w.R - room - ORBIT_R)
            L = max(L, ORBIT_R + 2)            # the pair closes into one double bumper, never overlaps itself
        if abs(L - m["L"]) > 1.0:
            m["L"] = L
            if m["kind"] == "bar":
                m["shapes"][0].unsafe_set_endpoints((-L, 0), (L, 0))
            else:
                m["shapes"][0].unsafe_set_offset((L, 0))
                m["shapes"][1].unsafe_set_offset((-L, 0))
        sgn = 1 if m["body"].angular_velocity >= 0 else -1
        m["body"].angular_velocity = sgn * m["omega"] * (1 + 1.6 * shrink)
        if len(_live(w)) <= 1:
            m["body"].angular_velocity = 0.0
        for b in _live(w):    # remember hits (for the moment log / a soft glow)
            q = b["body"].position
            ang = m["body"].angle
            ux, uy = math.cos(ang), math.sin(ang)
            dx, dy = q.x - cx, q.y - cy
            if m["kind"] == "bar":
                along = max(-m["L"], min(m["L"], dx * ux + dy * uy))
                dist = math.hypot(dx - along * ux, dy - along * uy) - SPINNER_W
            else:
                dist = min(math.hypot(dx - s_ * m["L"] * ux, dy - s_ * m["L"] * uy) for s_ in (1, -1)) - ORBIT_R
            if dist < b["r"] + 3:
                m["hit"] = t


def _laser_tick(w, tw, t, h):
    L = tw["laser"]
    k = 2.0 if t >= L["tf"] else 1.0
    L["ang"] += L["w"] * k * h
    cx, cy, _ = tw["arena"]
    ux, uy = math.cos(L["ang"]), math.sin(L["ang"])
    for b in _live(w):
        p = b["body"].position
        dx, dy = p.x - cx, p.y - cy
        side = dx * -uy + dy * ux               # signed distance to the beam (a full diameter)
        if abs(side) < b["r"] + 10 and t - L["cool"].get(b["idx"], -9) > 0.6:
            L["cool"][b["idx"]] = t
            along = dx * ux + dy * uy           # push in the beam's direction of motion
            sgn = 1.0 if along >= 0 else -1.0
            b["body"].velocity += (-uy * sgn * 620 * k ** 0.5, ux * sgn * 620 * k ** 0.5)
            w.events.append((t, "twist", b["idx"], f"{b['part']['name']}: ZAP!"))


def _draw_laser(ctx, w, tw, t):
    L = tw.get("laser")
    if not L or w.t < L["t0"] or len(_live(w)) <= 1:   # off once the winner is decided
        return
    cx, cy, R = tw["arena"]
    R = getattr(w, "R", R)
    ux, uy = math.cos(L["ang"]), math.sin(L["ang"])
    for width, a in ((26, 0.18), (12, 0.45), (4, 1.0)):
        ctx.set_source_rgba(1.0, 0.15 if width > 4 else 0.8, 0.25 if width > 4 else 0.8, a)
        ctx.set_line_width(width)
        ctx.move_to(cx - ux * R, cy - uy * R)
        ctx.line_to(cx + ux * R, cy + uy * R)
        ctx.stroke()
    ctx.set_source_rgb(1.0, 0.3, 0.3)
    ctx.arc(cx, cy, 16 + 3 * math.sin(t * 20), 0, 2 * math.pi)
    ctx.fill()


ITEM_LIFE = 4.5   # s a dropped item stays before it fades


def _items_tick(w, tw, t):
    """Mystery items: dropped at random spots; the first ball to touch one gets a random power.
    HEAL only where the sim has hit points (a real comeback device), otherwise TURBO / REPEL / GROW."""
    cx, cy, R = tw["arena"]
    rng = np.random.default_rng(int(t * 997) + 13 * len(tw["items"]))
    while tw["item_sched"] and t >= tw["item_sched"][0]:
        tw["item_sched"].pop(0)
        rr = getattr(w, "R", R) * 0.45 * math.sqrt(float(rng.uniform(0.15, 1.0)))
        a = float(rng.uniform(0, 2 * math.pi))
        tw["items"].append({"pos": (cx + rr * math.cos(a), cy + rr * math.sin(a)), "t0": t, "taken": None})
        w.events.append((t, "twist", -2, "?"))   # -2: shown at the item itself (twist_fx), not as a banner
    live = _live(w)
    has_hp = any("hp" in b for b in w.balls)
    for it in tw["items"]:
        if it["taken"] is not None or t - it["t0"] > ITEM_LIFE:
            continue
        for b in live:
            p = b["body"].position
            if math.hypot(p.x - it["pos"][0], p.y - it["pos"][1]) < b["r"] + 30:
                kinds = ["TURBO", "REPEL"] + (["HEAL", "HEAL"] if has_hp else ["GROW"])
                k = kinds[int(rng.integers(len(kinds)))]
                it["taken"] = (t, k, b["idx"])
                if k == "TURBO":
                    b["body"].velocity = b["body"].velocity * 1.7
                elif k == "REPEL":
                    for o in live:
                        if o is not b:
                            d = o["body"].position - p
                            o["body"].velocity += d / max(d.length, 1.0) * 700
                elif k == "HEAL":
                    b.setdefault("hp_max", 100.0)
                    b["hp"] = min(b["hp_max"], b["hp"] + 35)
                elif k == "GROW":
                    b["r"] *= 1.2
                    b["shape"].unsafe_set_radius(b["r"])
                w.events.append((t, "twist", b["idx"], f"{b['part']['name']}: {k}!"))
                break


def _arrow(ctx, x0, y0, x1, y1, lw, head):
    ctx.new_path(); ctx.move_to(x0, y0); ctx.line_to(x1, y1); ctx.stroke()
    a = math.atan2(y1 - y0, x1 - x0)
    ctx.new_path(); ctx.move_to(x1 + math.cos(a) * head * 0.6, y1 + math.sin(a) * head * 0.6)
    ctx.line_to(x1 + math.cos(a + 2.4) * head, y1 + math.sin(a + 2.4) * head)
    ctx.line_to(x1 + math.cos(a - 2.4) * head, y1 + math.sin(a - 2.4) * head)
    ctx.close_path(); ctx.fill()


def draw_icon(ctx, key, x, y, size, t=0.0, rgb=(0.45, 1.0, 0.95), alpha=1.0, d=1.0, plate=True):
    """Word-free pictograms for gimmicks (owner 2026-12-10: "文字じゃなくて世界中でわかる視覚的な表現"). size = width.
    Drawn on a dark round plate so they read over any background. Keys: twist keys + TURBO/REPEL/HEAL/GROW/UNJAM."""
    s = size / 2
    ctx.save()
    ctx.translate(x, y)
    if plate:
        ctx.new_path(); ctx.set_source_rgba(0.02, 0.03, 0.08, 0.78 * alpha); ctx.arc(0, 0, s * 1.05, 0, 2 * math.pi); ctx.fill()
        ctx.new_path(); ctx.set_source_rgba(*rgb, alpha); ctx.set_line_width(max(3, s * 0.06))
        ctx.arc(0, 0, s * 1.05, 0, 2 * math.pi); ctx.stroke()
    ctx.set_source_rgba(*rgb, alpha)
    lw = max(3.0, s * 0.11)
    ctx.set_line_width(lw)
    ctx.set_line_cap(1)
    ctx.set_line_join(1)
    w_ = 0.5 * math.sin(t * 10)
    if key in ("wind",):            # three gust lines with curled tails + arrow
        for j, yy in enumerate((-0.38, 0.0, 0.38)):
            L = (0.75 if j != 1 else 0.95) * s
            x0 = -L * d + w_ * 6 * d
            ctx.new_path(); ctx.move_to(x0, yy * s); ctx.line_to(L * 0.55 * d, yy * s); ctx.stroke()
            ctx.new_path(); ctx.arc(L * 0.55 * d, yy * s - 0.14 * s, 0.14 * s, math.pi / 2 if d > 0 else -math.pi / 2,
                                    math.pi / 2 + math.pi * 1.4 if d > 0 else math.pi / 2 + 0.2); ctx.stroke()
        _arrow(ctx, -0.2 * s * d, 0.7 * s, 0.6 * s * d, 0.7 * s, lw * 0.8, s * 0.2)
    elif key == "bouncy":            # ball over a spring, bounce arcs
        h = 0.15 * s * abs(math.sin(t * 8))
        ctx.new_path(); ctx.arc(0, -0.38 * s - h, 0.26 * s, 0, 2 * math.pi); ctx.fill()
        ctx.new_path(); ctx.move_to(-0.35 * s, 0.0)
        for j in range(6):
            ctx.line_to((0.35 if j % 2 == 0 else -0.35) * s, 0.1 * s + j * 0.1 * s)
        ctx.stroke()
        ctx.new_path(); ctx.move_to(-0.5 * s, 0.72 * s); ctx.line_to(0.5 * s, 0.72 * s); ctx.stroke()
    elif key in ("low_gravity", "heavy_end"):   # ball with arrows up (floats) / down (falls hard)
        up = key == "low_gravity"
        ctx.new_path(); ctx.arc(0, (0.35 if up else -0.35) * s, 0.28 * s, 0, 2 * math.pi); ctx.fill()
        for xx in (-0.5, 0.0, 0.5):
            if up:
                _arrow(ctx, xx * s, 0.05 * s - (0 if xx else 0.1 * s), xx * s, -0.55 * s, lw * 0.7, s * 0.18)
            else:
                _arrow(ctx, xx * s, -0.05 * s, xx * s, 0.62 * s, lw * 0.8, s * 0.2)
    elif key in ("tiny", "giant", "GROW"):     # ball with arrows pointing in (shrink) / out (grow)
        big = key != "tiny"
        rr = (0.34 if big else 0.2) * s
        ctx.new_path(); ctx.arc(0, 0, rr, 0, 2 * math.pi); ctx.fill()
        for a in (0.785, 2.356, 3.927, 5.498):
            c, n = math.cos(a), math.sin(a)
            if big:
                _arrow(ctx, c * (rr + 0.08 * s), n * (rr + 0.08 * s), c * 0.78 * s, n * 0.78 * s, lw * 0.7, s * 0.16)
            else:
                _arrow(ctx, c * 0.85 * s, n * 0.85 * s, c * (rr + 0.18 * s), n * (rr + 0.18 * s), lw * 0.7, s * 0.16)
    elif key in ("shockwave", "REPEL"):         # centre dot + expanding rings + outward arrows
        ctx.new_path(); ctx.arc(0, 0, 0.14 * s, 0, 2 * math.pi); ctx.fill()
        for k in (0.38, 0.62):
            ctx.new_path(); ctx.arc(0, 0, k * s * (1 + 0.08 * math.sin(t * 12)), 0, 2 * math.pi); ctx.stroke()
        for a in (0.0, 1.571, 3.142, 4.712):
            _arrow(ctx, math.cos(a) * 0.68 * s, math.sin(a) * 0.68 * s, math.cos(a) * 0.86 * s, math.sin(a) * 0.86 * s,
                   lw * 0.6, s * 0.14)
    elif key == "magnet":                       # U-magnet
        ctx.set_line_width(lw * 2.0)
        ctx.new_path(); ctx.arc(0, 0.0, 0.42 * s, 0, math.pi); ctx.stroke()
        for xx in (-0.42, 0.42):
            ctx.new_path(); ctx.move_to(xx * s, 0.0); ctx.line_to(xx * s, -0.55 * s); ctx.stroke()
        ctx.set_source_rgba(1, 1, 1, alpha)
        for xx in (-0.42, 0.42):
            ctx.new_path(); ctx.move_to(xx * s, -0.42 * s); ctx.line_to(xx * s, -0.6 * s); ctx.stroke()
    elif key == "vortex":                       # spiral
        ctx.new_path()
        for j in range(60):
            a = j * 0.21 + t * 3
            r_ = 0.05 * s + j * 0.012 * s
            (ctx.move_to if j == 0 else ctx.line_to)(math.cos(a) * r_, math.sin(a) * r_)
        ctx.stroke()
    elif key == "items":                        # ? box
        ctx.new_path(); ctx.rectangle(-0.5 * s, -0.5 * s, s, s); ctx.stroke()
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(0.9 * s); e = ctx.text_extents("?")
        ctx.move_to(-e.width / 2 - e.x_bearing, -e.height / 2 - e.y_bearing); ctx.show_text("?")
    elif key == "chaos":                        # lightning bolt
        pts = [(0.15, -0.8), (-0.35, 0.05), (0.0, 0.05), (-0.15, 0.8), (0.4, -0.12), (0.05, -0.12)]
        ctx.new_path()
        for j, (px, py) in enumerate(pts):
            (ctx.move_to if j == 0 else ctx.line_to)(px * s, py * s)
        ctx.close_path(); ctx.fill()
    elif key == "laser":                        # emitter + beam
        ctx.new_path(); ctx.arc(-0.55 * s, 0, 0.16 * s, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgba(1.0, 0.25, 0.3, alpha); ctx.set_line_width(lw * 1.2)
        ctx.new_path(); ctx.move_to(-0.4 * s, 0); ctx.line_to(0.8 * s, 0); ctx.stroke()
        for xx in (0.2, 0.5):
            ctx.new_path(); ctx.move_to(xx * s, -0.25 * s); ctx.line_to(xx * s + 0.1 * s, 0); ctx.line_to(xx * s, 0.25 * s); ctx.stroke()
    elif key in ("swap", "SWAP"):               # two opposite arrows (trade places)
        _arrow(ctx, -0.7 * s, -0.25 * s, 0.7 * s, -0.25 * s, lw * 0.8, s * 0.22)
        _arrow(ctx, 0.7 * s, 0.25 * s, -0.7 * s, 0.25 * s, lw * 0.8, s * 0.22)
    elif key == "bumpers":                      # hexagon with bounce-off arrow
        ctx.new_path()
        for k in range(6):
            (ctx.move_to if k == 0 else ctx.line_to)(0.35 * s * math.cos(math.pi / 3 * k), 0.35 * s * math.sin(math.pi / 3 * k))
        ctx.close_path(); ctx.stroke()
        _arrow(ctx, 0.3 * s, -0.4 * s, 0.75 * s, -0.75 * s, lw * 0.7, s * 0.16)
        _arrow(ctx, -0.75 * s, 0.45 * s, -0.42 * s, 0.25 * s, lw * 0.7, s * 0.16)
    elif key == "spinner":                      # a bar with two curved arrows round it
        ctx.new_path(); ctx.set_line_width(lw * 1.6); ctx.move_to(-0.6 * s, 0.35 * s); ctx.line_to(0.6 * s, -0.35 * s)
        ctx.stroke(); ctx.set_line_width(lw)
        for a0 in (0.2, math.pi + 0.2):
            ctx.new_path(); ctx.arc(0, 0, 0.82 * s, a0, a0 + 1.1); ctx.stroke()
            ex, ey = 0.82 * s * math.cos(a0 + 1.1), 0.82 * s * math.sin(a0 + 1.1)
            ctx.new_path(); ctx.arc(ex, ey, lw * 1.1, 0, 2 * math.pi); ctx.fill()
    elif key == "orbit":                        # two hexagons on a circle
        ctx.new_path(); ctx.arc(0, 0, 0.6 * s, 0, 2 * math.pi); ctx.stroke()
        for sx in (1, -1):
            hx, hy = sx * 0.6 * s * 0.8, sx * -0.6 * s * 0.6
            ctx.new_path()
            for k in range(6):
                (ctx.move_to if k == 0 else ctx.line_to)(hx + 0.28 * s * math.cos(math.pi / 3 * k),
                                                         hy + 0.28 * s * math.sin(math.pi / 3 * k))
            ctx.close_path(); ctx.fill()
    elif key == "rocket":                       # ball with a flame tail behind it (it shoots forward)
        ctx.new_path(); ctx.arc(0.18 * s, -0.18 * s, 0.3 * s, 0, 2 * math.pi); ctx.fill()
        fl = 1 + 0.15 * math.sin(t * 30)
        ctx.set_source_rgba(1.0, 0.55, 0.1, alpha)
        ctx.new_path(); ctx.move_to(-0.05 * s, 0.05 * s); ctx.line_to(-0.75 * s * fl, 0.75 * s * fl)
        ctx.line_to(0.12 * s, 0.22 * s); ctx.close_path(); ctx.fill()
        ctx.new_path(); ctx.move_to(-0.1 * s, -0.12 * s); ctx.line_to(-0.62 * s * fl, 0.2 * s); ctx.line_to(0.0, 0.08 * s)
        ctx.close_path(); ctx.fill()
    elif key == "TURBO":                        # double chevron
        for xx in (-0.3, 0.15):
            ctx.new_path(); ctx.move_to(xx * s, -0.45 * s); ctx.line_to((xx + 0.35) * s, 0); ctx.line_to(xx * s, 0.45 * s); ctx.stroke()
    elif key == "HEAL":                         # plus
        ctx.new_path(); ctx.rectangle(-0.16 * s, -0.55 * s, 0.32 * s, 1.1 * s); ctx.rectangle(-0.55 * s, -0.16 * s, 1.1 * s, 0.32 * s)
        ctx.fill()
    elif key == "CLOSING":                      # ring with arrows pointing inward (the arena shrinks)
        ctx.new_path(); ctx.arc(0, 0, 0.82 * s, 0, 2 * math.pi); ctx.stroke()
        for a in (0.785, 2.356, 3.927, 5.498):
            c, n = math.cos(a), math.sin(a)
            _arrow(ctx, c * 0.7 * s, n * 0.7 * s, c * 0.25 * s, n * 0.25 * s, lw * 0.7, s * 0.17)
    elif key == "SAVE":                         # shield (rescued / protected for a moment)
        ctx.new_path(); ctx.move_to(0, -0.62 * s); ctx.line_to(0.5 * s, -0.42 * s); ctx.line_to(0.46 * s, 0.1 * s)
        ctx.curve_to(0.38 * s, 0.42 * s, 0.15 * s, 0.6 * s, 0, 0.7 * s)
        ctx.curve_to(-0.15 * s, 0.6 * s, -0.38 * s, 0.42 * s, -0.46 * s, 0.1 * s)
        ctx.line_to(-0.5 * s, -0.42 * s); ctx.close_path(); ctx.fill()
        ctx.set_source_rgba(0.02, 0.03, 0.08, alpha)
        _arrow(ctx, 0, 0.35 * s, 0, -0.3 * s, lw * 0.8, s * 0.2)
    elif key == "GO":                           # play triangle (the gate opens, everyone goes)
        ctx.new_path(); ctx.move_to(-0.3 * s, -0.5 * s); ctx.line_to(0.55 * s, 0); ctx.line_to(-0.3 * s, 0.5 * s)
        ctx.close_path(); ctx.fill()
    elif key == "DANGER":                       # exclamation in a triangle (close call)
        ctx.new_path(); ctx.move_to(0, -0.7 * s); ctx.line_to(0.72 * s, 0.55 * s); ctx.line_to(-0.72 * s, 0.55 * s)
        ctx.close_path(); ctx.stroke()
        ctx.new_path(); ctx.rectangle(-0.07 * s, -0.3 * s, 0.14 * s, 0.5 * s); ctx.fill()
        ctx.new_path(); ctx.arc(0, 0.36 * s, 0.08 * s, 0, 2 * math.pi); ctx.fill()
    elif key == "UNJAM":                        # gust from below: up arrows with wavy tails
        for xx in (-0.4, 0.0, 0.4):
            _arrow(ctx, xx * s + w_ * 4, 0.7 * s, xx * s, -0.45 * s, lw * 0.8, s * 0.2)
    elif key == "SPLIT":                        # one ball -> two balls (law_duel)
        ctx.new_path(); ctx.arc(-0.45 * s, 0, 0.24 * s, 0, 2 * math.pi); ctx.fill()
        _arrow(ctx, -0.16 * s, 0, 0.12 * s, -0.28 * s, lw * 0.6, s * 0.13)
        _arrow(ctx, -0.16 * s, 0, 0.12 * s, 0.28 * s, lw * 0.6, s * 0.13)
        for yy in (-0.42, 0.42):
            ctx.new_path(); ctx.arc(0.42 * s, yy * s, 0.2 * s, 0, 2 * math.pi); ctx.fill()
    elif key == "BUILD":                        # a wall of bricks growing (law_duel)
        for (xx, yy) in ((-0.5, 0.25), (0.0, 0.25), (0.5, 0.25), (-0.25, -0.2), (0.25, -0.2)):
            ctx.new_path(); ctx.rectangle((xx - 0.22) * s, (yy - 0.19) * s, 0.44 * s, 0.38 * s); ctx.fill()
        _arrow(ctx, 0, -0.42 * s, 0, -0.72 * s, lw * 0.6, s * 0.13)
    elif key == "X2":                           # two stacked chevrons up = double rate (comeback mark)
        for yy in (0.25, -0.15):
            ctx.new_path(); ctx.move_to(-0.45 * s, (yy + 0.3) * s); ctx.line_to(0, (yy - 0.1) * s)
            ctx.line_to(0.45 * s, (yy + 0.3) * s); ctx.set_line_width(lw * 1.3); ctx.stroke()
    else:
        ctx.new_path(); ctx.arc(0, 0, 0.3 * s, 0, 2 * math.pi); ctx.fill()
    ctx.restore()


def twist_fx(fx, label, y=H / 2, w=None, idx=-1):
    """Announce a twist event. Rule changes (idx -1) get a big centre banner; an item drop (-2) a pop at the item;
    an item pickup (idx = ball) a small label on that ball, so the action in the middle is never covered."""
    tw = getattr(w, "tw", None) if w is not None else None
    if idx == -2 and tw and tw["items"]:
        x, iy = tw["items"][-1]["pos"]
        fx.ring(x, iy, (1.0, 0.82, 0.1), r0=10, r1=120, life=0.4, width=8)
        return
    if idx == -4:   # BUMPERS merge into one MEGA bumper in the centre: no words, a boom where it happens
        if tw and tw["arena"]:
            cx, cy, _ = tw["arena"]
            fx.ring(cx, cy, (0.45, 1.0, 0.95), r0=MEGA_R, r1=MEGA_R + 220, life=0.5, width=12)
            fx.burst(cx, cy, [(1, 1, 1), (0.45, 1.0, 0.95)], n=22, speed=(250, 650), life=(0.25, 0.5),
                     size=(4, 8), gravity=0)
        fx.shake(9, 0.25)
        return
    if idx is not None and idx >= 0 and w is not None and idx < len(w.balls):
        p = w.balls[idx]["body"].position
        power = label.split(":")[-1].strip().rstrip("!")
        fx.icon(power, p.x, p.y - w.balls[idx]["r"] - 70, size=90, rgb=(1.0, 0.85, 0.2), life=1.0)
        fx.ring(p.x, p.y, (1.0, 0.85, 0.2), r0=20, r1=160, life=0.4, width=8)
        fx.shake(6, 0.15)
        return
    # owner 2026-12-10: no explaining words -- a pictogram anyone in the world reads (wind = gust + arrow, ...)
    key = LABEL_KEY.get(label)
    d = -1.0 if label.startswith("<") else 1.0
    if key:
        fx.icon(key, W / 2, y, size=230, life=1.6, d=d)
    else:
        fx.popup(label, W / 2, y, (0.45, 1.0, 0.95), life=1.6, size=78)
    fx.ring(W / 2, y + 10, (0.45, 1.0, 0.95), r0=40, r1=420, life=0.5, width=10)
    fx.shake(10, 0.25)
    if tw and w is not None:   # show WHERE the twist acts, not only its name
        if key == "shockwave" and tw["arena"]:
            cx, cy, R = tw["arena"]
            for k in range(3):
                fx.ring(cx, cy, (0.45, 1.0, 0.95), r0=30 + 60 * k, r1=R + 60 * k, life=0.55 + 0.1 * k, width=14)
        if key in ("shockwave", "chaos"):
            for b in _live(w):
                p = b["body"].position
                v = b["body"].velocity
                vl = max(v.length, 1.0)
                fx.ring(p.x, p.y, (1.0, 0.85, 0.2), r0=b["r"], r1=b["r"] + 90, life=0.35, width=7)
                fx.burst(p.x, p.y, [(1, 1, 1), (1.0, 0.85, 0.2)], n=8, speed=(200, 500), life=(0.2, 0.35),
                         size=(3, 6), gravity=0)
                fx.p.append([p.x, p.y, -v.x / vl * 300, -v.y / vl * 300, 0.0, 0.3, 9, (1, 1, 1), 0.0])


def twist_sound(au, t):
    # every sim plays this at the VIDEO time a twist acts: remember it, so the cold open can show the twist itself
    # (2026-12-13: "gravity switches off" teased a moment before gravity switched off -> 16 % kept watching)
    if hasattr(au, "marks"):
        au.marks.append(round(float(t), 2))
    n = int(SR * 0.35)
    sw = np.sin(2 * np.pi * np.cumsum(np.linspace(220, 1600, n)) / SR).astype(np.float32)
    au.add(t, sw * np.linspace(0.3, 0, n).astype(np.float32))
    au.add(t + 0.12, tone(midi(84), 0.25, 0.22, 10, True))


# Telegraph (owner 2026-12-15: "新しい要素 ... 何が起こってるかわからない"): a twist event that just HAPPENS is noise.
# For TELEGRAPH_S before every timed event, the screen shows what is coming and to whom: its pictogram in the middle
# with a closing countdown ring, plus the targets (the two balls that will SWAP linked by a dashed line, the ball
# that gets the ROCKET glowing, the shockwave charging in the centre). Then the event, then its result
# (twist_fx). Anticipation -> payoff reads on one watch and needs no words.
TELEGRAPH_S = 0.9


def upcoming(w, lead=TELEGRAPH_S):
    """[(event, f)] for timed twist events due within `lead` s; f = 1 -> 0 as the event approaches."""
    tw = getattr(w, "tw", None)
    if not tw or not tw.get("telegraph", True):
        return []
    return [(ev, (ev[0] - w.t) / lead) for ev in tw["sched"]
            if not ev[4] and 0 < ev[0] - w.t <= lead and ev[0] > 1.2 and len(_live(w)) > 1]


def countdown_ring(ctx, x, y, rad, f, rgb=(1.0, 0.85, 0.2), width=9):
    """A ring that closes as f goes 1 -> 0 (the event fires when it is complete)."""
    ctx.new_path(); ctx.set_source_rgba(*rgb, 0.25); ctx.set_line_width(width)
    ctx.arc(x, y, rad, 0, 2 * math.pi); ctx.stroke()
    ctx.new_path(); ctx.set_source_rgba(*rgb, 0.95); ctx.set_line_width(width)
    ctx.arc(x, y, rad, -math.pi / 2, -math.pi / 2 + 2 * math.pi * (1 - f)); ctx.stroke()


def swap_targets(w, n=1):
    tw = w.tw
    cx, cy, _ = tw["arena"]
    order = sorted(_live(w), key=lambda b: (b["body"].position - (cx, cy)).length)
    return [(order[-1 - k], order[k]) for k in range(min(int(n or 1), len(order) // 2))]


def _draw_telegraph(ctx, w, tw, t):
    if not tw["arena"]:
        return
    cx, cy, R = tw["arena"]
    R = getattr(w, "R", R)
    for ev, f in upcoming(w):
        kind, label = ev[1], ev[2]
        key = LABEL_KEY.get(label)
        blink = 0.6 + 0.4 * math.sin(t * 28)
        if kind == "shock":       # energy gathering in the centre: rings falling inward
            for k in range(3):
                rr = R * ((f + k / 3) % 1.0)
                ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.15 + 0.35 * (1 - rr / R)); ctx.set_line_width(8)
                ctx.arc(cx, cy, max(10, rr), 0, 2 * math.pi); ctx.stroke()
        elif kind == "swap":      # who trades places with whom, before it happens
            for a, b in swap_targets(w, ev[3]):
                pa, pb = a["body"].position, b["body"].position
                ctx.save(); ctx.set_dash([18, 14], -t * 120)
                ctx.new_path(); ctx.set_source_rgba(0.75, 0.45, 1.0, 0.85 * blink); ctx.set_line_width(6)
                ctx.move_to(pa.x, pa.y); ctx.line_to(pb.x, pb.y); ctx.stroke(); ctx.restore()
                for q in (a, b):
                    p = q["body"].position
                    countdown_ring(ctx, p.x, p.y, q["r"] + 16, f, (0.75, 0.45, 1.0), 7)
        elif kind == "kick":
            for b in _live(w):
                p = b["body"].position
                ctx.new_path(); ctx.set_source_rgba(1.0, 0.85, 0.2, 0.7 * blink); ctx.set_line_width(5)
                ctx.arc(p.x, p.y, b["r"] + 10 + 14 * f, 0, 2 * math.pi); ctx.stroke()
        if key:                   # the pictogram of what is coming, with its countdown, in the middle
            draw_icon(ctx, key, cx, cy, 120, t, alpha=0.55 + 0.3 * (1 - f))
            countdown_ring(ctx, cx, cy, 78, f)


def draw_twists(ctx, w, t=0.0):
    """Draw twist geometry (bumpers) and a small badge naming the active twists. Arena sims (screen = world)."""
    tw = getattr(w, "tw", None)
    if not tw:
        return
    _draw_telegraph(ctx, w, tw, t)
    _draw_items(ctx, tw, w.t)
    _draw_laser(ctx, w, tw, t)
    _draw_swaps(ctx, tw, w.t)
    _draw_fields(ctx, w, tw)
    for p in tw["pegs"]:
        if p["shape"] is None:
            mt = p.get("merge_t")
            if mt is None or not tw["arena"] or not 0 <= w.t - mt < MERGE_S:
                continue
            f = (w.t - mt) / MERGE_S             # sliding into the centre bumper (the merge is the event)
            f = f * f * (3 - 2 * f)
            cx, cy, _ = tw["arena"]
            x = p["pos"][0] + (cx - p["pos"][0]) * f
            y = p["pos"][1] + (cy - p["pos"][1]) * f
            _hex(ctx, x, y, BUMPER_R * (1 - 0.5 * f), 0.0, t, alpha=1.0 - 0.6 * f)
            continue
        flash = 0.35 * max(0.0, 1.0 - (w.t - p["hit"]) / 0.25)   # owner 12-16: a flash is not needed -> subtle
        _hex(ctx, p["pos"][0], p["pos"][1], p["r"], flash, t)
    for m in tw.get("movers", ()):
        _draw_mover(ctx, tw, m, w.t)


def _hex(ctx, x, y, r, flash, t, alpha=1.0):
    """A hexagonal bumper: must not look like a participant disc."""
    pulse = 0.5 + 0.5 * math.sin(t * 8)
    hexa = [(x + r * math.cos(math.pi / 3 * k), y + r * math.sin(math.pi / 3 * k)) for k in range(6)]
    ctx.new_path()
    for k, q in enumerate(hexa):
        (ctx.move_to if k == 0 else ctx.line_to)(*q)
    ctx.close_path()
    ctx.set_source_rgba(0.08 + 0.85 * flash, 0.12 + 0.85 * flash, 0.18 + 0.8 * flash, alpha)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.45, 1.0, 0.95, (0.6 + 0.4 * pulse) * alpha)
    ctx.set_line_width(9 + 8 * flash)
    ctx.stroke()
    ctx.new_path()
    ctx.set_source_rgba(0.45, 1.0, 0.95, 0.9 * alpha)
    ctx.arc(x, y, 7 + 0.1 * r, 0, 2 * math.pi)
    ctx.fill()


def _draw_mover(ctx, tw, m, t):
    """SPINNER: a solid striped bar with a hub (stripes make the turning obvious). ORBIT: two hexagonal bumpers on a
    faint arm, with a short motion arc behind each."""
    cx, cy, _ = tw["arena"]
    ang = m["body"].angle
    ux, uy = math.cos(ang), math.sin(ang)
    L = m["L"]
    if m["kind"] == "bar":
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(ang)
        ctx.new_path(); ctx.set_line_cap(1)
        ctx.set_source_rgba(1.0, 0.62, 0.15, 1.0); ctx.set_line_width(2 * SPINNER_W + 8)
        ctx.move_to(-L, 0); ctx.line_to(L, 0); ctx.stroke()
        ctx.new_path(); ctx.set_source_rgb(0.12, 0.08, 0.04); ctx.set_line_width(2 * SPINNER_W - 6)
        ctx.move_to(-L, 0); ctx.line_to(L, 0); ctx.stroke()
        ctx.set_source_rgba(1.0, 0.62, 0.15, 0.9); ctx.set_line_width(2 * SPINNER_W - 10)
        ctx.set_line_cap(0); ctx.set_dash([22, 22], 0)
        ctx.new_path(); ctx.move_to(-L + 10, 0); ctx.line_to(L - 10, 0); ctx.stroke()
        ctx.set_dash([])
        ctx.new_path(); ctx.set_source_rgb(1.0, 0.62, 0.15); ctx.arc(0, 0, SPINNER_W + 12, 0, 2 * math.pi); ctx.fill()
        ctx.new_path(); ctx.set_source_rgb(0.12, 0.08, 0.04); ctx.arc(0, 0, 9, 0, 2 * math.pi); ctx.fill()
        ctx.restore()
        # motion smear at both tips (shows the direction and the speed)
        sgn = 1 if m["body"].angular_velocity >= 0 else -1
        sweep = min(0.9, 0.18 * abs(m["body"].angular_velocity))
        for s_ in (0, math.pi):
            ctx.new_path(); ctx.set_source_rgba(1.0, 0.62, 0.15, 0.28); ctx.set_line_width(14)
            a1 = ang + s_
            ctx.arc(cx, cy, L, a1 - sgn * sweep if sgn > 0 else a1, a1 if sgn > 0 else a1 + sweep)
            ctx.stroke()
        return
    ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.18); ctx.set_line_width(6)
    ctx.arc(cx, cy, L, 0, 2 * math.pi); ctx.stroke()
    ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.35); ctx.set_line_width(5)
    ctx.move_to(cx - L * ux, cy - L * uy); ctx.line_to(cx + L * ux, cy + L * uy); ctx.stroke()
    sgn = 1 if m["body"].angular_velocity >= 0 else -1
    for s_ in (1, -1):
        x, y = cx + s_ * L * ux, cy + s_ * L * uy
        a0 = ang + (0 if s_ > 0 else math.pi)
        ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.3); ctx.set_line_width(2 * ORBIT_R * 0.7)
        sweep = min(0.6, 0.2 * abs(m["body"].angular_velocity))
        ctx.arc(cx, cy, L, a0 - sweep, a0) if sgn > 0 else ctx.arc(cx, cy, L, a0, a0 + sweep)
        ctx.stroke()
        _hex(ctx, x, y, ORBIT_R, 0.0, t)


def _draw_swaps(ctx, tw, t):
    """EDGE SWAP: a glowing arc between the two traded spots, fading over 0.7 s (shows WHO moved WHERE)."""
    for (t0, a, b) in tw.get("swaps", ()):
        age = t - t0
        if age < 0 or age > 0.7:
            continue
        al = 1.0 - age / 0.7
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        dx, dy = b[0] - a[0], b[1] - a[1]
        qx, qy = mx - dy * 0.25, my + dx * 0.25      # bend the link so it reads as a jump, not a wall
        for width, aa in ((22, 0.2), (9, 0.55), (3, 1.0)):
            ctx.new_path(); ctx.set_source_rgba(0.75, 0.45, 1.0, aa * al); ctx.set_line_width(width)
            ctx.move_to(*a); ctx.curve_to(qx, qy, qx, qy, *b); ctx.stroke()
        for x, y in (a, b):
            ctx.new_path(); ctx.set_source_rgba(0.75, 0.45, 1.0, 0.8 * al)
            ctx.set_line_width(6); ctx.arc(x, y, 40 + 60 * age, 0, 2 * math.pi); ctx.stroke()


def _draw_fields(ctx, w, tw):
    """Magnet: rings flowing into the centre. Vortex: spinning arrows. Visible for as long as the force acts."""
    if not tw["arena"] or len(_live(w)) <= 1:
        return
    cx, cy, R = tw["arena"]
    R = getattr(w, "R", R)
    t = w.t
    if tw["pull"] and t >= tw["pull"][0]:
        for k in range(4):
            f = 1 - ((t * 0.9 + k / 4) % 1)
            ctx.new_path(); ctx.set_source_rgba(1.0, 0.35, 0.9, 0.35 * (1 - f) + 0.1)
            ctx.set_line_width(6); ctx.arc(cx, cy, 40 + f * (R - 40), 0, 2 * math.pi); ctx.stroke()
        ctx.new_path(); ctx.set_source_rgba(1.0, 0.35, 0.9, 0.9); ctx.arc(cx, cy, 22 + 4 * math.sin(t * 14), 0, 2 * math.pi); ctx.fill()
    if tw["swirl"] and t >= tw["swirl"][0]:
        k2 = 2.0 if t >= tw["swirl"][2] else 1.0
        for j in range(6):
            a0 = t * 1.6 * k2 + j * math.pi / 3
            rr = R * (0.45 + 0.25 * (j % 2))
            ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.35); ctx.set_line_width(7)
            ctx.arc(cx, cy, rr, a0, a0 + 0.7); ctx.stroke()
            hx, hy = cx + rr * math.cos(a0 + 0.7), cy + rr * math.sin(a0 + 0.7)
            ux, uy = -math.sin(a0 + 0.7), math.cos(a0 + 0.7)
            nx, ny = math.cos(a0 + 0.7), math.sin(a0 + 0.7)
            ctx.new_path(); ctx.move_to(hx + ux * 22, hy + uy * 22)
            ctx.line_to(hx + nx * 14, hy + ny * 14); ctx.line_to(hx - nx * 14, hy - ny * 14); ctx.close_path()
            ctx.set_source_rgba(0.45, 1.0, 0.95, 0.55); ctx.fill()


def _draw_items(ctx, tw, t):
    for it in tw["items"]:
        age = t - it["t0"]
        if it["taken"] is not None or age > ITEM_LIFE or age < 0:
            continue
        x, y = it["pos"]
        pop = min(1.0, age / 0.25)
        fade = 1.0 if age < ITEM_LIFE - 0.8 else max(0.0, (ITEM_LIFE - age) / 0.8)
        s = 30 * pop * (1 + 0.08 * math.sin(t * 10))
        ctx.save()
        ctx.translate(x, y)
        ctx.rotate(t * 2.5)
        ctx.new_path()
        ctx.rectangle(-s, -s, 2 * s, 2 * s)
        ctx.set_source_rgba(1.0, 0.82, 0.1, 0.95 * fade)
        ctx.fill_preserve()
        ctx.set_source_rgba(1, 1, 1, fade)
        ctx.set_line_width(5)
        ctx.stroke()
        ctx.restore()
        text(ctx, "?", x, y + 2, 40 * pop, (0.15, 0.1, 0.0), alpha=fade)


def twist_badge(ctx, w, y=1800):
    tw = getattr(w, "tw", None)
    if tw:
        text(ctx, " + ".join(TWISTS[k]["name"] for k in tw["keys"]), W / 2, y, 34, (0.45, 1.0, 0.95))


# ------------------------------------------------------------------ anti-stall (every format)
UNJAM_LABEL = "AIR BLAST!"


class Unjam:
    """Owner 2026-12-10: "詰まって動きない時間が多い ... 詰まったら外力". No participant may sit still: a ball that has moved
    less than `px` for `still_s` seconds gets a visible external push (an AIR BLAST from below), and every stuck ball
    of the same jam is blasted at once so arches/wedges break. Deterministic (fixed rng), runs at the physics step,
    so prepare()/sanity()/render see the same race. Emits (t, "unjam", idx, UNJAM_LABEL) events: show them with
    unjam_fx() + unjam_sound(). mode "course" = gravity race (pop up + towards the middle, gravity does the rest);
    "arena" = closed zero-g arena (push towards the centre, +/- 50 deg)."""

    def __init__(self, mode="course", still_s=0.45, px=16.0, v=820.0, arena=None, seed=0, start=0.8):
        self.mode, self.still_s, self.px, self.v, self.arena, self.start = mode, still_s, px, v, arena, start
        self.rng = np.random.default_rng(seed + 4242)
        self.anchor = {}
        self.kicks = []          # (t, idx)
        self._next = 0.0

    def tick(self, w, balls=None, exempt=None):
        t = w.t
        if t < self._next:
            return
        self._next = t + 0.05
        stuck = []
        for b in (balls if balls is not None else _live(w)):
            p = b["body"].position
            a = self.anchor.get(b["idx"])
            if a is None or math.hypot(p.x - a[0], p.y - a[1]) > self.px or (exempt and exempt(b)):
                self.anchor[b["idx"]] = (p.x, p.y, t)
                continue
            if t - a[2] >= self.still_s and t >= self.start:
                stuck.append(b)
        for b in stuck:
            body = b["body"]
            p = body.position
            if self.mode == "arena" and self.arena:
                cx, cy = self.arena[0], self.arena[1]
                base = math.atan2(cy - p.y, cx - p.x) + float(self.rng.uniform(-0.9, 0.9))
                body.velocity = (self.v * math.cos(base), self.v * math.sin(base))
            else:
                mid = (w.bounds[0] + w.bounds[2]) / 2
                side = 1.0 if p.x < mid else -1.0
                body.velocity = (side * float(self.rng.uniform(180, 420)), -float(self.rng.uniform(0.55, 0.8)) * self.v)
            body.angular_velocity = float(self.rng.uniform(-12, 12))
            self.anchor[b["idx"]] = (p.x, p.y, t)
            self.kicks.append((t, b["idx"]))
            w.events.append((t, "unjam", b["idx"], UNJAM_LABEL))


def unjam_fx(fx, x, y, r, show_text=True):
    """Low-key air puff from below (owner 2026-12-10: the anti-stall push needs no big effect): a few streaks."""
    for _ in range(8):
        a = -math.pi / 2 + float(fx.rng.uniform(-0.35, 0.35))
        v = float(fx.rng.uniform(400, 800))
        fx.p.append([x + float(fx.rng.uniform(-r, r)), y + r + 20, v * math.cos(a), v * math.sin(a), 0.0,
                     float(fx.rng.uniform(0.15, 0.3)), float(fx.rng.uniform(2, 4)), (0.85, 0.95, 1.0), 0.0])


def unjam_sound(au, t):
    n = int(SR * 0.28)
    noise = np.random.default_rng(int(t * 1000)).uniform(-1, 1, n).astype(np.float32)
    env = (np.linspace(0, 1, n) ** 0.3 * np.linspace(1, 0, n) ** 2).astype(np.float32)
    sw = np.sin(2 * np.pi * np.cumsum(np.linspace(500, 1500, n)) / SR).astype(np.float32)
    au.add(t, noise * env * 0.12 + sw * env * 0.04)


# ------------------------------------------------------------------ quality checks
# Owner 2026-12-12: "何も起きない時間4秒も長い". Battle formats: after QUIET_LUNGE seconds without a hit, every token
# lunges at its nearest rival (same speed, new direction): a real, visible rule (dash streaks + whoosh), the same for
# everyone, so hits come back within ~1 s and no stretch is just spinning in place.
QUIET_LUNGE = 1.3


def lunge_tick(w, last_hit, st, rng=None):
    """Call once per physics tick. st = dict kept by the sim ({"lunge": t of the last lunge}). Returns True when fired."""
    alive = _live(w)
    t = w.t
    if len(alive) < 2 or t < 1.0 or t - max(last_hit, st.get("lunge", -9.0)) < QUIET_LUNGE:
        return False
    st["lunge"] = t
    for b in alive:
        p = b["body"].position
        o = min((c for c in alive if c is not b), key=lambda c: (c["body"].position - p).length)
        d = o["body"].position - p
        a = math.atan2(d.y, d.x) + (float(rng.uniform(-0.15, 0.15)) if rng is not None else 0.0)
        sp = max(b["body"].velocity.length, 300.0)
        b["body"].velocity = (sp * math.cos(a), sp * math.sin(a))
    w.events.append((t, "lunge", -1, 1.0))
    return True


def lunge_fx(fx, w):
    """Dash streaks behind every token + a quick white ring: you see everyone turn and charge."""
    for b in _live(w):
        p, v = b["body"].position, b["body"].velocity
        vl = max(v.length, 1.0)
        ux, uy = v.x / vl, v.y / vl
        fx.ring(p.x, p.y, (1.0, 1.0, 1.0), r0=b["r"], r1=b["r"] + 60, life=0.25, width=6)
        for k in range(6):
            off = float(fx.rng.uniform(-0.6, 0.6)) * b["r"]
            fx.p.append([p.x - ux * b["r"] * 1.2 - uy * off, p.y - uy * b["r"] * 1.2 + ux * off,
                         -ux * float(fx.rng.uniform(500, 900)), -uy * float(fx.rng.uniform(500, 900)), 0.0,
                         float(fx.rng.uniform(0.15, 0.28)), float(fx.rng.uniform(3, 6)), (1.0, 0.9, 0.5), 0.0])
    fx.shake(5, 0.12)


def lunge_sound(au, t):
    n = int(SR * 0.22)
    sw = np.sin(2 * np.pi * np.cumsum(np.linspace(300, 1100, n)) / SR).astype(np.float32)
    noise = np.random.default_rng(int(t * 997)).uniform(-1, 1, n).astype(np.float32)
    env = (np.linspace(0, 1, n) ** 0.4 * np.linspace(1, 0, n) ** 1.5).astype(np.float32)
    au.add(t, (sw * 0.10 + noise * 0.08) * env)


def _seg_cross(p0, p1, a, b):
    """Does the move p0->p1 cross segment a-b (2D proper intersection)?"""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2 = orient(a, b, p0), orient(a, b, p1)
    o3, o4 = orient(p0, p1, a), orient(p0, p1, b)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


class WorldMonitor:
    """Call .check(world) after every frame. .report() -> dict with ok flag and problems."""

    def __init__(self, vmax=6000, stuck_secs=6.0, stuck_px=25):
        self.prev = {}
        self.problems = []
        self.vmax = vmax
        self.stuck_secs, self.stuck_px = stuck_secs, stuck_px
        self.anchor = {}
        self.max_speed = 0.0
        self.offcam = 0
        self.frames = 0

    def _flag(self, msg):
        if len(self.problems) < 30:
            self.problems.append(msg)

    def check(self, world, camera=None, leader=None):
        self.frames += 1
        xmin, ymin, xmax, ymax = world.bounds
        for b in world.balls:
            if b["done"]:
                continue
            p = b["body"].position
            v = b["body"].velocity
            if not (math.isfinite(p.x) and math.isfinite(p.y)):
                self._flag(f"t={world.t:.2f} {b['part']['name']}: NaN position")
                continue
            sp = v.length
            self.max_speed = max(self.max_speed, sp)
            if sp > self.vmax:
                self._flag(f"t={world.t:.2f} {b['part']['name']}: speed {sp:.0f} > {self.vmax}")
            if not (xmin - 5 <= p.x <= xmax + 5 and ymin - 400 <= p.y <= ymax + 5):
                self._flag(f"t={world.t:.2f} {b['part']['name']}: left the world at ({p.x:.0f},{p.y:.0f})")
            q = self.prev.get(b["idx"])
            if q is not None:
                for (a, c, _) in world.statics:
                    if _seg_cross(q, (p.x, p.y), a, c):
                        self._flag(f"t={world.t:.2f} {b['part']['name']}: tunneled through wall {a}-{c}")
                        break
            self.prev[b["idx"]] = (p.x, p.y)
            an = self.anchor.get(b["idx"])
            if an is None or math.hypot(p.x - an[0], p.y - an[1]) > self.stuck_px:
                self.anchor[b["idx"]] = (p.x, p.y, world.t)
            elif world.t - an[2] > self.stuck_secs:
                self._flag(f"t={world.t:.2f} {b['part']['name']}: stuck for {self.stuck_secs}s at ({p.x:.0f},{p.y:.0f})")
                self.anchor[b["idx"]] = (p.x, p.y, world.t)
        if camera is not None and leader is not None:
            if not camera.visible(leader["body"].position, margin=-20):
                self.offcam += 1
                if self.offcam == FPS:  # leader off-screen for 1 s
                    self._flag(f"t={world.t:.2f} leader {leader['part']['name']} off camera for 1s")

    def report(self, finished=True):
        if not finished:
            self._flag("did not finish before the time limit")
        return {"ok": not self.problems, "problems": self.problems, "max_speed": round(self.max_speed)}


# ------------------------------------------------------------------ camera
class Camera:
    def __init__(self, world_w=W, y=0.0, scale=1.0):
        self.y = y
        self.scale = scale
        self.world_w = world_w

    def follow(self, target_y, dt, lead=0.35, stiffness=4.0):
        goal = target_y - H * lead / self.scale
        self.y += (goal - self.y) * min(1.0, stiffness * dt)

    def apply(self, ctx):
        """Caller owns save()/restore() around this (a hidden save() leaks the transform into the next frame)."""
        ctx.scale(self.scale, self.scale)
        ctx.translate(0, -self.y)

    def visible(self, p, margin=0):
        y0, y1 = self.y + margin, self.y + H / self.scale - margin
        return y0 <= p[1] <= y1


# ------------------------------------------------------------------ drawing
def text(ctx, s, x, y, size, rgb=(1, 1, 1), bold=True, alpha=1.0, anchor="c"):
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    e = ctx.text_extents(s)
    try:
        fw = ctx.get_target().get_width() or W
    except Exception:  # noqa: BLE001
        fw = W
    if anchor == "c" and e.width > fw * 0.94:   # never run off the frame (long hook/sub lines): shrink to fit
        ctx.set_font_size(size * fw * 0.94 / e.width)
        e = ctx.text_extents(s)
    ctx.new_path()
    xx = x - e.width / 2 - e.x_bearing if anchor == "c" else x
    ctx.move_to(xx, y)
    ctx.set_source_rgba(*rgb, alpha)
    ctx.show_text(s)
    ctx.new_path()
    if alpha >= 0.5 and s.strip():   # layout audit (owner 2026-12-14): texts that collide or run off the frame
        try:
            x0, y0 = ctx.user_to_device(xx + e.x_bearing, y + e.y_bearing)
            x1, y1 = ctx.user_to_device(xx + e.x_bearing + e.width, y + e.y_bearing + e.height)
            _AUDIT["texts"].append((s, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ highlight moments + layout audit
# Owner 2026-12-14: the cold open must show a moment anyone reads at a glance (the bomb changing hands, a sword
# landing, someone getting knocked out). Sims call moment() where such a thing happens; VideoWriter writes them to
# <out>.moments.json and pipeline/coldopen.py builds the teaser around the best one (slow motion + a target ring).
MOMENTS = []
WEIGHTS = {"ko": 3.0, "save": 2.6, "pass": 1.6, "hit": 1.2, "lead": 1.4, "twist": 1.5, "escape": 1.8, "close": 2.0}


def moment(kind, x, y, weight=None, ctx=None):
    """Record a highlight at the frame being drawn. x, y in drawing coordinates (pass ctx when a camera transform
    is active, so they are converted to screen pixels)."""
    if ctx is not None:
        try:
            x, y = ctx.user_to_device(x, y)
        except Exception:  # noqa: BLE001
            pass
    MOMENTS.append({"t": round(FRAME / FPS, 3), "kind": kind, "x": round(float(x) / W, 3), "y": round(float(y) / H, 3),
                    "w": round(float(WEIGHTS.get(kind, 1.0) if weight is None else weight), 2)})


# Owner 2026-12-14 ("12/13 の青vsオレンジみたいな崩れはそっちでチェックして"): every frame is audited for layout faults a
# viewer notices at once: two different texts drawn over each other, text running off the picture, text sitting on
# top of a token for a long time. VideoWriter.finish() stores the summary in LAST_AUDIT; produce.gate() rejects it.
_AUDIT = {"texts": [], "discs": []}
AUDIT_LIMITS = {"text_overlap": 0.25, "text_offscreen": 0.25, "text_on_token": 1.0}   # longest run in seconds


def _audit_frame(state, fw, fh):
    texts, discs = _AUDIT["texts"], _AUDIT["discs"]
    found = {}
    for i, (s1, a0, b0, a1, b1) in enumerate(texts):
        if a0 < -4 or a1 > fw + 4 or b0 < -4 or b1 > fh + 4:
            found.setdefault("text_offscreen", s1)
        for (s2, c0, d0, c1, d1) in texts[i + 1:]:
            if s1 == s2:   # drop shadow / outline of the same string
                continue
            iw, ih = min(a1, c1) - max(a0, c0), min(b1, d1) - max(b0, d0)
            if iw > 0 and ih > 0:
                small = min((a1 - a0) * (b1 - b0), (c1 - c0) * (d1 - d0))
                if small > 0 and iw * ih > 0.2 * small:
                    found.setdefault("text_overlap", f"{s1} / {s2}")
        for (x, y, r) in discs:
            if r >= 18 and a0 + 0.2 * r <= x <= a1 - 0.2 * r and b0 + 0.2 * r <= y <= b1 - 0.2 * r:
                found.setdefault("text_on_token", s1)
    for k in AUDIT_LIMITS:
        run = state["run"].get(k, 0) + 1 if k in found else 0
        state["run"][k] = run
        if run > state["max"].get(k, (0, ""))[0]:
            state["max"][k] = (run, found[k], round(FRAME / FPS, 2))
    _AUDIT["texts"], _AUDIT["discs"] = [], []


def audit_problems(audit):
    """Layout faults whose longest run is over the limit -> list of strings (empty = fine)."""
    out = []
    for k, lim in AUDIT_LIMITS.items():
        v = (audit or {}).get(k)
        if v and v["seconds"] > lim:
            out.append(f"layout: {k} for {v['seconds']}s at t={v['at']} ({v['what']})")
    return out


FRAME = 0          # index of the frame being drawn (VideoWriter.write advances it); lets overlays animate
_CTA = {"s": None, "f0": 0, "last": -9, "pending": None}


def _pill(ctx, x, yc, w, h, grow=0.0):
    r = h / 2
    ctx.new_path()
    ctx.arc(x + r, yc, r + grow, math.pi / 2, 3 * math.pi / 2)
    ctx.arc(x + w - r, yc, r + grow, -math.pi / 2, math.pi / 2)
    ctx.close_path()


def thumbs_up(ctx, x, y, s, rgb=(1, 1, 1)):
    """Generic thumbs-up pictogram (no platform logo) centred at x, y, about s px tall."""
    ctx.save()
    ctx.translate(x, y)
    ctx.set_source_rgb(*rgb)
    u = s / 10.0
    ctx.new_path()
    ctx.rectangle(-5 * u, -0.5 * u, 2.4 * u, 5.5 * u)               # cuff
    ctx.fill()
    ctx.new_path()                                                  # hand: palm + thumb in one outline
    ctx.move_to(-2 * u, -0.5 * u)
    ctx.line_to(0.2 * u, -2.8 * u)
    ctx.curve_to(0.6 * u, -4.6 * u, 0.9 * u, -5.4 * u, 1.8 * u, -5.0 * u)
    ctx.curve_to(2.8 * u, -4.6 * u, 2.4 * u, -2.6 * u, 1.9 * u, -1.2 * u)
    ctx.line_to(4.3 * u, -1.2 * u)
    ctx.curve_to(5.4 * u, -1.2 * u, 5.4 * u, 0.4 * u, 4.6 * u, 0.6 * u)
    ctx.curve_to(5.3 * u, 1.0 * u, 5.1 * u, 2.2 * u, 4.3 * u, 2.4 * u)
    ctx.curve_to(4.8 * u, 2.9 * u, 4.5 * u, 4.0 * u, 3.6 * u, 4.1 * u)
    ctx.curve_to(3.9 * u, 4.6 * u, 3.5 * u, 5.0 * u, 2.8 * u, 5.0 * u)
    ctx.line_to(-2 * u, 5.0 * u)
    ctx.close_path()
    ctx.fill()
    ctx.restore()
    ctx.new_path()


CTA_Y = H * 0.45      # owner 2026-12-14: the buttons go in the middle of the picture
CTA_SIZE = 60
CTA_ON = True         # autopilot lever end_cta (spec.end_cta = false -> no end screen); set by produce per render
BLUR_PX = 9           # owner 2026-12-14 (2nd): not a mosaic, a light blur; the scene stays recognisable underneath


OUTRO_SHORT = {"hold": 1.1, "text_at": 0.2, "cta_at": 0.25}   # outro_ab "short" arm (2026-12-14)
CTA_TIMES = {"like": 0.55, "sub": 1.15}                          # tap times after the buttons appear


def outro(spec, hold, text_at, cta_at):
    """(hold, text_at, cta_at) after the win. Retention data 2026-12-14 (results/latest.json, 20 Shorts): the curve
    falls hardest right after the winner is known (e.g. 0.70 -> 0.34 in the last 15 %), and the only two Shorts that
    looped (avp 108 / 129 %) kept viewers to the end. produce.outro_ab gives half the renders spec["outro"]="short":
    the same ending (WINS!, LIKE/SUBSCRIBE, league table) but ~1 s shorter, so the loop comes before the swipe."""
    if spec.get("outro") == "short":   # both taps still happen, just quicker (LIKE 0.2 s, SUBSCRIBE 0.5 s)
        CTA_TIMES.update(like=0.2, sub=0.5)
        return OUTRO_SHORT["hold"], OUTRO_SHORT["text_at"], OUTRO_SHORT["cta_at"]
    CTA_TIMES.update(like=0.55, sub=1.15)
    return hold, text_at, cta_at


def cta(ctx, s, y=None, size=None):
    """End call-to-action. Owner 2026-12-12: only LIKE + SUBSCRIBE, animated. Owner 2026-12-14: once the match is
    over the picture behind turns into a light blur (dimmed; was a mosaic until the owner's 2nd note that day) and the two buttons sit big in the middle, so the eye
    has nowhere else to go; league videos show the standings card after it.
    Sims call this every frame of the ending (any y/size they pass is ignored); VideoWriter.write() draws it last,
    on top of everything that frame, so no HUD text ends up over the buttons. `s` only switches it on ("" = off)."""
    if not s or not CTA_ON:
        return
    _CTA["pending"] = s


def end_screen(ctx, surf):
    """Blur + dim the finished frame, then the two buttons in the centre (called by VideoWriter.write).
    Blur = downscale with a good filter, then upscale bilinear (smooth, no blocks)."""
    s = _CTA.get("pending")
    if _CTA["s"] != s or FRAME - _CTA["last"] > 2:
        _CTA.update(s=s, f0=FRAME)
    age = (FRAME - _CTA["f0"]) / FPS
    a = min(1.0, age / 0.22)
    fw, fh = surf.get_width(), surf.get_height()
    k = BLUR_PX
    small = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, fw // k), max(1, fh // k))
    c2 = cairo.Context(small)
    c2.scale(1 / k, 1 / k)
    c2.set_source_surface(surf, 0, 0)
    c2.get_source().set_filter(cairo.FILTER_GOOD)
    c2.paint()
    small.flush()
    ctx.save()
    ctx.identity_matrix()
    ctx.scale(fw / small.get_width(), fh / small.get_height())
    ctx.set_source_surface(small, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
    ctx.get_source().set_extend(cairo.EXTEND_PAD)
    ctx.paint_with_alpha(0.25 + 0.75 * a)
    ctx.identity_matrix()
    ctx.set_source_rgba(0.02, 0.03, 0.07, 0.38 * a)
    ctx.paint()
    ctx.restore()
    _cta_buttons(ctx, s, CTA_Y, CTA_SIZE)


def _cta_buttons(ctx, s, y=130, size=48):
    """The two animated buttons: they pop in, a tap ripple presses LIKE (it lights up blue with a thumb pop), then
    SUBSCRIBE (flash + ring), then both keep pulsing, with a shine sweep on SUBSCRIBE. Driven by FRAME."""
    if not s:
        return
    if _CTA["s"] != s or FRAME - _CTA["last"] > 2:
        _CTA.update(s=s, f0=FRAME)
    _CTA["last"] = FRAME
    age = (FRAME - _CTA["f0"]) / FPS
    if age < 0.3:   # pop: 0 -> 1.15 -> 1
        k = age / 0.3
        sc = 1.15 * math.sin(k * math.pi / 2) if k < 0.7 else 1.15 - 0.15 * (k - 0.7) / 0.3
    else:
        sc = 1.0 + 0.04 * math.sin(2 * math.pi * 1.6 * (age - 0.3))
    sc = max(sc, 0.05)
    T_LIKE, T_SUB = CTA_TIMES["like"], CTA_TIMES["sub"]
    h = size * 1.9
    wl, ws, gap = size * 5.2, size * 9.0, size * 0.5
    total = wl + gap + ws
    ctx.save()
    ctx.translate(W / 2, y)
    ctx.scale(sc, sc)
    xl, xs = -total / 2, -total / 2 + wl + gap
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    # LIKE
    liked = age >= T_LIKE
    lp = 1.0 + (0.12 * math.sin(min(1, (age - T_LIKE) / 0.25) * math.pi) if liked and age < T_LIKE + 0.25 else 0)
    ctx.save()
    ctx.translate(xl + wl / 2, 0)
    ctx.scale(lp, lp)
    _pill(ctx, -wl / 2, 0, wl, h, 6)
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()
    _pill(ctx, -wl / 2, 0, wl, h)
    ctx.set_source_rgb(*((0.16, 0.45, 1.0) if liked else (0.13, 0.13, 0.16)))
    ctx.fill()
    tp = 1.0 + (0.45 * math.sin(min(1, (age - T_LIKE) / 0.3) * math.pi) if liked and age < T_LIKE + 0.3 else 0)
    thumbs_up(ctx, -wl / 2 + h * 0.62, -size * 0.05, size * 1.0 * tp)
    ctx.set_font_size(size)
    e = ctx.text_extents("LIKE")
    ctx.move_to(-wl / 2 + h * 1.12 + (wl - h * 1.12 - h * 0.35 - e.width) / 2 - e.x_bearing, size * 0.36)
    ctx.set_source_rgb(1, 1, 1)
    ctx.show_text("LIKE")
    ctx.new_path()
    ctx.restore()
    # SUBSCRIBE
    subbed = age >= T_SUB
    sp = 1.0 + (0.12 * math.sin(min(1, (age - T_SUB) / 0.25) * math.pi) if subbed and age < T_SUB + 0.25 else 0)
    ctx.save()
    ctx.translate(xs + ws / 2, 0)
    ctx.scale(sp, sp)
    _pill(ctx, -ws / 2, 0, ws, h, 6)
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()
    _pill(ctx, -ws / 2, 0, ws, h)
    ctx.set_source_rgb(0.9, 0.1, 0.12)
    ctx.fill_preserve()
    ctx.save()
    ctx.clip()
    sx = -ws / 2 - 120 + ((age * 1.4) % 1.6) / 1.2 * (ws + 240)   # shine sweep
    ctx.new_path()
    ctx.move_to(sx, -h); ctx.line_to(sx + 60, -h); ctx.line_to(sx + 20, h); ctx.line_to(sx - 40, h)
    ctx.close_path()
    ctx.set_source_rgba(1, 1, 1, 0.28)
    ctx.fill()
    if subbed and age < T_SUB + 0.2:   # press flash
        ctx.set_source_rgba(1, 1, 1, 0.6 * (1 - (age - T_SUB) / 0.2))
        ctx.paint()
    ctx.restore()
    ctx.set_font_size(size)
    e = ctx.text_extents("SUBSCRIBE")
    fs = size * min(1.0, (ws - h * 0.7) / e.width)
    ctx.set_font_size(fs)
    e = ctx.text_extents("SUBSCRIBE")
    ctx.move_to(-e.width / 2 - e.x_bearing, fs * 0.36)
    ctx.set_source_rgb(1, 1, 1)
    ctx.show_text("SUBSCRIBE")
    ctx.new_path()
    ctx.restore()
    # tap ripple: a finger-dot travels to LIKE, taps, moves to SUBSCRIBE, taps
    for tt, cx_ in ((T_LIKE, xl + wl * 0.35), (T_SUB, xs + ws * 0.6)):
        dtp = age - tt
        if -0.25 <= dtp < 0.45:
            if dtp < 0:
                al = 1 + dtp / 0.25
                ctx.new_path()
                ctx.arc(cx_ + 30, h * 0.55 - dtp * 160, 16, 0, 2 * math.pi)
                ctx.set_source_rgba(1, 1, 1, 0.9 * al)
                ctx.fill()
            else:
                k = dtp / 0.45
                ctx.new_path()
                ctx.arc(cx_ + 30, h * 0.55, 16 + 70 * k, 0, 2 * math.pi)
                ctx.set_source_rgba(1, 1, 1, 0.8 * (1 - k))
                ctx.set_line_width(8 * (1 - k) + 2)
                ctx.stroke()
                ctx.arc(cx_ + 30, h * 0.55, 16, 0, 2 * math.pi)
                ctx.set_source_rgba(1, 1, 1, 0.9 * (1 - k))
                ctx.fill()
    ctx.new_path()
    ctx.restore()


MEDAL = [(1.0, 0.84, 0.2), (0.82, 0.86, 0.92), (0.85, 0.55, 0.3)]


def finish_slots(ctx, finished, n, y=410, ages=None, last=None):
    """Numbered finish slots for race formats (owner 2026-12-18: "順位とかわからんのに順位表が動いてる"): one empty
    circle per place with its number; a flag drops into the next slot the moment it finishes (pop), the one left
    inside goes into the last slot, dimmed. Every place the league table later scores is therefore seen being
    decided. Drawn without text() on purpose (stage graphics, not captions)."""
    gap = min(124, (W - 140) / max(1, n - 1)) if n > 1 else 0
    r = 32 if n <= 6 else 26
    x0 = W / 2 - gap * (n - 1) / 2
    for k in range(n):
        x = x0 + k * gap
        part = finished[k] if k < len(finished) else (last if (k == n - 1 and last is not None) else None)
        col = MEDAL[k] if k < 3 else (0.7, 0.74, 0.85)
        if part is None:
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.08); ctx.arc(x, y, r, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgba(*col, 0.7); ctx.set_line_width(3); ctx.arc(x, y, r, 0, 2 * math.pi)
            ctx.stroke()
            _slot_num(ctx, str(k + 1), x, y, r * 1.0, (*col, 0.85))
            continue
        a = (ages[k] if ages and k < len(ages) else 9.0)
        pop = max(0.0, 1 - a / 0.35)
        rr = r * (1 + 0.45 * pop)
        dim = k == n - 1 and part is last and len(finished) < n
        ctx.new_path(); ctx.set_source_rgba(*col, 0.35 if dim else 1.0); ctx.arc(x, y, rr + 5, 0, 2 * math.pi); ctx.fill()
        disc(ctx, part, x, y, rr, 0.45 if dim else 1.0, 0.0)
        ctx.new_path(); ctx.set_source_rgba(*col, 0.95)
        _pill(ctx, x - 22, y + r + 20, 44, 28)
        ctx.fill()
        _slot_num(ctx, str(k + 1), x, y + r + 20, 22, (0.06, 0.06, 0.1, 1.0))


def slot_xy(k, n, y=410):
    """Centre of finish slot k (0 = 1st) in the row drawn by finish_slots()."""
    gap = min(124, (W - 140) / max(1, n - 1)) if n > 1 else 0
    return W / 2 - gap * (n - 1) / 2 + k * gap, y


FLY_S = 0.45     # a finisher flies from where it got out into its numbered slot (exit = place, owner 2026-12-18)


def draw_flyers(ctx, flyers, tv, n, y=410):
    """flyers: [(part, x0, y0, tv0, k)]. Draws the ones still in the air (arc + shrinking trail) and returns the
    number of slots already reached, so finish_slots() fills a slot only when its ball lands in it."""
    landed = 0
    for part, x0, y0, t0, k in flyers:
        f = (tv - t0) / FLY_S
        if f >= 1:
            landed += 1
            continue
        f = max(0.0, f)
        e = 1 - (1 - f) ** 3
        x1, y1 = slot_xy(k, n, y)
        x = x0 + (x1 - x0) * e
        yy = y0 + (y1 - y0) * e - math.sin(math.pi * e) * 120
        col = MEDAL[k] if k < 3 else (0.8, 0.84, 0.95)
        for q in range(1, 6):   # trail
            e2 = max(0.0, e - q * 0.05)
            tx = x0 + (x1 - x0) * e2
            ty = y0 + (y1 - y0) * e2 - math.sin(math.pi * e2) * 120
            ctx.new_path(); ctx.set_source_rgba(*col, 0.35 * (1 - q / 6)); ctx.arc(tx, ty, 26 * (1 - q / 8), 0, 2 * math.pi)
            ctx.fill()
        ctx.new_path(); ctx.set_source_rgba(*col, 1.0); ctx.arc(x, yy, 37, 0, 2 * math.pi); ctx.fill()
        disc(ctx, part, x, yy, 32, 0.85, 0.0)
    return landed


def podium(ctx, top, age, y_base=1290):
    """Award podium (owner 2026-12-18: "一位から三位くらいまで決まって表彰台に乗る演出"): the scene dims, three numbered
    steps rise (2nd left, 1st centre and tallest, 3rd right) and the flags drop onto them 3rd -> 2nd -> 1st with a
    bounce; the winner gets a gold halo. `top` = up to 3 participants (1st first), `age` = seconds since it began."""
    if age < 0 or not top:
        return
    a = min(1.0, age / 0.25)
    ctx.new_path(); ctx.set_source_rgba(0.02, 0.03, 0.07, 0.72 * a); ctx.rectangle(0, 520, W, y_base + 60 - 520); ctx.fill()
    steps = [(0, 0, 300), (1, -250, 210), (2, 250, 150)]     # (place index, x offset, height)
    sw = 230
    rise = min(1.0, age / 0.3)
    for k, dx, h in steps:
        if k >= len(top):
            continue
        hh = h * (1 - (1 - rise) ** 3)
        x0, y0 = W / 2 + dx - sw / 2, y_base - hh
        col = MEDAL[k]
        ctx.new_path(); ctx.set_source_rgba(*col, 0.95); ctx.rectangle(x0, y0, sw, hh); ctx.fill()
        ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.35); ctx.rectangle(x0, y0, sw, 8); ctx.fill()
        if hh > 70:
            _slot_num(ctx, str(k + 1), W / 2 + dx, y0 + min(hh / 2, 90), 84, (0.06, 0.06, 0.1, 0.9))
    for j, k in enumerate((2, 1, 0)):            # 3rd lands first, the winner last
        if k >= len(top):
            continue
        dx, h = {0: (0, 300), 1: (-250, 210), 2: (250, 150)}[k]
        t = age - 0.3 - 0.28 * j
        if t < 0:
            continue
        r = 74 if k == 0 else 64
        yl = y_base - h - r
        f = min(1.0, t / 0.32)
        y = 640 + (yl - 640) * f * f
        if f >= 1:   # small bounce
            y = yl - abs(math.sin(min(1.0, (t - 0.32) / 0.3) * math.pi)) * 26 * max(0.0, 1 - (t - 0.32) / 0.3)
        if k == 0 and f >= 1:
            g = 0.5 + 0.5 * math.sin(age * 8)
            ctx.new_path(); ctx.set_source_rgba(*MEDAL[0], 0.35 + 0.25 * g); ctx.arc(W / 2 + dx, y, r + 22, 0, 2 * math.pi)
            ctx.fill()
        ctx.new_path(); ctx.set_source_rgba(*MEDAL[k], 1.0); ctx.arc(W / 2 + dx, y, r + 6, 0, 2 * math.pi); ctx.fill()
        disc(ctx, top[k], W / 2 + dx, y, r, 0.85, 0.0)


PODIUM_S = 1.5   # extra seconds the ending holds for the podium before LIKE/SUBSCRIBE


def finish_line(ctx, x0, x1, y, h=18, alpha=0.9):
    """Chequered finish band = "getting out here is the goal", readable without words."""
    n = max(4, int((x1 - x0) / h))
    cw = (x1 - x0) / n
    for row in range(2):
        for i in range(n):
            c = 1.0 if (i + row) % 2 == 0 else 0.08
            ctx.new_path(); ctx.set_source_rgba(c, c, c, alpha)
            ctx.rectangle(x0 + i * cw, y + row * h / 2, cw, h / 2); ctx.fill()


def _slot_num(ctx, s, x, y, size, rgba):
    ctx.select_font_face("DejaVu Sans", 0, 1)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    ctx.move_to(x - ext.width / 2 - ext.x_bearing, y - ext.height / 2 - ext.y_bearing)
    ctx.set_source_rgba(*rgba)
    ctx.show_text(s)
    ctx.new_path()


def disc(ctx, part, x, y, r, alpha=1.0, angle=0.0):
    if alpha >= 0.9:
        try:
            dx, dy = ctx.user_to_device(x, y)
            dr = ctx.user_to_device_distance(r, 0)[0]
            _AUDIT["discs"].append((dx, dy, abs(dr)))
        except Exception:  # noqa: BLE001
            pass
    ctx.new_path()
    if part["flag"]:
        ctx.save()
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.clip()
        ctx.translate(x, y)
        # FLAG RESPECT RULE (owner 2026-12-10): a flag is always drawn upright and whole, never rotated,
        # upside down, cut, stretched or burnt. The ball's spin is shown by a marker on the rim instead.
        draw_flag(ctx, part["flag"], -r, -r, 2 * r, 2 * r)
        if alpha < 1:
            ctx.set_source_rgba(*BG, 1 - alpha)
            ctx.paint()
        ctx.restore()
        ctx.new_path()
        ctx.set_source_rgba(1, 1, 1, 0.85 * alpha)
        ctx.set_line_width(max(2, r * 0.08))
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.stroke()
        if angle and r >= 12:   # spin marker: a short bright arc on the rim that turns with the ball
            ctx.new_path()
            ctx.set_source_rgba(1, 0.84, 0.2, 0.95 * alpha)
            ctx.set_line_width(max(3, r * 0.14))
            ctx.arc(x, y, r, angle - 0.35, angle + 0.35)
            ctx.stroke()
    else:
        ctx.set_source_rgba(*part["rgb"], alpha)
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.fill()
        # small highlight so rolling is visible
        ctx.set_source_rgba(1, 1, 1, 0.35 * alpha)
        ctx.arc(x + r * 0.45 * math.cos(angle), y + r * 0.45 * math.sin(angle), r * 0.22, 0, 2 * math.pi)
        ctx.fill()
    ctx.new_path()


LAST_FRAMING_ERRORS = 0
LAST_AUDIT = {}


ARENA_R = None   # arena sims set (cx, cy, R) of the live ring every frame; frame_end logs it per frame and video_end
#                  writes <path>.arena.json so the 16:9 long-form can zoom in as the ring shrinks (owner 2026-12-15)


def video_begin():
    """Start of a video (VideoWriter, or a sim with its own ffmpeg writer): reset moments, audit and the end screen."""
    global FRAME, ARENA_R
    FRAME = 0
    ARENA_R = None
    MOMENTS.clear()
    _AUDIT["texts"], _AUDIT["discs"] = [], []
    _CTA["pending"] = None
    return {"run": {}, "max": {}, "arena": []}


def frame_end(ctx, surf, audit):
    """Last step of every frame: the end screen (if a sim called cta() this frame) and the layout audit."""
    ctx.identity_matrix()
    if _CTA.get("pending"):   # end screen: blur + centred LIKE / SUBSCRIBE on top of everything
        surf.flush()
        end_screen(ctx, surf)
        ctx.identity_matrix()
        _CTA["pending"] = None
        _AUDIT["texts"], _AUDIT["discs"] = [], []   # the scene under the blur is not read any more
    _audit_frame(audit, surf.get_width(), surf.get_height())
    audit.setdefault("arena", []).append(ARENA_R)


def video_end(path, audit):
    """Store the audit summary (LAST_AUDIT, <path>.audit.json) and the highlight moments (<path>.moments.json)."""
    global LAST_AUDIT
    LAST_AUDIT = {k: {"seconds": round(v[0] / FPS, 2), "what": v[1], "at": v[2]}
                  for k, v in audit["max"].items() if v[0] > 0}
    try:
        with open(path + ".moments.json", "w") as f:
            json.dump(MOMENTS, f)
        with open(path + ".audit.json", "w") as f:
            json.dump(LAST_AUDIT, f)
        if any(a is not None for a in audit.get("arena", [])):
            with open(path + ".arena.json", "w") as f:
                json.dump([[round(v, 1) for v in a] if a else None for a in audit["arena"]], f)
    except OSError:
        pass
    return LAST_AUDIT


def audit_disc(ctx, x, y, r):
    try:
        dx, dy = ctx.user_to_device(x, y)
        _AUDIT["discs"].append((dx, dy, abs(ctx.user_to_device_distance(r, 0)[0])))
    except Exception:  # noqa: BLE001
        pass


class VideoWriter:
    def __init__(self, path, w=W, h=H, fps=FPS):
        self.path = path
        self.tmp = path + ".v.mp4"
        self.surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        self.ctx = cairo.Context(self.surf)
        self.frames = 0
        self.framing_errors = 0
        self.snapshots = {}
        self.audit = video_begin()
        self.ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                                    "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264",
                                    "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", self.tmp],
                                   stdin=subprocess.PIPE)

    def write(self, snapshot_key=None):
        # FRAMING GUARD (owner 2026-12-10, league MD1 "真ん中ズレて全体が見えへん"): every frame must end with the
        # identity transform. A leftover translate/scale (unbalanced save/restore, shake offset never undone) moves
        # the NEXT frame and accumulates into a sideways drift. Count it (render gate fails on it) and reset.
        m = tuple(round(v, 3) for v in self.ctx.get_matrix())
        if m != (1.0, 0.0, 0.0, 1.0, 0.0, 0.0):
            self.framing_errors += 1
            if self.framing_errors == 1:
                print(f"FRAMING: frame {self.frames} ends with transform {m} (unbalanced save/restore)", file=sys.stderr)
            self.ctx.identity_matrix()
        global FRAME
        frame_end(self.ctx, self.surf, self.audit)
        self.surf.flush()
        self.ff.stdin.write(bytes(self.surf.get_data()))
        FRAME = self.frames + 1
        if snapshot_key is not None:
            self.snapshots[snapshot_key] = self.surf.create_similar_image(cairo.FORMAT_RGB24, self.surf.get_width(), self.surf.get_height())
            c = cairo.Context(self.snapshots[snapshot_key])
            c.set_source_surface(self.surf)
            c.paint()
        self.frames += 1

    def finish(self, audio_wav):
        global LAST_FRAMING_ERRORS
        LAST_FRAMING_ERRORS = self.framing_errors   # produce.gate() rejects a render whose frames leaked a transform
        video_end(self.path, self.audit)
        self.ff.stdin.close()
        self.ff.wait()
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", self.tmp, "-i", audio_wav,
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "160k", "-ar", "44100", "-shortest", self.path], check=True)
        os.remove(self.tmp)
        os.remove(audio_wav)
        return self.frames / FPS


def contact_sheet(snapshots, path, cols=5, scale=0.3):
    """Save chosen frames side by side for visual review (planner must look at it)."""
    keys = sorted(snapshots)
    if not keys:
        return None
    w = int(W * scale)
    h = int(H * scale)
    rows = math.ceil(len(keys) / cols)
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, w * cols, (h + 30) * rows)
    c = cairo.Context(out)
    c.set_source_rgb(0.15, 0.15, 0.18)
    c.paint()
    for i, k in enumerate(keys):
        r, cc = divmod(i, cols)
        c.save()
        c.translate(cc * w, r * (h + 30) + 30)
        c.scale(scale, scale)
        c.set_source_surface(snapshots[k])
        c.paint()
        c.restore()
        text(c, f"t={k:.1f}s", cc * w + w / 2, r * (h + 30) + 22, 20)
    out.write_to_png(path)
    return path


# ------------------------------------------------------------------ audio
def tone(freq, dur, vol, decay=20.0, square=False):
    t = np.arange(int(SR * dur)) / SR
    w = np.sin(2 * np.pi * freq * t)
    if square:
        w = np.tanh(3 * w)
    return (w * np.exp(-decay * t) * vol).astype(np.float32)


def midi(n):
    return 440 * 2 ** ((n - 69) / 12)


class Audio:
    def __init__(self, seconds):
        self.buf = np.zeros(int(SR * (seconds + 2)), np.float32)
        self.marks = []   # video times when a twist acted (twist_sound) -> <out>.twists.json for coldopen.py

    def add(self, t, snd):
        k = int(t * SR)
        if 0 <= k < len(self.buf):
            e = min(len(self.buf), k + len(snd))
            self.buf[k:e] += snd[: e - k]

    def save(self, path):
        b = self.buf / max(float(np.max(np.abs(self.buf))), 1e-6) * 0.9
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
            wf.writeframes((b * 32767).astype(np.int16).tobytes())
        if path.endswith(".wav"):   # sidecar next to the video: <out>.mp4.twists.json (empty list = no twist acted)
            with open(path[:-4] + ".twists.json", "w") as f:
                json.dump(sorted(set(self.marks)), f)


# ------------------------------------------------------------------ visual effects (shared by all sims)
KO_SPARKS = [(1, 1, 1), (1, 0.85, 0.35), (1, 0.6, 0.15)]   # elimination sparks: never the flag's colours


class FX:
    """Particles, shockwave rings, floating texts and screen shake, advanced in VIDEO time.
    Deterministic (seeded). Usage per frame: fx.update(1/FPS); dx, dy = fx.offset(); ...draw world...; fx.draw(ctx)."""

    def __init__(self, seed=0):
        self.rng = np.random.default_rng(seed)
        self.p = []      # [x, y, vx, vy, age, life, size, rgb, gravity]
        self.rings = []  # [x, y, age, life, r0, r1, width, rgb]
        self.texts = []  # [text, x, y, age, life, size, rgb]
        self.ghosts = []  # [part, x, y, vx, vy, r, age, life]: knocked-out discs leaving the scene, flag intact
        self.icons = []  # [key, x, y, age, life, size, rgb, d]: word-free pictograms (twists, AIR BLAST, items)
        self.shake_left = 0.0
        self.shake_amp = 0.0

    def burst(self, x, y, colors, n=24, speed=(250, 850), life=(0.35, 0.8), size=(4, 10), gravity=700.0):
        for _ in range(n):
            a = self.rng.uniform(0, 2 * math.pi)
            v = self.rng.uniform(*speed)
            rgb = colors[int(self.rng.integers(len(colors)))]
            self.p.append([x, y, v * math.cos(a), v * math.sin(a), 0.0, self.rng.uniform(*life),
                           self.rng.uniform(*size), rgb, gravity])

    def knockout(self, part, x, y, r, vx=0.0, vy=-220.0, rgb=(1, 0.45, 0.2), ring=200, life=0.8):
        """Elimination effect that respects the flag (owner 2026-12-10): neutral sparks + shockwave, and the
        participant's disc leaves the scene WHOLE (drifts away and fades). Never burst a flag into flag-coloured
        debris, never cross it out, burn, crack or squash it."""
        self.burst(x, y, KO_SPARKS, n=34, speed=(300, 1000), life=(0.3, 0.7), size=(4, 10), gravity=0)
        self.ring(x, y, rgb, r0=r, r1=r + ring, life=0.45, width=10)
        self.ghosts.append([part, x, y, vx, vy, r, 0.0, life])

    def confetti(self, x, y, colors, n=70):
        for _ in range(n):
            a = self.rng.uniform(-math.pi * 0.95, -math.pi * 0.05)  # upward fan
            v = self.rng.uniform(500, 1300)
            rgb = colors[int(self.rng.integers(len(colors)))]
            self.p.append([x, y, v * math.cos(a), v * math.sin(a), 0.0, self.rng.uniform(1.2, 2.2),
                           self.rng.uniform(7, 13), rgb, 1100.0])

    def ring(self, x, y, rgb, r0=10, r1=170, life=0.35, width=8):
        self.rings.append([x, y, 0.0, life, r0, r1, width, rgb])

    def popup(self, s, x, y, rgb=(1, 1, 1), life=0.8, size=44):
        self.texts.append([s, x, y, 0.0, life, size, rgb])

    def icon(self, key, x, y, size=120, rgb=(0.45, 1.0, 0.95), life=1.3, d=1.0):
        self.icons.append([key, x, y, 0.0, life, size, rgb, d])

    def shake(self, amp, dur=0.25):
        self.shake_amp = max(self.shake_amp if self.shake_left > 0 else 0, amp)
        self.shake_left = max(self.shake_left, dur)

    def update(self, dt):
        for q in self.p:
            q[0] += q[2] * dt; q[1] += q[3] * dt; q[3] += q[8] * dt
            q[2] *= 0.985; q[4] += dt
        self.p = [q for q in self.p if q[4] < q[5] and -50 < q[1] < H + 50]
        for r in self.rings:
            r[2] += dt
        self.rings = [r for r in self.rings if r[2] < r[3]]
        for ic in self.icons:
            ic[3] += dt
        self.icons = [ic for ic in self.icons if ic[3] < ic[4]]
        for t in self.texts:
            t[3] += dt
        self.texts = [t for t in self.texts if t[3] < t[4]]
        for g in self.ghosts:
            g[1] += g[3] * dt; g[2] += g[4] * dt; g[6] += dt
        self.ghosts = [g for g in self.ghosts if g[6] < g[7]]
        self.shake_left = max(0.0, self.shake_left - dt)

    def offset(self):
        if self.shake_left <= 0:
            return 0.0, 0.0
        a = self.shake_amp * min(1.0, self.shake_left / 0.12)
        return float(self.rng.uniform(-a, a)), float(self.rng.uniform(-a, a))

    def draw(self, ctx):
        for (part, x, y, _, _, r, age, life) in self.ghosts:
            disc(ctx, part, x, y, r, alpha=max(0.0, 0.85 * (1 - age / life)))
        for (x, y, _, _, age, life, size, rgb, _) in self.p:
            ctx.new_path()
            ctx.set_source_rgba(*rgb, max(0.0, 1 - age / life))
            ctx.arc(x, y, size * (1 - 0.5 * age / life), 0, 2 * math.pi)
            ctx.fill()
        for (x, y, age, life, r0, r1, width, rgb) in self.rings:
            k = age / life
            ctx.new_path()
            ctx.set_source_rgba(*rgb, 1 - k)
            ctx.set_line_width(width * (1 - 0.6 * k))
            ctx.arc(x, y, r0 + (r1 - r0) * (1 - (1 - k) ** 2), 0, 2 * math.pi)
            ctx.stroke()
        for (key, x, y, age, life, size, rgb, d) in self.icons:
            k = age / life
            pop = min(1.0, age / 0.12) * (1 + 0.25 * max(0.0, 1 - age / 0.25))
            a = 1.0 if k < 0.65 else (1 - k) / 0.35
            draw_icon(ctx, key, x, y, size * pop, age, rgb, alpha=a, d=d)
        for (s, x, y, age, life, size, rgb) in self.texts:
            k = age / life
            pop = 1 + 0.35 * max(0.0, 1 - age / 0.12)
            a = 1.0 if k < 0.6 else (1 - k) / 0.4
            text(ctx, s, x + 2, y - 70 * k + 3, size * pop, (0, 0, 0), alpha=0.6 * a)
            text(ctx, s, x, y - 70 * k, size * pop, rgb, alpha=a)


def vignette(ctx, strength=0.55):
    """Darkened edges: used during slow motion to make the decisive moment feel dramatic."""
    g = cairo.RadialGradient(W / 2, H / 2, min(W, H) * 0.35, W / 2, H / 2, max(W, H) * 0.75)
    g.add_color_stop_rgba(0, 0, 0, 0, 0)
    g.add_color_stop_rgba(1, 0, 0, 0, strength)
    ctx.set_source(g)
    ctx.paint()


def flag_colors(part):
    """A few representative colours for particles (flag colours or the colour itself)."""
    if part.get("flag"):
        from flags import FLAGS
        f = FLAGS[part["flag"]]
        cols = f.get("colors") or [c for c in (f.get("field"), f.get("cross"), f.get("disc")) if c]
        if f["kind"] == "us":
            cols = ["#b22234", "#ffffff", "#3c3b6e"]
        if f["kind"] == "uk":
            cols = ["#012169", "#ffffff", "#c8102e"]
        from flags import _rgb
        return [_rgb(c) for c in cols]
    return [part["rgb"], (1, 1, 1)]


# ------------------------------------------------------------------ pacing (no boring stretches)
MAX_QUIET = 6.0     # max seconds between eliminations (also start -> first, last -> winner)
# prepare() aims lower (owner 2026-12-11: still videos with stretches where nothing happens): variants whose longest
# gap between eliminations is <= TARGET_QUIET win the seed search; MAX_QUIET stays the hard gate.
TARGET_QUIET = 3.0   # owner 2026-12-12: even 4 s felt long (was 4.0)
MAX_NO_HIT = 2.5    # max seconds without any visible contact/hit in battle formats


def pacing(elim_times, end_t, hit_times=None, start=2.0):
    """Report the longest stretch without an elimination (and without any hit) between `start` (end of the hook)
    and `end_t`. Every sim's sanity() must include this; prepare() should pick variants that pass it."""
    ts = sorted(t for t in elim_times if t is not None)
    marks = [start] + [t for t in ts if t > start] + [end_t]
    quiet = max(b - a for a, b in zip(marks, marks[1:]))
    rep = {"max_quiet": round(quiet, 2), "pacing_ok": quiet <= MAX_QUIET}
    if hit_times is not None:
        hs = [start] + sorted(t for t in hit_times if start < t < end_t) + [end_t]
        nohit = max(b - a for a, b in zip(hs, hs[1:]))
        rep["max_no_hit"] = round(nohit, 2)
        rep["pacing_ok"] = rep["pacing_ok"] and nohit <= MAX_NO_HIT
    return rep


CLIMAX_RATIO = 1.2  # the final 30% must have >= 1.2x the hit/event rate of the rest


def climax(event_times, end_t, start=2.0, tail=0.3, weights=None):
    """The ending must be the most intense part: event rate in the last `tail` of the battle vs the rest.
    `weights` (e.g. 1/participants alive) makes big early melees comparable with a 1-on-1 finale."""
    span = max(end_t - start, 1e-6)
    cut = end_t - tail * span
    wts = weights or [1.0] * len(event_times)
    early = sum(wt for t, wt in zip(event_times, wts) if start <= t < cut) / max(cut - start, 1e-6)
    late = sum(wt for t, wt in zip(event_times, wts) if cut <= t <= end_t) / max(end_t - cut, 1e-6)
    ratio = late / early if early > 0 else 9.9
    return {"climax_ratio": round(ratio, 2), "climax_ok": ratio >= CLIMAX_RATIO}
