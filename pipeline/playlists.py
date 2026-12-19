"""Playlists: created, filled and ordered automatically (owner 2026-12-10: "do everything Claude can do").

Why: a playlist keeps a viewer watching the next video (session time; the long-form hub feeds the revenue route),
playlists show up in search, and the series playlist is how a new viewer catches up on the World League.

Playlists (all public, titles = the series names produce.py has used since 2026-12-07, so nothing is duplicated):
- one per format (metadata.series(item): Ring Survival, Sword Battles, Marble Races, ...): NEWEST FIRST, so the
  freshest video is what the playlist shows and plays first;
- "World League": in MATCHDAY ORDER (1, 2, 3...), so it plays as a season;
- "Full-Length Physics Battles": every long-form video, newest first (the revenue route; linked from Shorts).
A video goes in only once it is public (a scheduled one would sit at the top as "private video"): produce.py does
that as the pending "playlist" chore when the video goes public, and sync() (collect.yml, twice a day) adds anything
missing, fixes the order, and keeps titles/descriptions + translations (localize.py) up to date.
Quota: list = 1 unit per 50, every insert/move/update = 50; sync() stops at its budget and continues next run.

Usage: python pipeline/playlists.py sync [budget_units]   |   python pipeline/playlists.py plan (no API)
"""
import datetime as dt
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LONG_HUB = "Full-Length Physics Battles"
LEAGUE = "World League"
DESCRIPTIONS = {
    LEAGUE: "The Physics Arena World League in order, Matchday 1 first. 12 countries, one table, a new matchday "
            "every day. Every frame is real physics: nothing is scripted. Pick your country and follow it to the top.",
    LONG_HUB: "Full-length Physics Arena videos: whole tournaments and grand prix where every country plays every "
              "event. Freshly simulated, no reruns. Newest first.",
    "Ring Survival": "Balls with country flags and colors fight to stay inside a shrinking, spinning ring. Last one "
                     "inside wins. Newest first.",
    "Sword Battles": "Physics sword battles: every hit grows the sword. Countries and colors fight until one is "
                     "left. Newest first.",
    "Marble Races": "Lava races and marble races: boost pads, gates and a chasing lava flow. Who reaches the finish? "
                    "Newest first.",
    "Paint the Map": "Paint the map: every ball paints the arena in its own colours, the smallest area is out. "
                     "Newest first.",
    "Physics Lab 3D": "3D physics experiments: one setting goes from 0% to 100% (softness, gravity, bounce...) and "
                      "you watch what it does. Real physics, rendered in 3D. Newest first.",
    "Full-Length 3D Experiments": "Long 3D physics experiments: every setting from 0% to 100% in small steps, "
                                  "many objects in one sitting. Real physics, rendered in 3D. Newest first.",
    "Softness Experiments": "0% vs 100% softness: the same object from rock-hard to jelly, dropped on spikes, poles "
                            "and stairs. Real physics, rendered in 3D. Newest first.",
    "Bounciness Experiments": "0% vs 100% bounciness: the same object from dead thud to super ball. Real physics, "
                              "rendered in 3D. Newest first.",
    "Gravity Experiments": "10% vs 1000% gravity: the same drop on the Moon, on Earth and far beyond. Real physics, "
                           "rendered in 3D. Newest first.",
    "Drop Height Experiments": "1 m vs 200 m: the same object dropped from higher and higher. Real physics, "
                               "rendered in 3D. Newest first.",
    "Spin Experiments": "0 vs 5000 RPM: the same jelly spun faster and faster before it lands. Real physics, "
                        "rendered in 3D. Newest first.",
    "Sides Experiments": "3 vs 360 sides: when does a triangle become a wheel? The same hard wheel with more and more "
                         "corners, down the same ramp. Real physics, rendered in 3D. Newest first.",
    "Size Experiments": "4 cm vs 1 m: the same jelly, smaller and bigger, on the same stage. Real physics, "
                        "rendered in 3D. Newest first.",
    "Clone War": "Clone war: two sides, every bounce makes a clone, touching the other side pops both. Who runs "
                 "out first? Newest first.",
    "Ring Escape": "Ring escape races: balls break numbered bricks of three spinning rings. First one out wins. "
                   "Newest first.",
    "Floor Dive": "Floor dives: balls smash down a tower of numbered glass floors; every pane broken doubles the "
                  "breaker's power. First one out of the bottom wins. Newest first.",
    "Block War": "Block wars: four materials mine each other's blocks with pickaxes; last place swings a golden pick. Most blocks at the buzzer wins. Pick a block before it starts!",
    "Law Duel": "Law duels: two sides, two different rules (grow, split or build on every bounce). First to fill "
                "its share of the arena wins. Newest first.",
    "Bomb Tag": "Bomb tag in a physics arena: don't hold the bomb when it explodes. Newest first.",
    "Physics Tournaments": "Knockout tournaments between countries, every match freshly simulated. Newest first.",
    "Physics Grand Prix": "Grand prix: every country plays every event, points decide the champion. Newest first.",
    "Physics Battles": "Physics battles between countries and colors. Newest first.",
}
ORDER = {LEAGUE: "matchday"}          # everything else: newest first


