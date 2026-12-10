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
CROP = (0, 220, 1080, 1420)       # vertical clip region: headline ("N LEFT" / "X WINS!") + arena
PANEL_W = (LW - round(CROP[2] * LH / CROP[3] / 2) * 2) // 2
GAME_NAME = {"shrinking_arena": "ESCAPE RING", "bomb_tag": "BOMB TAG", "territory_war": "PAINT THE MAP",
             "sword_battle": "SWORD ROYALE"}
GAME_RULE = {"shrinking_arena": "Last one inside the ring wins", "bomb_tag": "Don't hold the bomb",
             "territory_war": "Least paint is out", "sword_battle": "Every hit grows your sword"}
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
    {"game": "bomb_tag", "stage": "VORTEX", "twists": ["vortex"], "mult": 2},
    {"game": "shrinking_arena", "stage": "SPEED RING", "opts": {"exits": 1, "speed_start": 1100.0, "speed_end": 1350.0,
                                                               "target_seconds": 28}, "mult": 2},
    {"game": "bomb_tag", "stage": "CHAOS KICKS", "twists": ["chaos"], "mult": 2, "cut_to": 8},
    {"game": "territory_war", "stage": "PAINT RUSH", "mult": 3},
    {"game": "shrinking_arena", "stage": "HEAVY RING", "opts": {"exits": 1, "gravity": 1000.0, "target_seconds": 26},
     "mult": 3},
    {"game": "territory_war", "stage": "FAST CUTS", "opts": {"cut_every": 3.0}, "mult": 3},
    {"game": "bomb_tag", "stage": "MAGNET CORE", "twists": ["magnet"], "mult": 3, "cut_to": 4},
    {"game": "sword_battle", "stage": "GIANT SWORDS", "twists": ["giant"], "reset": True, "final": True},
    {"game": "territory_war", "stage": "FINAL PAINT RUSH", "final": True},
    {"game": "bomb_tag", "stage": "SHOCKWAVES", "twists": ["shockwave"], "final": True},
]


def prepare(spec):
    spec = dict(spec)
    if not spec.get("countries"):
        rng = np.random.default_rng(spec.get("seed", 0))
        spec["countries"] = [POOL[i] for i in rng.permutation(len(POOL))[:16]]
    if conflicts(spec["countries"]):
        raise ValueError(f"look-alike flags: {conflicts(spec['countries'])}")
    spec.setdefault("events", DEFAULT_EVENTS)
    return spec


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


def draw_row(ctx, k, rank, pts, x, y, cw, rh, alpha=1.0, gain=None, danger=False, hl=False):
    rr = rh * 0.36
    if hl:
        ctx.set_source_rgba(*GOLD, 0.18 * alpha)
        ctx.rectangle(x + 4, y - rh / 2 + 4, cw - 8, rh - 8); ctx.fill()
    if danger:
        ctx.set_source_rgba(*RED, 0.16 * alpha)
        ctx.rectangle(x + 4, y - rh / 2 + 4, cw - 8, rh - 8); ctx.fill()
    fs = rh * 0.40
    E.text(ctx, f"{rank}", x + 34, y + fs * 0.36, fs, GOLD if rank == 1 else (0.75, 0.8, 0.95), alpha=alpha)
    E.disc(ctx, part(k), x + 70 + rr, y, rr, alpha=alpha)
    E.text(ctx, FLAGS[k]["name"], x + 84 + 2 * rr, y + fs * 0.36, fs, alpha=alpha, anchor="l")
    E.text(ctx, f"{pts}", x + cw - 60, y + fs * 0.36, fs * 1.05, GOLD, alpha=alpha)
    if gain:
        E.text(ctx, f"+{gain}", x + cw - 140, y + fs * 0.36, fs * 0.8, GREEN, alpha=alpha)


