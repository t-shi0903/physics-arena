"""Clone Clash (2026-12-15, new format): a 1-vs-1 where the NUMBER on screen is the story.

Two teams (two colours or two flags) start as ONE ball each in a round zero-g arena. Every wall bounce clones the
ball (count +1, a rising "pop"). When two balls of different teams touch, BOTH vanish (neutral sparks). So both
armies grow and eat each other at the same time and the big counter at the top swings back and forth.
Comeback device (shown, not told): the team that is clearly behind glows and clones TWICE per bounce (GROW mark
next to its counter), so a lead never runs away. Climax: at ~60 % the cloning stops (pictogram banner), the wall
closes in and both armies are pushed into each other until one counter hits 0.

Research basis (research/2026-12-14_shorts_success_patterns.md): breakouts were 1v1 or 1 ball vs container, with
one growing number that moves on every collision ("1 bounce = 2 balls"), a question answerable in one line.

Spec: seed, participants ("colors"|"countries"), colors / countries (exactly 2), speed, cap, hook_text, hook_sub.
Usage: python clone_clash.py spec.json out.mp4
"""
import json
import math
import os
import sys

import numpy as np
import pymunk

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402

CX, CY, R0 = E.W / 2, 1080, 450
R_MIN = 130          # the closing wall stops here
BR = 19              # ball radius (clones)
CAP = 45             # max balls per team (render cost + readability)
GROW_UNTIL = 0.5     # fraction of target_seconds when the wall starts closing
CLOSE_LEN = 0.3      # ... and closes for this long while cloning fades out (chance per bounce 1 -> 0)
# Pops are always 1-for-1, so only cloning can change who leads. During the squeeze the clone chance fades to 0, so
# the lead can still flip until the very end; if the counts are level when it reaches 0, the next wall bounce clones
# ("sudden death"). A team's LAST ball cannot pop while cloning is still possible (it bounces off with a shield):
# nobody is wiped out by an unlucky first meeting.
CLONE_AGE = 0.3      # a fresh clone must fly this long before its own bounces clone
SHIELD_S = 0.6
TEAM_RIM = [(1.0, 0.55, 0.1), (0.2, 0.85, 1.0)]   # flag teams: orange rim vs cyan rim
UNDERDOG = 0.7       # a team with < 70 % of the other's count (and 3+ behind) clones twice per bounce


def build(spec):
    rng = np.random.default_rng(spec["seed"])
    sp = dict(spec)
    sp.setdefault("n", 2)
    parts = E.participants(sp, rng)[:2]
    if len(parts) != 2:
        raise ValueError("clone_clash needs exactly 2 teams")
    w = E.World(gravity=(0, 0), bounds=(CX - R0 - 60, CY - R0 - 60, CX + R0 + 60, CY + R0 + 60))
    w.R = R0
    speed = float(spec.get("speed", 700))
    # opening: both originals burst out of the centre in opposite directions -> first clones within ~0.6 s
    a = float(rng.uniform(0, 2 * math.pi))
    for k in range(2):
        ang = a + k * math.pi + float(rng.uniform(-0.4, 0.4))   # not point-symmetric (mirror worlds never mix)
        x, y = CX + math.cos(ang) * 45, CY + math.sin(ang) * 45
        d = ang + float(rng.uniform(-0.25, 0.25))
        add(w, parts, k, (x, y), (speed * math.cos(d), speed * math.sin(d)), r=BR * 1.6)
    return w, parts, speed, rng


def add(w, parts, team, pos, vel, r=BR):
    b = w.add_ball(parts[team], len(w.balls), pos, r, mass=1.0, elasticity=1.0, friction=0.0, vel=vel)
    b["team"] = team
    b["born"] = w.t
    # same team bounces off each other (the army spreads out instead of stacking into one blob); different teams
    # have no physical contact and POP on overlap (checked geometrically every substep; pymunk would bounce them
    # apart before they could touch)
    cat = 0b10 if team == 0 else 0b100
    b["shape"].filter = pymunk.ShapeFilter(categories=cat, mask=0b1 | cat)
    return b


