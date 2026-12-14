"""Cold open for every Short (2026-12-11, "冒頭1秒を強くしてスワイプを減らす").

Why: every Short stalls at ~1,000-1,400 views and only 42-49 % of viewers choose to keep watching ("stayed to
watch"; ~70 % is the bar to be pushed further). Our first frame was a calm layout (small headline, small arena,
tokens just starting to move), so the swipe decision was made on the least exciting picture of the video.

What: before the normal start, ~1.2 s are added, built from THIS video's own busiest mid-video moment
(thumbs.best_moments; never the ending, never the winner, so it is an honest teaser and no spoiler):
  0.00-0.85 s  the action, punching in (zoom 1.0 -> 1.35 toward where the motion is), a huge outlined headline
               (the same hook as the thumbnail, thumbs.hook_of) popping in, an impact boom on frame 1
  0.85-1.20 s  a fast REWIND (frames played backwards, cool tint, two-triangle rewind icon, tape-zip sound)
               into the normal start: "how did it get there?" -> the viewer stays to find out.
Works for every format because it is done on the finished mp4 (no sim changes). Long-form is not touched.
The flag rule holds: frames are only scaled (never rotated/cut), the overlay is text and a neutral icon.

Measure: review.py `stayed` (viewed vs swiped) and retention at 3 s, labels.cold_open (on/off), vs the Shorts
before 2026-12-12. Disable for one item with spec.cold_open = false.
"""
import json
import math
import os
import random
import subprocess
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "sims")]

FPS = 60   # set from the input in apply()
TEASE_S = 0.85
REWIND_S = 0.35
SR = 44100


def _probe(mp4):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "json", mp4], capture_output=True,
                         check=True).stdout
    s = json.loads(out)["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    return s["width"], s["height"], round(int(a) / int(b))


def _frames(mp4, t0, n, w, h):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t0:.3f}", "-i", mp4, "-frames:v", str(n),
                          "-f", "rawvideo", "-pix_fmt", "bgra", "-"], capture_output=True, check=True,
                         timeout=300).stdout
    a = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)
    return [a[i].copy() for i in range(len(a))]


def _focus(mp4, t, w, h):
    """Centre of motion around t (0..1, 0..1), so the punch-in zooms toward the action."""
    fw, fh = 54, 96
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{max(t - 0.4, 0):.2f}", "-t", "0.9", "-i", mp4,
                          "-vf", f"fps=10,scale={fw}:{fh},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, timeout=120).stdout
    f = np.frombuffer(raw, np.uint8).reshape(-1, fh, fw).astype(np.float32)
    if len(f) < 2:
        return 0.5, 0.55
    d = np.abs(np.diff(f, axis=0)).sum(axis=0)
    d[: int(fh * 0.25)] = 0          # ignore the text band at the top (headline / HUD)
    if d.sum() <= 0:
        return 0.5, 0.55
    ys, xs = np.mgrid[0:fh, 0:fw]
    fx, fy = float((d * xs).sum() / d.sum() / fw), float((d * ys).sum() / d.sum() / fh)
    return min(max(fx, 0.3), 0.7), min(max(fy, 0.35), 0.7)


TWIST_HOLD = 2.2   # s after a twist acts (sound mark) that still show it acting (shockwave burst, items, swaps...)


def twist_marks(mp4):
    """Video times when the twist acted (engine.twist_sound -> <mp4>.twists.json), or None when not recorded."""
    f = mp4 + ".twists.json"
    try:
        return json.load(open(f)) if os.path.exists(f) else None
    except Exception:  # noqa: BLE001
        return None


def twist_windows(marks, lo, hi, state=False):
    """Stretches of [lo, hi] in which the twist is visibly acting. state=True (gravity/vortex/magnet/laser: the rule
    stays on after it switches on) -> from each mark to the next one (at most 6 s), else TWIST_HOLD after each mark."""
    out = []
    ms = sorted(marks or [])
    for i, m in enumerate(ms):
        end = m + TWIST_HOLD
        if state and i + 1 < len(ms):
            end = max(end, min(ms[i + 1], m + 6.0))
        a, b = max(lo, m + 0.15), min(hi, end)
        if b - a >= 0.6:
            out.append((a, b))
    return out


STATE_TWISTS = {"low_gravity", "heavy_end", "magnet", "vortex", "laser"}


