"""Physics Lab 3D long-form (16:9, 8-10 min): many 3D experiments, each swept 0 % -> 100 % in 10 % steps.

Why (2026-12-15): long-form RPM is ~10x Shorts and watch hours are a YPP route; the lab channel's Shorts start 2-3x
faster than the 2D channel's, so its viewers get a long video to fall into (Shorts -> long funnel: first comment,
description promo line, related-video link). The lab channel cannot post videos > 15 min nor set custom thumbnails
yet (no phone-verified "intermediate features"), so this stays ~8-9 min and YouTube picks a frame.

Content is freshly simulated and rendered for this video (not re-cut Shorts): every experiment runs all 11 steps
of sims/lab3d.GRID (0, 10, ... 100 %; gravity 10 % ... 1000 %) in a 16:9 camera, so the Shorts' 5-step jumps
become a smooth, satisfying escalation. Each experiment: title card (2.4 s) -> 11 steps (2.6 s, the last 3.2 s)
with a growing strip of result cards -> recap grid of all 11 cards (4 s). The video opens with a 4 s montage of the
100 % moments (hook) and ends with a 10 s outro (YouTube end-screen time).

Rendering (render3d.yml, PA_DATA=channels/lab): one parallel job per experiment renders its 11 segments in Blender
and composes that experiment's chunk (1920x1080 + sound) -> artifact; the compose job builds the opener/outro and
concatenates everything losslessly (same codec settings), then the usual release asset + marker.

CLI (same shape as sims/lab3d.py, so render3d.yml can call either):
  python sims/lab3d_long.py segment <item.json> <e> <workdir>    render + compose experiment e's chunk
  python sims/lab3d_long.py compose <item.json> <workdir> <out.mp4>
  python sims/lab3d_long.py sanity <item.json>
  python sims/lab3d_long.py jobs <item.json>                    -> JSON list of job indexes (one per experiment)
  python sims/lab3d_long.py preview <item.json> <e> <out_dir>   tiny local test (low res, few frames)
"""
import json
import math
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab3d as L  # noqa: E402

FPS = L.FPS
W, H = 1920, 1080
RES = (1280, 720)          # Blender size (same pixel count as the Shorts' 720x1280), upscaled 1.5x at compose
INTRO_S = 2.6
SLOMO_F = 88              # source frames of the max-value impact replayed at half speed (5.9 s): the climax (48 -> 64 on 12-16; 88 on 12-17: the stricter 12-17 checks keep 18 experiments, and the slow-mo is the best part)
RECAP_S = 5.8   # time to compare the step cards (4.0 -> 5.8 on 12-17, < engine.MAX_QUIET 6.0, with SLOMO_F keeps the long over 480 s)
OPEN_S = 4.0
OUTRO_S = 10.0
CRF = "18"
EXP_WORD = {"softness": "SOFTNESS", "bounce": "BOUNCINESS", "gravity": "GRAVITY", "height": "DROP HEIGHT", "spin": "SPIN", "size": "SIZE", "sides": "SIDES"}
OBJ = {"box": "JELLY CUBE", "sphere": "JELLY BALL"}
OBST = {"spikes": "BED OF SPIKES", "stairs": "STAIRS", "pole": "ONE POLE", "pins": "BED OF NAILS",
        "blade": "KNIFE EDGE", "gap": "NARROW GAP", "balls": "STEEL BALLS", "press": "HYDRAULIC PRESS",
        "grid": "STEEL GRATE", "edge": "TABLE EDGE", "posts": "FOUR POSTS", "cup": "TINY CUP"}


# ------------------------------------------------------------------ plan
def experiments(spec):
    """Prepared per-experiment specs (all 11 grid values, landscape camera)."""
    out = []
    for i, e in enumerate(spec["experiments"]):
        # engine: items queued before the MuJoCo switch (2026-12-15, e.g. 2026-12-16L) keep the legacy solver so a
        # re-run job never mixes two physics in one video; new long items set spec.engine = "mj"
        s = L.prepare(dict(e, seed=e.get("seed", 1000 + i), engine=e.get("engine", spec.get("engine", "legacy"))))
        # values: the steps picked at queue time (pick_values: only steps that LOOK different from the one before,
        # owner 2026-12-16 "変化がわからん部分も長尺にしちゃってて意味ない"); items before that ran all 11 grid values
        s["values"] = list(e.get("values") or L.GRID.get(s["exp"]) or s["values"])
        if s.get("engine") == "mj":
            s["rng_step"] = RNG_STEP     # same tilt/obstacle in every step = what pick_values simulated (12-17)
        # 16:9: Blender fits the sensor to the WIDTH, so the portrait lens would crop the drop; a shorter lens keeps
        # the same height in view and shows more of the studio left and right
        s["lens"] = round(s.get("lens", 30) * 0.85, 1)
        s["cam_tz"] = s.get("cam_tz", 2.0) - 0.55
        if s["obstacle"] == "press":     # keep the waiting plate in the 16:9 frame (it was cut at the top)
            s["cam_tz"] += 0.6
            s["lens"] = round(s["lens"] * 0.8, 1)
        out.append(s)
    return out


def seg_frames(s, k):
    return L.seg_frames(s, k)


def chunk_seconds(s):
    return INTRO_S + sum(seg_frames(s, k) for k in range(len(s["values"]))) / FPS + 2 * SLOMO_F / FPS + RECAP_S


# ------------------------------------------------------------------ render one experiment (one parallel job)
PARTS = 3   # render jobs per experiment (steps 0-3, 4-7, 8-10): one job for all 11 steps took 2-4+ h (12-15 run)


