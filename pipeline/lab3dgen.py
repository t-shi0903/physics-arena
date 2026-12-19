"""Queue items for the 3D lab pilot (sims/lab3d.py; owner OK 2026-12-14: 10 Shorts, judged after 2 weeks).

Each item is a different experiment x obstacle x shape x palette, so no two videos repeat (inauthentic-content
policy). Titles follow the genre's proven pattern ("0% vs 100% <THING>"), the on-screen percent sells the same
promise in the first frame. `python pipeline/lab3dgen.py <id> [<id> ...]` writes queue/<id>/item.json for the next
unused pilot entries (ids decide the slot order; produce posts them when render3d.yml has rendered them).
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 3D items live on the lab channel. produce-lab runs a copy of this file from channels/lab/pipeline (lab_root.sh), so
# there the code root IS the lab data root; joining "channels/lab" again pointed at a stray channels/lab/channels/lab
# queue that always looked full, and top_up made nothing (lab queue ran dry 2026-12-16/17).
ROOT = os.path.abspath(os.environ.get("PA_DATA") or (
    _HERE if (os.environ.get("PA_CHANNEL") == "lab" or _HERE.replace(os.sep, "/").endswith("channels/lab"))
    else os.path.join(_HERE, "channels", "lab")))

OBST = {"spikes": "a Bed of Spikes", "stairs": "the Stairs", "pole": "One Pole", "pins": "a Bed of Nails",
        # 2026-12-15 owner: "バリエーションを常に増やしていって" -> new stages; top_up drops any that stay flat
        "blade": "a Knife Edge", "gap": "a Tiny Gap", "balls": "a Carpet of Steel Balls", "grid": "a Steel Grate",
        # 2026-12-16 owner "面白みがない": a moving machine (hydraulic press, lab3d_mj.PRESS); softness only
        "press": "a Hydraulic Press",
        # 2026-12-17 (only 3 of 19 unused combos passed): a table edge and four posts
        "edge": "a Table Edge", "posts": "Four Posts", "cup": "a Tiny Cup",
        # 2026-12-17 (SIDES): a wedge ramp with a curb on the floor
        "ramp": "a Ramp"}
SHAPE = {"box": "Jelly Cube", "sphere": "Jelly Ball"}

PILOT = [
    # exp, obstacle, shape, palette, title, first comment (one joke, no spoiler)
    ("softness", "spikes", "box", "berry", "0% vs 100% Softness on a Bed of Spikes",
     "Somewhere between 50% and 75% the cube stopped being brave."),
    ("bounce", "stairs", "sphere", "lime", "0% vs 100% Bounciness Down the Stairs",
     "The stairs did not sign up for the last one."),
    ("gravity", "pins", "box", "cyan", "10% vs 1000% Gravity on a Bed of Nails",
     "Moon cube is on vacation. Jupiter cube is at work."),
    ("softness", "pole", "sphere", "orange", "0% vs 100% Softness vs One Pole",
     "One pole. Five very different life choices."),
    ("softness", "pole", "box", "violet", "Jelly Cube vs One Pole: 0% to 100% Softness",
     "The 100% cube hugged the pole and refused to let go."),
    ("gravity", "spikes", "sphere", "gold", "10% vs 1000% Gravity on Spikes",
     "Low gravity: a gentle landing. High gravity: a life lesson."),
    ("bounce", "stairs", "box", "berry", "0% vs 100% Bounciness: a Cube Down the Stairs",
     "A bouncy cube is just a ball with corners and anger issues."),
    ("softness", "pins", "sphere", "cyan", "0% vs 100% Softness on a Bed of Nails",
     "Fakir training, jelly edition."),
    ("gravity", "stairs", "sphere", "lime", "10% vs 1000% Gravity Down the Stairs",
     "Same ball, same stairs, very different Monday."),
    ("gravity", "pole", "box", "orange", "10% vs 1000% Gravity vs One Pole",
     "At 1000% gravity the pole is the only one still standing."),
]


def used():
    seen = set()
    for top in ("queue", "videos", "queue_hold", "queue_rejected"):
        d = os.path.join(ROOT, top)
        for x in os.listdir(d) if os.path.isdir(d) else []:
            f = os.path.join(d, x, "item.json")
            if os.path.isfile(f):
                it = json.load(open(f))
                if it.get("sim") == "lab3d":
                    s = it["spec"]
                    seen.add((s["exp"], s["obstacle"], s["shape"]))
    return seen


TUNED_CACHE = os.path.join(ROOT, "results", "lab3dgen_tuned.json")


def _tuned_cache():
    try:
        return json.load(open(TUNED_CACHE))
    except (OSError, ValueError):
        return {}


def tuned(exp, obst, shape, seed):
    """Cached tuned_raw(): each check simulates every step (~5 min on CI), and a rejected combo used to be tried again
    in every produce-lab run, so the queue never refilled (2026-12-17). Results are kept in results/lab3dgen_tuned.json
    (key exp/obst/shape/seed/physics version; delete the file after a physics change)."""
    import sys as _s
    _s.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sims"))
    import lab3d as L
    key = f"{exp}/{obst}/{shape}/{seed}/{getattr(L, 'PHYS_VERSION', '')}"
    c = _tuned_cache()
    if key in c:
        return c[key]
    v = tuned_raw(exp, obst, shape, seed)
    v = [float(x) for x in v] if v else None
    c = _tuned_cache()
    c[key] = v
    os.makedirs(os.path.dirname(TUNED_CACHE), exist_ok=True)
    json.dump(c, open(TUNED_CACHE, "w"), indent=1)
    return v


def tuned_raw(exp, obst, shape, seed):
    """Middle values chosen so every step is a visible jump; None when the experiment stays flat anyway
    (sims/lab3d.contrast; owner 2026-12-15: every video needs clear change and escalation)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sims"))
    import lab3d as L
    spec = L.prepare({"exp": exp, "obstacle": obst, "shape": shape, "seed": seed})
    spec["values"] = L.tune_values(spec)
    adj, total = L.contrast(spec)
    if total < L.MIN_TOTAL or min(adj) < L.MIN_STEP:
        print(f"lab3dgen: {exp}/{obst}/{shape} stays flat {adj} {total}; skipped")
        return None
    import numpy as np
    defs = []
    for k in range(len(spec["values"])):   # real physics: a hard box on a carpet of balls slides off the set
        fr = L.segment_physics(spec, k)["frames"]
        defs.append(L.deform(fr))
        if k == 0:
            fr0 = fr
        frl = fr
        if np.abs(fr.mean(1)[:, :2]).max() > 5.0 * max(1.0, L.size_of(spec, k) / 3.0):
            print(f"lab3dgen: {exp}/{obst}/{shape} leaves the stage at {spec['values'][k]}; skipped")
            return None
        if fr[:, :, 2].min() < -0.05:   # 2026-12-17: 19l02 passed here, then failed render3d sanity (10 g jelly sank
            # into the floor); same test as lab3d.sanity
            print(f"lab3dgen: {exp}/{obst}/{shape} sinks into the floor at {spec['values'][k]}; skipped")
            return None
    fin = L.prepare({"exp": exp, "obstacle": obst, "shape": shape, "seed": seed, "values": spec["values"]})
    if len(fin["values"]) > len(spec["values"]) - 1 and fin["values"][-1] != spec["values"][-1]:
        fr = L.segment_physics(fin, len(fin["values"]) - 1)["frames"]   # the punchline step (sanity checks it too)
        if fr[:, :, 2].min() < -0.05 or np.abs(fr[:, :, :2]).max() > L.stage_limit(L.size_of(fin, len(fin["values"]) - 1)):
            print(f"lab3dgen: {exp}/{obst}/{shape} punchline leaves the stage / sinks; skipped")
            return None
    if exp != "bounce" and L.deform_range(defs[0], defs[-1]) < L.MIN_DEFORM and not L.outcome_differs(spec, fr0, frl):
        # owner 2026-12-16 "単調": the body must end up clearly different at the max (flat / sagging / squeezed)
        print(f"lab3dgen: {exp}/{obst}/{shape} deforms alike at min and max {defs[0]} {defs[-1]}; skipped")
        return None
    return spec["values"]


