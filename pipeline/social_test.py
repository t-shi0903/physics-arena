"""One-off check that Facebook/Instagram cross-posting works, using an already-public Short (ops-social-test.yml).

Re-renders the video from its recorded spec (videos/<id>/result.json render.spec), refuses to post unless the
re-render matches the published one (same duration and winner), then posts it with pipeline/social.py and
records the outcome in result.json "social". Usage: python pipeline/social_test.py <video_id>"""
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sims"))
import produce  # noqa: E402
import social  # noqa: E402


def main(vid):
    d = os.path.join(produce.ROOT, "videos", vid)
    item = json.load(open(os.path.join(d, "item.json")))
    rf = os.path.join(d, "result.json")
    r = json.load(open(rf))
    if not social.enabled():
        sys.exit("META_PAGE_ID / META_PAGE_TOKEN not set")
    if item.get("format") == "long" or item["spec"].get("league"):
        sys.exit("pick a stand-alone Short (league videos depend on standings at upload time)")
    if r.get("social", {}).get("facebook"):
        sys.exit("already cross-posted")
    mod = importlib.import_module(item["sim"])
    os.makedirs(os.path.join(produce.ROOT, "out"), exist_ok=True)
    mp4 = os.path.join(produce.ROOT, "out", f"{vid}.mp4")
    info = mod.render(r["render"]["spec"], mp4)
    same = (abs(info.get("duration", 0) - r["render"].get("duration", -1)) < 0.05 and
            info.get("winner") == r["render"].get("winner"))
    print("re-render", {k: info.get(k) for k in ("duration", "winner")}, "published",
          {k: r["render"].get(k) for k in ("duration", "winner")})
    if not same:
        sys.exit("re-render differs from the published video; not posting")
    try:
        r["social"] = social.publish(mp4, item)
        r.pop("social_error", None)
    except Exception as e:  # noqa: BLE001
        r["social"] = getattr(e, "partial", {})
        r["social_error"] = str(e)[:500]
    json.dump(r, open(rf, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: r.get(k) for k in ("social", "social_error")}, ensure_ascii=False))
    if "social_error" in r:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1])
