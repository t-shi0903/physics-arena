"""Claude-free variety generator (owner 2026-12-08: "毎回違うネタ" is our strength, post more often).

Every item = format x twist(s) (a real rule/stage/gimmick change from sims/engine.py TWISTS) x participants x n,
never the same combination twice (checked against queue/, videos/, queue_rejected/), and never the same format
twice in a row. Titles, in-video announcements and the first comment follow the twist, so each video has its own
question. Used by produce.py when the queue runs dry and by the planner to refill the queue cheaply:

    python pipeline/variety.py 6            # append 6 items after the last queued id
    python pipeline/variety.py 6 --dry      # print only

Daily mix (owner 2026-12-09, replaces 12-08's 1 explore + 2 exploit): each day =
  p EXPLOIT  - a re-make of what performed best so far (results/latest.json, performance()),
  q SERIES   - one World League matchday (spec.league; produce.py picks countries + matchday at post time),
               format rotating so the league never repeats the previous matchday's format,
  r EXPLORE  - something viewers have never seen (new format or never-posted twist).
labels.role = "exploit" | "series" | "explore". The series sits in the 00:47 UTC slot (US evening, best market).
The planner keeps the explore stream alive by building new sims (CLAUDE.md step 6) and adds their first items
with labels.role = "explore"; once a format/twist has data, performance() decides whether it becomes exploit.

Twist catalogue lives in sims/engine.py (TWISTS); keep TWIST_TEXT below in sync (title + jokes per twist).
"""
import datetime as dt
import glob
import itertools
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Titles: "<format> <phrase>" (one twist) or "<format>: NAME + NAME" (two twists).
# twist -> (short title phrase, first-comment jokes). Jokes: one line, no spoilers, <=110 chars.
TWIST_TEXT = {
    "bumpers": ("with bumpers everywhere", ["The bumpers are neutral. Allegedly.", "Pinball, but with national pride."]),
    "shockwave": ("but shockwaves keep hitting", ["Every shockwave is a free reroll. Use it wisely.", "Physics said: everybody out of the middle."]),
    "magnet": ("but the center is a magnet", ["The magnet has no favorites. It just wants hugs.", "Running away was never an option."]),
    "vortex": ("inside a spinning vortex", ["Nobody asked for a washing machine. We built one.", "Spin cycle: on. Mercy: off."]),
    "spinner": ("but a spinning bar guards the middle", ["The bar spins. Nobody relaxes.",
                                                          "Somebody please oil the spinner. Or don't."]),
    "orbit": ("but two bumpers orbit the arena", ["Two bumpers on patrol. Zero chill.",
                                                   "Two moons, zero mercy."]),
    "giant": ("but everyone is GIANT", ["Bigger balls, smaller arena, zero personal space.", "Same arena. Way less room."]),
    "items": ("but mystery items drop in", ["Free item in the middle. What could go wrong?",
                                             "Luck is a skill now. Officially."]),
    "chaos": ("with random chaos kicks", ["The kicks are random. Your excuses aren't.", "Chaos picks no sides. Mostly."]),
    "laser": ("but a laser sweeps the arena", ["The laser has no favorites. It just has a schedule.",
                                               "Duck. Dodge. Get zapped anyway."]),
    "swap": ("but the edge swaps with the center", ["Hugging the wall is a strategy now. Apparently.",
                                                     "The safest spot lasts exactly until the next swap."]),
    "bouncy": ("but the marbles are super bouncy", ["We removed the brakes and added springs.", "Every bounce is a chance to blow the lead."]),
    "low_gravity": ("but gravity switches off", ["Gravity took a lunch break mid-race.", "Floating is not a strategy. Or is it?"]),
    "heavy_end": ("and gravity doubles at the end", ["Last stretch weighs double. Like Mondays.", "The final drop hits different."]),
    "wind": ("in crazy wind", ["Blame the wind. Everybody else will.", "The forecast said 'chaos' and meant it."]),
    "tiny": ("with tiny marbles", ["Tiny marbles, giant drama.", "Small balls, big lava energy."]),
    "rocket": ("but last place gets a rocket", ["Being last finally has a perk.", "Falling behind is now a launch strategy."]),
}

FORMATS = {
    # sim: (twists allowed, n choices, base title for stand-alone, base title for league, tags)
    "bomb_tag": (["bumpers", "spinner", "orbit", "giant"], [6, 7, 8],
                 "Bomb tag", "Bomb tag · Matchday {md}", ["hot potato", "bomb"]),
    "sword_battle": (["bumpers", "spinner", "orbit", "giant"], [2, 4, 6],
                     "Sword battle", "Sword battle · Matchday {md}", ["sword battle", "battle"]),
    "marble_race": (["bouncy", "tiny", "rocket"], [8, 10],
                    "Lava race", "Lava race · Matchday {md}", ["marble race", "lava", "race"]),
}
# compatible twist pairs. OFF since 2026-12-15 (owner: "何が起こってるかわからない ... 単純な追加のルールに"): stacked
# gimmicks did not read on one watch; one simple rule per video (distinct.py R4). Kept for reference only.
PAIRS_OFF = {
    "bomb_tag": [("bumpers", "magnet"), ("giant", "vortex"), ("shockwave", "bumpers"), ("chaos", "giant")],
    "sword_battle": [("vortex", "shockwave"), ("bumpers", "chaos")],   # magnet: swords cluster, 6.5 s quiet (2026-12-08 test)
    "marble_race": [("bouncy", "wind"), ("tiny", "low_gravity"), ("bouncy", "heavy_end"), ("wind", "heavy_end")],
}
PAIRS = {}
# twists that do not read on one watch: CHAOS KICKS (2026-12-15), and since owner 2026-12-16 ("何してるかわからん、
# わからんならなくていい") every invisible force / teleport / random power: single source = sims/engine.py
# RETIRED_TWISTS (read as text, no cairo here). Never planned again; produce re-plans queued ones (distinct R5).
RETIRED = set(re.findall(r'"([a-z_]+)"', re.search(r"RETIRED_TWISTS = \{([^}]*)\}", open(
    os.path.join(ROOT, "sims", "engine.py"), encoding="utf-8").read()).group(1)))
