"""Floor Dive (2026-12-17, new format): "8 glass floors. Every break doubles your power. First one out wins."

4-6 balls burst out at the top of a glass tower with stacked glass floors. Every floor is split into panes; each
pane shows a number (its HP). A ball's hit takes its POWER off the pane it bounces on. The ball that lands the final
hit on a pane gets POWER x2 (or x10, spec.mult) and drops through; anyone standing on that pane drops too, but gets
no bonus. Deeper floors are much thicker (HP grows faster than one ball's power), so a lone leader stalls deep down
while the pack rains through its holes and pounds the same pane: whoever lands the LAST hit steals the doubling.
The first ball through the bottom (gold) floor wins - and the race goes on for the other places (owner 2026-12-18:
"終わるタイミングおかしい。初めて脱落で終わってる。順位とかわからんのに順位表が動いてる"): once the winner is out the tower
COLLAPSES (every pane's number runs down to 0 at its own pace), the rest fall out one by one, and a row of numbered
finish slots under the headline fills in the order they come out. The video ends when every place is decided
(all but one out; the last one is LAST), so the standings card only ever moves by places the viewer saw.

Readable without words: the pane numbers count down on every hit, the glass gets thicker and cracks, the power number
sits on every ball and pops x2 when it breaks a pane (the comeback mark: the thief's number jumps).
Climax: the gold last floor (biggest numbers), everyone arrives, the beat speeds up, a big shatter and the winner
falls out of the tower.

Research basis (research/EXTERNAL.md 2026-12-17 row 1): "One ball vs N glass floors, power x2 per floor" was the
biggest 2D outlier of the week (113x its channel median). Ours is a race of several flags with shared panes, the
last-hit steal and thicker deep glass - our own rules, not their video.

Spec: seed, participants, n (4-6), countries/colors, floors (6-10), mult (2 | 10), panes (3-6 per floor),
hook_text, hook_sub, matchday.
Usage: python floor_dive.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

XL, XR = 110, 970                 # tower inner walls
TOP, Y0, YLAST = 520, 650, 1540   # ceiling, first floor, last floor (top surfaces)
EXIT_Y = 1700                     # a ball below this has left the tower (winner)
GOAL_Y = 1600                     # chequered finish band under the gold floor
FLY_Y = 1580                      # finishers fly up to their slot from here (visible part of the frame)
SLOT_Y = 420                      # numbered finish slots under the headline
PODIUM_AT = 0.5                   # s after the last place is decided: the podium starts
BR = 30                           # ball radius
G = 3000.0                        # gravity
GLASS = (0.55, 0.88, 1.0)
GOLD = (1.0, 0.82, 0.3)


def fmt(v):
    v = int(v)
    if v >= 1_000_000_000:
        return f"{v / 1e9:.0f}B" if v >= 10_000_000_000 else f"{v / 1e9:.1f}B"
    if v >= 10_000_000:
        return f"{v / 1e6:.0f}M"
    if v >= 1_000_000:
        return f"{v / 1e6:.1f}M"
    if v >= 10_000:
        return f"{v / 1e3:.0f}K"
    if v >= 1000:
        return f"{v / 1e3:.1f}K"
    return str(v)


def layout(spec):
    F = int(spec.get("floors", 8))
    P = int(spec.get("panes", 5))
    mult = int(spec.get("mult", 2))
    gap = (YLAST - Y0) / (F - 1)
    return F, P, mult, gap


class Tower:
    def __init__(self, spec):
        self.rng = np.random.default_rng(spec["seed"])
        rng = self.rng
        self.spec = spec
        self.parts = E.participants(spec, rng)
        self.F, self.P, self.mult, self.gap = layout(spec)
        # HP grows faster than one ball's power (x mult per pane broken): deep glass needs the pack (comeback)
        self.grow = float(spec.get("hp_grow", self.mult * 1.0))
        h0 = float(spec.get("hp0", 4))
        self.floors = []
        pw = (XR - XL) / self.P
        for k in range(self.F):
            y = Y0 + k * self.gap
            base = h0 * self.grow ** k * (1.5 if k == self.F - 1 else 1.0)
            hp = [max(1, int(round(base * float(rng.uniform(0.8, 1.25))))) for _ in range(self.P)]
            if base >= 20:   # round numbers read better
                hp = [int(round(v, -1 if v < 1000 else -2)) for v in hp]
            self.floors.append({"y": y, "th": 10 + 12 * k / max(1, self.F - 1), "hp": hp, "hp0": list(hp),
                                "flash": [0.0] * self.P, "x0": [XL + i * pw for i in range(self.P)], "pw": pw})
        self.w = E.World(gravity=(0, G), bounds=(XL - 60, TOP - 300, XR + 60, EXIT_Y + 200))
        self.w.add_segment((XL - 8, TOP - 200), (XL - 8, EXIT_Y + 150), radius=8, elasticity=1.0, friction=0.0)
        self.w.add_segment((XR + 8, TOP - 200), (XR + 8, EXIT_Y + 150), radius=8, elasticity=1.0, friction=0.0)
        self.w.add_segment((XL - 8, TOP - 8), (XR + 8, TOP - 8), radius=8, elasticity=1.0, friction=0.0)
        n = len(self.parts)
        rise = max(40.0, min(85.0, self.gap - 2 * BR - 14))
        self.bounce_v = math.sqrt(2 * G * rise)
        cx = (XL + XR) / 2
        for i, p in enumerate(self.parts):   # a tight cluster under the ceiling bursts sideways (fan)
            a = math.pi * (0.15 + 0.7 * (i + 0.5) / n)
            pos = (cx + math.cos(a) * 40 * (1 if i % 2 else -1), TOP + 60 + (i % 2) * 40)
            vx = (i - (n - 1) / 2) / max(1, (n - 1) / 2) * 620 + float(rng.normal(0, 60))
            b = self.w.add_ball(p, i, pos, BR, mass=1.0, elasticity=0.9, friction=0.0, vel=(vx, -200))
            b["power"] = 1
            b["level"] = 0          # index of the next floor below the ball
            b["last_hit"] = -9.0
            b["pop"] = 0.0
            b["breaks"] = 0
        _ = a

    def pane_at(self, fl, x):
        i = int((x - XL) / fl["pw"])
        return min(self.P - 1, max(0, i))

    def live(self):
        return [b for b in self.w.balls if not b["done"]]


def simulate(spec, render_cb=None, max_t=45):
    T_ = Tower(spec)
    w = T_.w
    rng = T_.rng
    st = {"tower": T_, "winner": None, "winner_t": None, "lead": None, "lead_changes": [], "hits": [], "breaks": [],
          "hit_floor": [], "final": False, "final_t": None, "drops": [],
          "finish": [], "end_t": None, "collapse_t": None}
    n_all = len(w.balls)
    need = max(1, n_all - 1)          # places to decide on screen: all but the last one
    mon = E.WorldMonitor(vmax=4000, stuck_secs=4.0)
    dt = 1 / E.FPS
    SUB = 4

    def collapse(t0):
        """After the winner is out the whole tower gives way: every pane counts down to 0 by its own deadline
        (upper floors first), so the others come out within a few seconds, in an order physics decides."""
        st["collapse_t"] = t0
        w.events.append((t0, "collapse", -1, 0))
        for k, fl in enumerate(T_.floors):
            fl["dead"] = [t0 + 0.5 + 2.6 * k / max(1, T_.F - 1) + float(rng.uniform(0.0, 0.9)) for _ in range(T_.P)]
            fl["hp_c"] = list(fl["hp"])

    def decay():
        t0 = st["collapse_t"]
        if t0 is None:
            return
        for k, fl in enumerate(T_.floors):
            for i in range(T_.P):
                if fl["hp"][i] <= 0:
                    continue
                f = (w.t - t0) / max(1e-6, fl["dead"][i] - t0)
                v = int(math.ceil(fl["hp_c"][i] * max(0.0, 1 - f)))
                if v < fl["hp"][i]:
                    fl["hp"][i] = v
                    if v == 0:
                        st["breaks"].append(w.t)
                        w.events.append((w.t, "break", -1, (k, i)))

    def contacts():
        for b in T_.live():
            body = b["body"]
            p, v = body.position, body.velocity
            # which floor is below? (skip floors whose pane under the ball is gone)
            L = b["level"]
            while L < T_.F:
                fl = T_.floors[L]
                if p.y - BR > fl["y"] + fl["th"]:   # fully below this floor: it is passed
                    L += 1
                    continue
                break
            if L != b["level"]:
                b["level"] = L
            if L >= T_.F:
                if p.y > EXIT_Y and not b.get("finished"):
                    b["finished"] = True
                    st["finish"].append((w.t, b["idx"]))
                    place = len(st["finish"])
                    if st["winner"] is None:
                        st["winner"], st["winner_t"] = b, w.t
                        w.events.append((w.t, "win", b["idx"], place))
                        collapse(w.t)
                    else:
                        w.events.append((w.t, "place", b["idx"], place))
                    w.remove_ball(b)
                    if len(st["finish"]) >= need:
                        st["end_t"] = w.t
                        w.events.append((w.t, "end", b["idx"], place))
                continue
            fl = T_.floors[L]
            i = T_.pane_at(fl, p.x)
            if p.y + BR >= fl["y"] and p.y < fl["y"] + fl["th"] and v.y > 0:
                if fl["hp"][i] > 0:
                    body.position = (p.x, fl["y"] - BR)
                    kick = float(rng.normal(0, 140))
                    vx = max(-900, min(900, v.x * 0.92 + kick))
                    body.velocity = (vx, -T_.bounce_v * float(rng.uniform(0.9, 1.08)))
                    if w.t - b["last_hit"] > 0.08:
                        b["last_hit"] = w.t
                        fl["hp"][i] = max(0, fl["hp"][i] - b["power"])
                        fl["flash"][i] = 1.0
                        st["hits"].append(w.t)
                        st["hit_floor"].append((w.t, L))
                        w.events.append((w.t, "pane", b["idx"], (L, i)))
                        if fl["hp"][i] == 0:
                            b["power"] = min(b["power"] * T_.mult, 10 ** 12)
                            b["breaks"] += 1
                            b["pop"] = 1.0
                            st["breaks"].append(w.t)
                            w.events.append((w.t, "break", b["idx"], (L, i)))
                            body.velocity = (vx * 0.3, 260)   # the breaker drops through at once
            # underside of the floor above (a ball thrown up into it)
            if L > 0:
                up = T_.floors[L - 1]
                j = T_.pane_at(up, p.x)
                if up["hp"][j] > 0 and p.y - BR < up["y"] + up["th"] and v.y < 0:
                    body.position = (p.x, up["y"] + up["th"] + BR)
                    body.velocity = (v.x, abs(v.y) * 0.4)

    while st["end_t"] is None and w.t < max_t:
        for _ in range(SUB):
            w.step(dt / SUB, substeps=1)
            contacts()
            if st["end_t"] is not None:
                break
        decay()
        live = T_.live()
        if not live:
            break
        for b in live:
            v = b["body"].velocity
            if v.length > 2400:
                b["body"].velocity = v * (2400 / v.length)
            b["pop"] = max(0.0, b["pop"] - 2.5 * dt)
        for fl in T_.floors:
            fl["flash"] = [max(0.0, f - 6 * dt) for f in fl["flash"]]
        # leader = deepest ball (most power breaks ties); keeps the lead until someone is clearly deeper
        key = lambda b: (b["level"], b["power"], -b["idx"])   # noqa: E731
        top = max(live, key=key)
        cur = w.balls[st["lead"]] if st["lead"] is not None else None
        lead = cur["idx"] if cur is not None and key(cur)[:2] >= key(top)[:2] else top["idx"]
        if st["lead"] is not None and lead != st["lead"] and w.t > 1.0 and st["winner"] is None:
            st["lead_changes"].append(w.t)
            w.events.append((w.t, "lead", lead, 0))
        st["lead"] = lead
        if not st["final"] and max(b["level"] for b in live) >= T_.F - 1:
            st["final"], st["final_t"] = True, w.t
            w.events.append((w.t, "final", lead, 0))
        if st["end_t"] is None:
            mon.check(w)
        if render_cb:
            render_cb(T_, st)
    rep = mon.report(finished=st["end_t"] is not None)
    return {"tower": T_, "world": w, "st": st, "parts": T_.parts, "report": rep}


def ranking(w, st):
    """Exit order (what the finish slots show), then whoever is still inside (the LAST one)."""
    out = [w.balls[i] for _, i in st["finish"]]
    rest = sorted((b for b in w.balls if not b.get("finished")), key=lambda b: (-b["level"], -b["power"], b["idx"]))
    return out + rest


def pace(r):
    st = r["st"]
    end = st["end_t"] or 99
    rep = E.pacing(sorted(st["breaks"] + st["lead_changes"] + [t for t, _ in st["finish"]]), end, st["hits"] + st["breaks"])
    F = r["tower"].F
    ev = [(t, 1 + 2 * k / F) for t, k in st["hit_floor"]] + [(t, 3.0) for t in st["breaks"]] + [(t, 4.0) for t, _ in st["finish"]]
    rep.update(E.climax([t for t, _ in ev], end, weights=[x for _, x in ev]))
    rep["lead_changes"] = len(st["lead_changes"])
    rep["breaks"] = len(st["breaks"])
    rep["places_decided"] = len(st["finish"]) + (1 if st["end_t"] is not None else 0)
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"] and st["end_t"] is not None and rep["lead_changes"] >= 2
    return rep


def prepare(spec):
    spec = dict(spec)
    if "_tuned" in spec:
        return spec
    T = float(spec.get("target_seconds", 19))
    best = None
    for k in range(18):
        sp = {**spec, "seed": spec["seed"] + k}
        r = simulate(sp)
        if not r["report"]["ok"] or r["st"]["end_t"] is None:
            continue
        pc = pace(r)
        end = r["st"]["end_t"]
        ft = [t for t, _ in r["st"]["finish"]]
        crowd = sum(max(0.0, 0.3 - (b_ - a_)) for a_, b_ in zip(ft, ft[1:]))   # places a viewer can tell apart
        score = (0 if pc["pacing_ok"] else 10) - min(pc["lead_changes"], 6) * 0.7 + abs(end - T) * 0.5 + pc["max_quiet"] * 0.5 \
            + crowd * 12
        if best is None or score < best[0]:
            best = (score, sp, pc, end)
        if pc["pacing_ok"] and pc["lead_changes"] >= 4 and abs(end - T) < 3 and crowd == 0:
            break
    if best is None:
        raise RuntimeError("no valid floor dive found")
    spec = best[1]
    spec["_tuned"] = {"end_t": round(best[3], 2), **best[2]}
    return spec


def sanity(spec):
    r = simulate(spec)
    rep = dict(r["report"])
    rep["winner_t"] = r["st"]["winner_t"]
    rep["end_t"] = r["st"]["end_t"]
    pc = pace(r)
    rep.update(pc)
    if not pc["pacing_ok"]:
        rep["ok"] = False
        rep.setdefault("problems", []).append(f"boring stretch / weak ending / no comeback: {pc}")
    return rep


# -------------------------------------------------------------------- render
def num(ctx, s, x, y, size, rgb=(1, 1, 1), outline=None):
    """Pane / ball numbers drawn directly (part of the stage, not HUD text; balls cover them on purpose)."""
    ctx.select_font_face("DejaVu Sans", 0, 1)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    x0, y0 = x - ext.width / 2 - ext.x_bearing, y - ext.height / 2 - ext.y_bearing
    if outline:
        ctx.move_to(x0, y0); ctx.text_path(s)
        ctx.set_source_rgb(*outline); ctx.set_line_width(max(3, size * 0.16)); ctx.stroke()
    ctx.move_to(x0, y0)
    ctx.set_source_rgb(*rgb)
    ctx.show_text(s)
    ctx.new_path()


def draw_floors(ctx, T_, st, tv):
    for k, fl in enumerate(T_.floors):
        last = k == T_.F - 1
        hot = last and st["final"] and st["winner"] is None
        for i in range(T_.P):
            hp = fl["hp"][i]
            if hp <= 0:
                continue
            x0, pw, y, th = fl["x0"][i] + 3, fl["pw"] - 6, fl["y"], fl["th"]
            f = fl["flash"][i]
            base = GOLD if last else GLASS
            if hot:
                p = 0.5 + 0.5 * math.sin(tv * 12)
                base = (1.0, 0.7 + 0.15 * p, 0.25)
            col = tuple(c + (1 - c) * f * 0.8 for c in base)
            ctx.new_path(); ctx.set_source_rgba(*col, 0.55 + 0.35 * f)
            ctx.rectangle(x0, y, pw, th); ctx.fill()
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.85); ctx.set_line_width(3)
            ctx.move_to(x0, y + 1.5); ctx.line_to(x0 + pw, y + 1.5); ctx.stroke()
            # cracks: more lines as the pane loses HP
            dmg = 1 - hp / max(1, fl["hp0"][i])
            ncr = int(dmg * 6)
            if ncr:
                r_ = np.random.default_rng(k * 31 + i)
                ctx.set_source_rgba(1, 1, 1, 0.9); ctx.set_line_width(2)
                for c in range(ncr):
                    cx = x0 + pw * float(r_.uniform(0.15, 0.85))
                    ctx.new_path(); ctx.move_to(cx, y)
                    for s in range(3):
                        ctx.line_to(cx + float(r_.uniform(-18, 18)) * (s + 1), y + th * (s + 1) / 3)
                    ctx.stroke()
            num(ctx, fmt(hp), x0 + pw / 2, y + th + 22, 32 + 6 * min(1, k / 4), (1, 1, 1), outline=(0.05, 0.07, 0.15))


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    md = spec.get("matchday")
    F, P, mult, _ = layout(spec)
    # the rule must be on screen in the first second (owner 12-18: "出たら勝ちなんか。それがわからんかった"): when the
    # headline is taken (league "MATCHDAY N", a twist), the rule moves to the sub line
    hook = spec.get("hook_text") or "FIRST ONE OUT WINS"
    if hook == "FIRST ONE OUT WINS":
        sub = spec.get("hook_sub", f"{F} glass floors. Every break = power x{mult}.")
    else:
        sub = "First one out wins!"
    if md and f"MATCHDAY {md}" not in hook.upper():
        sub = f"Matchday {md} · {sub}"
    S = {"ev": 0, "win_tv": None, "snaps": [0.3, 2.0, 4.5], "trails": {}, "slot_tv": [], "first_tv": None, "fly": []}

    def draw(T_, st):
        w = T_.w
        tv = vw.frames / E.FPS
        if st["winner"] is not None and S["first_tv"] is None:
            S["first_tv"] = tv
        if st["end_t"] is not None and S["win_tv"] is None:
            S["win_tv"] = tv
        while S["ev"] < len(w.events):
            t, kind, idx, lab = w.events[S["ev"]]
            S["ev"] += 1
            V = w.balls[idx] if idx is not None and idx >= 0 else None
            if kind == "pane":
                p = V["body"].position
                fx.burst(p.x, p.y + BR, [GLASS, (1, 1, 1)], n=4, speed=(120, 300), life=(0.1, 0.2), size=(2, 4), gravity=900)
            elif kind == "break":
                k, i = lab
                fl = T_.floors[k]
                x = fl["x0"][i] + fl["pw"] / 2
                cols = [GOLD, (1, 1, 1)] if k == T_.F - 1 else [GLASS, (1, 1, 1), (0.8, 0.95, 1)]
                fx.burst(x, fl["y"] + fl["th"] / 2, cols, n=26 if V is not None else 14, speed=(150, 700),
                         life=(0.35, 0.8), size=(4, 10), gravity=1600)
                if V is not None:
                    fx.ring(V["body"].position.x, V["body"].position.y, V["part"]["rgb"], r0=BR, r1=BR + 80, life=0.3, width=7)
                    E.moment("escape", x, fl["y"], weight=1.0 + 1.6 * k / max(1, T_.F - 1))
                fx.shake(5 + 4 * k / T_.F if V is not None else 3, 0.12)
                if len(S["snaps"]) < 12:
                    S["snaps"].append(tv + 0.05)
            elif kind == "lead":
                p = V["body"].position
                fx.ring(p.x, p.y, (1, 0.84, 0.2), r0=BR, r1=BR + 60, life=0.3, width=6)
                E.moment("lead", p.x, p.y)
            elif kind == "final":
                fx.shake(9, 0.25)
                fl = T_.floors[-1]
                fx.ring((XL + XR) / 2, fl["y"], GOLD, r0=60, r1=420, life=0.6, width=12)
            elif kind == "win":
                p = V["body"].position
                fx.ring(p.x, EXIT_Y - 120, (1, 0.84, 0.2), r1=420, life=0.6, width=14)
                fx.confetti(p.x, EXIT_Y - 160, E.flag_colors(V["part"]) + [(1, 0.84, 0.2)], n=80)
                fx.shake(16, 0.35)
                S["fly"].append((V["part"], p.x, min(p.y, FLY_Y), tv, lab - 1))
            elif kind == "place":
                p = V["body"].position
                col = E.MEDAL[lab - 1] if lab <= 3 else (0.7, 0.74, 0.85)
                fx.ring(p.x, EXIT_Y - 120, col, r1=240, life=0.45, width=10)
                fx.shake(8, 0.2)
                S["fly"].append((V["part"], p.x, min(p.y, FLY_Y), tv, lab - 1))
            elif kind == "collapse":
                fx.shake(12, 0.4)
                fx.ring((XL + XR) / 2, (Y0 + YLAST) / 2, (1, 1, 1), r0=80, r1=620, life=0.5, width=10)
            elif kind == "end":
                fx.confetti(E.W / 2, 760, E.flag_colors(st["winner"]["part"]) + [(1, 0.84, 0.2)], n=110)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG); ctx.paint()
        ctx.save(); ctx.translate(dx, dy)
        # tower: walls + ceiling, open bottom with a glow
        ctx.new_path(); ctx.set_source_rgb(0.92, 0.94, 1.0); ctx.set_line_width(12)
        ctx.move_to(XL - 8, YLAST + 90); ctx.line_to(XL - 8, TOP - 8); ctx.line_to(XR + 8, TOP - 8); ctx.line_to(XR + 8, YLAST + 90)
        ctx.stroke()
        draw_floors(ctx, T_, st, tv)
        E.finish_line(ctx, XL, XR, GOAL_Y)       # the way out = the goal
        live = T_.live()
        if not live:
            live = []
        for b in live:   # trails
            p = b["body"].position
            tr = S["trails"].setdefault(b["idx"], [])
            tr.append((p.x, p.y))
            if len(tr) > 7:
                tr.pop(0)
            for q, (x, y) in enumerate(tr[:-1]):
                fr = q / len(tr)
                ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.05 + 0.18 * fr)
                ctx.arc(x, y, BR * (0.4 + 0.5 * fr), 0, 2 * math.pi); ctx.fill()
        for b in live:
            p = b["body"].position
            rr = BR * (1 + 0.25 * b["pop"])
            if st["lead"] == b["idx"] and st["winner"] is None:
                ctx.new_path(); ctx.set_source_rgb(1, 0.84, 0.2); ctx.arc(p.x, p.y, rr + 5, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, b["part"], p.x, p.y, rr, 1.0, 0.0)
        for b in live:   # power number on a pill above every ball (pops when it doubles)
            p = b["body"].position
            s = fmt(b["power"])
            sz = 30 * (1 + 0.6 * b["pop"])
            wpx = 16 + sz * 0.62 * len(s)
            y = p.y - BR - 20 - 8 * b["pop"]
            ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.95)
            E._pill(ctx, p.x - wpx / 2, y, wpx, sz + 10)
            ctx.fill()
            num(ctx, s, p.x, y, sz, (1, 1, 1), outline=(0.05, 0.05, 0.1))
        fx.draw(ctx)
        ctx.restore()
        # HUD: headline + numbered finish slots (every place is seen being decided)
        n = len(w.balls)
        landed = E.draw_flyers(ctx, S["fly"], tv, n, y=SLOT_Y) if S["fly"] else 0
        fin = [w.balls[i]["part"] for _, i in st["finish"]][:landed]
        ages = [tv - (f_[3] + E.FLY_S) for f_ in S["fly"]]
        last = None
        if st["end_t"] is not None and landed == len(st["finish"]):
            rest = [b for b in w.balls if not b.get("finished")]
            last = rest[0]["part"] if rest else None
        if tv >= 2.2 or st["winner"] is not None:
            E.finish_line(ctx, 150, 200, SLOT_Y - 14, h=28)   # small chequered flag: these slots = the finish order
            E.finish_slots(ctx, fin, n, y=SLOT_Y, ages=ages, last=last)
        if st["end_t"] is not None:
            nm = st["winner"]["part"]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 310, 84 if len(nm) <= 9 else 62, (1, 0.84, 0.2))
            E.podium(ctx, [w.balls[i]["part"] for _, i in st["finish"]][:3], tv - S["win_tv"] - PODIUM_AT)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[2] + E.PODIUM_S:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE to see who tops the table" if md
                                    else "SUBSCRIBE for a new battle every day"))
        elif st["winner"] is not None:
            k = len(st["finish"]) + 1
            head = f"RACE FOR {k}{'ST' if k == 1 else 'ND' if k == 2 else 'RD' if k == 3 else 'TH'}!"
            E.text(ctx, head, E.W / 2, 310, 84, (1, 0.6, 0.3))
        elif tv < 2.2:
            E.text(ctx, hook, E.W / 2, 290, 84 if len(hook) <= 18 else 64)
            E.text(ctx, sub, E.W / 2, 370, 38, (0.8, 0.85, 1.0), bold=False)
        else:
            lv = max(b["level"] for b in live)
            left = T_.F - lv
            head = "LAST FLOOR!" if st["final"] else f"{left} FLOORS TO GO"
            E.text(ctx, head, E.W / 2, 310, 80, (1, 0.6, 0.3) if st["final"] else (1, 1, 1))
        for s_ in sorted(S["snaps"]):
            if s_ not in vw.snapshots and tv >= s_:
                vw.write(snapshot_key=s_)
                break
        else:
            vw.write()

    res = simulate(spec, render_cb=draw)
    st, w = res["st"], res["world"]
    T_ = res["tower"]
    if S["win_tv"] is None:
        S["win_tv"] = vw.frames / E.FPS
    win_tv = S["win_tv"]
    S["snaps"] += [win_tv + 0.5, win_tv + 1.8]
    for _ in range(int((E.outro(spec, 2.2, 0.7, 0.9)[0] + E.PODIUM_S) * E.FPS)):   # freeze -> podium -> CTA
        draw(T_, st)
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    last = -1.0
    for (t, kind, idx, lab) in w.events:
        if kind == "pane" and t - last > 0.035:
            last = t
            k, i = lab
            au.add(t, E.tone(E.midi(76 + 2 * k + (idx * 3) % 5), 0.06, 0.12, 40, True))
        elif kind == "break":
            k, i = lab
            nz = np.random.default_rng(int(t * 1000)).normal(0, 1, int(E.SR * 0.25)).astype(np.float32)
            nz = np.diff(nz, prepend=0)   # bright "glass" noise
            au.add(t, nz * np.exp(-16 * np.arange(len(nz)) / E.SR) * 0.35)
            for j, nn in enumerate((88, 93, 96)):
                au.add(t + 0.03 * j, E.tone(E.midi(nn - k), 0.12, 0.08, 22))
            au.add(t, E.tone(E.midi(48 - k), 0.2, 0.25, 12))
        elif kind == "lead":
            au.add(t, E.tone(E.midi(67), 0.08, 0.15, 25, True)); au.add(t + 0.05, E.tone(E.midi(74), 0.1, 0.15, 25, True))
        elif kind == "final":
            au.add(t, E.tone(45, 0.9, 0.55, 4))
        elif kind == "win":
            nz = np.random.default_rng(7).normal(0, 1, int(E.SR * 0.6)).astype(np.float32)
            au.add(t, np.diff(nz, prepend=0) * np.exp(-7 * np.arange(len(nz)) / E.SR) * 0.4)
            for j, nn in enumerate([72, 76, 79]):
                au.add(t + 0.08 * j, E.tone(E.midi(nn), 0.3, 0.2, 8))
        elif kind == "place":
            au.add(t, E.tone(E.midi(max(60, 79 - 3 * lab)), 0.25, 0.25, 10, True))
        elif kind == "collapse":
            nz = np.random.default_rng(11).normal(0, 1, int(E.SR * 1.2)).astype(np.float32)
            au.add(t, nz * np.exp(-3 * np.arange(len(nz)) / E.SR) * 0.25)
            au.add(t, E.tone(40, 1.0, 0.5, 3))
    end = st["end_t"] or dur
    t = 0.0
    while t < end:   # driving beat that speeds up
        au.add(t, E.tone(70, 0.09, 0.28, 28))
        t += 0.46 - 0.24 * (t / max(end, 1e-6))
    for j, nn in enumerate([72, 76, 79, 84]):
        au.add(win_tv + 0.12 * j, E.tone(E.midi(nn), 1.0, 0.25, 3.5))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    order = [b["part"]["name"] for b in ranking(w, st)]
    places = len(st["finish"]) + (1 if st["end_t"] is not None and len(st["finish"]) < len(order) else 0)
    return {"duration": round(dur, 2), "winner": order[0] if st["winner"] else None,
            "participants": [p["name"] for p in res["parts"]], "ranking": order,
            # what the viewer saw being decided (pipeline/endcheck.py): finish slots filled + the LAST one
            "places_visible": places, "place_times": [round(t_, 2) for t_, _ in st["finish"]],
            "decided_t": round(st["end_t"], 2) if st["end_t"] else None,
            "lead_changes": len(st["lead_changes"]), "breaks": len(st["breaks"]),
            "world_check": res["report"], "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
