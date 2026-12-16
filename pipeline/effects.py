"""Special effects (twists) — readability cards, scoreboard and verdicts.

Owner 2026-12-16: the bumper arena (obstacles inside the arena) was liked: you see it at once and it alone makes the
video different. Make every effect like that, keep it active to the END of the video (bumpers no longer vanish when
the ring closes: they merge into one MEGA bumper in the centre), and keep inventing / testing new effects, judged by
analysis. This module is the repeatable loop for that (EFFECTS.md = procedure):

1. CARDS: every live twist in sims/engine.py TWISTS has a card here. A card is the readability test written down:
   what a muted first-time viewer sees ("seen") and says ("says"), and how it acts in the last 30 % ("end").
   tests/effects_check.py fails when a live twist has no card, so nothing unreadable slips in.
2. SCOREBOARD: per twist, Shorts with it vs no-twist Shorts of the SAME format in the same weeks (views at ~24 h,
   stayed %), from results/latest.json + daily snapshots (review.views_at).
3. VERDICT: NEW (< TRIES judged Shorts: variety keeps giving it the explore slot), KEEP (>= 90 % of its format's
   baseline views or stayed % not lower), REWORK (< 70 % views and lower stayed: change ONE thing on the card and
   reset its `since`), RETIRE (early.py avoided it, or REWORK twice -> add to engine.RETIRED_TWISTS). Reworking an effect = change it,
   set its card's `since` to today: early.py then ignores stalls of videos made before that date.

python pipeline/effects.py          # scoreboard + verdicts (also printed by review.py)
python pipeline/effects.py fresh    # twists still owed explore tries (variety reads this)
"""
import datetime as dt
import glob
import json
import os
import re
import statistics as stt
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
TRIES = 3          # judged Shorts before a verdict
JUDGE_AGE_H = 24   # a Short counts once it is this old

# seen = what is on screen; says = what a muted first-time viewer would say; end = what it does in the final stretch
CARDS = {
    # since = 2026-12-16: reworked (bigger, merge to a MEGA bumper, no flash) -> the 12-14r stall no longer counts
    "bumpers": {"since": "2026-12-16", "kinds": "arena",
                "seen": "five big hexagons inside the arena, balls bounce off them",
                "says": "there are obstacles in the arena",
                "end": "when the ring closes the outer four slide into the centre one -> one MEGA bumper to the last ball"},
    "spinner": {"since": "2026-12-16", "kinds": "arena",
                "seen": "a striped orange bar turning round the centre, swatting balls",
                "says": "a spinning bar knocks them around",
                "end": "shortens with the ring and spins up to ~2x as it closes"},
    "orbit": {"since": "2026-12-16", "kinds": "arena",
              "seen": "two hexagon bumpers circling on a faint track",
              "says": "two bumpers go round and round",
              "end": "the track tightens with the ring until they orbit the middle as one double bumper, faster"},
    "giant": {"since": "2026-12-08", "kinds": "arena",
              "seen": "every ball is much bigger than usual",
              "says": "the balls are huge, no room",
              "end": "same size to the end (the closing ring makes it tighter)"},
    "bouncy": {"since": "2026-12-08", "kinds": "course",
               "seen": "marbles fly high off every ramp",
               "says": "super bouncy marbles",
               "end": "all race long"},
    "tiny": {"since": "2026-12-08", "kinds": "course",
             "seen": "small marbles",
             "says": "tiny marbles",
             "end": "all race long"},
    "rocket": {"since": "2026-12-13", "kinds": "course",
               "seen": "the marble nearest the lava glows, then shoots forward with a flame",
               "says": "last place gets a rocket",
               "end": "a 4th FINAL ROCKET at 84 % of the race (2026-12-16) so the comeback device works to the end"},
}

# effect ideas not built yet, scored with the readability test in mind (pick from here when inventing; record
# outside sources in research/EXTERNAL.md). Keep: one physical thing on screen, cause and effect on the same object.
BACKLOG = [
    # first: competitor_watch 2026-12-15 -- breaking things is the top 2D pull ("One Ball, 10 Glass Floors" 264k/day,
    # "This ball snapped a million lines"); the container itself is the hook ("Hexagon String Battle")
    ("breakable_walls", "arena", "an inner ring of glass bricks that crack and shatter as balls hit them"),
    ("boost_pads", "arena", "glowing arrow pads on the floor; a ball crossing one leaves a speed flame"),
    ("pinball_flippers", "arena", "two flippers on the wall that flick whoever touches them"),
    ("moving_wall", "arena", "a straight wall slides across the arena and back, splitting it in two"),
    ("grow_on_hit", "arena", "getting hit makes you bigger (visible size), the comeback is on the token itself"),
    ("trampolines", "course", "pads that launch marbles up with a squash animation"),
]


