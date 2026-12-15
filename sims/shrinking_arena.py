"""Shrinking Arena: participants (colored balls or country flags) bounce inside a ring with
rotating exit(s). The ring shrinks over time (exits widen smoothly), last one inside wins.
A roster stays on screen so viewers can follow their pick.

Spec keys (all optional except seed):
  seed, participants ("colors" | "countries"), n (number of participants, colors<=8, countries<=24),
  countries (explicit list of country keys), exits (number of exits, default 1),
  gravity, speed_start, speed_end, spin_deg_per_s, shrink_seconds, target_seconds,
  hook_text, end_text, gap_deg (null -> auto-tuned)

Usage: python shrinking_arena.py spec.json out.mp4
"""
import json
import math
import os
import subprocess
import sys
import wave

import cairo
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from flags import FLAGS, conflicts, draw_flag, pick_distinct  # noqa: E402
import engine as E  # noqa: E402  (shared visual effects)

W, H, FPS = 1080, 1920, 60
SR = 44100
SUB = 8
PULSE_QUIET, PULSE_S, PULSE_W = 1.8, 0.9, 0.9   # gap pulse: after 1.8 s without an escape, +90% gap for 0.9 s

COLORS = [
    ("RED", "#ff3b3b"), ("ORANGE", "#ff9417"), ("YELLOW", "#ffe11a"), ("GREEN", "#2fd85a"),
    ("CYAN", "#2ee6f0"), ("BLUE", "#3d6bff"), ("PURPLE", "#a64dff"), ("PINK", "#ff5cb8"),
]


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def build_participants(spec, rng):
    kind = spec.get("participants", "colors")
    if kind == "countries":
        keys = spec.get("countries")
        if not keys:
            n = spec.get("n", 8)
            keys = pick_distinct(rng, n)
        if conflicts(keys):
            raise ValueError(f"look-alike or sensitive flag pair in one video: {conflicts(keys)}")
        return [{"name": FLAGS[k]["name"], "flag": k, "rgb": hex2rgb(FLAGS[k]["accent"])} for k in keys]
    n = min(spec.get("n", 8), len(COLORS))
    return [{"name": c[0], "flag": None, "rgb": hex2rgb(c[1])} for c in COLORS[:n]]


def ball_radius(n):
    return 36.0 if n <= 8 else 28.0 if n <= 12 else 23.0 if n <= 16 else 20.0


