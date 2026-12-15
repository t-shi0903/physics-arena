"""Collect performance numbers for every posted video and write results/latest.json
plus a dated snapshot results/daily/<date>.json.

Per video: YouTube Data API (views, likes, comments) + YouTube Analytics API
(averageViewPercentage, averageViewDuration, subscribersGained, shares, engagedViews when available).
"""
import datetime as dt
import glob
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import youtube  # noqa: E402

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"


def analytics(tok, ids, start):
    out = {}
    end = dt.date.today().isoformat()
    for chunk in [ids[i:i + 50] for i in range(0, len(ids), 50)]:
        params = {
            "ids": "channel==MINE", "startDate": start, "endDate": end, "dimensions": "video",
            "metrics": "views,engagedViews,averageViewDuration,averageViewPercentage,likes,comments,shares,"
                       "subscribersGained",
            "filters": "video==" + ",".join(chunk), "maxResults": 200,
        }
        r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
        if r.status_code == 400:   # engagedViews not accepted in this combination: retry without it
            params["metrics"] = params["metrics"].replace("engagedViews,", "")
            r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
        if r.status_code >= 400:
            print("analytics error", r.status_code, r.text[:500], file=sys.stderr)
            continue
        js = r.json()
        cols = [c["name"] for c in js.get("columnHeaders", [])]
        for row in js.get("rows", []):
            d = dict(zip(cols, row))
            out[d.pop("video")] = d
    return out


def retention(tok, video_id, start):
    """Audience retention curve: share of viewers still watching at each 5 % of the video (1.0 = all who started).
    Shows WHERE people leave (hook, a dead stretch, before the ending) - the planner maps it to video seconds."""
    params = {"ids": "channel==MINE", "startDate": start, "endDate": dt.date.today().isoformat(),
              "dimensions": "elapsedVideoTimeRatio", "metrics": "audienceWatchRatio,relativeRetentionPerformance",
              "filters": f"video=={video_id}"}
    r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    if r.status_code == 400:   # relative retention (vs. similar YouTube videos) not available: plain curve only
        params["metrics"] = "audienceWatchRatio"
        r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    if r.status_code >= 400:
        return {"error": r.text[:200]}
    # rows: [ratio, watchRatio(, relativePerformance 0..1 = vs similar-length YouTube videos)]
    return [[round(x[0], 2)] + [round(y, 3) for y in x[1:]] for x in r.json().get("rows", [])
            if round(x[0] * 100) % 5 == 0]


def breakdown(tok, dim, start, metrics="views,estimatedMinutesWatched", top=15):
    """Channel-level split, e.g. by country (are we reaching US/UK/EU?) or traffic source (Shorts feed, search...)."""
    params = {"ids": "channel==MINE", "startDate": start, "endDate": dt.date.today().isoformat(),
              "dimensions": dim, "metrics": metrics, "sort": "-views", "maxResults": top}
    r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    if r.status_code >= 400:
        return {"error": r.text[:300]}
    js = r.json()
    cols = [c["name"] for c in js.get("columnHeaders", [])]
    return [dict(zip(cols, row)) for row in js.get("rows", [])]


def related_in(tok, posted, start):
    """Which Shorts sent viewers to which video through the Shorts "related video" link (pipeline/related.py A/B):
    target video_id -> [{"source": Short video_id, "views", "minutes"}]. Targets = long-form + league matchdays."""
    out = {}
    for p in posted:
        if not (p.get("long") or (p.get("labels") or {}).get("league")):
            continue
        params = {"ids": "channel==MINE", "startDate": start, "endDate": dt.date.today().isoformat(),
                  "dimensions": "insightTrafficSourceDetail", "metrics": "views,estimatedMinutesWatched",
                  "filters": f"video=={p['video_id']};insightTrafficSourceType==RELATED_VIDEO",
                  "sort": "-views", "maxResults": 25}
        try:
            r = requests.get(ANALYTICS, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
        except Exception:
            continue
        if r.status_code >= 400:
            print("related_in error", p["video_id"], r.status_code, r.text[:200], file=sys.stderr)
            continue
        rows = r.json().get("rows") or []
        if rows:
            out[p["video_id"]] = [{"source": x[0], "views": int(x[1]), "minutes": round(float(x[2]), 1)}
                                  for x in rows]
    return out


def main():
    posted = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = json.load(open(f))
        item = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
        if "youtube" in r and dt.datetime.fromisoformat(r["posted_at"]) <= dt.datetime.now(dt.timezone.utc):
            posted.append({"id": r["id"], "video_id": r["youtube"]["video_id"], "posted_at": r["posted_at"],
                           "labels": item.get("labels", {}), "title": item["meta"]["title"],
                           "duration": r["render"]["duration"], "long": item.get("format") == "long"})
    if not posted:
        print("nothing posted yet")
        return
    tok = youtube.access_token()
    basic = {v["id"]: v for v in youtube.stats([p["video_id"] for p in posted])} if posted else {}
    start = min(p["posted_at"][:10] for p in posted)
    ana = analytics(tok, [p["video_id"] for p in posted], start)
    chan = youtube.channel()
    now = dt.datetime.now(dt.timezone.utc)
    rows = []
    for p in posted:
        b = basic.get(p["video_id"], {})
        age_h = (now - dt.datetime.fromisoformat(p["posted_at"])).total_seconds() / 3600
        st = b.get("stats", {})
        v = int(st.get("viewCount", 0) or 0)
        a = ana.get(p["video_id"], {})

        def per1k(x):
            return round(1000 * float(x or 0) / v, 2) if v else None
        rates = {"likes_per_1k": per1k(st.get("likeCount")), "comments_per_1k": per1k(st.get("commentCount")),
                 "subs_per_1k": per1k(a.get("subscribersGained")), "shares_per_1k": per1k(a.get("shares"))}
        if a.get("engagedViews"):   # Shorts: views count every start; engaged = stayed past the first moment
            rates["stayed_pct"] = round(100 * float(a["engagedViews"]) / v, 1) if v else None
            rates["subs_per_1k_engaged"] = round(1000 * float(a.get("subscribersGained") or 0) / float(a["engagedViews"]), 2)
        res_f = os.path.join(ROOT, "videos", p["id"], "result.json")
        san = (json.load(open(res_f)).get("render", {}).get("sanity") or {}) if os.path.exists(res_f) else {}
        quality = {k: san[k] for k in ("max_quiet", "max_no_hit", "climax_ratio", "lead_changes") if k in san}
        ret = retention(tok, p["video_id"], start) if 24 <= age_h <= 24 * 21 else None   # data lags ~1-2 days
        rows.append({**p, "age_hours": round(age_h, 1), "stats": st, "rates": rates,
                     "privacy": b.get("privacy"), "analytics": a, "quality": quality,
                     **({"retention": ret} if ret else {})})
    since = (now - dt.timedelta(days=28)).date().isoformat()
    snap = {"collected_at": now.isoformat(), "channel": chan, "videos": rows,
            "by_country_28d": breakdown(tok, "country", since),
            "by_traffic_source_28d": breakdown(tok, "insightTrafficSourceType", since),
            "related_in": related_in(tok, posted, start)}
    os.makedirs(os.path.join(ROOT, "results", "daily"), exist_ok=True)
    json.dump(snap, open(os.path.join(ROOT, "results", "latest.json"), "w"), indent=1, ensure_ascii=False)
    json.dump(snap, open(os.path.join(ROOT, "results", "daily", now.date().isoformat() + ".json"), "w"),
              indent=1, ensure_ascii=False)
    print(f"collected {len(rows)} videos")


if __name__ == "__main__":
    main()
