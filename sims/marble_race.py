"""Lava Marble Race v3 (2026-12-07, owner: "faster, real comebacks, fun for dopamine kids").

Marbles (colors / country flags) race down a steep neon course while a wall of LAVA chases them from above.
Any marble the lava touches is OUT. First across the finish line wins.

How it follows the core of every video (PLAYBOOK 動画づくりの本質):
- Density: something every ~1-3 s: boost pads ("BOOST!"), pop bumpers that kick marbles, lead changes,
  gates, and eliminations by the lava (every ~2-4 s). pacing() is measured on all of them.
- Comebacks (real, physical): GATES hold the whole field until a short countdown ends -> leaders lose their lead
  and stragglers catch up (or get caught by the lava while still rolling in). Boost pads and pop bumpers reshuffle.
- Comebacks (2026-12-09, owner "逆転が起こるように"): LAVA BLAST rescues twice a race (the caught marble is fired
  down the course and surfs the lava front for SHIELD_S), "NEW LEADER!" on every lead change, HUD roster sorted live.
  prepare() prefers late lead changes and rescues that pay off (wasted_saves).
- Climax: the lava accelerates, "FINAL 3" banner, red pulsing edge, faster beat, last gate right before the final
  bumper gauntlet, slow motion on the winning moment. climax() >= 1.2x is required (eliminations weigh 1/alive).
- Speed feel: high gravity, steep ramps, motion trails, sparks on hits, zooming camera that keeps leader + lava in
  view, driving synthesized beat whose tempo rises.

All game logic (lava, eliminations, gates, boosts, finish) runs per physics substep with a fixed step h, so the
slow-motion render is exactly the same race as sanity()/prepare().

Spec keys: seed, participants ("colors"|"countries"), n / countries / colors, sections (auto if null),
target_seconds (winner time), hook_text, end_text, cta_text.
Usage: python marble_race.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

LEFT, RIGHT = 40, 1040
START_Y = 200
GRAV = 2100
SUB = 6                      # physics substeps per video frame (h = 1/(60*6))
H_STEP = 1 / (E.FPS * SUB)
SLOW_BEFORE, SLOW_AFTER, SLOW_K = 0.45, 0.2, 3
VIEW_TOP, VIEW_BOT = 470, 1500
MIN_SCALE = 0.7     # show the whole field down to this zoom...
FOCUS_SCALE = 0.85  # ...otherwise zoom in on the leader, or on the lava when an elimination is due   # screen band where the race is shown (HUD above, Shorts UI below)
BOOST_V = 1100
KICK_V = 1200
GATE_HOLD = 0.9
OUT_GAP = 0.9  # min seconds between two eliminations (each one gets its own moment)
FINAL_N = 3   # banner "FINAL 3"/"FINAL 2"; the lava eliminates down to 2
# Comeback devices (owner 2026-12-09 "逆転が起こるように"): LAVA BLAST = the first time the lava catches a marble at
# the chosen eliminations, it erupts and fires that marble down the course instead ("SAVED!"): last place becomes a
# contender and the marble it passed is next in line. Every lead change is announced ("NEW LEADER!") and the HUD
# roster is sorted live by position, so the reversals the gates/pads/bumpers create are visible.
# Fair-play rule (owner 2026-12-09 "救済が強すぎないように、どの国の人も納得できる公平なルールで"): exactly two blasts per
# race at fixed moments (the 2nd and 4th elimination), never in the final stage (>= 5 marbles still in), each marble
# at most once, and the blast only brings last place back to the pack: the shield ends as soon as it is no longer
# last (or after SHIELD_S). The rule is shown in the hook so everyone knows it before the race starts.
BLAST_V = 1250
ROCKET_S = 0.0
SHIELD_S = 2.0     # max time a blasted marble is lava-proof while it surfs back to the pack
SAVES_DEFAULT = 2


class Course:
    def __init__(self):
        self.pads, self.bumpers, self.gates = [], [], []
        self.belts, self.portals, self.springs = [], [], []   # stage systems added 2026-12-10 (owner: new systems)
        self.stages = []
        self.motors = []    # machines that move on their own (2026-12-16)


def peg_row(w, y, x0, x1, step, rp, r, skip=()):
    """Row of pins with wall deflectors; gaps to walls/deflectors always wider than a marble (no wedges)."""
    lo, hi = LEFT + 76, RIGHT - 76
    w.add_segment((LEFT, y - 55), (lo - 6, y), 6)
    w.add_segment((RIGHT, y - 55), (hi + 6, y), 6)
    for x in range(int(x0), int(x1), int(step)):
        if x - rp - lo >= 2 * r + 12 and hi - x - rp >= 2 * r + 12 and all(math.hypot(x - a, y - b) > d for a, b, d in skip):
            w.add_peg((x, y), rp)


def add_bumper(w, c, center, rad):
    s = pymunk.Circle(w.space.static_body, rad, center)
    s.elasticity, s.friction = 0.9, 0.2
    s.collision_type = 6
    s.pa_bumper = len(c.bumpers)
    w.space.add(s)
    c.bumpers.append({"c": center, "r": rad, "flash": -9})


def add_pad(w, c, a, b, r):
    """Boost pad lying on a ramp a->b (downhill). Sensor along the marbles' path just above the ramp."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    nx, ny = uy, -ux
    if ny > 0:
        nx, ny = -nx, -ny   # normal pointing up (screen y grows downward)
    pa = (a[0] + nx * r, a[1] + ny * r)
    pb = (b[0] + nx * r, b[1] + ny * r)
    s = pymunk.Segment(w.space.static_body, pa, pb, r * 0.8)
    s.sensor = True
    s.collision_type = 5
    s.pa_pad = len(c.pads)
    w.space.add(s)
    c.pads.append({"a": a, "b": b, "u": (ux, uy), "n": (nx, ny), "flash": -9})


