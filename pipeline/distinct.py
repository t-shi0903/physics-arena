"""Every video must be clearly different (owner 2026-12-15, both channels):
"毎回何かは違うようにしてな。ちょっと違う動画はいらん。違う形式か、条件を変えて結果がおもろくなるか"

A video counts as different only by what changes the RESULT on screen, never by colours, countries, n, seed,
start style, title or palette. Two checks, over the channel's posting order (public + scheduled + queued Shorts):

  R1  the previous video has a different format.                (lab: a different experiment, e.g. softness->gravity)
  R2  no video of the same format in the last WINDOW Shorts had the same conditions
      (cond(): twists, ring rule, duel vs free-for-all, lab stage).  A plain re-make of a recent video fails.
  R3  (2D, owner 2026-12-15 "また来た") spacing: the format is not in the 2 videos before the previous one either
      (>= 3 other videos in between) and appears at most SPREAD_MAX times in the last SPREAD_N Shorts (~3 days).

Used by variety.plan_days (2D queue fill), lab3dgen.top_up (lab queue fill), produce.py (gate before rendering:
an offending 2D Short is re-planned in the same slot) and the planner:

    python pipeline/distinct.py            # audit this channel's scheduled + queued Shorts
    python pipeline/distinct.py --fix      # re-plan offending QUEUED 2D items (scheduled ones: triggers/withdraw.txt)
    PA_DATA=channels/lab python pipeline/distinct.py
"""
import datetime as dt
import glob
import json
import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get("PA_DATA") or os.path.dirname(HERE))
WINDOW = {"2d": 12, "lab": 18}     # ~4 days at 3/day (2D: 7 formats); lab: 6 days (~18 experiment x stage pairs)
FAMILY = {"survival_ring": "shrinking_arena"}
GAP = 3                  # R3: the format must not be in the last 3 videos (R1 covers the previous one)
SPREAD_N, SPREAD_MAX = 9, 2   # R3: at most 2 of the last 9 Shorts + this one -> never 3 of one format in ~3 days
SLOT_H = {"p": -6.2167, "q": 0.7833, "s": 5.7833, "r": 10.7833}   # 2D id letter -> UTC hours from the id date


def _bucket(v, base):
    if v is None:
        return "base"
    v = float(v)
    if v == 0:
        return "zero"
    r = v / base
    return "low" if r < 0.75 else "high" if r > 1.33 else "base"


def fmt(item):
    """What R1 compares: the format (lab: the swept experiment)."""
    sim = FAMILY.get(item.get("sim"), item.get("sim"))
    if sim == "lab3d":
        return "lab3d:" + str(item.get("spec", {}).get("exp"))
    return sim


def cond(item):
    """What R2 compares: the conditions that change how the video plays out (frozenset of tokens)."""
    s = item.get("spec", {}) or {}
    sim = FAMILY.get(item.get("sim"), item.get("sim"))
    t = {"tw:" + x for x in (s.get("twists") or [])}
    if sim == "lab3d":
        t.add("stage:" + str(s.get("obstacle")))       # shape (cube/ball) and palette do not count
    elif sim == "shrinking_arena":
        t |= {f"exits:{s.get('exits', 1)}", "g:" + _bucket(s.get("gravity", 650), 650),
              "spin:" + _bucket(s.get("spin_deg_per_s", 55), 55), "speed:" + _bucket(s.get("speed_start", 920), 920)}
    elif sim == "sword_battle":
        t.add("duel" if (s.get("n") or 2) == 2 else "ffa")
        t.add("grow:" + _bucket(float(s.get("growth") or 1.12) - 1, 0.12))     # x1.25 per hit = a different fight
        if "damage" in s and s.get("damage") is None:
            t.add("no_damage")
    elif sim in ("territory_war", "ring_escape", "clone_clash", "bomb_tag"):
        for k, base in (("cut_every", 2.7), ("speed", None)):
            if s.get(k) is not None and base:
                t.add(f"{k}:" + _bucket(s[k], base))
    elif sim == "floor_dive":   # power multiplier per break and tower height change the race (2026-12-17)
        t |= {f"mult:{int(s.get('mult', 2))}", f"floors:{int(s.get('floors', 8))}"}
    elif sim == "block_war":   # the finale (MEGA pick / QUAKE) and block size change the game; materials do not
        t |= {"final:" + str(s.get("final", "mega")), f"grid:{int(s.get('grid', 20))}"}
    elif sim == "law_duel":
        t.add("laws:" + "+".join(sorted(s.get("laws") or ["GROW", "SPLIT"])))   # which pair of laws; sides/goal do not count
    elif sim == "marble_race":
        t.add("layout:" + str(s.get("layout") or "classic"))   # course family (2026-12-15); colour theme alone doesn't count
        for k in ("stages", "sections"):
            if s.get(k):
                t.add(f"{k}:" + json.dumps(s[k], sort_keys=True)[:60])
    return frozenset(t)


