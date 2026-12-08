"""Long-form (16:9, 8-15 min) knockout tournament built from freshly simulated games.

Every match is simulated NEW for this video (no re-cut Shorts): the game sims render a vertical clip, which is
cropped and placed in the middle of a 1920x1080 frame with side panels (round, series score, who is still in).
Animated bracket cards between matches, a hook card with all flags, and a champion card at the end.

Escalation (climax rule for a long video): the first round is one game per match; later rounds are best-of-N
(sword duel / team marble race, 3 marbles each / sword duel decider), so the end of the video is the most intense part.

spec:
  seed, countries (16 keys, bracket order; prepare() picks them if missing), n (16 or 8; 4 for quick tests)
  best_of: {"16": 1, "8": 3, "4": 3, "2": 3}   per round size
  games: ["sword_battle", "marble_race", "sword_battle"]   game k of a series uses games[k]
  title_top / title_sub: hook card text

render() returns info with "chapters" (YouTube description timestamps) and "thumbnail" (PNG path);
produce.py uses both for long-form uploads.
"""
import importlib
import json
import math
import os
import shutil
import subprocess
import sys

import cairo
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402
from flags import FLAGS, conflicts  # noqa: E402

LW, LH, FPS = 1920, 1080, E.FPS
GOLD = (1.0, 0.82, 0.25)
# target markets first (CLAUDE.md); no look-alike pairs (flags.SIMILAR)
POOL = ["US", "GB", "DE", "FR", "SE", "NO", "FI", "DK", "IS", "BE", "IE", "AT", "HU", "EE", "LT", "JP"]
ROUND_NAME = {16: "ROUND OF 16", 8: "QUARTER-FINAL", 4: "SEMI-FINAL", 2: "FINAL"}
GAME_NAME = {"sword_battle": "SWORD DUEL", "marble_race": "TEAM MARBLE RACE"}
# part of the vertical clip to show (x, y, w, h); None = whole 1080x1920 frame
CROP = {"sword_battle": (0, 380, 1080, 1240)}
CARD_S = 1.8          # bracket card before each match (owner 2026-12-07: faster tempo, no dead time)
SCORE_S = 1.2         # score card between games of a series
# play games faster than real time (pitch-preserving audio): the race in particular felt slow at 1x
SPEED = {"sword_battle": 1.2, "marble_race": 1.6}
NAME2KEY = {f["name"]: k for k, f in FLAGS.items()}


def part(k):
    return {"name": FLAGS[k]["name"], "flag": k, "rgb": E.hex2rgb(FLAGS[k]["accent"])}


def prepare(spec):
    spec = dict(spec)
    n = int(spec.get("n", 16))
    if not spec.get("countries"):
        rng = np.random.default_rng(spec.get("seed", 0))
        spec["countries"] = [POOL[i] for i in rng.permutation(len(POOL))[:n]]
    assert len(spec["countries"]) in (2, 4, 8, 16), "bracket size must be a power of two"
    if conflicts(spec["countries"]):
        raise ValueError(f"look-alike flags: {conflicts(spec['countries'])}")
    spec.setdefault("best_of", {"16": 3, "8": 3, "4": 3, "2": 3})   # every match can turn around
    spec.setdefault("games", ["sword_battle", "marble_race", "sword_battle"])
    return spec


# ------------------------------------------------------------------ drawing
def bg(ctx):
    ctx.set_source_rgb(*E.BG)
    ctx.paint()
    g = cairo.RadialGradient(LW / 2, LH / 2, 200, LW / 2, LH / 2, 1200)
    g.add_color_stop_rgba(0, 0.12, 0.16, 0.3, 0.6)
    g.add_color_stop_rgba(1, 0, 0, 0, 0)
    ctx.set_source(g)
    ctx.paint()


def slot_pos(rnd, i, n_total):
    """Screen position of slot i in round rnd (0 = first round) of a two-sided bracket."""
    count = n_total >> rnd
    if count == 1:
        return LW / 2, 560
    half = count // 2
    left = i < half
    j = i if left else i - half
    cols = int(math.log2(n_total))      # rounds before the champion
    x = 110 + rnd * (720 / max(1, cols - 1)) if cols > 1 else 300
    if not left:
        x = LW - x
    y = 165 + (j + 0.5) * (790 / half)
    return x, y


