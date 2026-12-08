"""Survival Ring: N colored balls bounce inside a ring with a rotating gap.
Balls that escape through the gap are eliminated. Last ball wins.

Usage: python survival_ring.py spec.json out.mp4
"""
import json
import math
import subprocess
import sys
import wave

import cairo
import numpy as np

W, H, FPS = 1080, 1920, 60
SR = 44100

PALETTE = [
    ("RED", "#ff3b3b"), ("ORANGE", "#ff8a1f"), ("YELLOW", "#ffd60a"), ("LIME", "#a3e635"),
    ("GREEN", "#22c55e"), ("TEAL", "#14b8a6"), ("CYAN", "#22d3ee"), ("SKY", "#38bdf8"),
    ("BLUE", "#3b6cff"), ("INDIGO", "#6366f1"), ("VIOLET", "#8b5cf6"), ("PURPLE", "#b845f0"),
    ("MAGENTA", "#e83fd2"), ("PINK", "#ff5ca8"), ("ROSE", "#fb7185"), ("CORAL", "#ff7f6b"),
    ("MAROON", "#a3253f"), ("BROWN", "#a0643c"), ("WHITE", "#f5f5f5"), ("SILVER", "#9ca3af"),
    ("MINT", "#6ee7b7"), ("LAVENDER", "#c4b5fd"), ("PEACH", "#ffbe98"), ("NAVY", "#3a4fa8"),
]


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class Sim:
    def __init__(self, spec):
        self.spec = spec
        rng = np.random.default_rng(spec["seed"])
        self.n0 = spec.get("n_balls", 24)
        self.R = spec.get("ring_radius", 480.0)
        self.cx, self.cy = W / 2, spec.get("ring_center_y", 1060.0)
        self.r = spec.get("ball_radius", 25.0)
        self.g = spec.get("gravity", 900.0)
        self.gap0 = math.radians(spec["gap_deg"])
        self.gap_growth = spec.get("gap_growth", 1.6)
        self.spin = math.radians(spec.get("spin_deg_per_s", 70.0))
        self.speed = spec.get("speed", 900.0)
        names = PALETTE[: self.n0]
        self.names = [p[0] for p in names]
        self.cols = [hex2rgb(p[1]) for p in names]
        # initial positions: grid-ish jitter near center, no overlap
        pos = []
        while len(pos) < self.n0:
            a = rng.uniform(0, 2 * math.pi)
            d = math.sqrt(rng.uniform(0, 1)) * (self.R * 0.6)
            p = np.array([self.cx + d * math.cos(a), self.cy + d * math.sin(a)])
            if all(np.linalg.norm(p - q) > 2.3 * self.r for q in pos):
                pos.append(p)
        self.p = np.array(pos)
        ang = rng.uniform(0, 2 * math.pi, self.n0)
        self.v = np.stack([np.cos(ang), np.sin(ang)], 1) * self.speed
        self.alive = np.ones(self.n0, bool)   # inside arena
        self.out_t = np.full(self.n0, -1.0)    # elimination time
        self.t = 0.0
        self.gap_angle = rng.uniform(0, 2 * math.pi)
        self.events = []  # (t, kind, idx)
        self.order = []   # elimination order

    def gap_width(self):
        left = self.alive.sum()
        return self.gap0 * (1 + self.gap_growth * (1 - left / self.n0))

    def in_gap(self, ang):
        d = (ang - self.gap_angle + math.pi) % (2 * math.pi) - math.pi
        return abs(d) < self.gap_width() / 2

    def step(self, dt):
        self.t += dt
        self.gap_angle = (self.gap_angle + self.spin * dt) % (2 * math.pi)
        self.v[:, 1] += self.g * dt
        self.p += self.v * dt
        idx = np.where(self.alive)[0]
        # ring
        for i in idx:
            d = self.p[i] - (self.cx, self.cy)
            dist = math.hypot(*d)
            if dist + self.r >= self.R:
                ang = math.atan2(d[1], d[0])
                if self.in_gap(ang):
                    if dist > self.R + self.r:  # fully out
                        self.alive[i] = False
                        self.out_t[i] = self.t
                        self.order.append(i)
                        self.events.append((self.t, "out", i))
                    continue
                n = d / dist
                vn = self.v[i] @ n
                if vn > 0:
                    self.v[i] -= 2 * vn * n
                    # keep it lively: restore speed to target if it decays
                    sp = np.linalg.norm(self.v[i])
                    if sp < self.speed * 0.8:
                        self.v[i] *= (self.speed * 0.8) / sp
                    self.events.append((self.t, "wall", i))
                self.p[i] = (self.cx, self.cy) + n * (self.R - self.r)
        # ball-ball
        idx = np.where(self.alive)[0]
        P = self.p[idx]
        diff = P[:, None, :] - P[None, :, :]
        dist = np.linalg.norm(diff, axis=2)
        ii, jj = np.where(np.triu(dist < 2 * self.r, 1))
        for a, b in zip(ii, jj):
            i, j = idx[a], idx[b]
            d = self.p[i] - self.p[j]
            dd = np.linalg.norm(d)
            if dd == 0:
                continue
            n = d / dd
            rel = (self.v[i] - self.v[j]) @ n
            if rel < 0:
                self.v[i] -= rel * n
                self.v[j] += rel * n
                self.events.append((self.t, "hit", i))
            overlap = 2 * self.r - dd
            self.p[i] += n * overlap / 2
            self.p[j] -= n * overlap / 2
        # eliminated balls keep falling (just gravity, already applied)


