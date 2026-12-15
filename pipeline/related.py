"""Shorts "related video" plan (Studio-only setting: the API cannot set it, so Claude does it in YouTube Studio
through the owner's browser; this script says WHAT to set, so the rule is the same every time).

Why: the related-video link under a Short is where our long-form views come from (RELATED_VIDEO was the first long's
main traffic source), and long-form = watch hours + ~10x RPM.

Rule v2 (owner 2026-12-15: "全部を最新の動画にするとかじゃなくて、新しくつける分を新しい動画、シリーズの前のやつ…調べながら"):
Evidence that shaped it (2026-12-15): a Short gets ~90 % of its views in its first 2-3 days, so a link changed on an
old Short is almost never seen: 18 old Shorts were re-pointed to the 2nd long on 12-13 and it had 6 views after 68 h,
while the 1st long (linked from Shorts while they were fresh) got 139. So the link matters at publish time.
1. League matchday N >= 2 -> matchday N-1 (catch up on the series; binge path). Kept for every age.
2. FRESH Shorts (scheduled, or public < 72 h) and Matchday 1 -> a long-form that contains the Short's format,
   as a running A/B (crc32(id) parity, recorded as result.json related_arm):
     arm "new"    = the newest public long with that format (fresh content, matches what the Short just showed)
     arm "proven" = the public long (>= 3 days old) with that format that holds viewers best
                    (averageViewDuration; then views per related click once we have them)
   When both are the same video there is no test (arm "same"). The arms are compared by RELATED_VIDEO views that
   each target got from each Short (collect.py -> results/latest.json related_in), per 1k Short views: `report`.
3. OLD Shorts (public >= 72 h): left alone (less Studio work, nobody sees it) unless they still get views
   (>= 30 in the last 3 days, from results/daily) and point to something worse than rule 2, or have no link.
4. Only public/unlisted videos appear in Studio's picker: a target that is not public yet waits (WAIT).

Usage: python pipeline/related.py            # to-do list, most urgent first (Short -> wanted target), no API
       python pipeline/related.py json       # same as JSON (for the browser step)
       python pipeline/related.py report     # A/B: related clicks per arm
       python pipeline/related.py mark <short_id_or_video_id> <target_video_id>   # record after saving in Studio
"""
import datetime as dt
import glob
import json
import os
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Physics Lab 3D (2nd channel): PA_DATA=channels/lab python pipeline/related.py  (its Shorts -> its long-form)
DATA = os.path.abspath(os.environ.get("PA_DATA") or ROOT)


def _load(path):
    try:
        return json.load(open(path))
    except Exception:
        return None


def videos():
    out = []
    for f in sorted(glob.glob(os.path.join(DATA, "videos", "*", "result.json"))):
        d = os.path.dirname(f)
        r, it = _load(f), _load(os.path.join(d, "item.json")) or {}
        yt = (r or {}).get("youtube") or {}
        if not yt.get("video_id"):
            continue
        out.append({"id": os.path.basename(d), "dir": d, "result": r, "item": it, "video_id": yt["video_id"],
                    "title": yt.get("title") or it.get("title", ""), "sim": it.get("sim"),
                    "long": it.get("format") == "long", "posted_at": r.get("posted_at") or "",
                    "matchday": ((r.get("render") or {}).get("league") or {}).get("matchday")})
    return out


def is_public(v, now):
    try:
        return dt.datetime.fromisoformat(v["posted_at"].replace("Z", "+00:00")) <= now
    except Exception:
        return False