def pick_moment(mp4, info, twists=None):
    """Busiest moment after the normal hook and well before the decisive moment (no spoiler).
    2026-12-13 (early.py, ANALYSIS): when the video has a twist, the teaser must SHOW the twist acting - the title
    and the headline promise it, and 13r ("gravity switches off") teased a moment before it switched off (16 %
    kept watching vs 40-53 %). Returns (t, twist_shown) where twist_shown is None for videos without a twist."""
    import thumbs
    dur = float(info["duration"])
    san = info.get("sanity") if isinstance(info.get("sanity"), dict) else {}
    wt = san.get("winner_t") or info.get("winner_t") or dur * 0.65
    lo, hi = 2.4, min(float(wt) - 1.5, dur * 0.7)
    if hi - lo < 1.5:
        return None, None
    marks = twist_marks(mp4) if twists else None
    if twists and marks:
        if min(marks) < 1.0 and not any(m > lo for m in marks):   # acts from the start (giant, bouncy, tiny...)
            return thumbs.best_moments(mp4, lo, hi, k=1)[0], True
        wins = twist_windows(marks, lo, hi, state=bool(set(twists) & STATE_TWISTS))
        if wins:
            best = [(thumbs.best_moments(mp4, a, b, k=1)[0], a, b) for a, b in wins[:3]]
            # busiest of the first windows: an early one keeps the tease short of the ending
            return best[0][0] if len(best) == 1 else max(best, key=lambda x: x[2] - x[1])[0], True
        return thumbs.best_moments(mp4, lo, hi, k=1)[0], False
    if twists:   # no marks (old render / sim without twist_sound): unknown
        return thumbs.best_moments(mp4, lo, hi, k=1)[0], None
    return thumbs.best_moments(mp4, lo, hi, k=1)[0], None


# ------------------------------------------------------------------ event teaser (owner 2026-12-14)
# "肝心の見所があんまりわからん。爆弾がわたるとか剣があたるのがしっかりわかる場面に。脱落の瞬間とか。気にならしてみたくさせたい"
# The sims record what happens where (engine.moment -> <mp4>.moments.json: knockouts, bomb passes, sword hits, rescues,
# escapes). The teaser is built around ONE such moment: a target ring closes in on the spot, then the impact plays
# in slow motion with a flash, zoomed toward it, then the rewind. Never the winning moment (sims don't record it).
LEAD_S = 0.35          # real-time run-up before the moment
SLOW_REAL = 0.25       # this much of the action around the moment ...
SLOW_K = 0.45          # ... played at 0.45x
PRE_IMPACT = 0.05      # the slow motion starts just before the moment itself


def load_moments(mp4):
    f = mp4 + ".moments.json"
    try:
        return json.load(open(f)) if os.path.exists(f) else None
    except Exception:  # noqa: BLE001
        return None


def pick_event(moments, lo, hi, windows=None):
    """Best single moment in [lo, hi]: its own weight (KO > rescue > close call > escape > pass > hit) plus a bonus
    for action around it (busy = more to see), plus a big bonus inside a twist window (the teaser shows the twist)."""
    cands = [m for m in (moments or []) if lo <= m["t"] <= hi]
    if not cands:
        return None
    def score(m):
        near = sum(o["w"] for o in moments if o is not m and abs(o["t"] - m["t"]) <= 0.8)
        tw = 2.5 if windows and any(a <= m["t"] <= b for a, b in windows) else 0.0
        edge = 0.0 if 0.12 <= m["x"] <= 0.88 and 0.22 <= m["y"] <= 0.85 else -1.0   # hard to see at the edge
        return m["w"] + 0.25 * min(near, 6.0) + tw + edge
    return max(cands, key=score)