def corner_fillet(w, a, b, d=95):
    """Steep deflector where a ramp meets the wall: no V-pocket for marbles to sit in (12-10: most AIR BLASTs
    happened in that corner, so the stage itself now prevents it)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    on = (a[0] + dx / L * d, a[1] + dy / L * d)
    w.add_segment((a[0], a[1] - d * 1.1), on, 7)


def add_belt(w, c, a, b, speed):
    """Conveyor belt from a (high) to b (low): a solid ramp whose surface runs downhill, so nothing can rest on it
    (owner 2026-12-10 "途中で止まりがち -> ステージ自体に工夫"). Drawn as a moving belt with rollers."""
    seg = w.add_segment(a, b, 9, elasticity=0.3, friction=0.9)
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    seg.surface_velocity = (dx / L * speed, dy / L * speed)   # checked 12-10: this sign carries marbles downhill
    c.belts.append({"a": a, "b": b, "speed": speed})
    return seg


def add_portal(w, c, entry, exit_, rad=58):
    """Warp portal: a marble that flies into the ring pops out of its twin further down (same rule for everyone;
    luck in the pins decides who finds one -> sudden comebacks)."""
    s = pymunk.Circle(w.space.static_body, rad, entry)
    s.sensor = True
    s.collision_type = 7
    s.pa_portal = len(c.portals)
    w.space.add(s)
    c.portals.append({"in": entry, "out": exit_, "r": rad, "flash": -9})


def add_spring(w, c, a, b, kick):
    """Spring pad (solid): whatever lands on it is launched along `kick` (across and down the course)."""
    seg = w.add_segment(a, b, 9, elasticity=0.5, friction=0.4)
    seg.collision_type = 8
    seg.pa_spring = len(c.springs)
    c.springs.append({"a": a, "b": b, "kick": kick, "flash": -9})
    return seg


# Stage looks (owner 2026-12-10 "ステージ毎回違う"): chosen per race from the seed, never changes the physics.
THEMES = {
    "neon":   {"wall": (0.35, 0.85, 1.0), "bg": ((0.03, 0.03, 0.09), (0.07, 0.03, 0.12)), "pin": (0.85, 0.95, 1.0)},
    "toxic":  {"wall": (0.45, 1.0, 0.35), "bg": ((0.02, 0.07, 0.04), (0.03, 0.12, 0.07)), "pin": (0.9, 1.0, 0.8)},
    "candy":  {"wall": (1.0, 0.45, 0.8), "bg": ((0.09, 0.02, 0.08), (0.14, 0.03, 0.12)), "pin": (1.0, 0.9, 0.97)},
    "ice":    {"wall": (0.75, 0.95, 1.0), "bg": ((0.02, 0.06, 0.12), (0.05, 0.12, 0.2)), "pin": (1.0, 1.0, 1.0)},
    "gold":   {"wall": (1.0, 0.8, 0.3), "bg": ((0.07, 0.05, 0.02), (0.12, 0.07, 0.03)), "pin": (1.0, 0.97, 0.85)},
    "violet": {"wall": (0.7, 0.55, 1.0), "bg": ((0.05, 0.02, 0.1), (0.1, 0.04, 0.16)), "pin": (0.95, 0.9, 1.0)},
}


def theme_of(spec):
    t = spec.get("theme")
    if t in THEMES:
        return t
    keys = sorted(THEMES)
    return keys[(int(spec.get("seed", 0)) * 7 + 3) % len(keys)]


# owner 2026-12-16 ("どれが何さしてるかわからん"): warp portals made marbles vanish and reappear elsewhere -- nobody
# could follow who went where. Out of every layout (add_portal kept for old specs that name it in spec.stages).
STAGE_POOL = ["pins", "ramps", "spinners", "belts", "springs"]
# Course families (owner 2026-12-15: "マーブルレースはコースを変えたら全然別のものになる ... ちゃんとやっていくべき").
# A layout changes the whole SHAPE of the course (what the race looks like from the first second), not only the
# order of the same stages: each family has its own opener and stage pool, and spec.layout is a condition in
# pipeline/distinct.py, so two races in a row never share one. "classic" = the course every race had until 12-15.
LAYOUTS = {
    "classic":  {"opener": ("ramps", "belts"), "pool": STAGE_POOL + ["tilters"]},
    "pinball":  {"opener": ("funnels",), "pool": ["pins", "springs", "mill", "funnels", "flippers"]},
    "factory":  {"opener": ("stairs",), "pool": ["belts", "stairs", "mill", "lanes", "spinners", "pistons"]},
    "chutes":   {"opener": ("lanes",), "pool": ["lanes", "funnels", "ramps", "mill", "stairs", "slider"]},
    "windmill": {"opener": ("mill",), "pool": ["mill", "spinners", "funnels", "springs", "pins", "hammers"]},
    # 2026-12-16 (owner: "仕組み増やして ... 毎回新しいのが見れた方が"): four families built around the MACHINES
    "hammers":  {"opener": ("hammers",), "pool": ["hammers", "tilters", "pistons", "pins", "belts"]},
    "arcade":   {"opener": ("flippers",), "pool": ["flippers", "slider", "springs", "pins", "funnels"]},
    "press":    {"opener": ("pistons",), "pool": ["pistons", "slider", "stairs", "hammers", "lanes"]},
    "seesaw":   {"opener": ("tilters",), "pool": ["tilters", "flippers", "mill", "ramps", "slider"]},
}
LAYOUT_KEYS = sorted(LAYOUTS)


def layout_of(spec):
    k = spec.get("layout")
    if k in LAYOUTS:
        return k
    return "classic" if spec.get("stages") else LAYOUT_KEYS[(int(spec.get("seed", 0)) * 5 + 1) % len(LAYOUT_KEYS)]


def add_funnel(w, c, y, r, rng):
    """V-funnel: two steep walls meeting at an off-centre throat (4.6 marble radii, no two-marble arch), a spinning
    bar right under the throat scatters whoever comes out first."""
    gap = 4.6 * r
    cx = float(rng.uniform(400, 680))
    hy = y + 380
    a1, a2 = (LEFT, y + 40), (RIGHT, y + 40)
    w.add_segment(a1, (cx - gap / 2, hy), 8)
    w.add_segment(a2, (cx + gap / 2, hy), 8)
    w.add_spinner((cx, hy + 200), 2 * gap + 60, (1 if rng.integers(2) else -1) * float(rng.uniform(4.0, 5.2)), 9)
    add_bumper(w, c, (float(rng.uniform(200, 330)), hy + 330), 40)
    add_bumper(w, c, (float(rng.uniform(750, 880)), hy + 330), 40)


def add_mill(w, c, y, rng):
    """Windmills: two big crosses (two crossing spinning bars each) turning in opposite directions."""
    xs = [(370, 710), (710, 370)][int(rng.integers(2))]
    for j, x in enumerate(xs):
        om = (1 if j % 2 else -1) * float(rng.uniform(2.6, 3.4))
        ln = float(rng.uniform(360, 400))     # tips stay > 2 marbles from the walls (no pinch -> no slingshot)
        cy = y + 260 + j * 420
        b1 = w.add_spinner((x, cy), ln, om, 10)
        b2 = w.add_spinner((x, cy), ln, om, 10)
        b2.angle = math.pi / 2
        add_bumper(w, c, (1080 - x, cy + 40), 44)


def add_stairs(w, c, y, r, rng):
    """Staircase: three wide steps tilted ~15 deg, each one dropping onto the next (marbles hop down, the faster ones
    skip steps), first one way then back. The drop under each tip (75 px) is wider than a marble, so nothing wedges
    between a tip and the step below; tips stay 3 marbles from the walls."""
    flip = bool(rng.integers(2))
    step_w, drop, tilt = 250, 150, 75   # last tip 3.5 marbles from the wall (12-15: 2.3 -> pile-ups)
    for half in range(2):
        right = (half == 0) != flip
        y0 = y + 70 + half * 620
        for k in range(3):
            if right:
                x0 = LEFT + k * (step_w + 15)
                a, b = (x0, y0 + k * drop), (x0 + step_w, y0 + k * drop + tilt)
            else:
                x0 = RIGHT - k * (step_w + 15)
                a, b = (x0, y0 + k * drop), (x0 - step_w, y0 + k * drop + tilt)
            if k == 0:
                corner_fillet(w, a, b)
            w.add_segment(a, b, 8)
        add_bumper(w, c, ((RIGHT - 170) if right else (LEFT + 170), y0 + 2 * drop + 230), 36)


def add_lanes(w, c, y, r, rng):
    """Three parallel chutes: a pin splitter decides who drops into which lane; the lanes differ (open + boost
    pad / dense pins / spinning bar), so the field splits up and meets again at the bottom."""
    peg_row(w, y + 60, LEFT + 145, RIGHT - 40, 260, 11, r)
    x1, x2 = LEFT + (RIGHT - LEFT) / 3, LEFT + 2 * (RIGHT - LEFT) / 3
    top, bot = y + 150, y + 830
    for x in (x1, x2):
        w.add_segment((x, top), (x, bot), 7)
        w.add_segment((x - 40, top - 50), (x, top), 6)    # caps: nothing balances on a wall top
        w.add_segment((x + 40, top - 50), (x, top), 6)
    lanes = [(LEFT, x1), (x1, x2), (x2, RIGHT)]
    kinds = ["open", "pins", "spin"]
    kinds = [kinds[int(i)] for i in rng.permutation(3)]
    for (a, b), kind in zip(lanes, kinds):
        mid = (a + b) / 2
        if kind == "open":
            add_pad(w, c, (mid + 60, top + 250), (mid - 60, top + 300), r)
            w.add_segment((a + 10, top + 330), (mid + 40, top + 400), 6)
        elif kind == "pins":
            for row in range(4):
                xx = mid + (-55 if row % 2 else 55)
                w.add_peg((xx, top + 130 + row * 140), 11)
        else:
            w.add_spinner((mid, top + 360), (b - a) - 4 * r - 50, float(rng.choice([-1, 1])) * 4.4, 8)   # no pinch at the walls
    # merge: shallow V back to the middle so the lanes meet
    w.add_segment((LEFT, bot - 20), (440, bot + 120), 8)
    w.add_segment((RIGHT, bot - 20), (640, bot + 120), 8)


# ---------------------------------------------------------------- motor stages (owner 2026-12-16)
# Owner 2026-12-16: "マーブルレースが、コースが毎回単調やったり、同じような仕組みの繰り返し ... 仕組み増やしたり、面白い
# 仕組みにしたり ... 毎回新しいのが見れた方が絶対面白い". Five MACHINES that move on their own (motors), each readable
# on one muted watch because the machine itself is big and visibly moving: swinging HAMMERS, wall PISTONS that
# shove the field off a shelf, PINBALL FLIPPERS that flick, rocking TILTERS that tip marbles off either end, and a
# SLIDING FLOOR whose hole runs left/right. Every machine is a kinematic body driven by position f(t) (velocity set
# from the next position each substep, so the physics sees real speeds and the race stays deterministic).
MOTOR_KINDS = ("hammers", "pistons", "flippers", "tilters", "slider")


def _motor(w, c, kind, f, shapes, **info):
    body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
    x, y, a = f(0.0)
    body.position, body.angle = (x, y), a
    sh = shapes(body)
    for s in sh:
        s.collision_type = 9
        s.pa_motor = len(c.motors)
    w.space.add(body, *sh)
    m = {"kind": kind, "body": body, "f": f, "flash": -9.0, **info}
    c.motors.append(m)
    return m


def drive_motors(c, t, h):
    for m in c.motors:
        x, y, a = m["f"](t + h)
        b = m["body"]
        b.velocity = ((x - b.position.x) / h, (y - b.position.y) / h)
        b.angular_velocity = (a - b.angle) / h


def _ramp_y(a, b, x):
    return a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])


def add_hammers(w, c, y, r, rng):
    """GIANT WRECKING BALL: a huge pendulum hung from the top of the stage swings across the whole course; marbles
    raining down get whacked along the swing, then a funnel collects everyone. The ball's whole path keeps 80+ px
    (more than a marble) from every wall and funnel, so it can only hit, never crush."""
    L, R = 450.0, 84.0
    px, py = 540.0, y + 20
    amp = math.radians(float(rng.uniform(41, 44)))   # ball edge stays 90+ px from both walls
    om = 2 * math.pi / float(rng.uniform(1.8, 2.2))
    ph = float(rng.uniform(0, 2 * math.pi))

    def f(t):
        return px, py, amp * math.sin(om * t + ph)

    def shapes(body):
        arm = pymunk.Segment(body, (0, 0), (0, L), 10)
        head = pymunk.Circle(body, R, (0, L))
        for s in (arm, head):
            s.elasticity, s.friction = 0.6, 0.3
        return [arm, head]
    _motor(w, c, "hammer", f, shapes, L=L, R=R, piv=(px, py), om=om)
    gap = 4.6 * r
    cx = float(rng.uniform(420, 660))
    w.add_segment((LEFT, y + 640), (cx - gap / 2, y + 900), 8)
    w.add_segment((RIGHT, y + 640), (cx + gap / 2, y + 900), 8)
    add_bumper(w, c, (float(rng.uniform(220, 340)), y + 1000), 40)
    add_bumper(w, c, (float(rng.uniform(740, 860)), y + 1000), 40)


def add_pistons(w, c, y, r, rng):
    """Three shelves; at the high end of each a wall piston fires along the shelf and shoves everything off it
    (the box is longer than its stroke, so nothing can fall behind it and be crushed against the wall)."""
    flip = bool(rng.integers(2))
    Hb, back, front, stroke = 66.0, 520.0, 40.0, float(rng.uniform(360, 420))
    for j in range(3):
        yy = y + 110 + j * 330
        if (j % 2 == 0) != flip:
            a, b = (LEFT, yy), (RIGHT - 300, yy + 150)
        else:
            a, b = (RIGHT, yy), (LEFT + 300, yy + 150)
        w.add_segment(a, b, 8)
        dx, dy = b[0] - a[0], b[1] - a[1]
        Ls = math.hypot(dx, dy)
        u = (dx / Ls, dy / Ls)
        n = (u[1], -u[0])
        if n[1] > 0:
            n = (-n[0], -n[1])
        perp = (-u[1], u[0])
        sg = 1.0 if n[0] * perp[0] + n[1] * perp[1] > 0 else -1.0
        ang = math.atan2(u[1], u[0])
        base = (a[0] + n[0] * 9, a[1] + n[1] * 9)
        P = float(rng.uniform(1.3, 1.6))
        ph = float(rng.uniform(0, P))

        def prof(t, P=P, ph=ph):
            q = (t + ph) % P
            if q < 0.36:
                return 0.5 - 0.5 * math.cos(math.pi * q / 0.36)   # fires (peak ~1,700 px/s: shoves, never explodes)
            if q < 0.48:
                return 1.0
            if q < 0.90:
                return 0.5 + 0.5 * math.cos(math.pi * (q - 0.48) / 0.42)   # slides back
            return 0.0

        def f(t, base=base, u=u, ang=ang, stroke=stroke, prof=prof):
            s = stroke * prof(t)
            return base[0] + u[0] * s, base[1] + u[1] * s, ang

        def shapes(body, sg=sg):
            box = pymunk.Poly(body, [(-back, 0), (front, 0), (front, sg * Hb), (-back, sg * Hb)])
            box.elasticity, box.friction = 0.1, 0.6
            return [box]
        _motor(w, c, "piston", f, shapes, u=u, n=n, Hb=Hb, back=back, front=front, prof=prof, stroke=stroke)


def add_flippers(w, c, y, r, rng):
    """Two rows of pinball flippers hinged on the walls; they flick up in turn and fire whatever rolls on them up
    and across the course. A bumper under each row's gap keeps the drop lively."""
    L = 330.0
    rest, up = math.radians(25), math.radians(-28)
    for row in range(2):
        yy = y + 300 + row * 400
        P = float(rng.uniform(1.0, 1.25))
        ph0 = float(rng.uniform(0, P))
        for side in (0, 1):
            px = LEFT + 18 if side == 0 else RIGHT - 18
            sgn = 1.0 if side == 0 else -1.0
            ph = ph0 + side * P / 2

            def ang(t, P=P, ph=ph, sgn=sgn):
                q = (t + ph) % P
                if q < 0.09:
                    k = q / 0.09
                elif q < 0.21:
                    k = 1.0
                elif q < 0.51:
                    k = 1 - (q - 0.21) / 0.30
                else:
                    k = 0.0
                return sgn * (rest + (up - rest) * k), q < 0.21

            def f(t, px=px, yy=yy, ang=ang):
                return px, yy, ang(t)[0]

            def shapes(body, sgn=sgn):
                s = pymunk.Segment(body, (0, 0), (sgn * L, 0), 15)
                s.elasticity, s.friction = 0.4, 0.5
                return [s]
            _motor(w, c, "flipper", f, shapes, L=L, sgn=sgn, flicking=ang, piv=(px, yy))
        add_bumper(w, c, (float(rng.uniform(480, 600)), yy + 330), 44)


def add_tilters(w, c, y, r, rng):
    """Three rocking platforms: each tips one way, then the other, on its own beat; marbles ride and get dumped
    off whichever end is down (they are 200+ px from the walls, so nothing wedges)."""
    xs = [[470, 610, 540], [610, 470, 540]][int(rng.integers(2))]
    half = 260.0
    for j in range(3):
        cx, cy = float(xs[j] + rng.uniform(-20, 20)), y + 200 + j * 300
        P = float(rng.uniform(1.7, 2.2))
        ph = float(rng.uniform(0, 2 * math.pi))

        def f(t, cx=cx, cy=cy, P=P, ph=ph):
            return cx, cy, 0.46 * max(-1.0, min(1.0, 1.8 * math.sin(2 * math.pi * t / P + ph)))

        def shapes(body):
            s = pymunk.Segment(body, (-half, 0), (half, 0), 11)
            s.elasticity, s.friction = 0.35, 0.6
            return [s]
        _motor(w, c, "tilter", f, shapes, half=half)


def add_slider(w, c, y, r, rng):
    """Two sliding floors: a moving plate with one hole that runs left/right; both halves slope down into the hole,
    so the marbles chase it. The two floors run in opposite directions."""
    gap = 7.0 * r
    for j in range(2):
        yy = y + 270 + j * 420
        A = float(rng.uniform(270, 320))
        P = float(rng.uniform(1.9, 2.5))
        ph = float(rng.uniform(0, 2 * math.pi)) if j == 0 else 0.0
        if j == 1:
            ph = c.motors[-1]["ph"] + math.pi
        drop = 260.0

        def f(t, yy=yy, A=A, P=P, ph=ph):
            return 540 + A * math.sin(2 * math.pi * t / P + ph), yy, 0.0

        def shapes(body):
            s1 = pymunk.Segment(body, (-1000, -drop), (-gap / 2, 0), 9)
            s2 = pymunk.Segment(body, (gap / 2, 0), (1000, -drop), 9)
            for s in (s1, s2):
                s.elasticity, s.friction = 0.3, 0.8
            return [s1, s2]
        _motor(w, c, "slider", f, shapes, gap=gap, drop=drop, ph=ph, yy=yy)


