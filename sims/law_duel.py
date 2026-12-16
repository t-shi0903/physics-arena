"""Law Duel (2026-12-16, new format): two teams, two DIFFERENT growth laws, one question: who fills the arena first?

Each team starts as one ball in a round zero-g arena. Every time a ball bounces (off the wall or off a brick) its
team's LAW acts once:
  GROW  - that ball gets bigger (one ball, area grows with every bounce, but it gets boxed in by the crowd)
  SPLIT - a new small ball pops out (doubling: slow start, explosive end)
  BUILD - a brick is laid where it bounced (bricks stay, make the arena smaller -> more bounces for everybody)
Score = share of the arena covered by the team (balls + bricks). First to the goal line (spec.goal, e.g. 30 %) wins.
The laws grow at different speeds over time (linear-ish vs exponential vs "the room fills up"), so the lead swaps by
construction. Comeback device (shown, not told): the team clearly behind glows and its law acts TWICE (X2 mark next to
its bar). Climax: at ~60 % of the target time TURBO (every ball 40 % faster = more bounces = both bars race).

Research basis (research/EXTERNAL.md row "Grow vs Split", Boinkverse 2026-12-16): opposite growth laws give a late
reversal without any trick; live % bars + a goal line read without words. Our own rules (three laws incl. BUILD,
physical crowding, X2 underdog, TURBO finale), not their video.

Spec: seed, laws [a, b] (GROW|SPLIT|BUILD), goal (0.2-0.35), participants, colors / countries (exactly 2), speed.
Usage: python law_duel.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CX, CY, R0 = E.W / 2, 1090, 440
AREA = math.pi * R0 ** 2
LAWS = ("GROW", "SPLIT", "BUILD")
BR = 26              # starting ball radius
START = 3            # balls per team at the start
SPLIT_R = 20         # radius of a SPLIT ball
BRICK_R = 30         # BUILD brick (drawn as a rounded square, physics = circle)
GROW_STEP = {"GROW": 4.5}
CAP = {"SPLIT": 190, "BUILD": 140}
SPLIT_P = {"GROW": 0.62, "BUILD": 0.32}   # chance per bounce that SPLIT makes a ball, by opponent law (balance)
SPLIT_DAMP, SPLIT_FLOOR = 0.7, 0.25
GROW_DAMP = {"SPLIT": 0.5, "BUILD": 0.0}   # by opponent law (balance)
BUILD_P = 1.0
COOLDOWN = 0.09      # one law action per ball per 0.09 s (a ball sliding along a brick does not machine-gun)
UNDERDOG = 0.85      # a team below 85 % of the leader's fill (and UNDER_GAP behind) gets the BOOST
TURBO_AT = 0.6
UNDER_TIMES = 3      # the BOOST (double-chevron) team's law acts this many times per bounce
UNDER_GAP = 0.012
LEAD_EPS = 0.006     # a lead change needs a clear 0.6-point gap (no flicker when level)
LATE = 1.15          # after this fraction of target_seconds the goal line slides down
GOAL_SLIDE = 0.025   # per second
TEAM_RIM = [(1.0, 0.55, 0.1), (0.2, 0.85, 1.0)]


def rot(v, a):
    c, s = math.cos(a), math.sin(a)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


class Duel:
    def __init__(self, spec):
        self.rng = np.random.default_rng(spec["seed"])
        self.spec = spec
        sp = dict(spec)
        sp["n"] = 2
        self.parts = E.participants(sp, self.rng)[:2]
        if len(self.parts) != 2:
            raise ValueError("law_duel needs exactly 2 teams")
        self.laws = list(spec.get("laws") or ["GROW", "SPLIT"])
        assert len(self.laws) == 2 and self.laws[0] != self.laws[1] and all(x in LAWS for x in self.laws)
        self.goal = float(spec.get("goal", 0.28))
        self.w = E.World(gravity=(0, 0), bounds=(CX - R0 - 80, CY - R0 - 80, CX + R0 + 80, CY + R0 + 80))
        self.w.R = R0
        self.speed = float(spec.get("speed", 600))
        self.bricks = []      # dicts: x, y, team, t, shape
        self.pending = []     # [t_due, x, y, team, tries, (anchor)]
        a = float(self.rng.uniform(0, 2 * math.pi))
        for k in range(2):   # each team: START balls fanning out from its own side of the centre
            base = a + k * math.pi + float(self.rng.uniform(-0.3, 0.3))
            for j in range(START):
                ang = base + (j - (START - 1) / 2) * 0.75
                pos = (CX + math.cos(ang) * 95, CY + math.sin(ang) * 95)
                d = ang + float(self.rng.uniform(-0.2, 0.2))
                self.add(k, pos, (math.cos(d), math.sin(d)), BR)

    # ---------------------------------------------------------------- bodies
    def add(self, team, pos, direction, r):
        mass = (r / BR) ** 2
        b = self.w.add_ball(self.parts[team], len(self.w.balls), pos, r, mass=mass, elasticity=1.0, friction=0.0,
                            vel=(direction[0] * self.speed, direction[1] * self.speed))
        b["team"], b["born"], b["last_act"] = team, self.w.t, -9.0
        return b

    def live(self):
        return [b for b in self.w.balls if not b["done"]]

    def clearance(self, x, y, r, skip=None, balls=True):
        """Free distance around a circle at (x, y) with radius r (negative = overlap)."""
        g = R0 - math.hypot(x - CX, y - CY) - r
        for b in (self.live() if balls else ()):
            if b is skip:
                continue
            p = b["body"].position
            g = min(g, math.hypot(p.x - x, p.y - y) - b["r"] - r)
        for k in self.bricks:
            g = min(g, math.hypot(k["x"] - x, k["y"] - y) - BRICK_R - r)
        return g

    def fill(self):
        f = [0.0, 0.0]
        for b in self.live():
            f[b["team"]] += math.pi * b["r"] ** 2
        for k in self.bricks:
            f[k["team"]] += math.pi * BRICK_R ** 2
        return [v / AREA for v in f]

    # ---------------------------------------------------------------- laws
    def act(self, b, nx, ny, times):
        """Apply the ball's team law `times` times after a bounce; (nx, ny) = outward normal of the surface hit."""
        team = b["team"]
        law = self.laws[team]
        w = self.w
        done = 0
        for _ in range(times):
            p = b["body"].position
            if law == "GROW":
                # grow on the spot and slide inward (it is touching what it bounced off); other balls are shoved aside,
                # only the wall and bricks stop it
                fr = self.fill()[team] / self.goal   # a giant grows slower (same logistic idea as SPLIT)
                step = (GROW_STEP["GROW"] + 0.04 * b["r"]) * max(0.3, 1 - GROW_DAMP[self.laws[1 - team]] * fr)
                dr = 0.0
                for f_ in (1.0, 0.6, 0.35, 0.2):
                    d_ = step * f_
                    x, y = p.x - nx * d_ * 1.25, p.y - ny * d_ * 1.25
                    if self.clearance(x, y, b["r"] + d_, skip=b, balls=False) > 0.5:   # balls get shoved aside
                        dr = d_
                        break
                if dr < 1.0:
                    if done == 0:
                        w.events.append((w.t, "blocked", b["idx"], 0))
                    break
                b["body"].position = (x, y)
                b["r"] += dr
            elif law == "SPLIT":
                # logistic: a crowded swarm splits less, so doubling does not run away in the last seconds
                fr = self.fill()[team] / self.goal
                if self.rng.random() > SPLIT_P.get(self.laws[1 - team], 0.25) * max(SPLIT_FLOOR, 1 - SPLIT_DAMP * fr):
                    break
                if sum(1 for o in self.live() if o["team"] == team) >= CAP["SPLIT"]:
                    break
                ok = False
                for _try in range(6):
                    ang = math.atan2(-ny, -nx) + float(self.rng.uniform(-1.2, 1.2))
                    d = b["r"] + SPLIT_R + 3
                    x, y = p.x + math.cos(ang) * d, p.y + math.sin(ang) * d
                    if self.clearance(x, y, SPLIT_R, skip=b) > 0.5:
                        ok = True
                        break
                if not ok:
                    break
                v = b["body"].velocity
                nb = self.add(team, (x, y), (math.cos(ang), math.sin(ang)), SPLIT_R)
                nb["last_act"] = w.t
                if b["r"] > SPLIT_R and w.t > 0.6:   # the first ball turns into a normal SPLIT ball
                    b["r"] = max(SPLIT_R, b["r"] * 0.85)
                    b["shape"].unsafe_set_radius(b["r"])
                w.events.append((w.t, "split", nb["idx"], 0))
                _ = v
            elif law == "BUILD":
                if self.rng.random() > BUILD_P:
                    break
                if sum(1 for k in self.bricks if k["team"] == team) + len([q for q in self.pending if q[3] == team]) >= CAP["BUILD"]:
                    break
                # the brick appears right where it bounced, as soon as the ball has moved off that spot
                off = float(self.rng.uniform(-0.25, 0.25))
                x = p.x + nx * b["r"] - nx * BRICK_R * 1.05
                y = p.y + ny * b["r"] - ny * BRICK_R * 1.05
                if done:   # X2: the second brick goes beside the first
                    tx, ty = -ny, nx
                    x, y = x + tx * BRICK_R * 2.1, y + ty * BRICK_R * 2.1
                x, y = x + -ny * off * BRICK_R, y + nx * off * BRICK_R
                self.pending.append([w.t + 0.1, x, y, team, 0])
            done += 1
        return done

    def place_pending(self):
        w = self.w
        keep = []
        for q in self.pending:
            t_due, x, y, team, tries = q
            if w.t < t_due:
                keep.append(q)
                continue
            # pull it inside the ring if the contact point was on the wall
            d = math.hypot(x - CX, y - CY)
            if d > R0 - BRICK_R:
                x, y = CX + (x - CX) / d * (R0 - BRICK_R), CY + (y - CY) / d * (R0 - BRICK_R)
            if self.clearance(x, y, BRICK_R, balls=tries < 2) > 0.5 or (tries > 3 and self._fit(q)):   # after 2 tries balls are shoved aside
                if tries > 3:
                    x, y = q[1], q[2]
                sh = pymunk.Circle(w.space.static_body, BRICK_R, offset=(x, y))
                sh.elasticity, sh.friction = 1.0, 0.0
                w.space.add(sh)
                self.bricks.append({"x": x, "y": y, "team": team, "t": w.t, "shape": sh})
                w.events.append((w.t, "brick", team, (x, y)))
            elif tries < 8:
                q[0] = w.t + 0.05
                q[4] += 1
                q[1], q[2] = x, y
                keep.append(q)
        self.pending = keep

    def _fit(self, q):
        """After a few failed tries, look for a free spot next to the wanted one (inside the ring)."""
        x0, y0 = q[1], q[2]
        for k in range(10):
            ang = float(self.rng.uniform(0, 2 * math.pi))
            x, y = x0 + math.cos(ang) * BRICK_R * 2.1, y0 + math.sin(ang) * BRICK_R * 2.1
            if math.hypot(x - CX, y - CY) <= R0 - BRICK_R and self.clearance(x, y, BRICK_R, balls=False) > 0.5:
                q[1], q[2] = x, y
                return True
        return False

    def separate(self):
        """Big balls (GROW) shove small ones out of the way at once; pymunk alone lets a growing ball swallow them."""
        live = self.live()
        big = [b for b in live if b["r"] > BR + 4]
        if not big:
            return
        for g in big:
            gp = g["body"].position
            for o in live:
                if o is g or o["r"] > g["r"]:
                    continue
                op = o["body"].position
                dx, dy = op.x - gp.x, op.y - gp.y
                d = math.hypot(dx, dy)
                need = g["r"] + o["r"] + 0.5
                if d < need:
                    if d < 1e-6:
                        dx, dy, d = 1.0, 0.0, 1.0
                    nx, ny = dx / d, dy / d
                    x, y = gp.x + nx * need, gp.y + ny * need
                    dc = math.hypot(x - CX, y - CY)
                    if dc > R0 - o["r"]:   # squeezed against the wall: slide along it instead
                        x, y = CX + (x - CX) / dc * (R0 - o["r"]), CY + (y - CY) / dc * (R0 - o["r"])
                    o["body"].position = (x, y)
                    v = o["body"].velocity
                    vn = v.x * nx + v.y * ny
                    if vn < 0:
                        o["body"].velocity = (v.x - 2 * vn * nx, v.y - 2 * vn * ny)

    # ---------------------------------------------------------------- contacts
    def bounces(self, times_for):
        """Manual circular wall + brick contacts; returns nothing, applies the laws."""
        w = self.w
        live = self.live()
        if not live:
            return
        bp = np.array([[k["x"], k["y"]] for k in self.bricks]) if self.bricks else None
        for b in live:
            body = b["body"]
            px, py = body.position.x, body.position.y
            dx, dy = px - CX, py - CY
            d = math.hypot(dx, dy)
            lim = R0 - b["r"]
            hit = None
            if d > lim:
                nx, ny = dx / d, dy / d
                v = body.velocity
                vn = v.x * nx + v.y * ny
                body.position = (CX + nx * lim, CY + ny * lim)
                if vn > 0:
                    body.velocity = rot((v.x - 2 * vn * nx, v.y - 2 * vn * ny), float(self.rng.normal(0, 0.2)))
                    hit = (nx, ny)
            elif bp is not None:
                dd = np.hypot(bp[:, 0] - px, bp[:, 1] - py) - BRICK_R - b["r"]
                j = int(np.argmin(dd))
                if dd[j] < 1.5:
                    nx, ny = (bp[j, 0] - px), (bp[j, 1] - py)
                    nl = max(math.hypot(nx, ny), 1e-6)
                    hit = (nx / nl, ny / nl)
            if hit and w.t - b["last_act"] > COOLDOWN and w.t > 0.25:
                b["last_act"] = w.t
                w.events.append((w.t, "hit", b["idx"], 0.6))
                self.act(b, hit[0], hit[1], times_for(b["team"]))


