"""Thumbnail experiments (owner 2026-12-10: "サムネも収益につながるように試行錯誤していこう").

Why: for long-form (the revenue route) the thumbnail decides click-through rate (CTR) on home/suggested/search,
and CTR x watch time decides how far YouTube pushes a video. YouTube Studio's "Test & Compare" is not in the API,
so we run our own test that needs no Claude and no owner:

  * At upload, produce.py renders every thumbnail STYLE for the video (videos/<id>/thumbs/<style>.jpg).
  * SWITCHBACK test inside each video: for the first TEST_DAYS Pacific days after publishing, the thumbnail
    alternates daily between the CHAMPION style and one CHALLENGER (which one goes first alternates by video, so
    "day 1 is the big day" cancels out). Each video is its own control: same title, same content, same age range.
    rotate() (called by every produce run) switches it at the Pacific day boundary and logs every switch.
  * pipeline/reach.py pulls daily per-video thumbnail impressions + CTR (YouTube Reporting API,
    channel_reach_basic_a1) and daily views/avg view duration into results/reach.json.
  * evaluate() credits each Pacific day to the style that was up >= 80 % of that day, pools clicks/impressions
    per style over all tested videos and decides (z-test, see decide()):
      - challenger wins (CTR >= +10 % relative, z >= 1.64, and its viewers still watch >= 90 % as long, i.e. not
        clickbait) -> it becomes the champion; the old champion goes back to the end of the challenger list;
      - challenger clearly loses or nothing is clear after MAX_VIDEOS videos -> next challenger.
    After a video's test window the better style for THAT video stays on it for good.
  * Every decision is appended to thumbs/state.json "history"; review.py prints report() for the planner, who
    adds new styles (STYLES below) when the challenger list runs low. Change only the style per test.

Shorts: the Shorts feed shows no thumbnail (channel tab, search and home do), and custom Shorts thumbnails may be
refused before YPP. Same machinery with two frame styles; if YouTube refuses, Shorts are paused for 7 days and
retried (state "short".paused_until).

    python pipeline/thumbs.py report             # what is being tested, results so far
    python pipeline/thumbs.py demo out_dir       # render every style with sample flags (for a look)
"""
import datetime as dt
import glob
import json
import math
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "thumbs", "state.json")
REACH = os.path.join(ROOT, "results", "reach.json")
PT = dt.timezone(dt.timedelta(hours=-8))   # reach report dates are Pacific days (PST; PDT drift of 1 h is fine)
TEST_DAYS = {"long": 10, "short": 6}
MIN_DAY_SHARE = 0.8      # a day counts for a style only if that style was up this much of it
MIN_IMPR = {"long": 2000, "short": 3000}   # per arm, pooled, before any decision
MAX_VIDEOS = {"long": 4, "short": 8}       # a challenger gets this many videos to prove itself
WIN_LIFT, WIN_Z, AVD_GUARD = 0.10, 1.64, 0.90

# style -> one line on what it tests (keep in sync with the renderers below). A style is a LAYOUT; the picture is
# always this video's own: background = its busiest moments (best_moments), headline/colour/flags per video (Look),
# and make_all re-rolls anything that looks like a recent video's thumbnail (ahash).
STYLES = {
    "long": {
        "question": "flags ring around a golden '?', white headline (the original layout)",
        "versus": "two giant tilted flags + lightning VS, big outlined headline",
        "action": "the video's busiest moment, zoomed, + huge yellow outlined headline",
        "big_number": "giant participant count ('16') beside a flag grid + '1 WINNER'-type line",
    },
    "short": {
        "hook": "the ~1 s hook frame (question + every participant)",
        "action": "the Short's busiest mid-video moment + big outlined headline",
        "closeup": "same as action but zoomed 1.4x (arena still whole, no flag cut at the edge) (one factor: closeness; planner 2026-12-11)",
    },
}
DEFAULT_STATE = {
    "long": {"champion": "question", "challengers": ["versus", "action", "big_number"], "trial": None,
             "history": []},
    "short": {"champion": "hook", "challengers": ["action", "closeup"], "trial": None, "history": [], "paused_until": None},
}


# ------------------------------------------------------------------ state
def load_state():
    if os.path.exists(STATE):
        st = json.load(open(STATE))
        for k, v in DEFAULT_STATE.items():
            st.setdefault(k, json.loads(json.dumps(v)))
        return st
    return json.loads(json.dumps(DEFAULT_STATE))


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w"), indent=1, ensure_ascii=False)


def kind_of(item):
    return "long" if item.get("format") == "long" else "short"


def plan(kind, made, n_tested):
    """(first, second) styles for a new video: champion vs the current challenger, order alternating."""
    st = load_state()[kind]
    champ = st["champion"] if st["champion"] in made else next(iter(made))
    ch = st.get("trial") or next((c for c in st["challengers"] if c in made and c != champ), None)
    if not ch:
        return [champ]
    return [champ, ch] if n_tested % 2 == 0 else [ch, champ]


# ------------------------------------------------------------------ drawing
def _outlined(ctx, s, x, y, size, fill=(1, 0.86, 0.1), stroke=(0, 0, 0), width=None, max_w=None):
    import cairo
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)
    e = ctx.text_extents(s)
    if max_w and e.width > max_w:
        size *= max_w / e.width
        ctx.set_font_size(size)
        e = ctx.text_extents(s)
    ctx.new_path()
    ctx.move_to(x - e.width / 2 - e.x_bearing, y)
    ctx.text_path(s)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_source_rgb(*stroke)
    ctx.set_line_width(width or size * 0.16)
    ctx.stroke_preserve()
    ctx.set_source_rgb(*fill)
    ctx.fill()
    ctx.new_path()