class Sim:
    def __init__(self, spec):
        rng = np.random.default_rng(spec["seed"])
        self.parts = build_participants(spec, rng)
        self.n0 = len(self.parts)
        self.R0 = spec.get("ring_radius", 470.0)
        self.Rmin = spec.get("ring_min", 170.0 if self.n0 <= 8 else 200.0)
        self.shrink_T = spec.get("shrink_seconds", 24.0)
        self.cx, self.cy = W / 2, spec.get("ring_center_y", 1080.0)
        self.r = spec.get("ball_radius", ball_radius(self.n0))
        self.g = spec.get("gravity", 650.0)
        self.gap0 = math.radians(spec["gap_deg"])
        self.exits = int(spec.get("exits", 1))
        self.spin = math.radians(spec.get("spin_deg_per_s", 55.0))
        self.v0 = spec.get("speed_start", 920.0)  # 2026-12-07 owner: faster pace (was 780)
        self.v1 = spec.get("speed_end", 1120.0)  # was 900
        # burst start: packed near the center, flying outward from frame 1
        # opening style rotates (owner 2026-12-12: the same centre burst every time gets stale)
        order = rng.permutation(self.n0)
        lay = E.start_layout(E.start_style(spec), self.n0, self.cx, self.cy, self.r, rng, self.R0)
        self.p = np.zeros((self.n0, 2))
        ang = np.zeros(self.n0)
        for k, i in enumerate(order):
            self.p[i] = lay[k][:2]
            ang[i] = lay[k][2]
        self.v = np.stack([np.cos(ang), np.sin(ang)], 1) * self.v0
        self.alive = np.ones(self.n0, bool)
        self.escaping = np.zeros(self.n0, bool)
        self.out_time = np.full(self.n0, -1.0)
        self.t = 0.0
        self.gap_angle = rng.uniform(0, 2 * math.pi)
        self.events = []
        self.order = []
        self.last_out = 0.0
        self.pulse_t = -9.0

    @property
    def R(self):
        f = min(1.0, self.t / self.shrink_T)
        f = f * f * (3 - 2 * f)
        return self.R0 - (self.R0 - self.Rmin) * f

    def target_speed(self):
        v = self.v0 + (self.v1 - self.v0) * min(1.0, self.t / self.shrink_T)
        if self.n0 > 3 and self.alive.sum() <= 3:  # CLIMAX: final three speed up
            v *= 1.3
        return v

    def gap_width(self):
        g = self.gap0 * (1 + 1.2 * (self.R0 - self.R) / (self.R0 - self.Rmin))
        # GAP PULSE (owner 2026-12-12: 4 s of nothing is too long): after PULSE_QUIET s without an escape the exit
        # flashes open wider for PULSE_S s -- same rule for everyone, shown by the gold rim + whoosh
        if self.t - self.pulse_t < PULSE_S:
            g *= 1 + PULSE_W * math.sin(math.pi * (self.t - self.pulse_t) / PULSE_S)
        return min(g, math.pi * 0.9 / max(self.exits, 1))

    def gap_centers(self):
        return [self.gap_angle + 2 * math.pi * k / self.exits for k in range(self.exits)]

    def in_gap(self, ang):
        gw = self.gap_width()
        for c in self.gap_centers():
            d = (ang - c + math.pi) % (2 * math.pi) - math.pi
            if abs(d) < gw / 2:
                return True
        return False

    def _hit_ends(self, i, ends, cap, vt):
        for e in ends:
            d = self.p[i] - e
            dd = math.hypot(*d)
            if 0 < dd < self.r + cap:
                n = d / dd
                vn = self.v[i] @ n
                if vn < 0:
                    self.v[i] -= 2 * vn * n
                    self.v[i] *= vt / max(np.linalg.norm(self.v[i]), 1e-6)
                    self.events.append((self.t, "wall", i))
                self.p[i] = np.array(e) + n * (self.r + cap)

    def step(self, dt):
        self.t += dt
        if (self.alive.sum() > 1 and self.t > 1.5
                and self.t - max(self.last_out, self.pulse_t + PULSE_S) >= PULSE_QUIET):
            self.pulse_t = self.t
            self.events.append((self.t, "pulse", int(np.where(self.alive)[0][0])))
        self.gap_angle = (self.gap_angle + self.spin * dt) % (2 * math.pi)
        self.v[:, 1] += self.g * dt
        self.p += self.v * dt
        R = self.R
        vt = self.target_speed()
        gw = self.gap_width()
        cap = 6.0
        ends = []
        for c in self.gap_centers():
            for sgn in (1, -1):
                ends.append((self.cx + R * math.cos(c + sgn * gw / 2), self.cy + R * math.sin(c + sgn * gw / 2)))
        for i in np.where(self.alive)[0]:
            d = self.p[i] - (self.cx, self.cy)
            dist = math.hypot(*d)
            if self.escaping[i] and dist < R - self.r - cap:
                self.escaping[i] = False  # bounced off an exit edge and is fully back inside: normal ball again
            if self.escaping[i] or dist > R:
                self.escaping[i] = True  # crossed the rim line through an exit: never pulled back
                if dist > R + self.r + cap:
                    self.alive[i] = False
                    self.out_time[i] = self.t
                    self.order.append(i)
                    self.last_out = self.t
                    self.events.append((self.t, "out", i))
                self._hit_ends(i, ends, cap, vt)
                continue
            if dist + self.r < R - cap:
                continue
            ang = math.atan2(d[1], d[0])
            if self.in_gap(ang):
                self._hit_ends(i, ends, cap, vt)
                continue
            n = d / dist
            vn = self.v[i] @ n
            if vn > 0:
                self.v[i] -= 2 * vn * n
                self.v[i] *= vt / max(np.linalg.norm(self.v[i]), 1e-6)
                self.events.append((self.t, "wall", i))
            self.p[i] = (self.cx, self.cy) + n * (R - cap - self.r)
        idx = np.where(self.alive)[0]
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                i, j = idx[a], idx[b]
                d = self.p[i] - self.p[j]
                dd = math.hypot(*d)
                if 0 < dd < 2 * self.r:
                    n = d / dd
                    rel = (self.v[i] - self.v[j]) @ n
                    if rel < 0:
                        self.v[i] -= rel * n
                        self.v[j] += rel * n
                        self.events.append((self.t, "hit", i))
                    ov = 2 * self.r - dd
                    self.p[i] += n * ov / 2
                    self.p[j] -= n * ov / 2


