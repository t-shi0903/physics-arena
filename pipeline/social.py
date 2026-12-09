"""Cross-post Shorts to a Facebook Page (Reels) and Instagram (Reels) with Meta's official Graph API.

Owner 2026-12-09: "やる価値あるなら全部" + no paid services -> Meta only (free, official API, fully automatic).
Facebook Page reels can earn in Japan (Content Monetization, invite-only); Instagram is reach.
See MARKET_ANALYSIS.md 2026-12-09 and OWNER_TODO.md (Meta setup).

Secrets (GitHub): META_PAGE_ID, META_PAGE_TOKEN (long-lived Page token: pages_manage_posts, pages_read_engagement,
pages_show_list, instagram_basic, instagram_content_publish), META_IG_USER_ID (optional: Instagram is skipped
without it). Nothing here runs unless META_PAGE_ID and META_PAGE_TOKEN are set.

Timing: YouTube uploads are scheduled days ahead (publishAt), but these APIs have no reliable scheduling for both
platforms, so produce.py keeps the mp4 in social/ (Actions cache) and the "social" pending chore posts it on the
first produce run after the YouTube publish time. Both use local-file resumable upload (rupload.facebook.com),
so no public file hosting is needed.
"""
import glob
import os
import time

import requests

VER = os.environ.get("META_GRAPH_VERSION", "v25.0")
GRAPH = f"https://graph.facebook.com/{VER}"
RUPLOAD = "https://rupload.facebook.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STASH = os.path.join(ROOT, "social")
YT_HANDLE = "@PhysicsArenaShorts"


def enabled():
    return bool(os.environ.get("META_PAGE_ID") and os.environ.get("META_PAGE_TOKEN"))


def _tok(ig=False):
    return (ig and os.environ.get("META_IG_TOKEN")) or os.environ["META_PAGE_TOKEN"]


def _check(r):
    try:
        j = r.json()
    except ValueError:
        j = {"raw": r.text[:300]}
    if r.status_code >= 400 or (isinstance(j, dict) and "error" in j):
        raise RuntimeError(f"{r.request.method} {r.url.split('?')[0]} -> {r.status_code} {str(j)[:400]}")
    return j


def caption(item, title=None):
    """Short caption: title, one hook line, where the full series lives, a few hashtags (no #shorts)."""
    import metadata
    f = metadata.info(item)
    tags = [t for t in f["tags"] if t.lower() != "#shorts"]
    for t in ("#physics", "#simulation", "#satisfying"):
        if t not in tags:
            tags.append(t)
    noun = "country" if item.get("spec", {}).get("league") or item.get("spec", {}).get("countries") else "color"
    hook = f"Pick your {noun} before the start 👇"
    if item.get("spec", {}).get("league"):
        more = f"Every matchday + the full table: YouTube {YT_HANDLE}"
    else:
        more = f"Daily physics battles + long tournaments: YouTube {YT_HANDLE}"
    return f"{title or item['meta']['title']}\n\n{hook}\n{more}\n\n" + " ".join(tags[:6])


def post_facebook(mp4, text):
    page = os.environ["META_PAGE_ID"]
    j = _check(requests.post(f"{GRAPH}/{page}/video_reels",
                             data={"upload_phase": "start", "access_token": _tok()}, timeout=60))
    vid = j["video_id"]
    with open(mp4, "rb") as fh:
        _check(requests.post(f"{RUPLOAD}/video-upload/{VER}/{vid}", data=fh, timeout=600, headers={
            "Authorization": f"OAuth {_tok()}", "offset": "0", "file_size": str(os.path.getsize(mp4)),
            "Content-Type": "application/octet-stream"}))
    _check(requests.post(f"{GRAPH}/{page}/video_reels", timeout=60, data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": text,
        "access_token": _tok()}))
    return {"video_id": vid}


def post_instagram(mp4, text):
    ig = os.environ["META_IG_USER_ID"]
    j = _check(requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": text, "share_to_feed": "true",
        "access_token": _tok(True)}))
    cid = j["id"]
    with open(mp4, "rb") as fh:
        _check(requests.post(f"{RUPLOAD}/ig-api-upload/{VER}/{cid}", data=fh, timeout=600, headers={
            "Authorization": f"OAuth {_tok(True)}", "offset": "0", "file_size": str(os.path.getsize(mp4))}))
    status = ""
    for _ in range(40):                      # Meta: poll about once a minute; Shorts usually finish in < 1 min
        status = _check(requests.get(f"{GRAPH}/{cid}", timeout=30, params={
            "fields": "status_code,status", "access_token": _tok(True)})).get("status_code", "")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"instagram container {cid} {status}")
        time.sleep(15)
    else:
        raise RuntimeError(f"instagram container {cid} not ready ({status})")
    j = _check(requests.post(f"{GRAPH}/{ig}/media_publish", timeout=60,
                             data={"creation_id": cid, "access_token": _tok(True)}))
    return {"media_id": j["id"]}


def publish(mp4, item, done=None, title=None):
    """Post to every configured Meta platform not yet in `done`. Returns the merged record; raises if any failed
    (the caller keeps the chore pending and retries)."""
    out = dict(done or {})
    text = caption(item, title)
    errors = []
    targets = [("facebook", post_facebook)] + ([("instagram", post_instagram)]
                                               if os.environ.get("META_IG_USER_ID") else [])
    for name, fn in targets:
        if name in out:
            continue
        try:
            out[name] = fn(mp4, text)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {str(e)[:300]}")
    if errors:
        err = RuntimeError("; ".join(errors))
        err.partial = out
        raise err
    return out


def stash_path(item_id):
    return os.path.join(STASH, f"{item_id}.mp4")


def stash(mp4, item_id):
    import shutil
    os.makedirs(STASH, exist_ok=True)
    shutil.copyfile(mp4, stash_path(item_id))


def prune(keep_ids):
    """Drop stashed files no longer needed (keeps the Actions cache small)."""
    for f in glob.glob(os.path.join(STASH, "*.mp4")):
        if os.path.basename(f)[:-4] not in keep_ids:
            os.remove(f)