def long_games(v):
    """Formats (sims) a long-form video contains."""
    spec = (v["item"].get("spec") or {})
    if v["sim"] == "grand_prix_long":
        evs = spec.get("events")
        if not evs:
            # DEFAULT_EVENTS, read from the source (importing the sim needs cairo, which collect/CI may lack)
            import re
            src = open(os.path.join(ROOT, "sims", "grand_prix_long.py")).read()
            block = src.split("DEFAULT_EVENTS = [", 1)[1].split("\n]\n", 1)[0]
            return set(re.findall(r'"game": "(\w+)"', block))
        return {e.get("game") for e in evs if isinstance(e, dict)}
    if v["sim"] == "lab3d_long":
        return {"lab3d"}
    if v["sim"] == "tournament_long":
        return set(spec.get("games") or ["sword_battle", "marble_race"])
    return set(spec.get("games") or [])


def long_for(sim, now=None, vs=None):
    """Newest public long-form containing format `sim` (else the newest public long), as a videos() entry."""
    now = now or dt.datetime.now(dt.timezone.utc)
    vs = vs if vs is not None else videos()
    pub = sorted([v for v in vs if v["long"] and is_public(v, now)], key=lambda v: v["posted_at"], reverse=True)
    hits = [L for L in pub if sim in long_games(L)]
    return (hits or pub or [None])[0], bool(hits)


FRESH_H = 72          # a Short older than this is "old": its feed life is mostly over
ALIVE_VIEWS = 30      # an old Short still counts as alive with this many views in the last 3 days
PROVEN_MIN_AGE_H = 72


def _stats():
    """video_id -> latest.json row; plus views gained in the last ~3 days (from results/daily)."""
    lat = _load(os.path.join(DATA, "results", "latest.json")) or {}
    rows = {r["video_id"]: r for r in lat.get("videos", [])}
    old = {}
    days = sorted(glob.glob(os.path.join(DATA, "results", "daily", "*.json")))
    if len(days) >= 4:
        for r in (_load(days[-4]) or {}).get("videos", []):
            old[r["video_id"]] = int((r.get("stats") or {}).get("viewCount") or 0)
    recent = {vid: int((r.get("stats") or {}).get("viewCount") or 0) - old.get(vid, 0) for vid, r in rows.items()}
    return rows, recent, lat.get("related_in") or {}