# ------------------------------------------------------------------ tuning / checks
def run_to_end(spec, max_t=90):
    s = Sim(spec)
    while s.alive.sum() > 1 and s.t < max_t:
        s.step(1 / FPS / SUB)
    return s


def first_out(spec):
    s = Sim(spec)
    while s.alive.sum() == s.n0 and s.t < 30:
        s.step(1 / FPS / SUB)
    return s.t


def tune_gap(spec, target, lo=6.0, hi=90.0, iters=7):
    best = None
    for _ in range(iters):
        mid = (lo + hi) / 2
        t = run_to_end({**spec, "gap_deg": mid}).t
        if best is None or abs(t - target) < abs(best[1] - target):
            best = (mid, t)
        if t > target:
            lo = mid
        else:
            hi = mid
    return best


def pick_seed(spec, target, min_first=2.0, max_first=3.5, tries=20):
    base = spec["seed"]
    best = None
    for k in range(tries):
        sp = {**spec, "seed": base + k, "gap_deg": None}
        g, _ = tune_gap(sp, target)
        sp["gap_deg"] = round(g, 2)
        t = run_to_end(sp).t
        fo = first_out(sp)
        quiet = ring_pace(sp)["max_quiet"]
        score = abs(t - target) + 4 * max(0, fo - max_first) + 4 * max(0, min_first - fo) \
            + 4 * max(0.0, quiet - E.TARGET_QUIET)
        if best is None or score < best[0]:
            best = (score, sp, t, fo)
        if min_first <= fo <= max_first and abs(t - target) < 2.5 and quiet <= E.TARGET_QUIET:
            break
    return best


def ring_pace(spec):
    s = run_to_end(spec)
    return pace_of(s)


def pace_of(s):
    outs = sorted(float(x) for x in s.out_time if x >= 0)
    rep = E.pacing(outs, s.t)
    ev = [(t, k) for (t, k, i) in s.events if k in ("hit", "out")]
    ts = [t for t, _ in ev]
    alive_at = [s.n0 - sum(1 for o in outs if o < t) for t in ts]
    rep.update(E.climax(ts, s.t, weights=[(3.0 if k == "out" else 1.0) / max(a, 1) for (t, k), a in zip(ev, alive_at)]))
    rep["pacing_ok"] = rep["pacing_ok"] and rep["climax_ok"]
    return rep