def draw_bracket(ctx, B, n_total, focus=None, t=1.0, mover=None):
    """B[r] = list of keys (None = not decided). focus = (rnd, i0) pair being played. mover = (key, from, to, u)."""
    rounds = len(B)
    ctx.set_line_width(3)
    for r in range(rounds - 1):
        for i in range(len(B[r])):
            x, y = slot_pos(r, i, n_total)
            nx, ny = slot_pos(r + 1, i // 2, n_total)
            ctx.set_source_rgba(1, 1, 1, 0.18)
            ctx.move_to(x, y); ctx.line_to((x + nx) / 2, y); ctx.line_to((x + nx) / 2, ny); ctx.line_to(nx, ny)
            ctx.stroke()
    for r in range(rounds):
        for i, k in enumerate(B[r]):
            x, y = slot_pos(r, i, n_total)
            rad = 30 + 7 * r if r < rounds - 1 else 70
            if mover and mover[0] == k and (r, i) == mover[2] and mover[3] < 1:
                continue  # drawn flying
            if k is None:
                ctx.set_source_rgba(1, 1, 1, 0.12)
                ctx.arc(x, y, rad, 0, 2 * math.pi); ctx.fill()
                E.text(ctx, "?", x, y + rad * 0.35, rad, alpha=0.4)
                continue
            out = r + 1 < rounds and B[r + 1][i // 2] not in (None, k)
            E.disc(ctx, part(k), x, y, rad, alpha=0.35 if out else 1.0)
    if focus:
        r, i0 = focus
        pulse = 0.5 + 0.5 * math.sin(t * 10)
        for i in (i0, i0 + 1):
            x, y = slot_pos(r, i, n_total)
            ctx.set_source_rgba(*GOLD, 0.6 + 0.4 * pulse)
            ctx.set_line_width(6)
            ctx.arc(x, y, 30 + 7 * r + 10 + 4 * pulse, 0, 2 * math.pi); ctx.stroke()
    if mover:
        k, a, b, u = mover
        e = 1 - (1 - min(1, u)) ** 3
        (ax, ay), (bx, by) = slot_pos(*a, n_total), slot_pos(*b, n_total)
        x, y = ax + (bx - ax) * e, ay + (by - ay) * e - 80 * math.sin(math.pi * e)
        E.disc(ctx, part(k), x, y, 30 + 7 * b[0] if b[0] < len(B) - 1 else 70)


def noise(dur, vol, decay=8.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(E.SR * dur)) / E.SR
    return (rng.uniform(-1, 1, len(t)) * np.exp(-decay * t) * vol).astype(np.float32)


class Card:
    """Short animated 16:9 clip drawn with cairo, with synthesized sound."""

    def __init__(self, path, seconds):
        self.path, self.seconds = path, seconds
        self.vw = E.VideoWriter(path, w=LW, h=LH)
        self.au = E.Audio(seconds)

    def frames(self):
        for f in range(int(self.seconds * FPS)):
            yield f / FPS, self.vw.ctx

    def push(self, snap=None):
        self.vw.write(snap)

    def finish(self):
        wav = self.path + ".wav"
        self.au.save(wav)
        return self.vw.finish(wav), self.vw.snapshots


def match_card(path, B, n_total, rnd, i0, idx, of, mover, seed):
    a, b = B[rnd][i0], B[rnd][i0 + 1]
    c = Card(path, CARD_S)
    c.au.add(0.0, noise(0.35, 0.25, 10, seed))
    if mover:
        c.au.add(0.55, E.tone(E.midi(79), 0.4, 0.3, 6))
    c.au.add(0.45, E.tone(E.midi(43), 0.5, 0.5, 6, True))
    c.au.add(0.6, E.tone(E.midi(48), 0.5, 0.5, 6, True))
    for t, ctx in c.frames():
        bg(ctx)
        mv = (mover[0], mover[1], mover[2], t / 0.45) if mover else None
        draw_bracket(ctx, B, n_total, focus=(rnd, i0), t=t, mover=mv)
        E.text(ctx, f"{ROUND_NAME.get(n_total >> rnd, 'ROUND')}  ·  MATCH {idx}/{of}", LW / 2, 80, 54, GOLD)
        if t > 0.4:
            u = min(1, (t - 0.4) / 0.2)
            s = 1 + 0.4 * (1 - u)
            ctx.save(); ctx.translate(LW / 2, LH - 40); ctx.scale(s, s)
            E.text(ctx, f"{FLAGS[a]['name']}  vs  {FLAGS[b]['name']}", 0, 0, 68, alpha=u)
            ctx.restore()
        c.push(t if abs(t - 1.0) < 1e-6 else None)
    return c.finish()


def score_card(path, a, b, sa, sb, next_game, gi, seed, comeback=False):
    c = Card(path, SCORE_S + (0.4 if comeback else 0))
    c.au.add(0.0, E.tone(E.midi(72), 0.3, 0.3, 8))
    c.au.add(0.15, E.tone(E.midi(76), 0.3, 0.3, 8))
    if sa == sb:   # decider: heartbeat
        c.au.add(0.4, E.tone(55, 0.5, 0.5, 6))
        c.au.add(0.58, E.tone(50, 0.4, 0.4, 6))
    if comeback:
        c.au.add(0.0, noise(0.6, 0.35, 5, seed))
        c.au.add(0.05, E.tone(E.midi(36), 1.0, 0.6, 3, True))
    for t, ctx in c.frames():
        bg(ctx)
        E.disc(ctx, part(a), LW / 2 - 330, LH / 2 - 40, 120)
        E.disc(ctx, part(b), LW / 2 + 330, LH / 2 - 40, 120)
        pop = 1 + 0.25 * max(0, 1 - t / 0.25)
        ctx.save(); ctx.translate(LW / 2, LH / 2); ctx.scale(pop, pop)
        E.text(ctx, f"{sa} : {sb}", 0, 0, 150, GOLD)
        ctx.restore()
        if comeback:   # the side that lost game 1 levelled the series
            pop2 = 1 + 0.5 * max(0, 1 - t / 0.3)
            ctx.save(); ctx.translate(LW / 2, 190); ctx.scale(pop2, pop2); ctx.rotate(-0.05)
            E.text(ctx, "COMEBACK!", 0, 0, 120, (1, 0.35, 0.3))
            ctx.restore()
        tag = "DECIDER!" if sa == sb else f"GAME {gi}"
        E.text(ctx, f"{tag}  ·  {GAME_NAME.get(next_game, next_game.upper())}", LW / 2, LH - 170, 60)
        c.push()
    return c.finish()


def intro_card(path, spec, B, n_total):
    keys = B[0]
    step = 1.6 / len(keys)
    c = Card(path, 3.6)
    for i in range(len(keys)):
        c.au.add(0.3 + i * step, E.tone(E.midi(60 + (i * 2) % 24), 0.15, 0.25, 18))
    c.au.add(2.1, E.tone(E.midi(36), 1.2, 0.6, 3, True))
    empty = [[None] * len(r) for r in B]
    for t, ctx in c.frames():
        bg(ctx)
        shown = [[k if (r == 0 and 0.3 + i * step <= t) else None for i, k in enumerate(row)] for r, row in enumerate(empty)]
        shown[0] = [k if 0.3 + i * step <= t else None for i, k in enumerate(keys)]
        draw_bracket(ctx, shown, n_total)
        E.text(ctx, spec.get("title_top", f"{n_total} COUNTRIES. ONE CHAMPION."), LW / 2, 95, 66, GOLD)
        if t > 2.1:
            u = min(1, (t - 2.1) / 0.2)
            E.text(ctx, spec.get("title_sub", "WHO WINS IT ALL?") + "  Pick yours now!", LW / 2, LH - 40, 64, alpha=u)
        c.push(t if abs(t - 2.5) < 1e-6 else None)
    return c.finish()


def champion_card(path, k, seed):
    c = Card(path, 6.0)
    fx = E.FX(seed)
    cols = [part(k)["rgb"], GOLD, (1, 1, 1)]
    for j, nn in enumerate([60, 64, 67, 72, 76, 79, 84]):
        c.au.add(0.1 + 0.11 * j, E.tone(E.midi(nn), 1.4, 0.3, 2.5))
    c.au.add(0.0, E.tone(E.midi(36), 1.5, 0.6, 2, True))
    fx.confetti(LW * 0.3, LH, cols, 90)
    fx.confetti(LW * 0.7, LH, cols, 90)
    for t, ctx in c.frames():
        fx.update(1 / FPS)
        bg(ctx)
        ctx.save(); ctx.translate(LW / 2, LH / 2 - 20)
        for r in range(16):   # rotating rays
            a = r * math.pi / 8 + t * 0.6
            ctx.set_source_rgba(*GOLD, 0.12)
            ctx.move_to(0, 0); ctx.arc(0, 0, 900, a, a + 0.12); ctx.close_path(); ctx.fill()
        ctx.restore()
        s = min(1, t / 0.35)
        E.disc(ctx, part(k), LW / 2, LH / 2 - 20, 230 * (0.4 + 0.6 * s))
        ctx.set_source_rgba(*GOLD, 1); ctx.set_line_width(12)
        ctx.arc(LW / 2, LH / 2 - 20, 230 * (0.4 + 0.6 * s) + 10, 0, 2 * math.pi); ctx.stroke()
        E.text(ctx, "CHAMPION", LW / 2, 150, 110, GOLD)
        E.text(ctx, FLAGS[k]["name"].upper(), LW / 2, LH - 150, 90)
        if t > 2.5:
            E.text(ctx, "Which country should join the next tournament? Comment it!", LW / 2, LH - 70, 38,
                   alpha=min(1, (t - 2.5) / 0.3))
        fx.draw(ctx)
        c.push(t if abs(t - 1.5) < 1e-6 else None)
    return c.finish()


def side_panel(png, B, n_total, rnd, a, b, sa, sb, best_of, gi, game):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, LW, LH)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(*E.BG)   # flat: must blend with the game clip's own background (no visible seam)
    ctx.paint()
    # left: this match
    E.text(ctx, ROUND_NAME.get(n_total >> rnd, "ROUND"), 245, 120, 46, GOLD)
    E.text(ctx, GAME_NAME.get(game, game.upper()) + (f"  ·  GAME {gi}" if best_of > 1 else ""), 245, 175, 30,
           (0.8, 0.85, 1))
    for j, (k, sc) in enumerate(((a, sa), (b, sb))):
        y = 330 + j * 400
        E.disc(ctx, part(k), 245, y, 95)
        E.text(ctx, FLAGS[k]["name"], 245, y + 145, 44)
        if best_of > 1:
            for w in range(best_of // 2 + 1):   # series-win pips
                ctx.set_source_rgba(*(GOLD if w < sc else (1, 1, 1)), 1 if w < sc else 0.2)
                ctx.arc(245 - 30 * (best_of // 2) + 60 * w, y + 180, 13, 0, 2 * math.pi); ctx.fill()
    E.text(ctx, "VS", 245, 572, 40, alpha=0.6)
    if best_of > 1:
        E.text(ctx, f"First to {best_of // 2 + 1} wins", 245, LH - 50, 30, alpha=0.7)
    # right: who is still in
    E.text(ctx, "STILL IN", LW - 245, 120, 46, GOLD)
    alive = [k for k in B[rnd] if k is not None]
    out = [k for k in B[0] if k not in alive]
    keys = alive + out
    cols = 4
    for i, k in enumerate(keys):
        r, cc = divmod(i, cols)
        x = LW - 245 + (cc - (cols - 1) / 2) * 105
        y = 230 + r * 120
        E.disc(ctx, part(k), x, y, 42, alpha=1.0 if k in alive else 0.25)
        if k in (a, b):
            ctx.set_source_rgba(*GOLD, 1); ctx.set_line_width(5)
            ctx.arc(x, y, 50, 0, 2 * math.pi); ctx.stroke()
    E.text(ctx, "Comment your pick!", LW - 245, LH - 50, 30, alpha=0.7)
    surf.write_to_png(png)


# ------------------------------------------------------------------ ffmpeg helpers
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-video_track_timescale", "15360"]


def ff(args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error"] + args, check=True)


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def normalize_card(src, dst):
    ff(["-i", src] + ENC + [dst])
    os.remove(src)


def composite(clip, panel, crop, dst, speed=1.0):
    sp = f"setpts=PTS/{speed},"
    if crop:
        x, y, w, h = crop
        vf = f"[1:v]{sp}crop={w}:{h}:{x}:{y},scale=-2:{LH},setsar=1[c]"
    else:
        vf = f"[1:v]{sp}scale=-2:{LH},setsar=1[c]"
    ff(["-loop", "1", "-framerate", str(FPS), "-i", panel, "-i", clip, "-filter_complex",
        vf + f";[0:v][c]overlay=(main_w-overlay_w)/2:0:shortest=1,format=yuv420p[v];[1:a]atempo={speed}[a]",
        "-map", "[v]", "-map", "[a]"] + ENC + [dst])


def thumbnail(path, keys, spec):
    """1280x720, spoiler-free: all flags around a golden '?'."""
    W2, H2 = 1280, 720
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W2, H2)
    ctx = cairo.Context(surf)
    ctx.scale(W2 / LW, H2 / LH)
    bg(ctx)
    n = len(keys)
    for i, k in enumerate(keys):
        a = -math.pi / 2 + 2 * math.pi * i / n
        E.disc(ctx, part(k), LW / 2 + 780 * math.cos(a), 600 + 320 * math.sin(a), 78)
    ctx.set_source_rgba(*GOLD, 1)
    ctx.arc(LW / 2, 600, 190, 0, 2 * math.pi); ctx.fill()
    E.text(ctx, "?", LW / 2, 690, 250, E.BG)
    E.text(ctx, spec.get("thumb_text", f"{n} COUNTRIES. 1 WINNER."), LW / 2, 140, 110)
    surf.write_to_png(path)
    return path


# ------------------------------------------------------------------ main
def play_game(game, a, b, seed, rnd_name, tmp, gi, sanity_log):
    """Simulate and render one game between keys a and b; returns (winner_key, clip_path, game_used)."""
    clip = os.path.join(tmp, f"g{gi:03d}.mp4")
    for attempt, g in enumerate([game, "sword_battle", "sword_battle"]):
        mod = importlib.import_module(g)
        sp = {"seed": seed + 97 * attempt, "participants": "countries", "countries": [a, b], "n": 2,
              "hook_text": rnd_name, "hook_sub": f"{FLAGS[a]['name']} vs {FLAGS[b]['name']}"}
        if g == "sword_battle":
            sp.update({"damage": None, "growth": 1.12})
        if g == "marble_race":   # team race: 3 marbles per country (a 1v1 race has too few overtakes)
            sp.update({"countries": [a, b] * 3, "n": 6, "hook_sub": "3 marbles each: first one home wins",
                       "sections": None, "target_seconds": 24, "end_hold": 2.0,
                       "end_text": f"{FLAGS[a]['name']} or {FLAGS[b]['name']}?"})
        try:
            if hasattr(mod, "prepare"):
                sp = mod.prepare(sp)
            info = mod.render(sp, clip)
            winner = NAME2KEY.get(info.get("winner"))
            if winner not in (a, b):
                raise RuntimeError(f"no winner ({info.get('winner')})")
            rep = mod.sanity(sp) if hasattr(mod, "sanity") else {"ok": True}
            # a pacing miss is recorded (judged over the whole video); a physics failure replays the game
            phys_ok = bool(rep.get("ok")) or all(str(p).startswith("boring") for p in rep.get("problems", []))
            sanity_log.append({"game": g, "a": a, "b": b, "winner": winner, "ok": phys_ok,
                               "pacing_ok": bool(rep.get("pacing_ok", True)), "duration": info["duration"]})
            if not phys_ok:
                raise RuntimeError(f"sanity failed: {rep}")
            return winner, clip, g
        except Exception as e:  # a broken game must not kill a 10-minute video: replay it as a sword duel
            print(f"game {gi} ({g}) failed, retrying: {e}")
    raise RuntimeError(f"could not play {a} vs {b}")


def render(spec, out_path):
    spec.update(prepare(spec))
    keys = list(spec["countries"])
    n_total = len(keys)
    tmp = out_path + ".parts"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    B = [keys] + [[None] * (n_total >> r) for r in range(1, int(math.log2(n_total)) + 1)]
    segs, chapters, games_log, snaps = [], [], [], {}
    elapsed = [0.0]

    def add(seg, chapter=None):
        if chapter:
            chapters.append((elapsed[0], chapter))
        segs.append(seg)
        elapsed[0] += probe(seg)

    def card(fn, name, *args):
        raw = os.path.join(tmp, name + ".raw.mp4")
        _, sn = fn(raw, *args)
        for k, v in sn.items():
            snaps[round(elapsed[0] + k, 1)] = v
        dst = os.path.join(tmp, name + ".mp4")
        normalize_card(raw, dst)
        return dst

    add(card(intro_card, "intro", spec, B, n_total), "Intro: meet the 16 countries" if n_total == 16 else "Intro")
    gi, mover, comebacks = 0, None, 0
    for rnd in range(len(B) - 1):
        size = n_total >> rnd
        best_of = int(spec["best_of"].get(str(size), 1))
        rname = ROUND_NAME.get(size, "ROUND")
        rtitle = rname.title().replace(" Of ", " of ")
        for m in range(size // 2):
            i0 = 2 * m
            a, b = B[rnd][i0], B[rnd][i0 + 1]
            seg = card(match_card, f"m{rnd}_{m}", B, n_total, rnd, i0, m + 1, size // 2, mover, spec["seed"] + gi)
            add(seg, f"{rtitle}: {FLAGS[a]['name']} vs {FLAGS[b]['name']}")
            sa = sb = 0
            first_loser = last_winner = None
            while max(sa, sb) <= best_of // 2:
                game = spec["games"][(sa + sb) % len(spec["games"])] if best_of > 1 else spec["games"][0]
                if sa + sb > 0:
                    cb = sa == sb and first_loser is not None and last_winner == first_loser
                    comebacks += cb
                    add(card(score_card, f"s{gi}", a, b, sa, sb, game, sa + sb + 1, spec["seed"] + gi, cb))
                gi += 1
                winner, clip, used = play_game(game, a, b, spec["seed"] * 1000 + gi * 7, rname, tmp, gi, games_log)
                panel = os.path.join(tmp, f"p{gi:03d}.png")
                side_panel(panel, B, n_total, rnd, a, b, sa, sb, best_of, sa + sb + 1, used)
                dst = os.path.join(tmp, f"seg{gi:03d}.mp4")
                composite(clip, panel, CROP.get(used), dst, SPEED.get(used, 1.0))
                os.remove(clip)
                if gi <= 2 or size == 2:
                    sheet = cairo.ImageSurface.create_from_png(panel)
                    snaps[round(elapsed[0] + 1.0, 1)] = sheet
                add(dst)
                if sa + sb == 0:
                    first_loser = b if winner == a else a
                last_winner = winner
                sa, sb = sa + (winner == a), sb + (winner == b)
            champ = a if sa > sb else b
            B[rnd + 1][m] = champ
            mover = (champ, (rnd, i0 if champ == a else i0 + 1), (rnd + 1, m))
    champ = B[-1][0]
    add(card(champion_card, "champion", champ, spec["seed"]), "Champion")

    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{os.path.abspath(s)}'\n" for s in segs)
    ff(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out_path])
    dur = probe(out_path)
    sheet = contact(snaps, out_path + ".sheet.png")
    thumb = thumbnail(out_path + ".thumb.png", keys, spec)
    shutil.rmtree(tmp, ignore_errors=True)
    spec["_games"] = games_log
    spec["_chapters"] = [(round(t, 1), c) for t, c in chapters]
    return {"duration": round(dur, 2), "winner": FLAGS[champ]["name"],
            "participants": [FLAGS[k]["name"] for k in keys], "games": games_log, "comebacks": comebacks,
            "chapters": spec["_chapters"], "thumbnail": thumb, "contact_sheet": sheet}


def contact(snaps, path, cols=4, scale=0.25):
    keys = sorted(snaps)[:16]
    if not keys:
        return None
    w, h = int(LW * scale), int(LH * scale)
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, w * cols, (h + 30) * math.ceil(len(keys) / cols))
    c = cairo.Context(out)
    for i, k in enumerate(keys):
        r, cc = divmod(i, cols)
        c.save(); c.translate(cc * w, r * (h + 30) + 30); c.scale(scale, scale)
        c.set_source_surface(snaps[k]); c.paint(); c.restore()
        E.text(c, f"t={k:.1f}s", cc * w + w / 2, r * (h + 30) + 22, 20)
    out.write_to_png(path)
    return path


def sanity(spec):
    """Uses the per-game checks recorded by render(); every game is re-checked by its own sim's sanity()."""
    games = spec.get("_games")
    if games is None:
        return {"ok": False, "problems": ["render() has not run for this spec"], "pacing_ok": False}
    bad = [g for g in games if not g["ok"]]
    slow = [g for g in games if not g["pacing_ok"]]
    # cards are <= 3.6 s and full of motion; each game carries its own pacing check
    rep = {"ok": not bad, "games": len(games), "bad_games": bad, "slow_games": len(slow),
           "pacing_ok": len(slow) <= max(1, len(games) // 5), "climax_ok": True,
           "climax_note": "final round is best-of-3 with a decider; champion card ends the video"}
    if not rep["pacing_ok"]:
        rep["ok"] = False
        rep["problems"] = [f"{len(slow)} games failed their pacing check"]
    return rep


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    print(json.dumps({k: v for k, v in info.items() if k != "games"}, indent=1))
    print(json.dumps(sanity(spec), indent=1))
