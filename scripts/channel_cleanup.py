"""List / delete leftover PRIVATE uploads (withdrawn old versions, tests) on a channel.

  python scripts/channel_cleanup.py audit            -> every upload with privacy, publishAt and repo reference
  python scripts/channel_cleanup.py delete ID [ID..] -> deletes only ids that are still deletable (see below)

Deletable = private or unlisted (withdrawn versions are sometimes left unlisted), no publishAt (not scheduled), and not the current video of any record outside withdrawn/
(videos/*/result.json, queue, channels/*). Public and scheduled videos are never touched; ids must be listed explicitly.
Deleting needs the owner's explicit OK (CLAUDE.md hard rule); the owner OK'd this cleanup 2026-12-14.
Data root: PA_DATA (default "."). Credentials: YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN.
"""
import glob
import json
import os
import sys

import requests

sys.path.insert(0, os.path.dirname(__file__))
import youtube as yt  # noqa: E402

ROOT = os.environ.get("PA_DATA", ".")


def _refs():
    """video id -> where the repo uses it. 'current' = a live record, 'withdrawn' = an old withdrawn version."""
    out = {}
    for f in glob.glob(os.path.join(ROOT, "**", "result.json"), recursive=True):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        vid = (r.get("youtube") or {}).get("video_id")
        if not vid:
            continue
        kind = "withdrawn" if f"{os.sep}withdrawn{os.sep}" in f else "current"
        prev = out.get(vid)
        if prev is None or kind == "current":
            out[vid] = (kind, os.path.relpath(f, ROOT))
    return out


def uploads():
    h = {"Authorization": f"Bearer {yt.access_token()}"}
    ch = requests.get(f"{yt.API}/channels", params={"part": "contentDetails,snippet", "mine": "true"}, headers=h, timeout=30)
    yt.check(ch)
    item = ch.json()["items"][0]
    pl = item["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, tok = [], None
    while True:
        p = {"part": "contentDetails", "playlistId": pl, "maxResults": 50}
        if tok:
            p["pageToken"] = tok
        r = requests.get(f"{yt.API}/playlistItems", params=p, headers=h, timeout=30)
        yt.check(r)
        j = r.json()
        ids += [i["contentDetails"]["videoId"] for i in j.get("items", [])]
        tok = j.get("nextPageToken")
        if not tok:
            break
    vids = []
    for i in range(0, len(ids), 50):
        r = requests.get(f"{yt.API}/videos", params={"part": "status,snippet", "id": ",".join(ids[i:i + 50])},
                         headers=h, timeout=30)
        yt.check(r)
        vids += r.json().get("items", [])
    return item["snippet"]["title"], vids


def rows():
    title, vids = uploads()
    refs = _refs()
    out = []
    for v in vids:
        s = v["status"]
        ref = refs.get(v["id"], ("none", ""))
        deletable = s["privacyStatus"] in ("private", "unlisted") and not s.get("publishAt") and ref[0] != "current"
        out.append({"id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"].get("publishedAt"),
                    "privacy": s["privacyStatus"], "publishAt": s.get("publishAt"), "ref": ref[0], "file": ref[1],
                    "deletable": deletable})
    return title, out


if __name__ == "__main__":
    cmd = sys.argv[1]
    title, rs = rows()
    if cmd == "audit":
        print(f"channel: {title}  uploads: {len(rs)}")
        for r in sorted(rs, key=lambda r: (not r["deletable"], r["published"] or "")):
            print(f"{'DELETABLE' if r['deletable'] else 'keep     '} {r['id']} {r['privacy']:8} "
                  f"publishAt={r['publishAt'] or '-':25} ref={r['ref']:9} {r['file']:40} {r['title'][:70]}")
    elif cmd == "delete":
        by = {r["id"]: r for r in rs}
        res = []
        for vid in sys.argv[2:]:
            r = by.get(vid)
            if not r:
                res.append({"id": vid, "result": "not on this channel"})
            elif not r["deletable"]:
                res.append({"id": vid, "result": f"skipped ({r['privacy']}, publishAt={r['publishAt']}, ref={r['ref']})"})
            else:
                d = requests.delete(f"{yt.API}/videos", params={"id": vid},
                                    headers={"Authorization": f"Bearer {yt.access_token()}"}, timeout=60)
                yt.check(d)
                res.append({"id": vid, "result": "deleted", "was": r["privacy"], "title": r["title"]})
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        raise SystemExit(f"unknown command {cmd}")
