"""Claude-free variety generator: builds unique queue items for the survival-ring format from
combinations of participants, rules and physics. Used to pre-fill the queue and as a fallback
when the queue runs empty (so posting never stops even if the planner can't run)."""
import itertools
import json
import os
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GROUPS = {
    "western_europe": (["FR", "DE", "IT", "BE", "CH", "AT", "GB", "SE"], "Western Europe"),
    "nordic_plus": (["SE", "FI", "DK", "NO", "IS", "EE", "LT", "DE"], "Northern Europe"),
    "world_mix_a": (["JP", "BD", "NG", "CO", "TH", "FR", "SE", "CH"], "Around the world"),
    "world_mix_b": (["ID", "PE", "IE", "HU", "EE", "JP", "DE", "DK"], "Around the world"),
    "asia_africa_americas": (["JP", "BD", "ID", "TH", "NG", "CO", "PE", "CH"], "Three continents"),
}
RULES = [
    {"key": "classic", "exits": 1, "gravity": 650, "spin_deg_per_s": 55, "label": "1 exit"},
    {"key": "two_exits", "exits": 2, "gravity": 650, "spin_deg_per_s": 55, "label": "2 exits"},
    {"key": "three_low_g", "exits": 3, "gravity": 300, "spin_deg_per_s": 55, "label": "3 exits, low gravity"},
    {"key": "heavy", "exits": 1, "gravity": 1100, "spin_deg_per_s": 70, "label": "heavy gravity"},
    {"key": "fast_spin", "exits": 1, "gravity": 650, "spin_deg_per_s": 110, "label": "fast spinning exit"},
    {"key": "zero_g", "exits": 2, "gravity": 0, "spin_deg_per_s": 60, "label": "zero gravity, 2 exits"},
]
TITLES = {
    "classic": "{who}: only one survives the shrinking ring",
    "two_exits": "{who}, two exits. Who stays inside the longest?",
    "three_low_g": "Low gravity, three exits. {who} fight to stay in",
    "heavy": "Heavy gravity battle: {who}",
    "fast_spin": "The exit spins fast. Can your pick survive? ({who})",
    "zero_g": "Zero gravity survival: {who}",
}


def used_keys():
    keys = set()
    for base in ("queue", "videos", "queue_rejected"):
        d = os.path.join(ROOT, base)
        if not os.path.isdir(d):
            continue
        for iid in os.listdir(d):
            f = os.path.join(d, iid, "item.json")
            if os.path.exists(f):
                it = json.load(open(f))
                keys.add(it.get("variant_key", ""))
                keys.add(it["meta"]["title"])
    return keys


def candidates():
    parts = [("colors", None, 8, "8 colors")]
    for g, (keys, label) in GROUPS.items():
        parts.append(("countries", g, 8, label))
    for n in (12, 16, 20):
        parts.append(("countries", f"random{n}", n, f"{n} countries"))
    for (kind, group, n, who), rule in itertools.product(parts, RULES):
        yield kind, group, n, who, rule


def make_item(item_id, kind, group, n, who, rule, seed):
    spec = {"seed": seed, "participants": kind, "exits": rule["exits"], "gravity": rule["gravity"],
            "spin_deg_per_s": rule["spin_deg_per_s"], "target_seconds": 22 if n <= 8 else 26}
    if kind == "countries":
        if group in GROUPS:
            spec["countries"] = GROUPS[group][0]
        else:
            spec["n"] = n
    if rule["gravity"] == 0:
        spec["speed_start"], spec["speed_end"] = 700, 850
    title = TITLES[rule["key"]].format(who=who)
    noun = "country" if kind == "countries" else "color"
    return {
        "id": item_id, "sim": "shrinking_arena", "spec": spec, "variant_key": f"{group or kind}:{rule['key']}",
        "meta": {"title": title,
                 "description": (f"Pick your {noun} before it starts! A real physics simulation: the ring shrinks, "
                                 "the exits spin, the last one inside wins.\nComment your pick and who you want to see next.\n"
                                 "#physics #simulation #satisfying #shorts"),
                 "tags": ["physics", "simulation", "satisfying", "battle royale", "bouncing balls"] +
                         (["countries", "flags", "country battle"] if kind == "countries" else ["colors"])},
        "labels": {"participants": kind, "group": group, "n": n, "rule": "survival_ring", "rule_detail": rule["label"],
                   "hook": "burst_start+pick_text", "ending": "winner+question", "length_target_s": spec["target_seconds"],
                   "source": "variants.py"},
        "hypothesis": f"自動生成のバリエーション（{who}・{rule['label']}）。企画担当が新形式を作ったら入れ替え可",
    }


def fill(start_ids, seed=7):
    rng = random.Random(seed)
    used = used_keys()
    pool = [c for c in candidates() if f"{c[1] or c[0]}:{c[4]['key']}" not in used]
    rng.shuffle(pool)
    # spread rules and participant types: avoid the same rule twice in a row
    out, last_rule = [], None
    while pool and len(out) < len(start_ids):
        pick = next((c for c in pool if c[4]["key"] != last_rule), pool[0])
        pool.remove(pick)
        last_rule = pick[4]["key"]
        out.append(pick)
    items = []
    for iid, (kind, group, n, who, rule) in zip(start_ids, out):
        it = make_item(iid, kind, group, n, who, rule, seed=rng.randint(1, 10_000))
        d = os.path.join(ROOT, "queue", iid)
        os.makedirs(d, exist_ok=True)
        json.dump(it, open(os.path.join(d, "item.json"), "w"), indent=1, ensure_ascii=False)
        items.append(iid)
    return items


if __name__ == "__main__":
    import datetime as dt
    import sys
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    start = dt.date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else dt.date.today()
    ids = [f"{(start + dt.timedelta(days=d)).isoformat()}{s}" for d in range(days) for s in "ab"]
    print(fill(ids))