# participants: target-market groups (CLAUDE.md), colours, or the league (produce.py picks league countries)
GROUPS = {
    "league": None,
    "big5": ["US", "GB", "DE", "FR", "IT", "NL", "SE", "PL"],
    "nordic": ["SE", "NO", "FI", "DK", "IS", "DE", "NL", "GB"],
    "west": ["US", "GB", "IE", "FR", "BE", "CH", "AT", "DE", "NL", "IT"],
    "anglo": ["US", "GB", "CA", "AU", "IE", "DE", "FR", "NL", "SE"],   # CA/AU drawable since 2026-12-09
    "colors": None,
}


def twist_names():
    """{"magnet": "MAGNET CORE", ...} read from sims/engine.py without importing it (no cairo in light jobs)."""
    import re
    src = open(os.path.join(ROOT, "sims", "engine.py"), encoding="utf-8").read()
    return dict(re.findall(r'"([a-z_]+)":\s*\{"kinds": \([^)]*\), "name": "([^"]+)"', src))


def similar():
    """Look-alike + sensitive flag pairs from sims/flags.py SIMILAR/SENSITIVE (read as text: no cairo needed)."""
    import ast
    import re
    src = open(os.path.join(ROOT, "sims", "flags.py"), encoding="utf-8").read()
    out = []
    for name in ("SIMILAR", "SENSITIVE"):   # look-alike pairs + pairs that must never meet (flag respect rule)
        out += [set(g) for g in ast.literal_eval(re.search(rf"^{name} = (\[.*?\])\n\n", src, re.M | re.S).group(1))]
    return out


TOP_UP = ["US", "GB", "CA", "AU", "DE", "FR", "NL", "SE", "NO", "FI", "DK", "IE", "BE", "AT", "CH", "IS", "ES"]


def pick_flags(rng, pool, n):
    """n flags from pool without a look-alike/sensitive pair; tops up from other target markets when the pool's
    own pairs leave it short (before 2026-12-10 an 8-flag item could silently become 7)."""
    out = []
    groups = similar()
    for k in rng.sample(pool, len(pool)) + rng.sample(TOP_UP, len(TOP_UP)):
        if len(out) < n and k not in out and not any(len(g & set(out + [k])) > 1 for g in groups):
            out.append(k)
    return out


def _items():
    for base in ("queue", "videos", "queue_rejected", "queue_hold"):
        for f in glob.glob(os.path.join(ROOT, base, "*", "item.json")):
            try:
                yield base, json.load(open(f))
            except Exception:
                pass


def used():
    keys, titles, comments = set(), set(), set()
    for _, it in _items():
        keys.add(it.get("variant_key", ""))
        titles.add(it.get("meta", {}).get("title", ""))
        comments.add(it.get("meta", {}).get("first_comment", ""))
    return keys, titles, comments


def _blocked(sim, tw):
    try:   # pipeline/early.py: twists that stalled / kept few viewers are avoided (or rest PROBATION_DAYS)
        import early
        return early.blocked(sim, tw)
    except Exception:  # noqa: BLE001
        return None


def candidates():
    for sim, (tws, ns, *_rest) in FORMATS.items():
        combos = [(t,) for t in tws if t not in RETIRED]
        combos = [c for c in combos if not _blocked(sim, c)]
        for tw, grp, n in itertools.product(combos, GROUPS, ns):
            if sim == "sword_battle" and n == 2 and grp == "league":
                continue
            yield sim, tw, grp, n


def key_of(sim, tw, grp, n):
    return f"variety:{sim}:{'+'.join(tw)}:{grp}:{n}"


def make_item(item_id, sim, tw, grp, n, rng, comments_used):
    tws, ns, t_solo, t_league, tags = FORMATS[sim]
    names = [twist_names()[t] for t in tw]
    phrase = TWIST_TEXT[tw[0]][0] if len(tw) == 1 else ": " + " + ".join(names)
    league = grp == "league"
    spec = {"seed": rng.randint(1, 99999),
            "twists": list(tw), "n": n}
    if grp == "colors":
        spec["participants"] = "colors"
    else:
        spec["participants"] = "countries"
        if league:
            spec["league"] = True
        else:
            pool = GROUPS[grp]
            spec["countries"] = pick_flags(rng, pool[:4] if (sim == "sword_battle" and n == 2) else pool, n)
            spec["n"] = len(spec["countries"])
    if sim == "marble_race":
        spec["target_seconds"] = 20
    else:   # the first 3 s say what is different today
        rule = {"bomb_tag": "Touch to pass it", "sword_battle": "Hits grow your sword"}[sim]
        spec["hook_sub"] = f"{rule} | Twist: " + " + ".join(n.title() for n in names)
    title = t_solo + ("" if phrase.startswith(":") else " ") + phrase
    if league:   # matchup first, series second (2026-12-09: Studio's view + new viewers lack the series context)
        title += " · Matchday {md}"
    jokes = [j for t in tw for j in TWIST_TEXT[t][1] if j not in comments_used] or \
        [f"Today's twist: {' + '.join(names).lower()}. Pick fast, no refunds."]
    fc = rng.choice(jokes)
    comments_used.add(fc)
    return {
        "id": item_id, "sim": sim, "spec": spec, "variant_key": key_of(sim, tw, grp, n),
        "meta": {"title": title, "tags": ["physics", "simulation", "satisfying"] + tags +
                 (["countries", "flags"] if grp != "colors" else ["colors"]), "first_comment": fc},
        "labels": {"participants": spec["participants"], "group": grp, "n": spec["n"], "rule": sim, "format": sim,
                   "twist": "+".join(tw), "rule_detail": " + ".join(names), "league": league,
                   "title_style": "twist+matchday_suffix" if league else "twist_suffix", "hook": "twist_banner",
                   "ending": "winner+question", "source": "variety.py", "novelty": "twist"},
        "hypothesis": f"ツイスト『{' + '.join(names)}』（{sim}）。毎回ルールが変わることで同形式の過去動画より"
                      "再生・維持率が上がるか（labels.twist で比較）",
    }