def format_ok(sim, before):
    """True when a video of format `sim` placed after `before` passes R1 + R3 (planners try these formats first)."""
    probe = {"sim": sim, "spec": {}}
    return not any(p.startswith(("R1", "R3")) for p in problems(probe, before, soft=True))


def same(a, b):
    """Equal conditions, or one twist set inside the other with the rest equal (VORTEX after GIANT+VORTEX is only
    'slightly different'). A plain video is not 'inside' a twisted one."""
    if a == b:
        return True
    ta, tb = {x for x in a if x.startswith("tw:")}, {x for x in b if x.startswith("tw:")}
    return bool(ta and tb) and (ta <= tb or tb <= ta) and (a - ta) == (b - tb)


def describe(item):
    c = sorted(cond(item))
    return f"{fmt(item)}[{', '.join(c) or 'plain'}]"


def _is_short(iid, item):
    return not (item.get("format") == "long" or str(item.get("sim", "")).endswith("_long") or iid.endswith("L")
                or "-spare" in iid)


def _slot_time(iid):
    try:
        d = dt.datetime.fromisoformat(iid[:10]).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None
    return d + dt.timedelta(hours=SLOT_H.get(iid[10:11], 12.0))


def timeline(root=None):
    """[(id, item, where)] of this channel's Shorts in posting order; where = public/scheduled/queued."""
    root = root or ROOT
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for f in glob.glob(os.path.join(root, "videos", "*", "item.json")):
        d = os.path.dirname(f)
        iid = os.path.basename(d)
        try:
            item = json.load(open(f))
            r = json.load(open(os.path.join(d, "result.json")))
            at = dt.datetime.fromisoformat(r["posted_at"].replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            continue
        if _is_short(iid, item):
            out.append((at, iid, item, "public" if at <= now else "scheduled"))
    last = max([x[0] for x in out], default=now)
    q = []
    for f in glob.glob(os.path.join(root, "queue", "*", "item.json")):
        iid = os.path.basename(os.path.dirname(f))
        try:
            item = json.load(open(f))
        except Exception:  # noqa: BLE001
            continue
        if _is_short(iid, item):
            q.append(iid)
    lab = any(x.endswith("l") for x in q) or os.path.basename(root) == "lab"
    for k, iid in enumerate(sorted(q, key=lambda i: (i if lab else (_slot_time(i) or now).isoformat()))):
        at = (None if lab else _slot_time(iid)) or last + dt.timedelta(minutes=k + 1)   # 2D: its real slot
        out.append((at, iid,
                    json.load(open(os.path.join(root, "queue", iid, "item.json"))), "queued"))
    out.sort(key=lambda x: x[0])
    return [(iid, item, where) for _, iid, item, where in out]


def _retired():
    try:
        sys.path.insert(0, HERE)
        import variety
        return variety.RETIRED
    except Exception:  # noqa: BLE001
        return set()


def problems(item, before, window=None, soft=False):
    """Reasons this item breaks R1/R2/R3/R4 given the Shorts before it (oldest first). [] = OK.
    soft=True adds the R3 spread check (planners prefer it; the produce gate does not block on it: with 7 formats,
    two of them resting after stalls, it is not always possible)."""
    if not before:
        return []
    w = window or WINDOW["lab" if fmt(item).startswith("lab3d") else "2d"]
    out = []
    prev = before[-1]
    if fmt(prev) == fmt(item):
        out.append(f"R1 same format as the previous video {prev.get('id')} ({fmt(item)})")
    if not fmt(item).startswith("lab3d"):
        tws = (item.get("spec") or {}).get("twists") or []
        if len(tws) > 1:   # owner 2026-12-15: stacked gimmicks were unreadable -> one simple add-on rule per video
            out.append(f"R4 {len(tws)} twists stacked ({'+'.join(tws)}): one simple rule per video")
        gone = [t for t in tws if t in _retired()]
        if gone:           # owner 2026-12-16: effects you cannot read on one watch are dropped (engine.RETIRED_TWISTS)
            out.append(f"R5 retired twist {'+'.join(gone)}: unreadable on one watch")
        for k, b in enumerate(reversed(before[-GAP:-1]), 2):
            if fmt(b) == fmt(item):
                out.append(f"R3 same format {k} videos ago ({b.get('id')}, {fmt(item)}): 'また来た'")
                break
        cnt = sum(fmt(b) == fmt(item) for b in before[-SPREAD_N:])
        if cnt >= SPREAD_MAX and soft:
            out.append(f"R3 {fmt(item)} already {cnt}x in the last {SPREAD_N} Shorts")
    c = cond(item)
    for b in reversed(before[-w:]):
        if FAMILY.get(b.get("sim"), b.get("sim")) == FAMILY.get(item.get("sim"), item.get("sim")) and same(cond(b), c) \
                and (not fmt(item).startswith("lab3d") or fmt(b) == fmt(item)):
            out.append(f"R2 same conditions as {b.get('id')} ({describe(b)}) within the last {w}")
            break
    return out


def history_before(iid, root=None, tl=None):
    """Items posted/scheduled/queued before iid (iid itself excluded; queued items after it ignored)."""
    tl = tl if tl is not None else timeline(root)
    ids = [x[0] for x in tl]
    if iid in ids:
        return [x[1] for x in tl[:ids.index(iid)]]
    st = _slot_time(iid)
    return [x[1] for x in tl if x[0] != iid and (st is None or x[2] != "queued" or (_slot_time(x[0]) or st) < st)]


def before_slot(iid, extra=(), root=None, tl=None):
    """Planner view: posted + scheduled Shorts and the `extra` items being planned (dicts with "id"), in slot order,
    that come before iid's slot. (history_before() misses scheduled uploads that sit between two queued ids.)"""
    tl = tl if tl is not None else timeline(root)
    st = _slot_time(iid)
    rows = [(_slot_time(i) or st, i, it) for i, it, where in tl if where != "queued"]
    rows += [(_slot_time(it["id"]) or st, it["id"], it) for it in extra]
    rows = [r for r in rows if st is None or r[0] < st]
    rows.sort(key=lambda r: (r[0], r[1]))
    for _, i, it in rows:
        it.setdefault("id", i)
    return [it for _, _, it in rows]


def next_after(iid, root=None, tl=None):
    tl = tl if tl is not None else timeline(root)
    ids = [x[0] for x in tl]
    return tl[ids.index(iid) + 1][1] if iid in ids and ids.index(iid) + 1 < len(tl) else None


def audit(root=None):
    tl = timeline(root)
    rows = []
    for k, (iid, item, where) in enumerate(tl):
        if where == "public":
            continue
        item.setdefault("id", iid)
        before = [x[1] for x in tl[:k]]
        for b, (bid, _, _) in zip(before, tl[:k]):
            b.setdefault("id", bid)
        hard = problems(item, before)
        rows.append((iid, where, describe(item), hard + [w + " (soft)" for w in problems(item, before, soft=True)
                                                         if w not in hard]))
    return rows


# ------------------------------------------------------------------ fixing (2D)
RING_TITLES = {"classic": "One exit, one shrinking ring, {n} {who}", "two_exits": "Two exits, one ring, {n} {who}",
               "three_low_g": "Low gravity, three exits, {n} {who}", "heavy": "Heavy gravity ring: {n} {who}",
               "fast_spin": "The exit spins fast. {n} {who}, one ring", "zero_g": "Zero gravity ring: {n} {who}"}


def recondition(item, before, nxt=None):
    """Same format, a condition it has not had lately (keeps the slot's format rotation and league numbering):
    shrinking_arena -> another ring rule (variants.RULES), twist formats -> another twist. None if nothing fits."""
    import copy
    import random
    sys.path.insert(0, HERE)
    sim = FAMILY.get(item.get("sim"), item.get("sim"))
    if before and fmt(before[-1]) == fmt(item) or nxt and fmt(nxt) == fmt(item) \
            or any(p.startswith("R3") for p in problems(item, before)):
        return None                       # R1/R3 need another format anyway
    rng = random.Random(zlib.crc32(item["id"].encode()))
    lab = item.get("labels") or {}
    league = bool(item.get("spec", {}).get("league"))
    if sim == "shrinking_arena":
        import variants
        rules = list(variants.RULES)
        rng.shuffle(rules)
        for r in rules:
            new = copy.deepcopy(item)
            sp = new["spec"]
            sp.update(exits=r["exits"], gravity=r["gravity"], spin_deg_per_s=r["spin_deg_per_s"])
            sp.pop("speed_start", None), sp.pop("speed_end", None)
            if r["gravity"] == 0:
                sp["speed_start"], sp["speed_end"] = 700, 850
            if problems(new, before):
                continue
            n = sp.get("n") or len(sp.get("countries") or []) or 8
            who = "colors" if sp.get("participants") == "colors" else "flags"
            new["meta"]["title"] = RING_TITLES[r["key"]].format(n=n, who=who) + (" · Matchday {md}" if league else "")
            new["labels"]["rule_detail"] = r["label"]
            new["variant_key"] = f"distinct:{sim}:{r['key']}:{item['id']}"
            return new
        return None
    import variety
    if sim not in variety.FORMATS:
        return None
    grp = "league" if league else (lab.get("group") if lab.get("group") in variety.GROUPS else "colors")
    n = item.get("spec", {}).get("n") or variety.FORMATS[sim][1][0]
    keys, titles, comments = variety.used()
    combos = [c[1] for c in variety.candidates() if c[0] == sim]
    rng.shuffle(combos)
    for tw in dict.fromkeys(combos):
        new = variety.make_item(item["id"], sim, tw, grp, n, rng, set(comments))
        new["id"] = item["id"]
        if problems(new, before) or new["meta"]["title"] in titles:
            continue
        return new
    return None


def replan(item, root=None, tries=20):
    """A new item for the same id/slot/role that passes R1/R2 against what comes before AND keeps R1 with the next
    one. 2D only (lab items are fixed at queue time by lab3dgen.top_up; their renders take ~35 min)."""
    import random
    sys.path.insert(0, HERE)
    import variety
    iid = item["id"]
    tl = timeline(root)
    before = history_before(iid, tl=tl)
    nxt = next_after(iid, tl=tl)
    lab = item.get("labels") or {}
    last_sim = before[-1].get("sim") if before else None
    keep = {k: lab[k] for k in ("role", "trial", "cta") if k in lab}
    why = "distinct: " + "; ".join(problems(item, before))
    try:
        sys.path.insert(0, HERE)
        import early
        tired = set(early.fatigued())
    except Exception:  # noqa: BLE001
        tired = set()
    if FAMILY.get(item.get("sim"), item.get("sim")) not in tired:
        new = recondition(item, before, nxt)
        if new:
            new["labels"].update(keep)
            new["labels"]["rerolled"] = why + " -> same format, new condition"
            return new
    ok = []
    for k in range(tries):
        got = variety.plan_days([iid], seed=zlib.crc32(f"{iid}:{k}".encode()), last_sim=last_sim)
        if not got and k >= tries // 2:   # role-specific maker gave up: any never-used twist item, same role
            got = variety.plan([iid], seed=k, last_sim=last_sim, league=bool(item.get("spec", {}).get("league")))
        if not got:
            continue
        new = got[0]
        new.setdefault("id", iid)
        if problems(new, before) or (nxt and fmt(nxt) == fmt(new)) or \
                any(p.startswith("R3") for p in problems(nxt, before + [new]) if nxt) or FAMILY.get(new.get("sim")) in tired \
                or new.get("sim") in tired:
            continue
        if bool(new.get("spec", {}).get("league")) != bool(item.get("spec", {}).get("league")):
            continue   # a matchday stays a matchday (league numbering), a stand-alone stays stand-alone
        ok.append(new)
        if len(ok) >= 6:
            break
    if not ok:
        return None
    recent = [fmt(b) for b in before[-WINDOW["2d"]:]]
    new = min(ok, key=lambda x: (recent.count(fmt(x)), ok.index(x)))   # the format seen least lately
    new["labels"].update(keep)
    new["labels"]["rerolled"] = why
    return new


def enforce(item, write_path=None, root=None):
    """produce.py gate: (item, note). Re-plans a 2D Short that breaks R1/R2; lab items are only reported."""
    item.setdefault("id", os.path.basename(os.path.dirname(write_path)) if write_path else item.get("id"))
    if item.get("format") == "long" or fmt(item).startswith("lab3d"):
        return item, None
    why = problems(item, history_before(item["id"], root))
    if not why or item["id"] in _allow(root):
        return item, None
    new = replan(item, root)
    if not new:
        return item, "distinct: no replacement found (" + "; ".join(why) + ")"
    if write_path:
        json.dump(new, open(write_path, "w"), indent=1, ensure_ascii=False)
    return new, f"{describe(item)} -> {describe(new)}: " + "; ".join(why)


def _allow(root=None):
    """ids the planner explicitly allowed (queue/<id>/item.json labels.distinct_ok = reason)."""
    out = set()
    for f in glob.glob(os.path.join(root or ROOT, "queue", "*", "item.json")):
        try:
            if json.load(open(f)).get("labels", {}).get("distinct_ok"):
                out.add(os.path.basename(os.path.dirname(f)))
        except Exception:  # noqa: BLE001
            pass
    return out


if __name__ == "__main__":
    fix = "--fix" in sys.argv
    bad = 0
    for iid, where, desc, why in audit():
        print(f"{'NG' if why else 'ok'}  {iid:13s} {where:9s} {desc}" + ("".join("\n      - " + w for w in why)))
        if any("(soft)" not in w for w in why) and fix and where == "queued" and not desc.startswith("lab3d"):
            f = os.path.join(ROOT, "queue", iid, "item.json")
            item = json.load(open(f))
            item["id"] = iid
            new, note = enforce(item, f)
            print("      FIX:", note)
        bad += any("(soft)" not in w for w in why)
    print(f"{bad} item(s) break the 'clearly different' rule")