def _burst(ctx, cx, cy, w, h, inner, outer, rays=18):
    import cairo
    g = cairo.RadialGradient(cx, cy, 30, cx, cy, max(w, h))
    g.add_color_stop_rgb(0, *inner)
    g.add_color_stop_rgb(1, *outer)
    ctx.set_source(g)
    ctx.paint()
    ctx.set_source_rgba(1, 1, 1, 0.10)
    for i in range(rays):
        a0 = 2 * math.pi * i / rays
        ctx.move_to(cx, cy)
        ctx.arc(cx, cy, 2 * max(w, h), a0, a0 + math.pi / rays)
        ctx.close_path()
        ctx.fill()


def action_time(info, dur):
    """Middle of a game in the middle chapter (fallback when frame analysis fails)."""
    ch = [c[0] for c in info.get("chapters") or [] if isinstance(c, (list, tuple))] + [dur]
    if len(ch) >= 4:
        i = (len(ch) - 1) // 2
        return ch[i] + 0.45 * (ch[i + 1] - ch[i])
    return dur * 0.42


def _parts(keys):
    sys.path.insert(0, os.path.join(ROOT, "sims"))
    import engine as E
    from flags import FLAGS
    return E, [{"name": FLAGS[k]["name"], "flag": k, "rgb": E.hex2rgb(FLAGS[k]["accent"])} for k in keys if k in FLAGS]


TOP = ["US", "GB", "CA", "AU", "DE", "FR", "SE", "NO", "NL", "DK", "FI", "IE"]   # biggest target markets
# Every video gets its own picture (owner 2026-12-10: "毎回違うサムネ／動画内のいいシーンを"): the background is this
# video's own best moment, and headline / colour / featured flags are drawn per video (seeded by the item id), so
# two videos never share a thumbnail. Within one video the headline is the same for every style (fair A/B).
HEADLINES = {
    "long": ["WHO WINS?", "ONLY 1 SURVIVES", "WHO TAKES THE CROWN?", "LAST ONE STANDING?", "PICK YOUR COUNTRY",
             "{n} ENTER. 1 WINS.", "NOBODY SAW THIS COMING", "WHO GOES ALL THE WAY?"],
    "short": ["WHO WINS?", "PICK ONE!", "PICK YOURS!", "WAIT FOR IT...", "WHO MAKES IT?"],   # true for any format
}
SUBS = ["1 WINNER", "1 CHAMPION", "1 CROWN", "0 MERCY"]
HUES = [(1.0, 0.55, 0.1), (0.95, 0.15, 0.35), (0.1, 0.65, 1.0), (0.55, 0.2, 0.95), (0.1, 0.85, 0.45),
        (1.0, 0.8, 0.1), (0.0, 0.85, 0.85)]


# What THIS video promises (owner 2026-12-10: "なんとなく一緒のじゃなくて、この動画見てみたいってなるように"):
# the thumbnail headline names the video's own hook, in this order: hand-written meta.thumb_text > its twist(s)
# ("LOW GRAVITY ZONE!") > its special rule (labels.rule "comeback: ...") > league stakes ("#1 vs #2") > the
# format's promise (SIM_HOOK). A kicker pill says the series context ("MATCHDAY 5", "NEW TWIST", "16 COUNTRIES").
# The source is stored per video (thumb_test.hook.source) and report() compares CTR by source, so a kind of
# headline that does not get clicks is found and rewritten.
SIM_HOOK = {
    "marble_race": ["OUTRUN THE LAVA!", "LAVA IS COMING!", "RACE THE LAVA!"],
    "bomb_tag": ["DON'T HOLD THE BOMB!", "WHO GETS KNOCKED OUT?", "PASS IT OR POP!"],
    "sword_battle": ["EVERY HIT = BIGGER SWORD", "SWORDS GROW ON HIT!", "WHOSE SWORD WINS?"],
    "territory_war": ["PAINT THE WHOLE MAP!", "WHO PAINTS THE MOST?", "STEAL THEIR TILES!"],
    "shrinking_arena": ["THE ARENA SHRINKS!", "DON'T FALL OUT!", "LAST ONE INSIDE WINS"],
    "survival_ring": ["DON'T FALL OUT!", "LAST BALL INSIDE WINS", "THE GAP IS HUNGRY!"],
    "clone_clash": ["1 BOUNCE = 1 CLONE", "WHO RUNS OUT FIRST?", "CLONE WAR!"],
    "ring_escape": ["FIRST ONE OUT WINS!", "BREAK OUT OF 3 RINGS!", "WHO ESCAPES FIRST?"],
    "law_duel": ["WHICH RULE WINS?", "WHO FILLS IT FIRST?", "BIG VS MANY!"],
    "floor_dive": ["EVERY BREAK = POWER x2", "WHO BREAKS OUT FIRST?", "SMASH THROUGH THE GLASS!"],
    "block_war": ["PICK A BLOCK!", "WHICH BLOCK WINS?", "LAST PLACE = GOLD PICK!"],
    "grand_prix_long": ["15 EVENTS. 1 CHAMPION", "EVERY COUNTRY. EVERY EVENT.", "WHO SURVIVES THE CUTS?"],
    "tournament_long": ["KNOCKOUT TOURNAMENT", "LOSE ONCE = OUT", "WHO TAKES THE CROWN?"],
}
RULE_HOOK = [("comeback", "LOSING = STRONGER!"), ("grow", "HITS MAKE IT GROW!"), ("revenge", "REVENGE MODE!")]
# Question hooks (autopilot lever "qhook", owner OK 2026-12-19, thread 2Dと3Dの伸び方の違いを分析): the 3D lab's two
# breakouts (~3,000 views) were "will the nails / the blade go through it?" = an open question readable in frame 1.
# Same idea for 2D: the frame-1 headline asks the outcome question instead of stating the rule. Honest (the video
# answers it), no winner spoiler. spec.hook_style == "question" switches it on (cold open headline + sim hook line).
SIM_QUESTION = {
    "marble_race": ["CAN ANYONE OUTRUN THE LAVA?", "WHO ESCAPES THE LAVA?", "WHO MAKES IT OUT?"],
    "bomb_tag": ["WHO GETS STUCK WITH IT?", "WHO HOLDS IT LAST?", "WHO SURVIVES THE BOMB?"],
    "sword_battle": ["WHOSE SWORD GETS HUGE?", "CAN THE SMALL ONE WIN?", "WHO GETS THE LAST HIT?"],
    "territory_war": ["WHO PAINTS THE MOST?", "WHO TAKES THE MAP?", "CAN ANYONE COME BACK?"],
    "shrinking_arena": ["WHO STAYS INSIDE?", "WHO FALLS OUT LAST?", "CAN YOUR PICK SURVIVE?"],
    "survival_ring": ["WHO STAYS INSIDE?", "WHO FALLS OUT LAST?", "CAN YOUR PICK SURVIVE?"],
    "clone_clash": ["WHO RUNS OUT FIRST?", "CAN 1 BEAT A CLONE ARMY?", "WHO CLONES FASTER?"],
    "ring_escape": ["WHO ESCAPES FIRST?", "CAN ANYONE BREAK OUT?", "WHO GETS OUT FIRST?"],
    "law_duel": ["WHICH RULE WINS?", "WHICH LAW WINS?", "WHO FILLS IT FIRST?"],
    "floor_dive": ["WHO HITS THE BOTTOM FIRST?", "HOW FAST CAN IT SMASH DOWN?", "WHO BREAKS THROUGH?"],
    "block_war": ["WHICH BLOCK WINS?", "PICK A BLOCK. WHO WINS?", "WHO TAKES THE MAP?"],
}
RULE_QUESTION = {"rule": {"comeback": "CAN LOSING MAKE YOU WIN?", "grow": "HOW BIG DOES IT GET?",
                          "revenge": "WHO GETS REVENGE?"}}


