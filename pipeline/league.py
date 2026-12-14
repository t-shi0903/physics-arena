"""Physics Arena World League (owner-approved 2026-12-07): a fixed roster of target-market countries; each league
Short is one matchday in any format, awards points, and ends with a ~2 s standings card (movers highlighted).

Queue item: spec {"league": true, "n": 6, ...}  (countries are picked at POST time: fewest matches played first)
and optionally "{md}" in meta.title (replaced by the matchday number at post time).
produce.py: prepare_spec() before render -> finish() after the gates pass -> save() only after a successful upload.
Standings: league/standings.json.
"""
import copy
import json
import math
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sims"))
PATH = os.path.join(ROOT, "league", "standings.json")

# 12 mostly high-RPM target-market countries, no look-alike pair (flags.SIMILAR) so any subset is valid.
ROSTER = ["US", "GB", "DE", "FR", "SE", "NO", "FI", "DK", "AT", "BE", "PL", "IE"]
POINTS = [10, 6, 4, 2, 1]          # place 1..5; everyone else 0
SEASON_MATCHDAYS = 20
NATIVE = {"territory_war", "bomb_tag"}   # sims that draw "MATCHDAY N" themselves
CARD_SECONDS = 2.2
CARD_SECONDS_SHORT = 1.6   # outro_ab "short" arm (2026-12-14): rows still move and settle, the table stays ~0.7 s


def empty():
    return {"season": 1, "matchday": 0, "table": {k: {"pts": 0, "played": 0, "wins": 0} for k in ROSTER},
            "history": []}


def replay(videos_dir=None):
    """Standings rebuilt from what viewers actually saw: every uploaded league video's result.json
    (render.league.gained), in matchday order. One video per matchday (the earliest; a withdrawn duplicate is
    moved out of videos/). This is the source of truth; league/standings.json is a readable copy."""
    import glob
    vd = videos_dir or os.path.join(ROOT, "videos")
    eps = {}
    for f in glob.glob(os.path.join(vd, "*", "result.json")):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        lg = (r.get("render") or {}).get("league")
        if not lg or "youtube" not in r:
            continue
        md = int(lg["matchday"])
        if md in eps and eps[md]["posted_at"] <= r["posted_at"]:
            print(f"league: duplicate matchday {md} in {r['id']} (kept {eps[md]['id']})", file=sys.stderr)
            continue
        eps[md] = {"id": r["id"], "posted_at": r["posted_at"], "gained": lg["gained"]}
    st = empty()
    for md in sorted(eps):
        g = eps[md]["gained"]
        top = max(g.values()) if g else 0
        for k, p in g.items():
            row = st["table"].setdefault(k, {"pts": 0, "played": 0, "wins": 0})
            row["pts"] += p
            row["played"] += 1
            row["wins"] += int(p == top and p == POINTS[0])
        st["matchday"] = md
        st["history"].append({"matchday": md, "video": eps[md]["id"],
                              "ranking": sorted(g, key=lambda k: -g[k]), "points": g})
    return st


def check(st):
    """Problems that would make the series inconsistent (empty list = OK)."""
    probs = []
    mds = [h["matchday"] for h in st["history"]]
    if mds != list(range(1, len(mds) + 1)):
        probs.append(f"matchdays not 1..N without gaps/duplicates: {mds}")
    if st["matchday"] != len(mds):
        probs.append(f"matchday {st['matchday']} != episodes {len(mds)}")
    for k, row in st["table"].items():
        pts = sum(h["points"].get(k, 0) for h in st["history"])
        played = sum(k in h["points"] for h in st["history"])
        if (pts, played) != (row["pts"], row["played"]):
            probs.append(f"{k}: table {row['pts']} pts/{row['played']} played != history {pts}/{played}")
    for h in st["history"]:
        if sorted(h["points"].values(), reverse=True)[:len(POINTS)] != POINTS[:min(len(POINTS), len(h["points"]))]:
            probs.append(f"matchday {h['matchday']}: points {h['points']} are not {POINTS}")
    return probs