def plan(ids, seed=None, last_sim=None, prefer_new=None, state=None, league=True, before=None):
    rng = random.Random(seed if seed is not None else dt.date.today().toordinal())
    keys, titles, comments = state or used()
    pool = [c for c in candidates() if key_of(*c) not in keys and (league or c[2] != "league")]
    rng.shuffle(pool)
    out, recent_tw = [], []
    seen = {(it["sim"], it.get("labels", {}).get("twist")) for b, it in _items() if b == "queue"}
    for iid in ids:
        fresh = [c for c in pool if (c[0], "+".join(c[1])) not in seen]
        if fresh:
            pool = fresh + [c for c in pool if c not in fresh]
        if prefer_new:   # explore: twists viewers have never seen first
            never = [c for c in pool if "+".join(c[1]) not in prefer_new]
            pool = never + [c for c in pool if c not in never]
            try:   # then effects that still owe TRIES judged Shorts (pipeline/effects.py, owner 2026-12-16)
                import effects
                owed = set(effects.fresh())
                owe = [c for c in pool if c not in never and set(c[1]) & owed]
                pool = never + owe + [c for c in pool if c not in never and c not in owe]
            except Exception:  # noqa: BLE001
                pass
        if before is not None:   # formats that keep the spacing rule (distinct R1/R3) first
            import distinct
            okf = {f for f in FORMATS if distinct.format_ok(f, before + out)}
            pool = [c for c in pool if c[0] in okf] + [c for c in pool if c[0] not in okf]
        # different format from the previous item; avoid repeating a twist used in the last 4 items
        pick = next((c for c in pool if c[0] != last_sim and not set(c[1]) & set(recent_tw[-4:])), None) or \
            next((c for c in pool if c[0] != last_sim), None)
        if pick is None:
            break
        pool.remove(pick)
        seen.add((pick[0], "+".join(pick[1])))
        it = make_item(iid, *pick, rng, comments)
        if it["meta"]["title"] in titles:   # same title as before: add the participant count to make it unique
            it["meta"]["title"] += f" ({it['spec']['n']} {'colors' if pick[2] == 'colors' else 'flags'})"
        titles.add(it["meta"]["title"])
        out.append(it)
        last_sim = pick[0]
        recent_tw += list(pick[1])
    return out


# ------------------------------------------------------------------ explore / exploit
ROLE_BY_SLOT = {"p": "exploit", "q": "series", "r": "explore", "s": "exploit"}
SERIES_SIMS = ("marble_race", "bomb_tag", "sword_battle", "territory_war", "shrinking_arena", "ring_escape", "floor_dive")   # league-capable sims this file can build (territory_war:
# the planner queues it by hand); n >= 6 so most of the 12-country roster plays each matchday
EXPLOIT_SIMS = ("sword_battle", "shrinking_arena", "bomb_tag", "marble_race", "territory_war",
                "clone_clash", "ring_escape", "law_duel", "floor_dive", "block_war")   # sims this file can re-make
COLOR_PAIRS = [("GREEN", "PURPLE"), ("ORANGE", "CYAN"), ("YELLOW", "PINK"), ("RED", "GREEN"), ("BLUE", "ORANGE"),
               ("PURPLE", "YELLOW"), ("CYAN", "RED"), ("PINK", "LIME")]
EXPLOIT_JOKES = {
    "sword_battle": ["Losing makes you stronger. Like a sequel.", "Getting hit is a strategy now. Allegedly.",
                     "Short sword, big dreams.", "Every hit is a free upgrade. Choose violence.",
                     "The sword grows. The ego grows faster.", "Hit me again, I dare you. - the underdog"],
    "shrinking_arena": ["The ring shrinks. The tension doesn't.", "One exit, zero manners.",
                        "Stay inside. That's the whole rule. Good luck.", "The exit spins. Your pick panics.",
                        "Less ring, more problems.", "Last one inside gets bragging rights. Nothing else."],
    "bomb_tag": ["Hot potato, but the potato is a bomb.", "Sharing is caring. Especially bombs.",
                 "Tag, you're toast.", "Never hold it longer than a second. Life advice."],
    "marble_race": ["The lava does not do participation trophies.", "Run, marble, run.",
                    "Floor is lava. Literally.", "Slow marbles get toasted."],
    "territory_war": ["Grey tiles are the only real estate still affordable.", "Paint fast. Ask questions later.",
                      "Every tile counts. Even the ugly corner ones.", "Interior design, but competitive.",
                      "Somebody always paints themselves into a corner."],
}


