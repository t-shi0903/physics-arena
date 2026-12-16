"""Early-stall watch: find a Short that YouTube stopped pushing within hours, say why, and stop repeating the cause.

Why (2026-12-13, ANALYSIS): every Short normally reaches ~1,000 views 4-7 h after publishing (the Shorts feed's first
test audience). Two Shorts stalled at ~300 because most viewers swiped in the first second (kept watching 26 % / 16 %
vs the usual 40-53 %): one re-ran our weakest twist (sword + SHOCKWAVES) with almost the same title, the other
promised "gravity switches off" in the title but its opening never showed it. The Analytics numbers (stayed,
retention) arrive ~2 days late, so by then three more videos with the same problem were already uploaded.

What this does (Claude-free, called by every produce run, ~1 API unit):
  1. snapshot(): views of every Short younger than 72 h -> results/early.json (an early view curve per video;
     produce runs every ~30 min). The Data API view count is live, unlike Analytics.
  2. status(): views vs the channel's usual views AT THE SAME AGE (median of earlier Shorts, PRIOR until there is
     enough data) -> STALL (< 35 %), WEAK (< 65 %), OK, STRONG (> 150 %). Studio's "stayed to watch" can be typed into
     results/early.json "studio" (earlier than the API) and counts as a second signal.
  3. diagnose(): for each STALL/WEAK video, checks the causes we have seen (repeat of a weak element, near-identical
     title, title promises a twist the opening does not show, no cold open, ...) and lists the alternatives that
     the data rules out (posting hour of normal videos, same-day siblings).
  4. elements() / blocked(): per twist and per format+twist, outcomes of every video that used it. A twist with a
     stall and a second weak/bad result (or any element with 2 stalls) is AVOIDED; a twist with one stall waits
     PROBATION_DAYS before it may be used again (it may have been the opening, not the twist). variety.py never
     picks blocked twists, and produce.vet() swaps a blocked twist in a queued Short for a good one before
     rendering (labels.rerolled records it). Overrides: results/early.json "allow": ["shockwave", ...].
Planner: read the "初動チェック" block of review.py every run (ANALYSIS_METHOD.md 8), confirm or reject each automatic
diagnosis by looking at the video, and tune the thresholds here when they misfire (record it in the method log).
"""
import datetime as dt
import difflib
import glob
import json
import re
import os
import statistics as stt
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EARLY = os.path.join(ROOT, "results", "early.json")
WINDOW_H = 72          # sample views while the Short is younger than this
MIN_GAP_MIN = 20       # at most one sample per video per 20 min
STALL, WEAK, STRONG = 0.35, 0.65, 1.5
PROBATION_DAYS = 10
# Typical Short (ANALYSIS 2026-12-11/13: ~1,000 views 4-7 h after publishing, ~1,100-1,400 final; 13p had 446 at
# 0.8 h). Used where fewer than MIN_BASE earlier Shorts have a sample at that age.
PRIOR = [(0.5, 150), (1, 350), (2, 600), (3, 750), (5, 950), (8, 1050), (12, 1100), (24, 1200), (48, 1280), (72, 1320)]
MIN_BASE = 4


def _load():
    try:
        d = json.load(open(EARLY))
    except Exception:  # noqa: BLE001
        d = {}
    for k in ("samples", "studio"):
        d.setdefault(k, {})
    d.setdefault("allow", [])
    return d


def _save(d):
    os.makedirs(os.path.dirname(EARLY), exist_ok=True)
    json.dump(d, open(EARLY, "w"), indent=1, ensure_ascii=False, sort_keys=True)


