"""Builds the description/hashtags/first comment for a video from its item (format-aware).
Best practices (see ENGAGEMENT.md): first line = question/hook with keywords; short rule explanation;
specific subscribe reason; 3–5 relevant hashtags at the end (first 3 show above the title)."""

import countries

FORMAT = {
    "shrinking_arena": {
        "phrase": "shrinking-ring battle royale",
        "rule": "The ring shrinks and the exits spin. The last one inside wins.",
        "tags": ["#physics", "#simulation", "#battleroyale", "#satisfying", "#shorts"],
        "series": "Ring Survival",
    },
    "sword_battle": {
        "phrase": "sword battle",
        "rule": "Every ball carries a spinning sword. Getting hit hurts, but it makes your sword longer, so comebacks happen. Last one standing wins.",
        "tags": ["#physics", "#simulation", "#swordbattle", "#satisfying", "#shorts"],
        "series": "Sword Battles",
    },
    "marble_race": {
        "phrase": "marble race",
        "rule": "Marbles race down a neon course while the lava chases them. Touch the lava and you are OUT. Gates, boost pads and bumpers keep it close, and up to twice a race a lava blast gives last place one 2nd chance (same rule for everyone, once per marble). First across the line wins.",
        "tags": ["#physics", "#marblerace", "#simulation", "#satisfying", "#shorts"],
        "series": "Marble Races",
    },
    "territory_war": {
        "phrase": "paint-the-map battle",
        "rule": "Each ball paints the map: hitting another team's tile bounces it back and steals the tile. Every few seconds the team with the least area is out. Last two play a final; more land at the buzzer wins.",
        "tags": ["#physics", "#simulation", "#paintthemap", "#satisfying", "#shorts"],
        "series": "Paint the Map",
    },
    "bomb_tag": {
        "phrase": "bomb tag battle",
        "rule": "One ball carries a lit bomb and passes it on by touching someone. When the fuse runs out, the carrier is out and the ring gets smaller. Last one standing wins.",
        "tags": ["#physics", "#simulation", "#hotpotato", "#satisfying", "#shorts"],
        "series": "Bomb Tag",
    },
}
FORMAT["clone_clash"] = {   # new format 2026-12-15
    "phrase": "clone war",
    "rule": "Two sides start with one ball each. Every wall bounce makes a clone; when two different sides touch, both pop. The side that falls behind clones twice as fast. Near the end the cloning fades out and the arena closes in. The side that still has balls wins.",
    "tags": ["#physics", "#simulation", "#clonewar", "#satisfying", "#shorts"],
    "series": "Clone War",
}
FORMAT["ring_escape"] = {   # new format 2026-12-15
    "phrase": "ring escape race",
    "rule": "Balls start inside three spinning rings of numbered bricks. Every hit takes one off a brick; at 0 it breaks and leaves a gap for everyone. The further behind a ball is, the faster it flies. First one out of all three rings wins.",
    "tags": ["#physics", "#simulation", "#ringescape", "#satisfying", "#shorts"],
    "series": "Ring Escape",
}
FORMAT["law_duel"] = {   # new format 2026-12-16
    "phrase": "law duel",
    "rule": "Two sides, two different rules. Every bounce, GROW makes that ball bigger, SPLIT adds a new ball, BUILD lays a brick that stays. The side that falls behind gets a boost (its rule works three times). The first side to cover the goal share of the arena wins.",
    "tags": ["#physics", "#simulation", "#growvssplit", "#satisfying", "#shorts"],
    "series": "Law Duel",
}
FORMAT["floor_dive"] = {   # new format 2026-12-17
    "phrase": "glass floor dive",
    "rule": "Balls start at the top of a glass tower. Every hit takes the ball's power off the glass pane it lands on; the ball that breaks a pane doubles its power (or x10) and drops through, anyone else on it drops too with no bonus. Deeper glass is thicker, so the leader stalls and the pack catches up. First ball through the gold bottom floor wins.",
    "tags": ["#physics", "#simulation", "#glassfloors", "#satisfying", "#shorts"],
    "series": "Floor Dive",
}
FORMAT["block_war"] = {   # new format 2026-12-19
    "phrase": "block battle",
    "rule": "Four blocks, four corners of the map. Every cube swings a pickaxe at the other teams' blocks: two hits break a block and it becomes yours. The team in last place gets a golden pickaxe that breaks a block in one hit. In the final seconds the picks get stronger (MEGA PICK) or the edge of the map crumbles away (QUAKE). Most blocks at the buzzer wins.",
    "tags": ["#physics", "#simulation", "#pickablock", "#satisfying", "#shorts"],
    "series": "Block War",
}
FORMAT["tournament_long"] = {
    "phrase": "knockout physics tournament",
    "rule": "Every match is a brand-new physics simulation (sword duels and marble races), best of 3, so any match can turn around.",
    "tags": ["#physics", "#simulation", "#tournament", "#satisfying", "#countries"],
    "series": "Physics Tournaments",
}
FORMAT["grand_prix_long"] = {
    "phrase": "physics grand prix",
    "rule": "All 16 countries play every event (escape ring, bomb tag, paint the map, sword royale), each on a new stage. Points add up, the bottom of the table is cut after each phase, later events are worth double and triple, and the final four start again from zero.",
    "tags": ["#physics", "#simulation", "#grandprix", "#satisfying", "#countries"],
    "series": "Physics Grand Prix",
}
FORMAT["survival_ring"] = FORMAT["shrinking_arena"]
FORMAT["lab3d"] = {   # 3D physics lab pilot (owner OK 2026-12-14): one parameter swept 0 % -> 100 %
    "phrase": "3D physics experiment",
    "rule": "One thing changes from 0% to 100% and everything else stays the same, so you see exactly what it does.",
    "tags": ["#physics", "#simulation", "#satisfying", "#3d", "#shorts"],
    "series": "Physics Lab 3D",
}
FORMAT["lab3d_long"] = dict(FORMAT["lab3d"], tags=["#physics", "#simulation", "#satisfying", "#3d", "#blender"],
                            series="Full-Length 3D Experiments")
