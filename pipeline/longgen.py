"""Long-form supply: two long videos a week, each one different (owner OK 2026-12-10, repo public = no Actions cap).

Long-form is the revenue route (watch hours toward YPP, ~10x Shorts RPM), so the queue must never run dry of long
items. Schedule: Tuesday + Saturday (LONG_DAYS) in produce.py's long slot (12:47 UTC = US morning / EU afternoon).
produce.py calls top_up() every run: if fewer than COVER_DAYS of long items are queued, it writes new
grand prix items (sims/grand_prix_long.py) — each with its own event list (stages/twists drawn from the pool below,
never the same sequence as an earlier long video), its own 16-country roster (mostly target-market countries)
and its own title/first comment. The planner may replace these with better/new long formats at any time
(keep the Tue/Sat ids); an auto item is marked labels.auto_long = true.

Usage: python pipeline/longgen.py [plan]   (prints what top_up would write, writes nothing)
       python pipeline/longgen.py write     (writes the items into queue/)
"""
import datetime as dt
import glob
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sims"))

LONG_DAYS = (1, 5)        # Tuesday, Saturday (Python weekday)
COVER_DAYS = 14           # keep long items queued this far ahead

RING = [   # shrinking_arena opts already used in grand prix renders (no untested combinations)
    ("TWIN EXITS", {"exits": 2, "target_seconds": 30}),
    ("LOW GRAVITY", {"exits": 2, "gravity": 300.0, "target_seconds": 30}),
    ("TRIPLE EXIT SPIN", {"exits": 3, "spin_deg_per_s": 90.0, "target_seconds": 28}),
    ("SPEED RING", {"exits": 1, "speed_start": 1100.0, "speed_end": 1350.0, "target_seconds": 28}),
    ("HEAVY RING", {"exits": 1, "gravity": 1000.0, "target_seconds": 26}),
    ("SPINNING EXITS", {"exits": 2, "spin_deg_per_s": 90.0, "target_seconds": 28}),
    ("FLOATY TRIPLE", {"exits": 3, "gravity": 300.0, "target_seconds": 28}),
]
BOMB = [   # owner 2026-12-16: only effects that read on one watch (see sims/grand_prix_long.SAFE_STAGES)
    ("BUMPER ARENA", ["bumpers"]), ("GIANT MODE", ["giant"]), ("CLASSIC BOMB", [], {}),
    ("FAST BOMB", [], {"speed": 720.0}), ("GIANT BUMPERS", ["giant", "bumpers"]),   # two static, visible conditions
    ("SPINNER ARENA", ["spinner"]), ("ORBIT ARENA", ["orbit"]),   # 2026-12-16: solid obstacles that act to the end
]
TERRITORY = [("PAINT RUSH", {}), ("FAST CUTS", {"cut_every": 3.0})]   # no war/conquest wording (flag respect rule)
SWORD = [("GIANT SWORDS", ["giant"]), ("BUMPER SWORDS", ["bumpers"]), ("CLASSIC SWORDS", []),
         ("SPINNER SWORDS", ["spinner"])]

BREAKOUT = [("BREAKOUT", {}), ("FAST BREAKOUT", {"speed": 760.0}), ("HARD BRICKS", {"hp": [4, 5, 5]})]
# ring_escape (2026-12-15) handles 4-6 balls: grand final only. Owner 12-15: long videos felt like the same match
# repeated -> the grand final now always has a game the main phases never show.

TARGET = ["US", "GB", "CA", "AU", "DE", "FR", "NL", "SE", "NO", "DK", "FI", "IE", "BE", "AT", "CH", "IS", "IT",
          "ES", "PL"]
CORE = ["US", "GB", "CA", "AU"]   # highest-RPM English markets: in every long roster
VARIETY = ["JP", "BR", "IN", "PH", "ID", "VN", "AR", "TR", "GR", "CZ", "EE", "LT", "HU", "RO"]

TITLES = [
    "Every Country Plays Every Event. Who Survives All 15?",
    "16 Flags, 15 Chaotic Arenas, 1 Champion",
    "16 Countries Battle Through 15 Physics Events",
    "Can Your Country Survive 15 Physics Events?",
    "The Physics Grand Prix: 16 Countries, 15 Events, 1 Winner",
    "15 Events, 3 Cuts, 1 Champion: Country Physics Grand Prix",
    "16 Countries Enter the Physics Gauntlet. One Leaves Champion.",
    "Physics Grand Prix: Bombs, Rings, Swords and 16 Countries",
]
COMMENTS = [
    "15 events and zero excuses. Who's your pick to make the final four? 🏁",
    "Bottom four get cut three times. Brave of your country to show up 😅",
    "Points double, then triple. Leaders, start sweating 💦",
    "Final four reset to zero. Every lead before that is a rumor 👀",
    "Bombs, rings, swords. Somebody's lead is getting hurt today 🔥",
    "Pick your country now. No transfers after event 1 🚫",
    "The table lies until the grand final. Trust nobody 😤",
    "16 countries in, 1 crown out. Call your champion below 👑",
]