def _parse(ts):
    t = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def posted(now=None):
    """{id: {"item", "result", "at"}} for Shorts that are public (publish time passed)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = {}
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        vid = os.path.basename(os.path.dirname(f))
        try:
            r = json.load(open(f))
            it = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
        except Exception:  # noqa: BLE001
            continue
        if it.get("format") == "long" or not (r.get("youtube") or {}).get("video_id") or not r.get("posted_at"):
            continue
        at = _parse(r["posted_at"])
        if at <= now:
            out[vid] = {"item": it, "result": r, "at": at}
    return out


# ------------------------------------------------------------------ 1. samples
def snapshot(now=None, stats_fn=None):
    """Append (age_h, views) for every public Short younger than WINDOW_H. Returns the number sampled."""
    now = now or dt.datetime.now(dt.timezone.utc)
    d = _load()
    want = {}
    for vid, p in posted().items():
        age = (now - p["at"]).total_seconds() / 3600
        if not 0 < age <= WINDOW_H:
            continue
        last = (d["samples"].get(vid) or [[-99, 0]])[-1][0]
        gap = MIN_GAP_MIN if age < 8 else (120 if age < 24 else 360)   # dense while the feed is still testing it
        if (age - last) * 60 < gap:
            continue
        want[p["result"]["youtube"]["video_id"]] = (vid, age)
    if not want:
        return 0
    if stats_fn is None:
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import youtube
        stats_fn = youtube.stats
    got = 0
    ids = list(want)
    for i in range(0, len(ids), 50):
        for s in stats_fn(ids[i:i + 50]):
            vid, age = want[s["id"]]
            d["samples"].setdefault(vid, []).append([round(age, 2), int((s.get("stats") or {}).get("viewCount", 0))])
            got += 1
    d["updated"] = now.isoformat(timespec="minutes")
    _save(d)
    return got


def curves(d=None):
    """{id: [(age_h, views)]} from early samples + the daily collect snapshots + latest.json + Studio entries."""
    d = d or _load()
    cur = {k: [tuple(x[:2]) for x in v] for k, v in d["samples"].items()}
    files = sorted(glob.glob(os.path.join(ROOT, "results", "daily", "*.json"))) + \
        [os.path.join(ROOT, "results", "latest.json")]
    for f in files:
        try:
            for v in json.load(open(f)).get("videos", []):
                if v.get("age_hours") is not None:
                    cur.setdefault(v["id"], []).append((float(v["age_hours"]),
                                                        int((v.get("stats") or {}).get("viewCount", 0) or 0)))
        except Exception:  # noqa: BLE001
            pass
    for vid, s in d["studio"].items():
        if s.get("age_h") and s.get("views") is not None:
            cur.setdefault(vid, []).append((float(s["age_h"]), int(s["views"])))
    return {k: sorted(set(v)) for k, v in cur.items()}


def views_at(curve, age):
    """Views at `age` h by linear interpolation between two real samples (never extrapolated)."""
    for (a0, v0), (a1, v1) in zip(curve, curve[1:]):
        if a0 <= age <= a1:
            return v0 if a1 == a0 else v0 + (v1 - v0) * (age - a0) / (a1 - a0)
    for a, v in curve:   # a sample within 15 % of the age
        if abs(a - age) <= max(0.15 * age, 0.25):
            return v
    return None


def _prior(age):
    pts = PRIOR
    if age <= pts[0][0]:
        return pts[0][1] * age / pts[0][0]
    for (a0, v0), (a1, v1) in zip(pts, pts[1:]):
        if a0 <= age <= a1:
            return v0 + (v1 - v0) * (age - a0) / (a1 - a0)
    return pts[-1][1]


_WEAK = None


def _known_weak():
    """Shorts whose final views (results/latest.json, collected daily) ended below WEAK x the channel median."""
    global _WEAK
    if _WEAK is None:
        fv = _final_views()
        vals = [v for v in fv.values() if v > 0]
        med = stt.median(vals) if vals else 0
        _WEAK = {k for k, v in fv.items() if med and 0 < v < WEAK * med}
    return _WEAK


def baseline(age, cur, exclude=(), shorts=None):
    """Median views of earlier Shorts at the same age (PRIOR when fewer than MIN_BASE have a sample there)."""
    weak = _known_weak()   # 2026-12-14: stalled Shorts must not drag "usual" down (14q looked normal at 0.68)
    vals = [x for k, c in cur.items() if k not in exclude and k not in weak and (shorts is None or k in shorts)
            for x in [views_at(c, age)] if x is not None]
    return (stt.median(vals), len(vals)) if len(vals) >= MIN_BASE else (_prior(age), 0)


# ------------------------------------------------------------------ 2. status
def status(vid, cur=None, d=None, shorts=None):
    """{"state", "ratio", "age_h", "views", "base", "stayed"} at the latest sample under 48 h (ratio = vs usual)."""
    d = d or _load()
    cur = cur or curves(d)
    shorts = shorts if shorts is not None else set(posted())
    pts = [p for p in cur.get(vid, []) if 0.75 <= p[0] <= 48]
    stayed = (d["studio"].get(vid) or {}).get("stayed")
    if stayed is None:
        stayed = _api_stayed().get(vid)
    if not pts:
        return {"state": "NO DATA", "ratio": None, "age_h": None, "views": None, "base": None, "stayed": stayed}
    age, views = pts[-1]
    base, n = baseline(age, cur, exclude={vid}, shorts=shorts)
    ratio = views / base if base else None
    state = "OK"
    if ratio is not None:
        if ratio < STALL and age >= 1.5:
            state = "STALL"
        elif ratio < WEAK and age >= 1.0:
            state = "WEAK"
        elif ratio > STRONG:
            state = "STRONG"
    med = _median_stayed(d)
    if stayed is not None and med and age < 24 and state != "STALL":
        # still in the feed's test phase: a swipe-away this large means it is about to stop (13r: 16 % vs ~45 %).
        # After 24 h the views have spoken (09r: 26 % kept watching, yet normal views).
        if stayed < 0.45 * med:
            state = "STALL"
        elif stayed < 0.6 * med:
            state = "WEAK" if state in ("OK", "STRONG") else "STALL"
    return {"state": state, "ratio": None if ratio is None else round(ratio, 2), "age_h": round(age, 1),
            "views": views, "base": round(base), "base_n": n, "stayed": stayed}


_API_STAYED = None


def _api_stayed():
    global _API_STAYED
    if _API_STAYED is None:
        try:
            L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
            _API_STAYED = {v["id"]: (v.get("rates") or {}).get("stayed_pct") for v in L.get("videos", [])
                           if (v.get("rates") or {}).get("stayed_pct") is not None}
        except Exception:  # noqa: BLE001
            _API_STAYED = {}
    return _API_STAYED


def _median_stayed(d):
    vals = list(_api_stayed().values()) + [s["stayed"] for s in d["studio"].values() if s.get("stayed") is not None]
    return stt.median(vals) if len(vals) >= 5 else None


def outcome(st, med_stayed=None):
    """bad / weak / ok for the element ledger. Low "stayed" (< 80 % of the channel median) counts as weak even when
    the views were normal: the feed kept testing it, but fewer viewers chose to watch (11r shockwave: 33 %)."""
    if st["state"] == "STALL":
        return "bad"
    if st["state"] == "WEAK" or (st.get("stayed") is not None and med_stayed and st["stayed"] < 0.8 * med_stayed):
        return "weak" if st["state"] != "NO DATA" or st.get("stayed") is not None else None
    return "ok" if st["state"] in ("OK", "STRONG") else None


# ------------------------------------------------------------------ 3. elements + diagnosis
def features(item, result=None):
    lab = item.get("labels") or {}
    tw = sorted(item.get("spec", {}).get("twists") or [])
    co = ((result or {}).get("render") or {}).get("cold_open") or {}
    f = {"sim": item.get("sim"), "twist": "+".join(tw) or "none",
         "start": lab.get("start") or "-", "title_style": lab.get("title_style") or "-",
         "hook_source": co.get("source") or ("off" if lab.get("cold_open") == "off" else "-"),
         "parts": f"{lab.get('participants', '?')}{lab.get('n', '')}"}
    for t in tw:
        f[f"twist:{t}"] = True
        f[f"sim+twist:{item.get('sim')}+{t}"] = True
    return f


def elements(d=None):
    """{element: {"videos": [(id, outcome, at)], "bad", "weak", "ok"}} for twists and format+twist."""
    d = d or _load()
    cur = curves(d)
    P = posted()
    led = {}
    med = _median_stayed(d)
    for vid, p in sorted(P.items(), key=lambda kv: kv[1]["at"]):
        o = outcome(status(vid, cur, d, set(P)), med)
        if o is None:
            continue
        for k in features(p["item"], p["result"]):
            if k.startswith(("twist:", "sim+twist:")):
                e = led.setdefault(k, {"videos": [], "bad": 0, "weak": 0, "ok": 0})
                e["videos"].append((vid, o, p["at"].isoformat()))
                e[o] += 1
    return led


def verdict(e, now=None):
    """AVOID / PROBATION (until date) / None for one element of the ledger."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if e["bad"] >= 2 or (e["bad"] >= 1 and e["bad"] + e["weak"] >= 2 and e["bad"] + e["weak"] > e["ok"]):
        return "AVOID", None
    if e["bad"] >= 1:
        last_bad = max(_parse(at) for _, o, at in e["videos"] if o == "bad")
        until = last_bad + dt.timedelta(days=PROBATION_DAYS)
        if now < until and not any(o == "ok" and _parse(at) > last_bad for _, o, at in e["videos"]):
            return "PROBATION", until.date().isoformat()
    return None, None


