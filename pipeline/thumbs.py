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

# style -> one line on what it tests (keep in sync with the renderers below)
STYLES = {
    "long": {
        "question": "flags ring around a golden '?', white headline on dark (the original)",
        "versus": "two giant tilted flags + lightning VS on an orange/red burst, yellow outlined 'WHO WINS?'",
        "action": "a real high-action frame from the video, saturated, + huge yellow outlined headline",
        "big_number": "giant yellow participant count ('16') on purple, flags stacked behind, '1 WINNER'",
    },
    "short": {
        "hook": "the ~1 s hook frame (question + every participant)",
        "action": "a mid-video action frame (45 %) + yellow outlined 'WHO WINS?'",
    },
}
DEFAULT_STATE = {
    "long": {"champion": "question", "challengers": ["versus", "action", "big_number"], "trial": None,
             "history": []},
    "short": {"champion": "hook", "challengers": ["action"], "trial": None, "history": [], "paused_until": None},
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


def _parts(keys):
    sys.path.insert(0, os.path.join(ROOT, "sims"))
    import engine as E
    from flags import FLAGS
    return E, [{"name": FLAGS[k]["name"], "flag": k, "rgb": E.hex2rgb(FLAGS[k]["accent"])} for k in keys if k in FLAGS]


TOP = ["US", "GB", "CA", "AU", "DE", "FR", "SE", "NO", "NL", "DK", "FI", "IE"]   # biggest target markets first


def _versus(path, keys, text):
    import cairo
    E, ps = _parts(sorted(keys, key=lambda k: TOP.index(k) if k in TOP else 99))
    W, H = 1280, 720
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    c = cairo.Context(s)
    _burst(c, W / 2, H / 2, W, H, (1.0, 0.55, 0.1), (0.55, 0.02, 0.05))
    for i, p in enumerate(ps[2:10]):   # the rest of the field, small, along the top
        E.disc(c, p, W / 2 + (i - 3.5) * 92, 70, 38)
    for p, x, ang in ((ps[0], 330, -0.18), (ps[1], 950, 0.18)):
        c.save(); c.set_source_rgba(0, 0, 0, 0.45); c.arc(x + 12, 382, 215, 0, 2 * math.pi); c.fill(); c.restore()
        E.disc(c, p, x, 370, 215, angle=ang)
    pts = [(640, 210), (585, 380), (650, 360), (600, 540), (720, 330), (655, 350), (700, 210)]  # lightning bolt
    c.move_to(*pts[0])
    for q in pts[1:]:
        c.line_to(*q)
    c.close_path()
    c.set_source_rgb(1, 1, 1); c.fill_preserve(); c.set_source_rgb(0, 0, 0); c.set_line_width(8); c.stroke()
    _outlined(c, "VS", 645, 420, 150, fill=(1, 1, 1), width=18)
    _outlined(c, text, W / 2, 680, 120, max_w=W * 0.92, width=20)
    s.write_to_png(path)


def _big_number(path, keys, text):
    import cairo
    E, ps = _parts(keys)
    W, H = 1280, 720
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    c = cairo.Context(s)
    _burst(c, 380, 380, W, H, (0.55, 0.15, 0.85), (0.08, 0.02, 0.2), rays=14)
    for i, p in enumerate(ps):
        col, row = i % 4, i // 4
        E.disc(c, p, 765 + col * 128, 85 + row * 128, 60, angle=0.15 * (col - 1.5))
    _outlined(c, str(len(ps)), 330, 520, 470, width=30)
    _outlined(c, "COUNTRIES", 330, 640, 92, fill=(1, 1, 1), width=14)
    _outlined(c, text, 957, 680, 96, fill=(1, 0.3, 0.25), width=14, max_w=540)
    s.write_to_png(path)


def _frame(mp4, at, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", mp4, "-frames:v", "1",
                    "-vf", "eq=saturation=1.35:contrast=1.08", out], check=True, timeout=120)
    return out


def _action(path, mp4, at, text, size, zoom=1.0, focus=(0.5, 0.5)):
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
    s.write_to_png(path)


def _jpg(png, jpg):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", png, "-q:v", "3", jpg], check=True, timeout=60)
    os.remove(png)
    return jpg if os.path.getsize(jpg) < 2_000_000 else None   # API limit 2 MB


def headline(item, n):
    t = (item.get("meta") or {}).get("thumb_text")
    return t or ("WHO WINS?" if n <= 2 else "ONLY 1 WINS")


def action_time(info, dur):
    """Middle of a game in the middle chapter (chapter starts are title cards, ends are score/standings cards)."""
    ch = [c[0] for c in info.get("chapters") or [] if isinstance(c, (list, tuple))] + [dur]
    if len(ch) >= 4:
        i = (len(ch) - 1) // 2
        return ch[i] + 0.45 * (ch[i + 1] - ch[i])
    return dur * 0.42


def make_all(item, info, mp4, outdir):
    """Render every style of this video's kind into outdir/<style>.jpg; returns {style: path}. Never raises."""
    kind = kind_of(item)
    os.makedirs(outdir, exist_ok=True)
    keys = [k for k in (info.get("spec") or {}).get("countries") or [] if k]
    dur = float(info.get("duration") or 0)
    out = {}
    jobs = []
    if kind == "long":
        if info.get("thumbnail") and os.path.exists(info["thumbnail"]):
            jobs.append(("question", lambda p: subprocess.run(["cp", info["thumbnail"], p], check=True)))
        if len(keys) >= 2:
            jobs.append(("versus", lambda p: _versus(p, keys, "WHO WINS?")))
            jobs.append(("big_number", lambda p: _big_number(p, keys, "1 WINNER")))
        if dur > 60:   # a busy moment in the middle (not the final: no spoiler)
            jobs.append(("action", lambda p: _action(p, mp4, action_time(info, dur), headline(item, len(keys) or 3), (1280, 720),
                                                       zoom=1.9, focus=(0.5, 0.56))))
    else:
        jobs.append(("hook", lambda p: _frame(mp4, 1.0, p)))
        if dur > 8:
            jobs.append(("action", lambda p: _action(p, mp4, dur * 0.45, "WHO WINS?", (1080, 1920))))
    for name, fn in jobs:
        try:
            png = os.path.join(outdir, name + ".png")
            fn(png)
            j = _jpg(png, os.path.join(outdir, name + ".jpg"))
            if j:
                out[name] = j
        except Exception as e:  # noqa: BLE001  (a missing style just isn't tested on this video)
            print("thumbnail style failed:", name, e)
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
    test = {"kind": kind, "arms": arms, "current": arms[0], "log": [],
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
    """'win' / 'lose' / None (keep testing) for challenger ch vs champion champ."""
    a, b = pooled.get(ch), pooled.get(champ)
    if not a or not b or min(a[0], b[0]) < MIN_IMPR[kind]:
        return "lose" if n_videos >= MAX_VIDEOS[kind] else None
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


def report():
    rep = evaluate(write=False)
    st = load_state()
    lines = ["## Thumbnail tests (pipeline/thumbs.py)"]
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
    _versus(os.path.join(out, "versus.png"), keys, "WHO WINS?")
    _big_number(os.path.join(out, "big_number.png"), keys, "1 WINNER")
    print("wrote", out)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        demo(sys.argv[2] if len(sys.argv) > 2 else "out/thumb_demo")
    else:
        print(report())