def rot(v, a):
    c, s = math.cos(a), math.sin(a)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


def simulate(spec, render_cb=None, max_t=40):
    w, parts, speed0, rng = build(spec)
    T = float(spec.get("target_seconds", 15))
    cap = int(spec.get("cap", CAP))
    st = {"phase": "grow", "count": [1, 1], "speed": speed0, "R_goal": R0, "winner": None, "winner_t": None,
          "leader": None, "under": None, "pops": [], "clones": [], "lead_changes": [], "close_t": None,
          "hist": [], "p": 1.0, "saves": []}
    outside = []

    def counts():
        c = [0, 0]
        for b in w.balls:
            if not b["done"]:
                c[b["team"]] += 1
        return c

    def wall_and_clone():
        new = []
        cnt = counts()
        for b in w.balls:
            if b["done"]:
                continue
            body = b["body"]
            dx, dy = body.position.x - CX, body.position.y - CY
            d = math.hypot(dx, dy)
            lim = w.R - b["r"]
            if d > lim:
                if d > w.R + 3 and len(outside) < 10:
                    outside.append(f"t={w.t:.2f}: ball outside the ring")
                nx, ny = dx / d, dy / d
                v = body.velocity
                vn = v.x * nx + v.y * ny
                body.position = (CX + nx * lim, CY + ny * lim)
                if vn > 0:
                    # slightly rough wall: a circle keeps every path's distance from the centre forever, so the two
                    # armies would orbit in separate bands and never meet; a small random kick mixes them
                    rv = rot((v.x - 2 * vn * nx, v.y - 2 * vn * ny), float(rng.normal(0, 0.22)))
                    body.velocity = rv
                    w.events.append((w.t, "hit", b["idx"], min(1.0, abs(vn) / 900)))
                    fill = cnt[b["team"]] / cap   # logistic: crowded teams clone less, so the counters keep moving
                    if w.t - b["born"] > CLONE_AGE and rng.random() < st["p"] * max(0.12, 1.0 - fill ** 1.5):
                        new.append((b, rv, nx, ny))
        c = counts()
        for (b, rv, nx, ny) in new:
            tm = b["team"]
            k = 2 if st["under"] == tm else 1
            for j in range(k):
                if c[tm] >= cap:
                    break
                spread = float(rng.uniform(0.5, 1.1)) + 0.3 * j
                b["body"].velocity = rot(rv, -spread / 2)
                p = b["body"].position
                pos = (p.x - nx * (b["r"] * 2.3 + j * b["r"] * 2.2), p.y - ny * (b["r"] * 2.3 + j * b["r"] * 2.2))
                nb = add(w, parts, tm, pos, rot(rv, spread / 2 + 0.25 * j))
                if k == 2:   # underdog clones: short spawn shield (drawn as a ring) so they survive the crowd
                    nb["shield"] = w.t + SHIELD_S
                c[tm] += 1
                st["clones"].append((w.t, tm))
                w.events.append((w.t, "clone", nb["idx"], c[tm]))

    def annihilate():
        if w.t < 1.0:
            return
        live = [b for b in w.balls if not b["done"]]
        A = [b for b in live if b["team"] == 0]
        B = [b for b in live if b["team"] == 1]
        if not A or not B:
            return
        pa = np.array([[b["body"].position.x, b["body"].position.y] for b in A])
        pb = np.array([[b["body"].position.x, b["body"].position.y] for b in B])
        ra = np.array([b["r"] for b in A])
        rb = np.array([b["r"] for b in B])
        d = np.hypot(pa[:, None, 0] - pb[None, :, 0], pa[:, None, 1] - pb[None, :, 1])
        hit = np.argwhere(d <= ra[:, None] + rb[None, :] + 1.5)
        usedA, usedB = set(), set()
        left = [len(A), len(B)]
        for i, j in hit:
            if i in usedA or j in usedB:
                continue
            usedA.add(i); usedB.add(j)
            x, y = (pa[i] + pb[j]) / 2
            sh = A[i].get("shield", -1) > w.t or B[j].get("shield", -1) > w.t
            if sh:   # a shielded clone knocks the enemy away instead of popping (both bounce apart)
                for bb, sgn in ((A[i], 1), (B[j], -1)):
                    nv = (pa[i] - pb[j]) * sgn
                    nl = max(float(np.hypot(*nv)), 1e-6)
                    bb["body"].velocity = (nv[0] / nl * st["speed"], nv[1] / nl * st["speed"])
                continue
            if (st["p"] > 0 and min(left) == 1) or left == [1, 1]:   # last ball of a team: shield bounce instead of a pop
                for bb, sgn in ((A[i], 1), (B[j], -1)):
                    nv = (pa[i] - pb[j]) * sgn
                    nl = max(float(np.hypot(*nv)), 1e-6)
                    bb["body"].velocity = (nv[0] / nl * st["speed"], nv[1] / nl * st["speed"])
                    bb["body"].position = (bb["body"].position.x + nv[0] / nl * 6, bb["body"].position.y + nv[1] / nl * 6)
                if w.t - (st["saves"][-1] if st["saves"] else -9) > 0.4:
                    st["saves"].append(w.t)
                    tm = 0 if left[0] == 1 else 1
                    w.events.append((w.t, "save", (A[i] if tm == 0 else B[j])["idx"], 0))
                continue
            left[0] -= 1; left[1] -= 1
            w.remove_ball(A[i]); w.remove_ball(B[j])
            st["pops"].append(w.t)
            w.events.append((w.t, "pop", A[i]["idx"], (float(x), float(y), B[j]["idx"])))

    mon = E.WorldMonitor(vmax=4000, stuck_secs=5.0)
    dt = 1 / E.FPS
    while st["winner"] is None and w.t < max_t:
        for _ in range(4):
            w.step(dt / 4, substeps=1)
            wall_and_clone()
            annihilate()
        c = counts()
        st["count"] = c
        st["hist"].append((w.t, c[0], c[1]))
        # leader / underdog (comeback device)
        lead = 0 if c[0] > c[1] else 1 if c[1] > c[0] else st["leader"]
        if lead is not None and st["leader"] is not None and lead != st["leader"] and w.t > 1.0:
            st["lead_changes"].append(w.t)
            w.events.append((w.t, "lead", lead, 0))
        st["leader"] = lead
        under = None
        if st["phase"] == "grow":
            for tm in (0, 1):
                o = 1 - tm
                if c[tm] < UNDERDOG * c[o] and c[o] - c[tm] >= 3:
                    under = tm
        if under != st["under"]:
            st["under"] = under
            if under is not None:
                w.events.append((w.t, "boost", under, 0))
        if st["phase"] == "grow" and w.t >= GROW_UNTIL * T:
            st["phase"] = "close"
            st["close_t"] = w.t
            st["R_goal"] = R_MIN
            st["speed"] *= 1.35
            w.events.append((w.t, "final", -1, 0))
        if st["phase"] == "close":
            u = (w.t - st["close_t"]) / (CLOSE_LEN * T)
            st["p"] = max(0.0, 1.0 - u)
            if st["p"] == 0 and c[0] == c[1]:   # level when cloning ran out: next bounce clones (sudden death)
                st["p"] = 1.0
                if not st.get("sudden"):
                    st["sudden"] = w.t
                    w.events.append((w.t, "sudden", -1, 0))
        if c[0] == 0 or c[1] == 0:
            if c[0] == c[1]:   # both gone in the same step: no winner (prepare rejects the seed)
                st["winner"], st["winner_t"] = -1, w.t
            else:
                st["winner"] = 0 if c[0] else 1
                st["winner_t"] = w.t
                w.events.append((w.t, "win", st["winner"], max(c)))
            break
        if w.R > st["R_goal"] + 0.5:
            w.R = max(st["R_goal"], w.R - (R0 - R_MIN) / (CLOSE_LEN * T) * dt)
        for b in w.balls:   # constant lively speed
            if b["done"]:
                continue
            v = b["body"].velocity
            s = v.length
            if s > 1e-6:
                b["body"].velocity = v * (st["speed"] / s)
            if b["r"] > BR and w.t > 1.2:   # the two originals shrink to clone size once the clones arrive
                b["r"] = max(BR, b["r"] - 10 * dt)
                b["shape"].unsafe_set_radius(b["r"])
        mon.check(w)
        if render_cb:
            render_cb(w, st)
    rep = mon.report(finished=st["winner"] not in (None, -1))
    if outside:
        rep["ok"] = False
        rep["problems"] = rep["problems"] + outside
    return {"world": w, "st": st, "parts": parts, "report": rep}