def _draw_event(frames, w, h, ev, headline, kicker):
    """frames: real frames from (t_ev - LEAD_S - pre) at FPS; the first `pre` frames only feed the rewind."""
    import cairo
    import thumbs
    nl = round(LEAD_S * FPS)
    ns_real = round(SLOW_REAL * FPS)
    ns = round(ns_real / SLOW_K)
    nr = round(REWIND_S * FPS)
    pre = len(frames) - nl - ns_real
    lead = frames[pre:pre + nl]
    slow_src = frames[pre + nl - round(PRE_IMPACT * FPS):pre + nl - round(PRE_IMPACT * FPS) + ns_real]
    tease_all = frames[:pre + nl + ns_real]
    back = tease_all[::-1][:: max(1, len(tease_all) // nr)][:nr]
    ex, ey = ev["x"] * w, ev["y"] * h
    impact = nl + round(PRE_IMPACT / SLOW_K * FPS)   # output frame index where the moment happens
    out = []
    total = nl + ns + nr
    for i in range(total):
        rew = i >= nl + ns
        if rew:
            src = back[i - nl - ns]
        elif i < nl:
            src = lead[min(i, len(lead) - 1)]
        else:
            src = slow_src[min(int((i - nl) * SLOW_K), len(slow_src) - 1)]
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        img = cairo.ImageSurface.create_for_data(memoryview(np.ascontiguousarray(src)), cairo.FORMAT_RGB24, w, h)
        c = cairo.Context(surf)
        if rew:
            z = 1.5 - 0.45 * _ease((i - nl - ns) / nr)
        elif i < nl:
            z = 1.08 + 0.17 * _ease(i / nl)
        else:
            z = 1.25 + 0.25 * _ease((i - nl) / max(ns * 0.5, 1))
        mx, my = w / (2 * z) + 16, h / (2 * z) + 16
        cx, cy = min(max(ex, mx), w - mx), min(max(ey, my), h - my)
        c.translate(w / 2, h / 2)
        c.scale(z, z)
        c.translate(-cx, -cy)
        if i < 4 or impact <= i < impact + 4:   # shake on the boom and on the impact
            c.translate(12 * (1 if i % 2 == 0 else -1), 0)
        c.set_source_surface(img, 0, 0)
        c.paint()
        # the event spot in screen coordinates
        sx, sy = c.user_to_device(ex, ey)
        c.identity_matrix()
        if rew:
            c.set_source_rgba(0.25, 0.45, 1.0, 0.22)
            c.paint()
            c.set_source_rgba(1, 1, 1, 0.06)
            for y in range((i * 5) % 12, h, 12):
                c.rectangle(0, y, w, 3)
            c.fill()
            s_, x0, y0 = 70, w / 2 - 70, h * 0.52
            c.set_source_rgba(1, 1, 1, 0.9)
            for dx in (0, s_):
                c.move_to(x0 + dx + s_, y0 - s_ / 2)
                c.line_to(x0 + dx, y0)
                c.line_to(x0 + dx + s_, y0 + s_ / 2)
                c.close_path()
            c.fill()
            if i >= total - 5:
                c.set_source_rgba(1, 1, 1, 0.3 + 0.12 * (i - (total - 5)))
                c.paint()
        else:
            if i >= nl:   # slow motion: darker edges so the eye stays on the spot
                g = cairo.RadialGradient(sx, sy, 140, sx, sy, max(w, h) * 0.8)
                g.add_color_stop_rgba(0, 0, 0, 0, 0)
                g.add_color_stop_rgba(1, 0, 0, 0, 0.55)
                c.set_source(g)
                c.paint()
            if i < impact:   # target ring closing in on the spot: "watch THIS"
                k = i / max(impact, 1)
                rr = 300 - 190 * _ease(k)
                c.set_source_rgba(1, 0.92, 0.3, 0.35 + 0.6 * k)
                c.set_line_width(10)
                c.arc(sx, sy, rr, 0, 2 * math.pi)
                c.stroke()
                for a in range(4):   # four ticks pointing in
                    an = a * math.pi / 2 + math.pi / 4
                    c.move_to(sx + math.cos(an) * (rr + 14), sy + math.sin(an) * (rr + 14))
                    c.line_to(sx + math.cos(an) * (rr + 60), sy + math.sin(an) * (rr + 60))
                c.stroke()
            elif i < impact + 16:   # impact: flash + expanding ring
                k = (i - impact) / 16
                c.set_source_rgba(1, 1, 1, 0.75 * (1 - k))
                c.set_line_width(14 * (1 - k) + 2)
                c.arc(sx, sy, 110 + 260 * _ease(k), 0, 2 * math.pi)
                c.stroke()
                if i < impact + 3:
                    c.set_source_rgba(1, 1, 1, 0.35 - 0.1 * (i - impact))
                    c.paint()
            g = cairo.LinearGradient(0, 0, 0, h * 0.27)   # dark top band: the headline pops, HUD text hides
            g.add_color_stop_rgba(0, 0, 0, 0, 0.97)
            g.add_color_stop_rgba(0.75, 0, 0, 0, 0.93)
            g.add_color_stop_rgba(1, 0, 0, 0, 0)
            c.set_source(g)
            c.rectangle(0, 0, w, h * 0.27)
            c.fill()
            pop = 1.0 - 0.04 * abs(math.sin(i * 14 / FPS))
            thumbs._outlined(c, headline, w / 2, h * 0.135, 128 * pop, max_w=w * 0.92 * pop)
            if kicker:
                c.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                c.set_font_size(40)
                thumbs._pill(c, kicker, w / 2 - (c.text_extents(kicker).width + 40) / 2, h * 0.17, 40)
            if 1 <= i <= 4:
                c.set_source_rgba(1, 1, 1, 0.45 - 0.1 * i)
                c.paint()
        surf.flush()
        out.append(bytes(surf.get_data()))
    return out, impact


def _audio_event(mp4, t_ev, n_out_frames, impact_frame, out_wav):
    """Real sound for the run-up, the moment's sound slowed down (pitch drops = slow motion), boom + impact hit."""
    n = int(n_out_frames / FPS * SR)
    t_lead0 = t_ev - LEAD_S
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{max(t_lead0, 0):.3f}", "-t",
                          f"{LEAD_S + SLOW_REAL:.3f}", "-i", mp4, "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    orig = np.frombuffer(raw, np.int16).astype(np.float64) / 32768
    mix = np.zeros(n)
    kl = min(len(orig), int(LEAD_S * SR))
    mix[:kl] += orig[:kl] * 0.8
    seg = orig[int((LEAD_S - PRE_IMPACT) * SR):int((LEAD_S - PRE_IMPACT + SLOW_REAL) * SR)]
    if len(seg) > 10:
        ls = int(len(seg) / SLOW_K)
        st = np.interp(np.linspace(0, len(seg) - 1, ls), np.arange(len(seg)), seg)
        a0 = kl
        e = min(n, a0 + ls)
        mix[a0:e] += st[: e - a0] * 0.8
    tt = np.arange(n) / SR
    mix += _sfx(n)   # boom on frame 1 + rewind zip at the end
    ki = int(impact_frame / FPS * SR)
    if ki < n:   # low impact thump on the moment itself
        ti = tt[ki:] - tt[ki]
        mix[ki:] += np.sin(2 * np.pi * (70 - 25 * ti) * ti) * np.exp(-ti * 6) * 0.8
    mix = np.clip(mix / max(1.0, np.abs(mix).max() / 0.95), -1, 1)
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((mix * 32767).astype(np.int16).tobytes())


def _ease(x):
    return 1 - (1 - min(max(x, 0.0), 1.0)) ** 3


def _draw(frames, w, h, focus, headline, kicker):
    import cairo
    import thumbs
    out = []
    nt, nr = round(TEASE_S * FPS), round(REWIND_S * FPS)
    tease = frames[-nt:]
    # rewind: the teaser plus the moment before it, backwards and fast
    back = frames[::-1][:: max(1, len(frames) // nr)][:nr]
    for i in range(nt + nr):
        rew = i >= nt
        src = back[i - nt] if rew else tease[min(i, len(tease) - 1)]
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        img = cairo.ImageSurface.create_for_data(memoryview(np.ascontiguousarray(src)), cairo.FORMAT_RGB24, w, h)
        c = cairo.Context(surf)
        z = 1.06 + 0.3 * _ease(i / nt) if not rew else 1.36 - 0.3 * _ease((i - nt) / nr)
        mx, my = w / (2 * z) + 16, h / (2 * z) + 16   # keep the zoomed view inside the picture (no black edges)
        cx, cy = min(max(focus[0] * w, mx), w - mx), min(max(focus[1] * h, my), h - my)
        c.translate(w / 2, h / 2)
        c.scale(z, z)
        c.translate(-cx, -cy)
        if i < 4:   # first frames: a tiny shake with the boom
            c.translate(14 * (1 if i % 2 == 0 else -1), 0)
        c.set_source_surface(img, 0, 0)
        c.paint()
        c.identity_matrix()
        if rew:   # cool tint + scan lines + rewind icon
            c.set_source_rgba(0.25, 0.45, 1.0, 0.22)
            c.paint()
            c.set_source_rgba(1, 1, 1, 0.06)
            for y in range((i * 5) % 12, h, 12):
                c.rectangle(0, y, w, 3)
            c.fill()
            s, x0, y0 = 70, w / 2 - 70, h * 0.52
            c.set_source_rgba(1, 1, 1, 0.9)
            for dx in (0, s):
                c.move_to(x0 + dx + s, y0 - s / 2)
                c.line_to(x0 + dx, y0)
                c.line_to(x0 + dx + s, y0 + s / 2)
                c.close_path()
            c.fill()
            if i >= nt + nr - 5:   # white flash into the real start
                c.set_source_rgba(1, 1, 1, 0.3 + 0.12 * (i - (nt + nr - 5)))
                c.paint()
        else:
            g = cairo.LinearGradient(0, 0, 0, h * 0.27)   # dark top band: the headline pops, HUD text hides
            g.add_color_stop_rgba(0, 0, 0, 0, 0.97)   # 2026-12-13: at 0.7-0.85 the video's own title showed
            g.add_color_stop_rgba(0.75, 0, 0, 0, 0.93)  # through behind the headline (double text)
            g.add_color_stop_rgba(1, 0, 0, 0, 0)
            c.set_source(g)
            c.rectangle(0, 0, w, h * 0.27)
            c.fill()
            pop = 1.0 - 0.04 * abs(math.sin(i * 14 / FPS))   # readable at full size from frame 1, then throbs
            thumbs._outlined(c, headline, w / 2, h * 0.135, 128 * pop, max_w=w * 0.92 * pop)
            if kicker:
                c.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                c.set_font_size(40)
                thumbs._pill(c, kicker, w / 2 - (c.text_extents(kicker).width + 40) / 2, h * 0.17, 40)
            if 1 <= i <= 4:   # impact flash right after frame 1 (frame 1 itself stays clean: it is the feed preview)
                c.set_source_rgba(1, 1, 1, 0.45 - 0.1 * i)
                c.paint()
        surf.flush()
        out.append(bytes(surf.get_data()))
    return out


def _sfx(n_samples, rewind_at=None):
    t = np.arange(n_samples) / SR
    a = np.zeros(n_samples)
    # boom: low sine sweep + noise click on frame 1
    b = np.sin(2 * np.pi * (90 - 40 * t) * t) * np.exp(-t * 7) * 0.9
    b += np.random.default_rng(1).normal(0, 1, n_samples) * np.exp(-t * 45) * 0.35
    a += b
    # rewind zip: rising chirp with tremolo over the rewind part
    r0 = int((n_samples - REWIND_S * SR) if rewind_at is None else rewind_at * SR)
    tr = t[r0:] - t[r0] if r0 < n_samples else t[:0]
    if len(tr):
        f = 300 + 2400 * (tr / REWIND_S) ** 2
        zip_ = np.sin(2 * np.pi * np.cumsum(f) / SR) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 38 * tr)))
        a[r0:] += zip_ * 0.28
    return a


def _audio(mp4, t0, out_wav):
    n = int((TEASE_S + REWIND_S) * SR)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t0:.3f}", "-t", f"{TEASE_S:.3f}", "-i", mp4,
                          "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True,
                         check=True).stdout
    orig = np.frombuffer(raw, np.int16).astype(np.float64) / 32768
    mix = np.zeros(n)
    k = min(len(orig), int(TEASE_S * SR))
    mix[:k] += orig[:k] * 0.8
    if k > 2000:   # fade the game sound out into the rewind
        mix[k - 2000:k] *= np.linspace(1, 0, 2000)
    mix += _sfx(n)
    mix = np.clip(mix / max(1.0, np.abs(mix).max() / 0.95), -1, 1)
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((mix * 32767).astype(np.int16).tobytes())


