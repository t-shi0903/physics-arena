"""Remove the channel's surplus comments (owner 2026-12-10: "上がってるやつ自分のコメントつきすぎ。直して").

Per public video: keep ONE top-level comment by the channel (the one with the most viewer replies, then the one
result.json records, then the oldest); delete the other top-level copies that no viewer replied to (a copy with
viewer replies is kept and reported, so no viewer's words are deleted). Inside every thread, delete our replies whose
text repeats an earlier reply of ours in that thread. Writes results/comment_cleanup/<date>.json.

  python scripts/comment_cleanup.py dry      -> report only
  python scripts/comment_cleanup.py delete   -> delete and report
"""
import datetime as dt
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import youtube  # noqa: E402


def plan_video(threads, recorded):
    mine = [t for t in threads if youtube.is_mine(t["snippet"]["topLevelComment"])]

    def viewer_replies(t):
        return sum(not youtube.is_mine(c) for c in t.get("replies", {}).get("comments", []))

    mine.sort(key=lambda t: (-viewer_replies(t), t["id"] != recorded,
                             t["snippet"]["topLevelComment"]["snippet"].get("publishedAt", "")))
    keep, delete, kept_extra = (mine[0]["id"] if mine else None), [], []
    for t in mine[1:]:
        (kept_extra if viewer_replies(t) else delete).append(t["id"])
    dup_replies = []
    for t in threads:
        if t["id"] in delete:
            continue
        seen = set()
        for c in sorted(t.get("replies", {}).get("comments", []), key=lambda c: c["snippet"].get("publishedAt", "")):
            if youtube.is_mine(c):
                txt = c["snippet"].get("textOriginal", c["snippet"].get("textDisplay", "")).strip()
                if txt in seen:
                    dup_replies.append(c["id"])
                seen.add(txt)
    return {"top_level_mine": len(mine), "keep": keep, "delete_top": delete, "kept_with_viewer_replies": kept_extra,
            "delete_dup_replies": dup_replies,
            "texts": {t["id"]: t["snippet"]["topLevelComment"]["snippet"].get("textDisplay", "")[:80] for t in mine}}


def main(mode):
    now = dt.datetime.now(dt.timezone.utc)
    report = {"at": now.isoformat(), "mode": mode, "videos": {}, "deleted": 0, "errors": []}
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = json.load(open(f))
        vid = r.get("youtube", {}).get("video_id")
        if not vid or dt.datetime.fromisoformat(r["posted_at"]) > now:
            continue
        try:
            p = plan_video(youtube.all_threads(vid), r.get("first_comment"))
        except Exception as e:  # noqa: BLE001
            report["errors"].append(f"{r['id']}: {str(e)[:200]}")
            continue
        report["videos"][r["id"]] = p
        if mode != "delete":
            continue
        for cid in p["delete_top"] + p["delete_dup_replies"]:
            try:
                youtube.delete_comment(cid)
                report["deleted"] += 1
            except Exception as e:  # noqa: BLE001
                report["errors"].append(f"delete {cid}: {str(e)[:200]}")
        if p["keep"] and r.get("first_comment") != p["keep"]:
            r["first_comment"] = p["keep"]
            json.dump(r, open(f, "w"), indent=1, ensure_ascii=False)
    report["summary"] = {k: sum(len(v[k]) if isinstance(v[k], list) else v[k] for v in report["videos"].values())
                         for k in ("top_level_mine", "delete_top", "kept_with_viewer_replies", "delete_dup_replies")}
    out = os.path.join(ROOT, "results", "comment_cleanup", now.strftime("%Y-%m-%d-%H%M") + f"-{mode}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(report, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(report["summary"]), report["deleted"], report["errors"][:5])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dry")