_BLOCK = None


def blocked_map(now=None):
    """{"twist:x" / "sim+twist:s+x": "AVOID ..." reason} (cached per process)."""
    global _BLOCK
    if _BLOCK is None:
        d = _load()
        _BLOCK = {}
        try:
            for k, e in elements(d).items():
                v, until = verdict(e, now)
                if v and k.split(":", 1)[1].split("+")[-1] not in d["allow"]:
                    vids = ", ".join(f"{i}={o}" for i, o, _ in e["videos"])
                    _BLOCK[k] = f"{v}{' until ' + until if until else ''} ({vids})"
        except Exception as ex:  # noqa: BLE001  (never stop posting over the analysis)
            print("early.blocked_map failed:", ex)
    return _BLOCK


def blocked(sim, twists):
    """Reason string when this format + twist(s) must not be made now, else None."""
    bm = blocked_map()
    try:   # owner 2026-12-16: unreadable effects are retired for good (sims/engine.py RETIRED_TWISTS)
        import variety
        gone = [t for t in twists or [] if t in variety.RETIRED]
        if gone:
            return f"twist:{'+'.join(gone)} RETIRED (unreadable on one watch, owner 2026-12-16)"
    except Exception:  # noqa: BLE001
        pass
    since = {}
    try:   # a REWORKED effect starts fresh: stalls of videos made before its card's `since` no longer count
        import effects   # (pipeline/effects.py; owner 2026-12-16: bumpers rebuilt bigger + kept to the end)
        since = {t: c.get("since", "") for t, c in effects.CARDS.items()}
    except Exception:  # noqa: BLE001
        pass
    for t in twists or []:
        for k in (f"twist:{t}", f"sim+twist:{sim}+{t}"):
            if k in bm:
                ids = re.findall(r"(\d{4}-\d{2}-\d{2})[a-z]+=", bm[k])
                if ids and since.get(t) and all(d_ < since[t] for d_ in ids):
                    continue
                return f"{k} {bm[k]}"
    return None