def _load(p, d):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return d


def videos(now=None):
    """[(item, result)] of uploaded, not withdrawn videos that are public by now."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = _load(f, {})
        it = _load(os.path.join(os.path.dirname(f), "item.json"), None)
        if not it or not (r.get("youtube") or {}).get("video_id") or r.get("withdrawn"):
            continue
        try:
            if dt.datetime.fromisoformat(r["posted_at"]) > now:
                continue
        except (KeyError, ValueError):
            continue
        out.append((it, r))
    return out


LAB_LONG_HUB = "Full-Length 3D Experiments"
LAB_EXP = {"softness": "Softness Experiments", "bounce": "Bounciness Experiments", "gravity": "Gravity Experiments",
           "height": "Drop Height Experiments", "spin": "Spin Experiments", "size": "Size Experiments",
           "sides": "Sides Experiments"}


def targets(item):
    import metadata
    if item.get("sim", "").startswith("lab3d"):   # Physics Lab 3D: one playlist per experiment + the channel hub
        exp = (item.get("spec") or {}).get("exp")
        names = ["Physics Lab 3D"] + ([LAB_EXP.get(exp) or f"{str(exp).title()} Experiments"] if exp else [])
        if item.get("format") == "long":
            names.append(LAB_LONG_HUB)
        return names
    names = [metadata.series(item)]
    if item.get("format") == "long":
        names.append(LONG_HUB)
    return names


def sort_key(name, item, result):
    if ORDER.get(name) == "matchday":
        md = ((result.get("render") or {}).get("league") or {}).get("matchday") or 999
        return (md, result.get("posted_at", ""))
    return tuple(-ord(c) for c in result.get("posted_at", ""))   # newest first


def plan(now=None, extra=None):
    """{playlist title: [video ids in the wanted order]}; extra = (item, result) of a video not in videos/ yet."""
    want = {}
    for it, r in videos(now) + ([extra] if extra else []):
        for name in targets(it):
            want.setdefault(name, []).append((sort_key(name, it, r), r["youtube"]["video_id"]))
    return {k: [v for _, v in sorted(x)] for k, x in want.items()}


def _localized(title, desc):
    try:
        import localize
        cache = localize.ensure([title, desc])
        return {c: {"title": cache[title][c][:150], "description": cache[desc][c][:5000]}
                for c in localize.LANGS if c in cache.get(title, {}) and c in cache.get(desc, {})}
    except Exception as e:  # noqa: BLE001
        print("playlist translations skipped:", e)
        return {}


class Budget:
    def __init__(self, units):
        self.left = units

    def take(self, n):
        if self.left < n:
            return False
        self.left -= n
        return True


def _playlist(name, existing, budget):
    """Playlist id for `name` (created if missing); title/description/translations kept current."""
    import youtube
    desc = DESCRIPTIONS.get(name, f"{name} by Physics Arena. Newest first.")
    locs = _localized(name, desc)
    p = existing.get(name)
    if not p:
        if not budget.take(50):
            return None
        return youtube.create_playlist(name, desc, locs or None)
    have = p.get("localizations") or {}
    if (p["snippet"].get("description") != desc or any(have.get(c) != v for c, v in locs.items())) and budget.take(50):
        youtube.update_playlist(p["id"], name, desc, {**have, **locs} or None)
    return p["id"]


def place(name, playlist_id, order, video_id, items, budget):
    """Insert/move video_id to its index in `order` (the wanted full order). items = current playlist items
    (updated in place). Returns the playlist item id or None (no budget)."""
    import youtube
    before = set(order[:order.index(video_id)])
    cur = next((i for i in items if i["videoId"] == video_id), None)
    rest = [i for i in items if i is not cur]
    # right after the last video that comes before it (videos not in `order`, e.g. scheduled ones, stay put)
    pos = max([k + 1 for k, i in enumerate(rest) if i["videoId"] in before] or [0])
    if cur and items.index(cur) == pos:
        return cur["id"]
    if not budget.take(50):
        return None
    if cur:
        youtube.move_playlist_item(cur["id"], playlist_id, video_id, pos)
        items.remove(cur)
        iid = cur["id"]
    else:
        iid = youtube.insert_playlist_item(playlist_id, video_id, pos)
    items.insert(pos, {"id": iid, "videoId": video_id})
    return iid


def _items_of(pid):
    """playlistItems of a playlist; a playlist created a moment ago answers 404 for a while (seen 2026-12-10)."""
    import time
    import youtube
    for i in range(4):
        try:
            return youtube.playlist_items(pid)
        except Exception as e:  # noqa: BLE001
            if "playlistNotFound" not in str(e) or i == 3:
                raise
            time.sleep(10 * (i + 1))


def sync(budget_units=800, now=None):
    import youtube
    budget = Budget(budget_units)
    budget.take(1)
    existing = {p["snippet"]["title"]: p for p in youtube.my_playlists()}
    want = plan(now)
    report = {"playlists": {}, "errors": []}
    for name in sorted(want, key=lambda n: (n != LONG_HUB, n != LEAGUE, n)):   # revenue route + series first
        try:
            pid = _playlist(name, existing, budget)
            if not pid:
                break
            budget.take(1 + len(want[name]) // 50)
            items = _items_of(pid)
            moved = 0
            for vid in want[name]:
                before = [i["videoId"] for i in items]
                if place(name, pid, want[name], vid, items, budget) is None:
                    break
                moved += before != [i["videoId"] for i in items]
            report["playlists"][name] = {"id": pid, "videos": len(want[name]), "changed": moved}
        except Exception as e:  # noqa: BLE001
            report["errors"].append(f"{name}: {str(e)[:200]}")
            if "quotaExceeded" in str(e):
                break
    report["units_left"] = budget.left
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    json.dump({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **report},
              open(os.path.join(ROOT, "results", "playlists.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(report, ensure_ascii=False))
    return report


def add_published(item, result):
    """produce.py chore when a video goes public: put it into its playlists at the right place (~100-150 units)."""
    import youtube
    budget = Budget(400)
    existing = {p["snippet"]["title"]: p for p in youtube.my_playlists()}
    vid = result["youtube"]["video_id"]
    known = {r["youtube"]["video_id"] for _, r in videos()}
    want = plan(extra=None if vid in known else (item, result))
    out = {}
    for name in targets(item):
        order = want.get(name) or [vid]
        pid = _playlist(name, existing, budget)
        out[name] = place(name, pid, order, vid, _items_of(pid), budget)
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    if cmd == "sync":
        sync(int(sys.argv[2]) if len(sys.argv) > 2 else 800)
    else:
        print(json.dumps(plan(), indent=1))