def question_of(item, headline, source, rng):
    """Question form of a hook (spec.hook_style == "question"); custom / league hooks are kept."""
    if source in ("custom", "league") or headline.endswith("?"):
        return headline
    if source == "twist":
        return ("WHO SURVIVES " + headline.rstrip("!") + "?") if len(headline) <= 18 else headline.rstrip("!") + "?"
    if source == "rule":
        rule = str((item.get("labels") or {}).get("rule") or "").lower()
        for word, q in RULE_QUESTION["rule"].items():
            if word in rule:
                return q
    sim = item.get("sim", "")
    if sim in SIM_QUESTION:   # fresh rng per video: the cold-open headline and the sim's own line agree
        import random
        return random.Random(str(item.get("id"))).choice(SIM_QUESTION[sim])
    return "WHO MAKES IT?"


def hook_of(item, info, rng):
    """(headline, kicker, source) for this video."""
    h, k, src = _hook_of(item, info, rng)
    if ((item.get("spec") or {}).get("hook_style") or (info.get("spec") or {}).get("hook_style")) == "question":
        h = question_of(item, h, src, rng)
    return h, k, src


def _hook_of(item, info, rng):
    sys.path.insert(0, os.path.join(ROOT, "sims"))
    meta, labels = item.get("meta") or {}, item.get("labels") or {}
    spec = item.get("spec") or {}
    rspec = info.get("spec") or {}
    keys = [k for k in rspec.get("countries") or [] if k]
    md = (info.get("league") or {}).get("matchday")
    kicker = f"MATCHDAY {md}" if md else (f"{len(keys)} COUNTRIES" if kind_of(item) == "long" and keys else None)
    if meta.get("thumb_text"):
        return meta["thumb_text"], kicker, "custom"
    tw = spec.get("twists") or rspec.get("twists") or []
    tw = [tw] if isinstance(tw, str) else list(tw)
    if tw:
        try:
            from engine import TWISTS
            names = [TWISTS[t]["name"] for t in tw if t in TWISTS]
        except Exception:  # noqa: BLE001
            names = [t.replace("_", " ").upper() for t in tw]
        if names:
            return " + ".join(names) + "!", kicker or "NEW TWIST", "twist"
    rule = str(labels.get("rule") or "").lower() if kind_of(item) == "short" else ""
    for word, line in RULE_HOOK:
        if word in rule:
            return line, kicker, "rule"
    before = (info.get("league") or {}).get("table_before") or []
    leader = before[0][0] if md and before and isinstance(before[0], (list, tuple)) else None
    if leader in keys and before[0][1] > 0:   # the table leader plays today: will it hold on?
        from flags import FLAGS
        return f"CAN ANYONE STOP {FLAGS[leader]['name'].upper()}?", kicker, "league"
    sim = item.get("sim", "")
    if sim in SIM_HOOK:
        return rng.choice(SIM_HOOK[sim]), kicker, "format"
    return rng.choice(HEADLINES[kind_of(item)]).format(n=len(keys)), kicker, "generic"


