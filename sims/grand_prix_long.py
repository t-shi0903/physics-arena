"""Long-form (16:9, ~8-10 min) "Grand Prix": EVERY country plays EVERY event until it is cut.

Why (owner 2026-12-08 on the first long-form knockout): "the country I want to cheer for barely appears"
(knockout: median country on screen 11 % of the video), "every match is the same", "you can tell who wins".
So here all countries play together in free-for-all events; each event is a different game/stage/twist; points
are added up and the bottom of the table is cut after each phase (16 -> 12 -> 8 -> 4); later phases are worth
double / triple points (a low country can still climb above the cut line); the final four start again from zero
(points reset) so the end is open and is the most intense part (climax rule).

Every event is simulated new for this video by an existing sim (no re-cut Shorts). The vertical clip is cropped to
its arena and placed in the middle of a 1920x1080 frame: the left panel says which event/stage/points, the right
panel is the live table with the cut line. Between events an animated table card shows who moved; at each cut an
"ELIMINATED" card. Synthesized sounds only.

spec:
  seed, countries (16 keys; picked from POOL if missing), events (list, see DEFAULT_EVENTS), title_top, thumb_text
render() returns info with "chapters", "thumbnail", "ranking" (final order), "screen_share" (per country).
"""
import importlib
import json
import math
import os
import shutil
import sys

import cairo
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import engine as E  # noqa: E402
from flags import FLAGS, conflicts  # noqa: E402
import tournament_long as T  # noqa: E402  (16:9 card/ffmpeg helpers, champion card, thumbnail)

LW, LH, FPS = T.LW, T.LH, T.FPS
GOLD, RED, GREEN = T.GOLD, (1.0, 0.33, 0.3), (0.35, 1.0, 0.55)
POOL = T.POOL
NAME2KEY = T.NAME2KEY
part = T.part
# Layout (owner 2026-12-15: "the fight, the most important part, was hard to see -> make it bigger, push the table to
# the edge"). Before: the whole vertical clip (headline + arena, crop y 220-1420) was scaled into the middle, so the
# arena was only ~850 px tall and its bottom ~130 px (balls leaving the ring) were cut off. Now the arena alone is
# cropped (every arena sim: centre ~(540, 1080), radius <= 470; territory grid y 550-1525) and fills the full
# 1080 px height; the clip's own headline ("N LEFT", "NEXT CUT", "X WINS!") is cut out separately and shown small in
# the left strip; the live table sits in a narrow strip on the right edge.
ARENA_CROP = (35, 556, 1010, 1010)   # x, y, w, h in the 1080x1920 clip -> scaled to ARENA_PX x ARENA_PX
HEAD_CROP = (0, 215, 1080, 170)      # the clip's headline text
ARENA_PX = LH
LEFT_W = 380                         # event info strip
RIGHT_W = LW - LEFT_W - ARENA_PX     # live table strip (460)
HEAD_Y = 300                         # where the clip headline sits in the left strip
CROP = ARENA_CROP                    # kept for older callers
PANEL_W = LEFT_W
ORANGE = (1.0, 0.6, 0.15)
UNDERDOG_N = 3                       # comeback rule: the bottom 3 of the table score DOUBLE in the next event
GAME_NAME = {"shrinking_arena": "ESCAPE RING", "bomb_tag": "BOMB TAG", "territory_war": "PAINT THE MAP",
             "sword_battle": "SWORD ROYALE", "ring_escape": "BREAKOUT"}
GAME_RULE = {"shrinking_arena": "Last one inside the ring wins", "bomb_tag": "Don't hold the bomb",
             "territory_war": "Least paint is out", "sword_battle": "Every hit grows your sword",
             "ring_escape": "First ball through 3 rings wins"}
MULT_NAME = {2: "DOUBLE POINTS", 3: "TRIPLE POINTS"}

# phases: 16 play 4 events -> top 12 (8+ min total: mid-roll ads need 8 min); x2 points -> top 8; x3 points -> top 4; final four reset to 0
# consecutive events never use the same game; every event has its own stage (opts) or twist.
DEFAULT_EVENTS = [
    {"game": "shrinking_arena", "stage": "TWIN EXITS", "opts": {"exits": 2, "target_seconds": 30}},
    {"game": "bomb_tag", "stage": "BUMPER ARENA", "twists": ["bumpers"]},
    {"game": "shrinking_arena", "stage": "LOW GRAVITY", "opts": {"exits": 2, "gravity": 300.0, "target_seconds": 30}},
    {"game": "bomb_tag", "stage": "GIANT MODE", "twists": ["giant"], "cut_to": 12},
    {"game": "shrinking_arena", "stage": "TRIPLE EXIT SPIN", "opts": {"exits": 3, "spin_deg_per_s": 90.0,
                                                                     "target_seconds": 28}, "mult": 2},
    {"game": "bomb_tag", "stage": "CLASSIC BOMB", "mult": 2},
    {"game": "shrinking_arena", "stage": "SPEED RING", "opts": {"exits": 1, "speed_start": 1100.0, "speed_end": 1350.0,
                                                               "target_seconds": 28}, "mult": 2},
    {"game": "bomb_tag", "stage": "FAST BOMB", "opts": {"speed": 720.0}, "mult": 2, "cut_to": 8},
    {"game": "territory_war", "stage": "PAINT RUSH", "mult": 3},
    {"game": "shrinking_arena", "stage": "HEAVY RING", "opts": {"exits": 1, "gravity": 1000.0, "target_seconds": 26},
     "mult": 3},
    {"game": "territory_war", "stage": "FAST CUTS", "opts": {"cut_every": 3.0}, "mult": 3},
    {"game": "bomb_tag", "stage": "BUMPER ARENA", "twists": ["bumpers"], "mult": 3, "cut_to": 4},
    {"game": "sword_battle", "stage": "GIANT SWORDS", "twists": ["giant"], "reset": True, "final": True},
    {"game": "territory_war", "stage": "FINAL PAINT RUSH", "final": True},
    {"game": "bomb_tag", "stage": "GIANT MODE", "twists": ["giant"], "final": True},
]