def load():
    """Current standings = replay of posted league videos (falls back to the saved file if videos/ has none)."""
    st = replay()
    if st["matchday"] == 0 and os.path.exists(PATH):
        return json.load(open(PATH))
    return st


def save(st):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    json.dump(st, open(PATH, "w"), indent=1)


def order(table):
    """Table order: points, then wins, then fewer games played, then name (stable, deterministic)."""
    return sorted(table, key=lambda k: (-table[k]["pts"], -table[k]["wins"], table[k]["played"], k))


def pick(st, n, seed=0):
    """Countries for the next matchday: those with the fewest matches first (ties shuffled by seed)."""
    import numpy as np
    rng = np.random.default_rng(seed + 1000 * st["matchday"])
    keys = list(rng.permutation(ROSTER))
    keys.sort(key=lambda k: st["table"][k]["played"])
    return [str(k) for k in keys[:n]]


def prepare_spec(item, spec):
    """Inject matchday number and participants into a league item's spec (before prepare/render)."""
    st = load()
    md = st["matchday"] + 1
    spec = dict(spec)
    spec["matchday"] = md
    spec["participants"] = "countries"
    if not spec.get("countries"):
        spec["countries"] = pick(st, spec.get("n", 6), spec.get("seed", 0))
    if item["sim"] == "sword_battle":   # keep the big "WHO WINS?" hook; the matchday goes in the sub line
        spec["hook_sub"] = f"Matchday {md} · " + spec.get("hook_sub", "Hits make your sword longer")
    elif item["sim"] not in NATIVE:      # marble_race: big "OUTRUN THE LAVA!" + this as the sub line
        spec.setdefault("hook_text", f"MATCHDAY {md}")
    spec.setdefault("cta_text", "SUBSCRIBE to see who tops the table")
    return spec, md


def ranking_from_info(info):
    names = info.get("participants", [])
    if info.get("ranking"):
        r = list(info["ranking"])
    elif info.get("finish_order"):
        r = list(info["finish_order"])
        out = info.get("out_order") or info.get("elimination_order") or info.get("ko_order") or []
        r += [n for n in reversed(out) if n not in r]   # last one out = best of the rest
    else:
        out = info.get("elimination_order") or info.get("ko_order") or []
        r = ([info["winner"]] if info.get("winner") else []) + [n for n in reversed(out) if n != info.get("winner")]
    r += [n for n in names if n not in r]
    return r


def apply(st, ranking_names, md):
    from flags import FLAGS
    by_name = {FLAGS[k]["name"]: k for k in ROSTER}
    new = copy.deepcopy(st)
    gained = {}
    for i, nm in enumerate(ranking_names):
        k = by_name.get(nm)
        if not k:
            continue
        p = POINTS[i] if i < len(POINTS) else 0
        row = new["table"][k]
        row["pts"] += p
        row["played"] += 1
        row["wins"] += int(i == 0)
        gained[k] = p
    new["matchday"] = md
    new["history"].append({"matchday": md, "ranking": [by_name.get(n, n) for n in ranking_names], "points": gained})
    if md != st["matchday"] + 1:
        raise ValueError(f"league: matchday {md} does not follow {st['matchday']}")
    return new, gained