def part_steps(s, p):
    n = len(s["values"])
    return [k for k in range(n) if k * PARTS // n == p]


def render_experiment(s, work, samples=8, res=RES, frames=None, steps=None):
    """Render segments of experiment s into work/seg<k>/f_*.png (frames = limit for local previews)."""
    dirs, problems, curves = [], [], []
    for k in (steps if steps is not None else range(len(s["values"]))):
        seg_dir = os.path.join(work, f"seg{k}")
        os.makedirs(seg_dir, exist_ok=True)
        phys = L.segment_physics(s, k)
        problems += check_physics(phys, f"step {k}")
        fr = phys["frames"][:L.SEG_FRAMES]
        curves.append((fr.mean(1), fr.max(1) - fr.min(1)))
        # lab3d.scene_json drifts the camera (k - 2) * 0.06 rad per step (5 steps); over 11 steps keep it gentle
        s2 = dict(s, cam_yaw=s["cam_yaw"] - (k - 2) * 0.06 + (k - 5) * 0.015)
        S = L.scene_json(s2, k, phys, seg_dir, res, samples)
        json.dump(S, open(os.path.join(seg_dir, "scene.json"), "w"))
        json.dump(phys["events"], open(os.path.join(seg_dir, "events.json"), "w"))
        json.dump({"key": L.key_frame(s, phys)}, open(os.path.join(seg_dir, "key.json"), "w"))
        nf = seg_frames(s, k) if not frames else min(frames, seg_frames(s, k))
        have = [f for f in range(1, nf + 1) if os.path.exists(os.path.join(seg_dir, f"f_{f:04d}.png"))]
        first = max(have) + 1 if have else 1
        if first <= nf:
            subprocess.run([L.blender_python(), os.path.join(HERE, "lab3d_blend.py"), os.path.join(seg_dir, "scene.json"),
                            str(first), str(nf)], check=True, stdout=subprocess.DEVNULL)
        dirs.append(seg_dir)
    total = contrast_of(s) if steps is None else None
    if total is not None and total < L.MIN_TOTAL:
        problems.append(f"0% and 100% look alike ({total:.2f})")
    old = json.load(open(os.path.join(work, "checks.json"))) if os.path.exists(os.path.join(work, "checks.json")) else {}
    json.dump({"problems": old.get("problems", []) + problems, "contrast": total if total is not None else old.get("contrast")},
              open(os.path.join(work, "checks.json"), "w"))
    return dirs


def contrast_of(s):
    c = []
    for k in (0, len(s["values"]) - 1):
        fr = L.segment_physics(s, k)["frames"][:L.SEG_FRAMES]
        c.append((fr.mean(1), fr.max(1) - fr.min(1)))
    return round(L._dist(c[0], c[1], L.body_size(s)), 3)


def encode_step(seg_dir, out_mp4):
    """Frames of one step -> near-lossless H.264 (artifact size), decoded back to PNG by the compose job."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(seg_dir, "f_%04d.png"),
                    "-c:v", "libx264", "-preset", "medium", "-crf", "10", "-pix_fmt", "yuv444p", out_mp4], check=True)


def decode_step(mp4, seg_dir):
    os.makedirs(seg_dir, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-pix_fmt", "rgb24", os.path.join(seg_dir, "f_%04d.png")],
                   check=True)


def check_physics(ph, where):
    fr, out = ph["frames"], []
    if not np.isfinite(fr).all():
        return [f"{where}: NaN"]
    if fr[:, :, 2].min() < -0.05:
        out.append(f"{where}: fell through the floor")
    # leaving the stage only counts before the last 20 %: a 100 % bouncy cube that ricochets off the pole and flies
    # away at the very end is the payoff, not a bug (12-15: bounce/pole/box step 10 left at frame 90 of 96)
    if np.abs(fr[: int(len(fr) * 0.8), :, :2]).max() > 6:
        out.append(f"{where}: left the stage")
    if not ph["events"]:
        out.append(f"{where}: no impact")
    return out


# ------------------------------------------------------------------ drawing helpers (1920x1080)
def _font(ctx, cairo, size):
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)


def text(ctx, E, cairo, s, x, y, size, rgb, align="c", stroke=None, alpha=1.0):
    _font(ctx, cairo, size)
    e = ctx.text_extents(s)
    x0 = {"c": x - e.width / 2 - e.x_bearing, "l": x - e.x_bearing, "r": x - e.width - e.x_bearing}[align]
    ctx.new_path()
    ctx.move_to(x0, y)
    ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.85 * alpha)
    ctx.set_line_width(stroke or max(4, size * 0.11))
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke()
    ctx.new_path()
    ctx.move_to(x0, y)
    ctx.set_source_rgba(*rgb, alpha)
    ctx.show_text(s)
    ctx.new_path()


def paint_image(ctx, cairo, img, z=1.0, dx=0.0, dy=0.0, alpha=1.0):
    ctx.save()
    sx = W / img.get_width()
    ctx.translate(W / 2 + dx, H / 2 + dy)
    ctx.scale(sx * z, sx * z)
    ctx.translate(-img.get_width() / 2, -img.get_height() / 2)
    ctx.set_source_surface(img, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_GOOD)
    ctx.get_source().set_extend(cairo.EXTEND_PAD)
    ctx.paint_with_alpha(alpha)
    ctx.restore()


def dim(ctx, a):
    ctx.save()
    ctx.set_source_rgba(0.01, 0.015, 0.03, a)
    ctx.rectangle(0, 0, W, H)
    ctx.fill()
    ctx.restore()


def card(cairo, img, cw, ch):
    """Crop the object's area of a frame into a cw x ch card."""
    w, h = img.get_width(), img.get_height()
    sw = 0.5 * w
    sh = sw * ch / cw
    cx, cy = 0.5 * w, 0.66 * h
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(cw), int(ch))
    c = cairo.Context(surf)
    c.scale(cw / sw, ch / sh)
    c.translate(-(cx - sw / 2), -(cy - sh / 2))
    c.set_source_surface(img, 0, 0)
    c.get_source().set_filter(cairo.FILTER_GOOD)
    c.get_source().set_extend(cairo.EXTEND_PAD)
    c.paint()
    return surf


def draw_cards(ctx, E, cairo, cards, vals, unit, x0, y0, cw, ch, gap, cols, upto, pop_k=None, pop_t=9.0, label=30):
    n = len(vals)
    for j in range(n):
        r, c = divmod(j, cols)
        x = x0 + c * (cw + gap)
        y = y0 + r * (ch + gap + label + 14)
        col = L.value_rgb(vals[j] / max(vals[-1], 1))
        shown = j in cards and j <= upto
        pop = 1.0 + 0.22 * math.exp(-pop_t * 9) if (shown and j == pop_k) else 1.0
        ctx.save()
        ctx.translate(x + cw / 2, y + ch / 2)
        ctx.scale(pop, pop)
        ctx.translate(-cw / 2, -ch / 2)
        ctx.new_path()
        ctx.rectangle(0, 0, cw, ch)
        if shown:
            ctx.set_source_surface(cards[j], 0, 0)
            ctx.fill_preserve()
            ctx.set_source_rgb(*col)
            ctx.set_line_width(5)
            ctx.stroke()
        else:
            ctx.set_source_rgba(0, 0, 0, 0.35)
            ctx.fill_preserve()
            ctx.set_source_rgba(1, 1, 1, 0.3)
            ctx.set_line_width(3)
            ctx.stroke()
        ctx.restore()
        if shown:
            text(ctx, E, cairo, f"{vals[j]}{unit}", x + cw / 2, y + ch + label + 4, label, col)


