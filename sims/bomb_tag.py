"""Bomb Tag (hot potato): balls bounce in a round arena with zero gravity. One ball carries a lit bomb.
Touching another ball passes the bomb on (real collisions decide everything). When the fuse runs out
the carrier explodes and is out; the blast knocks the others away and the nearest ball catches the
next bomb. After every blast the arena wall closes in (real geometry) and the balls speed up, so the
final duel is a frantic back-and-forth in a small ring: nobody is safe until the very last second.

Spec: seed, participants ("colors"|"countries"), n / countries / colors (3–8), speed, hook_text,
hook_sub, matchday (league: shows "MATCHDAY N" in the hook).
Usage: python bomb_tag.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CX, CY, R0 = E.W / 2, 1080, 450
# Owner 2026-12-14: "当たってるのに渡ってなくない？もっとポンポン渡りそう". Measured on 12-12r/12-14q/12-14s: 10-20 touches per
# video by the carrier did NOT pass the bomb (a 0.45 s cooldown after every pass blocked the quick back-and-forth, and
# the pymunk begin-callback missed some grazes). Now every NEW touch by the carrier passes it, checked geometrically
# every substep; only the touch that is still going on from the last pass is ignored (no instant ping-pong inside
# one collision). A pass is shown by the bomb flying across (no "PASS!" text).
PASS_COOLDOWN = 0.08
TOUCH_GAP = 2.0


def fuse_for(alive, first):
    # owner 2026-12-12: even 4 s without a blast felt long -> shorter fuses (was 3.2 / min(4.2, 2.5+0.25n))
    return 2.8 if first else min(3.3, 2.1 + 0.2 * alive)


def wall(w, outside_problems):
    """Perfectly elastic round wall, enforced every substep. (Moving pymunk static segments keeps stale
    contacts and lets balls slip through, so the shrinking ring is handled here exactly.)"""
    for b in w.balls:
        if b["done"]:
            continue
        body = b["body"]
        dx, dy = body.position.x - CX, body.position.y - CY
        d = math.hypot(dx, dy)
        lim = w.R - b["r"]
        if d > lim:
            if d > w.R + 2 and len(outside_problems) < 10:
                outside_problems.append(f"t={w.t:.2f} {b['part']['name']}: outside the ring")
            nx, ny = dx / d, dy / d
            v = body.velocity
            vn = v.x * nx + v.y * ny
            if vn > 0:
                body.velocity = (v.x - 2 * vn * nx, v.y - 2 * vn * ny)
                if w.t - w._last_sound.get(("wall", b["idx"]), -1) > 0.06:
                    w._last_sound[("wall", b["idx"])] = w.t
                    w.events.append((w.t, "hit", b["idx"], min(1.0, abs(vn) / 900)))
            body.position = (CX + nx * lim, CY + ny * lim)


def build(spec):
    rng = np.random.default_rng(spec["seed"])
    parts = E.participants(spec, rng)
    n = len(parts)
    w = E.World(gravity=(0, 0), bounds=(CX - R0 - 40, CY - R0 - 40, CX + R0 + 40, CY + R0 + 40))
    w.R = R0
    w.unjam = E.Unjam("arena", arena=(CX, CY, R0), seed=spec.get("seed", 0))   # anti-stall safety net (12-10)
    E.apply_twists(w, spec, arena=(CX, CY, R0), T=spec.get("target_seconds", 22))
    r = 48 if n <= 5 else 42
    speed = float(spec.get("speed", 580))
    starts = E.start_layout(E.start_style(spec), n, CX, CY, r, rng, R0)   # rotating opening (owner 12-11/12-12)
    for i, p in enumerate(parts):
        x0, y0, d = starts[i]
        pos = (x0, y0)
        w.add_ball(p, i, pos, r, mass=1.0, elasticity=1.0, friction=0.0, vel=(speed * math.cos(d), speed * math.sin(d)))
    return w, parts, speed, rng


def simulate(spec, render_cb=None, max_t=60):
    w, parts, speed0, rng = build(spec)
    n = len(parts)
    st = {"holder": int(rng.integers(n)), "fuse_end": fuse_for(n, True), "fuse_len": fuse_for(n, True),
          "last_pass": -9.0, "speed": speed0, "R_goal": R0, "winner": None, "winner_t": None, "ko": []}
    w.events.append((0.0, "bomb", st["holder"], 0))

    touching = set()

    def passes(world):
        """Geometric contact check after every substep: a new touch by the carrier hands the bomb over."""
        h = st["holder"]
        H = world.balls[h]
        if st["winner"] is not None or H["done"]:
            touching.clear()
            return
        hp = H["body"].position
        now = set()
        for b in world.balls:
            if b["done"] or b is H:
                continue
            if (b["body"].position - hp).length <= b["r"] + H["r"] + TOUCH_GAP:
                now.add(b["idx"])
        new = [k for k in now if (h, k) not in touching and (k, h) not in touching]
        touching.clear()
        touching.update((h, k) for k in now)
        if not new or world.t - st["last_pass"] < PASS_COOLDOWN:
            return
        other = min(new, key=lambda k: (world.balls[k]["body"].position - hp).length)
        st["holder"] = other
        st["last_pass"] = world.t
        touching.clear()
        touching.update((other, k) for k in now | {h} if k != other)
        tp = world.balls[other]["body"].position
        # the receiver's current touches (incl. the giver) are not new for it
        for b in world.balls:
            if not b["done"] and b["idx"] != other and (b["body"].position - tp).length <= b["r"] + world.balls[other]["r"] + TOUCH_GAP:
                touching.add((other, b["idx"]))
        world.events.append((world.t, "pass", other, h))
        if st["fuse_end"] - world.t < 0.8 and st.get("close_for") != st["fuse_end"]:   # one warning per fuse
            st["close_for"] = st["fuse_end"]
            world.events.append((world.t, "close", h, other))

    mon = E.WorldMonitor(vmax=4000, stuck_secs=5.0)
    dt = 1 / E.FPS
    tv = 0.0
    outside = []
    while st["winner"] is None and w.t < max_t:
        for _ in range(6):
            w.step(dt / 6, substeps=1)
            wall(w, outside)
            passes(w)
        live = [b for b in w.balls if not b["done"]]
        # fuse runs out -> carrier explodes
        if w.t >= st["fuse_end"]:
            V = w.balls[st["holder"]]
            p = V["body"].position
            w.remove_ball(V)
            st["ko"].append((w.t, V["idx"]))
            w.events.append((w.t, "boom", V["idx"], 1.0))
            live = [b for b in w.balls if not b["done"]]
            for b in live:   # blast wave pushes everyone away (stronger when close)
                d = b["body"].position - p
                dist = max(d.length, 1.0)
                b["body"].apply_impulse_at_local_point(d / dist * min(900.0, 260000.0 / dist), (0, 0))
            if len(live) == 1:
                st["winner"], st["winner_t"] = live[0], w.t
                w.events.append((w.t, "win", live[0]["idx"], 1.0))
                break
            nxt = min(live, key=lambda b: (b["body"].position - p).length)
            st["holder"] = nxt["idx"]
            st["last_pass"] = w.t
            st["fuse_len"] = fuse_for(len(live), False)
            st["fuse_end"] = w.t + st["fuse_len"]
            st["speed"] *= 1.1
            st["R_goal"] = R0 * (0.42 + 0.58 * (len(live) - 2) / max(1, n - 2)) if n > 2 else R0
            w.events.append((w.t, "bomb", nxt["idx"], 0))
            if len(live) == 2:
                w.events.append((w.t, "final", -1, 0))
        # arena closes in smoothly (real collision geometry)
        if w.R > st["R_goal"] + 0.5:
            w.R = max(st["R_goal"], w.R - 140 * dt)
        # keep the balls lively: blasts can push them faster, which decays back to the round's speed
        for b in live:
            v = b["body"].velocity
            sp = v.length
            if sp > 1e-6:
                tgt = max(st["speed"], sp * 0.97)
                b["body"].velocity = v * (tgt / sp)
        mon.check(w)
        if render_cb:
            tv = render_cb(w, st)
    rep = mon.report(finished=st["winner"] is not None)
    if outside:
        rep["ok"] = False
        rep["problems"] = rep["problems"] + outside
    return {"world": w, "st": st, "parts": parts, "report": rep}


def pace(r):
    w, st = r["world"], r["st"]
    end = st["winner_t"] or 99
    kos = [t for (t, _) in st["ko"]]
    passes = [t for (t, k, _, _) in w.events if k == "pass"]
    hits = sorted(passes + [t for (t, k, _, _) in w.events if k == "hit"])
    rep = E.pacing(kos[:-1], end, hits)   # the last KO is the winning moment itself
    n = len(r["parts"])
    alive_at = [n - sum(1 for k in kos if k < t) for t in passes]
    # climax: passes (the "will it blow on you?" moments) weighted per ball still in
    rep.update(E.climax(passes, end, weights=[1.0 / max(a, 1) for a in alive_at]))
    rep["passes"] = len(passes)
    final_start = kos[-2] if len(kos) >= 2 else 0.0
    rep["final_passes"] = sum(1 for t in passes if t > final_start)
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"] and rep["final_passes"] >= 2
    return rep


def prepare(spec):
    spec = dict(spec)
    if "_tuned" in spec:
        return spec
    best = None
    for k in range(14):
        sp = {**spec, "seed": spec["seed"] + k}
        r = simulate(sp)
        if not r["report"]["ok"] or r["st"]["winner"] is None:
            continue
        pc = pace(r)
        score = (0 if pc["pacing_ok"] else 10) - min(pc["final_passes"], 6)
        if best is None or score < best[0]:
            best = (score, sp, pc, r["st"]["winner_t"])
        if pc["pacing_ok"] and pc["final_passes"] >= 4:
            break
    if best is None:
        raise RuntimeError("no valid bomb tag found")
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
        rep.setdefault("problems", []).append(f"boring stretch / weak ending: {pc}")
    return rep


# -------------------------------------------------------------------- render
def draw_bomb(ctx, x, y, r, frac, t):
    """Round black bomb with a burning fuse; frac = fuse left (0..1)."""
    ctx.new_path(); ctx.set_source_rgb(0.08, 0.08, 0.1); ctx.arc(x, y, r, 0, 2 * math.pi); ctx.fill()
    ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.35); ctx.arc(x - r * 0.35, y - r * 0.35, r * 0.25, 0, 2 * math.pi); ctx.fill()
    L = r * (0.4 + 1.0 * frac)
    ctx.new_path(); ctx.set_source_rgb(0.85, 0.75, 0.55); ctx.set_line_width(5)
    ctx.move_to(x + r * 0.5, y - r * 0.8); ctx.curve_to(x + r * 0.8, y - r * 1.2, x + L * 0.6, y - r - L * 0.4, x + L * 0.7, y - r - L * 0.6)
    ctx.stroke()
    fl = 0.6 + 0.4 * math.sin(t * 40)
    ctx.new_path(); ctx.set_source_rgba(1, 0.8, 0.2, 0.9); ctx.arc(x + L * 0.7, y - r - L * 0.6, 7 + 4 * fl, 0, 2 * math.pi); ctx.fill()
    ctx.new_path(); ctx.set_source_rgba(1, 1, 0.8, 1); ctx.arc(x + L * 0.7, y - r - L * 0.6, 3 + 2 * fl, 0, 2 * math.pi); ctx.fill()


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    md = spec.get("matchday")
    hook = spec.get("hook_text") or "DON'T HOLD THE BOMB"   # the matchup first, the series second (2026-12-09)
    sub = spec.get("hook_sub", "Touch someone to pass it on")
    if md:
        sub = f"Matchday {md} · {sub}"
    S = {"ev": 0, "win_tv": None, "snaps": [0.2, 1.5, 3.0], "trails": {}, "tv": 0.0, "fly": None}
    FLY_S = 0.14

    def draw(w, st):
        tv = vw.frames / E.FPS
        while S["ev"] < len(w.events):
            t, kind, idx, lab = w.events[S["ev"]]
            S["ev"] += 1
            if kind == "twist":
                E.twist_fx(fx, lab, w=w, idx=idx)
                continue
            if kind == "unjam":
                p = w.balls[idx]["body"].position
                E.unjam_fx(fx, p.x, p.y, w.balls[idx]["r"])
                continue
            if kind == "close":   # passed it on just before the blast: a warning mark, no words (owner 12-14)
                p = w.balls[idx]["body"].position
                fx.icon("DANGER", p.x, p.y - w.balls[idx]["r"] - 70, size=90, rgb=(1, 0.5, 0.3), life=0.8)
                fx.shake(6, 0.15)
                E.moment("close", p.x, p.y)
                continue
            if kind in ("hit", "bomb"):
                continue
            V = w.balls[idx] if idx >= 0 else None
            if kind == "pass":   # the bomb visibly jumps from the giver to the receiver (no "PASS!" text)
                p = V["body"].position
                g = w.balls[lab]["body"].position
                S["fly"] = (g.x, g.y, lab, idx, tv)
                fx.ring(p.x, p.y, (1, 0.8, 0.3), r0=V["r"], r1=V["r"] + 70, life=0.22, width=8)
                fx.burst((p.x + g.x) / 2, (p.y + g.y) / 2, [(1, 0.85, 0.4), (1, 1, 1)], n=10, speed=(200, 520),
                         life=(0.15, 0.3), size=(3, 6), gravity=0)
                fx.shake(4, 0.08)
                E.moment("pass", (p.x + g.x) / 2, (p.y + g.y) / 2)
            elif kind == "boom":
                p = V["body"].position
                # the BOMB explodes; the ball is thrown out whole (flag respect rule, engine.FX.knockout)
                fx.burst(p.x, p.y, [(1, 0.6, 0.1), (1, 0.9, 0.3), (0.25, 0.25, 0.28)], n=60,
                         speed=(300, 1300), life=(0.4, 1.0), size=(5, 14), gravity=0)
                dv = p - (CX, CY)
                dl = max(dv.length, 1.0)
                fx.knockout(V["part"], p.x, p.y, V["r"], dv.x / dl * 700, dv.y / dl * 700, ring=160)
                fx.ring(p.x, p.y, (1, 0.6, 0.15), r1=360, life=0.45, width=16)
                fx.ring(p.x, p.y, (1, 1, 1), r1=200, life=0.25, width=8)
                fx.shake(18, 0.35)
                fx.popup(f"{V['part']['name']} OUT!", E.W / 2, 1720 - 160, (1, 0.45, 0.35), life=1.2, size=60)
                S["snaps"].append(tv + 0.1)
                if len([b for b in w.balls if not b["done"]]) > 1:   # the winning blast is not a teaser moment
                    E.moment("ko", p.x, p.y)
            elif kind == "final":
                fx.popup("FINAL DUEL!", CX, CY + 330, (1, 0.85, 0.3), life=1.2, size=72)   # below the small ring, not on the balls
            elif kind == "win":
                p = V["body"].position
                fx.confetti(p.x, p.y, E.flag_colors(V["part"]) + [(1, 0.84, 0.2)], n=110)
                fx.ring(p.x, p.y, (1, 0.84, 0.2), r1=500, life=0.7, width=14)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG); ctx.paint()
        ctx.save(); ctx.translate(dx, dy)
        E.draw_twists(ctx, w, w.t)
        live = [b for b in w.balls if not b["done"]]
        final = len(live) == 2 and st["winner"] is None
        left = max(0.0, st["fuse_end"] - w.t)
        frac = left / st["fuse_len"]
        # arena: rim glows redder as the fuse burns down
        heat = 1 - frac if st["winner"] is None else 0
        pulse = 0.5 + 0.5 * math.sin(tv * (8 + 20 * heat))
        ctx.new_path()
        ctx.set_source_rgb(0.92, 0.94 - 0.6 * heat * pulse, 1.0 - 0.7 * heat * pulse)
        ctx.set_line_width(14 + 6 * heat * pulse)
        ctx.arc(CX, CY, w.R + 7, 0, 2 * math.pi); ctx.stroke()
        E.ARENA_R = (CX, CY, w.R)
        for b in live:
            p = b["body"].position
            tr = S["trails"].setdefault(b["idx"], [])
            tr.append((p.x, p.y))
            if len(tr) > 6:
                tr.pop(0)
            for q, (x, y) in enumerate(tr[:-1]):
                ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.06 + 0.04 * q)
                ctx.arc(x, y, b["r"] * (0.55 + 0.07 * q), 0, 2 * math.pi); ctx.fill()
        for b in live:
            p = b["body"].position
            rr = b["r"]
            if st["winner"] is b:
                rr *= 1 + min(1.0, (tv - (S["win_tv"] or tv)) * 3) * 0.8
            holder = b["idx"] == st["holder"] and st["winner"] is None
            if holder:   # danger glow around the carrier, faster as the fuse burns
                ctx.new_path(); ctx.set_source_rgba(1, 0.25, 0.1, 0.25 + 0.35 * pulse)
                ctx.arc(p.x, p.y, rr + 14 + 8 * pulse, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, b["part"], p.x, p.y, rr, 1.0, b["body"].angle)
            fly = S["fly"]
            if holder and fly and fly[3] == b["idx"] and tv - fly[4] < FLY_S:   # bomb in the air: giver -> receiver
                u = (tv - fly[4]) / FLY_S
                gx, gy = fly[0] + rr * 0.55, fly[1] - rr * 0.55
                tx, ty = p.x + rr * 0.55, p.y - rr * 0.55
                bx, by = gx + (tx - gx) * u, gy + (ty - gy) * u - 70 * math.sin(math.pi * u)
                for q in range(1, 4):   # short motion trail
                    uq = max(0.0, u - 0.12 * q)
                    ctx.new_path(); ctx.set_source_rgba(1, 0.7, 0.25, 0.35 - 0.1 * q)
                    ctx.arc(gx + (tx - gx) * uq, gy + (ty - gy) * uq - 70 * math.sin(math.pi * uq), rr * 0.45, 0, 2 * math.pi)
                    ctx.fill()
                draw_bomb(ctx, bx, by, rr * 0.6, frac, tv)
            elif holder:
                draw_bomb(ctx, p.x + rr * 0.55, p.y - rr * 0.55, rr * 0.55, frac, tv)
        fx.draw(ctx)
        ctx.restore()
        # HUD: roster (top), fuse bar, headline
        n = len(w.balls)
        per = min(n, 4)
        for i, b in enumerate(w.balls):
            row, col = divmod(i, per)
            x = E.W / 2 + (col - (per - 1) / 2) * 250
            y = 440 + row * 92
            al = 0.3 if b["done"] else 1.0
            E.disc(ctx, b["part"], x - 80, y, 26, al)
            nm = b["part"]["name"]
            E.text(ctx, nm if len(nm) <= 8 else nm[:7] + ".", x - 46, y + 9, 24, (1, 1, 1), alpha=al, anchor="l")
            if b["done"]:
                ctx.new_path(); ctx.set_source_rgba(1, 0.3, 0.3, 0.9); ctx.set_line_width(5)
                ctx.move_to(x - 46, y); ctx.line_to(x + 66, y); ctx.stroke()   # strike the name, never the flag
            elif b["idx"] == st["holder"] and st["winner"] is None:
                draw_bomb(ctx, x - 60, y - 22, 12, frac, tv)
        if st["winner"] is not None:
            nm = st["winner"]["part"]["name"]
            E.text(ctx, f"{nm} SURVIVES!", E.W / 2, 300, 92 if len(nm) <= 7 else 70)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[1]:
                E.text(ctx, "Did you call it?", E.W / 2, 1660, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[2]:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE to see who tops the table" if md
                                    else "SUBSCRIBE for a new battle every day"))
        else:
            if tv < 2.2:
                E.text(ctx, hook, E.W / 2, 250, 84 if len(hook) <= 20 else 66)
                E.text(ctx, sub, E.W / 2, 320, 42, (0.8, 0.85, 1.0), bold=False)
            else:
                head = "FINAL DUEL" if final else f"{len(live)} LEFT"
                E.text(ctx, head, E.W / 2, 300, 88, (1, 0.5, 0.4) if final else (1, 1, 1))
            # fuse bar
            x0, y0, wb = 140, 1610, E.W - 280
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.15); ctx.rectangle(x0, y0, wb, 22); ctx.fill()
            ctx.new_path(); ctx.set_source_rgb(1, 0.55 - 0.35 * heat, 0.15); ctx.rectangle(x0, y0, wb * frac, 22); ctx.fill()
            if not any(k == "boom" and w.t - t < 1.2 for (t, k, _, _) in w.events[-40:]):
                E.text(ctx, f"BOOM IN {left:0.1f}s", E.W / 2, y0 - 16, 40 * (1 + 0.06 * heat * pulse), (1, 0.8, 0.6))
        for s_ in sorted(S["snaps"]):
            if s_ not in vw.snapshots and tv >= s_:
                vw.write(snapshot_key=s_)
                break
        else:
            vw.write()
        return tv

    res = simulate(spec, render_cb=draw)
    st, w = res["st"], res["world"]
    # winner celebration (~2 s): world frozen, effects keep moving
    S["win_tv"] = vw.frames / E.FPS
    S["snaps"] += [S["win_tv"] + 0.6, S["win_tv"] + 1.8]
    win_tv = S["win_tv"]
    for _ in range(int(E.outro(spec, 2.2, 0.7, 0.9)[0] * E.FPS)):
        draw(w, st)
    dur = vw.frames / E.FPS
    # audio (sim time == video time: one physics frame per video frame)
    au = E.Audio(dur)
    last = -1.0
    for (t, kind, idx, s) in w.events:
        if kind == "hit" and t - last > 0.05:
            last = t
            au.add(t, E.tone(E.midi(62 + (idx * 7) % 12), 0.14, 0.08 + 0.08 * s, 22))
        elif kind == "twist":
            E.twist_sound(au, t)
        elif kind == "unjam":
            E.unjam_sound(au, t)
        elif kind == "pass":
            au.add(t, E.tone(E.midi(79), 0.1, 0.2, 25, True)); au.add(t + 0.07, E.tone(E.midi(84), 0.12, 0.18, 25, True))
        elif kind == "boom":
            nz = np.random.default_rng(int(t * 1000)).normal(0, 1, int(E.SR * 0.7)).astype(np.float32)
            env = np.exp(-6 * np.arange(len(nz)) / E.SR)
            au.add(t, nz * env * 0.5)
            au.add(t, E.tone(45, 0.8, 0.6, 4))
    # fuse ticks: faster as each fuse burns down
    kos = [t for (t, _) in st["ko"]]
    starts = [0.0] + kos[:-1]
    for a, b in zip(starts, kos):
        t = a
        while t < b - 0.05:
            frac = (b - t) / max(b - a, 1e-6)
            au.add(t, E.tone(1500, 0.03, 0.08, 60))
            t += 0.12 + 0.38 * frac
    for j, nn in enumerate([72, 76, 79, 84]):
        au.add(win_tv + 0.12 * j, E.tone(E.midi(nn), 1.0, 0.25, 3.5))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    order = [w.balls[i]["part"]["name"] for (_, i) in st["ko"]]
    return {"duration": round(dur, 2), "winner": st["winner"]["part"]["name"] if st["winner"] else None,
            "participants": [p["name"] for p in res["parts"]],
            "ranking": ([st["winner"]["part"]["name"]] if st["winner"] else []) + list(reversed(order)),
            "ko_order": order, "passes": sum(1 for e in w.events if e[1] == "pass"),
            "world_check": res["report"], "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
