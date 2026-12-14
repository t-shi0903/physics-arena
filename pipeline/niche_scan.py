"""Niche scan: real data on which faceless/automatable YouTube niches grow for NEW channels (owner 2026-12-14).

Why: web "case studies" are mostly marketing (survivorship, unverifiable). This collects our own sample with the
YouTube Data API so the genre decision rests on data:
  - per niche, two searches: order=viewCount (recent winners, published since SINCE) and order=date (what an
    ordinary recent upload in that niche looks like = base rate);
  - channels.list for every channel found (created date, subs, views, video count);
  - videos.list for every video found (duration -> Short or long, views).

Quota safety (uploads share the same 10,000 units/day): search.list costs 100 units, so it only runs in the last
hour before the daily reset (07:00-07:59 UTC = midnight Pacific in winter), when unused units would be lost anyway,
stops at BUDGET units or at the first quotaExceeded, and resumes the next day. produce/comment-watch already treat
quotaExceeded as "wait for the reset".

Usage:
  python pipeline/niche_scan.py run [budget_units] [--force]   (ops-niche-scan.yml; --force ignores the time window)
  python pipeline/niche_scan.py report                         -> research/niche_scan_summary.md (no API)
"""
import datetime as dt
import json
import os
import statistics
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
DATA = os.path.join(ROOT, "results", "niche_scan.json")
REPORT = os.path.join(ROOT, "research", "niche_scan_summary.md")
API = "https://www.googleapis.com/youtube/v3"
SINCE = "2025-06-01T00:00:00Z"      # "recent" winners
NEW_CHANNEL = "2025-01-01"           # channel created on/after this = a new channel
BUDGET = 4000
WINDOW_UTC = (7, 8)                  # hours [start, end) before the Pacific-midnight quota reset

# niche -> search query (English, global). Faceless + automatable candidates, incl. our own genre.
NICHES = {
    "physics_sim": "physics simulation",
    "marble_race": "marble race",
    "ball_battle": "ball battle simulation",
    "countryballs": "countryballs",
    "satisfying": "satisfying animation",
    "sleep_ambient": "rain sounds for sleeping",
    "lofi_music": "lofi music to study",
    "history_doc": "history documentary",
    "science_explain": "science explained",
    "space_doc": "space documentary",
    "geo_compare": "country comparison",
    "data_viz": "data visualization comparison",
    "quiz": "guess the quiz",
    "animal_facts": "animal facts",
    "reddit_story": "reddit stories",
    "mystery": "unsolved mysteries",
    "finance": "personal finance explained",
    "what_if": "what if scenario",
}
ORDERS = ("viewCount", "date")


def load():
    if os.path.exists(DATA):
        with open(DATA) as f:
            return json.load(f)
    return {"searches": {}, "channels": {}, "videos": {}, "runs": []}


def save(d):
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    with open(DATA, "w") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))


class Quota(Exception):
    pass