def diagnose(vid, P=None, cur=None, d=None):
    """Candidate causes for one weak/stalled Short, each with its evidence, plus alternatives the data rules out."""
    d = d or _load()
    P = P or posted()
    cur = cur or curves(d)
    p = P[vid]
    it, r = p["item"], p["result"]
    title = (it.get("meta") or {}).get("title", "")
    tw = it.get("spec", {}).get("twists") or []
    co = (r.get("render") or {}).get("cold_open") or {}
    causes, ruled_out = [], []
    earlier = [(k, q) for k, q in P.items() if q["at"] < p["at"]]
    for k, q in earlier:   # 1. repeat of a weak element / near-identical title
        st = status(k, cur, d, set(P))
        same = set(q["item"].get("spec", {}).get("twists") or []) & set(tw) and q["item"].get("sim") == it.get("sim")
        sim_t = difflib.SequenceMatcher(None, title.lower(), (q["item"].get("meta") or {}).get("title", "").lower()).ratio()
        if same and st["state"] in ("STALL", "WEAK") or (same and (st.get("stayed") or 99) < 35):
            causes.append(f"再演：{k} と同じ形式＋仕掛け（{'+'.join(tw)}）で、{k} は {st['state']}（継続 {st.get('stayed')}%）")
        if sim_t >= 0.75:
            causes.append(f"タイトルが {k} とほぼ同じ（一致度 {sim_t:.2f}）：同じ人に2回目は効かない")
    if tw:   # 2. title promises a twist; does the opening show it?
        shown = co.get("twist_shown")
        if shown is False:
            causes.append("タイトル/見出しの仕掛けが冒頭（コールドオープン）に映っていない")
        elif shown is None and co:
            first = _first_twist_t(it)
            if first is not None and co.get("from") is not None and co["from"] + 0.45 < first:
                causes.append(f"冒頭（コールドオープン {co['from']}秒の場面）は仕掛けが動く前（推定 {first:.1f}秒〜）："
                              "タイトルの約束が冒頭に映っていない")
            else:
                causes.append("仕掛けが冒頭に映っていたか未記録（2026-12-13 より前の描画）：sheet.jpg で確認")
    if not co:
        ok_without = [k for k, q in earlier if not ((q["result"].get("render") or {}).get("cold_open"))
                      and status(k, cur, d, set(P))["state"] in ("OK", "STRONG")]
        if ok_without:
            ruled_out.append(f"コールドオープンなし：同じくなしの {', '.join(sorted(ok_without)[-2:])} は普通に伸びた")
        else:
            causes.append("コールドオープンなし（冒頭が静かな配置のまま）")
    rr = (r.get("render") or {}).get("render_rules")
    if rr:   # 4. a render version that is doing badly as a whole (12-12 batch, owner 2026-12-14)
        try:
            for ver, vs in batches(P, cur, d):
                if ver == rr:
                    bad = [k for k, s_, _ in vs if s_ in ("STALL", "WEAK") and k != vid]
                    if len(vs) >= 3 and len(bad) + 1 >= len(vs) / 2:
                        causes.append(f"同じ描画版（{rr}）の {', '.join(bad[-3:])} も不調：この版の変更（冒頭・開始・ボタン等）を疑う")
        except Exception:  # noqa: BLE001
            pass
    # alternatives: posting hour / same-day siblings that did fine
    hour = p["at"].hour
    fine_same_hour = [k for k, q in earlier if q["at"].hour == hour and status(k, cur, d, set(P))["state"] in ("OK", "STRONG")]
    if fine_same_hour:
        ruled_out.append(f"投稿時刻（{hour:02d}:xx UTC）：同じ時刻の {', '.join(sorted(fine_same_hour)[-2:])} は普通に伸びた")
    day = [k for k, q in P.items() if k != vid and abs((q["at"] - p["at"]).total_seconds()) < 12 * 3600
           and status(k, cur, d, set(P))["state"] in ("OK", "STRONG")]
    if day:
        ruled_out.append(f"チャンネル全体の不調：前後12時間の {', '.join(sorted(day))} は普通")
    return causes, ruled_out