# ------------------------------------------------------------------ new formats (2026-12-15)
# Owner 2026-12-15 "最近新しい形式出て無くない？" / "形式は定期的に増やしてや": brand-new arena formats get the explore slot
# first until each has NEW_TRIES Shorts, then performance() decides whether they become exploit formats.
NEW_TRIES = 3
NEW_SIMS = {
    "clone_clash": {
        "titles_c": ["{a} vs {b}: every bounce makes a clone", "1 bounce = 1 clone. {a} or {b}?",
                     "{a} vs {b}: clones pop on contact", "Clone war: {a} vs {b}"],
        "titles_f": ["Every bounce makes a clone. Which flag wins?", "1 bounce = 1 clone. Pick a side",
                     "Clone war: two flags, one arena", "Bounce, clone, pop. Who runs out first?"],
        "jokes": ["Every bounce is a new employee. No interviews.", "Cloning is free. Touching the enemy is not.",
                  "Two balls walk in. Eighty balls argue.", "Math class, but loud.",
                  "Being behind means double clones. Plot armour, basically."],
        "tags": ["clone", "versus", "1v1"],
    },
    "ring_escape": {
        "titles_c": ["{n} colors, 3 rings. First one out wins", "Break out of 3 rings: {n} colors race",
                     "Who escapes the rings first? {n} colors"],
        "titles_f": ["{n} flags, 3 rings. First one out wins", "Break out of 3 rings: {n} flags race",
                     "Who escapes the rings first? {n} flags", "Every hit breaks a brick. Who gets out first?"],
        "jokes": ["The leader breaks the wall. Everyone else says thanks.", "Bricks have feelings. Numbered ones.",
                  "Being last makes you faster. Finally, a perk.", "Three rings. Zero doors. Some assembly required.",
                  "The gap moves. Your pick panics."],
        "tags": ["escape", "ring escape", "race"],
    },
    "law_duel": {   # 2026-12-16: two teams, two growth laws (GROW / SPLIT / BUILD), first to fill the goal % wins
        "titles_c": ["{a} {va}, {b} {vb}. Who fills the arena first?", "{A} vs {B}: which law fills the arena?",
                     "{a} can only {la}. {b} can only {lb}. Who wins?", "{A} or {B}? First to {g}% wins"],
        "titles_f": ["{A} vs {B}: which flag fills the arena first?", "One flag can only {la}, one can only {lb}",
                     "{A} or {B}? First flag to {g}% wins", "Every bounce: {la} or {lb}. Pick a side"],
        "jokes": ["Linear growth walked in confident. Then the maths arrived.", "Bricks don't move. That's the whole plan.",
                  "Exponential growth: slow, slow, slow, everywhere.", "Being behind triples your law. Plot armour.",
                  "Big ball energy versus a hundred tiny opinions.", "Nobody asked the arena if it wanted roommates."],
        "tags": ["law duel", "grow vs split", "versus", "1v1"],
    },
    "floor_dive": {   # 2026-12-17: glass tower, every pane broken = power xM, deep glass thicker, first out wins
        "titles_c": ["{F} glass floors. Every break = power x{m}", "{n} colors vs {F} glass floors: power x{m}",
                     "Power x{m} per floor. Who breaks out first?", "{F} glass floors, {n} colors, 1 way out"],
        "titles_f": ["{n} flags vs {F} glass floors: power x{m}", "{F} glass floors. Every break = power x{m}",
                     "Power x{m} per floor. Which flag breaks out first?", "{F} glass floors, {n} flags, 1 way out"],
        "jokes": ["Glass is just a suggestion with extra steps.", "The last hit takes the bonus. Rude, but legal.",
                  "Deep glass is thick. So is the leader, apparently.", "Somebody did all the work. Somebody else got x{m}.",
                  "Window cleaners hate this one trick.", "Power doubles. Patience does not."],
        "tags": ["glass floors", "power x2", "race"],
    },
    "block_war": {   # 2026-12-19: material teams mine each other's blocks; last place swings a gold pick (CornerClub idea)
        "titles_m": ["Pick a block: {M}?", "{M}: which block takes the map?", "Pick one: {M}?",
                     "4 blocks, 1 map. {M}?", "Which block wins? {M}?", "{M}? Most blocks at the buzzer wins"],
        "jokes": ["Last place gets the golden pickaxe. Being bad has never been this good.",
                  "Two hits per block. Unless you are losing. Then one.",
                  "Every block is somebody's home. Not for long.", "The quake doesn't care who was winning.",
                  "Mining is just stealing with extra steps.", "Somebody's pick is about to get very shiny."],
        "tags": ["pick a block", "block battle", "mining", "territory"],
    },
}
BLOCK_CONDS = [("mega", 20), ("quake", 14), ("quake", 20), ("mega", 14)]   # (final, grid) = the condition (distinct.py)
FLOOR_CONDS = [(2, 8), (10, 6), (2, 10), (10, 8), (2, 6)]   # (mult, floors) = the condition (distinct.py)
LAW_VERB = {"GROW": ("grows", "grow"), "SPLIT": ("splits", "split"), "BUILD": ("builds", "build")}
LAW_PAIRS = [("GROW", "SPLIT"), ("GROW", "BUILD"), ("SPLIT", "BUILD")]


def new_counts():
    out = {}
    for _, it in _items():
        if it.get("sim") in NEW_SIMS:
            out[it["sim"]] = out.get(it["sim"], 0) + 1
    return out


