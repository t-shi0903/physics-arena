"""3D lab Shorts (sims/lab3d.py) are rendered ahead by render3d.yml, not inside produce.yml.

Why: Blender (Cycles on CPU) needs ~4-5 s a frame, ~45 min a video on one runner. render3d.yml renders the 5
segments in parallel jobs (~10 min), composes the Short, runs the gates, and keeps the mp4 as an asset of the
GitHub release RELEASE_TAG. It writes queue/<id>/render3d.json (the marker). produce.py posts a lab3d item only
when its marker exists (sims/lab3d.render downloads the asset); an item whose render is not ready waits while
its slot is more than WAIT_HOURS away, after that the slot goes to the next (2D) item so posting never stops.

Usage:
  python pipeline/render3d.py next          -> prints the id of the next lab3d item that needs a render (or nothing)
  python pipeline/render3d.py mark <id> <info.json>   -> writes the marker after a successful upload
"""
import datetime as dt
import json
import os
import sys

# 3D Shorts belong to the second channel (owner 2026-12-14): render3d.yml sets PA_DATA=channels/lab, so the queue
# read and marked here is that channel's. produce.py (run from the channels/lab copy) passes its own ROOT.
ROOT = os.path.abspath(os.environ.get("PA_DATA") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RELEASE_TAG = "lab3d-renders"
REPO = os.environ.get("GITHUB_REPOSITORY", "t-shi0903/physics-arena")
WAIT_HOURS = 10
SIM = "lab3d"


def asset_url(item_id):
    return f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/{item_id}.mp4"


def marker(item_id, root=ROOT):
    return os.path.join(root, "queue", item_id, "render3d.json")


SIMS = (SIM, "lab3d_long")   # lab3d_long = the 16:9 compilation long-form (one parallel job per experiment)


def is_lab3d(item):
    return item.get("sim") in SIMS


def jobs(item):
    """Parallel render jobs: 5 segments for a Short, one per experiment for the long-form."""
    if item.get("sim") == "lab3d_long":
        return list(range(len(item["spec"]["experiments"]) * 3))   # = sims/lab3d_long.PARTS jobs per experiment
    return list(range(len(item.get("spec", {}).get("values") or [0] * 5)))


def ready(item_id, root=ROOT):
    return os.path.exists(marker(item_id, root))


def pending(root=ROOT):
    qd = os.path.join(root, "queue")
    out = []
    for d in sorted(os.listdir(qd)) if os.path.isdir(qd) else []:
        f = os.path.join(qd, d, "item.json")
        if not os.path.isfile(f):
            continue
        it = json.load(open(f))
        ff = os.path.join(qd, d, "render3d_failed.json")
        if is_lab3d(it) and not ready(d, root) and (not os.path.exists(ff) or len(json.load(open(ff))) < 2):
            out.append(d)
    return out


def mark(item_id, info_path, asset=None):
    info = json.load(open(info_path))
    m = {"asset": asset_url(asset or item_id), "rendered_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "duration": info.get("duration"), "sanity": info.get("sanity"), "render_rules": info.get("render_rules")}
    json.dump(m, open(marker(item_id), "w"), indent=1)


def fail(item_id, why):
    f = os.path.join(ROOT, "queue", item_id, "render3d_failed.json")
    tries = json.load(open(f)) if os.path.exists(f) else []
    tries.append({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "why": why[-800:]})
    json.dump(tries, open(f, "w"), indent=1)


if __name__ == "__main__":
    if sys.argv[1] == "next":
        p = pending()
        print(p[0] if p else "")
    elif sys.argv[1] == "plan":   # render3d.yml: id, sim and job matrix of an item -> GITHUB_OUTPUT lines
        it = json.load(open(os.path.join(ROOT, "queue", sys.argv[2], "item.json")))
        print(f"sim={it['sim']}")
        print(f"jobs={json.dumps(jobs(it))}")
    elif sys.argv[1] == "mark":
        mark(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
    elif sys.argv[1] == "fail":
        fail(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