# autopilot lever "guess" (owner OK 2026-12-19, thread 2Dと3Dの伸び方の違いを分析): the lab gets reach but no comments,
# 2D gets comments because viewers pick a side. The "on" arm asks for a prediction on screen (lab3d.draw_guess) and
# in the first comment. The arm is fixed here because render3d renders the item long before produce sees it.
GUESS_COMMENTS = [
    "Before the last step: what do you think {hi} does to it? Guess below 👇",
    "Call it now: what happens at {hi}? Winners get bragging rights 👇",
    "Pause before the end. {hi}: what's your guess? 👇",
    "Place your bet: what does {hi} do? Comment before you watch the end 👇",
]


def guess_arm():
    """'on' / 'off' for a new item, or None when the test is not running (decided -> the winner)."""
    try:
        t = (json.load(open(os.path.join(ROOT, "results", "autopilot.json"))).get("tests") or {}).get("guess")
    except (OSError, ValueError):
        t = None
    t = t or {"state": "running", "slot": 0}   # started by hand 2026-12-19 (autopilot.load adds it on the first run)
    if t.get("state") == "decided":
        return t.get("winner")
    if t.get("state") != "running":
        return None
    import glob
    n = 0
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "item.json")) + glob.glob(os.path.join(ROOT, "queue", "*", "item.json")):
        try:
            n += bool((json.load(open(f)).get("labels") or {}).get("guess_ab"))
        except (OSError, ValueError):
            pass
    return ["on", "off"][(n // 2 ** int(t.get("slot") or 0)) % 2]


def apply_guess(it):
    arm = guess_arm()
    if not arm:
        return it
    it["labels"]["guess_ab"] = arm
    it["spec"].setdefault("_ab", {})["guess_ab"] = arm
    if arm == "on":
        it["spec"]["guess"] = True
        import zlib
        hi = LOHI.get(it["spec"]["exp"], ("0%", "100%"))[1]
        it["meta"]["first_comment"] = GUESS_COMMENTS[zlib.crc32(it["id"].encode()) % len(GUESS_COMMENTS)].format(hi=hi)
    return it


def make(item_id, entry, n, values=None):
    return apply_guess(_make(item_id, entry, n, values))


def _finale_kind(exp, obst):
    """melt / sag / flatten / burst / exit (sims/lab3d_burst.FINALE, owner 2026-12-19: the punchline fits the variable)."""
    import sys as _s
    _s.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sims"))
    import lab3d_burst as LB
    f = LB.finale_of({"exp": exp, "obstacle": obst})
    return f["kind"] if f else "none"


def _make(item_id, entry, n, values=None):
    exp, obst, shape, pal, title, joke = entry
    import zlib
    seed = zlib.crc32(f"{exp}{obst}{shape}".encode()) % 100000
    label = {"softness": "SOFTNESS", "bounce": "BOUNCINESS", "gravity": "GRAVITY", "height": "DROP HEIGHT",
             "spin": "SPIN", "size": "SIZE", "sides": "SIDES"}[exp]
    lo, hi = LOHI.get(exp, ("0%", "100%"))
    return {
        "id": item_id,
        "sim": "lab3d",
        "spec": {"exp": exp, "obstacle": obst, "shape": shape, "palette": pal, "seed": seed,
                 "render_id": item_id, "cold_open": False, **({"values": values} if values else {})},
        "variant_key": f"lab3d:{exp}:{obst}:{shape}",
        "meta": {
            "title": title,
            "thumb_text": f"{lo} VS {hi} {label}",
            "lead": f"What does {label.lower()} really do? A {SHAPE[shape].lower()} meets {OBST[obst].lower()} "
                    f"at {lo}, then step by step up to {hi}." if exp != "sides" else
                    f"When does a triangle become a wheel? The same hard wheel with {lo.lower()}, then more and more "
                    f"corners, dropped onto {OBST[obst].lower()}, up to {hi.lower()}.",
            "tags": ["physics", "simulation", "satisfying", "3d", label.lower(), "blender"],
            "first_comment": joke,
        },
        "labels": {"format": "lab3d", "rule": f"lab3d_{exp}", "rule_detail": f"{obst}/{shape}", "participants": "object", "physics": "mujoco",
                   "n": 1, "hook": "percent_sweep", "ending": "punchline_" + _finale_kind(exp, obst), "finale": "on", "role": "explore", "pilot": "lab3d",
                   "pilot_n": n, "render": "blender_cycles", "length_target_s": 18, "cold_open": "off",
                   "source": "lab3dgen.py", "novelty": "new_format"},
        "hypothesis": "3D の1物体実験（0%→100%）は2Dの乱戦より『視聴を続けた割合』とヒット率（7日で1万回）が高い"
                      "（ジャンル調査 2026-12-14）。パイロット10本で判定。",
    }


# ---- Claude-free supply after the pilot (owner 2026-12-14: earn fast -> keep the channel fed, 3/day) ----
EXPS = ("softness", "bounce", "gravity", "height", "spin", "size", "sides")
PALS = ("berry", "lime", "cyan", "orange", "violet", "gold")
# combos that failed sanity locally 2026-12-14 (body leaves the stage) or looked wrong (jelly smearing up the stairs)
BAD = {("softness", "stairs", "sphere"), ("bounce", "spikes", "sphere"), ("bounce", "pole", "sphere"),
       ("bounce", "pins", "box"), ("softness", "stairs", "box"),
       # 2026-12-15 owner: "二本目が変化なくておもんない" — a hard ball/cube on the stairs looks nearly the same at
       # every bounciness (it just hops down); contrast() 0.57-0.65 first-vs-last
       ("bounce", "stairs", "sphere"), ("bounce", "stairs", "box"),
       ("gravity", "stairs", "sphere"), ("gravity", "stairs", "box"), ("bounce", "spikes", "box")}   # flat too
# screened 2026-12-15 (sims/lab3d.contrast after tune_values): steps too alike or leaves the stage -> never queued
BAD |= {
    ('gravity', 'spikes', 'sphere'), ('gravity', 'spikes', 'box'),   # 2026-12-15 MuJoCo: 5-10 g pierces
    ('bounce', 'balls', 'box'),      # 2026-12-15 MuJoCo: slides off the ball carpet (real rolling)
    ('bounce', 'balls', 'sphere'),
    ('bounce', 'blade', 'box'),
    ('bounce', 'blade', 'sphere'),
    ('bounce', 'gap', 'box'),
    ('bounce', 'gap', 'sphere'),
    ('gravity', 'gap', 'box'),
    ('gravity', 'gap', 'sphere'),
    ('height', 'balls', 'sphere'),
    ('height', 'blade', 'sphere'),
    ('height', 'gap', 'box'),
    ('height', 'gap', 'sphere'),
    ('height', 'pins', 'box'),
    ('height', 'pins', 'sphere'),
    ('height', 'pole', 'sphere'),
    ('height', 'spikes', 'box'),
    ('height', 'spikes', 'sphere'),
}

BAD |= {(e, "press", sh) for e in ("bounce", "gravity", "height", "spin") for sh in ("box", "sphere")}
# a spinning body on the stairs just rolls away; bounce needs a flat landing
BAD |= {("spin", "stairs", sh) for sh in ("box", "sphere")} | {("bounce", o, sh) for o in ("edge", "posts", "cup") for sh in ("box", "sphere")}

# SIZE (2026-12-17 screen): needles and single steel parts bounce the small cubes off the set (real), a 28-40 cm jelly
# on the cup / the four posts tips over and slides away; stairs and the press change the setup itself
BAD |= {("size", o, sh) for o in ("spikes", "pins", "blade", "pole", "cup", "posts", "stairs", "press")
        for sh in ("box", "sphere")}

# SIDES (2026-12-17): a hard polygon wheel needs a slope or a push: the ramp and the stairs only; the shape field
# does not apply (the body is the polygon), so only "box" is used. The ramp is built for SIDES (other experiments
# would just slide a jelly down it: untested)
BAD |= {("sides", o, sh) for o in OBST if o not in ("ramp", "stairs") for sh in ("box", "sphere")}
BAD |= {("sides", o, "sphere") for o in ("ramp", "stairs")}
BAD |= {("sides", "stairs", "box")}   # screen 2026-12-17: pushed down the stairs every polygon tumbles alike (0.46)
BAD |= {(e, "ramp", sh) for e in EXPS if e != "sides" for sh in ("box", "sphere")}

JOKES = [
    "Place your bets: which percent breaks first?",
    "Pause at every step and guess the next one. I dare you.",
    "Physics was not consulted. Physics was simply obeyed.",
    "The last step is why we can't have nice things.",
    "Same object, same drop, five very different moods.",
    "Somewhere in the middle it stopped being a fair fight.",
    "Rate each step out of 10. The last one gets 11.",
    "No objects were harmed. Several were deeply inconvenienced.",
]


# the top of the title = the punchline step (sims/lab3d_burst.FINALE, owner 2026-12-16 "最後はオチとして振り切って")
LOHI = {"softness": ("0%", "1000%"), "bounce": ("0%", "150%"), "gravity": ("10%", "5000%"), "height": ("1 m", "1000 m"),
        "spin": ("0 RPM", "5000 RPM"), "size": ("4 cm", "1 m"), "sides": ("3 Sides", "360 Sides")}
NEW_OBST = {"blade", "gap", "balls", "press", "grid", "edge", "posts", "cup", "ramp"}


def last_combo():
    """(exp, obstacle, shape) of the newest queued (else posted) lab3d item."""
    for top in ("queue", "videos"):
        d = os.path.join(ROOT, top)
        for x in sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []:
            f = os.path.join(d, x, "item.json")
            if os.path.isfile(f):
                s = json.load(open(f)).get("spec", {})
                if s.get("exp"):
                    return (s["exp"], s.get("obstacle"), s.get("shape"))
    return (None, None, None)


def _distinct_ok(c, before, nxt=None):
    """pipeline/distinct.py (owner 2026-12-15 "ちょっと違う動画はいらん"): another experiment than the previous (and
    next) video, and this experiment x stage not in the last distinct.WINDOW["lab"] videos. Shape does not count."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import distinct
    probe = {"id": "probe", "sim": "lab3d", "spec": {"exp": c[0], "obstacle": c[1], "shape": c[2]}}
    if nxt is not None and distinct.fmt(nxt) == distinct.fmt(probe):
        return False
    return not distinct.problems(probe, before)


def auto_entry(k, seen, before=None, nxt=None):
    """The k-th never-used experiment x obstacle x shape combo that passes the 'clearly different' rule, with a
    templated title/joke (None when none left -> the planner / new-format task must add experiments or stages)."""
    import itertools
    combos = [c for c in itertools.product(EXPS, OBST, SHAPE) if c not in seen and c not in BAD]
    if before is not None:
        combos = [c for c in combos if _distinct_ok(c, before, nxt)]
    if not combos:
        return None
    last = last_combo() if before is None else tuple((before[-1].get("spec") or {}).get(x) for x in ("exp", "obstacle", "shape")) if before else (None, None, None)
    # never the same experiment or stage twice in a row (variety), new stages first
    combos.sort(key=lambda c: (c[0] == last[0], c[1] == last[1], c[1] not in NEW_OBST, c[1] != "press"))
    exp, obst, shape = combos[0]
    pal = PALS[(len(seen) + k) % len(PALS)]
    lo, hi = LOHI.get(exp, ("0%", "100%"))
    word = {"softness": "Softness", "bounce": "Bounciness", "gravity": "Gravity", "height": "Drop Height",
            "spin": "Spin", "size": "Size", "sides": "Sides"}[exp]
    thing = {"box": "Cube", "sphere": "Ball"}[shape]
    if exp == "size":     # "4 cm vs 1 m Jelly Cube on a Steel Grate": the size IS the hook
        titles = [f"{lo} vs {hi} {SHAPE[shape]} on {OBST[obst]}",
                  f"Tiny vs Giant {SHAPE[shape]}: {OBST[obst]} ({lo} to {hi})",
                  f"What Size Fits Through {OBST[obst]}? {lo} vs {hi}" if obst in ("grid", "gap", "posts", "cup")
                  else f"Tiny vs Giant {SHAPE[shape]} on {OBST[obst]}"]
        return (exp, obst, shape, pal, titles[len(seen) % 3], JOKES[len(seen) % len(JOKES)])
    if exp == "sides":    # competitors' "when does a triangle become a wheel?" hook; the shape is the first frame
        where = "Down " + OBST[obst]
        titles = [f"When Does a Triangle Become a Wheel? 3 vs 360 Sides {where}",
                  f"3 Sides vs 360 Sides {where}",
                  f"Triangle vs Wheel: How Many Sides Does It Take to Roll {where}?"]
        jokes = ["The triangle has chosen violence against rolling.",
                 "Somewhere around 6 sides it stopped being a brick.",
                 "The square tried. The square really tried."]
        return (exp, obst, shape, pal, titles[len(seen) % 3], jokes[len(seen) % 3])
    titles = [f"{lo} vs {hi} {word}: a {thing} vs {OBST[obst]}",
              f"{SHAPE[shape]} vs {OBST[obst]}: {lo} to {hi} {word}",
              f"What {hi} {word} Does to a {thing} on {OBST[obst]}"]
    return (exp, obst, shape, pal, titles[len(seen) % 3], JOKES[len(seen) % len(JOKES)])


def top_up(min_queued=6, today=None, budget_s=1200):
    """Keep >= min_queued lab3d items in the lab queue (produce-lab, Claude-free). Returns new ids."""
    import datetime as dt
    qd = os.path.join(ROOT, "queue")
    have = [d for d in os.listdir(qd) if os.path.isfile(os.path.join(qd, d, "item.json"))] if os.path.isdir(qd) else []
    made = []
    seen = used()
    day = today or dt.datetime.now(dt.timezone.utc).date()
    k = 0
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import distinct
    before = [it for _, it, _ in distinct.timeline(ROOT)]
    import time
    t0 = time.time()
    while len(have) + len(made) < min_queued:
        if time.time() - t0 > budget_s:   # each check costs minutes: leave time for posting; cache carries on next run
            print(f"lab3dgen: top-up time budget ({budget_s} s) used; continuing next run")
            break
        e = auto_entry(k, seen, before)
        if not e:
            print("lab3dgen: no experiment x stage left that is clearly different from the last "
                  f"{distinct.WINDOW['lab']} videos -> add experiments/stages (NEW_FORMATS.md)")
            break
        import zlib
        vals = tuned(e[0], e[1], e[2], zlib.crc32(f"{e[0]}{e[1]}{e[2]}".encode()) % 100000)
        if not vals:              # flat: never use this combo, try the next one
            seen.add((e[0], e[1], e[2]))
            continue
        last = max(have + made) if (have + made) else day.isoformat() + "l"
        iid = last[:10] + "l" + str(int(last[11:] or 0) + 1).zfill(2) if last[:10] >= day.isoformat() else day.isoformat() + "l"
        it = make(iid, e, len(seen) + 1, vals)
        it["labels"]["source"] = "lab3dgen.top_up"
        it["labels"]["role"] = "exploit"
        d = os.path.join(qd, iid)
        os.makedirs(d, exist_ok=True)
        json.dump(it, open(os.path.join(d, "item.json"), "w"), indent=1, ensure_ascii=False)
        made.append(iid)
        seen.add((e[0], e[1], e[2]))
        before.append(it)
        k += 1
    return made


def refit(ids):
    """Re-make queued (not yet rendered) lab items that break the 'clearly different' rule, in queue order, keeping
    their ids. python pipeline/lab3dgen.py refit [ids...]  (no ids = every offending queued item)."""
    import zlib
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import distinct
    seen = used()
    out = []
    for iid, item, where in distinct.timeline(ROOT):
        if where != "queued" or (ids and iid not in ids) or item.get("sim") != "lab3d":
            continue
        tl = distinct.timeline(ROOT)
        before = distinct.history_before(iid, tl=tl)
        nxt = distinct.next_after(iid, tl=tl)
        item["id"] = iid
        why = distinct.problems(item, before)
        if not why:
            continue
        if os.path.exists(os.path.join(ROOT, "queue", iid, "render3d.json")):
            print(iid, "already rendered; leaving it (withdraw/skip by hand)", why)
            continue
        k = 0
        while True:
            e = auto_entry(k, seen, before, nxt)
            if not e:
                print(iid, "no replacement left", why)
                break
            vals = tuned(e[0], e[1], e[2], zlib.crc32(f"{e[0]}{e[1]}{e[2]}".encode()) % 100000)
            seen.add((e[0], e[1], e[2]))
            if not vals:
                continue
            it = make(iid, e, item.get("labels", {}).get("pilot_n") or len(seen), vals)
            it["labels"].update(source="lab3dgen.refit", role=item.get("labels", {}).get("role", "explore"),
                                rerolled="distinct: " + "; ".join(why))
            json.dump(it, open(os.path.join(ROOT, "queue", iid, "item.json"), "w"), indent=1, ensure_ascii=False)
            print(iid, distinct.describe(item), "->", distinct.describe(it), it["meta"]["title"])
            out.append(iid)
            break
    return out


def retune(ids=None):
    """Re-pick the middle values of queued, not yet rendered lab items with the current physics engine (after the
    MuJoCo switch 2026-12-15 the old values left some steps alike). Flat ones are re-made by refit's rule.
    python pipeline/lab3dgen.py retune [ids...]"""
    import zlib
    flat = []
    for iid in sorted(os.listdir(os.path.join(ROOT, "queue"))):
        f = os.path.join(ROOT, "queue", iid, "item.json")
        if (ids and iid not in ids) or not os.path.isfile(f) \
                or os.path.exists(os.path.join(ROOT, "queue", iid, "render3d.json")):
            continue
        it = json.load(open(f))
        if it.get("sim") != "lab3d":
            continue
        s = it["spec"]
        vals = tuned(s["exp"], s["obstacle"], s["shape"], s.get("seed") or zlib.crc32(
            f"{s['exp']}{s['obstacle']}{s['shape']}".encode()) % 100000)
        if not vals:
            flat.append(iid)
            if replace_flat(iid, it):
                continue
            continue
        print(iid, s.get("values"), "->", vals)
        s["values"] = vals
        it.setdefault("labels", {})["physics"] = "mujoco"
        json.dump(it, open(f, "w"), indent=1, ensure_ascii=False)
    return flat


def replace_flat(iid, item):
    """A queued item whose experiment stays flat under the current physics -> the next untested combo that is not."""
    import zlib
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import distinct
    tl = distinct.timeline(ROOT)
    before = distinct.history_before(iid, tl=tl)
    nxt = distinct.next_after(iid, tl=tl)
    seen = used()
    k = 0
    while True:
        e = auto_entry(k, seen, before, nxt)
        if not e:
            print(iid, "flat and no replacement left")
            return False
        seen.add((e[0], e[1], e[2]))
        vals = tuned(e[0], e[1], e[2], zlib.crc32(f"{e[0]}{e[1]}{e[2]}".encode()) % 100000)
        if not vals:
            continue
        it = make(iid, e, item.get("labels", {}).get("pilot_n") or len(seen), vals)
        it["labels"].update(source="lab3dgen.retune", role=item.get("labels", {}).get("role", "explore"),
                            rerolled="flat under MuJoCo physics")
        json.dump(it, open(os.path.join(ROOT, "queue", iid, "item.json"), "w"), indent=1, ensure_ascii=False)
        print(iid, "flat ->", e[:3], vals, it["meta"]["title"])
        return True


def fill(ids):
    seen = used()
    todo = [e for e in PILOT if (e[0], e[1], e[2]) not in seen]
    made = []
    for iid, e in zip(ids, todo):
        it = make(iid, e, PILOT.index(e) + 1)
        d = os.path.join(ROOT, "queue", iid)
        os.makedirs(d, exist_ok=True)
        json.dump(it, open(os.path.join(d, "item.json"), "w"), indent=1, ensure_ascii=False)
        made.append(iid)
        print(iid, it["meta"]["title"])
    return made


def screen(exps=None, obsts=None):
    """Try every untested combo (tune + contrast); prints the ones to add to BAD. Use after adding a stage/experiment:
    python pipeline/lab3dgen.py screen [exp,...] [obstacle,...]"""
    import itertools
    import zlib
    for c in itertools.product(exps or EXPS, obsts or OBST, SHAPE):
        if c in BAD:
            continue
        vals = tuned(*c, zlib.crc32("".join(c).encode()) % 100000)
        print("OK  " if vals else "FLAT", c, vals or "")


if __name__ == "__main__":
    if sys.argv[1:2] == ["retune"]:
        print("flat:", retune(sys.argv[2:]))
    elif sys.argv[1:2] == ["refit"]:
        refit(sys.argv[2:])
    elif sys.argv[1:2] == ["screen"]:
        screen(*(a.split(",") for a in sys.argv[2:4]))
    else:
        fill(sys.argv[1:])