def prepare(spec):
    spec = dict(spec)
    if not spec.get("countries"):
        rng = np.random.default_rng(spec.get("seed", 0))
        spec["countries"] = [POOL[i] for i in rng.permutation(len(POOL))[:16]]
    if conflicts(spec["countries"]):
        raise ValueError(f"look-alike flags: {conflicts(spec['countries'])}")
    spec.setdefault("events", DEFAULT_EVENTS)
    spec["events"] = readable_events(spec["events"])
    return spec


# Owner 2026-12-16: effects nobody can read on one watch are dropped everywhere, long-form included. An event built
# with a retired twist (engine.RETIRED_TWISTS; e.g. items queued before the change) gets a readable stage of the same
# game instead, preferring one the video does not use yet.
SAFE_STAGES = {
    "bomb_tag": [("BUMPER ARENA", ["bumpers"], {}), ("GIANT MODE", ["giant"], {}), ("CLASSIC BOMB", [], {}),
                 ("FAST BOMB", [], {"speed": 720.0}), ("GIANT BUMPERS", ["giant", "bumpers"], {}),
                 ("SPINNER ARENA", ["spinner"], {}), ("ORBIT ARENA", ["orbit"], {})],
    "sword_battle": [("GIANT SWORDS", ["giant"], {}), ("BUMPER SWORDS", ["bumpers"], {}), ("CLASSIC SWORDS", [], {}),
                     ("SPINNER SWORDS", ["spinner"], {})],
}


def readable_events(events):
    out = [dict(e) for e in events]
    used = {e.get("stage") for e in out}
    for k, e in enumerate(out):
        tw = [t for t in (e.get("twists") or []) if t not in E.RETIRED_TWISTS]
        if tw == list(e.get("twists") or []):
            continue
        pool = SAFE_STAGES.get(e["game"])
        if not pool:
            e["twists"] = tw
            continue
        prev = out[k - 1].get("stage") if k else None
        nxt = out[k + 1].get("stage") if k + 1 < len(out) else None
        free = [p for p in pool if p[0] not in used] or [p for p in pool if p[0] not in (prev, nxt)] or pool
        st, tws, opts = free[k % len(free)] if len(free) > 1 else free[0]
        if st in used:     # all readable stages already in this video: announce it as the rematch
            st += " II"
        used.add(st)
        e["stage"], e["twists"] = st, list(tws)
        if opts:
            e["opts"] = {**(e.get("opts") or {}), **opts}
        e["replaced"] = "retired twist (owner 2026-12-16)"
    return out


# ------------------------------------------------------------------ table drawing
def table_layout(n):
    """Row positions for n entries: one column up to 8, else two columns."""
    cols = 1 if n <= 8 else 2
    per = math.ceil(n / cols)
    rh = min(96, 820 / per)
    return cols, per, rh


def table_pos(i, n, x0, x1, y0):
    cols, per, rh = table_layout(n)
    c, r = divmod(i, per)
    cw = (x1 - x0) / cols
    return x0 + c * cw, y0 + r * rh, cw, rh


def crown(ctx, x, y, size, alpha=1.0):
    """Small gold crown = the current table leader (the one everybody is chasing)."""
    w, h = size, size * 0.7
    ctx.new_path(); ctx.set_source_rgba(*GOLD, alpha)
    ctx.move_to(x - w / 2, y + h / 2); ctx.line_to(x - w / 2, y - h / 4); ctx.line_to(x - w / 4, y + h / 8)
    ctx.line_to(x, y - h / 2); ctx.line_to(x + w / 4, y + h / 8); ctx.line_to(x + w / 2, y - h / 4)
    ctx.line_to(x + w / 2, y + h / 2); ctx.close_path(); ctx.fill()