def _first_twist_t(item):
    """Sim time of the twist's first effect (engine.TWISTS fraction x target_seconds) for renders made before the
    twist marks existed. Video time = sim time outside slow motion, so this is a fair estimate."""
    try:
        sys.path.insert(0, os.path.join(ROOT, "sims"))
        from engine import TWISTS
        T = float(item.get("spec", {}).get("target_seconds") or 22)
        ts = [ev[0] * T for k in item.get("spec", {}).get("twists") or [] for ev in TWISTS.get(k, {}).get("events", [])]
        return min(ts) if ts else None
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ 3b. format fatigue (2026-12-15)
# The 12-13..15 slump: sword_battle went 6 of 13 Shorts in 4 days and its last 4 all stalled/weak (13q2 0.36,
# 13s 0.64, 14r 0.15, 15q 0.37) while territory_war (2 posts) was our best (13q 1,599). The feed's test audience
# swipes a look it has just seen. So a FORMAT (not only a twist) rests when its recent Shorts keep failing.
FATIGUE_LAST = 3          # look at the format's last 3 judged Shorts
FATIGUE_REST_DAYS = 3     # rest after the last bad one (then it gets one fresh try)
SIM_FAMILY = {"survival_ring": "shrinking_arena"}


def _fam(sim):
    return SIM_FAMILY.get(sim, sim)


_FAT = None


def fatigued(now=None):
    """{sim: reason} for formats whose last FATIGUE_LAST judged Shorts hold >=1 stall and >=2 stall/weak, within
    FATIGUE_REST_DAYS of the last stall and with no OK after it. Cached per process."""
    global _FAT
    if _FAT is not None:
        return _FAT
    _FAT = {}
    try:
        now = now or dt.datetime.now(dt.timezone.utc)
        d = _load()
        cur = curves(d)
        P = posted(now)
        med = _median_stayed(d)
        by = {}
        for vid, p in sorted(P.items(), key=lambda kv: kv[1]["at"]):
            o = outcome(status(vid, cur, d, set(P)), med)
            if o:
                by.setdefault(_fam(p["item"].get("sim")), []).append((vid, o, p["at"]))
        for sim, vs in by.items():
            last = vs[-FATIGUE_LAST:]
            bad = [x for x in last if x[1] == "bad"]
            if not bad or sum(x[1] in ("bad", "weak") for x in last) < 2:
                continue
            until = max(x[2] for x in bad) + dt.timedelta(days=FATIGUE_REST_DAYS)
            if now < until and last[-1][1] != "ok":
                _FAT[sim] = f"REST until {until.date().isoformat()} (" + ", ".join(f"{v}={o}" for v, o, _ in last) + ")"
    except Exception as ex:  # noqa: BLE001  (never stop posting over the analysis)
        print("early.fatigued failed:", ex)
    return _FAT


def _neighbour_sims(item_id):
    """Formats of the Shorts right before/after this id (posted, scheduled or queued) -> never two in a row."""
    ids = {}
    for base in ("videos", "queue"):
        for f in glob.glob(os.path.join(ROOT, base, "*", "item.json")):
            i = os.path.basename(os.path.dirname(f))
            if i.endswith("l") or "-spare" in i:
                continue
            try:
                ids[i] = _fam(json.load(open(f)).get("sim"))
            except Exception:  # noqa: BLE001
                pass
    order = sorted(ids)
    if item_id not in order:
        order = sorted(order + [item_id])
    k = order.index(item_id)
    return {ids.get(order[j]) for j in (k - 1, k + 1) if 0 <= j < len(order) and order[j] != item_id}