def simulate(spec, render_cb=None, max_t=40):
    D = Duel(spec)
    w = D.w
    T = float(spec.get("target_seconds", 15))
    st = {"fill": [0.0, 0.0], "leader": None, "under": None, "lead_changes": [], "winner": None, "winner_t": None,
          "turbo": None, "hist": [], "acts": [], "laws": D.laws, "goal": D.goal, "speed": D.speed}
    mon = E.WorldMonitor(vmax=4000, stuck_secs=5.0)
    dt = 1 / E.FPS
    nev = 0
    times_for = lambda tm: UNDER_TIMES if st["under"] == tm else 1   # noqa: E731
    while st["winner"] is None and w.t < max_t:
        for _ in range(4):
            w.step(dt / 4, substeps=1)
            D.bounces(times_for)
            D.place_pending()
            D.separate()
        while nev < len(w.events):
            ev = w.events[nev]
            nev += 1
            if ev[1] in ("grow", "split", "brick"):
                st["acts"].append(ev[0])
        f = D.fill()
        st["fill"] = f
        st["hist"].append((w.t, f[0], f[1]))
        lead = 0 if f[0] > f[1] + LEAD_EPS else 1 if f[1] > f[0] + LEAD_EPS else st["leader"]
        if lead is not None and st["leader"] is not None and lead != st["leader"] and w.t > 1.0:
            st["lead_changes"].append(w.t)
            w.events.append((w.t, "lead", lead, 0))
        st["leader"] = lead
        under = None
        for tm in (0, 1):
            o = 1 - tm
            if f[tm] < UNDERDOG * f[o] and f[o] - f[tm] >= UNDER_GAP:
                under = tm
        if under != st["under"]:
            st["under"] = under
            if under is not None:
                w.events.append((w.t, "boost", under, 0))
        if st["turbo"] is None and w.t >= TURBO_AT * T:
            st["turbo"] = w.t
            st["speed"] = D.speed * 1.4
            w.events.append((w.t, "turbo", -1, 0))
        if w.t > LATE * T:   # overtime: the goal line slides toward the bars (shown), so a jammed race still ends
            D.goal = max(0.12, D.goal - GOAL_SLIDE * dt)
            st["goal_now"] = D.goal
        for tm in (0, 1):
            if f[tm] >= D.goal and st["winner"] is None:
                st["winner"], st["winner_t"] = tm, w.t
                w.events.append((w.t, "win", tm, f[tm]))
        for b in D.live():   # constant lively speed (big balls a bit slower so they read as heavy)
            v = b["body"].velocity
            s = v.length
            tgt = st["speed"] * (BR / max(b["r"], BR)) ** 0.25
            if s > 1e-6:
                b["body"].velocity = v * (tgt / s)
        mon.check(w)
        if render_cb:
            render_cb(D, st)
    rep = mon.report(finished=st["winner"] is not None)
    out = [b for b in D.live() if math.hypot(b["body"].position.x - CX, b["body"].position.y - CY) > R0 - b["r"] + 4]
    if out:
        rep["ok"] = False
        rep["problems"] = rep["problems"] + [f"{len(out)} balls outside the ring"]
    return {"duel": D, "world": w, "st": st, "parts": D.parts, "report": rep}