def _age_h(v, now):
    try:
        return (now - dt.datetime.fromisoformat(v["posted_at"].replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception:
        return -1


def proven_long(sim, now, vs, stats=None, rel_in=None):
    """Public long (>= 3 days old) with format `sim` that holds viewers best (avg view duration, then related views
    per linked Short). None when there is no data yet."""
    stats = stats if stats is not None else _stats()[0]
    rel_in = rel_in if rel_in is not None else _stats()[2]
    cands = [L for L in vs if L["long"] and is_public(L, now) and _age_h(L, now) >= PROVEN_MIN_AGE_H
             and sim in long_games(L)]
    if not cands:
        return None

    def score(L):
        a = (stats.get(L["video_id"]) or {}).get("analytics") or {}
        rv = sum(x.get("views", 0) for x in rel_in.get(L["video_id"], []))
        return (float(a.get("averageViewDuration") or 0), rv)
    best = max(cands, key=score)
    return best if score(best)[0] > 0 else None


def arm_of(v):
    return "new" if zlib.crc32(v["id"].encode()) % 2 == 0 else "proven"


def plan(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    vs = videos()
    stats, recent, rel_in = _stats()
    by_vid = {v["video_id"]: v for v in vs}
    by_md = {v["matchday"]: v for v in vs if v["matchday"]}
    rows = []
    for v in vs:
        if v["long"]:
            continue
        md = v["matchday"]
        age = _age_h(v, now)
        fresh = age < FRESH_H
        cur = v["result"].get("related_video")
        arm = None
        if md and md >= 2:
            target, why = by_md.get(md - 1), f"previous matchday (MD{md - 1})"
            arm = "series"
        else:
            new, hit = long_for(v["sim"], now, vs)
            prov = proven_long(v["sim"], now, vs, stats, rel_in)
            arm = arm_of(v)
            if not prov or not new or prov["video_id"] == new["video_id"]:
                arm = "same"
            target = prov if arm == "proven" else new
            why = {"new": "A/B new: newest long with ", "proven": "A/B proven: best-holding long with ",
                   "same": "newest long with "}[arm] + str(v["sim"]) if hit else "newest long"
            if not fresh and cur:
                # old Short that already has a link: only re-point when it is still getting views and its current
                # target is not a public long containing its format
                ct = by_vid.get(cur)
                fine = ct and is_public(ct, now) and ct["long"] and v["sim"] in long_games(ct)
                if fine or recent.get(v["video_id"], 0) < ALIVE_VIEWS:
                    target, why = ct or target, "old Short: keep (feed life over)"
                    if not ct:
                        continue
        if not target:
            continue
        todo = cur != target["video_id"]
        prio = 0 if not is_public(v, now) else 1 if fresh else 2 if recent.get(v["video_id"], 0) >= ALIVE_VIEWS else 3
        rows.append({"id": v["id"], "video_id": v["video_id"], "title": v["title"], "current": cur,
                     "want": target["video_id"], "want_title": target["title"], "why": why, "arm": arm,
                     "priority": prio, "ready": is_public(target, now), "todo": todo})
    rows.sort(key=lambda r: (r["priority"], r["id"]))
    return rows


def report():
    """A/B: RELATED_VIDEO views each target got from Shorts of each arm, per 1k Short views."""
    stats, _recent, rel_in = _stats()
    from_src = {}
    for tgt, lst in rel_in.items():
        for x in lst:
            from_src[(x.get("source"), tgt)] = x
    agg = {}
    for v in videos():
        if v["long"]:
            continue
        arm = v["result"].get("related_arm")
        tgt = v["result"].get("related_video")
        if not arm or not tgt:
            continue
        sv = int(((stats.get(v["video_id"]) or {}).get("stats") or {}).get("viewCount") or 0)
        x = from_src.get((v["video_id"], tgt)) or {}
        a = agg.setdefault(arm, {"shorts": 0, "short_views": 0, "clicks": 0, "minutes": 0.0})
        a["shorts"] += 1
        a["short_views"] += sv
        a["clicks"] += int(x.get("views") or 0)
        a["minutes"] += float(x.get("minutes") or 0)
    for arm, a in sorted(agg.items()):
        k = a["short_views"] / 1000 or 1
        print(f"{arm:7} shorts={a['shorts']:3} short_views={a['short_views']:6} related_views={a['clicks']:4} "
              f"({a['clicks'] / k:.2f}/1k)  watch_min={a['minutes']:.0f} ({a['minutes'] / k:.2f}/1k)")
    if not agg:
        print("no Shorts with related_arm yet")
    return agg


def mark(key, target):
    arms = {r["video_id"]: r for r in plan()}
    for v in videos():
        if key in (v["id"], v["video_id"]):
            p = os.path.join(v["dir"], "result.json")
            r = _load(p)
            r["related_video"] = target
            row = arms.get(v["video_id"])
            if row and row["want"] == target:
                r["related_arm"] = row["arm"]
            r["related_set_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            json.dump(r, open(p, "w"), indent=2, ensure_ascii=False)
            print("marked", v["id"], "->", target)
            return
    sys.exit(f"not found: {key}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "mark":
        mark(a[1], a[2])
    elif a and a[0] == "report":
        report()
    elif a and a[0] == "json":
        print(json.dumps([r for r in plan() if r["todo"]], indent=1, ensure_ascii=False))
    else:
        rows = plan()
        todo = [r for r in rows if r["todo"]]
        for r in todo:
            print(f"{'SET ' if r['ready'] else 'WAIT'} p{r['priority']} {r['id']} {r['video_id']} -> {r['want']} "
                  f"({r['why']}: {r['want_title']})  now={r['current']}")
        print(f"{sum(r['ready'] for r in todo)} to set now, {sum(not r['ready'] for r in todo)} waiting, "
              f"{len(rows) - len(todo)} already right")
