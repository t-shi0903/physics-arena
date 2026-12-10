"""Minimal YouTube client for Physics Arena (no extra SDK needed).

Credentials come from environment variables (GitHub Actions secrets):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

Usage:
  python scripts/youtube.py upload video.mp4 meta.json   -> prints JSON {video_id, ...}
  python scripts/youtube.py channel                       -> prints channel info
  python scripts/youtube.py stats VIDEO_ID [VIDEO_ID...]  -> prints basic statistics
"""
import json
import os
import sys

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"


def check(r):
    if r.status_code >= 400:
        # Google error bodies contain no secrets; print them to make failures debuggable
        print(f"HTTP {r.status_code}: {r.text[:2000]}", file=sys.stderr)
        # the reason (uploadLimitExceeded, quotaExceeded...) must be in str(e): callers decide by it
        raise requests.HTTPError(f"{r.status_code} {r.reason}: {r.text[:600]}", response=r)


def access_token():
    r = requests.post(TOKEN_URL, data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def upload(path, meta):
    tok = access_token()
    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta.get("description", ""),
            "tags": meta.get("tags", []),
            "categoryId": meta.get("category_id", "28"),  # Science & Technology
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": meta.get("privacy", "private"),
            "selfDeclaredMadeForKids": False,
        },
    }
    if meta.get("publish_at"):
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = meta["publish_at"]
    part = "snippet,status"
    if meta.get("localizations"):   # translated titles/descriptions (pipeline/localize.py); free at upload time
        body["localizations"] = meta["localizations"]
        part += ",localizations"
    init = requests.post(
        UPLOAD, params={"uploadType": "resumable", "part": part},
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(os.path.getsize(path))},
        data=json.dumps(body), timeout=60)
    check(init)
    loc = init.headers["Location"]
    with open(path, "rb") as f:
        r = requests.put(loc, headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4"},
                         data=f, timeout=600)
    check(r)
    v = r.json()
    return {"video_id": v["id"], "status": v.get("status", {}), "title": v["snippet"]["title"]}


def set_thumbnail(video_id, png_path):
    """Custom thumbnail (needs a phone-verified channel). Used for long-form videos."""
    with open(png_path, "rb") as f:
        r = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                          params={"videoId": video_id, "uploadType": "media"},
                          headers={"Authorization": f"Bearer {access_token()}", "Content-Type": "image/png"},
                          data=f.read(), timeout=120)
    check(r)
    return {"ok": True}


def update_description(video_id, fn):
    """Rewrite one video's description with fn(old) -> new (videos.update needs title + categoryId too)."""
    h = {"Authorization": f"Bearer {access_token()}"}
    r = requests.get(f"{API}/videos", params={"part": "snippet", "id": video_id}, headers=h, timeout=30)
    check(r)
    items = r.json().get("items", [])
    if not items:
        return {"skipped": "not found"}
    sn = items[0]["snippet"]
    new = fn(sn.get("description", ""))
    if new == sn.get("description", ""):
        return {"unchanged": True}
    body = {"id": video_id, "snippet": {k: sn[k] for k in ("title", "categoryId", "tags", "defaultLanguage") if k in sn}}
    body["snippet"]["description"] = new
    u = requests.put(f"{API}/videos", params={"part": "snippet"}, headers={**h, "Content-Type": "application/json"},
                     data=json.dumps(body), timeout=30)
    check(u)
    return {"updated": True}