def apply(mp4, info, item, max_seconds=59):
    """Prepend the cold open to mp4 in place. Returns a dict for info["cold_open"], or None when skipped."""
    spec = item.get("spec") or {}
    if item.get("format") == "long" or spec.get("cold_open") is False:
        return None
    add = max(TEASE_S, LEAD_S + SLOW_REAL / SLOW_K) + REWIND_S
    if float(info["duration"]) + add > max_seconds:
        return None
    twists = [k for k in (spec.get("twists") or []) if k]
    ev, shown = pick_event_for(mp4, info, twists)
    t = None
    if ev is None:
        t, shown = pick_moment(mp4, info, twists)
        if t is None:
            return None
    import thumbs
    headline, kicker, source = thumbs.hook_of(item, info, random.Random(str(item.get("id"))))
    if source == "twist" and shown is False:   # never promise a twist the teaser does not show
        headline, kicker, source = thumbs.hook_of(dict(item, spec=dict(spec, twists=[])),
                                                  dict(info, spec=dict(info.get("spec") or {}, twists=[])),
                                                  random.Random(str(item.get("id"))))
    global FPS
    w, h, FPS = _probe(mp4)
    if ev is not None:
        return _apply_event(mp4, info, ev, headline, kicker, source, shown)
    t0 = max(0.0, t - TEASE_S / 2)
    pre = min(t0, 0.7)   # the rewind runs back past the teaser's start
    frames = _frames(mp4, t0 - pre, round((TEASE_S + pre) * FPS), w, h)
    pics = _draw(frames, w, h, _focus(mp4, t, w, h), headline, kicker)
    base = mp4 + ".co"
    wav, vid, out = base + ".wav", base + ".v.mp4", base + ".mp4"
    _audio(mp4, t0, wav)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s",
                           f"{w}x{h}", "-r", str(FPS), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
                           "-ac", "2", "-shortest", vid], stdin=subprocess.PIPE)
    for p in pics:
        ff.stdin.write(p)
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("cold open encode failed")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", vid, "-i", mp4, "-filter_complex",
                    "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-r", str(FPS), out],
                   check=True, timeout=900)
    os.replace(out, mp4)
    for f in (wav, vid):
        if os.path.exists(f):
            os.remove(f)
    secs = round(len(pics) / FPS, 2)
    info["duration"] = round(float(info["duration"]) + secs, 2)
    return {"seconds": secs, "from": round(t, 2), "headline": headline, "source": source, "twist_shown": shown}