def live_twists():
    """Twist keys in sims/engine.py TWISTS minus RETIRED_TWISTS (read as text: no cairo needed)."""
    src = open(os.path.join(ROOT, "sims", "engine.py"), encoding="utf-8").read()
    keys = re.findall(r'^\s+"([a-z_]+)":\s*\{"kinds":', src, re.M)
    retired = set(re.findall(r'"([a-z_]+)"', re.search(r"RETIRED_TWISTS = \{([^}]*)\}", src).group(1)))
    return [k for k in keys if k not in retired]


def _rows():
    try:
        L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
    except Exception:  # noqa: BLE001
        return []
    try:
        from review import views_at
    except Exception:  # noqa: BLE001
        views_at = None
    out = []
    for v in L.get("videos", []):
        if v.get("long"):
            continue
        f = os.path.join(ROOT, "videos", v["id"], "item.json")
        if not os.path.exists(f):
            continue
        it = json.load(open(f))
        lab = it.get("labels", {})
        v24 = views_at(v["id"]) if views_at else None
        views = int((v.get("stats") or {}).get("viewCount", 0) or 0)
        out.append({"id": v["id"], "sim": it.get("sim"), "twist": lab.get("twist") or "",
                    "age": v.get("age_hours") or 0, "v": v24 if v24 is not None else views,
                    "stayed": (v.get("rates") or {}).get("stayed_pct"),
                    "posted": (v.get("posted_at") or "")[:10]})
    return out


def _queued_counts():
    cnt = {}
    for base in ("queue", "videos"):
        for f in glob.glob(os.path.join(ROOT, base, "*", "item.json")):
            try:
                it = json.load(open(f))
            except Exception:  # noqa: BLE001
                continue
            for t in (it.get("spec", {}).get("twists") or []):
                cnt[t] = cnt.get(t, 0) + 1
    return cnt


def _med(xs):
    xs = [x for x in xs if x is not None]
    return stt.median(xs) if xs else None


def scoreboard():
    rows = [r for r in _rows() if r["age"] >= JUDGE_AGE_H]
    out = {}
    for tw in live_twists():
        card = CARDS.get(tw, {})
        mine = [r for r in rows if tw in r["twist"].split("+") and r["posted"] >= card.get("since", "")]
        sims = {r["sim"] for r in mine}
        base = [r for r in rows if r["sim"] in sims and not r["twist"]]
        if mine:   # same weeks: no-twist Shorts posted from 3 days before its first try on
            first = min(r["posted"] for r in mine)
            d0 = (dt.date.fromisoformat(first) - dt.timedelta(days=3)).isoformat()
            base = [r for r in base if r["posted"] >= d0] or base
        mv, bv = _med([r["v"] for r in mine]), _med([r["v"] for r in base])
        ms, bs = _med([r["stayed"] for r in mine]), _med([r["stayed"] for r in base])
        out[tw] = {"n": len(mine), "views": mv, "base_views": bv, "stayed": ms, "base_stayed": bs,
                   "n_base": len(base), "ids": [r["id"] for r in mine]}
    return out


def verdict(tw, s):
    try:
        import early
        if any(early.blocked(sim, (tw,)) for sim in ("bomb_tag", "sword_battle", "marble_race")):
            return "RETIRE?"   # early.py: stalled twice / stall + weak -> avoid
    except Exception:  # noqa: BLE001
        pass
    if s["n"] < TRIES or not s["base_views"]:
        return "NEW"
    ratio = s["views"] / s["base_views"] if s["base_views"] else 1.0
    stayed_ok = s["stayed"] is None or s["base_stayed"] is None or s["stayed"] >= s["base_stayed"] - 2
    if ratio >= 0.9 or (stayed_ok and ratio >= 0.7):
        return "KEEP"
    return "REWORK"


def fresh():
    """Live twists that still owe explore tries (posted + queued < TRIES), fewest first."""
    cnt = _queued_counts()
    return sorted((t for t in live_twists() if cnt.get(t, 0) < TRIES), key=lambda t: cnt.get(t, 0))


def report():
    sb = scoreboard()
    lines = ["特殊効果（effects.py）: 効果あり Shorts vs 同じ形式の効果なし（24h再生・維持率の中央値）"]
    for tw, s in sorted(sb.items(), key=lambda kv: -kv[1]["n"]):
        f = lambda x: "-" if x is None else f"{x:.0f}"   # noqa: E731
        lines.append(f"- {tw}: n={s['n']} 再生 {f(s['views'])} vs {f(s['base_views'])}（n={s['n_base']}） "
                     f"維持 {f(s['stayed'])} vs {f(s['base_stayed'])} → {verdict(tw, s)}")
    missing = [t for t in live_twists() if t not in CARDS]
    if missing:
        lines.append(f"- ⚠ カードなし（読める効果か未確認）: {', '.join(missing)}")
    fr = fresh()
    if fr:
        lines.append(f"- 試行待ち（探索枠で優先）: {', '.join(fr)}")
    lines.append(f"- 次の候補（BACKLOG）: {', '.join(b[0] for b in BACKLOG[:4])}")
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:] == ["fresh"]:
        print("\n".join(fresh()))
    else:
        print(report())