def _items():
    out = []
    for f in glob.glob(os.path.join(ROOT, "queue", "*", "item.json")) + \
            glob.glob(os.path.join(ROOT, "videos", "*", "item.json")) + \
            glob.glob(os.path.join(ROOT, "queue_rejected", "*", "item.json")):
        try:
            it = json.load(open(f))
        except ValueError:
            continue
        if it.get("format") == "long":
            out.append(it)
    return out


def signature(item):
    ev = item.get("spec", {}).get("events")
    if not ev:
        import grand_prix_long
        ev = grand_prix_long.DEFAULT_EVENTS if item.get("sim") == "grand_prix_long" else []
    return tuple(e.get("stage", "") for e in ev)


def events(rng):
    """15 events: 16 play 4 (cut to 12), x2 for 4 (cut to 8), x3 for 4 (cut to 4), grand final 3 (reset).
    Consecutive events never use the same game; no stage twice."""
    used = set()

    def pick(pool):
        free = [p for p in pool if p[0] not in used]
        if not free:   # pool used up (territory has 2 stages): same stage again, announced as the rematch
            s = pool[rng.integers(len(pool))]
            return ("FINAL " + s[0] if not s[0].startswith("FINAL") else s[0] + " II"), s[1]
        s = free[rng.integers(len(free))]
        used.add(s[0])
        return s

    def ev(game, mult=None):
        if game == "shrinking_arena":
            st, opts = pick(RING)
            e = {"game": game, "stage": st, "opts": dict(opts)}
        elif game == "bomb_tag":
            st, tw, *op = pick(BOMB)
            e = {"game": game, "stage": st, "twists": list(tw), **({"opts": dict(op[0])} if op and op[0] else {})}
        elif game == "territory_war":
            st, opts = pick(TERRITORY)
            e = {"game": game, "stage": st, **({"opts": dict(opts)} if opts else {})}
        elif game == "ring_escape":
            st, opts = pick(BREAKOUT)
            e = {"game": game, "stage": st, **({"opts": dict(opts)} if opts else {})}
        else:
            st, tw, *_ = pick(SWORD)
            e = {"game": game, "stage": st, "twists": list(tw)}
        if mult:
            e["mult"] = mult
        return e

    out = []
    first = ["shrinking_arena", "bomb_tag"][rng.integers(2)]
    games12 = [first, "bomb_tag" if first == "shrinking_arena" else "shrinking_arena"] * 2   # 16 and 12 players
    for g in games12:
        out.append(ev(g))
    out[-1]["cut_to"] = 12
    for g in games12:
        out.append(ev(g, 2))
    out[-1]["cut_to"] = 8
    # 8 players: territory works up to 8; alternate it with the others
    mid = [["territory_war", "shrinking_arena", "territory_war", "bomb_tag"],
           ["bomb_tag", "territory_war", "shrinking_arena", "territory_war"]][rng.integers(2)]
    if mid[0] == out[-1]["game"]:
        mid = mid[::-1]
    for g in mid:
        out.append(ev(g, 3))
    out[-1]["cut_to"] = 4
    # grand final (4 countries): sword + BREAKOUT + one more, in a random order; the last one is worth double
    third = [g for g in ["territory_war", "bomb_tag", "shrinking_arena"] if g != mid[-1]]
    final = ["sword_battle", "ring_escape", third[rng.integers(len(third))]]
    final = [final[i] for i in rng.permutation(3)]
    for _ in range(6):
        if final[0] != mid[-1]:
            break
        final = final[1:] + final[:1]
    for g in final:
        out.append(dict(ev(g), final=True))
    out[len(out) - 3]["reset"] = True
    for a, b in zip(out, out[1:]):
        assert a["game"] != b["game"], (a, b)
    return out