def _pill(c, text, x, y, size=40, fill=(0.86, 0.1, 0.15)):
    """Small red label (series context) in a corner."""
    import cairo
    if not text:
        return
    c.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(size)
    e = c.text_extents(text)
    w, h = e.width + size, size * 1.6
    c.new_path()
    c.rectangle(x, y, w, h)
    c.set_source_rgb(*fill)
    c.fill()
    c.move_to(x + size / 2 - e.x_bearing, y + h / 2 + e.height / 2)
    c.set_source_rgb(1, 1, 1)
    c.show_text(text)
    c.new_path()


class Look:
    """Per-video design choices (deterministic from the video id; `salt` re-rolls when a look repeats)."""
    def __init__(self, item, keys, salt=0, info=None):
        import random
        rng = random.Random(f"{item.get('id', '')}/{salt}")
        self.headline, self.kicker, self.source = hook_of(item, info or {}, rng)
        self.sub = rng.choice(SUBS)
        self.hue = rng.choice(HUES)
        top = [k for k in keys if k in TOP]
        pool = top if len(top) >= 2 else list(keys)
        self.pair = rng.sample(pool, 2) if len(pool) >= 2 else list(pool)
        table = [row[0] if isinstance(row, (list, tuple)) else row.get("code") if isinstance(row, dict) else row
                 for row in ((info or {}).get("league") or {}).get("table_before") or []]
        rivals = [k for k in table if k in keys][:2]
        if len(rivals) == 2:   # league: the two best-placed teams in this matchday = the rivalry to show
            self.pair = rivals
        self.order = rng.sample(list(keys), len(keys))
        self.tilt = rng.uniform(-0.25, 0.25)
        self.flip = rng.random() < 0.5
        self.ink = rng.choice([(1, 0.86, 0.1), (1, 1, 1), (0.3, 0.95, 1.0), (1, 0.45, 0.2)])


def _bg_frame(c, frame_png, W, H, hue, dark=0.55):
    """This video's own best moment as the background, darkened and tinted in the video's colour."""
    import cairo
    if frame_png and os.path.exists(frame_png):
        s = cairo.ImageSurface.create_from_png(frame_png)
        # zoom into the game area (centre) and soften it, so the flags/headline in front stay readable
        sm = cairo.ImageSurface(cairo.FORMAT_RGB24, W // 8, H // 8)
        cs = cairo.Context(sm)
        k = max(W / s.get_width(), H / s.get_height()) * 2.3 / 8
        cs.translate(W / 16 - s.get_width() * 0.5 * k, H / 16 - s.get_height() * 0.55 * k)
        cs.scale(k, k)
        cs.set_source_surface(s)
        cs.paint()
        c.save()
        c.scale(8, 8)
        c.set_source_surface(sm)
        c.get_source().set_filter(cairo.FILTER_GOOD)
        c.paint()
        c.restore()
    else:
        c.set_source_rgb(0.05, 0.05, 0.1)
        c.paint()
    g = cairo.RadialGradient(W / 2, H / 2, 50, W / 2, H / 2, W * 0.8)
    g.add_color_stop_rgba(0, *hue, 0.35)
    g.add_color_stop_rgba(1, 0, 0, 0, dark + 0.25)
    c.set_source(g)
    c.paint()
    c.set_source_rgba(0, 0, 0, dark * 0.5)
    c.paint()
    c.set_source_rgba(1, 1, 1, 0.07)   # light rays
    for i in range(16):
        a0 = 2 * math.pi * i / 16
        c.move_to(W / 2, H / 2)
        c.arc(W / 2, H / 2, 2 * W, a0, a0 + math.pi / 16)
        c.close_path()
        c.fill()


def _versus(path, keys, look, frame=None):
    import cairo
    E, _ = _parts(keys)
    _, pair = _parts(look.pair)
    _, rest = _parts([k for k in look.order if k not in look.pair])
    W, H = 1280, 720
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    c = cairo.Context(s)
    _bg_frame(c, frame, W, H, look.hue)
    for i, p in enumerate(rest[:8]):   # the rest of the field, small, along the top
        E.disc(c, p, W / 2 + (i - 3.5) * 92, 70, 38)
    for p, x, ang in ((pair[0], 330, -0.18 + look.tilt), (pair[1], 950, 0.18 - look.tilt)):
        c.save(); c.set_source_rgba(0, 0, 0, 0.45); c.arc(x + 12, 382, 215, 0, 2 * math.pi); c.fill(); c.restore()
        E.disc(c, p, x, 370, 215)   # flags stay upright (flag respect rule)
    pts = [(640, 210), (585, 380), (650, 360), (600, 540), (720, 330), (655, 350), (700, 210)]  # lightning bolt
    c.move_to(*pts[0])
    for q in pts[1:]:
        c.line_to(*q)
    c.close_path()
    c.set_source_rgb(1, 1, 1); c.fill_preserve(); c.set_source_rgb(0, 0, 0); c.set_line_width(8); c.stroke()
    _outlined(c, "VS", 645, 420, 150, fill=(1, 1, 1), width=18)
    _outlined(c, look.headline, W / 2, 680, 120, fill=look.ink, max_w=W * 0.92, width=20)
    _pill(c, look.kicker, 14, 14, size=28)
    s.write_to_png(path)


def _big_number(path, keys, look, frame=None):
    import cairo
    E, ps = _parts(look.order)
    W, H = 1280, 720
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    c = cairo.Context(s)
    _bg_frame(c, frame, W, H, look.hue)
    nx, gx = (950, 0) if look.flip else (330, 640)   # number left or right, flag grid on the other side
    for i, p in enumerate(ps[:16]):
        col, row = i % 4, i // 4
        E.disc(c, p, 125 + gx + col * 128, 85 + row * 128, 60)
    _outlined(c, str(len(ps)), nx, 520, 470, fill=look.ink, width=30)
    _outlined(c, "COUNTRIES" if all(p["flag"] for p in ps) else "PLAYERS", nx, 640, 92, fill=(1, 1, 1), width=14)
    _outlined(c, look.headline if look.source != "generic" else look.sub, gx + 317, 680, 80,
              fill=(1, 0.3, 0.25), width=12, max_w=560)
    if look.kicker and not look.kicker.endswith("COUNTRIES"):
        _pill(c, look.kicker, 24, 24)
    s.write_to_png(path)


def _question(path, keys, look, frame=None):
    """The original style (flags ring + golden '?'), now over this video's own best moment."""
    import cairo
    E, ps = _parts(look.order)
    W, H = 1280, 720
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    c = cairo.Context(s)
    _bg_frame(c, frame, W, H, look.hue, dark=0.7)
    n = len(ps)
    for i, p in enumerate(ps):
        a = -math.pi / 2 + 2 * math.pi * i / n + look.tilt
        E.disc(c, p, W / 2 + 470 * math.cos(a), 400 + 215 * math.sin(a), 50)
    c.set_source_rgb(1.0, 0.82, 0.25)
    c.arc(W / 2, 400, 125, 0, 2 * math.pi); c.fill()
    _outlined(c, "?", W / 2, 465, 180, fill=E.BG, stroke=(1.0, 0.82, 0.25), width=2)
    _outlined(c, look.headline, W / 2, 105, 84, fill=(1, 1, 1), width=12, max_w=W * 0.9)
    _pill(c, look.kicker, 24, 640, size=34)
    s.write_to_png(path)


def _frame(mp4, at, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", mp4, "-frames:v", "1",
                    "-vf", "eq=saturation=1.35:contrast=1.08", out], check=True, timeout=120)
    return out