def swap_format(item, why, write_path=None):
    """Re-plan a queued Short in another (not fatigued, not neighbouring) format, same id/slot/role."""
    import random
    import variety
    lab = item.get("labels") or {}
    rng = random.Random(item["id"] + "fatigue")
    bad = set(fatigued()) | _neighbour_sims(item["id"]) | {_fam(item.get("sim"))}
    keys, titles, comments = variety.used()
    perf = variety.performance()["sim"]
    new = None
    if item.get("spec", {}).get("league"):
        sims = [s_ for s_ in variety.SERIES_SIMS if s_ not in bad]
        recent = [s_ for s_ in variety.league_sims_recent() if s_]
        if sims:
            old = variety.SERIES_SIMS
            try:
                variety.SERIES_SIMS = tuple(sims)
                new = variety.make_series(item["id"], rng, None, (keys, titles, comments), recent)
            finally:
                variety.SERIES_SIMS = old
    else:
        for sim in sorted((s_ for s_ in variety.EXPLOIT_SIMS if s_ not in bad), key=lambda s_: -perf.get(s_, 1100)):
            new = variety.make_exploit(item["id"], sim, rng, titles, comments, keys)
            if new:
                break
    if not new:
        return item, None
    for k in ("role", "trial", "cta"):
        if k in lab:
            new["labels"][k] = lab[k]
    note = f"format {item.get('sim')} -> {new['sim']}: {why}"
    new["labels"]["rerolled"] = note
    new["hypothesis"] = f"[early.py 形式の休み] {new.get('hypothesis', '')}"
    if write_path:
        json.dump(new, open(write_path, "w"), indent=1, ensure_ascii=False)
    return new, note


# ------------------------------------------------------------------ 4. queue vetting (produce, before rendering)
def vet(item, write_path=None):
    """Swap a blocked twist in a queued Short for one that is not blocked (same id, slot, participants group).
    Returns (item, note or None)."""
    if item.get("format") == "long":
        return item, None
    fz = fatigued().get(_fam(item.get("sim")))
    if fz and item["id"] not in _load()["allow"]:
        try:
            new, note = swap_format(item, f"{_fam(item.get('sim'))} {fz}", write_path)
            if note:
                return new, note
        except Exception as ex:  # noqa: BLE001
            print("early.swap_format failed:", ex)
    sim, tw = item.get("sim"), list(item.get("spec", {}).get("twists") or [])
    why = blocked(sim, tw)
    if not why:
        return item, None
    try:
        import random
        import variety
        if sim not in variety.FORMATS:
            return item, None
        lab = item.get("labels") or {}
        grp = "league" if item["spec"].get("league") else (lab.get("group") or "colors")
        grp = grp if grp in variety.GROUPS else "colors"
        recent = [x["item"].get("spec", {}).get("twists") for x in sorted(posted().values(), key=lambda x: x["at"])[-4:]]
        recent = {t for x in recent for t in (x or [])}
        perf = variety.performance()["twist"]
        options = [t for t in variety.FORMATS[sim][0] if t not in tw and not blocked(sim, [t])]
        options.sort(key=lambda t: (t in recent, -perf.get(t, 1150)))   # unseen-recently first, then best views
        if not options:
            return item, None
        rng = random.Random(item["id"])
        n = item["spec"].get("n") or variety.FORMATS[sim][1][0]
        _, titles, comments = variety.used()
        new = variety.make_item(item["id"], sim, (options[0],), grp, n, rng, comments)
        if new["meta"]["title"] in titles:
            new["meta"]["title"] += f" ({new['spec']['n']} {'colors' if grp == 'colors' else 'flags'})"
        for k in ("role", "trial", "cta"):
            if k in lab:
                new["labels"][k] = lab[k]
        if item.get("format"):
            new["format"] = item["format"]
        note = f"{'+'.join(tw)} -> {options[0]}: {why}"
        new["labels"]["rerolled"] = note
        new["hypothesis"] = f"[early.py で差し替え] {new.get('hypothesis', '')}"
        if write_path:
            json.dump(new, open(write_path, "w"), indent=1, ensure_ascii=False)
        return new, note
    except Exception as ex:  # noqa: BLE001
        print("early.vet failed:", ex)
        return item, None


# ------------------------------------------------------------------ 4. render batches + running A/B tests
def _final_views():
    try:
        L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
        return {v["id"]: int((v.get("stats") or {}).get("viewCount") or 0) for v in L.get("videos", [])}
    except Exception:  # noqa: BLE001
        return {}


def _final_median(P, fv):
    vals = [fv[k] for k in P if fv.get(k)]
    return stt.median(vals) if vals else None


def health(vid, P, cur, d, fv=None, med_final=None):
    """STALL / WEAK / OK for any public Short: the early curve when sampled, else final views vs the median
    (Shorts stop growing after ~24 h, so final views of an older Short are a fair same-age number)."""
    st = status(vid, cur, d, set(P))
    if st["state"] != "NO DATA":
        return st["state"], st["ratio"]
    v = (fv or {}).get(vid)
    if v is None or not med_final:
        return "NO DATA", None
    r = v / med_final
    return ("STALL" if r < STALL else "WEAK" if r < WEAK else "OK"), round(r, 2)