def roster(rng, prev):
    """16 countries: 13-14 target market + 2-3 variety; no look-alike pair; not the same set as a recent long."""
    from flags import FLAGS, conflicts
    for _ in range(200):
        nv = int(rng.integers(2, 4))
        t = [TARGET[i] for i in rng.permutation(len(TARGET))]
        v = [VARIETY[i] for i in rng.permutation(len(VARIETY))]
        keys = list(CORE)   # the biggest English-speaking markets are in every long video (2026-12-10)
        for k in [x for x in t if x not in CORE][:16 - nv - len(CORE)] + v + t:
            if k in FLAGS and k not in keys and len(keys) < 16 and not conflicts(keys + [k]):
                keys.append(k)
        if len(keys) == 16 and all(len(set(keys) & set(p)) <= 13 for p in prev):
            return [keys[i] for i in rng.permutation(16)]
    raise RuntimeError("no roster found")


def make(item_id, rng, existing):
    sigs = {signature(i) for i in existing}
    for _ in range(50):
        evs = events(rng)
        sig = tuple(e["stage"] for e in evs)
        if sig not in sigs and all(sum(a == b for a, b in zip(sig, s)) <= 5 for s in sigs):
            break
    prev = [i.get("spec", {}).get("countries") or [] for i in existing[-4:]]
    countries = roster(rng, prev)
    titles = {i.get("meta", {}).get("title") for i in existing}
    comments = {i.get("meta", {}).get("first_comment") for i in existing}
    title = next((t for t in TITLES[int(rng.integers(len(TITLES))):] + TITLES if t not in titles),
                 f"Physics Grand Prix #{len(existing) + 1}: 16 Countries, 15 Events")
    comment = next((c for c in COMMENTS[int(rng.integers(len(COMMENTS))):] + COMMENTS if c not in comments),
                   COMMENTS[0])
    stages = [e["stage"] for e in evs]
    return {
        "id": item_id, "format": "long", "sim": "grand_prix_long",
        "spec": {"seed": int(rng.integers(1000, 99999)), "countries": countries, "events": evs},
        "meta": {
            "title": title,
            "tags": ["physics", "simulation", "grand prix", "countries", "bomb tag", "escape ring",
                     "paint the map", "sword battle", "satisfying"],
            "hook_line": "Every country plays every event. Bottom 4 get cut after each phase. Pick yours and "
                         "watch it fight to the end!",
            "first_comment": comment,
        },
        "labels": {
            "format": "long", "role": "long", "participants": "countries", "n": 16, "auto_long": True,
            "rule": "grand prix v2 (big arena layout, bottom-3 x2 underdog boost, NEW LEADER banner, final four reset, "
                    "last final event x2, BREAKOUT in the final); stages: "
                    + ", ".join(stages),
            "hook": "16 flags pop in + COUNTRIES. EVENTS. 1 CHAMPION", "ending": "grand final + champion card",
            "length_target_s": 480, "chapters": True, "vs_previous": "new event mix + roster (pipeline/longgen.py)",
        },
        "hypothesis": "長尺を週2本（火・土）に増やす（2026-12-10、リポジトリ公開で無料枠の制限なし）。同じグランプリ形式でも種目・"
                      "ステージ・出場国を毎回変える。本数を増やして総再生時間（YPP 4,000時間）が本数に比例して伸びるか、"
                      "1本あたりの再生が落ちないかを見る。",
    }


def due_dates(today, last):
    d, out = max(today, last + dt.timedelta(days=1)), []
    while d <= today + dt.timedelta(days=COVER_DAYS):
        if d.weekday() in LONG_DAYS and d > last:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def top_up(today=None, write=True):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    existing = sorted(_items(), key=lambda i: i["id"])
    dates = [dt.date.fromisoformat(i["id"][:10]) for i in existing]
    last = max(dates) if dates else today - dt.timedelta(days=1)
    new = []
    rng = np.random.default_rng(int(today.strftime("%Y%m%d")))
    for d in due_dates(today, last):
        iid = f"{d.isoformat()}l"
        if os.path.exists(os.path.join(ROOT, "queue", iid)):
            continue
        it = make(iid, rng, existing)
        existing.append(it)
        new.append(it)
        if write:
            os.makedirs(os.path.join(ROOT, "queue", iid), exist_ok=True)
            json.dump(it, open(os.path.join(ROOT, "queue", iid, "item.json"), "w"), indent=1, ensure_ascii=False)
    return new


if __name__ == "__main__":
    out = top_up(write=len(sys.argv) > 1 and sys.argv[1] == "write")
    for it in out:
        print(it["id"], "|", it["meta"]["title"], "|", " ".join(it["spec"]["countries"]))
        print("   ", " > ".join(f'{e["game"][:5]}:{e["stage"]}' + (f'x{e["mult"]}' if e.get("mult") else "")
                                + ("|CUT" + str(e["cut_to"]) if e.get("cut_to") else "") for e in it["spec"]["events"]))