def simulate_end_time(spec, max_t=120):
    s = Sim(spec)
    dt = 1 / FPS / 8
    while s.alive.sum() > 1 and s.t < max_t:
        s.step(dt)
    return s.t


def tune_gap(spec, target, lo=3.0, hi=60.0, iters=9):
    """Binary search gap_deg so the last elimination happens near target seconds."""
    best = None
    for _ in range(iters):
        mid = (lo + hi) / 2
        t = simulate_end_time({**spec, "gap_deg": mid})
        if best is None or abs(t - target) < abs(best[1] - target):
            best = (mid, t)
        if t > target:
            lo = mid
        else:
            hi = mid
    return best


# ---------------------------------------------------------------- render
def text(ctx, s, x, y, size, rgb=(1, 1, 1), weight=cairo.FONT_WEIGHT_BOLD, alpha=1.0, anchor="c"):
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    if anchor == "c":
        x = x - ext.width / 2 - ext.x_bearing
    ctx.move_to(x, y)
    ctx.set_source_rgba(*rgb, alpha)
    ctx.show_text(s)


def render(spec, out_path):
    s = Sim(spec)
    end_hold = spec.get("end_hold", 3.0)
    hook = spec.get("hook_text", "WHICH COLOR SURVIVES?")
    sub = spec.get("hook_sub", "Pick one before it starts!")
    pre = spec.get("pre_roll", 1.2)  # frozen intro seconds
    sub_dt = 1 / FPS / 8
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_BEST)
    tmp_video = out_path + ".video.mp4"
    ff = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "20", "-pix_fmt", "yuv420p", tmp_video], stdin=subprocess.PIPE)

    bg = hex2rgb(spec.get("bg", "#0a0e1a"))
    winner_t = None
    frame = 0
    hist = []
    while True:
        t_video = frame / FPS
        if t_video >= pre:
            if s.alive.sum() > 1:
                for _ in range(8):
                    s.step(sub_dt)
                    if s.alive.sum() <= 1:
                        break
                for (et, k, i) in s.events:
                    pass
            elif winner_t is None:
                winner_t = t_video
        if winner_t is not None and t_video > winner_t + end_hold:
            break
        # ---- draw
        ctx.set_source_rgb(*bg)
        ctx.paint()
        # ring
        ctx.new_path()
        gw = s.gap_width()
        ctx.set_line_width(10)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_source_rgb(0.92, 0.94, 1.0)
        ctx.arc(s.cx, s.cy, s.R + 5, s.gap_angle + gw / 2, s.gap_angle - gw / 2 + 2 * math.pi)
        ctx.stroke()
        # trails
        hist.append(s.p.copy())
        if len(hist) > 7:
            hist.pop(0)
        for k, hp in enumerate(hist[:-1]):
            fa = 0.06 + 0.05 * k
            for i in range(s.n0):
                if not s.alive[i] or winner_t is not None:
                    continue
                ctx.new_path()
                ctx.set_source_rgba(*s.cols[i], fa)
                ctx.arc(hp[i][0], hp[i][1], s.r * (0.55 + 0.06 * k), 0, 2 * math.pi)
                ctx.fill()
        # balls
        for i in range(s.n0):
            x, y = s.p[i]
            if not s.alive[i]:
                if y > H + 50:
                    continue
                a = 0.45
            else:
                a = 1.0
            if winner_t is not None and s.alive[i]:
                pulse = 1 + 0.25 * math.sin((t_video - winner_t) * 8)
                rr = s.r * (1 + min(1, (t_video - winner_t) * 2) * 1.5) * pulse
            else:
                rr = s.r
            ctx.new_path()
            ctx.set_source_rgba(*s.cols[i], a)
            ctx.arc(x, y, rr, 0, 2 * math.pi)
            ctx.fill()
        # HUD
        left = int(s.alive.sum())
        if t_video < pre + 2.5 and winner_t is None:
            al = 1.0 if t_video < pre + 1.5 else max(0, 1 - (t_video - pre - 1.5))
            text(ctx, hook, W / 2, 300, 70, alpha=al)
            text(ctx, sub, W / 2, 380, 40, rgb=(0.75, 0.8, 0.95), weight=cairo.FONT_WEIGHT_NORMAL, alpha=al)
        elif winner_t is None:
            text(ctx, f"{left} LEFT", W / 2, 330, 84)
        # recent eliminations
        recent = [e for e in s.events if e[1] == "out" and t_video - pre - e[0] < 1.2]
        if winner_t is not None:
            recent = []
        for k, (et, _, i) in enumerate(recent[-3:]):
            al = max(0, 1 - (t_video - pre - et) / 1.2)
            text(ctx, f"{s.names[i]} OUT", W / 2, 430 + k * 62, 48, rgb=s.cols[i], alpha=al)
        if winner_t is not None:
            w = int(np.where(s.alive)[0][0])
            text(ctx, f"{s.names[w]} WINS!", W / 2, 330, 96, rgb=s.cols[w])
            if t_video > winner_t + 0.8:
                text(ctx, "Did you guess right?", W / 2, 440, 52, rgb=(0.85, 0.88, 1.0),
                     weight=cairo.FONT_WEIGHT_NORMAL)
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
        frame += 1
    ff.stdin.close()
    ff.wait()
    duration = frame / FPS
    make_audio(s.events, pre, duration, winner_t, out_path + ".wav", spec)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp_video, "-i", out_path + ".wav",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", out_path], check=True)
    w = int(np.where(s.alive)[0][0])
    return {"duration": duration, "winner": s.names[w],
            "elimination_order": [s.names[i] for i in s.order]}