def pace(r):
    st = r["st"]
    end = st["winner_t"] or 99
    acts = st["acts"]
    rep = E.pacing(st["lead_changes"] + [t for t in acts[::12]], end, acts)
    rep.update(E.climax(acts, end))
    rep["lead_changes"] = len(st["lead_changes"])
    # the race must be close at the end: loser at >= 55 % of the goal when the winner crosses
    los = st["fill"][1 - st["winner"]] if st["winner"] is not None else 0
    rep["loser_frac"] = round(los / st["goal"], 2)
    rep["pacing_ok"] = (rep["pacing_ok"] and rep["climax_ok"] and st["winner"] is not None
                        and rep["lead_changes"] >= 2 and rep["loser_frac"] >= 0.55)
    return rep


def prepare(spec):
    spec = dict(spec)
    if "_tuned" in spec:
        return spec
    best = None
    T = float(spec.get("target_seconds", 15))
    for k in range(16):
        sp = {**spec, "seed": spec["seed"] + k}
        r = simulate(sp)
        if not r["report"]["ok"] or r["st"]["winner"] is None:
            continue
        pc = pace(r)
        end = r["st"]["winner_t"]
        score = (0 if pc["pacing_ok"] else 10) - min(pc["lead_changes"], 5) + abs(end - T) * 0.4 - pc["loser_frac"] * 3
        if best is None or score < best[0]:
            best = (score, sp, pc, end)
        if pc["pacing_ok"] and pc["lead_changes"] >= 3 and abs(end - T) < 3.5 and pc["loser_frac"] > 0.8:
            break
    if best is None:
        raise RuntimeError("no valid law duel found")
    spec = best[1]
    spec["_tuned"] = {"winner_t": round(best[3], 2), **best[2]}
    return spec