def boost_pill(ctx, x, y, h, alpha=1.0, t=0.0):
    """Orange 'x2' pill with a double chevron = this country scores double (underdog boost). Pulses a little."""
    pul = 1 + 0.06 * math.sin(t * 9)
    w = h * 1.9 * pul
    ctx.new_path(); ctx.set_source_rgba(*ORANGE, 0.95 * alpha)
    r = h * pul / 2
    ctx.arc(x - w / 2 + r, y, r, math.pi / 2, 3 * math.pi / 2); ctx.arc(x + w / 2 - r, y, r, -math.pi / 2, math.pi / 2)
    ctx.close_path(); ctx.fill()
    E.draw_icon(ctx, "TURBO", x - w / 2 + r, y, h * 0.8, rgb=(0.05, 0.05, 0.1), alpha=alpha, plate=False)
    E.text(ctx, "x2", x + w * 0.12, y + h * 0.3, h * 0.78, (0.05, 0.05, 0.1), alpha=alpha)


def draw_row(ctx, k, rank, pts, x, y, cw, rh, alpha=1.0, gain=None, danger=False, hl=False, boost=False,
             lead=False, t=0.0):
    rr = rh * 0.36
    if hl:
        ctx.set_source_rgba(*GOLD, 0.18 * alpha)
        ctx.rectangle(x + 4, y - rh / 2 + 4, cw - 8, rh - 8); ctx.fill()
    if danger:
        ctx.set_source_rgba(*RED, 0.16 * alpha)
        ctx.rectangle(x + 4, y - rh / 2 + 4, cw - 8, rh - 8); ctx.fill()
    if boost:
        ctx.set_source_rgba(*ORANGE, 0.14 * alpha)
        ctx.rectangle(x + 4, y - rh / 2 + 4, cw - 8, rh - 8); ctx.fill()
    fs = rh * 0.40
    small = cw < 600
    E.text(ctx, f"{rank}", x + fs * 0.9, y + fs * 0.36, fs, GOLD if rank == 1 else (0.75, 0.8, 0.95), alpha=alpha)
    fx0 = x + fs * 1.9
    E.disc(ctx, part(k), fx0 + rr, y, rr, alpha=alpha)
    if lead:
        crown(ctx, fx0 + rr, y - rr * 1.15, rr * 1.1, alpha)
    name = FLAGS[k]["name"]
    if small and len(name) > 11:
        name = name[:10] + "."
    E.text(ctx, name, fx0 + 2 * rr + 12, y + fs * 0.36, fs * (0.85 if small else 1), alpha=alpha, anchor="l")
    E.text(ctx, f"{pts}", x + cw - fs * 1.3, y + fs * 0.36, fs * 1.05, GOLD, alpha=alpha)
    if boost:
        boost_pill(ctx, x + cw - fs * (6.4 if gain else 4.0), y, rh * 0.5, alpha, t)
    if gain:
        E.text(ctx, f"+{gain}", x + cw - fs * 3.6, y + fs * 0.36, fs * 0.8, ORANGE if boost else GREEN, alpha=alpha)


def standings_card(path, order0, order1, pts0, pts1, title, sub, cut_to, winner, seed, boosted=(), new_leader=None):
    """Animated table: rows slide from the old to the new rank while the points count up; the cut line shows
    who is in danger. order0/order1 = keys sorted before/after this event."""
    n = len(order1)
    c = T.Card(path, 3.4 + (0.6 if new_leader else 0))
    c.au.add(0.0, T.noise(0.3, 0.2, 10, seed))
    if new_leader:   # lead change = the comeback moment: fanfare + banner
        for j, m in enumerate((67, 71, 74, 79)):
            c.au.add(1.5 + 0.09 * j, E.tone(E.midi(m), 0.25, 0.35, 10))
    c.au.add(0.05, E.tone(E.midi(72), 0.3, 0.3, 8))
    for j in range(6):   # count-up ticks
        c.au.add(0.55 + 0.12 * j, E.tone(E.midi(84 + (j % 3) * 2), 0.06, 0.18, 30))
    c.au.add(1.45, E.tone(E.midi(48), 0.6, 0.45, 5, True))
    x0, x1, y0 = 140, LW - 140, 230
    for t, ctx in c.frames():
        T.bg(ctx)
        pop = 1 + 0.3 * max(0, 1 - t / 0.25)
        ctx.save(); ctx.translate(LW / 2, 95); ctx.scale(pop, pop)
        E.text(ctx, title, 0, 0, 64, GOLD)
        ctx.restore()
        E.text(ctx, sub, LW / 2, 160, 34, (0.85, 0.88, 1.0), bold=False)
        u = min(1, max(0, (t - 0.45) / 0.9))
        u = u * u * (3 - 2 * u)
        for k in order1:
            i0, i1 = order0.index(k), order1.index(k)
            xa, ya, cw, rh = table_pos(i0, n, x0, x1, y0)
            xb, yb, _, _ = table_pos(i1, n, x0, x1, y0)
            x, y = xa + (xb - xa) * u, ya + (yb - ya) * u
            p = round(pts0[k] + (pts1[k] - pts0[k]) * u)
            gain = pts1[k] - pts0[k] if t > 0.45 else None
            draw_row(ctx, k, i1 + 1 if u > 0.5 else i0 + 1, p, x, y + rh / 2, cw, rh, gain=gain,
                     danger=cut_to is not None and u > 0.5 and i1 >= cut_to, hl=k == winner,
                     boost=k in boosted, lead=(i1 == 0) if u > 0.5 else (i0 == 0), t=t)
        if new_leader and t > 1.5:   # banner over the table: the crown changes hands
            a = min(1, (t - 1.5) / 0.15)
            pop = 1 + 0.35 * max(0, 1 - (t - 1.5) / 0.25)
            ctx.save(); ctx.translate(LW / 2, LH / 2); ctx.scale(pop, pop)
            ctx.new_path(); ctx.set_source_rgba(0.03, 0.04, 0.1, 0.88 * a)
            ctx.rectangle(-560, -120, 1120, 240); ctx.fill()
            ctx.set_source_rgba(*GOLD, a); ctx.set_line_width(6); ctx.rectangle(-560, -120, 1120, 240); ctx.stroke()
            crown(ctx, -380, -10, 110, a)
            E.disc(ctx, part(new_leader), -380, 40, 62, alpha=a)
            E.text(ctx, "NEW LEADER!", 90, 0, 96, GOLD, alpha=a)
            E.text(ctx, FLAGS[new_leader]["name"].upper(), 90, 80, 54, alpha=a)
            ctx.restore()
        if cut_to is not None and cut_to < n and t > 1.4:   # cut line under the last safe row
            cols, per, rh = table_layout(n)
            a = min(1, (t - 1.4) / 0.2)
            E.text(ctx, f"TOP {cut_to} STAY  ·  BOTTOM {n - cut_to} ARE OUT", LW / 2, LH - 40, 46, RED, alpha=a)
        c.push(t if abs(t - 2.5) < 1e-6 else None)
    return c.finish()