def best_moments(mp4, lo, hi, k=4, region=(0.0, 1.0, 0.0, 1.0), gap=6.0):
    """Times of the k busiest moments between lo and hi seconds: sustained motion (a frame differs from BOTH its
    neighbours, so a cut to a title/standings card does not count) + colour contrast. Never the ending (spoiler):
    callers keep hi before the final."""
    import numpy as np
    fps, w, h = 4, 96, 54
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{lo:.2f}", "-t", f"{max(hi - lo, 1):.2f}",
                          "-i", mp4, "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, timeout=600).stdout
    f = np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.float32)
    x0, x1, y0, y1 = int(region[0] * w), int(region[1] * w), int(region[2] * h), int(region[3] * h)
    f = f[:, y0:y1, x0:x1]
    if len(f) < 3:
        return [lo]
    d = np.abs(np.diff(f, axis=0)).mean(axis=(1, 2))
    motion = np.minimum(d[:-1], d[1:])                 # frame i+1 vs both neighbours
    contrast = f[1:-1].std(axis=(1, 2))
    score = motion / (motion.mean() + 1e-6) + 0.3 * contrast / (contrast.mean() + 1e-6)
    out = []
    for i in np.argsort(-score):
        t = lo + (i + 1) / fps
        if all(abs(t - u) >= gap for u in out):
            out.append(round(float(t), 2))
        if len(out) >= k:
            break
    return out


def _action(path, mp4, at, text, size, zoom=1.0, focus=(0.5, 0.5), kicker=None):
    """Real frame, zoomed on the action (long-form: the game sits small in the middle of the 16:9 layout)."""
    import cairo
    _frame(mp4, at, path)
    s = cairo.ImageSurface.create_from_png(path)
    if s.get_width() != size[0] or zoom != 1.0:   # scale/crop to the target size
        t = cairo.ImageSurface(cairo.FORMAT_RGB24, *size)
        c = cairo.Context(t)
        k = max(size[0] / s.get_width(), size[1] / s.get_height()) * zoom
        c.translate(size[0] / 2 - s.get_width() * focus[0] * k, size[1] / 2 - s.get_height() * focus[1] * k)
        c.scale(k, k)
        c.set_source_surface(s); c.paint()
        s = t
    c = cairo.Context(s)
    W, H = size
    g = cairo.LinearGradient(0, H * 0.55, 0, H)
    g.add_color_stop_rgba(0, 0, 0, 0, 0); g.add_color_stop_rgba(1, 0, 0, 0, 0.75)
    c.set_source(g); c.paint()
    _outlined(c, text, W / 2, H * (0.9 if W > H else 0.86), W * (0.11 if W > H else 0.13), max_w=W * 0.92)
    _pill(c, kicker, 24, 24, size=40 if W > H else 54)
    s.write_to_png(path)


def _jpg(png, jpg):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", png, "-q:v", "3", jpg], check=True, timeout=60)
    os.remove(png)
    return jpg if os.path.getsize(jpg) < 2_000_000 else None   # API limit 2 MB


