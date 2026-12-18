"""Territory War (陣取り): every participant owns a coloured region of a square map and has one ball
inside it. A ball moves freely through its own land; when it hits another team's tile it bounces off
and the tile becomes its own. The smaller your land, the more borders your ball hits, so small teams
claw land back (built-in comeback, no snowballing).
Every few seconds the team with the LEAST land is cut ("LOWEST LAND IS OUT"), its tiles turn grey and
are up for grabs: balls roll through grey land and paint it as they pass. Each cut speeds the survivors up. The last two play a short FINAL with a bigger brush;
whoever owns more land at the buzzer wins.

Spec: seed, participants ("colors"|"countries"), n / countries / colors (4–8), cut_every (s),
final_seconds, hook_text, hook_sub, matchday (league: shows "MATCHDAY N" in the hook).
Usage: python territory_war.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CELL = 30
COLS = ROWS = 32
X0, Y0 = (E.W - COLS * CELL) / 2, 560          # map 960x960, top-left
X1, Y1 = X0 + COLS * CELL, Y0 + ROWS * CELL     # bottom edge 1520 (< Shorts UI bottom 20 %)
NEUTRAL = -1
SUB = 8                                         # physics substeps per video frame
DT = 1 / E.FPS / SUB
FIRST_CUT = 3.0   # owner 2026-12-12: 4 s of nothing is too long (was 4.5)
GREY = (0.32, 0.34, 0.4)


def team_colours(parts):
    """Each team gets a distinct, bright territory colour (flags' accents can clash, e.g. two reds)."""
    pal = [E.hex2rgb(h) for _, h in E.COLORS if _ not in ("WHITE", "BROWN")]
    out, used = [], set()
    for p in parts:
        if not p["flag"] and p["rgb"] in pal and pal.index(p["rgb"]) not in used:
            k = pal.index(p["rgb"])
        else:
            k = min((i for i in range(len(pal)) if i not in used),
                    key=lambda i: sum((a - b) ** 2 for a, b in zip(pal[i], p["rgb"])))
        used.add(k)
        out.append(pal[k])
    return out


class Sim:
    def __init__(self, spec):
        self.spec = spec
        rng = np.random.default_rng(spec["seed"])
        self.rng = rng
        self.parts = E.participants(spec, rng)
        self.n = len(self.parts)
        self.cols = team_colours(self.parts)
        self.r = 28.0
        self.base_speed = float(spec.get("speed", 780))
        self.cut_every = float(spec.get("cut_every", 2.7))   # was 3.6 (owner 2026-12-12)
        self.final_s = float(spec.get("final_seconds", 5.0))
        # wedge-shaped home regions around the centre
        off = float(rng.uniform(0, 2 * math.pi))
        cx, cy = COLS / 2, ROWS / 2
        g = np.zeros((ROWS, COLS), int)
        for j in range(ROWS):
            for i in range(COLS):
                a = (math.atan2(j + 0.5 - cy, i + 0.5 - cx) - off) % (2 * math.pi)
                g[j, i] = int(a / (2 * math.pi / self.n)) % self.n
        self.grid = g
        self.flip_t = np.full((ROWS, COLS), -9.0)
        self.pos, self.vel = [], []
        # opening rotates among the radial styles (owner 12-11/12-12): token k starts on its own wedge's ray
        lay = E.start_layout(E.start_style(spec, E.RADIAL_STARTS), self.n, X0 + cx * CELL, Y0 + cy * CELL, self.r,
                             rng, COLS * CELL / 2, jitter=0.2, off=off + math.pi / self.n)
        for x, y, h in lay:
            self.pos.append([x, y])
            self.vel.append([math.cos(h), math.sin(h)])
        self.pos, self.vel = np.array(self.pos), np.array(self.vel)
        self.alive = [True] * self.n
        self.t = 0.0
        self.speed = self.base_speed
        self.next_cut = FIRST_CUT
        self.final_start = None
        self.winner = None
        self.end_t = None
        self.events = []          # (t, kind, team, extra)
        self.cut_order = []
        self.flips = []           # times of tile flips (for climax measurement)
        self.problems = []
        self.leader = None
        self.max_step = 0.0
        self.danger = None        # team lowest 1.5 s before a cut (escapes become "ESCAPE!" moments)

    # ---------------------------------------------------------------- helpers
    def area(self):
        return np.array([(self.grid == k).sum() for k in range(self.n)])

    def alive_n(self):
        return sum(self.alive)

    def cell_of(self, x, y):
        return int((y - Y0) // CELL), int((x - X0) // CELL)

    def _claim(self, k, x, y):
        j, i = self.cell_of(x, y)
        if 0 <= i < COLS and 0 <= j < ROWS and self.grid[j, i] != k:
            was = self.grid[j, i]
            self.grid[j, i] = k
            self.flip_t[j, i] = self.t
            self.flips.append(self.t)
            return was != NEUTRAL   # grey land is painted on the way through; only enemy land bounces
        return False

    def eliminate(self, k, why):
        self.alive[k] = False
        self.grid[self.grid == k] = NEUTRAL
        self.cut_order.append(k)
        self.events.append((self.t, "cut", k, why))

    # ---------------------------------------------------------------- physics
    def step(self):
        self.t += DT
        final = self.final_start is not None
        brush = self.r * (1.45 if final else 1.0)
        sp = self.speed * (1 + (0.5 * (self.t - self.final_start) / self.final_s if final else 0))
        for k in range(self.n):
            if not self.alive[k]:
                continue
            p, v = self.pos[k], self.vel[k]
            new = p + v * sp * DT
            self.max_step = max(self.max_step, sp * DT)
            hit = False
            # x direction: three probe points on the leading edge
            sx = 1 if v[0] > 0 else -1
            fx = False
            for o in (-0.7, 0.0, 0.7):
                if self._claim(k, new[0] + sx * brush, new[1] + o * brush):
                    fx = True
            if fx:
                v[0] = -v[0]; hit = True
            sy = 1 if v[1] > 0 else -1
            fy = False
            for o in (-0.7, 0.0, 0.7):
                if self._claim(k, new[0] + o * brush, new[1] + sy * brush):
                    fy = True
            if fy:
                v[1] = -v[1]; hit = True
            # map walls
            if new[0] - self.r < X0 and v[0] < 0 or new[0] + self.r > X1 and v[0] > 0:
                v[0] = -v[0]; hit = True
            if new[1] - self.r < Y0 and v[1] < 0 or new[1] + self.r > Y1 and v[1] > 0:
                v[1] = -v[1]; hit = True
            self._claim(k, new[0], new[1])
            if hit:   # tiny deterministic jitter so balls never lock into a repeating loop
                a = math.atan2(v[1], v[0]) + float(self.rng.uniform(-0.07, 0.07))
                # keep away from pure horizontal/vertical paths
                c, s = math.cos(a), math.sin(a)
                if abs(c) < 0.3:
                    c = math.copysign(0.3, c); s = math.copysign(math.sqrt(1 - 0.09), s)
                if abs(s) < 0.3:
                    s = math.copysign(0.3, s); c = math.copysign(math.sqrt(1 - 0.09), c)
                v[:] = (c, s)
            p += v * sp * DT
            p[0] = min(max(p[0], X0 + self.r), X1 - self.r)
            p[1] = min(max(p[1], Y0 + self.r), Y1 - self.r)
        # ball-ball (equal mass, elastic) when two balls meet on a border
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
                        self.events.append((self.t, "bump", a, b))
                    ov = 2 * self.r - dist
                    self.pos[a] += nrm * ov / 2; self.pos[b] -= nrm * ov / 2
        # rules
        ar = self.area()
        for k in idx:
            if ar[k] == 0:
                self.eliminate(k, "wiped")
        if self.final_start is None and self.alive_n() > 2 and self.danger is None and self.next_cut - self.t < 1.5:
            live = [k for k in range(self.n) if self.alive[k]]
            self.danger = min(live, key=lambda k: (ar[k], k))
        if self.final_start is None and self.alive_n() > 2 and self.t >= self.next_cut:
            live = [k for k in range(self.n) if self.alive[k]]
            low = min(live, key=lambda k: (ar[k], k))
            if self.danger is not None and self.danger != low and self.alive[self.danger]:
                self.events.append((self.t, "escape", self.danger, None))
            self.danger = None
            self.eliminate(low, "cut")
            self.speed *= 1.12
            self.next_cut += self.cut_every
        if self.final_start is None and self.alive_n() <= 2:
            self.final_start = self.t
            self.events.append((self.t, "final", -1, None))
        live = [k for k in range(self.n) if self.alive[k]]
        lead = max(live, key=lambda k: ar[k])
        if self.leader is not None and lead != self.leader and ar[lead] > ar[self.leader] + 2:
            self.events.append((self.t, "lead", lead, None))
            self.leader = lead
        elif self.leader is None or not self.alive[self.leader]:
            self.leader = lead
        if self.final_start is not None and self.t >= self.final_start + self.final_s and self.winner is None:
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
        live = sorted([k for k in range(self.n) if self.alive[k]], key=lambda k: -ar[k])
        if self.winner is not None and live and live[0] != self.winner:
            live.remove(self.winner); live.insert(0, self.winner)
        return live + list(reversed(self.cut_order))


# -------------------------------------------------------------------- checks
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
        elif s.t - an[2] > 4.0:
            s.problems.append(f"t={s.t:.2f} {s.parts[k]['name']}: stuck")
            anchors[k] = (x, y, s.t)


def simulate(spec, max_t=60):
    s = Sim(spec)
    anchors = {}
    while s.winner is None and s.t < max_t:
        s.run_frame()
        _check(s, anchors)
    if s.max_step > CELL * 0.5:
        s.problems.append(f"tunneling risk: {s.max_step:.1f}px per substep")
    if s.winner is None:
        s.problems.append("did not finish")
    return s


def pace(s):
    end = s.end_t or 99
    marks = [t for (t, k, _, _) in s.events if k in ("cut", "lead", "final", "escape")]
    rep = E.pacing(marks, end, s.flips)
    alive_at = []
    cuts = sorted(t for (t, k, _, _) in s.events if k == "cut")
    for t in s.flips:
        alive_at.append(s.n - sum(1 for c in cuts if c < t))
    rep.update(E.climax(s.flips, end, weights=[1.0 / max(a, 1) for a in alive_at]))
    rep["lead_changes"] = sum(1 for (_, k, _, _) in s.events if k == "lead")
    rep["escapes"] = sum(1 for (_, k, _, _) in s.events if k == "escape")
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"]
    return rep


def prepare(spec):
    """Pick a seed whose final is close (uncertain to the end) and that passes pacing/climax."""
    spec = dict(spec)
    if "_tuned" in spec:
        return spec
    best = None
    for k in range(10):
        sp = {**spec, "seed": spec["seed"] + k}
        s = simulate(sp)
        if s.problems:
            continue
        pc = pace(s)
        ar = s.area()
        live = [q for q in range(s.n) if s.alive[q]]
        margin = abs(int(ar[live[0]]) - int(ar[live[1]])) / (COLS * ROWS) if len(live) == 2 else 1
        score = margin + (0 if pc["pacing_ok"] else 1) - 0.02 * min(pc["lead_changes"], 5) - 0.04 * min(pc["escapes"], 2)
        if best is None or score < best[0]:
            best = (score, sp, pc, margin, s.end_t)
        if pc["pacing_ok"] and margin < 0.08 and pc["lead_changes"] >= 2:
            break
    if best is None:
        raise RuntimeError("no valid paint-the-map game found")
    spec = best[1]
    spec["_tuned"] = {"end_t": round(best[4], 2), "final_margin": round(best[3], 3), **best[2]}
    return spec


def sanity(spec):
    s = simulate(spec)
    rep = {"ok": not s.problems, "problems": list(s.problems[:20]), "end_t": s.end_t,
           "max_step_px": round(s.max_step, 2)}
    pc = pace(s)
    rep.update(pc)
    if not pc["pacing_ok"]:
        rep["ok"] = False
        rep["problems"].append(f"boring stretch / weak ending: {pc}")
    return rep


# -------------------------------------------------------------------- render
def render(spec, out_path):
    s = Sim(spec)
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    md = spec.get("matchday")
    hook = spec.get("hook_text") or "WHO PAINTS THE MOST?"   # the matchup first, the series second (2026-12-09)
    sub = spec.get("hook_sub", "Least area is OUT every few seconds")
    if md:
        sub = f"Matchday {md} · {sub}"
    hold, end_text_at, cta_at = E.outro(spec, 2.2, 0.7, 0.9)
    snaps = [0.2, 1.5, 3.0]
    ev_i = 0
    win_tv = None
    trails = {k: [] for k in range(s.n)}
    tv = 0.0
    total = COLS * ROWS
    while True:
        tv = vw.frames / E.FPS
        s.run_frame()
        if s.winner is not None and win_tv is None:
            win_tv = tv
            snaps += [tv - 1.0, tv + 0.6, tv + 1.8]
        if win_tv is not None and tv > win_tv + hold:
            break
        # effects from new events
        while ev_i < len(s.events):
            t, kind, k, extra = s.events[ev_i]
            ev_i += 1
            if kind == "cut":
                x, y = s.pos[k]
                fx.burst(x, y, E.KO_SPARKS + [s.cols[k]], n=60, speed=(300, 1100), life=(0.5, 1.1),
                         size=(5, 12), gravity=300)   # flag respect rule: no flag-coloured debris
                fx.ring(x, y, s.cols[k], r1=300, life=0.5, width=12)
                fx.shake(14, 0.3)
                fx.popup(f"{s.parts[k]['name']} OUT!", E.W / 2, 940, (1, 0.4, 0.4), life=1.2, size=66)
                if sum(1 for a in s.alive if a) > 1:
                    E.moment("ko", x, y)
                snaps.append(tv + 0.15)
            elif kind == "escape":
                x, y = s.pos[k]
                fx.popup(f"{s.parts[k]['name']} ESCAPES!", E.W / 2, 1060, (1, 1, 1), life=1.1, size=56)
                fx.ring(x, y, (1, 1, 1), r1=200, life=0.4, width=10)
                E.moment("escape", x, y)
            elif kind == "final":
                fx.icon("GROW", E.W / 2, 1180, size=170, rgb=(1, 0.85, 0.3), life=1.4)   # bigger brush: a mark, no words
                fx.shake(8, 0.3)
            elif kind == "lead" and s.final_start is not None:
                fx.popup("NEW LEADER!", E.W / 2, 1300, (1, 1, 1), life=0.8, size=54)
            elif kind == "win":
                x, y = s.pos[k]
                fx.confetti(x, y, E.flag_colors(s.parts[k]) + [s.cols[k], (1, 0.84, 0.2)], n=120)
                fx.ring(x, y, (1, 0.84, 0.2), r1=520, life=0.7, width=14)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG)
        ctx.paint()
        ctx.save()
        ctx.translate(dx, dy)
        # tiles
        for j in range(ROWS):
            for i in range(COLS):
                g = s.grid[j, i]
                rgb = GREY if g == NEUTRAL else s.cols[g]
                age = s.t - s.flip_t[j, i]
                ctx.new_path()
                ctx.rectangle(X0 + i * CELL + 1, Y0 + j * CELL + 1, CELL - 2, CELL - 2)
                if age < 0.25:   # freshly captured tile flashes white, then settles into its colour
                    m = 1 - age / 0.25
                    rgb = tuple(c + (1 - c) * 0.8 * m for c in rgb)
                ctx.set_source_rgb(*(c * 0.82 for c in rgb))
                ctx.fill()
        # winner's land glows at the end
        ctx.new_path()
        ctx.set_line_width(8)
        if s.final_start is not None and s.winner is None:
            pulse = 0.5 + 0.5 * math.sin(tv * 12)
            ctx.set_source_rgb(1, 0.3 + 0.4 * pulse, 0.3)
        else:
            ctx.set_source_rgb(0.92, 0.94, 1.0)
        ctx.rectangle(X0 - 6, Y0 - 6, COLS * CELL + 12, ROWS * CELL + 12)
        ctx.stroke()
        # balls (+ short trails)
        ar = s.area()
        live = [k for k in range(s.n) if s.alive[k]]
        danger = None
        if s.final_start is None and len(live) > 2 and s.next_cut - s.t < 2.0:
            danger = min(live, key=lambda k: (ar[k], k))
        for k in live:
            tr = trails[k]
            tr.append(tuple(s.pos[k]))
            if len(tr) > 6:
                tr.pop(0)
            for q, (x, y) in enumerate(tr[:-1]):
                ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.08 + 0.04 * q)
                ctx.arc(x, y, s.r * (0.5 + 0.08 * q), 0, 2 * math.pi); ctx.fill()
            x, y = s.pos[k]
            rr = s.r * (1.45 if s.final_start is not None else 1.0)
            if s.winner == k:
                rr *= 1 + min(1.0, (tv - win_tv) * 3) * 0.8
            ctx.new_path(); ctx.set_source_rgb(0, 0, 0)
            ctx.arc(x, y, rr + 6, 0, 2 * math.pi); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*(s.cols[k] if k != danger else (1, 0.2, 0.2)))
            ctx.arc(x, y, rr + 4, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, s.parts[k], x, y, rr, 1.0, 0.0)
        fx.draw(ctx)
        ctx.restore()
        # HUD: land bars (top, Shorts-safe)
        order = sorted(range(s.n), key=lambda k: (not s.alive[k], -ar[k]))
        rows = math.ceil(s.n / 2)
        bw = 480
        fin = s.final_start is not None and len(live) == 2
        for pos_, k in enumerate(order):
            if fin:
                break
            col, row = pos_ % 2, pos_ // 2
            x = (E.W - 2 * bw - 24) / 2 + col * (bw + 24)
            y = 370 + row * 44 - max(0, rows - 3) * 22
            al = 1.0 if s.alive[k] else 0.3
            E.disc(ctx, s.parts[k], x + 18, y + 17, 17, al)
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(x + 44, y + 3, bw - 44, 30); ctx.fill()
            frac = ar[k] / total
            ctx.new_path(); ctx.set_source_rgba(*s.cols[k], al)
            ctx.rectangle(x + 44, y + 3, (bw - 44) * min(1.0, frac * 2.2), 30); ctx.fill()
            lbl = f"{s.parts[k]['name']}  {100 * frac:.0f}%" if s.alive[k] else f"{s.parts[k]['name']}  OUT"
            E.text(ctx, lbl, x + 54, y + 29, 27, (0, 0, 0), anchor="l", alpha=0.75 * al)
            E.text(ctx, lbl, x + 52, y + 27, 27, (1, 1, 1), anchor="l", alpha=al)
            if k == danger and int(tv * 6) % 2 == 0:
                ctx.new_path(); ctx.set_source_rgb(1, 0.25, 0.25); ctx.set_line_width(4)
                ctx.rectangle(x + 42, y + 1, bw - 40, 34); ctx.stroke()
        if fin or (s.winner is not None and len(live) == 2):
            # final: one tug-of-war bar, the two finalists' land against each other
            a, b = sorted(live)
            fa = ar[a] / max(1, ar[a] + ar[b])
            x0, y0, wbar, hb = 70, 380, E.W - 140, 64
            ctx.new_path(); ctx.set_source_rgb(*s.cols[a]); ctx.rectangle(x0, y0, wbar * fa, hb); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*s.cols[b]); ctx.rectangle(x0 + wbar * fa, y0, wbar * (1 - fa), hb); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(4)
            ctx.move_to(x0 + wbar / 2, y0 - 10); ctx.line_to(x0 + wbar / 2, y0 + hb + 10); ctx.stroke()
            E.disc(ctx, s.parts[a], x0 + 40, y0 + hb / 2, 26)
            E.disc(ctx, s.parts[b], x0 + wbar - 40, y0 + hb / 2, 26)
            E.text(ctx, f"{100 * ar[a] / total:.1f}%", x0 + 80, y0 + 44, 34, (1, 1, 1), anchor="l")
            tb = f"{100 * ar[b] / total:.1f}%"
            E.text(ctx, tb, x0 + wbar - 190, y0 + 44, 34, (1, 1, 1), anchor="l")
            E.text(ctx, "MORE AREA AT THE BUZZER WINS", E.W / 2, y0 + hb + 50, 30, (0.85, 0.88, 1.0), bold=False)
        # headline
        if s.winner is not None:
            nm = s.parts[s.winner]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 300, 100 if len(nm) <= 9 else 76, s.cols[s.winner])
            if tv > win_tv + end_text_at:
                E.text(ctx, "Did your pick make it?", E.W / 2, 1620, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > win_tv + cta_at:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE to see who tops the table" if md
                                    else "SUBSCRIBE for a new battle every day"))
        elif tv < 2.2:
            E.text(ctx, hook, E.W / 2, 250, 76 if len(hook) <= 20 else 64)
            E.text(ctx, sub, E.W / 2, 320, 40, (0.8, 0.85, 1.0), bold=False)
        elif s.final_start is not None:
            left = max(0.0, s.final_start + s.final_s - s.t)
            E.text(ctx, f"FINAL  {left:0.1f}s", E.W / 2, 300, 92 * (1 + 0.04 * math.sin(tv * 14)), (1, 0.5, 0.4))
        else:
            left = max(0.0, s.next_cut - s.t)
            red = left < 2.0
            E.text(ctx, f"NEXT CUT  {left:0.1f}s", E.W / 2, 300, 84 * (1 + (0.05 * math.sin(tv * 16) if red else 0)),
                   (1, 0.45, 0.4) if red else (1, 1, 1))
        for st in sorted(snaps):
            if st not in vw.snapshots and tv >= st:
                vw.write(snapshot_key=st)
                break
        else:
            vw.write()
    dur = vw.frames / E.FPS
    # audio: tile captures (pentatonic, per team), cut booms, countdown ticks, final heartbeat, win chord
    au = E.Audio(dur)
    scale = [0, 2, 4, 7, 9]
    last = -1.0
    flips = s.flips
    for t in flips:
        if t - last >= 0.07:
            last = t
            au.add(t, E.tone(E.midi(67 + scale[int(t * 37) % 5] + 12 * (int(t * 13) % 2)), 0.12, 0.07, 26))
    for (t, kind, k, _) in s.events:
        if kind == "cut":
            au.add(t, E.tone(E.midi(40), 0.6, 0.45, 5, True))
            au.add(t, E.tone(E.midi(52), 0.3, 0.25, 9, True))
        elif kind == "final":
            hb, gap = t, 0.5
            while hb < (s.end_t or dur):
                au.add(hb, E.tone(55, 0.18, 0.45, 12)); au.add(hb + 0.15, E.tone(50, 0.16, 0.3, 12))
                hb += gap; gap = max(0.28, gap * 0.9)
        elif kind == "lead" and s.final_start is not None:
            au.add(t, E.tone(E.midi(84), 0.2, 0.18, 14))
        elif kind == "escape":
            for j, nn in enumerate((76, 81, 88)):
                au.add(t + 0.06 * j, E.tone(E.midi(nn), 0.18, 0.18, 14))
    cut_ts = [t for (t, kind, _, _) in s.events if kind == "cut"]
    for ct in cut_ts:
        for q in (3, 2, 1):
            au.add(ct - q, E.tone(E.midi(81), 0.07, 0.12, 40))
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
            "cut_order": [s.parts[k]["name"] for k in s.cut_order],
            # every place is on screen: cut-off countries go OUT in order, the rest show their land % live
            "places_visible": s.n,
            "world_check": {"ok": not s.problems, "problems": s.problems[:10]}, "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