def batches(P=None, cur=None, d=None):
    """[(render_rules, [(id, state, ratio)])] in posting order: which render version each Short came from.
    Owner 2026-12-14: one change batch (12-12: cold open + start styles + buttons) stalled 4 of 5 Shorts and it was
    only found by hand 2 days later; this makes it visible automatically."""
    d = d or _load()
    P = P or posted()
    cur = cur or curves(d)
    fv = _final_views()
    med = _final_median(P, fv)
    out = []
    for vid in sorted(P, key=lambda k: P[k]["at"]):
        rr = (P[vid]["result"].get("render") or {}).get("render_rules") or "-"
        st, ratio = health(vid, P, cur, d, fv, med)
        if not out or out[-1][0] != rr:
            out.append((rr, []))
        out[-1][1].append((vid, st, ratio))
    return out


def _merged(B):
    merged, order = {}, []
    for rr, vs in B:
        if rr not in merged:
            order.append(rr)
        merged.setdefault(rr, []).extend(vs)
    return [(rr, merged[rr]) for rr in order]


def batch_alarm(B):
    """Text when the newest render version with >= 3 judged Shorts does clearly worse than everything before it."""
    def rate(vs):
        j = [s for _, s, _ in vs if s != "NO DATA"]
        return sum(s in ("STALL", "WEAK") for s in j), len(j)
    merged, order = {}, []
    for rr, vs in B:
        if rr not in merged:
            order.append(rr)
        merged.setdefault(rr, []).extend(vs)
    for i in range(len(order) - 1, 0, -1):
        bad, n = rate(merged[order[i]])
        if n >= 3:
            pb, pn = rate(sum((merged[o] for o in order[:i]), []))
            if pn and bad / n >= 0.5 and bad / n >= 2 * (pb / pn) + 0.2:
                return (f"描画版 {order[i]} で不調 {bad}/{n}（それ以前は {pb}/{pn}）→ この版で入った変更を疑う"
                        f"（git log -S '{order[i]}' で中身を確認し、1要素ずつ ON/OFF の A/B で確かめる）")
            return None
    return None


def ab_report(P=None, cur=None, d=None):
    """Running ON/OFF tests (labels.<test>_ab = arm, e.g. produce.cold_open_ab), on early ratio and stayed."""
    d = d or _load()
    P = P or posted()
    cur = cur or curves(d)
    fv = _final_views()
    med = _final_median(P, fv)
    tests = {}
    for vid, p in P.items():
        for k, arm in (p["item"].get("labels") or {}).items():
            if k.endswith("_ab") and arm:
                st, ratio = health(vid, P, cur, d, fv, med)
                stayed = status(vid, cur, d, set(P)).get("stayed")
                tests.setdefault(k, {}).setdefault(arm, []).append((vid, st, ratio, stayed))
    lines = []
    for k, arms in sorted(tests.items()):
        parts = []
        for arm, vs in sorted(arms.items()):
            rs = [r for _, _, r, _ in vs if r is not None]
            ss = [x for *_, x in vs if x is not None]
            bad = sum(s in ("STALL", "WEAK") for _, s, _, _ in vs)
            parts.append(f"{arm}: n={len(vs)} 比の中央値 {round(stt.median(rs), 2) if rs else '-'} 不調 {bad} "
                         f"継続 {round(stt.median(ss)) if ss else '-'}%")
        ns = [len(v) for v in arms.values()]
        win = ab_decision(k)
        ready = (f"決着：{win}（produce が以後この設定に固定）" if win else
                 "データ待ち（公開3時間後の伸びで判定。各2本で一方が全滅なら即決、各3本で差0.3以上）")
        lines.append(f"- A/B {k}: " + " / ".join(parts) + f" → {ready}")
    return lines


def ab_decision(test, now=None):
    """Winner arm of a running ON/OFF test as soon as the early curves make it clear, else None (owner 2026-12-14:
    "PDCAを最速で"). Early ratio is known ~3-6 h after publish (a stall shows in the first 1-2 h), so this needs no
    2-day API lag. Clear = each arm n >= 3 and the medians differ by >= 0.3 with >= 2 more bad videos in the loser,
    or each arm n >= 2 and one arm all bad while the other has none."""
    d = _load()
    P = posted(now)
    cur = curves(d)
    fv = _final_views()
    med = _final_median(P, fv)
    arms = {}
    for vid, p in P.items():
        arm = (p["item"].get("labels") or {}).get(test)
        if not arm:
            continue
        st, ratio = health(vid, P, cur, d, fv, med)
        age = (status(vid, cur, d, set(P)).get("age_h") or 99)
        if st == "NO DATA" or ratio is None or (age < 3 and st not in ("STALL",)):
            continue   # too young to call (a stall is already visible; a normal one needs ~3 h)
        arms.setdefault(arm, []).append((st in ("STALL", "WEAK"), ratio))
    if len(arms) != 2:
        return None
    (a, va), (b, vb) = sorted(arms.items())
    bad_a, bad_b = sum(x for x, _ in va), sum(x for x, _ in vb)
    if min(len(va), len(vb)) >= 2:
        if bad_a == len(va) and bad_b == 0:
            return b
        if bad_b == len(vb) and bad_a == 0:
            return a
    if min(len(va), len(vb)) >= 3:
        ma, mb = stt.median(r for _, r in va), stt.median(r for _, r in vb)
        if ma - mb >= 0.3 and bad_b - bad_a >= 2:
            return a
        if mb - ma >= 0.3 and bad_a - bad_b >= 2:
            return b
    return None