# ------------------------------------------------------------------ standings card
def _card_frames(prev, new, gained, md, path, secs=CARD_SECONDS):
    import cairo
    import engine as E
    from flags import FLAGS, draw_flag
    W, H, FPS = E.W, E.H, E.FPS
    old_pos = {k: i for i, k in enumerate(order(prev["table"]))}
    new_ord = order(new["table"])
    new_pos = {k: i for i, k in enumerate(new_ord)}
    leader_changed = order(prev["table"])[0] != new_ord[0] and prev["matchday"] > 0
    vw = E.VideoWriter(path)
    ctx = vw.ctx
    nfr = int(secs * FPS)
    top, rh, x0, x1 = 300, 86, 70, 930
    for f in range(nfr):
        t = f / FPS
        ctx.set_source_rgb(*E.BG)
        ctx.paint()
        g = cairo.LinearGradient(0, 0, 0, H)
        g.add_color_stop_rgba(0, 0.10, 0.16, 0.35, 0.9)
        g.add_color_stop_rgba(1, 0.02, 0.03, 0.06, 0.0)
        ctx.set_source(g)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()
        a_in = min(1.0, t / 0.15)
        E.text(ctx, "WORLD LEAGUE", W / 2, 165, 74, (1, 0.85, 0.25), alpha=a_in)
        nxt = "SEASON FINALE NEXT" if md >= SEASON_MATCHDAYS else f"MATCHDAY {md + 1} TOMORROW"
        E.text(ctx, f"AFTER MATCHDAY {md}  ·  {nxt}", W / 2, 232, 38, (0.85, 0.9, 1), bold=False, alpha=a_in)
        # rows slide from the old position to the new one between 0.25 s and 0.85 s
        u = min(1.0, max(0.0, (t - 0.25) / 0.6))
        u = u * u * (3 - 2 * u)
        for k in sorted(new_ord, key=lambda k: abs(new_pos[k] - old_pos[k])):   # movers drawn last (on top)
            pos = old_pos[k] + (new_pos[k] - old_pos[k]) * u
            y = top + pos * rh
            moved = new_pos[k] - old_pos[k]
            played = k in gained
            pulse = 0.5 + 0.5 * math.sin(t * 10)
            if new_pos[k] == 0 and u >= 1:
                ctx.set_source_rgba(1, 0.8, 0.2, 0.25 + 0.15 * pulse)
            elif played and gained[k] > 0:
                ctx.set_source_rgba(0.2, 0.9, 0.45, 0.16)
            else:
                ctx.set_source_rgba(1, 1, 1, 0.06)
            ctx.rectangle(x0, y, x1 - x0, rh - 10)
            ctx.fill()
            row = new["table"][k] if u >= 0.5 else prev["table"][k]
            E.text(ctx, str(new_pos[k] + 1 if u >= 0.5 else old_pos[k] + 1), x0 + 40, y + 54, 40, (0.8, 0.85, 1))
            draw_flag(ctx, k, x0 + 85, y + 14, 90, 48)
            E.text(ctx, FLAGS[k]["name"], x0 + 195, y + 54, 40, (1, 1, 1), anchor="l")
            if played and t > 0.25:
                gp = gained[k]
                col = (0.3, 1, 0.5) if gp > 0 else (0.6, 0.6, 0.7)
                E.text(ctx, f"+{gp}", x1 - 230, y + 54, 38, col, alpha=min(1, (t - 0.25) / 0.2))
            if u >= 1 and moved and prev["matchday"] > 0:   # no arrows vs. the empty pre-season table
                col = (0.3, 1, 0.5) if moved < 0 else (1, 0.35, 0.35)
                E.text(ctx, ("▲" if moved < 0 else "▼") + str(abs(moved)), x1 - 140, y + 52, 32, col)
            E.text(ctx, f"{row['pts']}", x1 - 45, y + 55, 44, (1, 0.9, 0.4))
        if leader_changed and u >= 1:
            E.text(ctx, "NEW LEADER!", W / 2, top + 12 * rh + 60, 64, (1, 0.85, 0.25), alpha=0.6 + 0.4 * pulse)
        elif u >= 1 and prev["matchday"] > 0:   # open loop for the next episode (series research 2026-12-09)
            E.text(ctx, f"CAN ANYONE CATCH {FLAGS[new_ord[0]]['name']}?", W / 2, top + 12 * rh + 60, 50,
                   (1, 0.85, 0.25), alpha=0.75 + 0.25 * pulse)
        # (owner 2026-12-14: LIKE / SUBSCRIBE now come right after the match, centred on a mosaic; the table follows)
        vw.write(snapshot_key="card" if f == min(int(1.6 * FPS), nfr - 2) else None)
    au = E.Audio(secs + 0.5)
    for j in range(12):                                     # quick rising tick while the rows move
        au.add(0.25 + 0.05 * j, E.tone(600 + 60 * j, 0.05, 0.12, 40))
    for j, nn in enumerate([67, 72, 76]):
        au.add(0.9 + 0.08 * j, E.tone(E.midi(nn), 0.8, 0.22, 4))
    wav = path + ".wav"
    au.save(wav)
    vw.finish(wav)
    snap = vw.snapshots.get("card")
    if snap is not None:
        snap.write_to_png(path + ".png")
    return path