def sanity(spec):
    """Physics quality gate: no teleports, no pulled-back escapes, finishes in time."""
    s = Sim(spec)
    dt = 1 / FPS / SUB
    worst, back = 0.0, 0
    while s.alive.sum() > 1 and s.t < 90:
        p0, v0, esc0 = s.p.copy(), s.v.copy(), s.escaping.copy()
        s.step(dt)
        mv = np.linalg.norm(s.p - p0, axis=1)
        extra = mv - (np.linalg.norm(v0, axis=1) * dt + 200 * dt)
        worst = max(worst, float(extra[s.alive].max(initial=0)))
        d0 = np.linalg.norm(p0 - (s.cx, s.cy), axis=1)
        d = np.linalg.norm(s.p - (s.cx, s.cy), axis=1)
        for i in np.where(s.alive)[0]:
            crossed = (d0[i] - s.R) * (d[i] - s.R) < 0  # crossed the rim line this step
            if crossed:
                ang = math.atan2(s.p[i][1] - s.cy, s.p[i][0] - s.cx)
                if not s.in_gap(ang):
                    back += 1  # passed through the solid ring: ghost/teleport bug
    pc = pace_of(s)
    ok = worst <= 4 and back == 0 and s.alive.sum() == 1 and pc["pacing_ok"]
    return {"ok": bool(ok), "max_extra_jump_px": round(worst, 2), "pulled_back": back, "end_t": round(s.t, 2), **pc}


# ------------------------------------------------------------------ drawing
def text(ctx, s, x, y, size, rgb=(1, 1, 1), bold=True, alpha=1.0):
    return E.text(ctx, s, x, y, size, rgb, bold=bold, alpha=alpha)   # shared: layout audit sees it (2026-12-14)


def _text_old(ctx, s, x, y, size, rgb=(1, 1, 1), bold=True, alpha=1.0):
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    e = ctx.text_extents(s)
    ctx.new_path()
    ctx.move_to(x - e.width / 2 - e.x_bearing, y)
    ctx.set_source_rgba(*rgb, alpha)
    ctx.show_text(s)
    ctx.new_path()


def cta(ctx, s, y=190):
    """Subscribe call-to-action: the shared animated button (engine.cta)."""
    import engine
    engine.cta(ctx, s, y=y, size=50)


def disc(ctx, part, x, y, r, alpha=1.0):
    if alpha >= 0.9:
        E.audit_disc(ctx, x, y, r)
    ctx.new_path()
    if part["flag"]:
        ctx.save()
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.clip()
        draw_flag(ctx, part["flag"], x - r, y - r, 2 * r, 2 * r)
        if alpha < 1:
            ctx.set_source_rgba(0.04, 0.05, 0.1, 1 - alpha)
            ctx.paint()
        ctx.restore()
        ctx.new_path()
        ctx.set_source_rgba(1, 1, 1, 0.85 * alpha)
        ctx.set_line_width(max(2, r * 0.08))
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.stroke()
    else:
        ctx.set_source_rgba(*part["rgb"], alpha)
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.fill()
    ctx.new_path()


def roster_layout(n):
    per_row = 8 if n <= 8 else 12
    rows = math.ceil(n / per_row)
    rr = 30 if n <= 8 else 22
    gapx = 112 if n <= 8 else 82
    pos = []
    for i in range(n):
        row, col = divmod(i, per_row)
        cnt = min(per_row, n - row * per_row)
        x0 = W / 2 - gapx * (cnt - 1) / 2
        pos.append((x0 + gapx * col, 455 + row * 64))
    return pos, rr, rows