# ------------------------------------------------------------------ report (review.py / CLI)
def report(now=None, days=3):
    now = now or dt.datetime.now(dt.timezone.utc)
    d = _load()
    P = posted()
    cur = curves(d)
    lines = ["## 初動チェック（early.py：同じ経過時間の普段の再生と比べる。STALL＜35%・WEAK＜65%）"]
    recent = sorted((k for k, p in P.items() if (now - p["at"]).days < days), key=lambda k: P[k]["at"])
    fine = []
    for vid in recent:
        st = status(vid, cur, d, set(P))
        t = (P[vid]["item"].get("meta") or {}).get("title", "")[:46]
        if st["state"] in ("OK", "STRONG", "NO DATA"):
            fine.append(f"{vid[5:]}{'↑' if st['state'] == 'STRONG' else ''}({st['ratio']})")
            continue
        lines.append(f"- {vid} {st['state']}: {st['views']}回/{st['age_h']}h（普段 {st['base']}、比 {st['ratio']}）"
                     f" 継続 {st['stayed'] if st['stayed'] is not None else '-'}% 「{t}」")
        if st["state"] in ("STALL", "WEAK"):
            causes, ruled = diagnose(vid, P, cur, d)
            for c in causes or ["自動チェックでは原因候補なし → sheet.jpg と最初の1秒を見る"]:
                lines.append(f"    候補: {c}")
            for c in ruled:
                lines.append(f"    否定: {c}")
    if fine:
        lines.append("- 普通（比）: " + ", ".join(fine))
    try:
        B = batches(P, cur, d)
        alarm = batch_alarm(B)
        if alarm:
            lines.append("- ⚠ " + alarm)
        lines.append("- 描画版ごとの不調（新しい順）: " + "; ".join(
            f"{rr} {sum(s in ('STALL', 'WEAK') for _, s, _ in vs)}/{len(vs)}" for rr, vs in _merged(B)[-4:][::-1]))
        lines += ab_report(P, cur, d)
    except Exception as ex:  # noqa: BLE001  (never stop the report over this block)
        lines.append(f"- 描画版/A/B の集計に失敗: {ex}")
    fz = fatigued(now)
    lines.append("- 形式の休み（直近3本で不調が続いた形式。produce が描画前に別形式へ差し替え）: " +
                 ("; ".join(f"{k} {v}" for k, v in sorted(fz.items())) or "なし"))
    bm = blocked_map(now)
    lines.append("- 自動で避けている要素（variety が選ばない／produce が描画前に差し替え）: " +
                 ("; ".join(f"{k} {v}" for k, v in sorted(bm.items())) or "なし"))
    hits = []
    for f in sorted(glob.glob(os.path.join(ROOT, "queue", "*", "item.json"))):
        it = json.load(open(f))
        w = blocked(it.get("sim"), it.get("spec", {}).get("twists"))
        if it.get("format") != "long" and _fam(it.get("sim")) in fz:
            w = f"format:{_fam(it.get('sim'))} rest"
        if w and it.get("format") != "long":
            hits.append(f"{it['id']}（{w.split(' ')[0]}）")
    if hits:
        lines.append("- キュー内で描画前に差し替えられる予定: " + ", ".join(hits))
    if not d["samples"]:
        lines.append("- results/early.json の初動サンプルがまだ無い（produce の次の実行から30分ごと）")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(ROOT, "sims"))
    if len(sys.argv) > 1 and sys.argv[1] == "snapshot":
        print("sampled", snapshot())
    elif len(sys.argv) > 2 and sys.argv[1] == "studio":   # early.py studio <id> <stayed%> [views age_h]
        d = _load()
        e = {"stayed": float(sys.argv[3])}
        if len(sys.argv) > 5:
            e.update(views=int(sys.argv[4]), age_h=float(sys.argv[5]))
        d["studio"][sys.argv[2]] = e
        _save(d)
        print(sys.argv[2], e)
    else:
        print(report())
