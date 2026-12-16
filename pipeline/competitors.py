"""Competitor channel tracker (owner 2026-12-16: "定期的にチェックしていいとこパクって" / "競合調査は常にしていきたい").

niche_scan.py `watch` finds what breaks out per SEARCH query; this follows named CHANNELS (research/competitors.json)
so we see every new upload of the channels doing what we do, how each performs against that channel's own median, and
which ones are outliers worth learning from. Cheap: channels.list + one playlistItems call per channel + videos.list
= ~25 quota units per run (search.list is never used), so it can run every day in the quota window.

  python pipeline/competitors.py run [--force]   (ops-niche-scan.yml, 07:00-07:59 UTC; daily)
  python pipeline/competitors.py report          -> research/competitor_channels.md (no API)

The Claude task "Physics Arena 競合チェック" reads research/competitor_channels.md (section NEW OUTLIERS first), watches
the outliers, writes rows to research/EXTERNAL.md and turns ideas into levers / format backlog. Borrow ideas
(mechanic, title shape, pacing), never their assets or a 1:1 copy of a video.
"""
import datetime as dt
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import niche_scan as ns  # noqa: E402

LIST = os.path.join(ROOT, "research", "competitors.json")
DATA = os.path.join(ROOT, "results", "competitor_channels.json")
MD = os.path.join(ROOT, "research", "competitor_channels.md")
EVERY_H = 20            # at most one run per ~day
OUTLIER = 3.0           # views >= 3x the channel's own median of its last uploads
RECENT = 15             # uploads per channel used for the median