def cut_card(path, out_keys, left, seed):
    c = T.Card(path, 2.8)
    c.au.add(0.0, T.noise(0.8, 0.4, 4, seed))
    c.au.add(0.02, E.tone(E.midi(31), 1.2, 0.7, 2.5, True))
    for j in range(len(out_keys)):
        c.au.add(0.5 + 0.2 * j, E.tone(E.midi(55 - 3 * j), 0.3, 0.35, 8, True))
    fx = E.FX(seed)
    n = len(out_keys)
    for t, ctx in c.frames():
        fx.update(1 / FPS)
        T.bg(ctx)
        shake = 14 * max(0, 1 - t / 0.4) * math.sin(t * 90)
        ctx.save(); ctx.translate(shake, 0)
        E.text(ctx, "ELIMINATED", LW / 2, 200, 120, RED)
        for j, k in enumerate(out_keys):
            x = LW / 2 + (j - (n - 1) / 2) * 340
            tj = t - 0.5 - 0.2 * j
            if tj < 0:
                a, y = 1.0, LH / 2
            else:
                a, y = max(0.25, 1 - tj * 1.5), LH / 2 + 40 * min(1, tj * 3)
                if abs(tj) < 1 / FPS:
                    fx.burst(x, LH / 2, [(1, 1, 1), RED], 40)
            E.disc(ctx, part(k), x, y, 120, alpha=a)
            E.text(ctx, FLAGS[k]["name"], x, y + 190, 44, alpha=a)
            if tj >= 0:   # flag respect rule: never cross a flag out; a red ring around it + OUT label below
                ctx.new_path(); ctx.set_source_rgba(*RED, 0.9); ctx.set_line_width(12)
                ctx.arc(x, y, 138, 0, 2 * math.pi); ctx.stroke()
                E.text(ctx, "OUT", x, y + 250, 48, RED, alpha=a)
        ctx.restore()
        if t > 1.6:
            E.text(ctx, f"{left} LEFT. THE POINTS GET BIGGER." if left > 4 else "FINAL 4!", LW / 2, LH - 80, 56,
                   GOLD, alpha=min(1, (t - 1.6) / 0.2))
        fx.draw(ctx)
        c.push(t if abs(t - 1.2) < 1e-6 else None)
    return c.finish()


def final_card(path, keys, seed):
    c = T.Card(path, 3.0)
    c.au.add(0.0, E.tone(E.midi(36), 1.4, 0.6, 2, True))
    for j in range(4):
        c.au.add(0.4 + 0.25 * j, E.tone(E.midi(60 + 4 * j), 0.3, 0.3, 8))
    for t, ctx in c.frames():
        T.bg(ctx)
        pop = 1 + 0.4 * max(0, 1 - t / 0.3)
        ctx.save(); ctx.translate(LW / 2, 190); ctx.scale(pop, pop)
        E.text(ctx, "GRAND FINAL", 0, 0, 120, GOLD)
        ctx.restore()
        for j, k in enumerate(keys):
            if t > 0.4 + 0.25 * j:
                x = LW / 2 + (j - 1.5) * 400
                E.disc(ctx, part(k), x, LH / 2, 130)
                E.text(ctx, FLAGS[k]["name"], x, LH / 2 + 200, 46)
        if t > 1.5:
            E.text(ctx, "POINTS RESET TO 0  ·  LAST EVENT = DOUBLE POINTS", LW / 2, LH - 90, 50, RED,
                   alpha=min(1, (t - 1.5) / 0.2))
        c.push(t if abs(t - 2.0) < 1e-6 else None)
    return c.finish()