def make_new(item_id, sim, rng, titles, comments, role="explore"):
    """An item of a brand-new format (also used for its exploit re-makes)."""
    cfg = NEW_SIMS[sim]
    seed = rng.randint(1, 99999)
    grp = rng.choice(["colors", "big5", "anglo", "west"]) if sim == "ring_escape" else rng.choice(["colors", "colors", "anglo"])
    n = 2 if sim in ("clone_clash", "law_duel") else rng.choice([4, 5, 6])
    spec = {"seed": seed, "n": n}
    law = {}
    if sim == "floor_dive":   # (mult, floors) not used lately first
        used = [(int(it.get("spec", {}).get("mult", 2)), int(it.get("spec", {}).get("floors", 8)))
                for _, it in _items() if it.get("sim") == "floor_dive"]
        m, F = sorted(FLOOR_CONDS, key=lambda c: (used.count(c), FLOOR_CONDS.index(c)))[0]
        spec.update(mult=m, floors=F, panes=rng.choice([4, 5]) if n <= 5 else 5)
        law = {"m": m, "F": F}
    if sim == "law_duel":   # the pair of laws is the condition (distinct.py); a pair not used lately comes first
        used = [tuple(sorted(it.get("spec", {}).get("laws") or ())) for _, it in _items() if it.get("sim") == "law_duel"]
        pairs = sorted(LAW_PAIRS, key=lambda p: (used.count(tuple(sorted(p))), rng.random()))
        la, lb = pairs[0] if rng.random() < 0.5 else pairs[0][::-1]
        spec.update(laws=[la, lb], goal=0.28)
        law = {"A": la.title(), "B": lb.title(), "la": la.lower(), "lb": lb.lower(), "va": LAW_VERB[la][0],
               "vb": LAW_VERB[lb][0], "g": 28}
    if sim == "block_war":   # teams are materials, not colours or countries (viewers pick a block)
        import block_war
        used = [(it.get("spec", {}).get("final", "mega"), int(it.get("spec", {}).get("grid", 20)))
                for _, it in _items() if it.get("sim") == "block_war"]
        fin, G = sorted(BLOCK_CONDS, key=lambda c: (used.count(c), BLOCK_CONDS.index(c)))[0]
        mats = rng.choice(block_war.SETS)
        spec = {"seed": seed, "n": 4, "participants": "materials", "materials": list(mats), "final": fin, "grid": G}
        M = ", ".join(m.title() for m in mats[:3]) + " or " + mats[3].title()
        opts = [t.format(M=M) for t in cfg["titles_m"] if t.format(M=M) not in titles]
        jokes = [j for j in cfg["jokes"] if j not in comments]
        if not opts or not jokes:
            return None
        title = rng.choice(opts)
        it = {"id": item_id, "sim": sim, "spec": spec, "variant_key": f"{role}:{sim}:{title}",
              "meta": {"title": title, "tags": ["physics", "simulation", "satisfying"] + cfg["tags"],
                       "first_comment": rng.choice(jokes), "thumb_text": "PICK A BLOCK"},
              "labels": {"participants": "materials", "group": "materials", "n": 4, "rule": sim, "league": False,
                         "role": role, "format": sim, "source": "variety.py", "final": fin, "grid": G,
                         "novelty": "new_format" if role == "explore" else "exploit",
                         "hook": "pick_prompt", "ending": "winner+question"},
              "hypothesis": ("新形式 block_war（2026-12-19, CornerClub の PICK A BLOCK 型＝相手の最多再生）: 素材チームを"
                             "選ばせる＋ダメージ数字＋最下位の金ピッケル。初動カーブと stayed を既存形式の中央値と比べる")}
        comments.add(it["meta"]["first_comment"])
        return it
    if grp == "colors":
        if sim in ("clone_clash", "law_duel"):
            a, b = rng.choice(COLOR_PAIRS)
            spec.update(participants="colors", colors=[a, b])
        else:
            spec["participants"] = "colors"
            spec["colors"] = rng.sample(["RED", "ORANGE", "YELLOW", "GREEN", "CYAN", "BLUE", "PURPLE", "PINK"], n)
        pool = cfg["titles_c"]
    else:
        spec["participants"] = "countries"
        spec["countries"] = pick_flags(rng, GROUPS[grp], n)
        spec["n"] = n = len(spec["countries"])
        pool = cfg["titles_f"]
    fmt = {"n": n, "a": (spec.get("colors") or ["", ""])[0], "b": (spec.get("colors") or ["", ""])[-1], **law}
    if "A" in law:
        fmt["a"], fmt["b"] = fmt["a"].title(), fmt["b"].title()
    opts = [t.format(**fmt) for t in pool if t.format(**fmt) not in titles]
    jokes = [j.format(**fmt) if "{" in j else j for j in cfg["jokes"]]
    jokes = [j for j in jokes if j not in comments]
    if not opts or not jokes:
        return None
    title = rng.choice(opts)
    it = {"id": item_id, "sim": sim, "spec": spec, "variant_key": f"{role}:{sim}:{title}",
          "meta": {"title": title, "tags": ["physics", "simulation", "satisfying"] + cfg["tags"],
                   "first_comment": rng.choice(jokes),
                   **({"thumb_text": f"{law['A'].upper()} vs {law['B'].upper()}"} if "A" in law else {}),
                   **({"thumb_text": f"POWER x{law['m']} PER FLOOR"} if "m" in law else {})},
          "labels": {"participants": spec["participants"], "group": grp, "n": n, "rule": sim, "league": False,
                     "role": role, "format": sim, "source": "variety.py",
                     "novelty": "new_format" if role == "explore" else "exploit",
                     "hook": "number_hook+question", "ending": "winner+question",
                     **({"laws": "+".join(spec["laws"])} if "A" in law else {}),
                     **({"mult": law["m"], "floors": law["F"]} if "m" in law else {})},
          "hypothesis": (f"新形式 {sim}（2026-12-15）: 1つの問い＋衝突ごとに動く数字（research 2026-12-14）。"
                         "初動カーブと stayed を既存形式の中央値と比べ、勝てば実績枠へ")}
    comments.add(it["meta"]["first_comment"])
    return it


def performance():
    """Mean views per posted video (>= 12 h old) by sim and by twist: {"sim": {...}, "twist": {...}}."""
    try:
        L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
    except Exception:
        return {"sim": {}, "twist": {}}
    acc = {"sim": {}, "twist": {}}
    for v in L.get("videos", []):
        f = os.path.join(ROOT, "videos", v["id"], "item.json")
        if not os.path.exists(f) or v.get("age_hours", 0) < 12:
            continue
        it = json.load(open(f))
        views = int(v.get("stats", {}).get("viewCount", 0))
        acc["sim"].setdefault(it["sim"], []).append(views)
        tw = it.get("labels", {}).get("twist")
        if tw:
            acc["twist"].setdefault(tw, []).append(views)
    return {k: {x: sum(vs) / len(vs) for x, vs in d.items()} for k, d in acc.items()}