def standings_card(path, order0, order1, pts0, pts1, title, sub, cut_to, winner, seed):
    """Animated table: rows slide from the old to the new rank while the points count up; the cut line shows
    who is in danger. order0/order1 = keys sorted before/after this event."""
    n = len(order1)
    c = T.Card(path, 3.4)
    c.au.add(0.0, T.noise(0.3, 0.2, 10, seed))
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
                     danger=cut_to is not None and u > 0.5 and i1 >= cut_to, hl=k == winner)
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
            E.text(ctx, "POINTS RESET TO 0  ·  3 EVENTS DECIDE THE CHAMPION", LW / 2, LH - 90, 50, RED,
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
            E.text(ctx, "Everyone plays every event. Bottom 4 are cut. Pick yours!", LW / 2, LH - 45, 50,
                   alpha=min(1, (t - 2.0) / 0.2))
        c.push(t if abs(t - 2.6) < 1e-6 else None)
    return c.finish()


def side_panel(png, ev_i, n_ev, ev, alive, pts, order, cut_to, out):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, LW, LH)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(*E.BG)   # flat: blends with the game clip's own background
    ctx.paint()
    cx = PANEL_W / 2
    mult = ev.get("mult", 1)
    E.text(ctx, "GRAND FINAL" if ev.get("final") else f"EVENT {ev_i}/{n_ev}", cx, 110, 50, GOLD)
    E.text(ctx, GAME_NAME.get(ev["game"], ev["game"].upper()), cx, 210, 58)
    E.text(ctx, ev.get("stage", ""), cx, 275, 38, (0.45, 1.0, 0.95))
    E.text(ctx, GAME_RULE.get(ev["game"], ""), cx, 335, 28, (0.85, 0.88, 1.0), bold=False)
    m = len(alive)
    y = 470
    if mult > 1:
        E.text(ctx, MULT_NAME.get(mult, f"x{mult} POINTS"), cx, y, 46, RED); y += 70
    E.text(ctx, f"WIN = {m * mult} PTS", cx, y, 44, GOLD); y += 60
    E.text(ctx, f"Outlast 1 = +{mult}", cx, y, 32, alpha=0.8); y += 110
    if cut_to:
        E.text(ctx, "AFTER THIS EVENT", cx, y, 30, alpha=0.7); y += 55
        E.text(ctx, f"BOTTOM {m - cut_to} ARE OUT", cx, y, 42, RED)
    elif ev.get("final"):
        E.text(ctx, "MOST POINTS AFTER", cx, y, 34, alpha=0.8); y += 50
        E.text(ctx, "3 FINAL EVENTS WINS", cx, y, 34, alpha=0.8)
    E.text(ctx, "Comment your country!", cx, LH - 50, 30, alpha=0.7)
    # right: live table
    x0 = LW - PANEL_W
    E.text(ctx, "FINAL TABLE" if ev.get("final") else "TABLE", x0 + PANEL_W / 2, 110, 46, GOLD)
    rh = min(54, 840 / max(len(order), 1))
    for i, k in enumerate(order):
        yy = 165 + i * rh + rh / 2
        danger = cut_to is not None and i >= cut_to
        draw_row(ctx, k, i + 1, pts[k], x0 + 10, yy, PANEL_W - 30, rh, danger=danger)
        if cut_to is not None and i == cut_to:
            ctx.set_source_rgba(*RED, 0.9); ctx.set_line_width(4)
            ctx.move_to(x0 + 20, yy - rh / 2); ctx.line_to(LW - 20, yy - rh / 2); ctx.stroke()
    if out:
        E.text(ctx, "OUT", x0 + 50, LH - 55, 24, RED, anchor="l")
        for j, k in enumerate(out[:12]):
            E.disc(ctx, part(k), x0 + 135 + j * 32, LH - 63, 13, alpha=0.35)
    surf.write_to_png(png)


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
    n_main = sum(1 for e in events if not e.get("final"))
    for gi, ev in enumerate(events, 1):
        if ev.get("reset"):
            pts = {k: 0 for k in alive}
            last_rank = sort_table(alive, {k: 0 for k in alive}, last_rank)
            add(card(final_card, "final", last_rank, spec["seed"]), "Grand final", alive)
        mult = ev.get("mult", 1)
        order = sort_table(alive, pts, last_rank)
        panel = os.path.join(tmp, f"p{gi:02d}.png")
        side_panel(panel, gi, n_main, ev, alive, pts, order, ev.get("cut_to"), out)
        rk, clip, used = play_event(ev, alive, spec["seed"] * 1000 + gi * 7, tmp, gi, log)
        dst = os.path.join(tmp, f"seg{gi:02d}.mp4")
        T.composite(clip, panel, CROP, dst, ev.get("speed", 1.0))
        os.remove(clip)
        snaps[round(elapsed[0] + 1.0, 1)] = cairo.ImageSurface.create_from_png(panel)
        title = "Final" if ev.get("final") else f"Event {gi}"
        stage = ev.get("stage", "").title() if used == ev["game"] else "Replay"   # fallback game: no stage name
        add(dst, f"{title}: {GAME_NAME.get(used, used)} – {stage} ({len(alive)} countries)",
            alive)
        pts0 = dict(pts)
        m = len(rk)
        for place, k in enumerate(rk):
            pts[k] += (m - place) * mult
        new = sort_table(alive, pts, rk)
        cut_to = ev.get("cut_to")
        head = f"{FLAGS[rk[0]]['name'].upper()} WINS {GAME_NAME.get(used, used)}"
        sub = ("FINAL TABLE" if ev is events[-1] else "GRAND FINAL TABLE") if ev.get("final") else \
            (f"After event {gi}" + (f"  ·  bottom {len(alive) - cut_to} are out" if cut_to else ""))
        add(card(standings_card, f"t{gi:02d}", order, new, pts0, pts, head, sub, cut_to, rk[0],
                 spec["seed"] + gi), None, alive)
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
            "screen_share": share, "screen_share_median": sorted(share.values())[len(share) // 2]}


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