def intro_card(path, spec, keys, n_events):
    c = T.Card(path, 3.8)
    step = 1.5 / len(keys)
    for i in range(len(keys)):
        c.au.add(0.3 + i * step, E.tone(E.midi(60 + (i * 2) % 24), 0.15, 0.25, 18))
    c.au.add(2.0, E.tone(E.midi(36), 1.2, 0.6, 3, True))
    for t, ctx in c.frames():
        T.bg(ctx)
        E.text(ctx, spec.get("title_top", f"{len(keys)} COUNTRIES. {n_events} EVENTS. 1 CHAMPION."), LW / 2, 110, 70,
               GOLD)
        for i, k in enumerate(keys):
            if t >= 0.3 + i * step:
                r, cc = divmod(i, 8)
                x, y = LW / 2 + (cc - 3.5) * 215, 380 + r * 330
                s = min(1, (t - 0.3 - i * step) / 0.15)
                E.disc(ctx, part(k), x, y, 85 * (0.5 + 0.5 * s))
                E.text(ctx, FLAGS[k]["name"], x, y + 135, 30, alpha=s)
        if t > 2.0:
            a = min(1, (t - 2.0) / 0.2)
            E.text(ctx, "Everyone plays every event. Bottom 4 are cut. Pick yours!", LW / 2, LH - 95, 46, alpha=a)
            boost_pill(ctx, LW / 2 - 330, LH - 40, 44, a, t)
            E.text(ctx, "Bottom 3 of the table score double", LW / 2 + 60, LH - 28, 36, ORANGE, alpha=a)
        c.push(t if abs(t - 2.6) < 1e-6 else None)
    return c.finish()


def side_panel(png, ev_i, n_ev, ev, alive, pts, order, cut_to, out, boosted=(), mult=None):
    """Background for one event: narrow info strip on the left, the arena (overlaid by composite()) in the middle,
    the live table on the right edge."""
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, LW, LH)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(*E.BG)   # flat: blends with the game clip's own background
    ctx.paint()
    for xx in (LEFT_W, LEFT_W + ARENA_PX):   # thin separators so the arena reads as the stage
        ctx.set_source_rgba(1, 1, 1, 0.08); ctx.rectangle(xx - 1, 0, 2, LH); ctx.fill()
    cx = LEFT_W / 2
    mult = mult or ev.get("mult", 1)
    E.text(ctx, "GRAND FINAL" if ev.get("final") else f"EVENT {ev_i}/{n_ev}", cx, 64, 38, GOLD)
    E.text(ctx, GAME_NAME.get(ev["game"], ev["game"].upper()), cx, 130, 44)
    E.text(ctx, ev.get("stage", ""), cx, 180, 30, (0.45, 1.0, 0.95))
    E.text(ctx, GAME_RULE.get(ev["game"], ""), cx, 222, 22, (0.85, 0.88, 1.0), bold=False)
    # HEAD_Y +- 30: the clip's own live headline is overlaid here by composite()
    m = len(alive)
    y = 440
    if mult > 1:
        E.text(ctx, MULT_NAME.get(mult, f"x{mult} POINTS"), cx, y, 38, RED); y += 58
    E.text(ctx, f"WIN = {m * mult} PTS", cx, y, 38, GOLD); y += 70
    if boosted:
        boost_pill(ctx, cx, y, 44); y += 48
        E.text(ctx, "BOTTOM 3 SCORE DOUBLE", cx, y, 22, ORANGE); y += 70
    if cut_to:
        E.text(ctx, "AFTER THIS EVENT", cx, y, 24, alpha=0.7); y += 46
        E.text(ctx, f"BOTTOM {m - cut_to} ARE OUT", cx, y, 34, RED)
    elif ev.get("final"):
        E.text(ctx, "MOST POINTS AFTER", cx, y, 28, alpha=0.8); y += 42
        E.text(ctx, "THE GRAND FINAL WINS", cx, y, 28, alpha=0.8)
    if out:
        E.text(ctx, "OUT", cx, LH - 150, 22, RED)
        per = 8
        for j, k in enumerate(out[:12]):
            r_, c_ = divmod(j, per)
            E.disc(ctx, part(k), cx + (c_ - (min(per, len(out)) - 1) / 2) * 40, LH - 110 + r_ * 40, 15, alpha=0.35)
    E.text(ctx, "Comment your country!", cx, LH - 30, 22, alpha=0.6)
    # right edge: live table
    x0 = LEFT_W + ARENA_PX
    E.text(ctx, "FINAL TABLE" if ev.get("final") else "TABLE", x0 + RIGHT_W / 2, 60, 38, GOLD)
    rh = min(70, 960 / max(len(order), 1))
    for i, k in enumerate(order):
        yy = 100 + i * rh + rh / 2
        danger = cut_to is not None and i >= cut_to
        draw_row(ctx, k, i + 1, pts[k], x0 + 6, yy, RIGHT_W - 14, rh, danger=danger, boost=k in boosted,
                 lead=i == 0 and pts[k] > 0)
        if cut_to is not None and i == cut_to:
            ctx.set_source_rgba(*RED, 0.9); ctx.set_line_width(4)
            ctx.move_to(x0 + 12, yy - rh / 2); ctx.line_to(LW - 8, yy - rh / 2); ctx.stroke()
    surf.write_to_png(png)