def exploit_sims():
    """Sims we can re-make, best first. Only formats that already have data count as proven."""
    perf = performance()["sim"]
    ranked = sorted((s for s in perf if s in EXPLOIT_SIMS), key=lambda s: -perf[s])
    return ranked or ["sword_battle", "shrinking_arena"]


def make_exploit(item_id, sim, rng, titles, comments, keys=None):
    """A re-make of a proven format without a twist (new participants/question each time)."""
    if sim in NEW_SIMS:
        it = make_new(item_id, sim, rng, titles, comments, role="exploit")
        if it:
            it["hypothesis"] = f"実績枠：再生が良かった新形式 {sim} の作り直し"
        return it
    seed = rng.randint(1, 99999)
    if sim == "shrinking_arena":
        import variants
        keys = keys if keys is not None else used()[0]
        pool = [c for c in variants.candidates() if f"{c[1] or c[0]}:{c[4]['key']}" not in keys
                and (c[0] == "colors" or c[1] is None or str(c[1]).startswith("random"))]   # no region names in titles (entries loop)
        rng.shuffle(pool)
        it = next((variants.make_item(item_id, *c, seed=seed) for c in pool
                   if variants.TITLES[c[4]["key"]].format(who=c[3]) not in titles), None)
        if it is None:
            return None
    elif sim == "sword_battle":
        pairs = [p for p in COLOR_PAIRS if f"{p[0]} vs {p[1]}: every hit grows the sword" not in titles]
        if pairs and rng.random() < 0.6:     # colour duels were our best sword video (2026-12-08p)
            a, b = rng.choice(pairs)
            spec = {"seed": seed, "participants": "colors", "colors": [a, b], "n": 2, "damage": None,
                    "growth": 1.12, "target_seconds": 18}
            title, grp = f"{a} vs {b}: every hit grows the sword", "colors"
        else:
            keys = pick_flags(rng, GROUPS["big5"], 4)
            spec = {"seed": seed, "participants": "countries", "countries": keys, "n": 4}
            from countries import names, pretty
            title = ", ".join(pretty(names()[k]) for k in keys[:3]) + f" or {pretty(names()[keys[3]])}? Swords grow"
            grp = "big5"
        it = {"id": item_id, "sim": sim, "spec": spec, "variant_key": f"exploit:{sim}:{title}",
              "meta": {"title": title, "tags": ["physics", "simulation", "satisfying", "sword battle", "battle"]},
              "labels": {"participants": spec["participants"], "group": grp, "n": spec["n"], "rule": sim,
                         "rule_detail": "growth x1.12", "hook": "who_wins+sword_rule", "ending": "winner+question"}}
    elif sim == "territory_war":   # best v24h so far (10q, 13q); 2026-12-15 format-fatigue swaps go here first
        grp = rng.choice(["colors", "big5", "anglo", "west"])
        n = rng.choice([6, 8])
        spec = {"seed": seed, "n": n}
        if grp == "colors":
            spec["participants"] = "colors"
        else:
            spec["participants"] = "countries"
            spec["countries"] = pick_flags(rng, GROUPS[grp], n)
            spec["n"] = n = len(spec["countries"])
        who = "colors" if grp == "colors" else "flags"
        opts = [f"{n} {who}, one map. Least land is OUT", f"Paint the map: {n} {who}, 1 winner",
                f"{n} {who} fight for every tile", f"Steal their tiles: {n} {who}, one map",
                f"Who paints the most? {n} {who}", f"{n} {who}. The map shrinks every round"]
        opts = [t for t in opts if t not in titles]
        if not opts:
            return None
        title = rng.choice(opts)
        it = {"id": item_id, "sim": sim, "spec": spec, "variant_key": f"exploit:{sim}:{title}",
              "meta": {"title": title, "tags": ["physics", "simulation", "satisfying", "paint the map", "map"]},
              "labels": {"participants": spec["participants"], "group": grp, "n": n, "rule": sim,
                         "league": False, "hook": "burst_start+question", "ending": "winner+question"}}
    else:   # bomb_tag / marble_race once they have proven themselves
        grp = rng.choice(["big5", "west", "colors"])
        spec = {"seed": seed, "n": 6 if sim == "bomb_tag" else 8}
        if grp == "colors":
            spec["participants"] = "colors"
        else:
            spec["participants"] = "countries"
            spec["countries"] = pick_flags(rng, GROUPS[grp], spec["n"])
            spec["n"] = len(spec["countries"])
        if sim == "marble_race":
            spec["target_seconds"] = 20
        base = {"bomb_tag": "Don't hold the bomb", "marble_race": "Outrun the lava"}[sim]
        title = f"{base}: {spec['n']} {'colors' if grp == 'colors' else 'flags'}, 1 survivor"
        it = {"id": item_id, "sim": sim, "spec": spec, "variant_key": f"exploit:{sim}:{title}",
              "meta": {"title": title, "tags": ["physics", "simulation", "satisfying"] + FORMATS[sim][4]},
              "labels": {"participants": spec["participants"], "group": grp, "n": spec["n"], "rule": sim}}
    if it["meta"]["title"] in titles:
        return None
    jokes = [j for j in EXPLOIT_JOKES[sim] if j not in comments]
    if not jokes:
        return None
    it["meta"]["first_comment"] = rng.choice(jokes)
    comments.add(it["meta"]["first_comment"])
    it["labels"].update({"role": "exploit", "format": sim, "source": "variety.py", "novelty": "exploit"})
    it["hypothesis"] = f"実績枠：これまで再生が良かった {sim} の作り直し（参加者・問いを変える）。冒険枠との差を labels.role で比較"
    return it