def pick_event_for(mp4, info, twists):
    """(moment, twist_shown) from <mp4>.moments.json, or (None, None) when the sim recorded none in range."""
    moments = load_moments(mp4)
    if not moments:
        return None, None
    dur = float(info["duration"])
    san = info.get("sanity") if isinstance(info.get("sanity"), dict) else {}
    wt = san.get("winner_t") or info.get("winner_t") or dur * 0.65
    lo, hi = max(2.4, LEAD_S + 0.8), min(float(wt) - 1.2, dur * 0.75)
    marks = twist_marks(mp4) if twists else None
    wins = None
    if twists and marks:
        if min(marks) < 1.0 and not any(m > lo for m in marks):   # acts all video long (giant, bouncy, tiny...)
            wins = [(lo, hi)]
        else:
            wins = twist_windows(marks, lo, hi, state=bool(set(twists) & STATE_TWISTS))
    ev = pick_event(moments, lo, hi, wins)
    if ev is None:
        return None, None
    shown = (any(a <= ev["t"] <= b for a, b in wins) if wins is not None else False) if twists and marks else None
    return ev, shown


def _apply_event(mp4, info, ev, headline, kicker, source, shown):
    t_ev = float(ev["t"])
    pre = min(max(t_ev - LEAD_S, 0.0), 0.6)   # extra frames before the run-up feed the rewind
    t0 = t_ev - LEAD_S - pre
    w, h, _ = _probe(mp4)
    frames = _frames(mp4, t0, round((pre + LEAD_S + SLOW_REAL) * FPS), w, h)
    pics, impact = _draw_event(frames, w, h, ev, headline, kicker)
    base = mp4 + ".co"
    wav, vid, out = base + ".wav", base + ".v.mp4", base + ".mp4"
    _audio_event(mp4, t_ev, len(pics), impact, wav)
    _encode_and_join(mp4, pics, w, h, wav, vid, out)
    secs = round(len(pics) / FPS, 2)
    info["duration"] = round(float(info["duration"]) + secs, 2)
    return {"seconds": secs, "from": round(t_ev, 2), "headline": headline, "source": source, "twist_shown": shown,
            "moment": ev.get("kind"), "slow_motion": True}


def _encode_and_join(mp4, pics, w, h, wav, vid, out):
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s",
                           f"{w}x{h}", "-r", str(FPS), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
                           "-ac", "2", "-shortest", vid], stdin=subprocess.PIPE)
    for p in pics:
        ff.stdin.write(p)
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("cold open encode failed")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", vid, "-i", mp4, "-filter_complex",
                    "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-r", str(FPS), out],
                   check=True, timeout=900)
    os.replace(out, mp4)
    for f in (wav, vid):
        if os.path.exists(f):
            os.remove(f)


if __name__ == "__main__":   # python pipeline/coldopen.py in.mp4 info.json [item.json] -> in.mp4 changed in place
    mp4, info_f = sys.argv[1], sys.argv[2]
    info = json.load(open(info_f))
    item = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else {"sim": "", "spec": info.get("spec", {})}
    print(apply(mp4, info, item))