def build(spec):
    rng = np.random.default_rng(spec["seed"])
    parts = E.participants(spec, rng)
    r = spec.get("ball_radius", 30.0 if len(parts) <= 8 else 25.0)
    n_mid = max(1, spec["sections"] - 3)
    # every race draws its own stage list (owner 2026-12-10: "ステージ毎回違う、新しいシステム"): the new systems
    # (belts, portals, springs) come first in the draw so each race shows at least one of them
    lay = LAYOUTS[layout_of(spec)]
    pool = list(spec.get("stages") or lay["pool"])
    new_sys = [k for k in MOTOR_KINDS if k in pool] or \
        [k for k in ("belts", "portals", "springs", "funnels", "mill", "stairs", "lanes") if k in pool]
    first = [new_sys[int(rng.integers(len(new_sys)))]] if new_sys else []
    rest = [pool[int(i)] for i in rng.permutation(len(pool)) if pool[int(i)] not in first]
    mid = (first + rest)[:n_mid]
    mid = [mid[int(i)] for i in rng.permutation(len(mid))]
    while len(mid) < n_mid:
        mid.append(pool[int(rng.integers(len(pool)))])
    if layout_of(spec) == "classic":
        opener = "belts" if spec.get("stages") is None and rng.random() < 0.4 else "ramps"
    else:
        opener = lay["opener"][int(rng.integers(len(lay["opener"])))]
    order = [opener] + mid[: n_mid // 2] + ["gate"] + mid[n_mid // 2:] + ["gate", "final"]
    for i in range(1, len(order)):  # no two identical stages in a row
        if order[i] == order[i - 1] and order[i] not in ("gate", "final"):
            order[i] = next(k for k in pool + ["pins", "spinners"] if k not in (order[i - 1], order[min(i + 1, len(order) - 1)]))
    heights = {"ramps": 1000, "pins": 900, "gate": 760, "spinners": 900, "final": 1150,
               "belts": 1000, "portals": 1000, "springs": 1000,
               "funnels": 1000, "mill": 1050, "stairs": 1300, "lanes": 1000,
               "hammers": 1150, "pistons": 1100, "flippers": 1100, "tilters": 1000, "slider": 1000}
    finish_y = START_Y + 260 + sum(heights[k] for k in order)
    w = E.World(gravity=(0, GRAV), bounds=(LEFT - 20, -3000, RIGHT + 20, finish_y + 700))
    E.apply_twists(w, spec)
    c = Course()
    w.add_segment((LEFT, -3000), (LEFT, finish_y + 600), 10)
    w.add_segment((RIGHT, -3000), (RIGHT, finish_y + 600), 10)
    w.add_segment((LEFT, finish_y + 600), (RIGHT, finish_y + 600), 10)
    y = START_Y + 260
    for k in order:
        c.stages.append((k, y))
        if k == "ramps":
            for j in range(3):
                yy = y + 90 + j * 320
                if j % 2 == 0:
                    a, b = (LEFT, yy), (RIGHT - 300, yy + 270)   # tip 300 from the wall: the gap under it is
                else:                                                # 3 marbles wide, so no two-marble wedge (12-10)
                    a, b = (RIGHT, yy), (LEFT + 300, yy + 270)
                w.add_segment(a, b, 8)
                corner_fillet(w, a, b)
                f0 = float(rng.uniform(0.3, 0.5))
                pa = (a[0] + (b[0] - a[0]) * f0, a[1] + (b[1] - a[1]) * f0)
                pb = (a[0] + (b[0] - a[0]) * (f0 + 0.25), a[1] + (b[1] - a[1]) * (f0 + 0.25))
                add_pad(w, c, pa, pb, r)
        elif k == "pins":
            bx = [float(rng.uniform(300, 480)), float(rng.uniform(600, 780))]
            bumps = [(bx[0], y + 330, 42), (bx[1], y + 600, 42)]
            for (bx_, by_, br) in bumps:
                add_bumper(w, c, (bx_, by_), br)
            skip = [(bx_, by_, br + 11 + 2 * r + 10) for (bx_, by_, br) in bumps]
            for row in range(7):
                yy = y + 120 + row * 110
                off = 0 if row % 2 == 0 else 65
                peg_row(w, yy, LEFT + 80 + off, RIGHT - 40, 130, 11, r, skip)
        elif k == "spinners":
            xs = [[320, 760, 540], [540, 320, 760], [760, 540, 320]][int(rng.integers(3))]
            ln = float(rng.uniform(300, 380))
            for j in range(3):
                w.add_spinner((xs[j], y + 190 + j * 260), ln, (1 if j % 2 else -1) * float(rng.uniform(3.4, 4.6)), 9)
        elif k == "belts":
            # switchback conveyors: steeper and faster than ramps, the belt itself carries every marble on
            flip = bool(rng.integers(2))
            sp = float(rng.uniform(650, 900))
            for j in range(3):
                yy = y + 80 + j * 310
                if (j % 2 == 0) != flip:
                    a, b = (LEFT, yy), (RIGHT - 300, yy + 250)
                else:
                    a, b = (RIGHT, yy), (LEFT + 300, yy + 250)
                add_belt(w, c, a, b, sp)
                corner_fillet(w, a, b)
        elif k == "portals":
            # pin field with two warp portals: whoever bounces into one skips ahead (luck = comeback)
            ex = [(float(rng.uniform(360, 460)), y + 860), (float(rng.uniform(620, 720)), y + 860)]
            ins = [(float(rng.uniform(250, 380)), y + 360), (float(rng.uniform(700, 830)), y + 360)]
            if rng.integers(2):
                ex = ex[::-1]
            for e_in, e_out in zip(ins, ex):
                add_portal(w, c, e_in, e_out)
            skip = [(px, py, 58 + 11 + 2 * r + 10) for (px, py) in ins + ex]
            for row in range(7):
                yy = y + 120 + row * 110
                off = 0 if row % 2 == 0 else 65
                peg_row(w, yy, LEFT + 80 + off, RIGHT - 40, 130, 11, r, skip)
        elif k == "springs":
            # spring pads on alternate walls: each launches the marble across and down onto the next one
            w.add_segment((540 - 120, y + 70), (540, y + 20), 8)    # splitter: nobody drops through the middle
            w.add_segment((540, y + 20), (540 + 120, y + 70), 8)
            for j in range(4):
                yy = y + 200 + j * 200
                if j % 2 == 0:
                    add_spring(w, c, (LEFT, yy - 60), (LEFT + 240, yy), (1200.0, -300.0))
                else:
                    add_spring(w, c, (RIGHT, yy - 60), (RIGHT - 240, yy), (-1200.0, -300.0))
        elif k == "funnels":
            add_funnel(w, c, y, r, rng)
        elif k == "mill":
            add_mill(w, c, y, rng)
        elif k == "stairs":
            add_stairs(w, c, y, r, rng)
        elif k == "lanes":
            add_lanes(w, c, y, r, rng)
        elif k == "hammers":
            add_hammers(w, c, y, r, rng)
        elif k == "pistons":
            add_pistons(w, c, y, r, rng)
        elif k == "flippers":
            add_flippers(w, c, y, r, rng)
        elif k == "tilters":
            add_tilters(w, c, y, r, rng)
        elif k == "slider":
            add_slider(w, c, y, r, rng)
        elif k == "gate":
            gap = 4.6 * r   # > 2 marble widths: two marbles can no longer arch across the throat (12-10)
            cx = float(rng.uniform(440, 640))
            hy = y + 430
            w.add_segment((LEFT, y + 60), (cx - gap / 2, hy), 8)
            w.add_segment((RIGHT, y + 60), (cx + gap / 2, hy), 8)
            gb = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            gseg = pymunk.Segment(gb, (cx - gap / 2 - 14, hy + 12), (cx + gap / 2 + 14, hy + 12), 9)
            gseg.elasticity, gseg.friction = 0.2, 0.8
            w.space.add(gb, gseg)
            c.gates.append({"cx": cx, "y": hy + 12, "gap": gap, "body": gb, "seg": gseg, "first": None,
                            "open": None, "top": y + 60})
        elif k == "final":
            bumps = [(300, y + 300, 44), (780, y + 300, 44), (540, y + 620, 50)]
            for (bx_, by_, br) in bumps:
                add_bumper(w, c, (bx_, by_), br)
            skip = [(bx_, by_, br + 11 + 2 * r + 10) for (bx_, by_, br) in bumps]
            for row in range(8):
                yy = y + 110 + row * 115
                off = 0 if row % 2 == 0 else 65
                peg_row(w, yy, LEFT + 80 + off, RIGHT - 40, 130, 11, r, skip)
        y += heights[k]
    order_p = rng.permutation(len(parts))
    if spec.get("start_mix", True):
        # Owner 2026-12-14: a neat row at the top makes viewers think the start slot decides the race. Everyone
        # starts packed in one ball at the centre and bursts out at once (random directions, upward bias): they
        # collide in the air and rain onto the course in an order nobody can read from the start.
        pts, ring = [(0.0, 0.0)], 1
        while len(pts) < len(parts):
            for k in range(6 * ring):
                a = 2 * math.pi * k / (6 * ring)
                pts.append((ring * 2.15 * r * math.cos(a), ring * 2.15 * r * math.sin(a)))
            ring += 1
        cy0 = START_Y + 10
        for slot, i in enumerate(order_p):
            px, py = pts[slot]
            a = math.atan2(py, px) if slot else float(rng.uniform(0, 2 * math.pi))
            a += float(rng.uniform(-0.5, 0.5))
            sp = float(rng.uniform(550, 900))
            w.add_ball(parts[i], int(i), (540 + px, cy0 + py), r, elasticity=0.5,
                       vel=(sp * math.cos(a), sp * math.sin(a) - 420))
    else:
        gap = (RIGHT - LEFT - 120) / max(1, len(parts) - 1)
        for slot, i in enumerate(order_p):
            x = LEFT + 60 + slot * gap
            w.add_ball(parts[i], int(i), (x, START_Y + rng.uniform(-15, 15)), r, elasticity=0.5,
                       vel=(float(rng.uniform(-120, 120)), float(rng.uniform(250, 450))))
    w.balls.sort(key=lambda b: b["idx"])
    for b in w.balls:
        b["out"] = False
    return w, c, parts, finish_y, order


class Race:
    """Game state + logic stepped at the fixed physics step."""

    def __init__(self, spec):
        self.spec = spec
        self.w, self.c, self.parts, self.finish_y, self.order = build(spec)
        self.lava_y = START_Y - spec.get("lava_start", 520)
        self.lava_v = 300.0
        self.lava_dv = spec.get("lava_dv", 3500.0)
        n0 = len(self.w.balls)
        first, last = spec.get("first_out", 3.0), spec.get("last_out_frac", 0.82) * spec.get("target_seconds", 22)
        m = n0 - 2
        self.sched = [first + (last - first) * j / max(1, m - 1) for j in range(m)]
        self.finishers, self.outs, self.gate_events = [], [], []
        self.boosts, self.kicks = [], []
        self.pending = []
        self.cool = {}
        self.final_t = None
        m_out = len(self.sched)
        # which eliminations get a LAVA BLAST rescue instead: one early, one when only a few are left
        n_start = len(self.w.balls)
        self.save_at = [k for k in (1, 3) if n_start - k >= 5][:spec.get("saves", SAVES_DEFAULT)]
        self.saves = []
        # anti-stall (owner 2026-12-10): a marble that sits still for 0.45 s gets an AIR BLAST (not while a gate holds it)
        self.unjam = E.Unjam("course", seed=spec["seed"])
        self.w.on_contact(5, 1, self._pad)
        self.w.on_contact(6, 1, self._bump)
        self.w.on_contact(7, 1, self._warp)
        self.w.on_contact(8, 1, self._spring)
        self.w.on_contact(9, 1, self._machine)
        self.warps, self.springs, self.machine_hits = [], [], []

    @staticmethod
    def _get(arb, attr):
        for s in arb.shapes:
            v = getattr(s, attr, None)
            if v is not None:
                return v
        return None

    def _pad(self, arb, w):
        self.pending.append(("pad", self._get(arb, "pa_idx"), self._get(arb, "pa_pad")))

    def _bump(self, arb, w):
        self.pending.append(("bump", self._get(arb, "pa_idx"), self._get(arb, "pa_bumper")))

    def _warp(self, arb, w):
        self.pending.append(("warp", self._get(arb, "pa_idx"), self._get(arb, "pa_portal")))

    def _spring(self, arb, w):
        self.pending.append(("spring", self._get(arb, "pa_idx"), self._get(arb, "pa_spring")))

    def _machine(self, arb, w):
        self.pending.append(("motor", self._get(arb, "pa_idx"), self._get(arb, "pa_motor")))

    def _held(self, b):
        y = b["body"].position.y
        return any(g["open"] is None and g["top"] < y < g["y"] + 40 for g in self.c.gates)

    def alive(self):
        return [b for b in self.w.balls if not b["out"] and not b["done"]]

    def n_alive_total(self):
        return sum(1 for b in self.w.balls if not b["out"])

    def substep(self):
        w = self.w
        if w.tw:
            E._twist_tick(w, H_STEP)
        drive_motors(self.c, w.t, H_STEP)
        w.space.step(H_STEP)
        w.t += H_STEP
        t = w.t
        for (kind, i, p) in self.pending:  # boosts / bumper kicks, applied after the step (deterministic)
            if i is None or p is None:
                continue
            b = w.balls[i]
            if b["out"] or b["done"] or t - self.cool.get((kind, i, p), -9) < 0.5:
                continue
            self.cool[(kind, i, p)] = t
            body = b["body"]
            if kind == "motor":
                m = self.c.motors[p]
                v = body.velocity
                if m["kind"] == "hammer":   # whacked along the swing, a little upward
                    d = 1.0 if m["body"].angular_velocity > 0 else -1.0
                    # angle grows -> head moves to -x (local (0,L) rotated): swing direction is -sign(omega)
                    body.velocity = (-d * 1250.0, -420.0 + 0.3 * v.y)
                elif m["kind"] == "flipper":
                    if not m["flicking"](t)[1]:
                        self.cool.pop((kind, i, p), None)
                        continue
                    ang = m["body"].angle
                    ux, uy = math.cos(ang) * m["sgn"], math.sin(ang) * m["sgn"]
                    nx, ny = uy, -ux
                    if ny > 0:
                        nx, ny = -nx, -ny
                    body.velocity = (nx * 1250 + ux * 450, ny * 1250 + uy * 450)
                elif m["kind"] == "piston":
                    ux, uy = m["u"]
                    if m["body"].velocity.dot((ux, uy)) < 300:
                        self.cool.pop((kind, i, p), None)
                        continue
                    along = v.x * ux + v.y * uy
                    add = max(1050.0, along) - along
                    body.velocity = (v.x + ux * add, v.y + uy * add)
                else:
                    self.cool.pop((kind, i, p), None)
                    continue
                m["flash"] = t
                self.machine_hits.append((t, i))
                w.events.append((t, "machine", i, float(p)))
                continue
            if kind == "warp":
                pt = self.c.portals[p]
                if b.get("warped_" + str(p)):
                    continue
                b["warped_" + str(p)] = True
                body.position = pt["out"]
                v = body.velocity
                body.velocity = (v.x * 0.3, max(700.0, abs(v.y)))
                pt["flash"] = t
                self.warps.append((t, i))
                w.events.append((t, "warp", i, p))
                continue
            if kind == "spring":
                sp_ = self.c.springs[p]
                body.velocity = sp_["kick"]
                sp_["flash"] = t
                self.springs.append((t, i))
                w.events.append((t, "spring", i, 1.0))
                continue
            if kind == "pad":
                ux, uy = self.c.pads[p]["u"]
                v = body.velocity
                along = v.x * ux + v.y * uy
                add = max(BOOST_V, along + 500) - along
                body.velocity = (v.x + ux * add, v.y + uy * add)
                self.c.pads[p]["flash"] = t
                self.boosts.append((t, i))
                w.events.append((t, "boost", i, 1.0))
            else:
                cx, cy = self.c.bumpers[p]["c"]
                dx, dy = body.position.x - cx, body.position.y - cy
                L = math.hypot(dx, dy) or 1
                sp = max(KICK_V, body.velocity.length)
                body.velocity = (dx / L * sp, dy / L * sp)
                self.c.bumpers[p]["flash"] = t
                self.kicks.append((t, i))
                w.events.append((t, "bump", i, 1.0))
        self.pending.clear()
        self.unjam.tick(w, self.alive(), exempt=self._held)
        for b in w.balls:   # LAVA BLAST rocket: holds full speed along wherever the course sends it
            if b.get("rocket_until", 0) > t and not b["done"]:
                v = b["body"].velocity
                if 100 < v.length < BLAST_V and v.y > 0.2 * v.length:   # only while heading down the course
                    b["body"].velocity = v * (BLAST_V / v.length)
        for g in self.c.gates:  # gates: closed until GATE_HOLD after the first marble arrives
            if g["open"] is None:
                if g["first"] is None and any(g["top"] + 250 < b["body"].position.y < g["y"] + 40 for b in self.alive()):
                    g["first"] = t
                    w.events.append((t, "gate_hold", 0, 1.0))
                if g["first"] is not None and t >= g["first"] + GATE_HOLD:
                    g["open"] = t
                    w.space.remove(g["seg"], g["body"])
                    self.gate_events.append(t)
                    w.events.append((t, "gate_open", 0, 1.0))
        for b in self.alive():
            if b["body"].position.y > self.finish_y:
                b["done"] = True
                b["finish_t"] = t
                self.finishers.append(b["idx"])
                w.events.append((t, "finish", b["idx"], len(self.finishers)))
        al = self.alive()
        if al and not self.finishers:
            # lava: hunts the last marble on a schedule (one elimination every few seconds, down to the final 2),
            # then trails the final 2 closely. Speed changes are rate-limited so it reads as one accelerating wall.
            # a marble with a fresh LAVA BLAST shield is not hunted: it rides the lava front instead (see below)
            hunt = [b for b in al if t - b.get("saved_t", -99) > SHIELD_S] or al
            last_y = min(b["body"].position.y - b["r"] for b in hunt)
            k = len(self.outs)
            if k < len(self.sched):
                T = self.sched[k]
                goal = (last_y + 6 - self.lava_y) / max(T - t, 0.12)
                goal = max(goal, 150.0)
            else:
                goal = max(0.0, (last_y - 330 - self.lava_y) * 3.0)
            dv = max(-self.lava_dv * H_STEP, min(self.lava_dv * H_STEP, goal - self.lava_v))
            self.lava_v = max(0.0, self.lava_v + dv)
            ny = min(self.lava_y + self.lava_v * H_STEP, self.finish_y - 300)
            if (k < len(self.sched) and t < self.sched[k] - 0.03) or (self.outs and t - self.outs[-1][0] < OUT_GAP):
                ny = min(ny, last_y - 6)   # not before its scheduled time: it hugs the last marble instead
            if ny < self.lava_y + self.lava_v * H_STEP - 1e-6:
                self.lava_v = (ny - self.lava_y) / H_STEP if ny > self.lava_y else 0.0
            self.lava_y = max(self.lava_y, ny)
            for b in al:
                if t - b.get("saved_t", -99) <= SHIELD_S:   # shielded: surfs the lava wave down the course
                    others = [o for o in al if o is not b]
                    if others and b["body"].position.y > min(o["body"].position.y for o in others) + 2 * b["r"]:
                        # back in the pack (no longer last): the shield fades out 0.4 s later
                        b["saved_t"] = min(b["saved_t"], t - SHIELD_S + 0.4)
                    v = b["body"].velocity
                    if b["body"].position.y - b["r"] < self.lava_y + 30 and v.y < self.lava_v + 350:
                        b["body"].velocity = (v.x, self.lava_v + 350)
                    continue
                if b["body"].position.y - b["r"] * 0.2 < self.lava_y and self.n_alive_total() > 2 and \
                        t - (self.outs[-1][0] if self.outs else -9) >= OUT_GAP and \
                        t - (self.saves[-1][0] if self.saves else -9) >= OUT_GAP:
                    if len(self.outs) in self.save_at and \
                            not b.get("saved") and (not self.saves or t - self.saves[-1][0] > 1.5):
                        # LAVA BLAST: the eruption fires the caught marble down the course (once per marble)
                        b["saved"], b["saved_t"] = True, t
                        self.save_at = [k for k in self.save_at if k != len(self.outs)]
                        body = b["body"]
                        v = body.velocity
                        # along its roll if it is heading down the course, else straight down
                        d = (v.x / v.length, v.y / v.length) if v.length > 150 and v.y > 0.2 * v.length else (0.0, 1.0)
                        L = math.hypot(*d)
                        body.velocity = (d[0] / L * BLAST_V, d[1] / L * BLAST_V)
                        b["rocket_until"] = t + ROCKET_S   # keeps full speed along the course for a moment
                        self.lava_y -= 120          # the lava sinks back as it erupts
                        self.lava_v = 150.0
                        self.saves.append((t, b["idx"]))
                        w.events.append((t, "save", b["idx"], 1.0))
                        continue
                    if len(self.outs) in self.save_at and b.get("saved"):   # already had its blast: no second one
                        self.save_at = [k for k in self.save_at if k != len(self.outs)]
                    b["out"] = True
                    b["done"] = True
                    b["finish_t"] = t
                    w.space.remove(b["body"], b["shape"])
                    self.outs.append((t, b["idx"], self.n_alive_total()))
                    self.lava_v = min(self.lava_v, 250.0)
                    w.events.append((t, "out", b["idx"], self.n_alive_total()))
            al = self.alive()
            if al and self.final_t is None and (self.n_alive_total() <= FINAL_N or
                                                max(b["body"].position.y for b in al) > self.c.stages[-1][1]):
                self.final_t = t
                w.events.append((t, "final", 0, 1.0))


class Cam:
    """Keeps leader + lava/last marble in the race band; zooms out (down to 0.62) when the field spreads."""

    def __init__(self):
        self.top, self.scale = START_Y - 500.0, 1.0
        self.danger = False

    def target(self, race):
        al = race.alive()
        band = VIEW_BOT - VIEW_TOP
        if race.finishers:
            return race.finish_y - band * 0.62 / 0.9, 0.9
        if not al:
            return self.top, self.scale
        lead = max(b["body"].position.y for b in al)
        last = min(b["body"].position.y for b in al)
        lo = min(last, race.lava_y + 40) - 140
        hi = lead + 260
        sc = min(1.0, band / max(1, hi - lo))
        if sc >= MIN_SCALE:
            self.danger = False
            return lo, sc
        # field too spread to show everything: stay on the leader (owner 2026-12-10: "ずっと先頭でいい"); eliminations
        # off-screen are still announced by the popup + the HUD roster
        self.danger = False
        sc = FOCUS_SCALE
        return hi - band / sc, sc

    def follow(self, race, dt, snap=False):
        top, sc = self.target(race)
        if snap:
            self.top, self.scale = top, sc
            return
        self.scale += (sc - self.scale) * min(1.0, 4.0 * dt)
        self.top += (top - self.top) * min(1.0, 9.0 * dt)

    def sx(self, x):
        return E.W / 2 + (x - (LEFT + RIGHT) / 2) * self.scale

    def sy(self, y):
        return VIEW_TOP + (y - self.top) * self.scale

    def apply(self, ctx):
        """Caller owns save()/restore() around this."""
        ctx.translate(E.W / 2, VIEW_TOP)
        ctx.scale(self.scale, self.scale)
        ctx.translate(-(LEFT + RIGHT) / 2, -self.top)

    def visible(self, p, margin=0):
        y = self.sy(p[1])
        return -margin <= y <= E.H + margin


def simulate(spec, frame_cb=None, max_t=60):
    race = Race(spec)
    w = race.w
    cam = Cam()
    cam.follow(race, 1 / E.FPS, snap=True)
    mon = E.WorldMonitor(vmax=5200, stuck_secs=4.0)
    win_guess = spec.get("_tuned", {}).get("winner_t")
    rank, leads = [], []
    end_after = None
    slow_run = [0.0, 0.0]   # current / longest stretch where the whole field crawls (median speed < 200 px/s)
    tv = 0.0
    while True:
        slow = win_guess is not None and win_guess - SLOW_BEFORE <= w.t <= win_guess + SLOW_AFTER
        for _ in range(SUB // SLOW_K if slow else SUB):
            race.substep()
        tv += 1 / E.FPS
        al = race.alive()
        if al and not race.finishers and w.t > 1.0:
            sp = sorted(b["body"].velocity.length for b in al)
            slow_run[0] = slow_run[0] + 1 / E.FPS if sp[len(sp) // 2] < 200 else 0.0
            slow_run[1] = max(slow_run[1], slow_run[0])
        if al and not race.finishers:  # leader with hysteresis (display/events only, never feeds physics)
            top = max(al, key=lambda b: b["body"].position.y)
            cur = rank[0] if rank else None
            if cur is None or w.balls[cur]["out"]:
                rank = [top["idx"]]
            elif top["idx"] != cur and top["body"].position.y > w.balls[cur]["body"].position.y + 40:
                rank = [top["idx"]]
                leads.append((w.t, top["idx"]))
                w.events.append((w.t, "lead", top["idx"], 1.0))
        if race.finishers and end_after is None:
            end_after = w.t + E.outro(spec, spec.get("end_hold", 2.4), 0.6, 0.9)[0]
        cam.follow(race, 1 / E.FPS)
        leader = w.balls[rank[0]] if rank and not race.finishers and not w.balls[rank[0]]["done"] else None
        if cam.danger:  # the camera is showing an elimination on purpose; the leader is shown again right after
            leader = None
        mon.check(w, cam if leader else None, leader)
        if frame_cb:
            frame_cb(race, cam, rank, slow, tv)
        if (end_after is not None and w.t >= end_after) or w.t > max_t or (not al and not race.finishers):
            break
    rep = mon.report(finished=bool(race.finishers))
    winner_t = w.balls[race.finishers[0]]["finish_t"] if race.finishers else None
    return {"race": race, "winner_t": winner_t, "report": rep, "leads": leads, "max_slow": round(slow_run[1], 2)}


def evaluate(r):
    race = r["race"]
    end_t = r["winner_t"] or 999
    n0 = len(race.w.balls)
    ev = [(t, 3.0 * n0 / max(2, n)) for (t, _, n) in race.outs]   # eliminations, bigger when few are left
    ev += [(t, 1.5) for (t, _) in r["leads"]]
    ev += [(t, 1.0) for t in race.gate_events]
    ev += [(t, 2.0) for (t, _) in race.saves]
    ev += [(t, 0.4) for (t, _) in race.boosts + race.kicks + race.unjam.kicks + race.springs]
    ev += [(t, 1.2) for (t, _) in race.warps]
    ev += [(t, 0.6) for (t, _) in race.machine_hits]
    ev = [(t, wt) for t, wt in ev if t <= end_t]
    rep = E.pacing([t for t, _ in ev], end_t, start=1.0)
    cl = E.climax([t for t, _ in ev], end_t, start=1.0, weights=[wt for _, wt in ev])
    rep.update(cl)
    outs = [t for (t, _, _) in race.outs]
    rep["outs"] = len(outs)
    rep["max_quiet_outs"] = round(max(b - a for a, b in zip([1.0] + outs, outs + [end_t])), 2) if outs else 99
    rep["lead_changes"] = len(r["leads"])
    rep["late_lead_changes"] = sum(1 for (t, _) in r["leads"] if t > 0.6 * end_t)
    rep["saves"] = len(race.saves)
    rep["max_slow"] = r.get("max_slow", 0.0)
    rep["unjams"] = len(race.unjam.kicks)
    rep["warps"] = len(race.warps)
    rep["machine_hits"] = len(race.machine_hits)
    rep["stages"] = list(race.order)
    out_t = {i: t for (t, i, _) in race.outs}
    # a rescue only pays off if the saved marble then lives on (not eaten again within 4 s)
    rep["wasted_saves"] = sum(1 for (t, i) in race.saves if out_t.get(i, 999) - t < 4.0)
    fin = race.finishers
    rep["margin"] = round(race.w.balls[fin[1]]["finish_t"] - race.w.balls[fin[0]]["finish_t"], 2) if len(fin) > 1 else 9.9
    rep["pacing_ok"] = bool(rep["pacing_ok"] and cl["climax_ok"] and rep["max_quiet"] <= 3.5
                            and rep["outs"] >= n0 - 2 and rep["max_quiet_outs"] <= 6.5
                            and rep["max_slow"] <= 1.2)   # no crawling field (owner 2026-12-10)
    return rep


def prepare(spec):
    """Search seed / course length / lava strength for a race that passes world checks + pacing/climax, finishes
    near target_seconds, and preferably has a close finish."""
    spec = dict(spec)
    if spec.get("sections") is not None and spec.get("_tuned"):
        return spec
    target = spec.get("target_seconds", 22)
    base = spec["seed"]
    best = None
    for k in range(12):
        for n_sec in range(5, 10):
            too_long = False
            for lk in (0.74, 0.80, 0.86):   # LAVA BLASTs delay eliminations: earlier schedules too
                sp = {**spec, "seed": base + k, "sections": n_sec, "last_out_frac": lk}
                r = simulate(sp, max_t=target + 15)
                if r["winner_t"] and r["winner_t"] > target + 5:
                    too_long = True
                if r["winner_t"] is None or not r["report"]["ok"]:
                    continue
                ev = evaluate(r)
                if not ev["pacing_ok"]:
                    continue
                # close finish, reversals late in the race and LAVA BLAST rescues that actually happened
                score = abs(r["winner_t"] - target) + min(ev["margin"], 2.0) * 2 - min(ev["climax_ratio"], 3) * 0.4 \
                    - min(ev["late_lead_changes"], 3) * 0.6 + ev["unjams"] * 0.15
                if best is None or score < best[0]:
                    best = (score, sp, r["winner_t"], ev)
            if too_long:
                break
        if best and best[0] < 1.0:
            break
    if best is None:
        raise RuntimeError("no valid course found")
    spec = best[1]
    spec["_tuned"] = {"winner_t": round(best[2], 4), **{k: best[3][k] for k in
                                                       ("max_quiet", "climax_ratio", "outs", "lead_changes",
                                                        "late_lead_changes", "saves", "wasted_saves", "margin", "unjams",
                                                        "max_slow")}}
    return spec


def sanity(spec):
    r = simulate(spec)
    rep = r["report"]
    rep["winner_t"] = r["winner_t"]
    rep.update(evaluate(r))
    rep["ok"] = bool(rep["ok"] and rep["pacing_ok"])
    return rep


# ------------------------------------------------------------------ render
NEON = (0.35, 0.85, 1.0)
GOLD = (1, 0.84, 0.2)


def _glow_line(ctx, a, b, width, rgb):
    ctx.set_line_cap(1)
    for wd, al in ((width + 16, 0.12), (width + 7, 0.25), (width, 1.0)):
        ctx.set_source_rgba(*rgb, al)
        ctx.set_line_width(wd)
        ctx.new_path(); ctx.move_to(*a); ctx.line_to(*b); ctx.stroke()


def _noise(n, rng):
    return rng.uniform(-1, 1, n).astype(np.float32)


def _twist_state(w):
    """Which course twists are acting right now (for on-screen effects): wind dir, gravity factor."""
    tw = w.tw
    wind = tw["wind"][1] if tw.get("wind") and w.t < tw["wind"][0] else 0.0
    g = w.space.gravity.y / tw["g0"][1] if tw["g0"][1] else 1.0
    return wind, g


def _twist_screen(ctx, w, tv):
    """Owner 2026-12-10 "ギミックが一回見ただけじゃわからん": the force itself is drawn while it acts.
    Wind = streaks blowing across the screen; low gravity = bubbles floating up; heavy gravity = streaks rushing down."""
    if not w.tw:
        return
    wind, g = _twist_state(w)
    if wind:
        d = 1.0 if wind > 0 else -1.0
        for k in range(22):
            y = E.H * ((k * 0.137 + 0.05) % 1.0)
            L = 140 + 90 * (k % 3)
            x = ((k * 211 + tv * 1700 * abs(wind)) % (E.W + 2 * L)) - L
            if d < 0:
                x = E.W - x
            ctx.set_source_rgba(0.85, 0.97, 1.0, 0.35 + 0.2 * (k % 2))
            ctx.set_line_width(5 + 3 * (k % 2))
            ctx.new_path(); ctx.move_to(x, y); ctx.line_to(x - d * L, y); ctx.stroke()
    if g < 0.9:
        for k in range(16):
            x = (k * 173) % E.W + 20 * math.sin(tv * 2 + k)
            y = E.H - ((k * 251 + tv * 160) % E.H)
            ctx.new_path(); ctx.set_source_rgba(0.6, 0.8, 1.0, 0.25)
            ctx.set_line_width(3); ctx.arc(x, y, 10 + (k % 4) * 5, 0, 2 * math.pi); ctx.stroke()
    elif g > 1.2:
        for k in range(18):
            x = (k * 157 + 40) % E.W
            y = ((k * 263 + tv * 2600) % (E.H + 300)) - 300
            ctx.set_source_rgba(1.0, 0.5, 0.4, 0.22)
            ctx.set_line_width(5)
            ctx.new_path(); ctx.move_to(x, y); ctx.line_to(x, y + 160); ctx.stroke()


def _twist_chip(ctx, w, tv):
    """Word-free badges under the HUD band, one pictogram per twist; the one acting right now glows and pulses."""
    wind, g = _twist_state(w)
    keys = w.tw["keys"]
    sz, gap = 76, 96
    x0 = E.W / 2 - gap * (len(keys) - 1) / 2
    soon = {E.LABEL_KEY.get(ev[2]): f for ev, f in E.upcoming(w)}   # telegraph (12-15): countdown ring on the chip
    for j, k in enumerate(keys):
        if k in soon:
            E.countdown_ring(ctx, x0 + j * gap, 520, sz * 0.62, soon[k], width=7)
        on = (k == "wind" and wind) or (k == "low_gravity" and g < 0.9) or (k == "heavy_end" and g > 1.2) or \
            k in ("bouncy", "tiny") or (k == "rocket" and any(b.get("rkt_until", -1) > w.t for b in w.balls))
        pulse = 1 + 0.12 * math.sin(tv * 12) if on and k not in ("bouncy", "tiny") else 1.0
        rgb = (0.45, 1.0, 0.95) if on else (0.45, 0.6, 0.65)
        E.draw_icon(ctx, k, x0 + j * gap, 520, sz * pulse, tv, rgb, alpha=1.0 if on else 0.7,
                    d=-1.0 if (k == "wind" and wind < 0) else 1.0)


STEEL = (0.78, 0.8, 0.86)
HAZ = (1.0, 0.82, 0.1)


def _draw_motors(ctx, race, t, wall, view0, view1):
    """The machines are drawn big and mechanical (steel, hazard stripes, hubs) so a muted first-time viewer sees at
    once that the course is MOVING: the wrecking ball leaves a ghost of its swing, pistons show their rods,
    flippers glow while they flick, tilters stand on a hub, the sliding floor's hole is lit."""
    for m in race.c.motors:
        b = m["body"]
        k = m["kind"]
        fl = max(0.0, 1 - (t - m["flash"]) / 0.25)
        if k == "hammer":
            px, py = m["piv"]
            if py > view1 or py + m["L"] + m["R"] < view0:
                continue
            for g in (2, 1):   # ghost of the swing (motion blur)
                a_ = b.angle - b.angular_velocity * 0.035 * g
                hx, hy = px - m["L"] * math.sin(a_), py + m["L"] * math.cos(a_)
                ctx.new_path(); ctx.set_source_rgba(*STEEL, 0.10 * (3 - g)); ctx.arc(hx, hy, m["R"], 0, 2 * math.pi); ctx.fill()
            hx, hy = px - m["L"] * math.sin(b.angle), py + m["L"] * math.cos(b.angle)
            ctx.set_line_cap(1)
            ctx.set_source_rgb(0.45, 0.47, 0.52); ctx.set_line_width(22)
            ctx.new_path(); ctx.move_to(px, py); ctx.line_to(hx, hy); ctx.stroke()
            ctx.set_source_rgb(*STEEL); ctx.set_line_width(5)
            ctx.set_dash([14, 10]); ctx.new_path(); ctx.move_to(px, py); ctx.line_to(hx, hy); ctx.stroke(); ctx.set_dash([])
            ctx.new_path(); ctx.set_source_rgb(0.3, 0.3, 0.35); ctx.rectangle(px - 46, py - 26, 92, 22); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*STEEL); ctx.arc(px, py, 16, 0, 2 * math.pi); ctx.fill()
            R = m["R"] * (1 + 0.1 * fl)
            g_ = E.cairo.RadialGradient(hx - R * 0.35, hy - R * 0.35, R * 0.1, hx, hy, R)
            g_.add_color_stop_rgb(0, 0.95, 0.95, 1.0)
            g_.add_color_stop_rgb(0.5, 0.45 + 0.5 * fl, 0.47, 0.55)
            g_.add_color_stop_rgb(1, 0.15, 0.15, 0.2)
            ctx.new_path(); ctx.set_source(g_); ctx.arc(hx, hy, R, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgba(*HAZ, 0.9); ctx.set_line_width(7)
            ctx.arc(hx, hy, R - 4, 0, 2 * math.pi); ctx.stroke()
        elif k == "piston":
            ux, uy = m["u"]
            nx, ny = m["n"]
            o = b.position
            if o.y + 80 < view0 or o.y - 160 > view1:
                continue
            P = lambda s, h: (o.x + ux * s + nx * h, o.y + uy * s + ny * h)   # noqa: E731
            ctx.save()
            ctx.rectangle(LEFT, view0, RIGHT - LEFT, view1 - view0); ctx.clip()
            pts = [P(-m["back"], 0), P(m["front"], 0), P(m["front"], m["Hb"]), P(-m["back"], m["Hb"])]
            ctx.new_path(); ctx.move_to(*pts[0])
            for q in pts[1:]:
                ctx.line_to(*q)
            ctx.close_path(); ctx.set_source_rgb(0.5, 0.53, 0.6); ctx.fill()
            ctx.new_path(); ctx.move_to(*P(-m["back"], m["Hb"] * 0.5)); ctx.line_to(*P(m["front"] - 60, m["Hb"] * 0.5))
            ctx.set_source_rgb(0.85, 0.87, 0.93); ctx.set_line_width(10); ctx.stroke()   # piston rod
            # hazard-striped ram head (yellow/black), the part that does the shoving
            fw = 70.0
            for j in range(6):
                s0, s1 = m["front"] - fw + fw * j / 6, m["front"] - fw + fw * (j + 1) / 6
                ctx.new_path(); ctx.move_to(*P(s0, 0)); ctx.line_to(*P(s1, 0)); ctx.line_to(*P(s1, m["Hb"]))
                ctx.line_to(*P(s0, m["Hb"])); ctx.close_path()
                ctx.set_source_rgb(*(HAZ if j % 2 == 0 else (0.1, 0.1, 0.1))); ctx.fill()
            if b.velocity.dot((ux, uy)) > 300:   # firing: speed lines behind the ram
                for q in range(3):
                    hh = m["Hb"] * (0.25 + 0.25 * q)
                    ctx.new_path(); ctx.move_to(*P(m["front"] - fw - 20, hh)); ctx.line_to(*P(m["front"] - fw - 150, hh))
                    ctx.set_source_rgba(1, 1, 1, 0.6); ctx.set_line_width(5); ctx.stroke()
            ctx.set_source_rgba(*STEEL, 0.9); ctx.set_line_width(4)
            ctx.new_path(); ctx.move_to(*P(-m["back"], m["Hb"])); ctx.line_to(*P(m["front"], m["Hb"])); ctx.stroke()
            if fl > 0:
                ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.5 * fl)
                ctx.move_to(*pts[1]); ctx.line_to(*pts[2]); ctx.set_line_width(14); ctx.stroke()
            ctx.restore()
        elif k == "flipper":
            px, py = m["piv"]
            if py + 200 < view0 or py - 200 > view1:
                continue
            ang = b.angle
            tx, ty = px + m["sgn"] * m["L"] * math.cos(ang), py + m["sgn"] * m["L"] * math.sin(ang)
            on = m["flicking"](t)[1]
            col = (1.0, 0.95, 0.4) if on else (1.0, 0.3, 0.3)
            ctx.set_line_cap(1)
            for wd, al in ((52, 0.15 + 0.25 * on), (34, 1.0)):
                ctx.set_source_rgba(*col, al); ctx.set_line_width(wd)
                ctx.new_path(); ctx.move_to(px, py); ctx.line_to(tx, ty); ctx.stroke()
            ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(8)
            ctx.new_path(); ctx.move_to(px, py); ctx.line_to(px + (tx - px) * 0.8, py + (ty - py) * 0.8); ctx.stroke()
            ctx.new_path(); ctx.set_source_rgb(0.25, 0.25, 0.3); ctx.arc(px, py, 22, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*STEEL); ctx.arc(px, py, 10, 0, 2 * math.pi); ctx.fill()
        elif k == "tilter":
            o = b.position
            if o.y + 200 < view0 or o.y - 200 > view1:
                continue
            ang, hf = b.angle, m["half"]
            ax_, ay_ = o.x - hf * math.cos(ang), o.y - hf * math.sin(ang)
            bx_, by_ = o.x + hf * math.cos(ang), o.y + hf * math.sin(ang)
            ctx.new_path(); ctx.set_source_rgb(0.3, 0.3, 0.36)   # stand
            ctx.move_to(o.x, o.y); ctx.line_to(o.x - 46, o.y + 90); ctx.line_to(o.x + 46, o.y + 90); ctx.close_path(); ctx.fill()
            _glow_line(ctx, (ax_, ay_), (bx_, by_), 22, (1.0, 0.6, 0.2))
            low = (ax_, ay_) if ay_ > by_ else (bx_, by_)   # the end that is going down glows
            ctx.new_path(); ctx.set_source_rgba(1, 0.95, 0.5, 0.35 + 0.3 * abs(math.sin(ang * 2)))
            ctx.arc(low[0], low[1], 26, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*STEEL); ctx.arc(o.x, o.y, 14, 0, 2 * math.pi); ctx.fill()
        elif k == "slider":
            o = b.position
            if o.y + 60 < view0 or o.y - m["drop"] - 60 > view1:
                continue
            gp, dr = m["gap"] / 2, m["drop"]
            ctx.save()
            ctx.rectangle(LEFT, view0, RIGHT - LEFT, view1 - view0); ctx.clip()
            for sgn in (-1, 1):
                a_ = (o.x + sgn * gp, o.y)
                b_ = (o.x + sgn * 1000, o.y - dr)
                ctx.set_line_cap(0)
                ctx.set_source_rgb(0.45, 0.48, 0.56); ctx.set_line_width(34)
                ctx.new_path(); ctx.move_to(*a_); ctx.line_to(*b_); ctx.stroke()
                ctx.set_source_rgba(*HAZ, 0.95); ctx.set_line_width(16)   # stripes travel with the plate
                ctx.set_dash([34, 30]); ctx.new_path(); ctx.move_to(*a_); ctx.line_to(*b_); ctx.stroke(); ctx.set_dash([])
            vx = b.velocity.x
            for sgn in (-1, 1):   # the hole's lit edges + an arrow showing where it is running
                ctx.new_path(); ctx.set_source_rgb(0.4, 1.0, 0.55); ctx.arc(o.x + sgn * gp, o.y, 20, 0, 2 * math.pi); ctx.fill()
            d = 1 if vx > 0 else -1
            ax0 = o.x + d * (gp + 50)
            ctx.set_source_rgba(0.4, 1.0, 0.55, min(1.0, abs(vx) / 500)); ctx.set_line_width(8); ctx.set_line_join(1)
            for q in range(2):
                xx = ax0 + d * q * 30
                ctx.new_path(); ctx.move_to(xx - d * 12, o.y + 34); ctx.line_to(xx + d * 6, o.y + 48); ctx.line_to(xx - d * 12, o.y + 62); ctx.stroke()
            ctx.restore()


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec["seed"])
    nrng = np.random.default_rng(spec["seed"] + 7)
    is_c = spec.get("participants") == "countries"
    hook = spec.get("hook_text", "PICK YOUR COUNTRY" if is_c else "PICK YOUR MARBLE")
    end_text = spec.get("end_text", "Did your pick make it?")
    cta_text = spec.get("cta_text", "SUBSCRIBE for a new race every day")
    st = {"ev": 0, "trail": {}, "win_v": None, "final_v": None, "snapped": set(), "out_v": {}}
    twk = list(spec.get("twists") or [])
    bouncy = "bouncy" in twk
    th = THEMES[theme_of(spec)]
    wall = th["wall"]
    vev = []
    pops = []

    def popup(text, x, y, rgb, life, size):
        """Popups never pile on top of each other: shift down while a recent one is near."""
        for (pt, px, py) in pops:
            if tv_now[0] - pt < 0.6 and abs(px - x) < 380 and abs(py - y) < 70:
                y = py + 75
        pops.append((tv_now[0], x, y))
        del pops[:-6]
        fx.popup(text, x, y, rgb, life=life, size=size)

    tv_now = [0.0]

    belt_keys, spring_keys = set(), set()

    def frame(race, cam, rank, slow, tv):
        tv_now[0] = tv
        w = race.w
        if not belt_keys and not spring_keys:
            belt_keys.update((bt["a"], bt["b"], 9) for bt in race.c.belts)
            spring_keys.update((sp["a"], sp["b"], 9) for sp in race.c.springs)
        for e in w.events[st["ev"]:]:
            et, kind, idx, s = e
            b = w.balls[idx] if kind in ("boost", "bump", "out", "finish", "save", "lead", "unjam", "hit", "warp", "spring",
                                         "machine") else None
            if b is not None:
                p = b["body"].position
                x, y = cam.sx(p.x), cam.sy(p.y)
            if kind == "hit":
                vev.append((tv, "hit", idx, s))
                if bouncy and s > 0.45 and not b["out"] and not b["done"]:   # make the rubber visible on every big bounce
                    fx.ring(x, y, (0.45, 1.0, 0.95), r0=b["r"] * cam.scale, r1=b["r"] * cam.scale + 70, life=0.3, width=7)
                    if tv - st.get("boing", -9) > 1.6 and tv > 2.2:
                        st["boing"] = tv
                        vev.append((tv, "boing", idx, 1))
            elif kind == "unjam":
                show = tv - st.get("unjam_pop", -9) > 0.9
                if show:
                    st["unjam_pop"] = tv
                E.unjam_fx(fx, x, y, b["r"] * cam.scale, show_text=show)
                vev.append((tv, "unjam", idx, 1))
            elif kind == "boost":
                fx.burst(x, y, [GOLD, (1, 1, 1)], n=10, speed=(200, 500), life=(0.2, 0.4), size=(3, 6), gravity=0)
                if tv - st.get("boost_pop", -9) > 0.5 and tv > 1.3 and tv - max(st["out_v"].values(), default=-9) > 0.9:  # one popup at a time (no text pile-ups)
                    st["boost_pop"] = tv
                    # owner 2026-12-16: no small floating pictograms (noise); the pad's own flash + the speed-up read
                    fx.ring(x, y, GOLD, r0=20, r1=110, life=0.3, width=8)
                vev.append((tv, "boost", idx, 1))
            elif kind == "warp":
                pt = race.c.portals[s]
                ix, iy = cam.sx(pt["in"][0]), cam.sy(pt["in"][1])
                fx.ring(ix, iy, (1.0, 0.55, 0.1), r0=10, r1=150, life=0.35, width=8)
                fx.ring(x, y, (0.3, 0.75, 1.0), r0=150, r1=10, life=0.35, width=8)
                fx.burst(x, y, [(0.3, 0.75, 1.0), (1, 1, 1)], n=22, speed=(250, 700), life=(0.25, 0.5), size=(3, 7), gravity=0)
                fx.shake(5, 0.12)
                vev.append((tv, "warp", idx, 1))
            elif kind == "machine":   # a machine hit a marble: sparks + shake sized to the machine
                mk = race.c.motors[int(s)]["kind"]
                if mk == "hammer":
                    fx.burst(x, y, [(1, 1, 1), HAZ, (0.8, 0.85, 1.0)], n=30, speed=(400, 1000), life=(0.25, 0.5), size=(3, 8), gravity=0)
                    fx.ring(x, y, (1, 1, 1), r0=20, r1=160, life=0.3, width=9)
                    fx.shake(11, 0.2)
                    E.moment("hit", x, y)
                    vev.append((tv, "smash", idx, 1))
                elif mk == "flipper":
                    fx.burst(x, y, [(1.0, 0.95, 0.4), (1, 1, 1)], n=14, speed=(250, 650), life=(0.2, 0.4), size=(3, 6), gravity=0)
                    fx.shake(5, 0.1)
                    vev.append((tv, "flip", idx, 1))
                else:
                    fx.burst(x, y, [HAZ, (1, 1, 1)], n=14, speed=(250, 600), life=(0.2, 0.35), size=(3, 6), gravity=0)
                    fx.shake(6, 0.12)
                    vev.append((tv, "push", idx, 1))
            elif kind == "spring":
                fx.burst(x, y, [(1.0, 0.7, 0.2), (1, 1, 1)], n=10, speed=(200, 500), life=(0.2, 0.35), size=(3, 6), gravity=0)
                vev.append((tv, "spring", idx, 1))
            elif kind == "bump":
                fx.burst(x, y, [(1, 0.3, 0.8), (1, 1, 1)], n=12, speed=(250, 650), life=(0.2, 0.4), size=(3, 6), gravity=0)
                fx.shake(4, 0.12)
                vev.append((tv, "bump", idx, 1))
            elif kind == "lead":
                vev.append((tv, "lead", idx, 1))
                st["lead_pending"] = (tv, idx)   # shown a moment later, only if nothing else is on screen
            elif kind == "save":
                st["save_v"] = tv
                fx.burst(x, y, [(1, 0.5, 0.1), (1, 0.85, 0.3), (1, 1, 1)], n=60, speed=(400, 1100), life=(0.3, 0.6))
                fx.ring(x, y, (1, 0.6, 0.1), r1=280, life=0.5, width=12)
                fx.shake(12, 0.25)
                fx.icon("SAVE", min(max(x, 140), E.W - 140), max(y - 110, VIEW_TOP + 70), size=120,
                        rgb=(1, 0.75, 0.2), life=1.0)   # shield mark: rescued (no words, owner 2026-12-14)
                E.moment("save", x, y)
                vev.append((tv, "save", idx, 1))
            elif kind == "gate_hold":
                vev.append((tv, "gate_hold", 0, 1))
            elif kind == "gate_open":
                g = next(g for g in race.c.gates if g["open"] == et)
                gx, gy = cam.sx(g["cx"]), cam.sy(g["y"])
                fx.ring(gx, gy, (0.3, 1, 0.5), r1=260, life=0.45, width=10)
                fx.icon("GO", gx, gy - 100, size=110, rgb=(0.3, 1, 0.5), life=0.7)
                st["gate_v"] = tv
                fx.shake(6, 0.15)
                vev.append((tv, "gate_open", 0, 1))
            elif kind == "out":
                # flag respect rule: the marble rises out of the lava whole and fades (no flag-coloured debris)
                fx.knockout(b["part"], x, y, b["r"], 0.0, -260.0, rgb=(1, 0.4, 0.1), ring=200)
                fx.shake(10 if s > 3 else 16, 0.25)
                popup(f"{b['part']['name']} OUT!", min(max(x, 270), E.W - 270),
                      min(max(y + 100, VIEW_TOP + 90), 1400), (1, 0.45, 0.2), 0.9, 54)
                st["out_v"][idx] = tv
                vev.append((tv, "out", idx, s))
                E.moment("ko", x, y)
            elif kind == "twist":
                E.twist_fx(fx, s)
                st["twist_v"] = tv
                vev.append((tv, "twist", 0, 1))
            elif kind == "final":
                st["final_v"] = tv
                vev.append((tv, "final", 0, 1))
            elif kind == "finish" and s == 1:
                st["win_v"] = tv
                fx.confetti(x, y, E.flag_colors(b["part"]) + [GOLD], n=120)
                fx.ring(x, y, GOLD, r1=460, life=0.6, width=14)
                fx.shake(16, 0.35)
                vev.append((tv, "win", idx, 1))
        st["ev"] = len(w.events)
        lp = st.get("lead_pending")
        if lp and not race.finishers:
            busy = max(list(st["out_v"].values()) + [st.get("save_v", -9), st.get("gate_v", -9), st.get("lead_pop", -9),
                                                st.get("twist_v", -9) + 0.8])
            cur = rank[0] if rank else None
            if tv - lp[0] > 1.0 or cur != lp[1] or w.balls[lp[1]]["done"]:
                st["lead_pending"] = None
            elif tv > 2.0 and tv - lp[0] >= 0.2 and tv - busy > 0.8 and not (
                    len(race.outs) < len(race.sched) and 0 < race.sched[len(race.outs)] - w.t < 0.8):  # an OUT is due
                st["lead_pending"], st["lead_pop"] = None, tv
                p_ = w.balls[lp[1]]["body"].position
                x, y = cam.sx(p_.x), cam.sy(p_.y)
                fx.ring(x, y, GOLD, r1=150, life=0.35, width=8)
                E.moment("lead", x, y)
                popup("NEW LEADER!", min(max(x, 230), E.W - 230), max(y - 90, VIEW_TOP + 60), GOLD, 0.7, 50)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        # ---- background: gradient + parallax speed lines
        g = E.cairo.LinearGradient(0, 0, 0, E.H)
        g.add_color_stop_rgb(0, *th["bg"][0])
        g.add_color_stop_rgb(1, *th["bg"][1])
        ctx.set_source(g); ctx.paint()
        ctx.set_line_width(3)
        off = (cam.top * cam.scale * 0.5) % 160
        for k in range(14):
            yy = -off + k * 160
            ctx.set_source_rgba(0.5, 0.6, 1.0, 0.06)
            ctx.new_path(); ctx.move_to(0, yy); ctx.line_to(E.W, yy + 60); ctx.stroke()
        _twist_screen(ctx, w, tv)
        ctx.save()            # ONE save per restore below (12-10: cam.apply used to save a 2nd time, so every frame
        ctx.translate(dx, dy)  # leaked its shake offset and the whole video drifted sideways: "真ん中ズレてる")
        cam.apply(ctx)
        t = w.t
        view0, view1 = cam.top - VIEW_TOP / cam.scale - 100, cam.top + (E.H - VIEW_TOP) / cam.scale + 100
        for (a, b_, rad) in w.statics:
            if max(a[1], b_[1]) < view0 or min(a[1], b_[1]) > view1:
                continue
            if (a, b_, rad) in belt_keys or (a, b_, rad) in spring_keys:
                continue   # drawn below as a belt / spring
            _glow_line(ctx, a, b_, 2 * rad, wall)
        for (cc, rad) in getattr(w, "pegs", []):
            if view0 < cc[1] < view1:
                ctx.new_path(); ctx.set_source_rgba(*wall, 0.25); ctx.arc(cc[0], cc[1], rad + 6, 0, 2 * math.pi); ctx.fill()
                ctx.new_path(); ctx.set_source_rgb(*th["pin"]); ctx.arc(cc[0], cc[1], rad, 0, 2 * math.pi); ctx.fill()
        for bt in race.c.belts:   # conveyor: dark belt, bright treads running downhill, rollers at both ends
            (ax, ay), (bx, by) = bt["a"], bt["b"]
            if max(ay, by) < view0 or min(ay, by) > view1:
                continue
            L = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / L, (by - ay) / L
            ctx.set_line_cap(1)
            ctx.set_source_rgba(*wall, 0.25); ctx.set_line_width(40)
            ctx.new_path(); ctx.move_to(ax, ay); ctx.line_to(bx, by); ctx.stroke()
            ctx.set_source_rgb(0.12, 0.12, 0.16); ctx.set_line_width(26)
            ctx.new_path(); ctx.move_to(ax, ay); ctx.line_to(bx, by); ctx.stroke()
            ph = (t * bt["speed"]) % 60
            ctx.set_source_rgb(*wall); ctx.set_line_width(6)
            d = ph
            while d < L:
                px, py = ax + ux * d, ay + uy * d
                ctx.new_path(); ctx.move_to(px - uy * 11, py + ux * 11); ctx.line_to(px + uy * 11 + ux * 8, py - ux * 11 + uy * 8)
                ctx.stroke()
                d += 60
            for (rx, ry) in ((ax, ay), (bx, by)):
                ctx.new_path(); ctx.set_source_rgb(0.85, 0.85, 0.9); ctx.arc(rx, ry, 16, 0, 2 * math.pi); ctx.fill()
                ang = t * bt["speed"] / 16
                ctx.new_path(); ctx.set_source_rgb(0.2, 0.2, 0.25); ctx.set_line_width(4)
                ctx.move_to(rx - 12 * math.cos(ang), ry - 12 * math.sin(ang)); ctx.line_to(rx + 12 * math.cos(ang), ry + 12 * math.sin(ang)); ctx.stroke()
        for sp_ in race.c.springs:   # spring pad: coil under a bright plate that kicks when hit
            (ax, ay), (bx, by) = sp_["a"], sp_["b"]
            if max(ay, by) < view0 or min(ay, by) > view1:
                continue
            fl = max(0.0, 1 - (t - sp_["flash"]) / 0.25)
            L = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / L, (by - ay) / L
            nx, ny = -uy, ux
            if ny > 0:
                nx, ny = -nx, -ny
            depth = 40 * (1 - 0.45 * fl)   # coil (side view: loops) squashes when it fires
            ctx.set_source_rgb(0.8, 0.82, 0.9); ctx.set_line_width(5)
            for q in range(6):
                f = (q + 0.5) / 6
                px, py = ax + (bx - ax) * f - nx * depth * 0.5, ay + (by - ay) * f - ny * depth * 0.5
                ctx.save(); ctx.translate(px, py); ctx.rotate(math.atan2(ny, nx)); ctx.scale(depth / 2, 13)
                ctx.new_path(); ctx.arc(0, 0, 1, 0, 2 * math.pi); ctx.restore(); ctx.stroke()
            ctx.set_source_rgb(0.3, 0.3, 0.36); ctx.set_line_width(10)
            ctx.new_path(); ctx.move_to(ax - nx * depth, ay - ny * depth); ctx.line_to(bx - nx * depth, by - ny * depth); ctx.stroke()
            col = (1.0, 0.55 + 0.45 * fl, 0.15 + 0.85 * fl)
            _glow_line(ctx, (ax + nx * 4, ay + ny * 4), (bx + nx * 4, by + ny * 4), 16, col)
        for pt in race.c.portals:   # warp portals: swirling rings, entry orange -> exit blue
            for (key, (px, py), col) in (("in", pt["in"], (1.0, 0.55, 0.1)), ("out", pt["out"], (0.3, 0.75, 1.0))):
                if not (view0 < py < view1):
                    continue
                fl = max(0.0, 1 - (t - pt["flash"]) / 0.35)
                R = pt["r"] * (1 + 0.15 * fl)
                ctx.new_path(); ctx.set_source_rgba(0.02, 0.0, 0.06, 0.9); ctx.arc(px, py, R, 0, 2 * math.pi); ctx.fill()
                for q in range(3):
                    a0 = t * (6 if key == "in" else -6) + q * 2.1
                    ctx.new_path(); ctx.set_source_rgba(*col, 0.9 - 0.25 * q); ctx.set_line_width(8 - 2 * q)
                    ctx.arc(px, py, R - 6 - q * 14, a0, a0 + 4.2); ctx.stroke()
                ctx.new_path(); ctx.set_source_rgba(*col, 0.35 + 0.5 * fl); ctx.set_line_width(5)
                ctx.arc(px, py, R + 6, 0, 2 * math.pi); ctx.stroke()
        for pd in race.c.pads:  # boost pads: animated chevrons pointing downhill
            (ax, ay), (bx, by) = pd["a"], pd["b"]
            ux, uy = pd["u"]
            nx, ny = pd["n"]
            fl = max(0.0, 1 - (t - pd["flash"]) / 0.3)
            ctx.set_line_width(8)
            ctx.set_line_join(1)
            for j in range(4):
                f = (j + 0.5) / 4
                px, py = ax + (bx - ax) * f + nx * 22, ay + (by - ay) * f + ny * 22
                on = ((t * 4 - j * 0.25) % 1) < 0.5
                ctx.set_source_rgba(1, 0.84 + 0.16 * fl, 0.2 + 0.8 * fl, 1.0 if (on or fl > 0) else 0.45)
                ctx.new_path()
                ctx.move_to(px - ux * 14 + nx * 14, py - uy * 14 + ny * 14)
                ctx.line_to(px + ux * 10, py + uy * 10)
                ctx.line_to(px - ux * 14 - nx * 14, py - uy * 14 - ny * 14)
                ctx.stroke()
        for bm in race.c.bumpers:
            fl = max(0.0, 1 - (t - bm["flash"]) / 0.25)
            (cx, cy), rad = bm["c"], bm["r"]
            rr = rad * (1 + 0.18 * fl)
            ctx.new_path(); ctx.set_source_rgba(1, 0.3, 0.8, 0.25 + 0.4 * fl); ctx.arc(cx, cy, rr + 14, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(1, 0.3 + 0.7 * fl, 0.8 + 0.2 * fl); ctx.arc(cx, cy, rr, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(0.15, 0.02, 0.15); ctx.arc(cx, cy, rr * 0.55, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(1, 0.85, 1); ctx.arc(cx, cy, rr * 0.3, 0, 2 * math.pi); ctx.fill()
        _draw_motors(ctx, race, t, wall, view0, view1)
        for (body, seg) in w.kinematics:
            if not body.space:
                continue
            a = body.local_to_world(seg.a); b_ = body.local_to_world(seg.b)
            if body.body_type == pymunk.Body.KINEMATIC and body.angular_velocity == 0:
                continue
            _glow_line(ctx, (a.x, a.y), (b_.x, b_.y), 2 * seg.radius, (0.75, 0.55, 1.0))
            ctx.new_path(); ctx.set_source_rgb(1, 1, 1); ctx.arc(body.position.x, body.position.y, 10, 0, 2 * math.pi); ctx.fill()
        for gt in race.c.gates:
            if gt["open"] is None:
                blink = gt["first"] is not None and int((t - gt["first"]) * 8) % 2 == 0
                col = (1, 0.8, 0.2) if blink else (1, 0.2, 0.2)
                _glow_line(ctx, (gt["cx"] - gt["gap"] / 2 - 14, gt["y"]), (gt["cx"] + gt["gap"] / 2 + 14, gt["y"]), 18, col)
                if gt["first"] is not None:
                    left = max(0.0, GATE_HOLD - (t - gt["first"]))
                    dots = int(math.ceil(left / GATE_HOLD * 3))
                    for j in range(3):
                        ctx.new_path()
                        ctx.set_source_rgb(*((1, 0.25, 0.2) if j < dots else (0.3, 0.3, 0.35)))
                        ctx.arc(gt["cx"] - 50 + 50 * j, gt["y"] + 48, 13, 0, 2 * math.pi); ctx.fill()
        sq = 40  # finish line
        for i, x in enumerate(range(LEFT, RIGHT, sq)):
            for row in range(2):
                ctx.set_source_rgb(*((1, 1, 1) if (i + row) % 2 else (0.08, 0.08, 0.08)))
                ctx.rectangle(x, race.finish_y + row * sq, sq, sq); ctx.fill()
        lead_idx = race.finishers[0] if race.finishers else (rank[0] if rank else None)
        rocket_next = {}
        for ev, f in E.upcoming(w):   # same pick as engine._twist_tick: the marbles nearest the lava
            if ev[1] == "rocket":
                al_ = sorted(E._live(w), key=lambda b: b["body"].position.y)
                for b in al_[:min(int(ev[3] or 1), max(0, len(al_) - 1))]:
                    rocket_next[b["idx"]] = f
        for b in w.balls:  # motion trails
            if b["out"]:
                continue
            p = b["body"].position
            tr = st["trail"].setdefault(b["idx"], [])
            tr.append((p.x, p.y))
            del tr[:-10]
            col = E.flag_colors(b["part"])[0]
            spd = b["body"].velocity.length
            for j, (x, y) in enumerate(tr[:-1]):
                ctx.new_path()
                ctx.set_source_rgba(*col, (0.04 + 0.05 * j) * min(1.0, spd / 900))
                ctx.arc(x, y, b["r"] * (0.4 + 0.06 * j), 0, 2 * math.pi); ctx.fill()
        for b in w.balls:
            if b["out"]:
                continue
            p = b["body"].position
            sh = w.t - b.get("saved_t", -99)
            if sh <= SHIELD_S:   # LAVA BLAST shield: flickering fire aura while it surfs the lava
                a_ = 0.35 + 0.25 * math.sin(tv * 30) if sh > SHIELD_S - 0.8 else 0.55
                ctx.new_path(); ctx.set_source_rgba(1, 0.55, 0.1, a_); ctx.arc(p.x, p.y, b["r"] * 1.7, 0, 2 * math.pi); ctx.fill()
                ctx.new_path(); ctx.set_source_rgba(1, 0.9, 0.4, 0.9); ctx.set_line_width(4)
                ctx.arc(p.x, p.y, b["r"] * 1.7, 0, 2 * math.pi); ctx.stroke()
            if rocket_next.get(b["idx"]) is not None:   # telegraph (12-15): who gets the next rocket, countdown
                E.countdown_ring(ctx, p.x, p.y, b["r"] + 18, rocket_next[b["idx"]], (1.0, 0.55, 0.15), 7)
            if b.get("rkt_until", -1) > w.t:   # LAST-PLACE ROCKET: flame jet behind the marble along its path
                v = b["body"].velocity
                vl = max(v.length, 1.0)
                ux, uy = v.x / vl, v.y / vl
                for j in range(7):
                    L = b["r"] * (1.2 + 0.55 * j) * (1 + 0.15 * math.sin(tv * 40 + j))
                    rr = b["r"] * (0.95 - 0.11 * j)
                    ctx.new_path()
                    ctx.set_source_rgba(1.0, 0.9 - 0.1 * j, 0.35 - 0.04 * j, 0.85 - 0.1 * j)
                    ctx.arc(p.x - ux * L, p.y - uy * L, max(3.0, rr), 0, 2 * math.pi); ctx.fill()
            if bouncy:   # rubber marbles: a springy cyan rim that wobbles
                ctx.new_path(); ctx.set_source_rgba(0.45, 1.0, 0.95, 0.7); ctx.set_line_width(5)
                ctx.arc(p.x, p.y, b["r"] + 4 + 2 * math.sin(tv * 18 + b["idx"]), 0, 2 * math.pi); ctx.stroke()
            if b["idx"] == lead_idx and tv > 1.8:
                ctx.new_path(); ctx.set_source_rgba(*GOLD, 0.95); ctx.set_line_width(7)
                ctx.arc(p.x, p.y, b["r"] + 10, 0, 2 * math.pi); ctx.stroke()
            E.disc(ctx, b["part"], p.x, p.y, b["r"], 1.0, b["body"].angle)
        ly = race.lava_y  # lava
        if ly > view0 - 100:
            ctx.new_path()
            ctx.move_to(LEFT - 300, view0 - 3000)
            ctx.line_to(RIGHT + 300, view0 - 3000)
            for k in range(0, 41):
                x = RIGHT + 300 - k * (RIGHT - LEFT + 600) / 40
                ctx.line_to(x, ly + 14 * math.sin(x / 55 + t * 7) + 8 * math.sin(x / 23 - t * 11))
            ctx.close_path()
            lg = E.cairo.LinearGradient(0, ly - 500, 0, ly + 20)
            lg.add_color_stop_rgb(0, 0.45, 0.02, 0.0)
            lg.add_color_stop_rgb(0.8, 0.95, 0.25, 0.02)
            lg.add_color_stop_rgb(1, 1.0, 0.75, 0.2)
            ctx.set_source(lg); ctx.fill()
            for k in range(8):
                bx_ = LEFT + ((k * 137 + int(t * 60) * 7) % (RIGHT - LEFT))
                by_ = ly - 30 - ((k * 53 + t * 120) % 160)
                ctx.new_path(); ctx.set_source_rgba(1, 0.8, 0.3, 0.6); ctx.arc(bx_, by_, 6 + k % 3 * 3, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgba(1, 0.5, 0.1, 0.22)
            ctx.rectangle(LEFT - 300, ly, RIGHT - LEFT + 600, 80); ctx.fill()
        ctx.restore()
        ctx.save(); ctx.translate(dx, dy); fx.draw(ctx); ctx.restore()
        fin_on = st["final_v"] is not None and st["win_v"] is None
        if fin_on:
            k = tv - st["final_v"]
            pulse = 0.5 + 0.5 * math.sin(k * (7 + 4 * k))
            ctx.set_source_rgba(1, 0.15, 0.1, 0.25 + 0.4 * pulse)
            ctx.set_line_width(28); ctx.rectangle(0, 0, E.W, E.H); ctx.stroke()
        if slow:
            E.vignette(ctx, 0.6)
        # ---- HUD (top band): headline + roster
        ctx.set_source_rgba(0.02, 0.02, 0.06, 0.82); ctx.rectangle(0, 215, E.W, 245); ctx.fill()
        n_alive = race.n_alive_total()
        if race.finishers:
            win = w.balls[race.finishers[0]]["part"]
            size = 100 if len(win["name"]) <= 9 else 78
            E.text(ctx, f"{win['name']} WINS!", E.W / 2, 320, size * (1 + 0.15 * max(0, 1 - (tv - st["win_v"]) / 0.2)), GOLD)
        elif tv < 2.0:  # hook
            E.text(ctx, "OUTRUN THE LAVA!", E.W / 2, 305, 88, (1, 0.5, 0.15))
            E.text(ctx, hook, E.W / 2, 380, 54)
            if race.save_at or race.saves:   # the rule, up front, same for every country
                # owner 2026-12-14: no rule sentences -> one shield mark per rescue left (the same mark pops on the
                # marble when the lava blasts it back), so "2 rescues in this race" reads without words
                ns = len(race.save_at) + len(race.saves)
                for j in range(ns):
                    E.draw_icon(ctx, "SAVE", E.W / 2 + (j - (ns - 1) / 2) * 70, 432, 48, tv, (1, 0.75, 0.2))
        elif fin_on and n_alive <= FINAL_N:
            E.text(ctx, f"FINAL {n_alive}!", E.W / 2, 320, 100 * (1 + 0.06 * math.sin(tv * 12)), (1, 0.35, 0.3))
        elif fin_on:
            E.text(ctx, "FINAL STRETCH!", E.W / 2, 320, 92 * (1 + 0.06 * math.sin(tv * 12)), (1, 0.35, 0.3))
        else:
            E.text(ctx, f"{n_alive} LEFT", E.W / 2, 320, 100)
        if tv >= 2.0:
            n = len(w.balls)
            rr = 26 if n <= 8 else 21
            gapx = min(110, (E.W - 120) / n)
            x0 = E.W / 2 - gapx * (n - 1) / 2
            # live order: finishers, then the alive marbles by progress, then the eliminated (latest out first)
            fin = [w.balls[i] for i in race.finishers]
            alive_ = sorted(race.alive(), key=lambda q: -q["body"].position.y)
            outs_ = [w.balls[i] for (_, i, _) in reversed(race.outs)]
            pos_x = st.setdefault("roster_x", {})
            for i, b in enumerate(fin + alive_ + outs_):
                tx = x0 + i * gapx
                cur = pos_x.get(b["idx"], tx)
                pos_x[b["idx"]] = cur + (tx - cur) * 0.25          # slides to its new place (overtakes visible)
                x, y = pos_x[b["idx"]], 410
                E.disc(ctx, b["part"], x, y, rr, 0.22 if b["out"] else 1.0)
                if b["idx"] == lead_idx:
                    ctx.new_path(); ctx.set_source_rgba(*GOLD, 1); ctx.set_line_width(5)
                    ctx.arc(x, y, rr + 6, 0, 2 * math.pi); ctx.stroke()
                if b["out"]:   # flag respect rule: dimmed + red ring outside the flag, never an X over it
                    ctx.new_path(); ctx.set_source_rgba(1, 0.4, 0.3, 0.95); ctx.set_line_width(4)
                    ctx.arc(x, y, rr + 5, 0, 2 * math.pi); ctx.stroke()
        elif tv < 1.3 and not spec.get("start_mix", True):  # names under the marbles (row start only: the
            # mixed start packs them together, the roster at the top names them)
            xs = sorted(w.balls, key=lambda q: q["body"].position.x)
            for j, b in enumerate(xs):
                p = b["body"].position
                E.text(ctx, b["part"]["name"], cam.sx(p.x), cam.sy(p.y) + b["r"] * cam.scale + 30 + 30 * (j % 2), 26)
        if w.tw and not race.finishers and tv >= 2.0:
            _twist_chip(ctx, w, tv)
        if race.finishers and tv > st["win_v"] + E.outro(spec, 2.4, 0.6, 0.9)[1]:
            E.text(ctx, end_text, E.W / 2, 1300, 52, (0.9, 0.92, 1.0), bold=False)
        if race.finishers and tv > st["win_v"] + E.outro(spec, 2.4, 0.6, 0.9)[2]:
            E.cta(ctx, cta_text, y=1400)
        key = None
        marks = [0.2, 1.0, 2.5] + [round(v + 0.15, 2) for v in st["out_v"].values()]
        if st.get("save_v"):
            marks.append(round(st["save_v"] + 0.2, 2))
        if st["final_v"]:
            marks.append(round(st["final_v"] + 0.5, 2))
        if st["win_v"]:
            marks += [round(st["win_v"] + 0.05, 2), round(st["win_v"] + 1.3, 2)]
        for s_ in marks:
            if s_ not in st["snapped"] and tv >= s_:
                st["snapped"].add(s_)
                key = round(tv, 2)
        vw.write(snapshot_key=key)

    res = simulate(spec, frame_cb=frame)
    race = res["race"]
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    # driving beat: kick + hat; tempo 132 -> 168 BPM in the final stretch
    final_v = st["final_v"] or dur
    win_v = st["win_v"] or dur
    n_k = int(E.SR * 0.18)
    kick = (np.sin(2 * np.pi * np.cumsum(np.linspace(140, 45, n_k)) / E.SR) * np.exp(-np.linspace(0, 6, n_k))).astype(np.float32) * 0.6
    n_h = int(E.SR * 0.04)
    t_, beat = 0.0, 0
    while t_ < win_v:
        bpm = 132 if t_ < final_v else 168
        au.add(t_, kick if beat % 2 == 0 else kick * 0.6)
        au.add(t_ + 30 / bpm, _noise(n_h, nrng) * np.exp(-np.linspace(0, 8, n_h)).astype(np.float32) * 0.12)
        t_ += 60 / bpm
        beat += 1
    scale = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24, 26]
    for (t, kind, idx, s) in vev:
        if kind == "hit":
            au.add(t, E.tone(E.midi(64 + scale[idx % 12]), 0.15, 0.03 + 0.07 * s, 18))
        elif kind == "boost":
            n_b = int(E.SR * 0.22)
            sw = np.sin(2 * np.pi * np.cumsum(np.linspace(300, 1400, n_b)) / E.SR).astype(np.float32)
            au.add(t, sw * np.linspace(0.25, 0, n_b).astype(np.float32))
        elif kind == "bump":
            au.add(t, E.tone(E.midi(88), 0.12, 0.2, 25, True))
        elif kind == "warp":   # descending-then-rising "vwoop"
            n_w = int(E.SR * 0.28)
            f = np.concatenate([np.linspace(1500, 300, n_w // 2), np.linspace(300, 1800, n_w - n_w // 2)])
            sw = np.sin(2 * np.pi * np.cumsum(f) / E.SR).astype(np.float32)
            au.add(t, sw * np.linspace(0.26, 0, n_w).astype(np.float32))
        elif kind == "spring":
            n_b = int(E.SR * 0.18)
            f = 220 + 700 * np.linspace(0, 1, n_b) ** 0.5
            sw = np.sin(2 * np.pi * np.cumsum(f) / E.SR).astype(np.float32)
            au.add(t, sw * np.linspace(0.2, 0, n_b).astype(np.float32))
        elif kind == "smash":   # wrecking ball: low thud + metal clang
            n_b = int(E.SR * 0.35)
            env = np.exp(-np.linspace(0, 9, n_b)).astype(np.float32)
            f = np.linspace(140, 55, n_b)
            au.add(t, np.sin(2 * np.pi * np.cumsum(f) / E.SR).astype(np.float32) * env * 0.5)
            au.add(t, E.tone(E.midi(83), 0.18, 0.12, 30, True))
        elif kind == "flip":   # flipper: sharp click-thwack
            au.add(t, E.tone(E.midi(76), 0.07, 0.16, 40, True))
            au.add(t, _noise(int(E.SR * 0.04), nrng) * np.linspace(0.25, 0, int(E.SR * 0.04)).astype(np.float32))
        elif kind == "push":   # piston: pneumatic hiss + clunk
            n_h = int(E.SR * 0.16)
            au.add(t, _noise(n_h, nrng) * np.linspace(0.18, 0, n_h).astype(np.float32))
            au.add(t, E.tone(E.midi(48), 0.1, 0.22, 20, True))
        elif kind == "twist":
            E.twist_sound(au, t)
        elif kind == "unjam":
            E.unjam_sound(au, t)
        elif kind == "boing":
            n_b = int(E.SR * 0.3)
            f = 260 + 520 * np.abs(np.sin(np.linspace(0, 3 * np.pi, n_b))) * np.linspace(1, 0.3, n_b)
            sw = np.sin(2 * np.pi * np.cumsum(f) / E.SR).astype(np.float32)
            au.add(t, sw * np.linspace(0.28, 0, n_b).astype(np.float32))
        elif kind == "lead":
            au.add(t, E.tone(E.midi(84), 0.25, 0.2, 9))
            au.add(t + 0.06, E.tone(E.midi(91), 0.25, 0.18, 9))
        elif kind == "save":
            n_s = int(E.SR * 0.5)
            sw = np.sin(2 * np.pi * np.cumsum(np.linspace(180, 1600, n_s)) / E.SR).astype(np.float32)
            au.add(t, sw * np.linspace(0.32, 0, n_s).astype(np.float32))
            au.add(t, _noise(n_s, nrng) * np.exp(-np.linspace(0, 5, n_s)).astype(np.float32) * 0.3)
            for j, nn in enumerate([72, 79, 84]):
                au.add(t + 0.12 + 0.07 * j, E.tone(E.midi(nn), 0.3, 0.2, 8, True))
        elif kind == "gate_hold":
            for j in range(3):
                au.add(t + j * GATE_HOLD / 3, E.tone(E.midi(76), 0.1, 0.22, 20, True))
        elif kind == "gate_open":
            au.add(t, E.tone(E.midi(88), 0.3, 0.3, 8, True))
        elif kind == "out":
            n_o = int(E.SR * 0.45)
            au.add(t, _noise(n_o, nrng) * np.exp(-np.linspace(0, 7, n_o)).astype(np.float32) * 0.45)
            au.add(t, E.tone(70, 0.35, 0.6, 9))
        elif kind == "final":
            for j, n in enumerate([67, 71, 74, 79]):
                au.add(t + 0.05 * j, E.tone(E.midi(n), 0.35, 0.22, 6, True))
        elif kind == "win":
            for j, n in enumerate([72, 76, 79, 84, 88, 91]):
                au.add(t + 0.09 * j, E.tone(E.midi(n), 1.1, 0.3, 3.2))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    names = [p["name"] for p in race.parts]
    return {"duration": round(dur, 2), "winner": names[race.finishers[0]] if race.finishers else None,
            "finish_order": [names[i] for i in race.finishers],
            "out_order": [names[i] for (_, i, _) in race.outs],
            # the live roster under the headline shows every marble's place all race long (finishers first)
            "places_visible": len(names),
            "saved": [names[i] for (_, i) in race.saves],
            "participants": names, "sections": race.order, "theme": theme_of(spec),
            "layout": layout_of(spec), "machines": sorted({m["kind"] for m in race.c.motors}),
            "world_check": res["report"], "pacing": evaluate(res), "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