def posted_or_queued_twists():
    return {it.get("labels", {}).get("twist") for _, it in _items() if it.get("labels", {}).get("twist")}


def league_sims_recent():
    """League formats, oldest first -> most recent last (posted, then queued)."""
    out = []
    for base in ("videos", "queue"):
        for f in sorted(glob.glob(os.path.join(ROOT, base, "*", "item.json"))):
            try:
                it = json.load(open(f))
            except Exception:
                continue
            if it.get("spec", {}).get("league"):
                out.append(it["sim"])
    return out


def _tired():
    """Formats resting after repeated stalls (early.fatigued, 2026-12-15)."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import early
        return set(early.fatigued())
    except Exception:  # noqa: BLE001
        return set()


LEAGUE_EXTRA = ("territory_war", "shrinking_arena", "ring_escape", "floor_dive")   # league via _leagueify (2026-12-15: more
# formats in the series slot, so the matchday is not always bomb/marble -> "また来た")


def _leagueify(it):
    """A stand-alone exploit/new item -> a league matchday (produce picks the countries + matchday number)."""
    sp = it["spec"]
    sp["league"] = True
    sp["participants"] = "countries"
    sp.pop("countries", None), sp.pop("colors", None)
    n0 = int(sp.get("n") or 8)
    sp["n"] = max(6, n0)
    t = it["meta"]["title"].split(" · Matchday")[0]
    if n0 != sp["n"]:
        t = re.sub(rf"\b{n0} (flags|colors|countries)\b", rf"{sp['n']} \1", t)
    for a, b in (("colors", "flags"), ("Colors", "Flags")):
        t = t.replace(a, b)
    it["meta"]["title"] = t + " · Matchday {md}"
    it["variant_key"] = "league:" + it.get("variant_key", t)
    it["labels"].update({"league": True, "participants": "countries", "group": "league_roster", "n": sp["n"],
                         "cta": "league_table"})
    return it


def make_series(iid, rng, last_sim, state, recent, before=None):
    """One league matchday: the league format used longest ago (never the previous item's or the previous
    matchday's format), with a fresh twist when one is left."""
    keys, titles, comments = state
    last_league = recent[-1] if recent else None
    order = sorted(SERIES_SIMS, key=lambda s_: (max([i for i, x in enumerate(recent) if x == s_], default=-1),
                                                rng.random()))
    order = [s_ for s_ in order if s_ not in _tired()] or order   # formats resting after stalls
    tries = [s_ for s_ in order if s_ not in (last_sim, last_league)] + \
        [s_ for s_ in order if s_ != last_sim and s_ == last_league]   # relax "not the previous matchday's" last
    if before is not None:   # formats that keep the spacing rule (distinct R1/R3) first
        import distinct
        tries = sorted(tries, key=lambda s_: not distinct.format_ok(s_, before))
    for sim in tries:
        if sim in LEAGUE_EXTRA:
            it = make_exploit(iid, sim, rng, titles, comments, keys)
            if it is None or it["meta"]["title"].split(" · ")[0] + " · Matchday {md}" in titles:
                continue
            it = _leagueify(it)
            if before is not None and distinct.problems({**it, "id": iid}, before):
                continue
            it["labels"]["role"] = "series"
            it["hypothesis"] = "シリーズ枠（リーグ第N節）。形式を広げて『また来た』を減らす（2026-12-15）"
            return it
        pool = [c for c in candidates() if c[0] == sim and c[2] == "league" and c[3] >= 6 and key_of(*c) not in keys]
        rng.shuffle(pool)
        it = None
        for c in pool:
            it = make_item(iid, *c, rng, set(comments))
            if it["meta"]["title"] not in titles and (before is None or not distinct.problems(it, before)):
                break
            it = None
        if it is None:
            continue
        comments.add(it["meta"]["first_comment"])
        it["labels"]["role"] = "series"
        it["hypothesis"] = ("シリーズ枠（ワールドリーグ第N節、形式は毎回ローテーション）。単発と比べて subs_per_1k と"
                            "完走率が上がるか（labels.league / role=series）")
        return it
    return None


def _exploit_twist(iid, sim, rng, titles, comments, keys):
    """Proven format + a condition it has not had recently (owner 2026-12-15: no "slightly different" re-makes)."""
    if sim not in FORMATS:
        return None
    pool = [c for c in candidates() if c[0] == sim and c[2] != "league" and key_of(*c) not in keys]
    if not pool:
        return None
    it = make_item(iid, *rng.choice(pool), rng, comments)
    if it["meta"]["title"] in titles:
        return None
    it["labels"].update({"role": "exploit", "novelty": "exploit+new_condition"})
    it["hypothesis"] = f"実績枠：再生が良かった {sim} に、最近使っていない条件（{it['labels']['twist']}）を付けた作り直し"
    return it


# Marble race course families (sims/marble_race.py LAYOUTS; owner 2026-12-15 "コースを変えたら全然別のもの"). Read as
# text-free constants here (no pymunk in light jobs); keep in sync with LAYOUT_KEYS.
MARBLE_LAYOUTS = ["arcade", "chutes", "classic", "factory", "hammers", "pinball", "press", "seesaw", "windmill"]


def add_layout(it, before, rng):
    """Every marble race gets the course family used longest ago (never the last marble race's)."""
    if it.get("sim") != "marble_race" or (it.get("spec") or {}).get("layout"):
        return it
    seen = [((b.get("spec") or {}).get("layout") or "classic") for b in before if b.get("sim") == "marble_race"]
    last = {k: max([i for i, x in enumerate(seen) if x == k], default=-1) for k in MARBLE_LAYOUTS}
    lay = min(MARBLE_LAYOUTS, key=lambda k: (last[k], rng.random()))
    it["spec"]["layout"] = lay
    it.setdefault("labels", {})["layout"] = lay
    return it


def plan_days(ids, seed=None, last_sim=None, check=True):
    """ids lettered by slot: p = exploit (best proven format), q = series (league matchday), r = explore,
    s = exploit (4/day trial, pipeline/slot_trial.py). check: every item must pass pipeline/distinct.py (R1 other
    format than the previous video, R2 conditions not seen in that format recently; owner 2026-12-15)."""
    rng = random.Random(seed if seed is not None else dt.date.today().toordinal())
    keys, titles, comments = used()
    out = []
    tired = _tired()
    best = [s_ for s_ in exploit_sims() if s_ not in tired] or exploit_sims()
    recent = league_sims_recent()
    hist, tl_ = [], None
    if check and ids:
        import distinct
        tl_ = distinct.timeline()

    def before(iid):   # what a viewer sees before this slot: posted + scheduled + what we planned so far
        return distinct.before_slot(iid, out, tl=tl_) if check else []

    def one(iid, role, attempt, titles, comments):
        it = None
        if role == "series":
            it = make_series(iid, rng, last_sim, (keys, titles, comments), recent, before(iid) if check else None)
        if role == "exploit":
            # alternate between the top proven formats, never the same format twice in a row; from the 3rd
            # attempt on, the proven format gets a condition it has not had recently
            pool_ = best[:3] if attempt < 2 else \
                best + [s_ for s_ in EXPLOIT_SIMS if s_ not in best and s_ not in tired]   # spacing rule blocks the top 3
            if check:
                import distinct
                ok_ = [s_ for s_ in pool_ if distinct.format_ok(s_, before(iid))]   # incl. the soft spread rule
                pool_ = ok_ or pool_
            for sim in sorted(pool_, key=lambda s: (s == last_sim, rng.random())):
                if sim != last_sim:
                    it = (make_exploit(iid, sim, rng, titles, comments, keys) if attempt < 3 else
                          _exploit_twist(iid, sim, rng, titles, comments, keys))
                    if it:
                        break
        if it is None and role == "explore" and attempt < 3:   # brand-new formats first, until each has NEW_TRIES Shorts
            cnt = new_counts()
            for x in out:
                cnt[x["sim"]] = cnt.get(x["sim"], 0) + (x["sim"] in NEW_SIMS)
            if check:
                import distinct
            for sim in sorted((s_ for s_ in NEW_SIMS if cnt.get(s_, 0) < NEW_TRIES and s_ != last_sim
                               and s_ not in tired and (not check or distinct.format_ok(s_, before(iid)))),
                              key=lambda s_: (cnt.get(s_, 0), rng.random())):
                it = make_new(iid, sim, rng, titles, comments)
                if it:
                    break
        if it is None:   # explore (or no exploit possible): a twist never posted/queued before, if any is left
            new_tw = posted_or_queued_twists()
            new_tw |= {x["labels"].get("twist") for x in out}
            got = plan([iid], seed=rng.randint(0, 10**6), last_sim=last_sim, prefer_new=new_tw,
                       state=(keys, titles, comments), league=False,   # matchdays come only from the series slot
                       before=before(iid) if check else None)
            it = got[0] if got else None
            if it:
                it["labels"]["role"] = "explore"
        return it

    for k, iid in enumerate(ids):
        role = ROLE_BY_SLOT.get(iid[10:], "exploit")
        it = None
        for attempt in range(12 if check else 1):
            t_, c_ = set(titles), set(comments)
            cand = one(iid, role, attempt, t_, c_)
            if cand is None:
                continue
            add_layout(cand, before(iid) if check else out, rng)
            if check:
                import distinct
                cand.setdefault("id", iid)
                if distinct.problems(cand, before(iid)):
                    continue
            it = cand
            comments |= c_
            break
        if it is None:
            break
        if role == "series":
            recent.append(it["sim"])
        titles.add(it["meta"]["title"])
        keys.add(it["variant_key"])
        out.append(it)
        last_sim = it["sim"]
    return out


def last_queued():
    ids = sorted(os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(ROOT, "queue", "*", "item.json")))
    shorts = [i for i in ids if not i.endswith("l")]
    if not shorts:
        return None, None
    it = json.load(open(os.path.join(ROOT, "queue", shorts[-1], "item.json")))
    return shorts[-1], it["sim"]