def ahash(img):
    """16x16 average hash (256 bools) of an image file."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", img, "-vf", "scale=16:16,format=gray", "-f",
                          "rawvideo", "-"], capture_output=True, check=True, timeout=60).stdout
    a = np.frombuffer(raw, np.uint8).astype(np.float32)
    return a > a.mean()


SAME = 30   # hash distance (of 256) below which two thumbnails count as "the same picture"


def recent_hashes(exclude_dir, n=40):
    out = []
    for d in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "thumbs")))[-n:]:
        if os.path.abspath(d) == os.path.abspath(exclude_dir):
            continue
        for f in glob.glob(os.path.join(d, "*.jpg")):
            try:
                out.append((f, ahash(f)))
            except Exception:  # noqa: BLE001
                pass
    return out


def too_similar(img, others):
    h = ahash(img)
    for f, o in others:
        if int((h != o).sum()) < SAME:
            return f
    return None


def make_all(item, info, mp4, outdir):
    """Render every style of this video's kind into outdir/<style>.jpg; returns {style: path}. Never raises.
    Each style uses a different one of this video's best moments, and any picture that looks like a recent
    video's thumbnail is re-rolled (other moment, colour, flags, headline) up to 3 times."""
    kind = kind_of(item)
    os.makedirs(outdir, exist_ok=True)
    keys = [k for k in (info.get("spec") or {}).get("countries") or [] if k]
    dur = float(info.get("duration") or 0)
    try:   # busy moments in the middle of the video (never the ending: no winner spoiler)
        if kind == "long":
            moments = best_moments(mp4, dur * 0.12, dur * 0.72, k=8, region=(0.3, 0.7, 0.15, 0.95))
        else:
            moments = best_moments(mp4, max(2.0, dur * 0.2), dur * 0.72, k=6, region=(0.0, 1.0, 0.25, 0.85), gap=2.0)
    except Exception as e:  # noqa: BLE001
        print("best_moments failed:", e)
        moments = [action_time(info, dur) if kind == "long" else dur * 0.45]
    frames = []
    for i, t in enumerate(moments):
        try:
            frames.append(_frame(mp4, t, os.path.join(outdir, f"_m{i}.png")))
        except Exception as e:  # noqa: BLE001
            print("frame failed:", t, e)
    others = recent_hashes(outdir)
    if kind == "long":
        styles = [("action", lambda p, lk, fr, t: _action(p, mp4, t, lk.headline, (1280, 720), zoom=1.9, focus=(0.5, 0.56),
                                                                   kicker=lk.kicker))]
        if len(keys) >= 2:
            styles += [("versus", lambda p, lk, fr, t: _versus(p, keys, lk, fr)),
                       ("big_number", lambda p, lk, fr, t: _big_number(p, keys, lk, fr)),
                       ("question", lambda p, lk, fr, t: _question(p, keys, lk, fr))]
    else:
        co = float((info.get("cold_open") or {}).get("seconds") or 0)   # skip the teaser: the real start
        styles = [("hook", lambda p, lk, fr, t: _frame(mp4, co + 1.0, p)),
                  ("action", lambda p, lk, fr, t: _action(p, mp4, t, lk.headline, (1080, 1920), kicker=lk.kicker)),
                  ("closeup", lambda p, lk, fr, t: _action(p, mp4, t, lk.headline, (1080, 1920), zoom=1.4,
                                                          focus=(0.5, 0.52), kicker=lk.kicker))]
    out = {}
    for si, (name, fn) in enumerate(styles):
        for salt in range(3):
            mi = (si + salt * len(styles)) % max(1, len(moments))   # each style its own moment
            look = Look(item, keys, salt, info)
            try:
                png = os.path.join(outdir, name + ".png")
                fn(png, look, frames[mi] if mi < len(frames) else None, moments[mi] if moments else dur * 0.45)
                j = _jpg(png, os.path.join(outdir, name + ".jpg"))
            except Exception as e:  # noqa: BLE001  (a missing style just isn't tested on this video)
                print("thumbnail style failed:", name, e)
                break
            clash = too_similar(j, others) if j else None
            if j and (not clash or name == "hook" or salt == 2):
                out[name] = j
                if clash:
                    print("thumbnail still close to", clash)
                others.append((j, ahash(j)))
                break
            print(f"thumbnail {name} looks like {clash}; re-rolling")
    for f in frames:
        if os.path.exists(f):
            os.remove(f)
    return out


# ------------------------------------------------------------------ assignment at upload
def tested_count(kind):
    n = 0
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        if (r.get("thumb_test") or {}).get("kind") == kind:
            n += 1
    return n


def start_test(item, info, mp4, folder):
    """Called by produce.post_one after the upload. Renders every style into <folder>/thumbs/ (folder = the
    item's queue folder, which then moves to videos/<id>). Returns (thumb_test dict, path of the first
    thumbnail) or (None, None)."""
    kind = kind_of(item)
    st = load_state()[kind]
    if kind == "short" and st.get("paused_until") and st["paused_until"] > dt.datetime.now(dt.timezone.utc).isoformat():
        return None, None
    made = make_all(item, info, mp4, os.path.join(folder, "thumbs"))
    if not made:
        return None, None
    arms = plan(kind, made, tested_count(kind))
    keys = [k for k in (info.get("spec") or {}).get("countries") or [] if k]
    lk = Look(item, keys, 0, info)
    test = {"kind": kind, "arms": arms, "current": arms[0], "log": [],
            "hook": {"headline": lk.headline, "kicker": lk.kicker, "source": lk.source},
            "files": {a: os.path.relpath(made[a], folder) for a in made}}   # relative to the video folder
    return test, made[arms[0]]


# ------------------------------------------------------------------ rotation (every produce run)
def _pday(t):
    return t.astimezone(PT).date()


def want(test, posted_at, now):
    """Style that should be up now; None when the test window is over (then the final style is set once)."""
    d = (_pday(now) - _pday(posted_at)).days
    if d >= TEST_DAYS[test["kind"]] or len(test["arms"]) < 2:
        return None
    return test["arms"][d % 2]


