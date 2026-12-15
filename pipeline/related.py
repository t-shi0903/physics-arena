"""Shorts "related video" plan (Studio-only setting: the API cannot set it, so Claude does it in YouTube Studio
through the owner's browser; this script says WHAT to set, so the rule is the same every time).

Why: the related-video link under a Short is where our long-form views come from (RELATED_VIDEO was the first long's
main traffic source), and long-form = watch hours + ~10x RPM. A new long left without links got 0 views in 16 h
(2026-12-13), so every new long-form must take over the links as soon as it is public.

Rule (owner 2026-12-10 + 2026-12-13 "それぞれ適切なやつに、長尺出たら変える"):
1. League matchday N >= 2 -> matchday N-1 (series navigation, owner's choice 2026-12-10).
2. Every other Short (incl. Matchday 1) -> the NEWEST PUBLIC long-form that CONTAINS the Short's format
   (a viewer who liked a ring Short gets a long with rings in it); if no long contains it, the newest public long.
   So each new long-form takes over the Shorts of its formats the day it goes public.
3. Only public/unlisted videos appear in Studio's picker: a target that is not public yet waits (shown as WAIT).
   Scheduled (not yet public) Shorts can be edited.

Usage: python pipeline/related.py            # to-do list (Short -> wanted target), no API
       python pipeline/related.py json       # same as JSON (for the browser step)
       python pipeline/related.py mark <short_id_or_video_id> <target_video_id>   # record after saving in Studio
"""
import datetime as dt
import glob
import json
import os
import sys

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


def plan(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    vs = videos()
    by_md = {v["matchday"]: v for v in vs if v["matchday"]}
    rows = []
    for v in vs:
        if v["long"]:
            continue
        md = v["matchday"]
        if md and md >= 2:
            target, why = by_md.get(md - 1), f"previous matchday (MD{md - 1})"
        else:
            target, hit = long_for(v["sim"], now, vs)
            why = "newest long with " + v["sim"] if hit else "newest long"
        if not target:
            continue
        cur = v["result"].get("related_video")
        rows.append({"id": v["id"], "video_id": v["video_id"], "title": v["title"], "current": cur,
                     "want": target["video_id"], "want_title": target["title"], "why": why,
                     "ready": is_public(target, now), "todo": cur != target["video_id"]})
    return rows


def mark(key, target):
    for v in videos():
        if key in (v["id"], v["video_id"]):
            p = os.path.join(v["dir"], "result.json")
            r = _load(p)
            r["related_video"] = target
            json.dump(r, open(p, "w"), indent=2, ensure_ascii=False)
            print("marked", v["id"], "->", target)
            return
    sys.exit(f"not found: {key}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "mark":
        mark(a[1], a[2])
    elif a and a[0] == "json":
        print(json.dumps([r for r in plan() if r["todo"]], indent=1, ensure_ascii=False))
    else:
        rows = plan()
        todo = [r for r in rows if r["todo"]]
        for r in todo:
            print(f"{'SET ' if r['ready'] else 'WAIT'} {r['id']} {r['video_id']} -> {r['want']} "
                  f"({r['why']}: {r['want_title']})  now={r['current']}")
        print(f"{sum(r['ready'] for r in todo)} to set now, {sum(not r['ready'] for r in todo)} waiting, "
              f"{len(rows) - len(todo)} already right")
