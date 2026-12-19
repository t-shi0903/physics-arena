"""Block War "PICK A BLOCK" (2026-12-19, new format): four material teams (GOLD / DIAMOND / WOOD / STONE ...) each own
a quarter of a grid of pixel blocks. Each team's cube carries a pickaxe and bounces around inside its own land;
whenever it hits an enemy block it chips it (a damage number pops), and a block whose HP runs out breaks and turns
into the miner's material. Most blocks at the buzzer wins; a team with no blocks left is OUT.

Comeback device (shown, not told): the less land a team has, the bigger its pickaxe and the more damage per hit
(numbers grow, the pick grows on screen). Final stage (last ~30 %): MEGA PICK (every pick x2, cubes faster) or
QUAKE (the outer ring of blocks crumbles to bedrock row by row, the map closes in), then a countdown to the buzzer.

Research basis (research/COMPETITORS.md 2026-12-19, owner pick "CornerClub": their pixel-material reels "PICK A
BLOCK" got 7.5k / 11k vs 2-4k for their other formats): themed teams the viewer can PICK + mining with damage
numbers. Our own rules (HP blocks + underdog pick, MEGA/QUAKE finale, our pixel look), not their video or assets.

Spec: seed, materials (4 names from MATERIALS), grid (20 | 14), final ("mega" | "quake"), seconds, hook_text, hook_sub.
Usage: python block_war.py spec.json out.mp4
"""
import json
import math
import os
import sys

import cairo
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

MAP = 960
X0, Y0 = (E.W - MAP) / 2, 560
X1, Y1 = X0 + MAP, Y0 + MAP
BEDROCK = -2
SUB = 8
DT = 1 / E.FPS / SUB
HP = 100.0
MATERIALS = {   # name: (base colour, texture kind)
    "GOLD": ((0.98, 0.78, 0.18), "ore"), "DIAMOND": ((0.36, 0.88, 0.95), "gem"), "WOOD": ((0.66, 0.43, 0.21), "plank"),
    "STONE": ((0.56, 0.57, 0.62), "rock"), "EMERALD": ((0.22, 0.82, 0.42), "gem"), "RUBY": ((0.90, 0.20, 0.30), "gem"),
    "ICE": ((0.70, 0.86, 1.00), "ice"), "LAVA": ((1.00, 0.44, 0.10), "lava"), "AMETHYST": ((0.62, 0.38, 0.92), "gem"),
    "SAND": ((0.93, 0.83, 0.52), "sand"), "COPPER": ((0.86, 0.50, 0.28), "ore"), "SNOW": ((0.93, 0.95, 1.0), "sand"),
}
SETS = [["GOLD", "DIAMOND", "WOOD", "STONE"], ["EMERALD", "RUBY", "ICE", "SAND"], ["LAVA", "AMETHYST", "SNOW", "EMERALD"],
        ["GOLD", "RUBY", "ICE", "WOOD"], ["DIAMOND", "LAVA", "EMERALD", "STONE"]]