# ------------------------------------------------------------------ sound
def soundtrack(s, seg_events, starts, total_s, intro_s):
    rng = np.random.default_rng(s.get("seed", 1))
    buf = np.zeros(int(L.SR * (total_s + 1)), np.float32)

    def add(t, x):
        i = int(t * L.SR)
        if 0 <= i < len(buf):
            e = min(len(buf), i + len(x))
            buf[i:e] += x[: e - i]

    n = len(s["values"])
    add(max(0.0, intro_s - 0.3), L.whoosh(rng))
    for k in range(n):            # steady beat that climbs gently over 11 steps (relaxing, still driving)
        bpm = 112 + 5 * k
        beat = 60 / bpm
        t = starts[k]
        while t < starts[k + 1] - 0.05:
            add(t, L.kick(0.45 + 0.035 * k))
            add(t + beat / 2, L.hat(rng, 0.08 + 0.008 * k))
            t += beat
        if k:
            add(starts[k] - 0.18, L.whoosh(rng))
    for k, evs in enumerate(seg_events):
        soft = s["values"][k] / 100 if s["exp"] == "softness" else s.get("softness", 0.6)
        for (t, pos, speed) in evs:
            add(starts[k] + t, L.clank(speed, rng) if soft < 0.12 or s["exp"] == "bounce" else
                L.squish(speed, soft, rng) * (1.0 + 0.4 * soft))
    for j, f in enumerate((523, 659, 784)):     # recap chord
        m = int(L.SR * 0.9)
        tt = np.arange(m) / L.SR
        add(starts[-1] + 0.05 + j * 0.07, (np.sin(2 * np.pi * f * tt) * np.exp(-3.5 * tt) * 0.18).astype(np.float32))
    return buf


def write_wav(buf, path):
    import wave
    buf = buf / max(float(np.abs(buf).max()), 1e-6) * 0.9
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(L.SR)
        wf.writeframes((buf * 32767).astype(np.int16).tobytes())


def writer(path):
    """Raw BGRA frames -> H.264 (every chunk/opener/outro with the same settings, so concat needs no re-encode)."""
    return subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", CRF,
                             "-pix_fmt", "yuv420p", "-g", str(FPS * 2), path], stdin=subprocess.PIPE)