# ---------------------------------------------------------------- audio
def tone(freq, dur, vol, decay=30.0, kind="sine"):
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-decay * t)
    if kind == "sine":
        w = np.sin(2 * np.pi * freq * t)
    else:  # soft square-ish
        w = np.tanh(3 * np.sin(2 * np.pi * freq * t))
    return (w * env * vol).astype(np.float32)


def make_audio(events, pre, duration, winner_t, path, spec):
    buf = np.zeros(int(SR * (duration + 1)), np.float32)
    # pentatonic scale for pleasant wall hits
    scale = [0, 2, 4, 7, 9]
    last_wall = -1
    for (et, kind, i) in events:
        t = et + pre
        k = int(t * SR)
        if k >= len(buf):
            continue
        if kind == "wall":
            if t - last_wall < 0.045:
                continue
            last_wall = t
            note = 60 + scale[i % 5] + 12 * ((i // 5) % 3)
            f = 440 * 2 ** ((note - 69) / 12)
            snd = tone(f, 0.25, 0.10, decay=18)
        elif kind == "out":
            snd = np.concatenate([tone(880, 0.08, 0.25, 25, "sq"), tone(660, 0.25, 0.22, 12, "sq")])
        else:
            continue
        e = min(len(buf), k + len(snd))
        buf[k:e] += snd[: e - k]
    if winner_t is not None:
        k = int(winner_t * SR)
        for j, n in enumerate([72, 76, 79, 84]):
            f = 440 * 2 ** ((n - 69) / 12)
            snd = tone(f, 0.9, 0.22, 4)
            kk = k + int(j * 0.12 * SR)
            e = min(len(buf), kk + len(snd))
            if kk < len(buf):
                buf[kk:e] += snd[: e - kk]
    peak = np.max(np.abs(buf)) or 1
    buf = buf / max(1.0, peak) * 0.9
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((buf * 32767).astype(np.int16).tobytes())


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1]))
    if spec.get("gap_deg") is None:
        g, t = tune_gap(spec, spec.get("target_seconds", 45))
        spec["gap_deg"] = g
        print(f"tuned gap_deg={g:.2f} -> end at {t:.1f}s")
    info = render(spec, sys.argv[2])
    info["spec"] = spec
    print(json.dumps(info, indent=1))