def render(spec, out_path):
    s = Sim(spec)
    label_secs = spec.get("label_seconds", 2.0)
    end_hold, end_text_at, cta_at = E.outro(spec, spec.get("end_hold", 2.6), 0.8, 1.0)
    hook = spec.get("hook_text", "PICK YOUR COUNTRY" if s.parts[0]["flag"] else "PICK YOUR COLOR")
    end_text = spec.get("end_text", "Did you guess right?")
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    tmp = out_path + ".v.mp4"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
                           "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", tmp],
                          stdin=subprocess.PIPE)
    bg = hex2rgb(spec.get("bg", "#0a0e1a"))
    audit = E.video_begin()   # highlight moments, layout audit, end screen (engine, 2026-12-14)
    pos, rr, rows = roster_layout(s.n0)
    hist, frame = [], 0
    winner_t = final2_t = None
    # slow motion for the decisive elimination: same physics steps, fewer per video frame (exactly deterministic)
    t_end = run_to_end(spec).t
    slow_a, slow_b = t_end - spec.get("slowmo_seconds", 0.35), t_end + 1e-6
    fx = E.FX(spec.get("seed", 0))
    tmap, ev_k, last_spark = [], 0, -1.0
    while True:
        tv = frame / FPS
        slow = slow_a <= s.t <= slow_b and s.alive.sum() == 2
        if s.alive.sum() > 1:
            for _ in range(3 if slow else SUB):
                s.step(1 / FPS / SUB)
                if s.alive.sum() <= 1:
                    break
            if s.alive.sum() == 2 and final2_t is None:
                final2_t = tv
        tmap.append((s.t, tv))
        while ev_k < len(s.events):  # spawn effects for physics events that happened during this frame
            et, kind, i = s.events[ev_k]
            ev_k += 1
            x, y = float(s.p[i][0]), float(s.p[i][1])
            if kind == "out":
                fx.burst(x, y, E.KO_SPARKS, n=34)   # flag respect rule: neutral sparks, the disc falls out whole
                fx.ring(x, y, s.parts[i]["rgb"], r1=190)
                fx.shake(9 if s.alive.sum() > 1 else 16)
                if s.alive.sum() > 1:
                    E.moment("ko", x, y)
                fx.popup(f"{s.parts[i]['name']} OUT", min(max(x, 200), W - 200), min(max(y - 40, 520), H - 300),
                         (1, 1, 1) if s.parts[i]["flag"] else s.parts[i]["rgb"], life=0.9, size=40)
            elif kind == "pulse":
                for c in s.gap_centers():
                    gx, gy = s.cx + s.R * math.cos(c), s.cy + s.R * math.sin(c)
                    fx.ring(gx, gy, (1.0, 0.82, 0.2), r0=20, r1=220, life=0.45, width=12)
                    fx.burst(gx, gy, [(1.0, 0.82, 0.2), (1, 1, 1)], n=16, speed=(250, 650), life=(0.2, 0.4),
                             size=(3, 7), gravity=0)
                fx.shake(6, 0.15)
            elif kind == "hit" and tv - last_spark > 0.05:
                last_spark = tv
                fx.burst(x, y, [(1, 1, 1), (1, 0.9, 0.5)], n=5, speed=(150, 420), life=(0.12, 0.25), size=(2, 4),
                         gravity=0)
        if s.alive.sum() <= 1 and winner_t is None:
            winner_t = tv
            w0 = int(np.where(s.alive)[0][0])
            wx, wy = float(s.p[w0][0]), float(s.p[w0][1])
            fx.confetti(wx, wy, E.flag_colors(s.parts[w0]) + [(1, 0.84, 0.2)], n=90)
            fx.ring(wx, wy, (1, 0.84, 0.2), r1=420, life=0.6, width=12)
            fx.shake(14, 0.35)
        fx.update(1 / FPS)
        dx, dy = fx.offset()
        if winner_t is not None and tv > winner_t + end_hold:
            break
        ctx.set_source_rgb(*bg)
        ctx.paint()
        ctx.save()
        ctx.translate(dx, dy)
        # ring with exits
        gw = s.gap_width()
        E.ARENA_R = (s.cx, s.cy, s.R)
        ctx.set_line_width(12)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_source_rgb(0.92, 0.94, 1.0)
        cs = sorted(c % (2 * math.pi) for c in s.gap_centers())
        for k, c in enumerate(cs):
            nxt = cs[(k + 1) % len(cs)] + (2 * math.pi if k + 1 == len(cs) else 0)
            ctx.new_path()
            ctx.arc(s.cx, s.cy, s.R + 6, c + gw / 2, nxt - gw / 2)
            ctx.stroke()
        if s.t - s.pulse_t < PULSE_S:   # gap pulse: gold, glowing exit edges
            ctx.set_source_rgba(1.0, 0.82, 0.2, 0.95)
            ctx.set_line_width(20)
            for c in cs:
                for sgn in (1, -1):
                    a0 = c + sgn * gw / 2
                    ctx.new_path()
                    ctx.arc(s.cx, s.cy, s.R + 6, min(a0, a0 + sgn * 0.25), max(a0, a0 + sgn * 0.25))
                    ctx.stroke()
        # trails
        hist.append(s.p.copy())
        if len(hist) > 6:
            hist.pop(0)
        if winner_t is None:
            for k, hp in enumerate(hist[:-1]):
                for i in np.where(s.alive)[0]:
                    ctx.new_path()
                    ctx.set_source_rgba(*s.parts[i]["rgb"], 0.06 + 0.05 * k)
                    ctx.arc(hp[i][0], hp[i][1], s.r * (0.5 + 0.08 * k), 0, 2 * math.pi)
                    ctx.fill()
        # participants
        for i in range(s.n0):
            x, y = s.p[i]
            if not s.alive[i]:
                if y < H + 60:
                    disc(ctx, s.parts[i], x, y, s.r, 0.35)
                continue
            r = s.r
            if winner_t is not None:
                k = min(1, (tv - winner_t) * 2.5)
                r = s.r * (1 + 1.3 * k) * (1 + 0.08 * math.sin((tv - winner_t) * 9))
            disc(ctx, s.parts[i], x, y, r)
            if tv < label_secs and winner_t is None:
                la = 1.0 if tv < label_secs - 0.5 else (label_secs - tv) / 0.5
                text(ctx, s.parts[i]["name"], x, y - s.r - 14, 40 if s.n0 <= 8 else 26,
                     (1, 1, 1) if s.parts[i]["flag"] else s.parts[i]["rgb"], alpha=la)
        fx.draw(ctx)
        ctx.restore()
        if slow:
            E.vignette(ctx, 0.6)
        # roster
        for i, (x, y) in enumerate(pos):
            alive = s.alive[i]
            disc(ctx, s.parts[i], x, y, rr, 1.0 if alive else 0.22)
            if not alive:
                ctx.new_path()
                ctx.set_source_rgba(1, 0.4, 0.3, 0.9)   # flag respect rule: ring outside the flag, never an X over it
                ctx.set_line_width(4)
                ctx.arc(x, y, rr + 5, 0, 2 * math.pi)
                ctx.stroke()
                age = tv - s.out_time[i]
                if 0 <= age < 0.5:
                    ctx.new_path()
                    ctx.set_source_rgba(*s.parts[i]["rgb"], 1 - age / 0.5)
                    ctx.set_line_width(5)
                    ctx.arc(x, y, rr + 60 * age, 0, 2 * math.pi)
                    ctx.stroke()
        left = int(s.alive.sum())
        if winner_t is not None:
            w = int(np.where(s.alive)[0][0])
            name = s.parts[w]["name"]
            size = 104 if len(name) <= 10 else 80
            text(ctx, f"{name} WINS!", W / 2, 330, size, (1, 1, 1) if s.parts[w]["flag"] else s.parts[w]["rgb"])
            if tv > winner_t + end_text_at:
                text(ctx, end_text, W / 2, 455 + rows * 64 + 30, 50, (0.85, 0.88, 1.0), bold=False)
            if tv > winner_t + cta_at:
                cta(ctx, spec.get("cta_text", "SUBSCRIBE for a new battle every day"), y=1420)
        elif tv < label_secs and left == s.n0:
            text(ctx, hook, W / 2, 330, 84)
        elif final2_t is not None:
            text(ctx, "FINAL 2!", W / 2, 330, 100 * (1 + 0.06 * math.sin((tv - final2_t) * 10)))
        else:
            text(ctx, f"{left} LEFT", W / 2, 330, 96)
        E.frame_end(ctx, surf, audit)
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
        E.FRAME += 1   # drives engine overlay animations (CTA pop/pulse)
        frame += 1
    ff.stdin.close()
    ff.wait()
    E.LAST_FRAMING_ERRORS = 0
    E.video_end(out_path, audit)
    dur = frame / FPS
    wav = out_path + ".wav"
    st = np.array([a for a, _ in tmap]); vt = np.array([b for _, b in tmap])
    make_audio(s, dur, winner_t, final2_t, wav, lambda t: float(np.interp(t, st, vt)))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", wav,
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "160k", "-ar", "44100", "-shortest", out_path], check=True)
    for f in (tmp, wav):
        os.remove(f)
    w = int(np.where(s.alive)[0][0])
    return {"duration": round(dur, 2), "winner": s.parts[w]["name"],
            "elimination_order": [s.parts[i]["name"] for i in s.order],
            "participants": [p["name"] for p in s.parts]}