def set_public(video_id):
    tok = access_token()
    # part=status replaces the whole status: fields left out fall back to defaults (2026-12-09r came back with
    # embeddable=false and publicStatsViewable=false, i.e. hidden like counts), so send the upload's values too
    body = {"id": video_id, "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                                        "embeddable": True, "publicStatsViewable": True, "license": "youtube"}}
    r = requests.put(f"{API}/videos", params={"part": "status"},
                     headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                     data=json.dumps(body), timeout=60)
    check(r)
    return r.json().get("status", {})



def unschedule(video_id):
    """Keep a scheduled private video private for good (clears publishAt). Reversible; never deletes.
    Omitting publishAt in an update keeps it (seen 2026-12-09), so: explicit null first, then a private ->
    unlisted -> private round trip (a non-private status cannot carry publishAt). Verified with a GET each time."""
    tok = access_token()
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

    def put(st):
        body = {"id": video_id, "status": {**st, "selfDeclaredMadeForKids": False}}
        r = requests.put(f"{API}/videos", params={"part": "status"}, headers=h, data=json.dumps(body), timeout=60)
        check(r)
        g = requests.get(f"{API}/videos", params={"part": "status", "id": video_id}, headers=h, timeout=30)
        check(g)
        items = g.json().get("items", [])
        return items[0]["status"] if items else {}

    st = put({"privacyStatus": "private", "publishAt": None})
    print("after publishAt=null:", st)
    if st.get("publishAt"):
        st = put({"privacyStatus": "unlisted"})
        print("after unlisted:", st)
        if st.get("privacyStatus") == "unlisted" and not st.get("publishAt"):
            st = put({"privacyStatus": "private"})
            print("after private:", st)
    return st


def remove_playlist_item(playlist_item_id):
    r = requests.delete(f"{API}/playlistItems", params={"id": playlist_item_id},
                        headers={"Authorization": f"Bearer {access_token()}"}, timeout=30)
    check(r)
    return True

def delete_if_private(video_id):
    """Delete a video ONLY if it is private (safety: never deletes public videos). Owner OK required."""
    info = stats([video_id])
    if not info:
        return {"id": video_id, "result": "not found"}
    if info[0]["privacy"] != "private":
        return {"id": video_id, "result": f"skipped ({info[0]['privacy']})"}
    tok = access_token()
    r = requests.delete(f"{API}/videos", params={"id": video_id}, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    check(r)
    return {"id": video_id, "result": "deleted"}


def recent_titles(n=50):
    """Titles of the channel's most recent uploads (any privacy)."""
    tok = access_token()
    h = {"Authorization": f"Bearer {tok}"}
    ch = requests.get(f"{API}/channels", params={"part": "contentDetails", "mine": "true"}, headers=h, timeout=30)
    check(ch)
    pl = ch.json()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    r = requests.get(f"{API}/playlistItems", params={"part": "snippet", "playlistId": pl, "maxResults": n}, headers=h, timeout=30)
    check(r)
    return {i["snippet"]["title"]: i["snippet"]["resourceId"]["videoId"] for i in r.json().get("items", [])}


def _h():
    return {"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json"}


def post_comment(video_id, text):
    """Top-level comment from the channel (needs youtube.force-ssl scope)."""
    body = {"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}
    r = requests.post(f"{API}/commentThreads", params={"part": "snippet"}, headers=_h(), data=json.dumps(body), timeout=30)
    check(r)
    return r.json()["id"]


def reply(parent_id, text):
    body = {"snippet": {"parentId": parent_id, "textOriginal": text}}
    r = requests.post(f"{API}/comments", params={"part": "snippet"}, headers=_h(), data=json.dumps(body), timeout=30)
    check(r)
    return r.json()["id"]


_ME = []


def me():
    if not _ME:
        _ME.append(my_channel_id())
    return _ME[0]


def all_threads(video_id):
    """Every comment thread of a video (all pages), each with all its replies loaded."""
    out, page = [], None
    while True:
        params = {"part": "snippet,replies", "videoId": video_id, "maxResults": 100, "textFormat": "plainText"}
        if page:
            params["pageToken"] = page
        r = requests.get(f"{API}/commentThreads", params=params, headers=_h(), timeout=30)
        if r.status_code == 403 and "commentsDisabled" in r.text:
            return []
        check(r)
        d = r.json()
        out += d.get("items", [])
        page = d.get("nextPageToken")
        if not page:
            break
    for th in out:
        if th["snippet"].get("totalReplyCount", 0) > len(th.get("replies", {}).get("comments", [])):
            th.setdefault("replies", {})["comments"] = thread_replies(th["id"])
    return out


def is_mine(c):
    return c["snippet"].get("authorChannelId", {}).get("value") == me()


def post_comment_once(video_id, text):
    """Owner 2026-12-10 ("自分のコメントつきすぎ"): the channel's own top-level comment is posted at most ONCE per
    video, checked against YouTube itself (not result.json, which a lost commit or a stale queued run can roll back:
    2026-12-09r got 5 copies). Returns the existing comment's id instead of posting a second one."""
    for th in all_threads(video_id):
        if is_mine(th["snippet"]["topLevelComment"]):
            return th["id"]
    return post_comment(video_id, text)


def reply_once(thread_id, text, since=None):
    """Reply unless the channel already replied in this thread (after `since`, an ISO time, if given)."""
    for c in thread_replies(thread_id):
        if is_mine(c) and (since is None or c["snippet"].get("publishedAt", "") >= since[:19]):
            return c["id"]
    return reply(thread_id, text)


def delete_comment(comment_id):
    r = requests.delete(f"{API}/comments", params={"id": comment_id}, headers=_h(), timeout=30)
    check(r)


def thread_replies(thread_id):
    r = requests.get(f"{API}/comments", params={"part": "snippet", "parentId": thread_id, "maxResults": 100,
                     "textFormat": "plainText"}, headers=_h(), timeout=30)
    check(r)
    return r.json().get("items", [])


def threads(video_id, max_results=100):
    r = requests.get(f"{API}/commentThreads", params={"part": "snippet,replies", "videoId": video_id,
                     "maxResults": max_results, "order": "time", "textFormat": "plainText"}, headers=_h(), timeout=30)
    if r.status_code == 403 and "commentsDisabled" in r.text:
        return []
    check(r)
    return r.json().get("items", [])


def my_channel_id():
    r = requests.get(f"{API}/channels", params={"part": "id", "mine": "true"}, headers=_h(), timeout=30)
    check(r)
    return r.json()["items"][0]["id"]


def ensure_playlist(title, description=""):
    r = requests.get(f"{API}/playlists", params={"part": "snippet", "mine": "true", "maxResults": 50}, headers=_h(), timeout=30)
    check(r)
    for p in r.json().get("items", []):
        if p["snippet"]["title"] == title:
            return p["id"]
    body = {"snippet": {"title": title, "description": description}, "status": {"privacyStatus": "public"}}
    r = requests.post(f"{API}/playlists", params={"part": "snippet,status"}, headers=_h(), data=json.dumps(body), timeout=30)
    check(r)
    return r.json()["id"]


def add_to_playlist(playlist_id, video_id):
    body = {"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}
    for i in range(4):   # playlistItems.insert often answers 409 Conflict right after another insert; retry
        r = requests.post(f"{API}/playlistItems", params={"part": "snippet"}, headers=_h(), data=json.dumps(body),
                          timeout=30)
        if r.status_code not in (409, 500, 503) or i == 3:
            break
        import time
        time.sleep(5 * (i + 1))
    check(r)
    return r.json()["id"]


def videos_meta(ids):
    """snippet + localizations + status for up to 50 videos per call (1 quota unit per call)."""
    out = {}
    for i in range(0, len(ids), 50):
        r = requests.get(f"{API}/videos", params={"part": "snippet,localizations,status", "id": ",".join(ids[i:i + 50]),
                         "maxResults": 50}, headers=_h(), timeout=30)
        check(r)
        for v in r.json().get("items", []):
            out[v["id"]] = v
    return out


def set_localizations(video_id, snippet, localizations):
    """Replace a video's localizations (50 units). snippet = the video's current snippet (sent back unchanged,
    because part=snippet replaces every snippet field; defaultLanguage is required for localizations)."""
    sn = {k: snippet[k] for k in ("title", "description", "tags", "categoryId", "defaultLanguage") if k in snippet}
    sn.setdefault("defaultLanguage", "en")
    body = {"id": video_id, "snippet": sn, "localizations": localizations}
    r = requests.put(f"{API}/videos", params={"part": "snippet,localizations"}, headers=_h(), data=json.dumps(body),
                     timeout=30)
    check(r)
    return {"langs": sorted(localizations)}


def my_playlists():
    out, tok = [], None
    while True:
        p = {"part": "snippet,localizations,status,contentDetails", "mine": "true", "maxResults": 50}
        if tok:
            p["pageToken"] = tok
        r = requests.get(f"{API}/playlists", params=p, headers=_h(), timeout=30)
        check(r)
        j = r.json()
        out += j.get("items", [])
        tok = j.get("nextPageToken")
        if not tok:
            return out


def playlist_items(playlist_id):
    """[{id, videoId, position}] in playlist order (1 unit per 50)."""
    out, tok = [], None
    while True:
        p = {"part": "snippet", "playlistId": playlist_id, "maxResults": 50}
        if tok:
            p["pageToken"] = tok
        r = requests.get(f"{API}/playlistItems", params=p, headers=_h(), timeout=30)
        check(r)
        j = r.json()
        out += [{"id": i["id"], "videoId": i["snippet"]["resourceId"]["videoId"], "position": i["snippet"]["position"]}
                for i in j.get("items", [])]
        tok = j.get("nextPageToken")
        if not tok:
            return out


def create_playlist(title, description, localizations=None):
    body = {"snippet": {"title": title, "description": description, "defaultLanguage": "en"},
            "status": {"privacyStatus": "public"}}
    part = "snippet,status"
    if localizations:
        body["localizations"] = localizations
        part += ",localizations"
    r = requests.post(f"{API}/playlists", params={"part": part}, headers=_h(), data=json.dumps(body), timeout=30)
    check(r)
    return r.json()["id"]


def update_playlist(playlist_id, title, description, localizations=None):
    body = {"id": playlist_id, "snippet": {"title": title, "description": description, "defaultLanguage": "en"}}
    part = "snippet"
    if localizations:
        body["localizations"] = localizations
        part += ",localizations"
    r = requests.put(f"{API}/playlists", params={"part": part}, headers=_h(), data=json.dumps(body), timeout=30)
    check(r)
    return {"updated": True}


def _playlist_item_write(method, body):
    import time
    for i in range(4):   # playlistItems writes often answer 409 Conflict right after another write; retry
        r = requests.request(method, f"{API}/playlistItems", params={"part": "snippet"}, headers=_h(),
                             data=json.dumps(body), timeout=30)
        if r.status_code not in (409, 500, 503) or i == 3:
            break
        time.sleep(5 * (i + 1))
    check(r)
    return r.json()["id"]


def insert_playlist_item(playlist_id, video_id, position=None):
    sn = {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}
    if position is not None:
        sn["position"] = position
    return _playlist_item_write("POST", {"snippet": sn})


def move_playlist_item(item_id, playlist_id, video_id, position):
    return _playlist_item_write("PUT", {"id": item_id, "snippet": {
        "playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}, "position": position}})


def channel():
    tok = access_token()
    r = requests.get(f"{API}/channels", params={"part": "snippet,statistics", "mine": "true"},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    r.raise_for_status()
    items = r.json().get("items", [])
    return [{"id": c["id"], "title": c["snippet"]["title"], "stats": c.get("statistics", {})} for c in items]


def stats(ids):
    tok = access_token()
    r = requests.get(f"{API}/videos", params={"part": "statistics,status,snippet", "id": ",".join(ids)},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    r.raise_for_status()
    return [{"id": v["id"], "title": v["snippet"]["title"], "privacy": v["status"]["privacyStatus"],
             "stats": v.get("statistics", {})} for v in r.json().get("items", [])]


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "upload":
        out = upload(sys.argv[2], json.load(open(sys.argv[3])))
    elif cmd == "channel":
        out = channel()
    elif cmd == "delete-private":
        out = [delete_if_private(v) for v in sys.argv[2:]]
    elif cmd == "stats":
        out = stats(sys.argv[2:])
    else:
        raise SystemExit(f"unknown command {cmd}")
    print(json.dumps(out, ensure_ascii=False, indent=1))