def due(now=None):
    """Result files whose thumbnail must change now (cheap: no network, no imports beyond json)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = json.load(open(f))
        t = r.get("thumb_test")
        if not t or t.get("done") or "youtube" not in r or t.get("errors", 0) >= 3:
            continue
        pa = dt.datetime.fromisoformat(r["posted_at"])
        if pa > now:
            continue
        w = want(t, pa, now)
        if w is None or w != t.get("current"):
            out.append(f)
    return out


def rotate(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    files = due(now)
    if not files:
        return
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import youtube
    for f in files:
        r = json.load(open(f))
        t = r["thumb_test"]
        pa = dt.datetime.fromisoformat(r["posted_at"])
        w = want(t, pa, now)
        if w is None:   # window over: keep this video's better style for good
            w = video_winner(r) or load_state()[t["kind"]]["champion"]
            if w not in t["files"]:
                w = t["current"]
            t["done"] = True
            t["final"] = w
            if w == t["current"]:
                json.dump(r, open(f, "w"), indent=1, ensure_ascii=False)
                continue
        try:
            youtube.set_thumbnail(r["youtube"]["video_id"], os.path.join(os.path.dirname(f), t["files"][w]))
            t["log"].append([now.isoformat(timespec="minutes"), w])
            t["current"] = w
        except Exception as e:  # noqa: BLE001
            t["errors"] = t.get("errors", 0) + 1
            t["last_error"] = str(e)[:200]
            t.pop("done", None)
        json.dump(r, open(f, "w"), indent=1, ensure_ascii=False)
        print("thumbnail", r["id"], "->", w)


def record_upload_error(kind, err):
    """Shorts custom thumbnails refused (pre-YPP): pause Shorts tests for a week, then try again."""
    if kind != "short":
        return
    st = load_state()
    st["short"]["paused_until"] = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)).isoformat()
    st["short"]["last_error"] = str(err)[:200]
    save_state(st)


# ------------------------------------------------------------------ evaluation
def _ts(s):
    t = dt.datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def day_styles(test, posted_at, now=None):
    """{pacific date iso: style} for days where one style was up >= MIN_DAY_SHARE of the day."""
    log = [(_ts(posted_at), test["arms"][0])]   # set at upload, live from publish
    for at, s in test["log"]:
        log.append((_ts(at), s))
    log.sort()
    out = {}
    end = now or dt.datetime.now(dt.timezone.utc)
    d0 = _pday(log[0][0])
    for i in range(TEST_DAYS[test["kind"]] + 1):
        day = d0 + dt.timedelta(days=i)
        a = dt.datetime.combine(day, dt.time(0), PT)
        b = a + dt.timedelta(days=1)
        if b > end:
            break
        share = {}
        for j, (t, s) in enumerate(log):
            t1 = log[j + 1][0] if j + 1 < len(log) else end
            lo, hi = max(a, t), min(b, t1)
            if hi > lo:
                share[s] = share.get(s, 0) + (hi - lo).total_seconds() / 86400
        if share and (not test.get("since") or day.isoformat() >= test["since"]):   # retrofitted tests
            s, v = max(share.items(), key=lambda kv: kv[1])
            if v >= MIN_DAY_SHARE:
                out[day.isoformat()] = s
    return out


def arms_for(r, reach, now=None):
    """{style: [impressions, clicks, views, watch_seconds]} for one video."""
    t = r["thumb_test"]
    vid = r["youtube"]["video_id"]
    rows = (reach.get("videos") or {}).get(vid) or {}
    out = {}
    for day, s in day_styles(t, r["posted_at"], now).items():
        x = rows.get(day)
        if not x:
            continue
        a = out.setdefault(s, [0, 0.0, 0, 0.0])
        a[0] += x.get("impr", 0)
        a[1] += x.get("impr", 0) * x.get("ctr", 0)
        a[2] += x.get("views", 0)
        a[3] += x.get("views", 0) * x.get("avd", 0)
    return out


def z_test(a, b):
    """z of CTR(a) - CTR(b) (two-proportion, pooled)."""
    (ia, ca), (ib, cb) = a, b
    if not ia or not ib:
        return 0.0
    p = (ca + cb) / (ia + ib)
    se = math.sqrt(max(p * (1 - p) * (1 / ia + 1 / ib), 1e-12))
    return (ca / ia - cb / ib) / se


def video_winner(r):
    reach = json.load(open(REACH)) if os.path.exists(REACH) else {}
    arms = arms_for(r, reach)
    if len(arms) < 2:
        return None
    (s1, a1), (s2, a2) = sorted(arms.items(), key=lambda kv: -(kv[1][1] / kv[1][0] if kv[1][0] else 0))
    return s1 if z_test(a1[:2], a2[:2]) >= WIN_Z else None


def decide(kind, champ, ch, pooled, n_videos):
    """'win' / 'lose' / 'no_data' (rotate, too few impressions) / None (keep testing) for challenger ch vs champion champ."""
    a, b = pooled.get(ch), pooled.get(champ)
    if not a or not b or min(a[0], b[0]) < MIN_IMPR[kind]:
        # not enough impressions to judge (Shorts: the feed shows no thumbnail, so impressions stay tiny)
        return "no_data" if n_videos >= MAX_VIDEOS[kind] else None
    ctr_a, ctr_b = a[1] / a[0], b[1] / b[0]
    z = z_test(a[:2], b[:2])
    avd_a = a[3] / a[2] if a[2] else 0
    avd_b = b[3] / b[2] if b[2] else 0
    if ctr_a >= ctr_b * (1 + WIN_LIFT) and z >= WIN_Z and (not avd_b or avd_a >= AVD_GUARD * avd_b):
        return "win"
    if z <= -WIN_Z or n_videos >= MAX_VIDEOS[kind]:
        return "lose"
    return None


def evaluate(write=True):
    """Pool every video of the current trial; promote/drop the challenger. Returns the report dict."""
    reach = json.load(open(REACH)) if os.path.exists(REACH) else {}
    st = load_state()
    rep = {}
    for kind in ("long", "short"):
        k = st[kind]
        champ = k["champion"]
        ch = k.get("trial") or next((c for c in k["challengers"] if c != champ), None)
        pooled, n = {}, 0
        per_video = []
        for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
            r = json.load(open(f))
            t = r.get("thumb_test")
            if not t or t.get("kind") != kind or set(t["arms"]) != {champ, ch}:
                continue
            n += 1
            arms = arms_for(r, reach)
            per_video.append({"id": r["id"], **{s: [a[0], round(a[1] / a[0], 4) if a[0] else None]
                                                for s, a in arms.items()}})
            for s, a in arms.items():
                p = pooled.setdefault(s, [0, 0.0, 0, 0.0])
                for i in range(4):
                    p[i] += a[i]
        verdict = decide(kind, champ, ch, pooled, n) if ch else None
        rep[kind] = {"champion": champ, "challenger": ch, "videos": n, "per_video": per_video,
                     "pooled": {s: {"impr": a[0], "ctr": round(a[1] / a[0], 4) if a[0] else None,
                                    "avd_s": round(a[3] / a[2], 1) if a[2] else None} for s, a in pooled.items()},
                     "verdict": verdict}
        if verdict and write:
            k["history"].append({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                                 "champion": champ, "challenger": ch, "verdict": verdict, "videos": n,
                                 "pooled": rep[kind]["pooled"]})
            k["challengers"] = [c for c in k["challengers"] if c not in (ch, champ)]
            if verdict == "win":
                k["champion"] = ch
                k["challengers"].append(champ)   # can be re-tested later against newer styles
            else:
                k["challengers"].append(ch)
            k["trial"] = None
        elif ch and write:
            k["trial"] = ch
    if write:
        save_state(st)
    return rep


def hook_ctr(min_impr=500):
    """Per kind: each tested video's overall CTR with its headline + source, the CTR by source, and the videos
    well below the median (< 70 %) = headlines that did not make people want THIS video."""
    import statistics
    reach = json.load(open(REACH)) if os.path.exists(REACH) else {}
    vids = {"long": [], "short": []}
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = json.load(open(f))
        t = r.get("thumb_test")
        if not t or "youtube" not in r:
            continue
        rows = (reach.get("videos") or {}).get(r["youtube"]["video_id"]) or {}
        impr = sum(x.get("impr", 0) for x in rows.values())
        if impr < min_impr:
            continue
        clicks = sum(x.get("impr", 0) * x.get("ctr", 0) for x in rows.values())
        h = t.get("hook") or {}
        vids[t["kind"]].append({"id": r["id"], "ctr": round(clicks / impr, 4), "impr": impr,
                                "headline": h.get("headline"), "source": h.get("source", "?")})
    out = {}
    for kind, vs in vids.items():
        if not vs:
            continue
        med = statistics.median(v["ctr"] for v in vs)
        by = {}
        for v in vs:
            by.setdefault(v["source"], []).append(v["ctr"])
        out[kind] = {"median": med, "by_source": {k: (len(x), round(statistics.median(x), 4)) for k, x in by.items()},
                     "weak": [v for v in vs if len(vs) >= 4 and v["ctr"] < 0.7 * med],
                     "best": sorted(vs, key=lambda v: -v["ctr"])[:3]}
    return out


def report():
    rep = evaluate(write=False)
    st = load_state()
    lines = ["## Thumbnail tests (pipeline/thumbs.py)"]
    for kind, x in hook_ctr().items():
        lines.append(f"- {kind} headline sources (n, median CTR): {x['by_source']}; channel median {x['median']}")
        lines.append("  - best: " + "; ".join(f"{v['id']} '{v['headline']}' {v['ctr']}" for v in x["best"]))
        if x["weak"]:
            lines.append("  - WEAK (<70 % of median) -> rewrite that source's wording (SIM_HOOK/RULE_HOOK/twist "
                         "names) or add a new source: " + "; ".join(f"{v['id']} '{v['headline']}' ({v['source']}) "
                                                                    f"{v['ctr']}" for v in x["weak"]))
    for kind, x in rep.items():
        lines.append(f"- {kind}: champion **{x['champion']}** vs challenger **{x['challenger']}** — "
                     f"{x['videos']} videos, pooled {x['pooled'] or 'no reach data yet'}, verdict {x['verdict']}")
        for h in st[kind]["history"][-3:]:
            lines.append(f"  - {h['at'][:10]}: {h['challenger']} vs {h['champion']} -> {h['verdict']} ({h['videos']} videos)")
        if st[kind].get("paused_until"):
            lines.append(f"  - paused until {st[kind]['paused_until'][:10]}: {st[kind].get('last_error', '')[:120]}")
        left = [c for c in st[kind]["challengers"] if c != x["challenger"]]
        if len(left) < 1:
            lines.append("  - challenger list nearly empty: planner, add a new style to STYLES + make_all()")
    return "\n".join(lines)


def demo(out):
    os.makedirs(out, exist_ok=True)
    keys = ["US", "GB", "DE", "FR", "SE", "NO", "FI", "DK", "NL", "BE", "AT", "IE", "CA", "AU", "IS", "JP"]
    for salt in range(2):
        look = Look({"id": "demo", "format": "long"}, keys, salt)
        _versus(os.path.join(out, f"versus{salt}.png"), keys, look)
        _big_number(os.path.join(out, f"big_number{salt}.png"), keys, look)
        _question(os.path.join(out, f"question{salt}.png"), keys, look)
    print("wrote", out)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        demo(sys.argv[2] if len(sys.argv) > 2 else "out/thumb_demo")
    else:
        print(report())