# ------------------------------------------------------------------ audio
def tone(freq, dur, vol, decay=20.0, square=False):
    t = np.arange(int(SR * dur)) / SR
    w = np.sin(2 * np.pi * freq * t)
    if square:
        w = np.tanh(3 * w)
    return (w * np.exp(-decay * t) * vol).astype(np.float32)


def add(buf, k, snd):
    if 0 <= k < len(buf):
        e = min(len(buf), k + len(snd))
        buf[k:e] += snd[: e - k]


def make_audio(s, dur, winner_t, final2_t, path, to_video=lambda t: t):
    buf = np.zeros(int(SR * (dur + 1)), np.float32)
    scale = [0, 2, 4, 7, 9, 12, 14, 16]
    last = -1
    for (et, kind, i) in s.events:
        et = to_video(et)
        k = int(et * SR)
        if kind == "wall":
            if et - last < 0.04:
                continue
            last = et
            add(buf, k, tone(440 * 2 ** ((60 + scale[i % 8] - 69) / 12), 0.3, 0.12, 14))
        elif kind == "hit":
            add(buf, k, tone(1200, 0.05, 0.05, 60))
        elif kind == "pulse":   # rising whoosh as the exit opens
            m = int(SR * 0.3)
            sw = np.sin(2 * np.pi * np.cumsum(np.linspace(260, 900, m)) / SR).astype(np.float32)
            add(buf, k, sw * np.linspace(0.16, 0, m).astype(np.float32))
        elif kind == "out":
            add(buf, k, tone(784, 0.09, 0.28, 22, True))
            add(buf, k + int(0.09 * SR), tone(523, 0.3, 0.26, 10, True))
            add(buf, k, tone(70, 0.35, 0.35, 9))  # low thump under the elimination
    if final2_t is not None:
        for j in range(3):
            add(buf, int((final2_t + 0.12 * j) * SR), tone(988, 0.12, 0.18, 18, True))
    if winner_t is not None:
        for j, n in enumerate([72, 76, 79, 84]):
            add(buf, int((winner_t + 0.12 * j) * SR), tone(440 * 2 ** ((n - 69) / 12), 1.0, 0.25, 3.5))
    buf = buf / max(float(np.max(np.abs(buf))), 1e-6) * 0.9
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((buf * 32767).astype(np.int16).tobytes())


def prepare(spec):
    """Fill auto-tuned values (seed/gap) so the render is deterministic."""
    if spec.get("gap_deg") is None:
        T = spec.get("target_seconds", 22)
        for target in (T, T * 0.85, T * 0.7):   # shorter battles if no variant avoids a boring stretch
            _, sp, t, fo = pick_seed(spec, target, tries=15)
            pc = ring_pace(sp)
            if pc["pacing_ok"]:
                break
        spec = sp
        spec["_tuned"] = {"end_t": round(t, 2), "first_out": round(fo, 2), **pc}
    return spec


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