def get(tok, path, params):
    r = requests.get(f"{API}/{path}", params=params, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    if r.status_code == 403 and "quotaExceeded" in r.text:
        raise Quota()
    r.raise_for_status()
    return r.json()


def iso_seconds(d):
    """ISO-8601 duration (PT1M5S) -> seconds."""
    import re
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return None
    days, h, mi, s = (int(x or 0) for x in m.groups())
    return days * 86400 + h * 3600 + mi * 60 + s


def run(budget=BUDGET, force=False):
    now = dt.datetime.now(dt.timezone.utc)
    if not force and not (WINDOW_UTC[0] <= now.hour < WINDOW_UTC[1]):
        print(f"outside the {WINDOW_UTC} UTC window, nothing to do")
        return
    d = load()
    today = now.strftime("%Y-%m-%d")
    if not force and any(r["date"] == today and not r.get("forced") for r in d["runs"]):
        print("already ran today")
        return
    todo = [(n, o) for n in NICHES for o in ORDERS if f"{n}|{o}" not in d["searches"]]
    import youtube
    tok = youtube.access_token()
    spent, log = 0, {"date": today, "searches": 0, "stopped": None, "forced": force}
    try:
        for niche, order in todo:
            if spent + 100 > budget:
                log["stopped"] = "budget"
                break
            p = {"part": "snippet", "q": NICHES[niche], "type": "video", "order": order, "maxResults": 50,
                 "relevanceLanguage": "en"}
            if order == "viewCount":
                p["publishedAfter"] = SINCE
            res = get(tok, "search", p)
            spent += 100
            log["searches"] += 1
            d["searches"][f"{niche}|{order}"] = {"at": now.isoformat(timespec="seconds"), "items": [
                {"v": it["id"]["videoId"], "c": it["snippet"]["channelId"], "t": it["snippet"]["title"][:90],
                 "p": it["snippet"]["publishedAt"][:10]} for it in res.get("items", []) if it["id"].get("videoId")]}
            save(d)
        # details for everything found (1 unit per 50 ids)
        vids = sorted({i["v"] for s in d["searches"].values() for i in s["items"]} - set(d["videos"]))
        for k in range(0, len(vids), 50):
            res = get(tok, "videos", {"part": "contentDetails,statistics", "id": ",".join(vids[k:k + 50])})
            spent += 1
            for v in res.get("items", []):
                st = v.get("statistics", {})
                d["videos"][v["id"]] = {"sec": iso_seconds(v["contentDetails"].get("duration")),
                                        "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                                        "comments": int(st.get("commentCount", 0))}
        chans = sorted({i["c"] for s in d["searches"].values() for i in s["items"]} - set(d["channels"]))
        for k in range(0, len(chans), 50):
            res = get(tok, "channels", {"part": "snippet,statistics", "id": ",".join(chans[k:k + 50])})
            spent += 1
            for c in res.get("items", []):
                st = c.get("statistics", {})
                d["channels"][c["id"]] = {"t": c["snippet"]["title"][:60], "created": c["snippet"]["publishedAt"][:10],
                                          "country": c["snippet"].get("country"),
                                          "subs": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
                                          "views": int(st.get("viewCount", 0)), "n": int(st.get("videoCount", 0)),
                                          "at": today}
    except Quota:
        log["stopped"] = "quotaExceeded"
    log["units"] = spent
    log["left"] = len([1 for n in NICHES for o in ORDERS if f"{n}|{o}" not in d["searches"]])
    d["runs"].append(log)
    save(d)
    print(json.dumps(log))
    report()


def _months(created, at):
    a = dt.date.fromisoformat(created)
    b = dt.date.fromisoformat(at)
    return max((b - a).days / 30.4, 0.5)


def report():
    d = load()
    lines = ["# Niche scan (pipeline/niche_scan.py, YouTube Data API)", "",
             f"Searches done: {len(d['searches'])}/{len(NICHES) * len(ORDERS)}. "
             f"New channel = created on/after {NEW_CHANNEL}. Winners = top by views among videos published since "
             f"{SINCE[:10]}; typical = newest uploads (base rate).", "",
             "| niche | winners: median views | winners: Shorts % | winners from new channels | new winner channels "
             "≥1k subs | typical: new channels ≥1k subs / new channels | typical: median subs | "
             "best new channel (subs, months) |", "|" + "---|" * 8]
    rows = []
    for n in NICHES:
        w = d["searches"].get(f"{n}|viewCount")
        t = d["searches"].get(f"{n}|date")
        if not w and not t:
            continue
        cell = []
        if w:
            vs = [d["videos"].get(i["v"], {}) for i in w["items"]]
            views = [v["views"] for v in vs if v]
            shorts = [v for v in vs if v and v.get("sec") is not None]
            sh = sum(1 for v in shorts if v["sec"] <= 180)
            wc = {i["c"] for i in w["items"]}
            new = [d["channels"][c] for c in wc if c in d["channels"] and d["channels"][c]["created"] >= NEW_CHANNEL]
            new1k = [c for c in new if (c["subs"] or 0) >= 1000]
            best = max(new, key=lambda c: c["subs"] or 0, default=None)
            cell += [f"{int(statistics.median(views)):,}" if views else "-",
                     f"{100 * sh / len(shorts):.0f}%" if shorts else "-",
                     f"{len(new)}/{len(wc)}", f"{len(new1k)}",
                     ]
            best_s = (f"{best['t']} ({best['subs']:,}, {_months(best['created'], best['at']):.0f} mo)"
                      if best and best["subs"] is not None else "-")
        else:
            cell += ["-"] * 4
            best_s = "-"
        if t:
            tc = {i["c"] for i in t["items"]}
            chs = [d["channels"][c] for c in tc if c in d["channels"]]
            newt = [c for c in chs if c["created"] >= NEW_CHANNEL]
            n1k = sum(1 for c in newt if (c["subs"] or 0) >= 1000)
            subs = [c["subs"] for c in chs if c["subs"] is not None]
            cell += [f"{n1k}/{len(newt)}", f"{int(statistics.median(subs)):,}" if subs else "-"]
        else:
            cell += ["-", "-"]
        rows.append(f"| {n} | " + " | ".join(cell) + f" | {best_s} |")
    lines += rows
    lines += ["", "Caveats: search ranking is not a random sample; channel creation date can predate the niche; "
              "subscriber counts are rounded by YouTube. Use it to compare niches with each other, not as absolute "
              "success rates."]
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "run":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        run(int(args[0]) if args else BUDGET, force="--force" in sys.argv)
    else:
        report()
