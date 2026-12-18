"""Ending / ranking check for every Short (owner 2026-12-18, after Ring Escape MD12 and the Floor Dive sample:
"終わるタイミングおかしい。初めて脱落で終わってる。順位とかわからんのに順位表が動いてる。こういうのは自動でチェックしてほしい").

Two things a viewer must be able to follow, checked from the render info of ANY format before posting
(produce.gate, prerender) and auditable over posted videos (`python pipeline/endcheck.py`):

E1  Places the viewer saw.  Every place the video (and the league table) ranks must have been decided ON SCREEN:
    a finish / an escape into a numbered slot, an elimination, or a live order with numbers (territory %).
    A sim reports `places_visible` (how many places, from 1st down, a viewer saw being decided; "the one left
    inside is LAST" counts). Elimination formats are derived from ko/elimination/out orders. A sim that reports
    nothing is rejected, so every new format has to say how its ranking is shown.
      - league matchday: places_visible >= every place that scores points (league.POINTS) -> the standings card
        only moves by places the viewer saw;
      - stand-alone with 3+ participants: at least the podium (3) - a race must not end at the first one out.
E2  Ending timing.  When a sim reports `decided_t` (the moment the last place was decided), the picture must end
    shortly after it: the decisive moment is the last thing that happens (no dead tail > OUTRO_MAX s), every
    reported place time is <= decided_t, and the winner is not decided long before the end of the race while the
    rest stays undecided (that is E1).
"""
import glob
import json
import os
import sys

OUTRO_MAX = 5.0      # s from the last decided place to the end of the video (WINS + LIKE/SUBSCRIBE ~2.2-3 s)
PODIUM = 3


def _points():
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import league
        return list(league.POINTS)
    except Exception:  # noqa: BLE001
        return [10, 6, 4, 2, 1]


def places_visible(info):
    """How many places (from 1st down) a viewer saw being decided, or None when the sim does not say."""
    n = len(info.get("participants") or [])
    if info.get("places_visible") is not None:
        return int(info["places_visible"])
    fin = info.get("finish_order") or []
    out = info.get("out_order") or info.get("elimination_order") or info.get("ko_order") or []
    if fin or out:
        seen = len(fin) + len([x for x in out if x not in fin])
        return n if seen >= n - 1 else len(fin)   # eliminations decide the bottom places, finishes the top
    return None


def problems(spec, info, fmt="short"):
    """[] when the ending and ranking are readable, else human-readable reasons (produce.gate rejects)."""
    if fmt != "short":
        return []
    n = len(info.get("participants") or [])
    if n < 3:        # 1v1 / two teams: one result, nothing to rank
        return []
    out = []
    vis = places_visible(info)
    league = bool(spec.get("league") or spec.get("matchday"))
    if vis is None:
        out.append("endcheck E1: the sim does not report how its ranking is shown (places_visible / finish or "
                   "elimination order); add places_visible to render()'s info")
    else:
        scoring = len([p for p in _points()[:n] if p > 0])
        need = min(n, scoring) if league else min(n, PODIUM)
        if vis < need:
            what = "the league table gives points for" if league else "a race should decide at least"
            out.append(f"endcheck E1: only {vis} place(s) were decided on screen but {what} {need} "
                       f"(viewers can't see the ranking; e.g. the video ends at the first one out)")
    dt = info.get("decided_t")
    if dt is not None:
        dur = float(info.get("duration") or 0) - float((info.get("cold_open") or {}).get("seconds", 0) or 0)
        tail = dur - float(dt)
        if tail > OUTRO_MAX:
            out.append(f"endcheck E2: {tail:.1f} s of video after the last place was decided (max {OUTRO_MAX})")
        if tail < 0.8:
            out.append(f"endcheck E2: the video ends {tail:.1f} s after the result (cut off, no win moment)")
        late = [t for t in info.get("place_times") or [] if t > float(dt) + 1e-6]
        if late:
            out.append(f"endcheck E2: places decided after the end moment: {late}")
    return out


def audit(paths=None):
    """Posted / rendered videos that would fail today (for the planner and for this thread's report)."""
    rows = []
    for f in sorted(paths or glob.glob("videos/*/result.json")):
        try:
            r = json.load(open(f))
        except (OSError, ValueError):
            continue
        info = r.get("render") or {}
        if not info.get("participants"):
            continue
        fmt = "long" if "_long" in str(info.get("spec", {}).get("sim", "")) else "short"
        try:
            item = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
            fmt = item.get("format", "short")
            sim = item.get("sim")
        except (OSError, ValueError):
            sim = "?"
        p = problems(info.get("spec") or {}, info, fmt)
        if p:
            rows.append((os.path.basename(os.path.dirname(f)), sim, p))
    return rows


if __name__ == "__main__":
    bad = audit(sys.argv[1:] or None)
    for vid, sim, p in bad:
        print(f"{vid} {sim}:")
        for x in p:
            print("   ", x)
    print(f"{len(bad)} video(s) with an unreadable ending/ranking")