def _tile_surface(name, cell, variant):
    """A pixel-art block (8x8 'pixels') for one material, deterministic per variant."""
    rgb, kind = MATERIALS[name]
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, cell, cell)
    c = cairo.Context(s)
    rng = np.random.default_rng(hash((name, variant)) % (2 ** 32))
    px = cell / 8
    for j in range(8):
        for i in range(8):
            m = 1.0 + float(rng.uniform(-0.09, 0.09))
            if kind == "plank":
                m *= 0.82 if j in (2, 5) else (1.0 if (i + 3 * (j // 3)) % 7 else 0.88)
            elif kind == "rock":
                m *= 0.8 if rng.random() < 0.18 else 1.0
            elif kind == "ore":
                m *= 1.25 if rng.random() < 0.16 else (0.85 if rng.random() < 0.15 else 1.0)
            elif kind == "gem":
                m *= 1.35 if (i + j) % 5 == variant % 5 and rng.random() < 0.6 else (0.86 if rng.random() < 0.12 else 1.0)
            elif kind == "ice":
                m *= 1.18 if i == j or i == j + 4 else 1.0
            elif kind == "lava":
                m *= 1.25 if rng.random() < 0.25 else (0.75 if rng.random() < 0.15 else 1.0)
            col = tuple(min(1.0, v * m) for v in rgb)
            c.set_source_rgb(*col)
            c.rectangle(i * px, j * px, px + 0.5, px + 0.5)
            c.fill()
    # bevel: light top-left, dark bottom-right (reads as a block)
    c.set_source_rgba(1, 1, 1, 0.22); c.rectangle(0, 0, cell, px * 0.6); c.fill(); c.rectangle(0, 0, px * 0.6, cell); c.fill()
    c.set_source_rgba(0, 0, 0, 0.30); c.rectangle(0, cell - px * 0.6, cell, px * 0.6); c.fill()
    c.rectangle(cell - px * 0.6, 0, px * 0.6, cell); c.fill()
    return s


def _bedrock_surface(cell):
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, cell, cell)
    c = cairo.Context(s)
    rng = np.random.default_rng(7)
    px = cell / 8
    for j in range(8):
        for i in range(8):
            v = 0.13 + float(rng.uniform(0, 0.08))
            c.set_source_rgb(v, v, v * 1.1); c.rectangle(i * px, j * px, px + 0.5, px + 0.5); c.fill()
    return s


class Sim:
    def __init__(self, spec):
        self.spec = spec
        rng = np.random.default_rng(spec["seed"])
        self.rng = rng
        mats = spec.get("materials") or SETS[int(spec["seed"]) % len(SETS)]
        self.n = 4
        self.parts = [{"name": m, "flag": None, "rgb": MATERIALS[m][0]} for m in mats[:4]]
        self.cols = [p["rgb"] for p in self.parts]
        self.G = int(spec.get("grid", 20))
        self.cell = MAP / self.G
        self.final_kind = spec.get("final", "mega")
        self.T = float(spec.get("seconds", 19.0))
        self.final_at = self.T * 0.66
        self.r = 34.0
        self.base_speed = float(spec.get("speed", 900))
        self.base_power = HP / 2.0 + 1          # two plain hits break a block; an x2 pick digs straight through
        g = np.zeros((self.G, self.G), int)
        h = self.G // 2
        g[:h, h:] = 1; g[h:, :h] = 2; g[h:, h:] = 3
        # jagged borders so the first hits come fast and the map looks hand-made, not four flat squares
        for _ in range(self.G * 2):
            j, i = rng.integers(0, self.G, 2)
            nb = [(j + a, i + b) for a, b in ((0, 1), (1, 0), (0, -1), (-1, 0)) if 0 <= j + a < self.G and 0 <= i + b < self.G]
            jj, ii = nb[int(rng.integers(len(nb)))]
            g[j, i] = g[jj, ii]
        self.grid = g
        self.hp = np.full((self.G, self.G), HP)
        self.hit_t = np.full((self.G, self.G), -9.0)
        self.flip_t = np.full((self.G, self.G), -9.0)
        self.last_hit = {}
        self.quake_ring = 0
        # cubes start close to the middle cross, aimed across a border: the first block cracks within ~0.3 s
        self.pos, self.vel = [], []
        for k, (qx, qy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            x = X0 + MAP / 2 + qx * float(rng.uniform(70, 150))
            y = Y0 + MAP / 2 + qy * float(rng.uniform(70, 150))
            a = math.atan2(-qy, -qx) + float(rng.choice([-1, 1])) * float(rng.uniform(0.5, 0.9))
            self.pos.append([x, y])
            self.vel.append([math.cos(a), math.sin(a)])
        self.pos, self.vel = np.array(self.pos), np.array(self.vel)
        self.alive = [True] * self.n
        self.t = 0.0
        self.final_start = None
        self.winner = None
        self.end_t = None
        self.events = []      # (t, kind, team, extra)
        self.hits = []        # (t, team, x, y, dmg)
        self.breaks = []      # times
        self.out_order = []
        self.leader = None
        self.problems = []
        self.max_step = 0.0
        self.swing = [0.0] * self.n   # time of last swing per team (pick animation)
        self.under = None   # last-place team = gold pick (x2)

    def area(self):
        return np.array([(self.grid == k).sum() for k in range(self.n)])

    def mult(self, k, ar=None):
        """Underdog pick: the team in LAST place swings a gold pick x2 (one hit breaks a block, so it digs straight
        tunnels); MEGA PICK doubles everyone (last place x3)."""
        m = 2.0 if k == self.under else 1.0
        if self.final_start is not None and self.final_kind == "mega":
            m = 3.0 if k == self.under else 1.5   # damaged blocks now go in one hit, last place tunnels
        return m

    def cell_of(self, x, y):
        return int((y - Y0) // self.cell), int((x - X0) // self.cell)

    def _touch(self, k, x, y, m):
        """Probe point of cube k. Returns True when it hits a solid enemy/bedrock block (bounce)."""
        j, i = self.cell_of(x, y)
        if not (0 <= i < self.G and 0 <= j < self.G):
            return False
        g = self.grid[j, i]
        if g == k:
            return False
        if g == BEDROCK:
            return True
        key = (k, j, i)
        if self.t - self.last_hit.get(key, -9) < 0.08:
            return True
        self.last_hit[key] = self.t
        dmg = self.base_power * m
        self.hp[j, i] -= dmg
        self.hit_t[j, i] = self.t
        self.swing[k] = self.t
        cx, cy = X0 + (i + 0.5) * self.cell, Y0 + (j + 0.5) * self.cell
        self.hits.append((self.t, k, cx, cy, int(round(dmg))))
        if self.hp[j, i] <= 0:
            was = g
            self.grid[j, i] = k
            self.hp[j, i] = HP
            self.flip_t[j, i] = self.t
            self.breaks.append(self.t)
            self.events.append((self.t, "break", k, (cx, cy, was)))
            return False   # broken: the cube digs on through (a strong pick cuts a tunnel)
        return True

    def eliminate(self, k):
        self.alive[k] = False
        self.out_order.append(k)
        self.events.append((self.t, "out", k, None))

    def step(self):
        self.t += DT
        if int(self.t / DT) % 30 == 0:   # untouched cracked blocks heal after 1.2 s (keeps the map readable)
            self.hp[(self.t - self.hit_t > 1.2) & (self.hp < HP)] = HP
        ar = self.area()
        fin = self.final_start is not None
        sp = self.base_speed * (1 + 0.04 * self.t) * (1.15 if fin and self.final_kind == "mega" else 1.0)
        if fin and self.final_kind == "quake":
            sp *= 1.2
        for k in range(self.n):
            if not self.alive[k]:
                continue
            m = self.mult(k, ar)
            p, v = self.pos[k], self.vel[k]
            new = p + v * sp * DT
            self.max_step = max(self.max_step, sp * DT)
            hit = False
            br = self.r
            sx = 1 if v[0] > 0 else -1
            if any([self._touch(k, new[0] + sx * br, new[1] + o * br, m) for o in (-0.7, 0.0, 0.7)]):
                v[0] = -v[0]; hit = True
            sy = 1 if v[1] > 0 else -1
            if any([self._touch(k, new[0] + o * br, new[1] + sy * br, m) for o in (-0.7, 0.0, 0.7)]):
                v[1] = -v[1]; hit = True
            if new[0] - br < X0 and v[0] < 0 or new[0] + br > X1 and v[0] > 0:
                v[0] = -v[0]; hit = True
            if new[1] - br < Y0 and v[1] < 0 or new[1] + br > Y1 and v[1] > 0:
                v[1] = -v[1]; hit = True
            if hit:
                a = math.atan2(v[1], v[0]) + float(self.rng.uniform(-0.09, 0.09))
                c, s = math.cos(a), math.sin(a)
                if abs(c) < 0.3:
                    c = math.copysign(0.3, c); s = math.copysign(math.sqrt(1 - 0.09), s)
                if abs(s) < 0.3:
                    s = math.copysign(0.3, s); c = math.copysign(math.sqrt(1 - 0.09), c)
                v[:] = (c, s)
            p += v * sp * DT
            p[0] = min(max(p[0], X0 + br), X1 - br)
            p[1] = min(max(p[1], Y0 + br), Y1 - br)
            # a cube whose own block vanished under it (quake / stolen) is pushed to its nearest own block
            j, i = self.cell_of(*p)
            if 0 <= j < self.G and 0 <= i < self.G and self.grid[j, i] != k:
                own = np.argwhere(self.grid == k)
                if len(own):
                    d = (own[:, 0] - j) ** 2 + (own[:, 1] - i) ** 2
                    jj, ii = own[int(np.argmin(d))]
                    p[0], p[1] = X0 + (ii + 0.5) * self.cell, Y0 + (jj + 0.5) * self.cell
        # cube-cube bumps on borders
        idx = [k for k in range(self.n) if self.alive[k]]
        for a_ in range(len(idx)):
            for b_ in range(a_ + 1, len(idx)):
                a, b = idx[a_], idx[b_]
                d = self.pos[a] - self.pos[b]
                dist = math.hypot(*d)
                if 0 < dist < 2 * self.r:
                    nrm = d / dist
                    rel = (self.vel[a] - self.vel[b]) @ nrm
                    if rel < 0:
                        self.vel[a] -= rel * nrm; self.vel[b] += rel * nrm
                        for q in (a, b):
                            self.vel[q] /= max(np.linalg.norm(self.vel[q]), 1e-6)
                    ov = 2 * self.r - dist
                    self.pos[a] += nrm * ov / 2; self.pos[b] -= nrm * ov / 2
        ar = self.area()
        for k in idx:
            if ar[k] == 0:
                self.eliminate(k)
        live = [k for k in range(self.n) if self.alive[k]]
        low = min(live, key=lambda k: (ar[k], k))
        if self.under is None or not self.alive[self.under] or (low != self.under and ar[low] < ar[self.under] - 1):
            if self.t > 0.3:
                self.under = low
                self.events.append((self.t, "power", low, None))
        if self.final_start is None and self.t >= self.final_at:
            self.final_start = self.t
            self.events.append((self.t, "final", -1, self.final_kind))
        if fin and self.final_kind == "quake":   # outer rings crumble to bedrock, one ring per ~1.4 s (max 3)
            ring = min(3, int((self.t - self.final_start) / 1.4) + 1)
            while self.quake_ring < ring:
                q = self.quake_ring
                for j in range(self.G):
                    for i in range(self.G):
                        if min(i, j, self.G - 1 - i, self.G - 1 - j) == q and self.grid[j, i] != BEDROCK:
                            self.grid[j, i] = BEDROCK
                            self.flip_t[j, i] = self.t
                            self.breaks.append(self.t)
                self.quake_ring += 1
                self.events.append((self.t, "quake", -1, q))
            ar = self.area()
            for k in [k for k in range(self.n) if self.alive[k]]:
                if ar[k] == 0:
                    self.eliminate(k)
        live = [k for k in range(self.n) if self.alive[k]]
        lead = max(live, key=lambda k: (ar[k], -k))
        if self.leader is None or not self.alive[self.leader]:
            self.leader = lead
        elif lead != self.leader and ar[lead] > ar[self.leader] + 1:
            self.events.append((self.t, "lead", lead, None))
            self.leader = lead
        if (self.t >= self.T or len(live) == 1) and self.winner is None:
            self.winner = max(live, key=lambda k: (ar[k], -k))
            self.end_t = self.t
            self.events.append((self.t, "win", self.winner, None))

    def run_frame(self):
        if self.winner is None:
            for _ in range(SUB):
                self.step()
                if self.winner is not None:
                    break

    def ranking(self):
        ar = self.area()
        live = sorted([k for k in range(self.n) if self.alive[k]], key=lambda k: (-ar[k], k))
        if self.winner is not None and live and live[0] != self.winner:
            live.remove(self.winner); live.insert(0, self.winner)
        return live + list(reversed(self.out_order))


def _check(s, anchors):
    for k in range(s.n):
        if not s.alive[k]:
            continue
        x, y = s.pos[k]
        if not (math.isfinite(x) and math.isfinite(y)):
            s.problems.append(f"t={s.t:.2f} {s.parts[k]['name']}: NaN")
        if not (X0 - 1 <= x <= X1 + 1 and Y0 - 1 <= y <= Y1 + 1):
            s.problems.append(f"t={s.t:.2f} {s.parts[k]['name']}: left the map")
        an = anchors.get(k)
        if an is None or math.hypot(x - an[0], y - an[1]) > 60:
            anchors[k] = (x, y, s.t)
        elif s.t - an[2] > 3.0:
            s.problems.append(f"t={s.t:.2f} {s.parts[k]['name']}: stuck")
            anchors[k] = (x, y, s.t)


def simulate(spec, max_t=40):
    s = Sim(spec)
    anchors = {}
    while s.winner is None and s.t < max_t:
        s.run_frame()
        _check(s, anchors)
    if s.max_step > s.cell * 0.4:
        s.problems.append(f"tunneling risk: {s.max_step:.1f}px per substep")
    if s.winner is None:
        s.problems.append("did not finish")
    return s


def pace(s):
    end = s.end_t or 99
    marks = [t for (t, k, _, _) in s.events if k in ("out", "lead", "final", "quake", "power")]
    rep = E.pacing(marks, end, s.breaks)
    rep.update(E.climax(s.breaks, end))
    rep["lead_changes"] = sum(1 for (_, k, _, _) in s.events if k == "lead")
    late = [t for (t, k, _, _) in s.events if k == "lead" and t > (s.final_start or end)]
    rep["late_lead_changes"] = len(late)
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"]
    return rep


def margin(s):
    ar = sorted(s.area(), reverse=True)
    return (int(ar[0]) - int(ar[1])) / (s.G * s.G)


def prepare(spec):
    """Pick a seed with a close finish, lead changes (also in the final) and good pacing/climax."""
    spec = dict(spec)
    if "_tuned" in spec:
        return spec
    best = None
    for k in range(12):
        sp = {**spec, "seed": spec["seed"] + k}
        s = simulate(sp)
        if s.problems:
            continue
        pc = pace(s)
        mg = margin(s)
        if mg <= 0:   # a tie at the buzzer reads as a coin flip
            continue
        score = mg + (0 if pc["pacing_ok"] else 1) - 0.02 * min(pc["lead_changes"], 6) - 0.05 * min(pc["late_lead_changes"], 2)
        if best is None or score < best[0]:
            best = (score, sp, pc, mg, s.end_t)
        if pc["pacing_ok"] and mg < 0.04 and pc["lead_changes"] >= 3 and pc["late_lead_changes"] >= 1:
            break
    if best is None:
        raise RuntimeError("no valid block war found")
    spec = best[1]
    spec["_tuned"] = {"end_t": round(best[4], 2), "final_margin": round(best[3], 3), **best[2]}
    return spec


def sanity(spec):
    s = simulate(spec)
    rep = {"ok": not s.problems, "problems": list(s.problems[:20]), "end_t": s.end_t, "max_step_px": round(s.max_step, 2)}
    pc = pace(s)
    rep.update(pc)
    if not pc["pacing_ok"]:
        rep["ok"] = False
        rep["problems"].append(f"boring stretch / weak ending: {pc}")
    return rep


# -------------------------------------------------------------------- render
def _pick(ctx, x, y, ang, size, rgb):
    """A plain pickaxe pictogram: handle + curved head, rotated by ang, about `size` px long."""
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(ang)
    ctx.new_path(); ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_source_rgb(0, 0, 0); ctx.set_line_width(size * 0.17)
    ctx.move_to(0, 0); ctx.line_to(size, 0); ctx.stroke()
    ctx.set_source_rgb(0.55, 0.36, 0.18); ctx.set_line_width(size * 0.1)
    ctx.move_to(0, 0); ctx.line_to(size, 0); ctx.stroke()
    ctx.new_path()
    ctx.set_source_rgb(0, 0, 0); ctx.set_line_width(size * 0.24)
    ctx.arc(size * 0.55, 0, size * 0.5, -0.95, 0.95); ctx.stroke()
    ctx.new_path()
    ctx.set_source_rgb(*rgb); ctx.set_line_width(size * 0.15)
    ctx.arc(size * 0.55, 0, size * 0.5, -0.95, 0.95); ctx.stroke()
    ctx.restore()


def _cube(ctx, tile, x, y, r, rgb, glow, rim=(1, 1, 1)):
    ctx.new_path(); ctx.set_source_rgba(*rgb, 0.35 * glow)
    ctx.arc(x, y, r * 1.55, 0, 2 * math.pi); ctx.fill()
    ctx.new_path(); ctx.set_source_rgba(0, 0, 0, 0.45)
    ctx.rectangle(x - r + 6, y - r + 10, 2 * r + 6, 2 * r + 6); ctx.fill()
    ctx.new_path(); ctx.set_source_rgb(0, 0, 0)
    ctx.rectangle(x - r - 9, y - r - 9, 2 * r + 18, 2 * r + 18); ctx.fill()
    ctx.new_path(); ctx.set_source_rgb(*rim)
    ctx.rectangle(x - r - 5, y - r - 5, 2 * r + 10, 2 * r + 10); ctx.fill()
    ctx.save()
    ctx.translate(x - r, y - r)
    sc = 2 * r / tile.get_width()
    ctx.scale(sc, sc)
    ctx.set_source_surface(tile, 0, 0); ctx.paint()
    ctx.restore()
    # two eyes: a face-like cube is easier to root for
    for ex in (-0.35, 0.35):
        ctx.new_path(); ctx.set_source_rgb(0.05, 0.05, 0.08)
        ctx.rectangle(x + ex * r - r * 0.13, y - r * 0.25, r * 0.26, r * 0.36); ctx.fill()


def render(spec, out_path):
    s = Sim(spec)
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    cell = int(round(s.cell))
    tiles = {k: [_tile_surface(s.parts[k]["name"], cell, v) for v in range(4)] for k in range(s.n)}
    big = {k: _tile_surface(s.parts[k]["name"], 64, 0) for k in range(s.n)}
    bed = _bedrock_surface(cell)
    var = np.random.default_rng(3).integers(0, 4, (s.G, s.G))
    hook = spec.get("hook_text") or "PICK A BLOCK"
    sub = spec.get("hook_sub", "Most blocks at the buzzer wins")
    hold, end_text_at, cta_at = E.outro(spec, 2.2, 0.7, 0.9)
    snaps = [0.2, 1.5, 4.0, 8.0]
    ev_i, hit_i = 0, 0
    win_tv = None
    trails = {k: [] for k in range(s.n)}
    pops = []          # [x, y, text, born, size, rgb]
    last_pop = [-9.0] * s.n
    last_lead = -9.0
    total = s.G * s.G
    while True:
        tv = vw.frames / E.FPS
        s.run_frame()
        if s.winner is not None and win_tv is None:
            win_tv = tv
            snaps += [tv - 1.0, tv + 0.6, tv + 1.8]
        if win_tv is not None and tv > win_tv + hold:
            break
        while hit_i < len(s.hits):
            t, k, x, y, dmg = s.hits[hit_i]
            hit_i += 1
            near = any(abs(q[0] - x) < 130 and abs(q[1] - 60 * (tv - q[3]) - y) < 70 for q in pops if tv - q[3] < 0.5)
            if tv - last_pop[k] > 0.22 and s.winner is None and not near:   # numbers never overlap (layout audit)
                last_pop[k] = tv
                pops.append([x, y - 10, f"-{dmg}", tv, 34 + min(26, dmg * 0.25), (1, 1, 1) if dmg < 60 else (1, 0.85, 0.3)])
        while ev_i < len(s.events):
            t, kind, k, extra = s.events[ev_i]
            ev_i += 1
            if kind == "break":
                x, y, was = extra
                col = s.cols[was] if was >= 0 else (0.4, 0.4, 0.4)
                fx.burst(x, y, [col, tuple(c * 0.7 for c in col)], n=9, speed=(150, 520), life=(0.25, 0.55),
                         size=(4, 8), gravity=900)
            elif kind == "out":
                x, y = s.pos[k]
                fx.burst(x, y, E.KO_SPARKS + [s.cols[k]], n=60, speed=(300, 1100), life=(0.5, 1.1), size=(5, 12), gravity=300)
                fx.ring(x, y, s.cols[k], r1=300, life=0.5, width=12)
                fx.shake(14, 0.3)
                fx.popup(f"{s.parts[k]['name']} OUT!", E.W / 2, 940, (1, 0.4, 0.4), life=1.2, size=66)
                if sum(s.alive) > 1:
                    E.moment("ko", x, y)
                snaps.append(tv + 0.15)
            elif kind == "final":
                fx.shake(12, 0.35)
                fx.ring(E.W / 2, Y0 + MAP / 2, (1, 0.85, 0.3), r1=620, life=0.6, width=16)
                E.moment("twist", E.W / 2, Y0 + MAP / 2)
                snaps.append(tv + 0.3)
            elif kind == "quake":
                fx.shake(16, 0.35)
            elif kind == "power":   # underdog pick turns gold: ring + chevron, no words
                x, y = s.pos[k]
                fx.ring(x, y, (1, 0.85, 0.3), r1=170, life=0.45, width=10)
                E.moment("save", x, y)
            elif kind == "lead" and s.final_start is not None and tv - last_lead > 0.9:
                last_lead = tv
                fx.popup("NEW LEADER!", E.W / 2, 1640, (1, 1, 1), life=0.8, size=54)
                E.moment("lead", *s.pos[k])
            elif kind == "win":
                x, y = s.pos[k]
                fx.confetti(x, y, [s.cols[k], (1, 1, 1), (1, 0.84, 0.2)], n=120)
                fx.ring(x, y, (1, 0.84, 0.2), r1=520, life=0.7, width=14)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG)
        ctx.paint()
        ctx.save()
        ctx.translate(dx, dy)
        ar = s.area()
        # blocks
        for j in range(s.G):
            for i in range(s.G):
                g = s.grid[j, i]
                x, y = X0 + i * s.cell, Y0 + j * s.cell
                ctx.save(); ctx.translate(x, y)
                ctx.set_source_surface(bed if g == BEDROCK else tiles[g][var[j, i]], 0, 0); ctx.paint()
                ctx.restore()
                if g < 0:
                    continue
                age = s.t - s.flip_t[j, i]
                if age < 0.22:   # freshly broken-and-taken block flashes white
                    ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.75 * (1 - age / 0.22))
                    ctx.rectangle(x, y, s.cell, s.cell); ctx.fill()
                dmg = 1 - s.hp[j, i] / HP
                if dmg > 0.01:   # cracks grow with damage
                    ctx.new_path(); ctx.set_source_rgba(0, 0, 0, 0.75); ctx.set_line_width(3)
                    cxx, cyy = x + s.cell / 2, y + s.cell / 2
                    for q in range(1 + int(dmg * 4)):
                        a = 0.7 + q * 1.9 + (i * 7 + j * 3) % 5
                        ctx.move_to(cxx, cyy)
                        ctx.line_to(cxx + math.cos(a) * s.cell * 0.22, cyy + math.sin(a) * s.cell * 0.22)
                        ctx.line_to(cxx + math.cos(a + 0.4) * s.cell * 0.46 * min(1, dmg * 1.6),
                                    cyy + math.sin(a + 0.4) * s.cell * 0.46 * min(1, dmg * 1.6))
                    ctx.stroke()
                    if s.t - s.hit_t[j, i] < 0.1:
                        ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.45); ctx.rectangle(x, y, s.cell, s.cell); ctx.fill()
        # map frame
        ctx.new_path(); ctx.set_line_width(8)
        if s.final_start is not None and s.winner is None:
            pulse = 0.5 + 0.5 * math.sin(tv * 12)
            ctx.set_source_rgb(1, 0.3 + 0.4 * pulse, 0.3)
        else:
            ctx.set_source_rgb(0.92, 0.94, 1.0)
        ctx.rectangle(X0 - 6, Y0 - 6, MAP + 12, MAP + 12); ctx.stroke()
        # cubes + picks
        live = [k for k in range(s.n) if s.alive[k]]
        for k in live:
            tr = trails[k]
            tr.append(tuple(s.pos[k]))
            if len(tr) > 7:
                tr.pop(0)
            for q, (x, y) in enumerate(tr[:-1]):
                ctx.new_path(); ctx.set_source_rgba(*s.cols[k], 0.10 + 0.05 * q)
                ctx.rectangle(x - s.r * (0.4 + 0.07 * q), y - s.r * (0.4 + 0.07 * q), s.r * (0.8 + 0.14 * q), s.r * (0.8 + 0.14 * q))
                ctx.fill()
            x, y = s.pos[k]
            m = s.mult(k, ar)
            rr = s.r
            if s.winner == k:
                rr *= 1 + min(1.0, (tv - win_tv) * 3) * 0.7
            va = math.atan2(s.vel[k][1], s.vel[k][0])
            sw = max(0.0, 1 - (s.t - s.swing[k]) / 0.12)   # pick snaps forward on a hit
            under = k == s.under
            _pick(ctx, x - math.cos(va) * rr * 0.2, y - math.sin(va) * rr * 0.2, va - 0.9 + 0.9 * sw,
                  rr * (1.25 + 0.45 * (m - 1)), (1, 0.85, 0.3) if under else (0.85, 0.88, 0.95))
            _cube(ctx, big[k], x, y, rr, s.cols[k], 1.0 if under else 0.5, (1, 0.8, 0.15) if under else (1, 1, 1))
            E.audit_disc(ctx, x, y, rr)
        fx.draw(ctx)
        # damage numbers
        keep = []
        for p in pops:
            age = tv - p[3]
            if age > 0.5:
                continue
            keep.append(p)
            a = 1.0 if age < 0.3 else (0.5 - age) / 0.2
            E.text(ctx, p[2], p[0] + 2, p[1] - 60 * age + 3, p[4], (0, 0, 0), alpha=0.6 * a)
            E.text(ctx, p[2], p[0], p[1] - 60 * age, p[4], p[5], alpha=a)
        pops = keep
        ctx.restore()
        # HUD: land bars, two columns
        total = max(1, int((s.grid >= 0).sum()))   # share of the blocks still in play (QUAKE turns some to bedrock)
        order = sorted(range(s.n), key=lambda k: (not s.alive[k], -ar[k], k))
        bw = 480
        for pos_, k in enumerate(order):
            col, row = pos_ % 2, pos_ // 2
            x = (E.W - 2 * bw - 24) / 2 + col * (bw + 24)
            y = 382 + row * 50
            al = 1.0 if s.alive[k] else 0.3
            ctx.save(); ctx.translate(x, y); ctx.scale(36 / 64, 36 / 64)
            ctx.set_source_surface(big[k], 0, 0); ctx.paint_with_alpha(al); ctx.restore()
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(x + 46, y + 2, bw - 46, 32); ctx.fill()
            frac = ar[k] / total
            ctx.new_path(); ctx.set_source_rgba(*s.cols[k], al)
            ctx.rectangle(x + 46, y + 2, (bw - 46) * min(1.0, frac * 2.0), 32); ctx.fill()
            lbl = f"{pos_ + 1}. {s.parts[k]['name']}  {100 * frac:.0f}%" if s.alive[k] else f"{s.parts[k]['name']}  OUT"
            E.text(ctx, lbl, x + 56, y + 29, 27, (0, 0, 0), anchor="l", alpha=0.75 * al)
            E.text(ctx, lbl, x + 54, y + 27, 27, (1, 1, 1), anchor="l", alpha=al)
        # headline
        if s.winner is not None:
            nm = s.parts[s.winner]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 300, 100 if len(nm) <= 8 else 80, s.cols[s.winner])
            if tv > win_tv + end_text_at:
                E.text(ctx, "Did you pick right?", E.W / 2, 1640, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > win_tv + cta_at:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE for a new battle every day"))
        elif tv < 2.2:
            E.text(ctx, hook, E.W / 2, 250, 96 if len(hook) <= 14 else 70)
            E.text(ctx, sub, E.W / 2, 322, 40, (0.8, 0.85, 1.0), bold=False)
        elif s.final_start is not None:
            left = max(0.0, s.T - s.t)
            word = "MEGA PICK" if s.final_kind == "mega" else "QUAKE"
            E.text(ctx, f"{word}  {left:0.1f}s", E.W / 2, 300, 88 * (1 + 0.04 * math.sin(tv * 14)), (1, 0.55, 0.3))
        else:
            left = max(0.0, s.final_at - s.t)
            red = left < 2.0
            word = "MEGA PICK IN" if s.final_kind == "mega" else "QUAKE IN"
            E.text(ctx, f"{word}  {left:0.1f}s", E.W / 2, 300, 76 * (1 + (0.05 * math.sin(tv * 16) if red else 0)),
                   (1, 0.45, 0.4) if red else (1, 1, 1))
        for st in sorted(snaps):
            if st not in vw.snapshots and tv >= st:
                vw.write(snapshot_key=st)
                break
        else:
            vw.write()
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    last = -1.0
    for (t, k, _, _, dmg) in s.hits:   # pick ticks: pitch per team, louder for big hits
        if t - last >= 0.045:
            last = t
            au.add(t, E.tone(E.midi(72 + 3 * k + (5 if dmg > 60 else 0)), 0.05, 0.05 + min(0.08, dmg / 2000), 60, True))
    lastb = -1.0
    for t in s.breaks:   # block breaks: short crunchy low square + a bright pentatonic blip
        if t - lastb >= 0.06:
            lastb = t
            au.add(t, E.tone(E.midi(43 + int(t * 31) % 5), 0.09, 0.16, 30, True))
            au.add(t, E.tone(E.midi(79 + [0, 2, 4, 7, 9][int(t * 17) % 5]), 0.1, 0.06, 30))
    for (t, kind, k, _) in s.events:
        if kind == "out":
            au.add(t, E.tone(E.midi(40), 0.6, 0.45, 5, True)); au.add(t, E.tone(E.midi(52), 0.3, 0.25, 9, True))
        elif kind in ("final", "quake"):
            au.add(t, E.tone(E.midi(36), 0.7, 0.5, 4, True))
            if kind == "final":
                hb, gap = t, 0.45
                while hb < (s.end_t or dur):
                    au.add(hb, E.tone(55, 0.18, 0.45, 12)); au.add(hb + 0.15, E.tone(50, 0.16, 0.3, 12))
                    hb += gap; gap = max(0.26, gap * 0.9)
        elif kind == "lead" and s.final_start is not None:
            au.add(t, E.tone(E.midi(84), 0.2, 0.18, 14))
        elif kind == "power":
            for j, nn in enumerate((76, 81, 88)):
                au.add(t + 0.06 * j, E.tone(E.midi(nn), 0.16, 0.16, 14))
    for q in (3, 2, 1):
        au.add(s.final_at - q, E.tone(E.midi(81), 0.07, 0.12, 40))
    if win_tv is not None:
        for j, nn in enumerate([72, 76, 79, 84]):
            au.add(win_tv + 0.12 * j, E.tone(E.midi(nn), 1.0, 0.25, 3.5))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    rank = s.ranking()
    ar = s.area()
    return {"duration": round(dur, 2), "winner": s.parts[s.winner]["name"] if s.winner is not None else None,
            "participants": [p["name"] for p in s.parts],
            "ranking": [s.parts[k]["name"] for k in rank],
            "land_share": {s.parts[k]["name"]: round(float(ar[k]) / total, 3) for k in range(s.n)},
            "out_order": [s.parts[k]["name"] for k in s.out_order],
            # every place is on screen: the bars are numbered 1-4 live, OUT teams in order
            "places_visible": s.n,
            "world_check": {"ok": not s.problems, "problems": s.problems[:10]}, "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
