"""Sword Battle: balls (colors or country flags) each carry a spinning sword inside a round arena.
A sword hitting another ball deals damage; the ball that gets hit grows its sword (comeback rule).
Health bars stay on screen; last ball standing wins. Zero gravity, constant speed, real collisions.

Spec: seed, participants ("colors"|"countries"), n / countries (2–6 recommended), hp, damage,
growth (sword length multiplier per hit), target_seconds (auto-tunes damage), hook_text.
Usage: python sword_battle.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CX, CY, R_ARENA = E.W / 2, 1060, 460
SD_GROW = 1.3  # survivors' size multiplier in sudden death


def set_radius(w, R):
    """Move the arena wall inwards (real collision geometry, not just a drawing)."""
    n = len(w.arena)
    for k, seg in enumerate(w.arena):
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        seg.unsafe_set_endpoints((CX + R * math.cos(a0), CY + R * math.sin(a0)),
                                 (CX + R * math.cos(a1), CY + R * math.sin(a1)))
    w.space.reindex_static()
    w.R = R


def build(spec):
    rng = np.random.default_rng(spec["seed"])
    parts = E.participants(spec, rng)
    n = len(parts)
    w = E.World(gravity=(0, 0), bounds=(CX - R_ARENA - 40, CY - R_ARENA - 40, CX + R_ARENA + 40, CY + R_ARENA + 40))
    E.apply_twists(w, spec, arena=(CX, CY, R_ARENA), T=spec.get("target_seconds") or target_len(n))
    seg_n = 72
    w.arena, w.R = [], R_ARENA
    w.unjam = E.Unjam("arena", arena=(CX, CY, R_ARENA), seed=spec.get("seed", 0))   # anti-stall safety net (12-10)
    for k in range(seg_n):
        a0, a1 = 2 * math.pi * k / seg_n, 2 * math.pi * (k + 1) / seg_n
        w.arena.append(None)
        w.arena[-1] = w.add_segment((CX + R_ARENA * math.cos(a0), CY + R_ARENA * math.sin(a0)),
                      (CX + R_ARENA * math.cos(a1), CY + R_ARENA * math.sin(a1)), 10, elasticity=1.0, friction=0.0)
    r = 42 if n <= 4 else 34
    speed = spec.get("speed", 650)  # 2026-12-07 owner: faster pace (was 520)
    # rotating opening (owner 12-11/12-12); swords need the extra room
    starts = E.start_layout(E.start_style(spec), n, CX, CY, r * 1.7, rng, R_ARENA)
    for i, p in enumerate(parts):
        x0, y0, d = starts[i]
        pos = (x0, y0)
        b = w.add_ball(p, i, pos, r, mass=1.0, elasticity=1.0, friction=0.0,
                       vel=(speed * math.cos(d), speed * math.sin(d)))
        b["hp"] = float(spec.get("hp", 100))
        b["hp_max"] = b["hp"]   # mystery-item HEAL never goes above the start
        b["sword_len"] = b["r"] * 1.6
        b["spin"] = float(rng.choice([-1, 1]) * rng.uniform(4.0, 5.5))
        b["sword"] = w.attach(b, lambda body, r=b["r"], L=b["sword_len"]: pymunk.Segment(body, (r * 0.6, 0), (r + L, 0), 6))
        b["sword"].elasticity, b["sword"].friction = 0.9, 0.0
        b["hit_flash"] = -1.0
    return w, parts, speed


def simulate(spec, render_cb=None, max_t=70, slow_window=None):
    w, parts, speed = build(spec)
    dmg, growth = float(spec.get("damage", 12)), float(spec.get("growth", 1.12))
    ramp = float(spec.get("damage_ramp", 0.08))  # +8% damage per second of battle
    cool = {}
    pending = []
    sparks = []

    def on_blade_ball(arb, world):
        sa, sb = arb.shapes
        blade, ball = (sa, sb) if sa.collision_type == 2 else (sb, sa)
        att, vic = blade.pa_idx, ball.pa_idx
        if att == vic or world.balls[vic]["done"] or world.balls[att]["done"]:
            return
        key = (att, vic)
        if world.t - cool.get(key, -9) < 0.35:
            return
        cool[key] = world.t
        pending.append((att, vic, tuple(arb.contact_point_set.points[0].point_a) if arb.contact_point_set.points else None))

    lh = {"t": 0.0}   # last hit/clash (for the anti-quiet lunge, owner 2026-12-12)
    lrng = np.random.default_rng(int(spec.get("seed", 0)) + 77)

    def on_clash(arb, world):
        if world.t - cool.get("clash", -9) > 0.12:
            cool["clash"] = world.t
            lh["t"] = world.t
            world.events.append((world.t, "clash", 0, 1.0))

    w.on_contact(2, 1, on_blade_ball)
    w.on_contact(2, 2, on_clash)
    mon = E.WorldMonitor(vmax=4000, stuck_secs=8.0, stuck_px=10)
    dt = 1 / E.FPS
    winner, winner_t, tv = None, None, 0.0
    def tick():
        """One physics tick (1/180 s, 2 sub-steps) + game logic. Video frames = 3 ticks (1 in slow motion),
        so the physics is identical with or without slow motion."""
        nonlocal winner, winner_t
        w.step(dt / 3, substeps=2)
        for att, vic, pt in pending:
            A, V = w.balls[att], w.balls[vic]
            if V["done"]:
                continue
            V["hp"] -= dmg * (1 + ramp * w.t)   # escalation: later hits hurt more -> KOs spread out
            V["hit_flash"] = w.t
            # comeback rule: the ball that GETS HIT grows its sword (capped so it never exceeds the arena)
            V["sword_len"] = min(V["sword_len"] * growth, w.R * 0.8 - V["r"])
            V["sword"].unsafe_set_endpoints((V["r"] * 0.6, 0), (V["r"] + V["sword_len"], 0))
            w.events.append((w.t, "hit", vic, 1.0))
            lh["t"] = w.t
            if pt:
                sparks.append((w.t, pt, A["part"]["rgb"]))
            if V["hp"] <= 0:
                V["hp"] = 0
                w.remove_ball(V)
                w.ko_order = getattr(w, "ko_order", []) + [V["part"]["name"]]
                w.ko_times = getattr(w, "ko_times", []) + [w.t]
                w.events.append((w.t, "ko", vic, 1.0))
        pending.clear()
        alive = [b for b in w.balls if not b["done"]]
        # CLIMAX (owner: "the ending must be the highlight"): in the last stage the arena wall closes in
        # (to 58% radius over 5 s) and the last two grow a little, so clashes get more frequent toward the end.
        n_all = len(w.balls)
        stage = 3 if n_all >= 4 else 2
        if sd["t"] is None and (len(alive) <= stage if n_all > 2 else min(b["hp"] for b in alive) <= 0.6 * hp0):
            sd["t"] = w.t
            w.events.append((w.t, "sd", alive[0]["idx"], 1.0))
        boost = 1.0
        if sd["t"] is not None:
            p = min(1.0, (w.t - sd["t"]) / 5.0)
            set_radius(w, R_ARENA * (1 - 0.42 * p))
            boost = 1 + 0.25 * p
            k = SD_GROW if len(alive) == 2 else 1.0
            for b in alive:
                f = min(k / b.get("k", 1.0), 1.004)  # grow smoothly
                if f > 1.0001:
                    b["k"] = b.get("k", 1.0) * f
                    b["r"] *= f
                    b["shape"].unsafe_set_radius(b["r"])
                    b["sword_len"] *= f
                cap = w.R * 0.8 - b["r"]
                if b["sword_len"] > cap or f > 1.0001:
                    b["sword_len"] = min(b["sword_len"], cap)
                    b["sword"].unsafe_set_endpoints((b["r"] * 0.6, 0), (b["r"] + b["sword_len"], 0))
        if winner is None and len(alive) >= 2:
            E.lunge_tick(w, lh["t"], lh, lrng)
        for b in alive:  # constant speed and spin (arcade-style but continuous, no teleports)
            v = b["body"].velocity
            if v.length > 1e-3:
                b["body"].velocity = v * (speed * boost / v.length)
            b["body"].angular_velocity = b["spin"] * boost
        mon.check(w)
        if len(alive) == 1:
            winner, winner_t = alive[0], w.t

    winner_tv, tmap = None, []
    sd = {"t": None}
    hp0 = float(spec.get("hp", 100))
    while True:
        slow = bool(slow_window and winner is None and slow_window[0] <= w.t <= slow_window[1])
        if winner is None:
            for _ in range(1 if slow else 3):
                tick()
                if winner is not None:
                    winner_tv = tv + dt
                    break
        tv += dt
        tmap.append((w.t, tv))
        if render_cb:
            render_cb(w, winner, winner_tv, sparks, tv, slow)
        if (winner is not None and tv > winner_tv + E.outro(spec, spec.get("end_hold", 2.2), 0.8, 1.0)[0]) or tv > max_t:
            break
    rep = mon.report(finished=winner is not None)
    return {"world": w, "winner": winner, "winner_t": winner_t, "winner_tv": winner_tv, "report": rep,
            "parts": parts, "tmap": tmap, "sd_t": sd["t"]}


def target_len(n):
    """Battle length that keeps a KO every ~5 s: 2 balls -> 13 s duel, 4 -> 18 s, 6 -> 28 s."""
    return 13.0 if n <= 2 else min(40.0, 3.0 + 5.0 * (n - 1))


def pace(r, spec):
    w = r["world"]
    hits = [t for (t, k, i, s) in w.events if k == "hit"]
    n = len(r["parts"])
    rep = E.pacing(getattr(w, "ko_times", []), r["winner_t"] or 99, hits)
    kos = sorted(getattr(w, "ko_times", []))
    alive_at = [n - sum(1 for k in kos if k < t) for t in hits]
    rep.update(E.climax(hits, r["winner_t"] or 99, weights=[1.0 / max(a, 1) for a in alive_at]))
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"]
    if n <= 2:  # a duel has one KO by definition: judge it by length and constant hits instead
        rep["pacing_ok"] = (r["winner_t"] or 99) <= 16 and rep["max_no_hit"] <= E.MAX_NO_HIT and rep["climax_ok"]
    return rep


def prepare(spec):
    spec = dict(spec)
    if spec.get("damage") is None:
        n = len(E.participants(spec, np.random.default_rng(spec["seed"])))
        target = spec.get("target_seconds") or target_len(n)
        target = min(target, target_len(n))
        best = None
        done = False
        for k in range(12):
            for ramp in (0.06, 0.15):
                for dmg in (15, 12, 18, 10, 22, 27, 8, 33):   # most likely values first
                    sp = {**spec, "seed": spec["seed"] + k, "damage": dmg, "damage_ramp": ramp}
                    r = simulate(sp, max_t=target + 25)
                    if not r["report"]["ok"] or r["winner_t"] is None:
                        continue
                    pc = pace(r, sp)
                    err = abs(r["winner_t"] - target) + (0 if pc["pacing_ok"] else 5) \
                        + (3 * max(0.0, pc["max_quiet"] - E.TARGET_QUIET) if n > 2 else 0)
                    if best is None or err < best[0]:
                        best = (err, sp, r["winner_t"], pc)
                    if pc["pacing_ok"] and abs(r["winner_t"] - target) < 3.5 \
                            and (n <= 2 or pc["max_quiet"] <= E.TARGET_QUIET):
                        done = True   # good enough: stop searching (saves CI minutes)
                        break
                if done:
                    break
            if done:
                break
        if best is None:
            raise RuntimeError("no valid battle found")
        spec = best[1]
        spec["_tuned"] = {"winner_t": round(best[2], 2), **best[3]}
    return spec


def sanity(spec):
    r = simulate(spec)
    rep = dict(r["report"])
    rep["winner_t"] = r["winner_t"]
    pc = pace(r, spec)
    rep.update(pc)
    if not pc["pacing_ok"]:
        rep["ok"] = False
        rep.setdefault("problems", []).append(f"boring stretch: {pc}")
    return rep


def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    hook = spec.get("hook_text", "WHO WINS?")
    sub = spec.get("hook_sub", "Getting hit makes your sword longer")
    snaps = [0.3, 2.0]
    fx = E.FX(spec.get("seed", 0))
    fxs = {"ev": 0, "won": False, "tips": {}}

    def draw(w, winner, winner_t, sparks, tv, slow=False):
        while fxs["ev"] < len(w.events):   # spawn effects for this frame's physics events
            _t, kind, idx, _ = w.events[fxs["ev"]]
            fxs["ev"] += 1
            if kind == "sd":
                fx.ring(CX, CY, (1, 0.3, 0.3), r0=R_ARENA + 120, r1=R_ARENA, life=0.5, width=14)
                # below the arena, never over the fighters (2026-12-13: it sat on top of the balls)
                # owner 2026-12-14: effects read from the picture, not words -> inward-arrows mark under the arena
                fx.icon("CLOSING", CX, CY + R_ARENA + 120, size=130, rgb=(1, 0.45, 0.45), life=1.3)
                fx.shake(10, 0.3)
                continue
            if kind == "twist":
                E.twist_fx(fx, _, w=w, idx=idx)
                continue
            if kind == "unjam":
                p = w.balls[idx]["body"].position
                E.unjam_fx(fx, p.x, p.y, w.balls[idx]["r"])
                continue
            if kind == "lunge":
                E.lunge_fx(fx, w)
                continue
            if kind not in ("hit", "ko"):
                continue
            V = w.balls[idx]
            x, y = float(V["body"].position.x), float(V["body"].position.y)
            if kind == "hit":
                fx.burst(x, y, [(1, 1, 1), (1, 0.85, 0.4)], n=14,
                         speed=(220, 650), life=(0.18, 0.4), size=(3, 7), gravity=0)
                fx.ring(x, y, (1, 1, 1), r0=V["r"], r1=V["r"] + 70, life=0.22, width=6)
                fx.shake(5, 0.12)
                E.moment("hit", x, y)
            else:
                if sum(1 for b in w.balls if not b["done"]) > 1:   # not the winning KO (no spoiler in the teaser)
                    E.moment("ko", x, y)
                vv = V["body"].velocity   # flag respect rule: the KO'd ball flies off whole and fades
                fx.knockout(V["part"], x, y, V["r"], float(vv.x) * 0.5, float(vv.y) * 0.5 - 200,
                            rgb=V["part"]["rgb"], ring=240)
                fx.shake(13, 0.3)
                fx.popup("KO!", x, max(y - 70, 560), (1, 0.35, 0.35), life=1.0, size=64)
        if winner is not None and not fxs["won"]:
            fxs["won"] = True
            p = winner["body"].position
            fx.confetti(float(p.x), float(p.y), E.flag_colors(winner["part"]) + [(1, 0.84, 0.2)], n=100)
            fx.ring(float(p.x), float(p.y), (1, 0.84, 0.2), r1=460, life=0.6, width=12)
        fx.update(1 / E.FPS)
        dx, dy = fx.offset()
        ctx.set_source_rgb(*E.BG)
        ctx.paint()
        ctx.save()
        ctx.translate(dx, dy)
        sd_on = any(k == "sd" for (_, k, _, _) in w.events) and winner is None
        ctx.new_path()
        if sd_on:  # pulsing red rim during sudden death
            pulse = 0.5 + 0.5 * math.sin(tv * 12)
            ctx.set_source_rgb(1.0, 0.25 + 0.3 * pulse, 0.25 + 0.3 * pulse)
            ctx.set_line_width(14 + 8 * pulse)
        else:
            ctx.set_source_rgb(0.92, 0.94, 1.0)
            ctx.set_line_width(14)
        ctx.arc(CX, CY, w.R + 7, 0, 2 * math.pi)
        E.ARENA_R = (CX, CY, w.R)
        ctx.stroke()
        E.draw_twists(ctx, w, tv)
        for b in w.balls:
            if b["done"]:
                continue
            body = b["body"]
            p, ang = body.position, body.angle
            # sword (+ a translucent swoosh between the blade now and a few frames ago)
            a = body.local_to_world((b["r"] * 0.6, 0))
            c = body.local_to_world((b["r"] + b["sword_len"], 0))
            hist = fxs["tips"].setdefault(b["idx"] if "idx" in b else id(b), [])
            hist.append((a.x, a.y, c.x, c.y))
            if len(hist) > 4:
                hist.pop(0)
            if len(hist) >= 2 and winner is None:
                ox0, oy0, ox1, oy1 = hist[0]
                ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.22)
                ctx.move_to(a.x, a.y); ctx.line_to(c.x, c.y); ctx.line_to(ox1, oy1); ctx.line_to(ox0, oy0)
                ctx.close_path(); ctx.fill()
            ctx.set_line_cap(1)
            ctx.new_path(); ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(16)
            ctx.move_to(a.x, a.y); ctx.line_to(c.x, c.y); ctx.stroke()
            ctx.new_path(); ctx.set_source_rgb(*b["part"]["rgb"]); ctx.set_line_width(9)
            ctx.move_to(a.x, a.y); ctx.line_to(c.x, c.y); ctx.stroke()
            # physics time stops at the KO: without the winner check the last hit flash / spark ring stayed on
            # screen for the whole ending (2026-12-13s: winner turned pale, a ring stuck on its blade)
            flash = winner is None and w.t - b["hit_flash"] < 0.12
            E.disc(ctx, b["part"], p.x, p.y, b["r"], 1.0, ang)
            if flash:
                ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.6); ctx.arc(p.x, p.y, b["r"], 0, 2 * math.pi); ctx.fill()
        for (t0, pt, rgb) in (sparks if winner is None else []):
            age = w.t - t0
            if 0 <= age < 0.25:
                ctx.new_path(); ctx.set_source_rgba(*rgb, 1 - age / 0.25); ctx.set_line_width(5)
                ctx.arc(pt[0], pt[1], 12 + 80 * age, 0, 2 * math.pi); ctx.stroke()
        fx.draw(ctx)
        ctx.restore()
        if slow:
            E.vignette(ctx, 0.6)
        # HUD: health bars (top, screen-safe area)
        n = len(w.balls)
        cols = 2 if n > 3 else 1
        bw = 430 if cols == 2 else 640
        for i, b in enumerate(w.balls):
            row, col = (i // cols, i % cols)
            x = (E.W - cols * bw - (cols - 1) * 40) / 2 + col * (bw + 40)
            y = 420 + row * 66
            E.disc(ctx, b["part"], x + 22, y + 14, 20, 1.0 if not b["done"] else 0.3)
            ctx.new_path(); ctx.set_source_rgba(1, 1, 1, 0.15); ctx.rectangle(x + 54, y + 2, bw - 54, 24); ctx.fill()
            frac = max(0.0, b["hp"] / spec.get("hp", 100))
            ctx.new_path(); ctx.set_source_rgb(*b["part"]["rgb"]); ctx.rectangle(x + 54, y + 2, (bw - 54) * frac, 24); ctx.fill()
            E.text(ctx, b["part"]["name"], x + 66, y + 24, 20, (0, 0, 0), anchor="l", alpha=0.8)
            E.text(ctx, b["part"]["name"], x + 64, y + 22, 20, (1, 1, 1), anchor="l")
            if b["done"]:
                E.text(ctx, "KO", x + bw - 30, y + 23, 22, (1, 0.4, 0.4))
        if winner is not None:
            nm = winner["part"]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 330, 100 if len(nm) <= 9 else 78)
            if tv > winner_t + E.outro(spec, 2.2, 0.8, 1.0)[1]:
                E.text(ctx, "Did you call it?", E.W / 2, 1610, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > winner_t + E.outro(spec, 2.2, 0.8, 1.0)[2]:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE for a new battle every day"))
        elif tv < 2.2:
            E.text(ctx, hook, E.W / 2, 290, 96)
            E.text(ctx, sub, E.W / 2, 360, 42, (0.8, 0.85, 1.0), bold=False)
        else:
            left = sum(1 for b in w.balls if not b["done"])
            if any(k == "sd" for (_, k, _, _) in w.events):
                E.text(ctx, "SUDDEN DEATH!", E.W / 2, 330, 92 * (1 + 0.05 * math.sin(tv * 12)), (1, 0.35, 0.35))
            else:
                if n == 2:   # a 1-v-1 never shows "2 LEFT" (meaningless): the matchup instead
                    E.text(ctx, f"{w.balls[0]['part']['name']} vs {w.balls[1]['part']['name']}", E.W / 2, 330, 92)
                else:
                    E.text(ctx, "FINAL DUEL!" if left == 2 else f"{left} LEFT", E.W / 2, 330, 92)
        for st in snaps:
            if st not in vw.snapshots and tv >= st:
                vw.write(snapshot_key=st)
                return
        vw.write()

    pre = simulate(spec)  # same physics without drawing: find the decisive moment for slow motion
    sw = None
    if pre["winner_t"] is not None:
        sw = (pre["winner_t"] - spec.get("slowmo_seconds", 0.3), pre["winner_t"] + 1e-6)
    res = simulate(spec, render_cb=draw, slow_window=sw)
    w = res["world"]
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    simt = np.array([a for a, _ in res["tmap"]]); vidt = np.array([b for _, b in res["tmap"]])
    for (t, kind, idx, s) in w.events:
        t = float(np.interp(t, simt, vidt))
        if kind == "hit":
            au.add(t, E.tone(E.midi(64 + (idx * 5) % 12), 0.18, 0.22, 16, True))
        elif kind == "clash":
            au.add(t, E.tone(1800, 0.08, 0.12, 40))
        elif kind == "twist":
            E.twist_sound(au, t)
        elif kind == "unjam":
            E.unjam_sound(au, t)
        elif kind == "lunge":
            E.lunge_sound(au, t)
        elif kind == "ko":
            au.add(t, E.tone(E.midi(52), 0.5, 0.3, 5, True))
        elif kind == "sd":  # heartbeat until the winner, getting faster
            end = res["winner_tv"] or dur
            hb, gap = t, 0.55
            while hb < end:
                au.add(hb, E.tone(55, 0.18, 0.45, 12))
                au.add(hb + 0.16, E.tone(50, 0.16, 0.32, 12))
                hb += gap
                gap = max(0.3, gap * 0.92)
    if res["winner_tv"] is not None:
        for j, nn in enumerate([72, 76, 79, 84]):
            au.add(res["winner_tv"] + 0.12 * j, E.tone(E.midi(nn), 1.0, 0.25, 3.5))
    wav = out_path + ".wav"
    au.save(wav)
    dur = vw.finish(wav)
    sheet = E.contact_sheet(vw.snapshots, out_path + ".sheet.png")
    return {"duration": round(dur, 2), "winner": res["winner"]["part"]["name"] if res["winner"] else None,
            "participants": [p["name"] for p in res["parts"]], "ko_order": getattr(w, "ko_order", []),
            "world_check": res["report"], "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