ZOOM_MAX = 1.8        # never zoom in further than this
ZOOM_MARGIN = 110     # clip px kept visible outside the ring (balls flying out, "OUT" popups)
ZOOM_EASE = 0.6       # seconds: the camera eases toward the target zoom (no jumps)


def zoom_curve(track, fps=FPS):
    """Per-frame (zoom, cx, cy) in arena-crop coordinates from the sim's logged ring (cx, cy, R) per frame.
    The camera follows the shrinking ring so the fight stays big (owner 2026-12-15); zoom only ever eases in."""
    ax, ay, aw, ah = ARENA_CROP
    half = aw / 2
    out, z, last = [], 1.0, None
    k = 1 - math.exp(-1 / (ZOOM_EASE * fps))
    for a in track:
        last = a or last
        if last:
            cx, cy, R = last
            target = min(ZOOM_MAX, max(1.0, half / (R + ZOOM_MARGIN)))
            z += (target - z) * k
            ccx, ccy = cx - ax, cy - ay
        else:
            ccx, ccy = half, ah / 2
        # keep the window inside the crop: centre is clamped so the zoomed view never shows outside the arena crop
        h = half / z
        ccx = min(max(ccx, h), aw - h)
        ccy = min(max(ccy, h), ah - h)
        out.append((z, ccx, ccy))
    return out


def zoom_clip(clip, track, dst):
    """Arena crop of the vertical clip, scaled to ARENA_PX with a per-frame zoom (cairo, sub-pixel smooth)."""
    import subprocess
    ax, ay, aw, ah = ARENA_CROP
    curve = zoom_curve(track)
    dec = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", clip, "-vf", f"crop={aw}:{ah}:{ax}:{ay},format=bgra",
                            "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s",
                            f"{ARENA_PX}x{ARENA_PX}", "-r", str(FPS), "-i", "-", "-i", clip, "-map", "0:v",
                            "-map", "1:a", "-c:a", "copy", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                            "-pix_fmt", "yuv420p", "-shortest", dst], stdin=subprocess.PIPE)
    out = cairo.ImageSurface(cairo.FORMAT_RGB24, ARENA_PX, ARENA_PX)
    ctx = cairo.Context(out)
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_RGB24, aw)
    n, i = aw * ah * 4, 0
    while True:
        buf = dec.stdout.read(n)
        if len(buf) < n:
            break
        if stride != aw * 4:
            arr = np.frombuffer(buf, np.uint8).reshape(ah, aw * 4)
            pad = np.zeros((ah, stride), np.uint8); pad[:, :aw * 4] = arr
            buf = pad.tobytes()
        src = cairo.ImageSurface.create_for_data(bytearray(buf), cairo.FORMAT_RGB24, aw, ah, stride)
        z, cx, cy = curve[min(i, len(curve) - 1)] if curve else (1.0, aw / 2, ah / 2)
        s = ARENA_PX / aw * z
        ctx.set_source_rgb(*E.BG); ctx.paint()
        ctx.save()
        ctx.translate(ARENA_PX / 2, ARENA_PX / 2); ctx.scale(s, s); ctx.translate(-cx, -cy)
        ctx.set_source_surface(src, 0, 0)
        ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
        ctx.paint()
        ctx.restore()
        out.flush()
        enc.stdin.write(bytes(out.get_data()))
        i += 1
    dec.wait()
    enc.stdin.close()
    enc.wait()
    return i


def composite(clip, panel, dst, speed=1.0, zoomed=None):
    """Arena crop fills the full height between the two strips; the clip's headline goes small into the left strip.
    zoomed = the arena already cropped + zoomed by zoom_clip() (ARENA_PX square, same timing as clip)."""
    ax, ay, aw, ah = ARENA_CROP
    hx, hy, hw, hh = HEAD_CROP
    hw2 = LEFT_W - 20
    hh2 = round(hh * hw2 / hw / 2) * 2
    inputs = ["-loop", "1", "-framerate", str(FPS), "-i", panel, "-i", clip]
    if zoomed:
        inputs += ["-i", zoomed]
        arena = f"[2:v]setpts=PTS/{speed},setsar=1[c];[1:v]setpts=PTS/{speed}[b];"
    else:
        arena = (f"[1:v]setpts=PTS/{speed},split=2[a][b];"
                 f"[a]crop={aw}:{ah}:{ax}:{ay},scale={ARENA_PX}:{ARENA_PX},setsar=1[c];")
    vf = (arena +
          f"[b]crop={hw}:{hh}:{hx}:{hy},scale={hw2}:{hh2},setsar=1[h];"
          f"[0:v][c]overlay={LEFT_W}:0:shortest=1[t];"
          f"[t][h]overlay=10:{HEAD_Y - hh2 // 2}:shortest=1,format=yuv420p[v];[1:a]atempo={speed}[a2]")
    T.ff(inputs + ["-filter_complex", vf, "-map", "[v]", "-map", "[a2]"] + T.ENC + [dst])


