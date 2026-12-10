"""Render a queued long-form item ahead of its slot on GitHub Actions, without uploading (ops-prerender.yml).

Why: a long render takes ~1.5 h on Actions. Doing it days ahead (1) shows early whether it fits the produce job's
time limit and passes the gates, instead of failing on the day, and (2) the finished render is saved in
actions/cache under "render-..." which produce.yml restores, so produce.py only has to upload it.
Usage: python pipeline/prerender.py <item_id>   (writes out/<id>.mp4 + out/<id>.mp4.info.json, prints timing)."""
import importlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sims"))
import produce  # noqa: E402


def main(item_id):
    src = os.path.join(produce.ROOT, "queue", item_id)
    item = json.load(open(os.path.join(src, "item.json")))
    mod = importlib.import_module(item["sim"])
    spec = item["spec"]
    if spec.get("league"):
        sys.exit("league items depend on the standings at upload time; not pre-rendered")
    os.makedirs(os.path.join(produce.ROOT, "out"), exist_ok=True)
    mp4 = os.path.join(produce.ROOT, "out", f"{item_id}.mp4")
    t0 = time.time()
    if hasattr(mod, "prepare"):
        spec = mod.prepare(spec)
    info = mod.render(spec, mp4)
    info["spec"] = spec
    took = (time.time() - t0) / 60
    problems = produce.gate(mod, spec, info, item.get("format", "short"))
    report = {"item": item_id, "render_minutes": round(took, 1), "duration_s": info.get("duration"),
              "problems": problems}
    print(json.dumps(report, ensure_ascii=False))
    os.makedirs(os.path.join(produce.ROOT, "results", "prerender"), exist_ok=True)
    json.dump(report, open(os.path.join(produce.ROOT, "results", "prerender", f"{item_id}.json"), "w"), indent=1)
    if problems:
        sys.exit("gates failed: " + "; ".join(problems))
    from produce import RENDER_RULES
    info["render_rules"] = RENDER_RULES
    json.dump(info, open(mp4 + ".info.json", "w"), ensure_ascii=False)   # produce.py reuses it ("cached render")


if __name__ == "__main__":
    main(sys.argv[1])