def next_ids(k, per_day=3, after=None):
    """Ids after `after` (e.g. 2026-12-16p), per_day slots a day lettered p, q, r, s."""
    letters = "pqrs"[:per_day]
    if after:
        d, s = dt.date.fromisoformat(after[:10]), after[10:]
        pos = letters.index(s) if s in letters else per_day - 1
    else:
        d, pos = dt.date.today(), per_day - 1
    out = []
    while len(out) < k:
        pos += 1
        if pos >= per_day:
            d, pos = d + dt.timedelta(days=1), 0
        out.append(f"{d.isoformat()}{letters[pos]}")
    return out


def fill(ids, seed=None, write=True):
    last_id, last_sim = last_queued()
    items = plan_days(ids, seed, last_sim)
    if write:
        for it in items:
            d = os.path.join(ROOT, "queue", it["id"])
            os.makedirs(d, exist_ok=True)
            json.dump(it, open(os.path.join(d, "item.json"), "w"), indent=1, ensure_ascii=False)
    return [it["id"] for it in items]


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    k = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 6
    import slot_trial
    per_day = int(os.environ.get("PA_SHORTS_PER_DAY", str(slot_trial.per_day())))
    last_id, last_sim = last_queued()
    ids = next_ids(k, per_day, last_id)
    if "--dry" in sys.argv:
        for it in plan_days(ids, None, last_sim):
            print(it["id"], it["labels"].get("role"), it["sim"], it["variant_key"], "|", it["meta"]["title"], "|", it["meta"]["first_comment"])
    else:
        print(fill(ids))