def _load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def run(force=False):
    now = dt.datetime.now(dt.timezone.utc)
    if not force and not (ns.WINDOW_UTC[0] <= now.hour < ns.WINDOW_UTC[1]):
        print("competitors: outside the quota window")
        return
    d = _load(DATA, {"runs": [], "videos": {}, "flagged": []})
    if not force and d["runs"]:
        last = dt.datetime.fromisoformat(d["runs"][-1]["at"])
        if (now - last).total_seconds() < EVERY_H * 3600:
            print("competitors: ran", d["runs"][-1]["at"], "- not due")
            return
    import youtube
    tok = youtube.access_token()
    tracked = _load(LIST, {"channels": []})["channels"]
    run_ = {"at": now.isoformat(timespec="seconds"), "channels": {}, "units": 0}
    try:
        ids = [c["id"] for c in tracked if c.get("id")]
        info = {}
        for k in range(0, len(ids), 50):
            res = ns.get(tok, "channels", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[k:k + 50])})
            run_["units"] += 1
            for c in res.get("items", []):
                info[c["id"]] = c
        for c in tracked:
            if c.get("id") or not c.get("handle"):
                continue
            res = ns.get(tok, "channels", {"part": "snippet,statistics,contentDetails", "forHandle": c["handle"]})
            run_["units"] += 1
            for it in res.get("items", []):
                c["id"] = it["id"]
                info[it["id"]] = it
        vids = []
        for c in tracked:
            it = info.get(c.get("id"))
            if not it:
                continue
            st = it.get("statistics", {})
            up = it["contentDetails"]["relatedPlaylists"]["uploads"]
            res = ns.get(tok, "playlistItems", {"part": "contentDetails", "playlistId": up, "maxResults": 25})
            run_["units"] += 1
            vs = [x["contentDetails"]["videoId"] for x in res.get("items", [])]
            run_["channels"][c["id"]] = {"name": it["snippet"]["title"][:50], "side": c.get("side"),
                                         "subs": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
                                         "views": int(st.get("viewCount", 0)), "n": int(st.get("videoCount", 0)),
                                         "created": it["snippet"]["publishedAt"][:10], "uploads": vs}
            vids += vs
        for k in range(0, len(vids), 50):
            res = ns.get(tok, "videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(vids[k:k + 50])})
            run_["units"] += 1
            for v in res.get("items", []):
                old = d["videos"].get(v["id"], {})
                d["videos"][v["id"]] = {"t": v["snippet"]["title"][:110], "p": v["snippet"]["publishedAt"],
                                        "c": v["snippet"]["channelId"],
                                        "sec": ns.iso_seconds(v["contentDetails"].get("duration")),
                                        "views": int(v.get("statistics", {}).get("viewCount", 0)),
                                        "likes": int(v.get("statistics", {}).get("likeCount", 0) or 0),
                                        "comments": int(v.get("statistics", {}).get("commentCount", 0) or 0),
                                        "seen": old.get("seen", run_["at"])}
    except ns.Quota:
        run_["stopped"] = "quotaExceeded"
    d["runs"] = (d["runs"] + [run_])[-30:]
    # keep only videos still among the channels' latest uploads
    keep = {v for ch in run_["channels"].values() for v in ch["uploads"]}
    if run_["channels"]:
        d["videos"] = {k: v for k, v in d["videos"].items() if k in keep}
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    json.dump(d, open(DATA, "w"), ensure_ascii=False, separators=(",", ":"))
    print("competitors:", len(run_["channels"]), "channels,", run_["units"], "units")
    report()


def _age_days(p, now):
    return max(0.25, (now - dt.datetime.fromisoformat(p.replace("Z", "+00:00"))).total_seconds() / 86400)


def analyse():
    """Per channel: median of recent uploads, outliers (>= OUTLIER x median), subs change since ~7 days ago."""
    d = _load(DATA, None)
    if not d or not d["runs"]:
        return None
    now = dt.datetime.fromisoformat(d["runs"][-1]["at"])
    last = d["runs"][-1]["channels"]
    week = next((r for r in d["runs"] if (now - dt.datetime.fromisoformat(r["at"])).days <= 8), d["runs"][0])
    out = []
    for cid, ch in last.items():
        vs = [dict(d["videos"][v], id=v) for v in ch["uploads"] if v in d["videos"]]
        for v in vs:
            v["age"] = _age_days(v["p"], now)
            v["vpd"] = v["views"] / v["age"]
        settled = [v["views"] for v in vs[:RECENT] if v["age"] >= 2] or [v["views"] for v in vs[:RECENT]]
        med = statistics.median(settled) if settled else 0
        for v in vs:
            v["x"] = (v["views"] / med) if med else 0
            v["outlier"] = med > 0 and v["x"] >= OUTLIER and v["views"] >= 5000
        prev = week["channels"].get(cid, {}).get("subs")
        out.append({"id": cid, **{k: ch[k] for k in ("name", "side", "subs", "views", "n", "created")},
                    "subs_7d": (ch["subs"] - prev) if (prev is not None and ch["subs"] is not None) else None,
                    "median": med, "posts_7d": sum(1 for v in vs if v["age"] <= 7), "videos": vs})
    out.sort(key=lambda c: -(c["subs_7d"] or 0))
    return {"at": d["runs"][-1]["at"], "channels": out}


def report():
    a = analyse()
    if not a:
        print("no competitor channel data yet (runs in the 07 UTC quota window via ops-niche-scan.yml)")
        return
    L = [f"# Competitor channels {a['at'][:10]} (pipeline/competitors.py; list: research/competitors.json)", "",
         "Outside signal = hypotheses. Borrow ideas (mechanic, title shape, pacing), never assets or 1:1 copies.", "",
         f"## NEW OUTLIERS (≥{OUTLIER:g}x the channel's own median, ≥5k views, published in the last 10 days)", "",
         "| x median | views | views/day | sec | channel | title |", "|---|---|---|---|---|---|"]
    hits = [(c, v) for c in a["channels"] for v in c["videos"] if v["outlier"] and v["age"] <= 10]
    hits.sort(key=lambda cv: -cv[1]["vpd"])
    for c, v in hits[:20]:
        L.append(f"| {v['x']:.1f} | {v['views']:,} | {v['vpd']:,.0f} | {v['sec']} | {c['name']} ({c['side']}) | "
                 f"[{v['t']}](https://youtu.be/{v['id']}) |")
    if not hits:
        L.append("| - | - | - | - | - | none this time |")
    L += ["", "## Channels (sorted by subscribers gained in ~7 days)", "",
          "| channel | side | subs | +7d | uploads 7d | median views | created | newest upload |",
          "|---|---|---|---|---|---|---|---|"]
    for c in a["channels"]:
        nv = c["videos"][0] if c["videos"] else None
        newest = f"{nv['t'][:60]} ({nv['views']:,}, {nv['age']:.1f} d)" if nv else "-"
        L.append(f"| {c['name']} | {c['side']} | {c['subs'] if c['subs'] is not None else 'hidden'} | "
                 f"{c['subs_7d'] if c['subs_7d'] is not None else '-'} | {c['posts_7d']} | {c['median']:,.0f} | "
                 f"{c['created']} | {newest} |")
    os.makedirs(os.path.dirname(MD), exist_ok=True)
    open(MD, "w").write("\n".join(L) + "\n")
    print("\n".join(L[:12 + min(len(hits), 20)]))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "run":
        run(force="--force" in sys.argv)
    else:
        report()