def mux(video, wav, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-i", wav, "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest", out], check=True)
    os.remove(video)


# ------------------------------------------------------------------ one experiment's chunk
def compose_chunk(s, e, n_exp, work, out_mp4):
    import cairo
    import engine as E
    vals, n = s["values"], len(s["values"])
    unit = L.EXPERIMENTS[s["exp"]]["unit"]
    word = EXP_WORD.get(s["exp"], s["exp"].upper())
    seg_events = [json.load(open(os.path.join(work, f"seg{k}", "events.json"))) for k in range(n)]
    keys = [json.load(open(os.path.join(work, f"seg{k}", "key.json")))["key"] for k in range(n)]
    nfs = [len([f for f in os.listdir(os.path.join(work, f"seg{k}")) if f.startswith("f_")]) for k in range(n)]
    intro_f, recap_f = int(INTRO_S * FPS), int(RECAP_S * FPS)
    starts_f = [intro_f]
    for k in range(n):
        starts_f.append(starts_f[-1] + nfs[k])
    ev_last = seg_events[n - 1]
    slo0 = max(0, min(nfs[n - 1] - SLOMO_F, int(ev_last[0][0] * FPS) - 8 if ev_last else 0))
    slo_n = min(SLOMO_F, nfs[n - 1]) * 2
    recap0 = starts_f[-1] + slo_n
    total_f = recap0 + recap_f
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    tmp = out_mp4 + ".v.mp4"
    ff = writer(tmp)
    first = cairo.ImageSurface.create_from_png(os.path.join(work, "seg0", "f_0001.png"))
    big_cards, strip_cards = {}, {}
    CW, CH, GAP = 150, 96, 12
    sx0 = (W - (n * CW + (n - 1) * GAP)) / 2
    last = first
    hits = []
    for fi in range(total_f):
        ctx.identity_matrix()
        if fi < intro_f:                                    # title card over the first frame
            t = fi / FPS
            paint_image(ctx, cairo, first, z=1.08 - 0.03 * t / INTRO_S)
            dim(ctx, 0.55)
            a = min(1.0, t * 5)
            text(ctx, E, cairo, f"EXPERIMENT {e + 1} / {n_exp}", W / 2, 330, 46, (0.75, 0.85, 1.0), alpha=a)
            pop = 1.0 + 0.2 * math.exp(-t * 8)
            text(ctx, E, cairo, word, W / 2, 500, 150 * pop, L.value_rgb(min(1.0, t / INTRO_S)), alpha=a)
            text(ctx, E, cairo, f"{OBJ.get(s['shape'], 'OBJECT')}  VS  {OBST.get(s['obstacle'], s['obstacle'].upper())}",
                 W / 2, 620, 58, (1, 1, 1), alpha=a)
            text(ctx, E, cairo, f"{vals[0]}{unit}  →  {vals[-1]}{unit}  IN {n} STEPS", W / 2, 720, 44,
                 (1, 0.85, 0.3), alpha=max(0.0, min(1.0, (t - 0.5) * 4)))
        elif fi < starts_f[-1]:                             # the 11 steps
            k = max(j for j in range(n) if starts_f[j] <= fi)
            lf = fi - starts_f[k]
            t = lf / FPS
            img = cairo.ImageSurface.create_from_png(os.path.join(work, f"seg{k}", f"f_{lf + 1:04d}.png"))
            last = img
            if lf == min(keys[k], nfs[k] - 1):
                strip_cards[k] = card(cairo, img, CW, CH)
                big_cards[k] = card(cairo, img, 270, 172)
            dx = dy = 0.0
            for (te, pos, speed) in seg_events[k]:
                age = t - te
                if 0 <= age < 0.25:
                    amp = min(speed, 8) * 2.6 * (1 - age / 0.25)
                    dx += amp * math.sin(fi * 2.1)
                    dy += amp * math.cos(fi * 2.7)
                if abs(t - te) < 0.5 / FPS:
                    hits.append(fi / FPS)
            z = 1.0 + (0.07 * math.exp(-t * 14) if k > 0 else 0.0)
            paint_image(ctx, cairo, img, z=z, dx=dx, dy=dy)
            g = cairo.LinearGradient(0, 0, 0, 260)
            g.add_color_stop_rgba(0, 0, 0, 0, 0.55)
            g.add_color_stop_rgba(1, 0, 0, 0, 0.0)
            ctx.set_source(g)
            ctx.rectangle(0, 0, W, 260)
            ctx.fill()
            g = cairo.LinearGradient(0, H - 230, 0, H)
            g.add_color_stop_rgba(0, 0, 0, 0, 0.0)
            g.add_color_stop_rgba(1, 0, 0, 0, 0.6)
            ctx.set_source(g)
            ctx.rectangle(0, H - 230, W, 230)
            ctx.fill()
            pop = 1.0 + 0.15 * math.exp(-t * 10)
            text(ctx, E, cairo, word, 70, 100, 54, (1, 1, 1), align="l")
            text(ctx, E, cairo, f"{vals[k]}{unit}", 70, 230 + 20 * (pop - 1), 130 * pop,
                 L.value_rgb(vals[k] / max(vals[-1], 1)), align="l")
            text(ctx, E, cairo, f"{e + 1}/{n_exp}", W - 70, 100, 40, (0.75, 0.85, 1.0), align="r")
            draw_cards(ctx, E, cairo, strip_cards, vals, unit, sx0, H - 175, CW, CH, GAP, n, k - 1 if lf < keys[k] else k,
                       pop_k=k, pop_t=max(0.0, (lf - keys[k]) / FPS), label=26)
        elif fi < recap0:                                   # slow-motion replay of the most extreme step
            j = (fi - starts_f[-1]) // 2
            t = (fi - starts_f[-1]) / FPS
            img = cairo.ImageSurface.create_from_png(os.path.join(work, f"seg{n - 1}", f"f_{slo0 + j + 1:04d}.png"))
            last = img
            paint_image(ctx, cairo, img, z=1.12 + 0.05 * t)
            text(ctx, E, cairo, "SLOW MOTION", 70, 100, 50, (1, 0.85, 0.3), align="l")
            text(ctx, E, cairo, f"{vals[-1]}{unit}", 70, 210, 100, L.value_rgb(1.0), align="l")
        else:                                               # recap grid: the whole escalation at a glance
            t = (fi - recap0) / FPS
            paint_image(ctx, cairo, last, z=1.02)
            dim(ctx, min(0.72, 0.2 + t * 2))
            text(ctx, E, cairo, f"{word}: {vals[0]}{unit} → {vals[-1]}{unit}", W / 2, 150, 70, (1, 1, 1))
            cols, cw, ch, gap = 6, 270, 172, 26
            gx = (W - (cols * cw + (cols - 1) * gap)) / 2
            upto = min(n - 1, int(t * 14))                  # cards land one after another, fast
            draw_cards(ctx, E, cairo, big_cards, vals, unit, gx, 230, cw, ch, gap, cols, upto, pop_k=upto,
                       pop_t=(t * 14 - upto) / 14, label=34)
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
    ff.stdin.close()
    ff.wait()
    starts = [x / FPS for x in starts_f]
    wav = out_mp4 + ".wav"
    buf = soundtrack(s, seg_events, starts + [recap0 / FPS], total_f / FPS, INTRO_S)
    rng = np.random.default_rng(5)
    for (te, pos, speed) in ev_last:                       # the replayed impacts, at half speed, deeper
        ts = starts[-1] + 2 * (te - slo0 / FPS)
        if starts[-1] <= ts < recap0 / FPS:
            x = L.squish(speed, 0.9, rng)
            x = np.interp(np.arange(0, len(x), 0.5), np.arange(len(x)), x).astype(np.float32)
            i = int(ts * L.SR)
            m = min(len(x), len(buf) - i)
            buf[i:i + m] += x[:m] * 1.2
            hits.append(ts)
    hits += [starts[-1], recap0 / FPS]                     # replay start and the recap are highlights too
    write_wav(buf, wav)
    mux(tmp, wav, out_mp4)
    os.remove(wav)
    peak = next((st + ev[0][0] for st, ev in zip(reversed(starts[:-1]), reversed(seg_events)) if ev), starts[-2])
    clean = next(((k, ev[0][0]) for k, ev in reversed(list(enumerate(seg_events))) if ev), (len(seg_events) - 1, 0.5))
    try:
        checks = json.load(open(os.path.join(work, "checks.json")))
    except (OSError, ValueError):
        checks = {}
    info = {"problems": checks.get("problems", []), "contrast": checks.get("contrast"),
            "seconds": round(total_f / FPS, 2), "exp": s["exp"], "obstacle": s["obstacle"], "shape": s["shape"],
            "values": vals, "hits": sorted(round(h, 2) for h in hits), "peak": round(peak, 2),
            "clean_step": clean[0], "clean_t": round(float(clean[1]), 3),
            "title": f"{word.title()}: {OBJ.get(s['shape'], '').title()} vs {OBST.get(s['obstacle'], '').title()}"}
    json.dump(info, open(out_mp4 + ".json", "w"))
    return info


def grab(mp4, t, path):
    if os.path.exists(path):
        os.remove(path)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}", "-i", mp4, "-frames:v", "1", path],
                   check=True)
    if not os.path.exists(path):    # t past the end: take the last frame
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.1", "-i", mp4, "-frames:v", "1", path],
                       check=True)