# ------------------------------------------------------------------ events
def event_ranking(info):
    """Finishing order (winner first) from any sim's render info, as names."""
    if info.get("ranking"):
        rk = list(info["ranking"])
    else:
        order = info.get("elimination_order") or info.get("ko_order") or []
        rk = [info.get("winner")] + [x for x in reversed(order) if x != info.get("winner")]
    for p in info.get("participants") or []:   # anyone the sim did not rank goes last, in roster order
        if p not in rk:
            rk.append(p)
    return [x for x in rk if x]


def play_event(ev, keys, seed, tmp, gi, log):
    clip = os.path.join(tmp, f"e{gi:02d}.mp4")
    tries = [ev["game"], ev["game"], "shrinking_arena"]
    for attempt, g in enumerate(tries):
        if os.path.exists(clip + ".arena.json"):
            os.remove(clip + ".arena.json")
        mod = importlib.import_module(g)
        sp = {"seed": seed + 97 * attempt, "participants": "countries", "countries": list(keys), "n": len(keys),
              "hook_text": GAME_NAME.get(g, g.upper()), "hook_sub": ev.get("stage", ""), "cta_text": "",
              "end_text": "", "end_hold": 1.6}
        if g == ev["game"]:
            sp.update(ev.get("opts") or {})
            if ev.get("twists"):
                sp["twists"] = list(ev["twists"])
        if g == "sword_battle":
            sp.update({"damage": None, "growth": 1.12})
        try:
            if hasattr(mod, "prepare"):
                sp = mod.prepare(sp)
            info = mod.render(sp, clip)
            rk = [NAME2KEY.get(x) for x in event_ranking(info)]
            if None in rk or sorted(rk) != sorted(keys):
                raise RuntimeError(f"bad ranking {event_ranking(info)}")
            rep = mod.sanity(sp) if hasattr(mod, "sanity") else {"ok": True}
            phys_ok = bool(rep.get("ok")) or all(str(p).startswith("boring") for p in rep.get("problems", []))
            log.append({"game": g, "stage": ev.get("stage"), "n": len(keys), "winner": rk[0], "ok": phys_ok,
                        "pacing_ok": bool(rep.get("pacing_ok", True)), "duration": info["duration"]})
            if not phys_ok:
                raise RuntimeError(f"sanity failed: {rep}")
            return rk, clip, g
        except Exception as e:   # a broken event must not kill a 10-minute video: replay it
            print(f"event {gi} ({g}) failed, retrying: {e}")
    raise RuntimeError(f"could not play event {gi}")


def sort_table(alive, pts, last_rank):
    return sorted(alive, key=lambda k: (-pts[k], last_rank.index(k) if k in last_rank else 99))