DEFAULT = {"phrase": "physics battle", "rule": "A real physics simulation.",
           "tags": ["#physics", "#simulation", "#satisfying", "#shorts"], "series": "Physics Battles"}
DESC_VERSION = "v2"  # labels.desc: v1 = generic pick line; v2 = names in line 1, flag line, request line


def info(item):
    return FORMAT.get(item["sim"], DEFAULT)


def _join(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _who(item, render):
    """Participants as searchable text ("USA vs UK", "Italy, Denmark, UK and Colombia", "20 countries")
    plus an optional flag line for bigger country lineups."""
    spec, render = item["spec"], render or {}
    is_c = spec.get("participants") == "countries" or bool(spec.get("countries"))
    names = [n.upper() for n in (render.get("participants") or [])]
    if not names and spec.get("countries"):
        names = [countries.names().get(c, c) for c in spec["countries"]]
    if not names and spec.get("colors"):
        names = [c.upper() for c in spec["colors"]]
    n = len(names) or spec.get("n") or item.get("labels", {}).get("n") or 0
    mat = spec.get("participants") == "materials"   # block_war (2026-12-19): teams are blocks, not colours
    noun = "country" if is_c else ("block" if mat else "color")
    plural = "countries" if is_c else ("blocks" if mat else "colors")
    shown = [countries.pretty(x) if is_c else x.title() for x in names]
    if len(shown) == 2:
        who = f"{shown[0]} vs {shown[1]}"
    elif 2 < len(shown) <= 4:
        who = _join(shown)
    else:
        who = f"{n} {plural}" if n else plural.title()
    flag_line = ""
    if is_c and len(names) > 4:
        flag_line = "🌍 In this one: " + ", ".join(
            f"{countries.emoji(countries.code_of(x))} {countries.pretty(x)}".strip() for x in names)
    return who, noun, flag_line


# ---- Shorts -> long-form funnel (owner 2026-12-07: automatic, no manual steps) ----
# The API cannot set a Short's "related video", so every Short links the newest long video in line 3 of its
# description and in its first comment; when a new long video posts, produce.py rewrites recent Shorts' lines.
PROMO_PREFIX = "🏆 Full"   # matches the old "🏆 Full tournament" lines too, so they get replaced


def _now_iso():
    import datetime as dt
    return dt.datetime.now(dt.timezone.utc).isoformat()


def latest_long(root=None):
    """Newest posted long-form video: {"video_id", "title", "minutes"} or None (read from videos/*)."""
    import glob
    import json
    import os
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    best = None
    for f in glob.glob(os.path.join(root, "videos", "*", "item.json")):
        try:
            it = json.load(open(f))
            if it.get("format") != "long":
                continue
            r = json.load(open(os.path.join(os.path.dirname(f), "result.json")))
            vid = r.get("youtube", {}).get("video_id")
            if vid and r["posted_at"] <= _now_iso() and (best is None or r["posted_at"] > best["posted_at"]):
                best = {"video_id": vid, "title": it["meta"]["title"], "posted_at": r["posted_at"],
                        "minutes": max(1, round(r.get("render", {}).get("duration", 600) / 60))}
        except Exception:
            continue
    return best


def promo_line(lv):
    # the title says what it is (a tournament, a grand prix...); "every match" was wrong for the grand prix
    return f"{PROMO_PREFIX} video ({lv['minutes']} min): {lv['title']} https://youtu.be/{lv['video_id']}"


def with_promo(desc, lv):
    """Put the current promo line at line 3 of a Short's description (replacing an older one)."""
    lines = [x for x in desc.split("\n") if not x.startswith(PROMO_PREFIX)]
    if lv:
        lines.insert(min(2, len(lines)), promo_line(lv))
    return "\n".join(lines)


def fmt_ts(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def description(item, render=None):
    """render = the sim's render info (has the real participant list); optional."""
    if item["meta"].get("description_locked"):
        return item["meta"]["description"]
    f = info(item)
    if item.get("sim") in ("lab3d", "lab3d_long"):
        return lab_description(item, f, render)
    who, noun, flag_line = _who(item, render)
    long_form = item.get("format") == "long"
    lines = [
        f"{who} in a {f['phrase']}. Which {noun} wins? Pick yours before the start!",
        f"{f['rule']} Every frame is computed by real physics code. Nothing is scripted or edited.",
    ]
    if flag_line and not long_form:
        lines.append(flag_line)
    if (render or {}).get("league"):
        import league
        lines += [""] + league.description_lines(render)
    ch = (render or {}).get("chapters") or []
    if long_form and len(ch) >= 3 and ch[0][0] == 0:   # YouTube chapters: 0:00 first, >= 3 entries
        lines += [""] + [f"{fmt_ts(t)} {c}" for t, c in ch]
    lines += [
        "",
        ("🔔 Subscribe to follow the league: a new matchday every day, the table updates every time."
         if (render or {}).get("league") else
         "🔔 Subscribe for a new physics battle every day: countries, colors, swords and races."),
        (__import__("entries").JOIN_LINE if item.get("labels", {}).get("cta") == "join" else
         f"💬 Comment your {noun} and I'll reply with where it finished."),
        "🧪 Want a matchup? Comment it. Viewer requests become future videos.",
        f"▶️ More like this: the {series(item)} playlist on the channel.",
        SISTER["main"],
        "",
        " ".join([t for t in f["tags"] if not (long_form and t == "#shorts")][:5]),
    ]
    out = "\n".join(lines)
    if not long_form:
        out = with_promo(out, latest_long())
    prev = [x for x in out.split("\n") if x.startswith("⏮")]
    if prev:   # series: previous episode first, so it shows without expanding (owner 2026-12-10)
        out = "\n".join(prev + [x for x in out.split("\n") if not x.startswith("⏮")])
    return out


# Sister channels link each other (2026-12-15): the same machine runs both; a viewer who likes one may like the other.
SISTER = {"lab": "⚔️ Physics battles between countries: @PhysicsArenaShorts",
          "main": "🧪 3D physics experiments (0% vs 100%): @physicslab3dshorts"}


def lab_description(item, f, render=None):
    m = item["meta"]
    if item.get("format") == "long":   # 16:9 compilation (sims/lab3d_long.py): chapters = one per experiment
        ch = (render or {}).get("chapters") or []
        lines = [m.get("lead") or f"{m['title']}.",
                 "Every experiment is freshly simulated with real physics code and rendered in 3D. Nothing is keyframed.",
                 ""]
        if len(ch) >= 3 and ch[0][0] == 0:
            lines += [f"{fmt_ts(t)} {c}" for t, c in ch] + [""]
        lines += ["🔔 Subscribe: a new 3D physics experiment every day.",
                  "🧪 Which one was the most satisfying? Comment it, and what we should test next.",
                  SISTER["lab"], "", " ".join(f["tags"][:5])]
        return "\n".join(lines)
    lines = [
        m.get("lead") or f"{m['title']}: what changes between 0% and 100%? Watch until the last one.",
        f"{f['rule']} Every frame is computed by real physics code and rendered in 3D. Nothing is keyframed.",
        "",
        "🔔 Subscribe for a new physics experiment every day.",
        "🧪 What should we test next? Comment an object, a setting or a crazy value. Good ideas get simulated.",
        f"▶️ More experiments: the {f['series']} playlist on the channel.",
        SISTER["lab"],
        "",
        " ".join(f["tags"][:5]),
    ]
    return with_promo("\n".join(lines), latest_long())


FALLBACK_COMMENTS = [   # short + witty (owner 2026-12-08); planner's meta.first_comment usually replaces these
    "Pick your {noun} now. No switching after the start 👀",
    "{names}... who's your pick? I'll report its fate.",
    "Even I didn't know who'd win until it rendered 😄 Your {noun}?",
    "Comment your {noun}. I'll reply with the verdict ⚖️",
    "Did your {noun} survive? If not, demand a rematch 😤",
    "What fights next? Best idea gets simulated 🧪",
]


def first_comment(item):
    """Planner's hand-written comment (or a fallback) + for Shorts a link to the newest long video."""
    text = _first_comment(item)
    lv = latest_long() if item.get("format") != "long" else None
    if lv:
        text += f"\n\n🏆 Want more? {lv['title']} ({lv['minutes']} min): https://youtu.be/{lv['video_id']}"
    return text


def _first_comment(item):
    """Planner writes a unique, personal `meta.first_comment` per item; this is only the fallback."""
    if item["meta"].get("first_comment"):
        return item["meta"]["first_comment"]
    spec = item["spec"]
    noun = "country" if spec.get("participants") == "countries" or spec.get("countries") else "color"
    names = spec.get("countries") or []
    names = ", ".join(names[:4]) if names else "So many picks"
    k = sum(map(ord, item["id"])) % len(FALLBACK_COMMENTS)
    return FALLBACK_COMMENTS[k].format(noun=noun, names=names)


def series(item):
    if item.get("spec", {}).get("league"):
        return "World League"
    return info(item)["series"]