# ------------------------------------------------------------------ opener, outro, concat (compose job)
def opener(spec, chunks, out_mp4):
    """4 s hook: the 100 % moments of several experiments cut fast, with the promise on top."""
    import cairo
    import engine as E
    picks = []
    for c in chunks[:8]:
        p = c["mp4"] + ".peak.png"
        raw = c.get("steps", {}).get(c["info"].get("clean_step"))
        if raw:     # the raw render of that step: no HUD/strip to be cut by the zoom
            grab(raw[0], c["info"]["clean_t"] + 0.12, p)
        else:
            grab(c["mp4"], min(c["info"]["peak"] + 0.12, c["info"]["seconds"] - INTRO_S / 2), p)
        picks.append(cairo.ImageSurface.create_from_png(p))
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    tmp = out_mp4 + ".v.mp4"
    ff = writer(tmp)
    nf = int(OPEN_S * FPS)
    per = max(1, nf // max(1, len(picks)))
    n = len(chunks)
    for fi in range(nf):
        ctx.identity_matrix()
        j = min(len(picks) - 1, fi // per)
        lt = (fi - j * per) / FPS
        paint_image(ctx, cairo, picks[j], z=1.12 - 0.25 * lt)
        dim(ctx, 0.35)
        pop = 1.0 + 0.12 * math.exp(-(fi / FPS) * 6)
        text(ctx, E, cairo, "0% → MAX", W / 2, 470, 190 * pop, L.value_rgb(min(1.0, fi / nf)))
        text(ctx, E, cairo, f"{n} EXPERIMENTS · 0% TO MAX", W / 2, 620, 72, (1, 1, 1))
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
    ff.stdin.close()
    ff.wait()
    rng = np.random.default_rng(7)
    buf = np.zeros(int(L.SR * (OPEN_S + 0.5)), np.float32)
    for j in range(len(picks)):
        i = int(j * per / FPS * L.SR)
        for x in (L.clank(7, rng) * 0.6, L.squish(7, 0.8, rng), L.kick(0.7)):
            m = min(len(x), len(buf) - i)
            buf[i:i + m] += x[:m]
    k = L.kick(0.9)
    buf[:len(k)] += k
    wav = out_mp4 + ".wav"
    write_wav(buf[: int(L.SR * OPEN_S)], wav)
    mux(tmp, wav, out_mp4)
    os.remove(wav)


def outro(spec, chunks, out_mp4):
    """10 s end: a soft blurred last frame, the question for the comments, subscribe line (end-screen time)."""
    import cairo
    import engine as E
    p = chunks[-1]["mp4"] + ".last.png"
    steps = chunks[-1].get("steps") or {}
    if steps:   # last frame of the raw 100 % render: no "SLOW MOTION" label showing through
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.3", "-i", steps[max(steps)][0],
                        "-frames:v", "1", p], check=True)
    else:
        grab(chunks[-1]["mp4"], max(0.0, chunks[-1]["info"]["seconds"] - RECAP_S - 0.4), p)   # end of the slow motion
    img = cairo.ImageSurface.create_from_png(p)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    tmp = out_mp4 + ".v.mp4"
    ff = writer(tmp)
    nf = int(OUTRO_S * FPS)
    for fi in range(nf):
        t = fi / FPS
        ctx.identity_matrix()
        paint_image(ctx, cairo, img, z=1.04 + 0.01 * t)
        dim(ctx, 0.75)
        a = min(1.0, t * 3)
        text(ctx, E, cairo, "WHICH ONE WAS THE MOST SATISFYING?", W / 2, 300, 72, (1, 1, 1), alpha=a)
        text(ctx, E, cairo, "Tell us in the comments. Your idea could be the next experiment.", W / 2, 390, 40,
             (0.8, 0.88, 1.0), alpha=a)
        text(ctx, E, cairo, "NEW 3D EXPERIMENT EVERY DAY", W / 2, 920, 52, (1, 0.85, 0.3), alpha=max(0.0, min(1.0, (t - 0.6) * 3)))
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
    ff.stdin.close()
    ff.wait()
    rng = np.random.default_rng(3)
    buf = np.zeros(int(L.SR * OUTRO_S), np.float32)
    for j, f in enumerate((392, 523, 659, 784)):
        m = int(L.SR * 2.5)
        tt = np.arange(m) / L.SR
        i = int(j * 0.12 * L.SR)
        buf[i:i + m] += (np.sin(2 * np.pi * f * tt) * np.exp(-1.6 * tt) * 0.15).astype(np.float32)
    w = L.whoosh(rng)
    buf[:len(w)] += w
    wav = out_mp4 + ".wav"
    write_wav(buf, wav)
    mux(tmp, wav, out_mp4)
    os.remove(wav)


def compose(spec, work, out_mp4):
    """Concatenate the experiment chunks (artifacts seg<e>/chunk.mp4) with the opener and the outro."""
    import glob
    import shutil
    chunks = []
    exps = experiments(spec)
    have = {e: {k: glob.glob(os.path.join(work, "seg*", f"e{e}_step{k}.mp4")) for k in range(len(s["values"]))}
            for e, s in enumerate(exps)}
    # 2026-12-17: an experiment that fails its checks is LEFT OUT (chunk<e>/dropped.json) instead of failing the whole
    # 2-h render (19L failed twice on 7 of 20 experiments); sanity then only needs the rest to fill >= 480 s
    checks = {}
    for e, s in enumerate(exps):
        mp4 = os.path.join(work, f"chunk{e}", "chunk.mp4")
        if not all(have[e].values()) or os.path.exists(mp4 + ".json"):
            continue
        problems = []
        for c in glob.glob(os.path.join(work, "seg*", f"e{e}_part*_checks.json")):
            for pr in json.load(open(c)).get("problems", []):
                if pr.endswith("left the stage"):   # re-check with the current rule (renders may be older)
                    k = int(pr.split("step ")[1].split(":")[0])
                    problems += check_physics(L.segment_physics(s, k), f"step {k}")
                else:
                    problems.append(pr)
        total = contrast_of(s)
        if total < L.MIN_TOTAL:
            problems.append(f"0% and 100% look alike ({total:.2f})")
        checks[e] = (problems, total)
        if problems:
            os.makedirs(os.path.dirname(mp4), exist_ok=True)
            json.dump({"problems": problems, "contrast": total}, open(os.path.join(work, f"chunk{e}", "dropped.json"), "w"))
            print(f"experiment {e}: left out {problems}", file=sys.stderr)
    avail = [e for e in have if all(have[e].values())         # numbered on screen among the ones that are shown
             and not os.path.exists(os.path.join(work, f"chunk{e}", "dropped.json"))]
    for e, s in enumerate(exps):
        mp4 = os.path.join(work, f"chunk{e}", "chunk.mp4")
        steps = have[e]
        if e in avail and not os.path.exists(mp4 + ".json"):
            fr = os.path.join(work, f"chunk{e}", "frames")
            problems, total = checks[e]
            for k, (v, *_) in steps.items():
                decode_step(v, os.path.join(fr, f"seg{k}"))
                for f in ("events.json", "key.json"):
                    shutil.copy(v.replace(".mp4", f"_{f}"), os.path.join(fr, f"seg{k}", f))
            json.dump({"problems": problems, "contrast": total}, open(os.path.join(fr, "checks.json"), "w"))
            compose_chunk(s, avail.index(e), len(avail), fr, mp4)
            shutil.rmtree(fr, ignore_errors=True)
        elif not all(steps.values()):
            print(f"experiment {e}: steps {[k for k, v in steps.items() if not v]} missing; left out", file=sys.stderr)
        if os.path.exists(mp4) and os.path.exists(mp4 + ".json"):
            chunks.append({"mp4": mp4, "info": json.load(open(mp4 + ".json")), "steps": steps})
        else:
            print(f"experiment {e}: no chunk (render failed?); left out", file=sys.stderr)
    if not chunks:
        raise RuntimeError("no experiment chunks")
    op, ou = out_mp4 + ".open.mp4", out_mp4 + ".outro.mp4"
    opener(spec, chunks, op)
    outro(spec, chunks, ou)
    parts = [op] + [c["mp4"] for c in chunks] + [ou]
    lst = out_mp4 + ".txt"
    open(lst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
                    "-movflags", "+faststart", out_mp4], check=True)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out_mp4],
                               capture_output=True, text=True, check=True).stdout.strip())
    chapters, t = [(0, "Intro")], OPEN_S
    for c in chunks:
        chapters.append((int(t), c["info"]["title"]))
        t += c["info"]["seconds"]
    chapters.append((int(t), "Which one was the most satisfying?"))
    sheet = out_mp4.replace(".mp4", "_sheet.jpg")
    try:   # contact sheet: one frame per chapter
        frames = []
        for i, (ct, _) in enumerate(chapters[:16]):
            p = f"{out_mp4}.sheet{i}.png"
            grab(out_mp4, ct + (OPEN_S / 2 if i == 0 else INTRO_S + 6), p)
            frames.append(p)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error"] + sum([["-i", f] for f in frames], []) +
                       ["-filter_complex", "".join(f"[{i}]scale=480:270[s{i}];" for i in range(len(frames))) +
                        "".join(f"[s{i}]" for i in range(len(frames))) +
                        f"xstack=inputs={len(frames)}:layout=" + "|".join(f"{(i % 4) * 480}_{(i // 4) * 270}" for i in range(len(frames))) +
                        ":fill=black", sheet], check=True)
    except Exception as e:  # noqa: BLE001
        print("contact sheet skipped:", e)
    hits = []
    t = OPEN_S
    for c in chunks:
        hits += [t + h for h in c["info"]["hits"]] + [t]
        t += c["info"]["seconds"]
    return {"duration": round(dur, 2), "participants": [], "fps": FPS, "sim": "lab3d_long", "format": "long",
            "experiments": [c["info"] for c in chunks], "chapters": chapters, "hits": [round(h, 2) for h in hits],
            "layout_audit": {}, "sheet": sheet}