def pace(r):
    st = r["st"]
    end = st["winner_t"] or 99
    pops, clones = st["pops"], [t for t, _ in st["clones"]]
    events = sorted(pops + clones)
    rep = E.pacing(events, end, events)
    # climax: pops per second in the closing phase vs before (the final squeeze must be the loudest part)
    tot = {round(t, 3): a + b for t, a, b in st["hist"]}
    ht = [t for t, _, _ in st["hist"]]
    alive = [tot[round(ht[min(len(ht) - 1, int(np.searchsorted(ht, t)))], 3)] for t in pops]
    rep.update(E.climax(pops, end, weights=[1.0 / max(a, 1) for a in alive]))
    rep["lead_changes"] = len(st["lead_changes"])
    rep["peak"] = max((a + b for _, a, b in st["hist"]), default=0)
    # seconds where both counters sit at the cap (the number stops telling a story)
    rep["plateau_s"] = round(sum(1 for _, a, b in st["hist"] if min(a, b) >= CAP - 1) / E.FPS, 2)
    rep["pacing_ok"] = (rep["pacing_ok"] and rep["climax_ok"] and st["winner"] not in (None, -1)
                        and rep["lead_changes"] >= 2 and rep["peak"] >= 30)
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
        if not r["report"]["ok"] or r["st"]["winner"] in (None, -1):
            continue
        pc = pace(r)
        end = r["st"]["winner_t"]
        score = (0 if pc["pacing_ok"] else 10) - min(pc["lead_changes"], 6) + abs(end - T) * 0.4 + pc["plateau_s"]
        if best is None or score < best[0]:
            best = (score, sp, pc, end)
        if pc["pacing_ok"] and pc["lead_changes"] >= 4 and abs(end - T) < 4 and pc["plateau_s"] < 1.0:
            break
    if best is None:
        raise RuntimeError("no valid clone clash found")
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
def render(spec, out_path):
    vw = E.VideoWriter(out_path)
    ctx = vw.ctx
    fx = E.FX(spec.get("seed", 0))
    S = {"ev": 0, "win_tv": None, "snaps": [0.3, 2.0, 5.0], "bump": [0.0, 0.0], "shown": [1, 1]}
    names = {}

    def draw(w, st):
        tv = vw.frames / E.FPS
        parts = names["parts"]
        while S["ev"] < len(w.events):
            t, kind, idx, lab = w.events[S["ev"]]
            S["ev"] += 1
            if kind == "pop":
                x, y, _ = lab
                fx.burst(x, y, E.KO_SPARKS, n=10, speed=(180, 520), life=(0.15, 0.35), size=(3, 7), gravity=0)
                fx.ring(x, y, (1, 1, 1), r0=6, r1=60, life=0.2, width=5)
                fx.shake(2.5, 0.06)
            elif kind == "clone":
                b = w.balls[idx]
                p = b["body"].position
                fx.ring(p.x, p.y, b["part"]["rgb"], r0=BR * 0.5, r1=BR * 2.4, life=0.22, width=4)
                S["bump"][b["team"]] = 1.0
            elif kind == "lead":
                S["bump"][idx] = 1.6
                fx.shake(5, 0.12)
                x = E.W / 2 + (-250 if idx == 0 else 250)
                E.moment("lead", x, 300)
                S["snaps"].append(tv + 0.05)
            elif kind == "boost":   # the team that is behind clones twice: GROW mark + flash by its counter
                x = E.W / 2 + (-250 if idx == 0 else 250)
                fx.icon("GROW", x, 520, size=110, rgb=parts[idx]["rgb"], life=1.0)
                fx.ring(x, 300, parts[idx]["rgb"], r0=40, r1=200, life=0.4, width=10)
                E.moment("save", x, 400)
            elif kind == "final":
                fx.icon("CLOSING", CX, CY, size=260, rgb=(1, 0.5, 0.35), life=1.2)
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
        closing = st["phase"] == "close" and st["winner"] is None
        pulse = 0.5 + 0.5 * math.sin(tv * 14)
        ctx.new_path()
        if closing:
            ctx.set_source_rgb(1, 0.45 + 0.3 * pulse, 0.35)
        else:
            ctx.set_source_rgb(0.92, 0.94, 1.0)
        ctx.set_line_width(14 + (6 * pulse if closing else 0))
        ctx.arc(CX, CY, w.R + 7, 0, 2 * math.pi); ctx.stroke()
        live = [b for b in w.balls if not b["done"]]
        for b in live:   # short motion streaks = speed
            p, v = b["body"].position, b["body"].velocity
            sp = max(v.length, 1)
            ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.28)
            ctx.set_line_width(b["r"] * 1.1); ctx.set_line_cap(1)
            ctx.move_to(p.x, p.y); ctx.line_to(p.x - v.x / sp * b["r"] * 2.2, p.y - v.y / sp * b["r"] * 2.2); ctx.stroke()
        for b in live:
            p = b["body"].position
            if st["under"] == b["team"] and st["winner"] is None:   # underdog glow
                ctx.new_path(); ctx.set_source_rgba(*b["part"]["rgb"], 0.25 + 0.25 * pulse)
                ctx.arc(p.x, p.y, b["r"] + 7, 0, 2 * math.pi); ctx.fill()
            if b["part"]["flag"]:   # flags of two teams can share colours: a thick team rim keeps the armies apart
                ctx.new_path(); ctx.set_source_rgb(*TEAM_RIM[b["team"]]); ctx.arc(p.x, p.y, b["r"] + 4, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, b["part"], p.x, p.y, b["r"], 1.0, b["body"].angle)
        fx.draw(ctx)
        ctx.restore()
        # HUD: the two counters (the growing number is the story)
        c = st["count"]
        for tm in (0, 1):
            x = E.W / 2 + (-250 if tm == 0 else 250)
            part = parts[tm]
            if part["flag"]:
                ctx.new_path(); ctx.set_source_rgb(*TEAM_RIM[tm]); ctx.arc(x, 420, 40, 0, 2 * math.pi); ctx.fill()
            E.disc(ctx, part, x, 420, 34)
            sz = 120 * (1 + 0.18 * S["bump"][tm])
            lead = st["leader"] == tm and c[0] != c[1]
            E.text(ctx, str(c[tm]), x, 340, sz, part["rgb"] if not part["flag"] else (1, 1, 1))
            if lead and st["winner"] is None:
                ctx.new_path(); ctx.set_source_rgb(1, 0.84, 0.2)   # small gold crown-arrow over the leader
                ctx.move_to(x - 22, 222); ctx.line_to(x + 22, 222); ctx.line_to(x, 190); ctx.close_path(); ctx.fill()
            if st["under"] == tm and st["winner"] is None:
                E.draw_icon(ctx, "GROW", x + (110 if tm == 0 else -110), 420, 56, tv, rgb=part["rgb"])
        E.text(ctx, "VS", E.W / 2, 320, 54, (0.7, 0.75, 0.9))
        # tug bar: share of balls
        tot = max(1, c[0] + c[1])
        x0, y0, wb = 140, 500 - 26, E.W - 280
        col = [TEAM_RIM[k] if parts[k]["flag"] else parts[k]["rgb"] for k in (0, 1)]
        ctx.new_path(); ctx.set_source_rgb(*col[0]); ctx.rectangle(x0, y0, wb * c[0] / tot, 16); ctx.fill()
        ctx.new_path(); ctx.set_source_rgb(*col[1]); ctx.rectangle(x0 + wb * c[0] / tot, y0, wb * c[1] / tot, 16); ctx.fill()
        if st["winner"] is not None and st["winner"] >= 0:
            nm = parts[st["winner"]]["name"]
            E.text(ctx, f"{nm} WINS!", E.W / 2, 1640, 92 if len(nm) <= 8 else 70, (1, 0.84, 0.2))
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[1]:
                E.text(ctx, "Did you call it?", E.W / 2, 1720, 46, (0.85, 0.88, 1.0), bold=False)
            if tv > S["win_tv"] + E.outro(spec, 2.2, 0.7, 0.9)[2]:
                E.cta(ctx, spec.get("cta_text", "SUBSCRIBE for a new battle every day"))
        elif tv < 2.2:
            hook = spec.get("hook_text") or "1 BOUNCE = 1 CLONE"
            E.text(ctx, hook, E.W / 2, 1620, 76 if len(hook) <= 20 else 60)
            E.text(ctx, spec.get("hook_sub", "Touch the other side = both pop"), E.W / 2, 1690, 42, (0.8, 0.85, 1.0), bold=False)
        for s_ in sorted(S["snaps"]):
            if s_ not in vw.snapshots and tv >= s_:
                vw.write(snapshot_key=s_)
                break
        else:
            vw.write()

    # names first (draw needs the parts before simulate() returns)
    names["parts"] = E.participants({**spec, "n": 2}, np.random.default_rng(spec["seed"]))[:2]
    res = simulate(spec, render_cb=draw)
    st, w = res["st"], res["world"]
    S["win_tv"] = vw.frames / E.FPS
    win_tv = S["win_tv"]
    S["snaps"] += [win_tv + 0.5, win_tv + 1.8]
    for _ in range(int(E.outro(spec, 2.2, 0.7, 0.9)[0] * E.FPS)):
        draw(w, st)
    dur = vw.frames / E.FPS
    au = E.Audio(dur)
    last = {"hit": -1, "clone": -1, "pop": -1}
    for (t, kind, idx, s) in w.events:
        if kind == "hit" and t - last["hit"] > 0.07:
            last["hit"] = t
            au.add(t, E.tone(E.midi(55 + (idx * 5) % 12), 0.08, 0.05, 30))
        elif kind == "clone" and t - last["clone"] > 0.04:   # pitch climbs with the team's count
            last["clone"] = t
            n_ = int(s)
            au.add(t, E.tone(E.midi(64 + min(n_, 36) // 2 + (0 if w.balls[idx]["team"] == 0 else 7) % 12), 0.07, 0.12, 35, True))
        elif kind == "pop" and t - last["pop"] > 0.035:
            last["pop"] = t
            nz = np.random.default_rng(int(t * 1000)).normal(0, 1, int(E.SR * 0.12)).astype(np.float32)
            au.add(t, nz * np.exp(-30 * np.arange(len(nz)) / E.SR) * 0.35)
        elif kind == "lead":
            au.add(t, E.tone(E.midi(76), 0.12, 0.22, 18, True)); au.add(t + 0.08, E.tone(E.midi(83), 0.16, 0.22, 14, True))
        elif kind == "boost":
            for j, nn in enumerate((67, 71, 74)):
                au.add(t + 0.05 * j, E.tone(E.midi(nn), 0.1, 0.18, 20, True))
        elif kind == "final":
            au.add(t, E.tone(45, 0.9, 0.55, 4))
    # driving beat that speeds up toward the end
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
    win = st["winner"] if st["winner"] is not None and st["winner"] >= 0 else None
    ranking = [parts[win]["name"], parts[1 - win]["name"]] if win is not None else []
    return {"duration": round(dur, 2), "winner": parts[win]["name"] if win is not None else None,
            "participants": [p["name"] for p in parts], "ranking": ranking,
            "lead_changes": len(st["lead_changes"]), "peak": max((a + b for _, a, b in st["hist"]), default=0),
            "world_check": res["report"], "contact_sheet": sheet}


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