def sanity(spec):
    r = simulate(spec)
    rep = dict(r["report"])
    rep["winner_t"] = r["st"]["winner_t"]
    pc = pace(r)
    rep.update(pc)
    if not pc["pacing_ok"]:
        rep["ok"] = False
        rep.setdefault("problems", []).append(f"boring stretch / weak ending / no comeback: {pc}")
    return rep


# -------------------------------------------------------------------- render
def brick(ctx, part, rgb, x, y, alpha=1.0, pop=0.0):
    s = BRICK_R * (0.9 + 0.25 * pop)
    ctx.new_path()
    rr = s * 0.3
    x0, y0, x1, y1 = x - s, y - s, x + s, y + s
    ctx.arc(x1 - rr, y0 + rr, rr, -math.pi / 2, 0); ctx.arc(x1 - rr, y1 - rr, rr, 0, math.pi / 2)
    ctx.arc(x0 + rr, y1 - rr, rr, math.pi / 2, math.pi); ctx.arc(x0 + rr, y0 + rr, rr, math.pi, 1.5 * math.pi)
    ctx.close_path()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill_preserve()
    ctx.set_source_rgba(1, 1, 1, 0.35 + 0.6 * pop); ctx.set_line_width(3); ctx.stroke()


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    S = {"ev": 0, "win_tv": None, "snaps": [0.3, 2.0, 5.0], "bump": [0.0, 0.0], "D": None}

    def col(D, tm):
        return TEAM_RIM[tm] if D.parts[tm]["flag"] else D.parts[tm]["rgb"]

    def draw(D, st):
        S["D"] = D
        w = D.w
        tv = vw.frames / E.FPS
        parts = D.parts
        while S["ev"] < len(w.events):
            t, kind, idx, lab = w.events[S["ev"]]
            S["ev"] += 1
            if kind == "grow":
                b = w.balls[idx]
                p = b["body"].position
                fx.ring(p.x, p.y, b["part"]["rgb"], r0=b["r"], r1=b["r"] + 40, life=0.22, width=6)
                S["bump"][b["team"]] = 1.0
            elif kind == "split":
                b = w.balls[idx]
                p = b["body"].position
                fx.ring(p.x, p.y, b["part"]["rgb"], r0=SPLIT_R * 0.5, r1=SPLIT_R * 2.6, life=0.2, width=4)
                S["bump"][b["team"]] = 1.0
            elif kind == "brick":
                x, y = lab
                fx.burst(x, y, [col(D, idx), (1, 1, 1)], n=6, speed=(120, 320), life=(0.12, 0.25), size=(3, 6), gravity=0)
                S["bump"][idx] = 1.0
            elif kind == "blocked":
                b = w.balls[idx]
                p = b["body"].position
                fx.ring(p.x, p.y, (1, 0.3, 0.25), r0=b["r"] + 2, r1=b["r"] + 14, life=0.18, width=5)
            elif kind == "lead":
                S["bump"][idx] = 1.8
                fx.shake(6, 0.14)
                x = E.W / 2 + (-250 if idx == 0 else 250)
                fx.ring(x, 330, col(D, idx), r0=40, r1=220, life=0.45, width=12)
                E.moment("lead", x, 330)
                S["snaps"].append(tv + 0.05)
            elif kind == "boost":
                x = E.W / 2 + (-250 if idx == 0 else 250)
                fx.ring(x, 330, col(D, idx), r0=40, r1=200, life=0.4, width=10)
                E.moment("save", x, 450)
            elif kind == "turbo":
                fx.icon("TURBO", CX, CY, size=260, rgb=(1, 0.5, 0.35), life=1.1)
                fx.shake(10, 0.3)
                S["snaps"].append(tv + 0.6)
            elif kind == "win":
                fx.confetti(CX, CY, E.flag_colors(parts[idx]) + [(1, 0.84, 0.2)], n=120)
                fx.ring(CX, CY, (1, 0.84, 0.2), r1=520, life=0.7, width=14)
                fx.shake(12, 0.3)
        fx.update(1 / E.FPS)
        S["bump"] = [max(0.0, v - 4 / E.FPS) for v in S["bump"]]
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG); ctx.paint()
        ctx.save(); ctx.translate(dx, dy)
        turbo = st["turbo"] is not None and st["winner"] is None
        pulse = 0.5 + 0.5 * math.sin(tv * 14)
        ctx.new_path()
        ctx.set_source_rgb(1, 0.45 + 0.3 * pulse, 0.35) if turbo else ctx.set_source_rgb(0.92, 0.94, 1.0)
        ctx.set_line_width(14 + (6 * pulse if turbo else 0))
        ctx.arc(CX, CY, R0 + 7, 0, 2 * math.pi); ctx.stroke()
        for k in D.bricks:
            pop = max(0.0, 1 - (w.t - k["t"]) / 0.2)
            brick(ctx, parts[k["team"]], col(D, k["team"]), k["x"], k["y"], 1.0, pop)
        live = D.live()
        for b in live:
            p, v = b["body"].position, b["body"].velocity
            sp = max(v.length, 1)
            ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.25)
            ctx.set_line_width(b["r"] * 1.1); ctx.set_line_cap(1)
            L = min(b["r"] * 2.2, 60)
            ctx.move_to(p.x, p.y); ctx.line_to(p.x - v.x / sp * L, p.y - v.y / sp * L); ctx.stroke()
        for b in live:
            p = b["body"].position
            if st["under"] == b["team"] and st["winner"] is None:
                ctx.new_path(); ctx.set_source_rgba(*col(D, b["team"]), 0.25 + 0.25 * pulse)
                ctx.arc(p.x, p.y, b["r"] + 7, 0, 2 * math.pi); ctx.fill()
            if b["part"]["flag"]:
                ctx.new_path(); ctx.set_source_rgb(*TEAM_RIM[b["team"]]); ctx.arc(p.x, p.y, b["r"] + 4, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, b["part"], p.x, p.y, b["r"], 1.0, b["body"].angle)
        fx.draw(ctx)
        ctx.restore()
        # HUD: law pictogram + big % for each team, a race bar to the goal line
        f = st["fill"]
        for tm in (0, 1):
            x = E.W / 2 + (-250 if tm == 0 else 250)
            part = parts[tm]
            pct = int(math.floor(f[tm] * 100 + 1e-9)) if st["winner"] != tm else int(round(D.goal * 100))
            sz = 110 * (1 + 0.15 * S["bump"][tm])
            E.text(ctx, f"{pct}%", x, 330, sz, col(D, tm) if not part["flag"] else (1, 1, 1))
            if part["flag"]:
                ctx.new_path(); ctx.set_source_rgb(*TEAM_RIM[tm]); ctx.arc(x - 60, 430, 36, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, part, x - 60, 430, 30)
            E.draw_icon(ctx, D.laws[tm], x + 58, 430, 84, tv, rgb=col(D, tm))
            if st["leader"] == tm and st["winner"] is None:
                ctx.new_path(); ctx.set_source_rgb(1, 0.84, 0.2)
                ctx.move_to(x - 22, 222); ctx.line_to(x + 22, 222); ctx.line_to(x, 190); ctx.close_path(); ctx.fill()
            # race bar
            x0, wb, y0 = 110, E.W - 260, 520 + tm * 46
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(x0, y0, wb, 30); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(*col(D, tm)); ctx.rectangle(x0, y0, wb * min(1.0, f[tm] / st["goal"]), 30); ctx.fill()
            if st["under"] == tm and st["winner"] is None:   # BOOST mark (comeback device) in front of its bar
                E.draw_icon(ctx, "X2", 62, y0 + 15, 58 * (1 + 0.12 * pulse), tv, rgb=col(D, tm))
        gx = 110 + (E.W - 260) * D.goal / st["goal"]   # the goal line (slides left in overtime)
        ctx.new_path(); ctx.set_source_rgb(1, 0.84, 0.2); ctx.rectangle(gx, 506, 8, 104); ctx.fill()   # goal line
        ctx.new_path(); ctx.move_to(gx + 8, 506); ctx.line_to(gx + 58, 522); ctx.line_to(gx + 8, 538); ctx.close_path(); ctx.fill()   # pennant
        E.text(ctx, f"{int(round(D.goal * 100))}%", gx + 4, 645, 40, (1, 0.84, 0.2))
        E.text(ctx, "VS", E.W / 2, 330, 50, (0.7, 0.75, 0.9))
        if st["winner"] is not None:
            if S["win_tv"] is None:
                S["win_tv"] = tv
            nm = parts[st["winner"]]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 1660, 92 if len(nm) <= 8 else 70, (1, 0.84, 0.2))
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[1]:
                E.text(ctx, "Did you call it?", E.W / 2, 1745, 46, (0.85, 0.88, 1.0), bold=False)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[2]:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE for a new battle every day"))
        elif tv < 2.4:
            hook = spec.get("hook_text") or f"{D.laws[0]} vs {D.laws[1]}"
            E.text(ctx, hook, E.W / 2, 1650, 80 if len(hook) <= 18 else 62)
            E.text(ctx, spec.get("hook_sub", f"First to fill {int(round(D.goal * 100))}% wins"), E.W / 2, 1725, 42,
                   (0.8, 0.85, 1.0), bold=False)
        for s_ in sorted(S["snaps"]):
            if s_ not in vw.snapshots and tv >= s_:
                vw.write(snapshot_key=s_)
                break
        else:
            vw.write()

    res = simulate(spec, render_cb=draw)
    st, w = res["st"], res["world"]
    if S["win_tv"] is None:
        S["win_tv"] = vw.frames / E.FPS
    win_tv = S["win_tv"]
    S["snaps"] += [win_tv + 0.5, win_tv + 1.8]
    for _ in range(int(E.outro(spec, 2.2, 0.7, 0.9)[0] * E.FPS)):
        draw(res["duel"], st)
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    last = {"hit": -1, "grow": -1, "split": -1, "brick": -1}
    nsplit = [0, 0]
    for (t, kind, idx, s) in w.events:
        if kind == "hit" and t - last["hit"] > 0.08:
            last["hit"] = t
            au.add(t, E.tone(E.midi(55 + (idx * 5) % 12), 0.07, 0.04, 30))
        elif kind == "grow" and t - last["grow"] > 0.05:   # pitch falls as the ball gets bigger (it is getting heavy)
            last["grow"] = t
            au.add(t, E.tone(E.midi(max(40, 76 - int(s) // 8)), 0.12, 0.16, 18, True))
        elif kind == "split" and t - last["split"] > 0.04:   # pitch climbs with the count
            last["split"] = t
            tm = w.balls[idx]["team"]
            nsplit[tm] += 1
            au.add(t, E.tone(E.midi(64 + min(nsplit[tm], 40) // 2), 0.06, 0.12, 35, True))
        elif kind == "brick" and t - last["brick"] > 0.04:   # a short knock
            last["brick"] = t
            au.add(t, E.tone(E.midi(48), 0.07, 0.22, 40))
            au.add(t, E.tone(E.midi(60), 0.04, 0.12, 50, True))
        elif kind == "lead":
            au.add(t, E.tone(E.midi(76), 0.12, 0.22, 18, True)); au.add(t + 0.08, E.tone(E.midi(83), 0.16, 0.22, 14, True))
        elif kind == "boost":
            for j, nn in enumerate((67, 71, 74)):
                au.add(t + 0.05 * j, E.tone(E.midi(nn), 0.1, 0.18, 20, True))
        elif kind == "turbo":
            au.add(t, E.tone(45, 0.9, 0.55, 4))
    end = st["winner_t"] or dur
    t = 0.0
    while t < end:
        frac = t / max(end, 1e-6)
        au.add(t, E.tone(70, 0.09, 0.28, 28))
        t += 0.5 - 0.28 * frac
    for j, nn in enumerate([72, 76, 79, 84]):
        au.add(win_tv + 0.12 * j, E.tone(E.midi(nn), 1.0, 0.25, 3.5))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    parts = res["parts"]
    win = st["winner"]
    ranking = [parts[win]["name"], parts[1 - win]["name"]] if win is not None else []
    return {"duration": round(dur, 2), "winner": parts[win]["name"] if win is not None else None,
            "participants": [p["name"] for p in parts], "ranking": ranking, "laws": st["laws"],
            "lead_changes": len(st["lead_changes"]), "world_check": res["report"], "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
