"""Withdraw a scheduled (not yet public) upload and put its item back in the queue for a fresh render.

Used when an uploaded-ahead video turns out wrong before it goes public (2026-12-09: 2026-12-09r was rendered as
league "Matchday 1" a second time because the standings file was never committed). The old upload stays PRIVATE
on the channel (publishAt cleared; never deleted: deleting needs the owner's OK) and is removed from its playlist.
Its record moves to withdrawn/<id>/ so league.replay() and the slot logic no longer count it; the item goes back
to queue/<id>/ with its league spec reset ({md} title, countries picked again at post time).

    python pipeline/withdraw.py 2026-12-09r
Refuses if the video is already public or its publish time is less than 20 minutes away.
"""
import datetime as dt
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def withdraw(item_id, drop=False):
    """drop=True (python pipeline/withdraw.py --drop <id>): the item is not re-queued but moved to queue_rejected/
    (e.g. a near-duplicate of the video before it, pipeline/distinct.py); the next queued item fills the slot."""
    vdir = os.path.join(ROOT, "videos", item_id)
    r = json.load(open(os.path.join(vdir, "result.json")))
    item = json.load(open(os.path.join(vdir, "item.json")))
    vid = r["youtube"]["video_id"]
    if dt.datetime.fromisoformat(r["posted_at"]) < dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=20):
        raise SystemExit(f"{item_id}: publish time {r['posted_at']} is too close or past; not withdrawing")
    import youtube
    now = youtube.stats([vid])
    if not now or now[0].get("privacy") != "private":
        raise SystemExit(f"{item_id}: video {vid} is not private ({now}); not touching it")
    status = youtube.unschedule(vid)
    print("status after unschedule:", status)
    if status.get("privacyStatus") != "private" or status.get("publishAt"):
        raise SystemExit(f"{item_id}: unschedule did not stick: {status}")
    r["withdrawn"] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": status}
    if r.get("playlist"):
        try:   # one playlist item id (before 2026-12-10) or {playlist name: item id} (pipeline/playlists.py)
            pl = r["playlist"]
            for iid in (pl.values() if isinstance(pl, dict) else [pl]):
                if iid:
                    youtube.remove_playlist_item(iid)
            r["withdrawn"]["playlist_removed"] = True
        except Exception as e:  # noqa: BLE001
            r["withdrawn"]["playlist_error"] = str(e)[:300]
    # back to the queue, as it was before the post (league items re-pick matchday and countries)
    spec = dict(item["spec"])
    if spec.get("league"):
        md = (r.get("render") or {}).get("league", {}).get("matchday")
        if md:
            item["meta"]["title"] = item["meta"]["title"].replace(f"Matchday {md}", "Matchday {md}")
        for k in ("matchday", "countries", "hook_text", "cta_text"):
            spec.pop(k, None)
    item["spec"] = spec
    item.setdefault("labels", {})["redo_of"] = vid
    qdir = os.path.join(ROOT, "queue_rejected" if drop else "queue", item_id)
    os.makedirs(qdir, exist_ok=True)
    if drop:
        json.dump({"problems": ["withdrawn before publishing: not clearly different (pipeline/distinct.py)"]},
                  open(os.path.join(qdir, "rejected.json"), "w"), indent=1)
    json.dump(item, open(os.path.join(qdir, "item.json"), "w"), indent=1, ensure_ascii=False)
    wdir = os.path.join(ROOT, "withdrawn", item_id)
    k = 2
    while os.path.exists(wdir):   # withdrawn twice (2026-12-15: 16p) -> withdrawn/<id>-2, -3 ...
        wdir = os.path.join(ROOT, "withdrawn", f"{item_id}-{k}")
        k += 1
    os.makedirs(os.path.dirname(wdir), exist_ok=True)
    shutil.move(vdir, wdir)
    json.dump(r, open(os.path.join(wdir, "result.json"), "w"), indent=1, ensure_ascii=False)
    print(f"{item_id}: {vid} kept private, item {'dropped' if drop else 're-queued'} as {item['meta']['title']!r}")


if __name__ == "__main__":
    drop = "--drop" in sys.argv
    for i in sys.argv[1:]:
        if not i.startswith("--"):
            withdraw(i, drop=drop)