def append_card(video, prev, new, gained, md, secs=CARD_SECONDS):
    card = video + ".card.mp4"
    _card_frames(prev, new, gained, md, card, secs)
    tmp = video + ".league.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-i", card, "-filter_complex",
                    "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "44100", tmp], check=True)
    os.replace(tmp, video)
    os.remove(card)
    return card + ".png"


def finish(item, info, mp4, md):
    """After the gates pass: compute new standings, append the card. Returns the new standings (not saved)."""
    st = load()
    ranking = ranking_from_info(info)
    new, gained = apply(st, ranking, md)
    secs = CARD_SECONDS_SHORT if (info.get("spec") or item.get("spec") or {}).get("outro") == "short" else CARD_SECONDS
    png = append_card(mp4, st, new, gained, md, secs)
    info["duration"] = round(info["duration"] + secs, 2)
    info["league"] = {"matchday": md, "gained": gained, "card": png,
                      "table": [[k, new["table"][k]["pts"]] for k in order(new["table"])],
                      "table_before": ([[k, st["table"][k]["pts"]] for k in order(st["table"])]
                                       if st["matchday"] > 0 else [])}
    return new


def episode_video(md):
    """YouTube video id of matchday md (as posted), or None."""
    for h in replay()["history"]:
        if h["matchday"] == md:
            try:
                return json.load(open(os.path.join(ROOT, "videos", h["video"], "result.json")))["youtube"]["video_id"]
            except Exception:
                return None
    return None


def description_lines(info):
    """Standings lines for the description (league items)."""
    lg = (info or {}).get("league")
    if not lg:
        return []
    import countries
    out = [f"🏆 Physics Arena World League, Matchday {lg['matchday']} of {SEASON_MATCHDAYS}. "
           f"Points: {'/'.join(map(str, POINTS))} for places 1-{len(POINTS)}. The new table is at the end of the video."]
    prev = episode_video(lg["matchday"] - 1) if lg["matchday"] > 1 else None
    if prev:   # series navigation (owner 2026-12-09): previous episode + the whole season in order
        out.append(f"⏮ Previous: Matchday {lg['matchday'] - 1} → https://youtube.com/shorts/{prev}")
    if lg.get("playlist"):
        out.append(f"📺 Every matchday in order: https://www.youtube.com/playlist?list={lg['playlist']}")
    if lg.get("table_before"):   # the table going INTO this matchday (no spoiler of today's result)
        out.append(f"Table before Matchday {lg['matchday']}:")
        for i, (k, p) in enumerate(lg["table_before"]):
            out.append(f"{i + 1}. {countries.emoji(k)} {countries.pretty(countries.names()[k])} {p} pt{'s' if p != 1 else ''}")
    return out


if __name__ == "__main__":   # preview: python pipeline/league.py out.mp4  (card only, fake result)
    st = load()
    rk = [__import__("flags").FLAGS[k]["name"] for k in pick(st, 6)]
    new, gained = apply(st, rk, st["matchday"] + 1)
    _card_frames(st, new, gained, st["matchday"] + 1, sys.argv[1])
