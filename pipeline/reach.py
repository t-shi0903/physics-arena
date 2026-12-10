"""Daily per-video thumbnail impressions + CTR -> results/reach.json (for pipeline/thumbs.py).

The YouTube Analytics API (v2) has no impressions/CTR. The YouTube Reporting API has them since 2026-01:
report type channel_reach_basic_a1 = date (Pacific), channel_id, video_id, video_thumbnail_impressions,
video_thumbnail_impressions_ctr (fraction 0..1). Reporting is a bulk API: we create one job once, YouTube then
writes one CSV per day (first file ~48 h after the job is created, with a 30-day backfill; files kept 60 days).
Needs the yt-analytics.readonly scope (we have it) and "YouTube Reporting API" enabled in the Google Cloud project.

Also adds daily views + averageViewDuration per tested video (Analytics API, dimension day) so a thumbnail that
wins clicks but loses watch time (clickbait) is not promoted.

results/reach.json: {"job": id, "seen": [report ids], "videos": {video_id: {date: {impr, ctr, views, avd}}},
                     "status": "...", "updated": iso}
Never fails the collect run: errors are written to "status".
"""
import csv
import datetime as dt
import glob
import io
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
OUT = os.path.join(ROOT, "results", "reach.json")
API = "https://youtubereporting.googleapis.com/v1"
TYPE = "channel_reach_basic_a1"


def _get(tok, url, **params):
    # requests drops the Authorization header if a redirect leaves the host
    r = requests.get(url, params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} {url.split('?')[0][-60:]}: {r.text[:300]}")
    return r


def ensure_job(tok, state):
    if state.get("job"):
        return state["job"]
    jobs = _get(tok, API + "/jobs").json().get("jobs", [])
    mine = sorted((j for j in jobs if j.get("reportTypeId") == TYPE), key=lambda j: j.get("createTime", ""))
    if mine:
        state["job"] = mine[0]["id"]
    else:
        r = requests.post(API + "/jobs", json={"reportTypeId": TYPE, "name": "physics-arena reach"},
                          headers={"Authorization": f"Bearer {tok}"}, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"create job HTTP {r.status_code}: {r.text[:300]}")
        state["job"] = r.json()["id"]
        state["job_created"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
    return state["job"]


def pull_reports(tok, state):
    job = ensure_job(tok, state)
    seen = set(state.get("seen", []))
    reports, page = [], None
    while True:
        js = _get(tok, f"{API}/jobs/{job}/reports", **({"pageToken": page} if page else {})).json()
        reports += js.get("reports", [])
        page = js.get("nextPageToken")
        if not page:
            break
    new = sorted((r for r in reports if r["id"] not in seen), key=lambda r: r.get("createTime", ""))
    videos = state.setdefault("videos", {})
    for rep in new[:40]:   # bounded per run (first run after the backfill has ~30 files)
        body = _get(tok, rep["downloadUrl"]).content.decode("utf-8")
        for row in csv.DictReader(io.StringIO(body)):
            d = row.get("date", "")
            day = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d
            x = videos.setdefault(row["video_id"], {}).setdefault(day, {})
            x["impr"] = int(float(row.get("video_thumbnail_impressions") or 0))
            x["ctr"] = round(float(row.get("video_thumbnail_impressions_ctr") or 0), 5)
        seen.add(rep["id"])
    state["seen"] = sorted(seen)[-400:]
    return len(new)


def daily_views(tok, state):
    """views + averageViewDuration per Pacific day for videos in a thumbnail test (last 14 days)."""
    vids = []
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        if r.get("thumb_test") and "youtube" in r:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(r["posted_at"])
            if dt.timedelta(0) < age < dt.timedelta(days=16):
                vids.append(r["youtube"]["video_id"])
    start = (dt.date.today() - dt.timedelta(days=16)).isoformat()
    for v in vids:
        js = _get(tok, "https://youtubeanalytics.googleapis.com/v2/reports", ids="channel==MINE",
                  startDate=start, endDate=dt.date.today().isoformat(), dimensions="day",
                  metrics="views,averageViewDuration", filters=f"video=={v}").json()
        for day, views, avd in js.get("rows", []):
            x = state.setdefault("videos", {}).setdefault(v, {}).setdefault(day, {})
            x["views"], x["avd"] = int(views), float(avd)
    return len(vids)


def main():
    import youtube
    state = json.load(open(OUT)) if os.path.exists(OUT) else {}
    tok = youtube.access_token()
    msgs = []
    try:
        msgs.append(f"{pull_reports(tok, state)} new reach reports")
    except Exception as e:  # noqa: BLE001
        msgs.append(f"reach report error: {e}"[:400])
    try:
        msgs.append(f"daily views for {daily_views(tok, state)} tested videos")
    except Exception as e:  # noqa: BLE001
        msgs.append(f"daily views error: {e}"[:300])
    state["status"] = "; ".join(msgs)
    state["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(state, open(OUT, "w"), indent=1, sort_keys=True)
    print(state["status"])
    try:   # promote / drop thumbnail styles with the fresh numbers
        sys.path.insert(0, os.path.join(ROOT, "pipeline"))
        import thumbs
        thumbs.evaluate()
        print(thumbs.report())
    except Exception as e:  # noqa: BLE001
        print("thumbs.evaluate failed:", e)


if __name__ == "__main__":
    main()
