"""Ring Escape (2026-12-15, new format): "3 rings. First ball out wins."

4-6 balls burst out of the centre of three nested, counter-rotating rings made of bricks. Every brick shows a number
(its hits left); each hit counts it down, at 0 it shatters and leaves a gap. The first ball through all three rings
wins. Zero gravity, real bounces, rings really rotate (a gap moves away from you).
Comeback devices (shown, not told):
- a gap stays open for everyone: the leader smashes the way out and the chasers use it;
- the further behind a ball is (rings left), the faster it flies (flame trail + TURBO mark when it kicks in);
- balls on the far side of a ring can be knocked back through a gap (lead changes).
Climax: when someone reaches the last ring it turns red, spins faster and everyone speeds up; the escape itself
flies off with a shock ring.
The race goes on for the other places (owner 2026-12-18: "初めて脱落で終わってる。順位とかわからんのに順位表が動いてる"):
once the winner is out every brick counts down to 0 on its own (inner rings first), the others fly out one by one
and drop into numbered finish slots under the headline; the video ends when every place is decided.

Research basis (research/2026-12-14_shorts_success_patterns.md): "Will the ball escape?" is the genre that grew
CodeCraftedPhysics / satisfying.ba11s; a race of several flags through it adds "who do I root for" and numbers that
count down on every collision.

Spec: seed, participants, n (4-6), countries/colors, speed, hp (per ring), hook_text, hook_sub, matchday.
Usage: python ring_escape.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CX, CY = E.W / 2, 1080
RINGS = [165, 300, 432]          # ring radii (centre line)
BRICKS = [9, 15, 21]             # bricks per ring
TH = 26                          # ring thickness
OMEGA = [0.75, -0.55, 0.42]      # rad/s (counter-rotating)
BR = 21                          # ball radius
GOAL_R = RINGS[-1] + 50          # chequered finish circle outside the last ring (the way out = the goal)
SLOT_Y = 372                     # numbered finish slots under the headline
PODIUM_AT = 0.5
HP_COL = {1: (1.0, 0.35, 0.3), 2: (1.0, 0.65, 0.2), 3: (1.0, 0.9, 0.3), 4: (0.45, 0.9, 0.5), 5: (0.35, 0.75, 1.0)}


def build(spec):
    rng = np.random.default_rng(spec["seed"])
    parts = E.participants(spec, rng)
    n = len(parts)
    w = E.World(gravity=(0, 0), bounds=(CX - 560, CY - 700, CX + 560, CY + 700))
    speed = float(spec.get("speed", 640))
    hp = spec.get("hp") or [3, 4, 4]
    rings = []
    for k, (R, N) in enumerate(zip(RINGS, BRICKS)):
        h = [int(hp[k]) + int(rng.integers(0, 2)) for _ in range(N)]
        rings.append({"R": R, "N": N, "hp": h, "hp0": list(h), "rot": float(rng.uniform(0, 2 * math.pi)),
                      "om": OMEGA[k] * (1 if rng.random() < 0.5 else -1), "flash": [0.0] * N})
    off = float(rng.uniform(0, 2 * math.pi))
    for i, p in enumerate(parts):
        a = off + i * 2 * math.pi / n
        b = w.add_ball(p, i, (CX + math.cos(a) * 50, CY + math.sin(a) * 50), BR, mass=1.0, elasticity=1.0,
                       friction=0.0, vel=(speed * math.cos(a + 0.3), speed * math.sin(a + 0.3)))
        b["layer"] = 0
        b["boost"] = 1.0
        set_layer(b, 0)
    return w, parts, rings, speed, rng


def set_layer(b, L):
    """Balls only bump into balls in the same band (never through a brick wall)."""
    b["layer"] = L
    cat = 1 << (L + 1)
    b["shape"].filter = pymunk.ShapeFilter(categories=cat, mask=0b1 | cat)


def slot(ring, ang):
    a = (ang - ring["rot"]) % (2 * math.pi)
    return int(a / (2 * math.pi / ring["N"])) % ring["N"]


def simulate(spec, render_cb=None, max_t=45):
    w, parts, rings, speed0, rng = build(spec)
    n = len(parts)
    st = {"rings": rings, "winner": None, "winner_t": None, "speed": speed0, "final": False, "breaks": [],
          "brick_hits": [], "escapes": [], "lead": None, "lead_changes": [], "turbo": set(), "out_t": None, "hit_ring": [],
          "finish": [], "end_t": None, "collapse_t": None}
    need = max(1, n - 1)          # places decided on screen: all but the last one

    def collapse(world):
        st["collapse_t"] = world.t
        world.events.append((world.t, "collapse", -1, 0))
        for k, ring in enumerate(rings):
            ring["dead"] = [world.t + 0.3 + 0.6 * k + float(rng.uniform(0.0, 0.7)) for _ in range(ring["N"])]
            ring["hp_c"] = list(ring["hp"])

    def decay(world):
        t0 = st["collapse_t"]
        if t0 is None:
            return
        for k, ring in enumerate(rings):
            for s in range(ring["N"]):
                if ring["hp"][s] <= 0:
                    continue
                f = (world.t - t0) / max(1e-6, ring["dead"][s] - t0)
                v = int(math.ceil(ring["hp_c"][s] * max(0.0, 1 - f)))
                if v < ring["hp"][s]:
                    ring["hp"][s] = v
                    ring["flash"][s] = 1.0
                    if v == 0:
                        st["breaks"].append(world.t)
                        world.events.append((world.t, "break", -1, (k, s)))

    def rings_and_bricks(world):
        for b in world.balls:
            if b["done"]:
                continue
            if b.get("escaped"):   # flies on out of the picture, then leaves the world
                if (b["body"].position - (CX, CY)).length > RINGS[-1] + 110:
                    world.remove_ball(b)
                continue
            body = b["body"]
            dx, dy = body.position.x - CX, body.position.y - CY
            d = math.hypot(dx, dy) or 1e-6
            nx, ny = dx / d, dy / d
            v = body.velocity
            vn = v.x * nx + v.y * ny          # > 0 = moving outward
            L = b["layer"]
            # outer wall of the band = ring L (if any), inner wall = ring L-1
            for k, side in ((L, +1), (L - 1, -1)):
                if k < 0 or k >= len(rings):
                    continue
                ring = rings[k]
                if side > 0 and d + b["r"] > ring["R"] - TH / 2 and vn > 0:
                    s = slot(ring, math.atan2(dy, dx))
                    if ring["hp"][s] > 0:
                        hit(world, b, ring, k, s, nx, ny, vn, inward=True)
                    elif d - b["r"] > ring["R"] + TH / 2:   # through the gap: next band
                        set_layer(b, L + 1)
                        st["escapes"].append((world.t, b["idx"], L + 1))
                        world.events.append((world.t, "through", b["idx"], L + 1))
                        if L + 1 == len(rings):
                            b["escaped"] = True
                            st["finish"].append((world.t, b["idx"]))
                            place = len(st["finish"])
                            if st["winner"] is None:
                                st["winner"], st["winner_t"] = b, world.t
                                world.events.append((world.t, "win", b["idx"], place))
                                collapse(world)
                            else:
                                world.events.append((world.t, "place", b["idx"], place))
                            if place >= need:
                                st["end_t"] = world.t
                                world.events.append((world.t, "end", b["idx"], place))
                                return
                            continue
                        if L + 1 == len(rings) - 1 and not st["final"]:
                            st["final"] = True
                            st["speed"] *= 1.15
                            rings[-1]["om"] *= 1.8
                            world.events.append((world.t, "final", b["idx"], 0))
                elif side < 0 and d - b["r"] < ring["R"] + TH / 2 and vn < 0:
                    s = slot(ring, math.atan2(dy, dx))
                    if ring["hp"][s] > 0:
                        hit(world, b, ring, k, s, nx, ny, vn, inward=False)
                    elif d + b["r"] < ring["R"] - TH / 2:   # knocked back inside
                        set_layer(b, L - 1)
                        world.events.append((world.t, "back", b["idx"], L - 1))

    def hit(world, b, ring, k, s, nx, ny, vn, inward):
        body = b["body"]
        v = body.velocity
        rv = (v.x - 2 * vn * nx, v.y - 2 * vn * ny)
        a = float(rng.normal(0, 0.18))   # bricks are a little rough (paths never repeat forever)
        c, sn = math.cos(a), math.sin(a)
        body.velocity = (rv[0] * c - rv[1] * sn, rv[0] * sn + rv[1] * c)
        # push back to the correct side of the ring
        d = (body.position - (CX, CY)).length
        tgt = ring["R"] - TH / 2 - b["r"] - 0.5 if inward else ring["R"] + TH / 2 + b["r"] + 0.5
        body.position = (CX + nx * tgt, CY + ny * tgt)
        if world.t - b.get("last_brick", -1) < 0.05:
            return
        b["last_brick"] = world.t
        ring["hp"][s] -= 1
        ring["flash"][s] = 1.0
        st["brick_hits"].append(world.t)
        st["hit_ring"].append((world.t, k))
        world.events.append((world.t, "brick", b["idx"], (k, s)))
        if ring["hp"][s] == 0:
            st["breaks"].append(world.t)
            world.events.append((world.t, "break", b["idx"], (k, s)))

    def progress(b):
        d = (b["body"].position - (CX, CY)).length
        return b["layer"] * 1000 + d

    mon = E.WorldMonitor(vmax=5000, stuck_secs=5.0)
    dt = 1 / E.FPS
    while st["end_t"] is None and w.t < max_t:
        for _ in range(5):
            w.step(dt / 5, substeps=1)
            for ring in rings:
                ring["rot"] += ring["om"] * dt / 5
            rings_and_bricks(w)
            if st["end_t"] is not None:
                break
        decay(w)
        live = [b for b in w.balls if not b["done"] and not b.get("escaped")] or [b for b in w.balls if not b["done"]]
        if not live:
            break
        top = max(b["layer"] for b in live)
        # leader = a ball in the furthest band; the current leader keeps it until someone passes it (no flicker)
        cur = w.balls[st["lead"]] if st["lead"] is not None else None
        lead = cur["idx"] if cur is not None and cur["layer"] == top else max(live, key=progress)["idx"]
        if st["lead"] is not None and lead != st["lead"] and w.t > 1.5 and st["winner"] is None:
            st["lead_changes"].append(w.t)
            w.events.append((w.t, "lead", lead, 0))
        st["lead"] = lead
        st["speed"] = speed0 * (1 + 0.012 * w.t) * (1.15 if st["final"] else 1)
        for b in live:
            behind = top - b["layer"]
            tgt_boost = 1.0 + 0.28 * behind
            if behind and b["idx"] not in st["turbo"]:
                st["turbo"].add(b["idx"])
                if w.t - b.get("turbo_shown", -9) > 3.0:   # show the mark once in a while, not on every flip
                    b["turbo_shown"] = w.t
                    w.events.append((w.t, "turbo", b["idx"], behind))
            elif not behind and b["idx"] in st["turbo"]:
                st["turbo"].discard(b["idx"])
            b["boost"] += (tgt_boost - b["boost"]) * 0.1
            v = b["body"].velocity
            s = v.length
            if s > 1e-6:
                b["body"].velocity = v * (st["speed"] * b["boost"] / s)
        for ring in rings:
            ring["flash"] = [max(0.0, f - 5 * dt) for f in ring["flash"]]
        if st["end_t"] is None:
            mon.check(w)
        if render_cb:
            render_cb(w, st)
    rep = mon.report(finished=st["end_t"] is not None)
    return {"world": w, "st": st, "parts": parts, "report": rep, "n": n}


def ranking(w, st):
    """Escape order (what the finish slots show), then whoever is still inside (the LAST one)."""
    out = [w.balls[i] for _, i in st["finish"]]
    rest = sorted((b for b in w.balls if not b.get("escaped")),
                  key=lambda b: -(b["layer"] * 1000 + (b["body"].position - (CX, CY)).length))
    return out + rest


def pace(r):
    st = r["st"]
    end = st["end_t"] or 99
    events = sorted(st["breaks"] + [t for t, _, _ in st["escapes"]])
    rep = E.pacing(events, end, st["brick_hits"] + st["breaks"])
    # later rings weigh more: a brick on the last ring is closer to the exit than one on the first
    wts = {}
    ev = [(t, 1 + k) for t, k in st["hit_ring"]] + [(t, 3.0) for t in st["breaks"]] + [(t, 4.0) for t, _ in st["finish"]]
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
    T = float(spec.get("target_seconds", 18))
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
        raise RuntimeError("no valid ring escape found")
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
        rep.setdefault("problems", []).append(f"boring stretch / weak ending: {pc}")
    return rep


# -------------------------------------------------------------------- render
def num(ctx, s, x, y, size, rgb=(1, 1, 1)):
    """Small brick number drawn directly (not a HUD text: bricks are covered by balls on purpose)."""
    ctx.select_font_face("DejaVu Sans", 0, 1)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    ctx.move_to(x - ext.width / 2 - ext.x_bearing, y - ext.height / 2 - ext.y_bearing)
    ctx.set_source_rgb(*rgb)
    ctx.show_text(s)
    ctx.new_path()


def goal_circle(ctx, tv):
    """Chequered circle just outside the last ring: crossing it = finishing (readable without words)."""
    N = 72
    for i in range(N):
        a0, a1 = i * 2 * math.pi / N, (i + 1) * 2 * math.pi / N
        for row, rr in enumerate((GOAL_R - 4, GOAL_R + 4)):
            c = 1.0 if (i + row) % 2 == 0 else 0.1
            ctx.new_path(); ctx.set_source_rgba(c, c, c, 0.85); ctx.set_line_width(8)
            ctx.arc(CX, CY, rr, a0, a1); ctx.stroke()


def draw_rings(ctx, st, tv, final):
    for k, ring in enumerate(st["rings"]):
        N, R = ring["N"], ring["R"]
        span = 2 * math.pi / N
        hot = final and k == len(st["rings"]) - 1
        for s in range(N):
            hp = ring["hp"][s]
            a0 = ring["rot"] + s * span + 0.035
            a1 = ring["rot"] + (s + 1) * span - 0.035
            if hp <= 0:
                continue
            col = HP_COL.get(hp, HP_COL[5])
            if hot:
                p = 0.5 + 0.5 * math.sin(tv * 12)
                col = (1.0, 0.3 + 0.25 * p, 0.25)
            f = ring["flash"][s]
            col = tuple(c + (1 - c) * f for c in col)
            ctx.new_path(); ctx.set_source_rgb(*col); ctx.set_line_width(TH)
            ctx.arc(CX, CY, R, a0, a1); ctx.stroke()
            am = (a0 + a1) / 2
            num(ctx, str(hp), CX + math.cos(am) * R, CY + math.sin(am) * R, 20, (0.08, 0.08, 0.12))


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    md = spec.get("matchday")
    # the rule must be on screen in the first second (owner 12-18: "出たら勝ちなんか。それがわからんかった"): when the
    # headline is taken (league "MATCHDAY N", a twist), the rule moves to the sub line
    hook = spec.get("hook_text") or "FIRST ONE OUT WINS"
    if hook == "FIRST ONE OUT WINS":
        sub = spec.get("hook_sub", "3 rings. Every hit breaks a brick.")
    else:
        sub = "First one out wins!"
    if md and f"MATCHDAY {md}" not in hook.upper():
        sub = f"Matchday {md} · {sub}"
    S = {"ev": 0, "win_tv": None, "snaps": [0.3, 2.0, 4.0], "trails": {}, "fly": []}

    def draw(w, st):
        tv = vw.frames / E.FPS
        rings = st["rings"]
        if st["end_t"] is not None and S["win_tv"] is None:
            S["win_tv"] = tv
        while S["ev"] < len(w.events):
            t, kind, idx, lab = w.events[S["ev"]]
            S["ev"] += 1
            V = w.balls[idx] if idx is not None and idx >= 0 else None
            if kind == "break":
                k, s = lab
                ring = rings[k]
                am = ring["rot"] + (s + 0.5) * 2 * math.pi / ring["N"]
                x, y = CX + math.cos(am) * ring["R"], CY + math.sin(am) * ring["R"]
                fx.burst(x, y, [HP_COL[1], (1, 1, 1), (1, 0.85, 0.35)], n=16 if V is not None else 10,
                         speed=(200, 650), life=(0.2, 0.5), size=(4, 9), gravity=0)
                fx.shake(5 if V is not None else 2.5, 0.1)
            elif kind == "brick":
                pass
            elif kind == "through":
                p = V["body"].position
                fx.ring(p.x, p.y, V["part"]["rgb"], r0=BR, r1=BR + 90, life=0.35, width=8)
                fx.shake(7, 0.15)
                E.moment("escape", p.x, p.y)
                if len(S["snaps"]) < 12:
                    S["snaps"].append(tv + 0.05)
            elif kind == "back":
                p = V["body"].position
                fx.ring(p.x, p.y, (1, 0.5, 0.3), r0=BR, r1=BR + 50, life=0.3, width=5)
                E.moment("close", p.x, p.y)
            elif kind == "turbo":
                p = V["body"].position
                fx.ring(p.x, p.y, (1, 0.7, 0.2), r0=BR, r1=BR + 70, life=0.35, width=8)   # no floating icon (12-16)
            elif kind == "lead":
                pass
            elif kind == "final":
                fx.icon("DANGER", CX, CY, size=150, rgb=(1, 0.4, 0.3), life=0.9)
                fx.shake(9, 0.25)
            elif kind == "win":
                p = V["body"].position
                fx.ring(p.x, p.y, (1, 0.84, 0.2), r1=420, life=0.6, width=14)
                fx.ring(p.x, p.y, (1, 1, 1), r1=220, life=0.3, width=8)
                fx.confetti(p.x, p.y, E.flag_colors(V["part"]) + [(1, 0.84, 0.2)], n=80)
                fx.shake(16, 0.35)
                S["fly"].append((V["part"], p.x, p.y, tv, lab - 1))
            elif kind == "place":
                p = V["body"].position
                col = E.MEDAL[lab - 1] if lab <= 3 else (0.7, 0.74, 0.85)
                fx.ring(p.x, p.y, col, r1=200, life=0.4, width=9)
                fx.shake(7, 0.18)
                S["fly"].append((V["part"], p.x, p.y, tv, lab - 1))
            elif kind == "collapse":
                fx.ring(CX, CY, (1, 1, 1), r0=60, r1=520, life=0.5, width=10)
                fx.shake(10, 0.35)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG); ctx.paint()
        ctx.save(); ctx.translate(dx, dy)
        final = st["final"] and st["winner"] is None
        goal_circle(ctx, tv)
        draw_rings(ctx, st, tv, final)
        live = [b for b in w.balls if not b["done"] and not b.get("escaped")]   # finishers fly to their slot
        after = st["winner"] is not None
        for b in live:   # trails; turbo balls get a long flame trail
            p = b["body"].position
            tr = S["trails"].setdefault(b["idx"], [])
            tr.append((p.x, p.y))
            if len(tr) > 9:
                tr.pop(0)
            turbo = b["idx"] in st["turbo"] and not after
            for q, (x, y) in enumerate(tr[:-1]):
                fr = q / len(tr)
                if turbo:
                    ctx.new_path(); ctx.set_source_rgba(1, 0.45 + 0.4 * fr, 0.1, 0.12 + 0.3 * fr)
                else:
                    ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.05 + 0.15 * fr)
                ctx.arc(x, y, b["r"] * (0.4 + 0.5 * fr), 0, 2 * math.pi); ctx.fill()
        for b in live:
            p = b["body"].position
            E.disc(ctx, b["part"], p.x, p.y, b["r"], 1.0, b["body"].angle)
        fx.draw(ctx)
        ctx.restore()
        # HUD: numbered finish slots (every place is seen being decided) + roster with rings passed (3 pips each)
        n = len(w.balls)
        landed = E.draw_flyers(ctx, S["fly"], tv, n, y=SLOT_Y) if S["fly"] else 0
        if tv >= 2.2 or after:
            last = None
            if st["end_t"] is not None and landed == len(st["finish"]):
                rest = [b for b in w.balls if not b.get("escaped")]
                last = rest[0]["part"] if rest else None
            E.finish_line(ctx, 150, 200, SLOT_Y - 14, h=28)   # small chequered flag: these slots = the finish order
            E.finish_slots(ctx, [w.balls[i]["part"] for _, i in st["finish"]][:landed], n, y=SLOT_Y,
                           ages=[tv - (f_[3] + E.FLY_S) for f_ in S["fly"]], last=last)
        per = min(n, 3)
        for i, b in enumerate(w.balls):
            row, col = divmod(i, per)
            x = E.W / 2 + (col - (per - 1) / 2) * 320
            y = 482 + row * 76
            lead = st["lead"] == b["idx"] and not after
            E.disc(ctx, b["part"], x - 110, y, 26)
            nm = b["part"]["name"]
            E.text(ctx, nm if len(nm) <= 8 else nm[:7] + ".", x - 74, y - 6, 24, (1, 0.84, 0.2) if lead else (1, 1, 1), anchor="l")
            for k in range(len(rings)):   # rings passed = filled pips
                done = b["layer"] > k
                ctx.new_path(); ctx.set_source_rgba(*(b["part"]["rgb"] if done else (1, 1, 1)), 1.0 if done else 0.25)
                ctx.arc(x - 66 + k * 30, y + 22, 9, 0, 2 * math.pi); ctx.fill()
        if st["end_t"] is not None:
            nm = st["winner"]["part"]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 270, 88 if len(nm) <= 9 else 66, (1, 0.84, 0.2))
            E.podium(ctx, [w.balls[i]["part"] for _, i in st["finish"]][:3], tv - S["win_tv"] - PODIUM_AT)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[1] + E.PODIUM_S:
                E.text(ctx, "Did you call it?", E.W / 2, 1640, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[2] + E.PODIUM_S:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE to see who tops the table" if md
                                    else "SUBSCRIBE for a new battle every day"))
        elif after:
            k = len(st["finish"]) + 1
            head = f"RACE FOR {k}{'ST' if k == 1 else 'ND' if k == 2 else 'RD' if k == 3 else 'TH'}!"
            E.text(ctx, head, E.W / 2, 270, 80, (1, 0.6, 0.3))
        elif tv < 2.2:
            E.text(ctx, hook, E.W / 2, 250, 84 if len(hook) <= 20 else 64)
            E.text(ctx, sub, E.W / 2, 322, 40, (0.8, 0.85, 1.0), bold=False)
        else:
            left = len(rings) - max(b["layer"] for b in live)
            head = "LAST RING!" if final else f"{left} RINGS TO GO"
            E.text(ctx, head, E.W / 2, 270, 80, (1, 0.5, 0.4) if final else (1, 1, 1))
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
    for _ in range(int((E.outro(spec, 2.2, 0.7, 0.9)[0] + E.PODIUM_S) * E.FPS)):   # freeze -> podium -> CTA
        draw(w, st)
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    last = {"brick": -1}
    for (t, kind, idx, lab) in w.events:
        if kind == "brick" and t - last["brick"] > 0.04:
            last["brick"] = t
            k, s = lab
            hp = st["rings"][k]["hp0"][s]
            au.add(t, E.tone(E.midi(60 + 5 * k + (idx * 3) % 7), 0.08, 0.13, 30, True))
        elif kind == "break":
            nz = np.random.default_rng(int(t * 1000)).normal(0, 1, int(E.SR * 0.18)).astype(np.float32)
            au.add(t, nz * np.exp(-22 * np.arange(len(nz)) / E.SR) * 0.4)
            au.add(t, E.tone(E.midi(84), 0.1, 0.12, 25))
        elif kind == "through":
            for j, nn in enumerate((72, 79, 84)[:1 + int(lab)]):
                au.add(t + 0.06 * j, E.tone(E.midi(nn), 0.16, 0.22, 14, True))
        elif kind == "back":
            au.add(t, E.tone(E.midi(55), 0.25, 0.25, 8, True))
        elif kind == "turbo":
            au.add(t, E.tone(E.midi(67), 0.08, 0.15, 25, True)); au.add(t + 0.05, E.tone(E.midi(74), 0.1, 0.15, 25, True))
        elif kind == "final":
            au.add(t, E.tone(45, 0.9, 0.55, 4))
        elif kind == "win":
            nz = np.random.default_rng(7).normal(0, 1, int(E.SR * 0.5)).astype(np.float32)
            au.add(t, nz * np.exp(-8 * np.arange(len(nz)) / E.SR) * 0.4)
        elif kind == "place":
            au.add(t, E.tone(E.midi(max(60, 79 - 3 * lab)), 0.25, 0.25, 10, True))
        elif kind == "collapse":
            nz = np.random.default_rng(11).normal(0, 1, int(E.SR * 1.0)).astype(np.float32)
            au.add(t, nz * np.exp(-3.5 * np.arange(len(nz)) / E.SR) * 0.22)
            au.add(t, E.tone(40, 0.9, 0.5, 3))
    end = st["end_t"] or dur
    t = 0.0
    while t < end:   # driving beat that speeds up
        au.add(t, E.tone(70, 0.09, 0.28, 28))
        t += 0.48 - 0.26 * (t / max(end, 1e-6))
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