def render(spec, out_path):
    spec.update(prepare(spec))
    keys = list(spec["countries"])
    events = spec["events"]
    tmp = out_path + ".parts"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    segs, chapters, log, snaps = [], [], [], {}
    elapsed = [0.0]
    onscreen = {k: 0.0 for k in keys}

    def add(seg, chapter=None, players=()):
        if chapter:
            chapters.append((round(elapsed[0], 1), chapter))
        segs.append(seg)
        d = T.probe(seg)
        for k in players:
            onscreen[k] += d
        elapsed[0] += d

    def card(fn, name, *args):
        raw = os.path.join(tmp, name + ".raw.mp4")
        _, sn = fn(raw, *args)
        for k, v in sn.items():
            snaps[round(elapsed[0] + k, 1)] = v
        dst = os.path.join(tmp, name + ".mp4")
        T.normalize_card(raw, dst)
        return dst

    add(card(intro_card, "intro", spec, keys, len(events)), "Intro: meet the 16 countries", keys)
    alive, out = list(keys), []
    pts = {k: 0 for k in keys}
    last_rank = list(keys)
    lead_changes = []
    n_main = sum(1 for e in events if not e.get("final"))
    for gi, ev in enumerate(events, 1):
        if ev.get("reset"):
            pts = {k: 0 for k in alive}
            last_rank = sort_table(alive, {k: 0 for k in alive}, last_rank)
            add(card(final_card, "final", last_rank, spec["seed"]), "Grand final", alive)
        mult = ev.get("mult", 1)
        if ev.get("final") and ev is events[-1]:
            mult = max(mult, 2)   # last event of the grand final = double points: the end stays open (MC: lead flips 36 % -> 56 %)
        order = sort_table(alive, pts, last_rank)
        # comeback rule (owner 2026-12-15 "逆転が起こるように"): one fair rule for everybody, shown as an orange x2 mark
        # on the table rows: the bottom 3 of the table score double points in the next event (not in the final)
        boosted = set(order[-UNDERDOG_N:]) if (not ev.get("final") and any(pts.values())
                                                and len(order) > UNDERDOG_N + 1) else set()
        leader0 = order[0] if pts[order[0]] > 0 else None
        panel = os.path.join(tmp, f"p{gi:02d}.png")
        side_panel(panel, gi, n_main, ev, alive, pts, order, ev.get("cut_to"), out, boosted, mult)
        rk, clip, used = play_event(ev, alive, spec["seed"] * 1000 + gi * 7, tmp, gi, log)
        dst = os.path.join(tmp, f"seg{gi:02d}.mp4")
        zoomed = None
        if os.path.exists(clip + ".arena.json"):   # ring sims: camera follows the shrinking ring
            zoomed = os.path.join(tmp, f"z{gi:02d}.mp4")
            zoom_clip(clip, json.load(open(clip + ".arena.json")), zoomed)
        composite(clip, panel, dst, ev.get("speed", 1.0), zoomed)
        os.remove(clip)
        if zoomed:
            os.remove(zoomed)
        snaps[round(elapsed[0] + 1.0, 1)] = cairo.ImageSurface.create_from_png(panel)
        title = "Final" if ev.get("final") else f"Event {gi}"
        stage = ev.get("stage", "").title() if used == ev["game"] else "Replay"   # fallback game: no stage name
        add(dst, f"{title}: {GAME_NAME.get(used, used)} – {stage} ({len(alive)} countries)",
            alive)
        pts0 = dict(pts)
        m = len(rk)
        for place, k in enumerate(rk):
            pts[k] += (m - place) * mult * (2 if k in boosted else 1)
        new = sort_table(alive, pts, rk)
        new_leader = new[0] if leader0 is not None and new[0] != leader0 else None
        if new_leader:
            lead_changes.append({"event": gi, "from": leader0, "to": new_leader})
        cut_to = ev.get("cut_to")
        head = f"{FLAGS[rk[0]]['name'].upper()} WINS {GAME_NAME.get(used, used)}"
        sub = ("FINAL TABLE" if ev is events[-1] else "GRAND FINAL TABLE") if ev.get("final") else \
            (f"After event {gi}" + (f"  ·  bottom {len(alive) - cut_to} are out" if cut_to else ""))
        add(card(standings_card, f"t{gi:02d}", order, new, pts0, pts, head, sub, cut_to, rk[0],
                 spec["seed"] + gi, boosted, new_leader), None, alive)
        last_rank = rk
        if cut_to and cut_to < len(alive):
            gone = new[cut_to:]
            alive = new[:cut_to]
            out = gone + out
            add(card(cut_card, f"c{gi:02d}", gone, len(alive), spec["seed"] + 50 + gi), None, gone)
    final_order = sort_table(alive, pts, last_rank) + out
    champ = final_order[0]
    add(card(T.champion_card, "champion", champ, spec["seed"]), "Champion", [champ])

    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{os.path.abspath(s)}'\n" for s in segs)
    T.ff(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out_path])
    dur = T.probe(out_path)
    sheet = T.contact(snaps, out_path + ".sheet.png")
    thumb = T.thumbnail(out_path + ".thumb.png", keys,
                        {"thumb_text": spec.get("thumb_text", "16 COUNTRIES. 15 EVENTS. 1 WINNER.")})
    shutil.rmtree(tmp, ignore_errors=True)
    spec["_games"] = log
    spec["_chapters"] = chapters
    share = {FLAGS[k]["name"]: round(v / dur, 3) for k, v in onscreen.items()}
    return {"duration": round(dur, 2), "winner": FLAGS[champ]["name"],
            "participants": [FLAGS[k]["name"] for k in keys], "ranking": [FLAGS[k]["name"] for k in final_order],
            "games": log, "chapters": chapters, "thumbnail": thumb, "contact_sheet": sheet,
            "screen_share": share, "lead_changes": lead_changes, "screen_share_median": sorted(share.values())[len(share) // 2]}


def sanity(spec):
    """Per-event checks recorded by render() (each event re-checked by its own sim's sanity())."""
    games = spec.get("_games")
    if games is None:
        return {"ok": False, "problems": ["render() has not run for this spec"], "pacing_ok": False}
    bad = [g for g in games if not g["ok"]]
    slow = [g for g in games if not g["pacing_ok"]]
    rep = {"ok": not bad, "games": len(games), "bad_games": bad, "slow_games": len(slow),
           "pacing_ok": len(slow) <= max(1, len(games) // 5), "climax_ok": True,
           "climax_note": "points rise x2/x3 per phase, cuts after each phase, final four reset to 0"}
    if not rep["pacing_ok"]:
        rep["ok"] = False
        rep["problems"] = [f"{len(slow)} events failed their pacing check"]
    return rep


if __name__ == "__main__":
    spec = prepare(json.load(open(sys.argv[1])))
    info = render(spec, sys.argv[2])
    print(json.dumps({k: v for k, v in info.items() if k != "games"}, indent=1))
    print(json.dumps(sanity(spec), indent=1))
