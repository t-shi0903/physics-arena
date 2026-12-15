"""Cheap "is there anything new to answer?" check (owner 2026-12-11: "なんか来たらすぐ返してあげる").

One commentThreads.list call over the whole channel (allThreadsRelatedToChannelId, newest first, 1 quota unit)
gives a signature {thread id: reply count}. engage.py saves the signature after each full run
(engage/state.json "watch_sig"); comment-watch.yml calls `python pipeline/comment_watch.py` every few minutes and
dispatches engage.yml only when a thread is new or has a new reply (= a viewer is waiting). The hourly full engage
run (produce kicks it at 55+ min) still catches anything older than this window.

Exit code 0 = something new (run engage), 1 = nothing new, 2 = error (watcher just tries again later).
Prints "hot" when the newest viewer comment is < HOT_H hours old, so the watcher polls faster while a video is
getting comments.
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
HOT_H = 3
# comment-watch.yml also checks the second channel without copying the code: PA_DATA=channels/lab (its engage state)
DATA = os.path.abspath(os.environ.get("PA_DATA") or ROOT)


def snapshot():
    """(signature, newest viewer comment time) for the channel's 50 newest comment threads."""
    import requests
    import youtube
    me = os.environ.get("YT_CHANNEL_ID") or youtube.my_channel_id()
    r = requests.get(f"{youtube.API}/commentThreads", params={
        "part": "snippet", "allThreadsRelatedToChannelId": me, "maxResults": 50, "order": "time",
        "textFormat": "plainText"}, headers=youtube._h(), timeout=30)
    youtube.check(r)
    sig, newest = {}, ""
    for th in r.json().get("items", []):
        top = th["snippet"]["topLevelComment"]["snippet"]
        sig[th["id"]] = th["snippet"].get("totalReplyCount", 0)
        if top.get("authorChannelId", {}).get("value") != me:
            newest = max(newest, top.get("publishedAt", ""))
    return dict(sorted(sig.items())), newest


def changed(old, new):
    """Threads that are new or got a reply since `old` (a thread dropping out of the 50 newest is not news)."""
    return [t for t, n in new.items() if old.get(t) is None or n > old[t]]


def main():
    try:
        sig, newest = snapshot()
    except Exception as e:  # noqa: BLE001
        print("watch error:", str(e)[:200])
        return 2
    try:
        st = json.load(open(os.path.join(DATA, "engage", "state.json")))
    except OSError:
        st = {}
    old = st.get("watch_sig")
    hot = bool(newest) and (dt.datetime.now(dt.timezone.utc)
                            - dt.datetime.fromisoformat(newest.replace("Z", "+00:00"))).total_seconds() < HOT_H * 3600
    print("hot" if hot else "calm")
    if old is None:
        print("no baseline yet -> run engage")
        return 0
    new = changed(old, sig)
    print(f"{len(new)} new/updated thread(s)")
    return 0 if new else 1


if __name__ == "__main__":
    sys.exit(main())