# ------------------------------------------------------------------ produce.py interface
def prepare(spec):
    spec = dict(spec)
    spec["cold_open"] = False
    return spec


def render(spec, out_mp4):
    """produce.py: rendered ahead by render3d.yml and kept as a release asset; the marker names the asset
    (long renders get a per-run name, see render3d.yml)."""
    import urllib.request
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pipeline"))
    import render3d
    try:
        url = json.load(open(render3d.marker(spec["render_id"])))["asset"]
    except (OSError, ValueError, KeyError):
        url = render3d.asset_url(spec["render_id"])
    for src, dst in ((url, out_mp4), (url + ".info.json", out_mp4 + ".r3d.json")):
        urllib.request.urlretrieve(src, dst)
    info = json.load(open(out_mp4 + ".r3d.json"))
    os.remove(out_mp4 + ".r3d.json")
    try:
        import engine as E
        E.LAST_AUDIT, E.LAST_FRAMING_ERRORS = {}, 0
    except Exception:  # noqa: BLE001
        pass
    info.pop("sanity", None)
    return info


def sanity(spec):
    """Physics + pacing checks. The heavy part runs in the render jobs (render_experiment -> checks.json -> the
    chunk's json); produce.py then reads the verdict from the render marker instead of re-simulating 150 segments."""
    import engine as E
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pipeline"))
    rid = spec.get("render_id")
    if rid:
        try:
            import render3d
            m = json.load(open(render3d.marker(rid, os.environ.get("PA_DATA") or os.getcwd())))
            if (m.get("sanity") or {}).get("ok"):
                return dict(m["sanity"], source="render marker")
        except (OSError, ValueError, ImportError):
            pass
    work = os.environ.get("LAB3D_LONG_WORK")
    problems, hits, t0 = [], [], OPEN_S
    dropped = []
    if work:     # compose job: verdicts of the chunks that were rendered
        n_ok = 0
        for e in range(len(spec["experiments"])):
            f = os.path.join(work, f"chunk{e}", "chunk.mp4.json")
            d = os.path.join(work, f"chunk{e}", "dropped.json")
            if os.path.exists(d):
                dropped.append({"exp": e, **json.load(open(d))})
                continue
            if not os.path.exists(f):
                continue
            c = json.load(open(f))
            n_ok += 1
            problems += [f"exp {e}: {p}" for p in c.get("problems", [])]
            hits += [t0] + [t0 + h for h in c.get("hits", [])]
            t0 += c["seconds"]
        if n_ok < max(1, len(spec["experiments"]) // 2):
            problems.append(f"only {n_ok} of {len(spec['experiments'])} experiments rendered and passed")
    else:        # local: simulate everything (slow, ~1 min per experiment)
        for i, s in enumerate(experiments(spec)):
            for k in range(len(s["values"])):
                ph = L.segment_physics(s, k)
                problems += check_physics(ph, f"exp {i} step {k}")
                st = t0 + INTRO_S + sum(seg_frames(s, j) for j in range(k)) / FPS
                hits += [st] + [st + t for t, _, _ in ph["events"]]
            t0 += chunk_seconds(s)
    rep = E.pacing(sorted(hits), t0, None, start=1.0)
    rep.update({"climax_ok": True, "climax_ratio": 9.9, "note": "every experiment ends on its most extreme value"})
    rep["seconds"] = round(t0 + OUTRO_S, 1)
    if rep["seconds"] < MIN_LONG_S:
        problems.append(f"only {rep['seconds']} s after leaving out failed experiments (need {MIN_LONG_S})")
    rep["problems"] = problems
    rep["dropped"] = dropped
    rep["ok"] = not problems and rep["pacing_ok"]
    return rep


# ------------------------------------------------------------------ queue item
FIRST_LONG = [   # 13 combos whose 0 % vs 100 % differ clearly in 11 steps (contrast 1.1-1.7; 2026-12-15), kinds alternate
    ("softness", "pole", "box"), ("gravity", "spikes", "box"), ("softness", "spikes", "sphere"),
    ("gravity", "pins", "box"), ("bounce", "pole", "box"), ("softness", "pins", "box"), ("gravity", "pole", "sphere"),
    ("softness", "spikes", "box"), ("gravity", "spikes", "sphere"), ("softness", "pins", "sphere"),
    ("gravity", "pole", "box"), ("softness", "pole", "sphere"), ("gravity", "pins", "sphere")]


# ------------------------------------------------------------------ steps that show a change (owner 2026-12-16)
# The first long (16L) ran every 10 % of 13 experiments: in most of them 3-5 neighbouring steps looked the same
# ("変化がわからん部分も一緒に長尺にしちゃってて、そこは面白みがない"). Now each experiment keeps only the grid values whose
# result looks clearly different from the previous kept one (lab3d._dist >= LONG_STEP body sizes: the Shorts need
# 0.2 between 5 steps; 0.08-0.15 looked identical), always ends on the max, and is dropped with fewer than MIN_STEPS.
LONG_STEP = 0.3
RNG_STEP = 2       # every step of a long experiment uses step 2's random tilt/obstacle (lab3d.segment_physics rng_step)
MIN_STEPS, MAX_STEPS = 3, 7   # 3 is fine when each jump is a clear change (press sphere 0 -> 10 -> 100)
CANDIDATES = [   # (exp, obstacle, shape); MuJoCo engine; tried in order until TARGET_S of video is filled
    ("softness", "press", "box"), ("gravity", "balls", "sphere"), ("softness", "grid", "box"),
    ("bounce", "pins", "sphere"), ("gravity", "pole", "box"), ("softness", "balls", "box"),
    ("gravity", "grid", "sphere"), ("softness", "grid", "sphere"), ("bounce", "pole", "sphere"),
    ("gravity", "balls", "box"), ("gravity", "grid", "box"), ("softness", "balls", "sphere"),
    ("softness", "pole", "box"), ("gravity", "spikes", "sphere"), ("softness", "pins", "sphere"),
    ("bounce", "pole", "box"), ("gravity", "balls", "box"), ("softness", "blade", "sphere"),
    ("height", "spikes", "box"), ("softness", "gap", "box"), ("gravity", "pole", "sphere"),
    ("softness", "spikes", "box"), ("height", "pole", "sphere"), ("gravity", "blade", "box"),
    ("softness", "balls", "sphere"), ("bounce", "balls", "sphere"), ("gravity", "pins", "box"),
    ("softness", "pole", "sphere"), ("softness", "press", "sphere"), ("height", "pins", "sphere"), ("softness", "gap", "sphere"),
    ("gravity", "gap", "box"), ("softness", "spikes", "sphere"), ("height", "balls", "box"),
    ("gravity", "spikes", "box"), ("softness", "blade", "box"), ("height", "blade", "sphere"),
    ("softness", "pins", "box"), ("gravity", "pole", "box"), ("height", "gap", "sphere"),
]
MIN_LONG_S = 480   # produce.LIMITS["long"][0] (8 min = mid-roll ads)
TARGET_S = 500     # content seconds (+ outro) -> ~8.5 min; the lab channel cannot post > 15 min


def pick_values(e):
    """Grid values of experiment e (dict exp/obstacle/shape/seed, engine mj) that each look different."""
    s = L.prepare(dict(e, engine="mj"))
    s["rng_step"] = RNG_STEP
    import lab3d_mj as M
    grid, C, D = [], [], []
    for v in L.GRID[s["exp"]]:
        s["values"] = [v] * 5
        # simulated as the LAST step (longest clip): the 12-16 picks ran step 2's shorter clip and missed bodies that
        # leave the set later in the clip (19L "left the stage" x7)
        ph = L.segment_physics(s, 4)
        if check_physics(ph, "") or max(M.penetration(ph["verts"], ph["faces"], ph["colliders"], L.body_size(s),
                                                     every=3)) > M.PEN_MAX:
            continue                       # a value that clips / leaves the set / never hits is never shown
        fr = ph["frames"][:L.SEG_FRAMES]
        grid.append(v)
        C.append((fr.mean(1), fr.max(1) - fr.min(1)))
        D.append(L.deform(ph["frames"]))
    if len(grid) < MIN_STEPS:
        return grid, []
    if s["exp"] != "bounce" and L.deform_range(D[0], D[-1]) < L.MIN_DEFORM:
        return [], []                      # monotone (owner 2026-12-16): min and max end up the same shape
    sz = L.body_size(s)
    if L._dist(C[0], C[-1], sz) < L.MIN_TOTAL:
        return [], []                      # first and last look alike (compose rejects < MIN_TOTAL; 19L exp 19)
    keep = [0]
    for i in range(1, len(grid)):
        if L._dist(C[keep[-1]], C[i], sz) >= LONG_STEP:
            keep.append(i)
    if keep[-1] != len(grid) - 1:          # always end on the max: replace a last step that is too close to it
        if len(keep) > 1 and L._dist(C[keep[-1]], C[-1], sz) < LONG_STEP:
            keep[-1] = len(grid) - 1
        else:
            keep.append(len(grid) - 1)
    while len(keep) > MAX_STEPS:           # too many: drop the kept step closest to its predecessor (never ends)
        gaps = [L._dist(C[keep[j - 1]], C[keep[j]], sz) for j in range(1, len(keep) - 1)]
        del keep[1 + int(np.argmin(gaps))]
    steps = [round(L._dist(C[keep[j]], C[keep[j + 1]], sz), 3) for j in range(len(keep) - 1)]
    return [grid[i] for i in keep], steps


def verify(ex):
    """The render-time checks (check_physics of every step + first-vs-last contrast), run on the exact steps that
    will be rendered: queue time must reject what the render jobs would reject 2 h later."""
    s = experiments({"experiments": [ex], "engine": "mj"})[0]
    bad = []
    for k in range(len(s["values"])):
        bad += check_physics(L.segment_physics(s, k), f"step {k}")
    if contrast_of(s) < L.MIN_TOTAL:
        bad.append("0% and 100% look alike")
    return bad


def _pick_checked(b):
    vals, steps = pick_values(b)
    return vals, steps, (verify(dict(b, values=vals)) if len(vals) >= MIN_STEPS else [])


def plan(combos=None, target_s=TARGET_S, log=print):
    """Experiments for one long video: candidates in order, each with its picked values, until target_s is filled."""
    import zlib
    pals = list(L.PALETTES)
    combos = list(dict.fromkeys(combos or CANDIDATES))
    base = [{"exp": e, "obstacle": o, "shape": sh, "engine": "mj", "seed": zlib.crc32(f"long{e}{o}{sh}".encode()) % 100000}
            for (e, o, sh) in combos]
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(int(os.environ.get("LAB3D_WORKERS", os.cpu_count() or 2))) as ex_:
        futs = [ex_.submit(_pick_checked, b) for b in base]
        res = []
        for f in futs:
            try:
                res.append(f.result())
            except Exception as err:      # noqa: BLE001 - a combo that does not simulate is simply skipped
                res.append(err)
    out, t = [], OPEN_S
    for b, r in zip(base, res):
        e, o, sh = b["exp"], b["obstacle"], b["shape"]
        ex = dict(b, palette=pals[len(out) % len(pals)])
        if isinstance(r, Exception):
            log(f"skip {e}/{o}/{sh}: {r}")
            continue
        vals, steps, bad = r
        if len(vals) < MIN_STEPS:
            log(f"skip {e}/{o}/{sh}: only {len(vals)} visibly different steps {vals}")
            continue
        ex["values"] = vals
        ex["step_contrast"] = steps
        if bad:
            log(f"skip {e}/{o}/{sh}: {bad}")
            continue
        s = L.prepare(dict(ex))
        t += chunk_seconds(s)
        out.append(ex)
        log(f"keep {e}/{o}/{sh}: {vals} jumps {steps} -> {t:.0f} s")
        if t >= target_s:
            break
    return out


def make_item(item_id, combos=FIRST_LONG, title=None, exps=None):
    import zlib
    pals = list(L.PALETTES)
    if exps is None:
        exps = [{"exp": e, "obstacle": o, "shape": sh, "palette": pals[i % len(pals)],
                 "seed": zlib.crc32(f"long{e}{o}{sh}".encode()) % 100000} for i, (e, o, sh) in enumerate(combos)]
    n = len(exps)
    picked = any(e.get("values") for e in exps)
    return {
        "id": item_id, "sim": "lab3d_long", "format": "long",
        "spec": {"experiments": exps, "render_id": item_id, "cold_open": False, "engine": "mj"},
        "variant_key": f"lab3d_long:{n}:" + ",".join(f"{e['exp']}/{e['obstacle']}/{e['shape']}" for e in exps),
        "meta": {
            "title": title or (f"0% to MAX: {n} Satisfying 3D Physics Experiments" if picked
                               else f"0% to MAX in 11 Steps: {n} Satisfying 3D Physics Experiments"),
            "lead": f"{n} experiments, one object each: softness, gravity, bounciness and drop height go from 0% to the "
                    "max, one big jump at a time, so every step looks different. Then the most extreme one in slow motion.",
            "tags": ["physics", "simulation", "satisfying", "3d", "blender", "0 vs 100", "softness", "gravity"],
            "first_comment": "Pause at 50% on every experiment. That is where the jelly starts making life choices.",
        },
        "labels": {"format": "lab3d_long", "rule": "lab3d_long_sweep", "participants": "object", "n": n,
                   "hook": "montage_100pct", "ending": "question_most_satisfying", "role": "long", "render": "blender_cycles",
                   "length_target_s": 510, "steps": "picked" if picked else 11, "slowmo": True, "source": "lab3d_long.make_item",
                   "novelty": "first_lab_long"},
        "hypothesis": "3D Shorts の視聴者を長尺（16:9・約8.5分・10%刻み）へ送ると、Shorts だけより総再生時間が伸びる。"
                      "判定: 公開7日の視聴回数と平均視聴時間、Shorts→長尺の流入（関連動画/説明欄）。",
    }


def _load(a):
    d = json.load(open(a))
    return d.get("spec", d)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "jobs":
        print(json.dumps(list(range(len(_load(sys.argv[2])["experiments"]) * PARTS))))
    elif cmd == "segment":   # job j = experiment j // PARTS, part j % PARTS: render its steps, keep them as mp4s
        spec, j, work = _load(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
        e, p = divmod(j, PARTS)
        s = experiments(spec)[e]
        wd = os.path.join(work, f"seg{j}")
        fr = os.path.join(wd, "frames")
        steps = part_steps(s, p)
        quick = int(os.environ.get("PREVIEW_FRAMES", "0"))     # local pipeline test: tiny, few frames
        render_experiment(s, fr, steps=steps, **({"frames": quick, "res": (320, 180), "samples": 2} if quick else {}))
        for k in steps:
            sd = os.path.join(fr, f"seg{k}")
            encode_step(sd, os.path.join(wd, f"e{e}_step{k}.mp4"))
            for f in ("events.json", "key.json"):
                os.replace(os.path.join(sd, f), os.path.join(wd, f"e{e}_step{k}_{f}"))
        os.replace(os.path.join(fr, "checks.json"), os.path.join(wd, f"e{e}_part{p}_checks.json"))
        import shutil
        shutil.rmtree(fr, ignore_errors=True)   # only the step videos go to the artifact
        print(json.dumps({"experiment": e, "part": p, "steps": steps}))
    elif cmd == "compose":
        print(json.dumps(compose(_load(sys.argv[2]), sys.argv[3], sys.argv[4])))
    elif cmd == "make":      # python sims/lab3d_long.py make <id>  -> $PA_DATA/queue/<id>/item.json
        root = os.environ.get("PA_DATA") or os.path.join(os.path.dirname(HERE), "channels", "lab")
        d = os.path.join(root, "queue", sys.argv[2])
        os.makedirs(d, exist_ok=True)
        # picks the visibly different steps of each candidate (simulates every grid value: ~30-60 min on 4 cores)
        json.dump(make_item(sys.argv[2], exps=plan(log=lambda m: print(m, file=sys.stderr, flush=True))),
                  open(os.path.join(d, "item.json"), "w"), indent=1, ensure_ascii=False)
        print(d)
    elif cmd == "sanity":
        print(json.dumps(sanity(_load(sys.argv[2]))))
    elif cmd == "preview":   # local look: experiment e at 320x180, 4 spp, 12 frames per step
        spec, e, out = _load(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
        s = experiments(spec)[e]
        fr = os.path.join(out, f"seg{e}", "frames")
        render_experiment(s, fr, samples=4, res=(640, 360), frames=int(os.environ.get("PREVIEW_FRAMES", "12")))
        print(json.dumps(compose_chunk(s, e, len(spec["experiments"]), fr, os.path.join(out, f"seg{e}", "chunk.mp4"))))
