"""Where are viewer comments the bot does not see? (2026-12-11: owner saw comments, engage logged none for 18 h.)

Counts per public video: YouTube published / heldForReview / likelySpam threads and how many have no reply from us,
plus Facebook/Instagram comments on our cross-posted reels. Read-only. Prints a summary (no tokens, no full texts).
"""
import datetime as dt
import glob
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))


def yt():
    import youtube
    me = youtube.my_channel_id()
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        res = json.load(open(f))
        if "youtube" not in res or dt.datetime.fromisoformat(res["posted_at"]) > now:
            continue
        vid = res["youtube"]["video_id"]
        row = {"id": res["id"], "vid": vid}
        for st in ("published", "heldForReview", "likelySpam"):
            r = requests.get(f"{youtube.API}/commentThreads", params={
                "part": "snippet,replies", "videoId": vid, "maxResults": 100, "moderationStatus": st,
                "textFormat": "plainText"}, headers=youtube._h(), timeout=30)
            if r.status_code >= 400:
                row[st] = f"err {r.status_code} {r.text[:120]}"
                continue
            items = r.json().get("items", [])
            viewer = [t for t in items
                      if t["snippet"]["topLevelComment"]["snippet"].get("authorChannelId", {}).get("value") != me]
            unanswered = [t for t in viewer if not any(
                c["snippet"].get("authorChannelId", {}).get("value") == me
                for c in t.get("replies", {}).get("comments", []))]
            row[st] = f"{len(viewer)} viewer / {len(unanswered)} no reply"
        out.append(row)
    return out


def meta():
    import social
    if not social.enabled():
        return {"skipped": "no META secrets"}
    G = social.GRAPH
    rep = {}
    page = os.environ["META_PAGE_ID"]
    try:
        r = social._check(requests.get(f"{G}/{page}/video_reels", params={
            "fields": "id,description,comments.summary(true).limit(50){id,message,from,created_time,comments{from}}",
            "limit": 50, "access_token": social._tok()}, timeout=30))
        rows = []
        for v in r.get("data", []):
            cs = v.get("comments", {}).get("data", [])
            rows.append({"id": v["id"], "comments": len(cs), "no_reply": sum(
                1 for c in cs if not any(x.get("from", {}).get("id") == page
                                         for x in c.get("comments", {}).get("data", [])))})
        rep["facebook"] = rows
    except Exception as e:  # noqa: BLE001
        rep["facebook"] = f"err {str(e)[:300]}"
    ig = os.environ.get("META_IG_USER_ID")
    if ig:
        try:
            r = social._check(requests.get(f"{G}/{ig}/media", params={
                "fields": "id,caption,comments_count,comments{id,text,username,timestamp,replies{username}}",
                "limit": 50, "access_token": social._tok(True)}, timeout=30))
            me = social._check(requests.get(f"{G}/{ig}", params={"fields": "username",
                                            "access_token": social._tok(True)}, timeout=30)).get("username")
            rows = []
            for m in r.get("data", []):
                cs = m.get("comments", {}).get("data", [])
                rows.append({"id": m["id"], "count": m.get("comments_count"), "listed": len(cs), "no_reply": sum(
                    1 for c in cs if not any(x.get("username") == me for x in c.get("replies", {}).get("data", [])))})
            rep["instagram"] = rows
        except Exception as e:  # noqa: BLE001
            rep["instagram"] = f"err {str(e)[:300]}"
    return rep


if __name__ == "__main__":
    for row in yt():
        print(json.dumps(row, ensure_ascii=False))
    print(json.dumps(meta(), ensure_ascii=False))
