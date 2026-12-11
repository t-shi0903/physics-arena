"""Posting-frequency trials (owner 2026-12-11: chose "4 Shorts/day for 1 week" on the schedule card).

Why (ANALYSIS.md 2026-12-11): every Short so far stops at ~1,000-1,400 views whatever the posting hour, and going
from 2 to 3 a day did not lower views per Short, so total views grow with the number of Shorts. A 4th daily slot is
tried for a week, with automatic stops:
  - YouTube answers uploadLimitExceeded (channel daily cap)            -> trial ends at once
  - median views of trial Shorts that are >= 24 h old (n >= 5) < MIN_MEDIAN -> trial ends (cannibalisation)
  - the end date passes                                                 -> trial ends; the planner decides from the
    data whether to extend (edit TRIAL["until"]) or stay at 3/day.
When a trial ends, queued items with the trial letter ("s") move to queue_hold/ so the p/q/r rhythm (one league
matchday a day) stays intact. State: queue/slot_trial.json (committed by produce.yml).
"""
import datetime as dt
import glob
import json
import os
import shutil
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "queue", "slot_trial.json")
# 05:47 UTC = 00:47 ET / 14:47 JST / 06:47 CET. Posting hour showed no effect on views (all hours ~1,200), so the
# slot just fills the largest gap between 00:47 and 10:47.
TRIAL = {"slot": (5, 47), "since": "2026-12-11", "until": "2026-12-17", "letter": "s"}
MIN_MEDIAN = 1000
MIN_N = 5


def state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {}


def active(d):
    """Is the trial slot open on date d?"""
    s = state()
    if s.get("ended"):
        return d.isoformat() < s["ended"][:10] and d.isoformat() >= TRIAL["since"]
    return TRIAL["since"] <= d.isoformat() <= TRIAL["until"]


def extra_slots(d):
    return [TRIAL["slot"]] if active(d) else []


def per_day(d=None):
    return 4 if active(d or dt.datetime.now(dt.timezone.utc).date()) else 3


def end(reason, now=None):
    """Stop the trial (slots from now on are not filled) and park queued trial items."""
    if state().get("ended"):
        return
    now = now or dt.datetime.now(dt.timezone.utc)
    moved = []
    for d in sorted(glob.glob(os.path.join(ROOT, "queue", f"*{TRIAL['letter']}"))):
        iid = os.path.basename(d)
        if os.path.isfile(os.path.join(d, "item.json")) and len(iid) == 11:
            dst = os.path.join(ROOT, "queue_hold", iid)
            if not os.path.exists(dst):
                shutil.move(d, dst)
                moved.append(iid)
    json.dump({"ended": now.isoformat(), "reason": reason, "parked": moved}, open(STATE, "w"), indent=1)
    print("4/day trial ended:", reason, "| parked:", moved)


def trial_views(latest=None):
    """Views of Shorts published since the trial started that are >= 24 h old."""
    f = os.path.join(ROOT, "results", "latest.json")
    if latest is None:
        if not os.path.exists(f):
            return []
        latest = json.load(open(f))
    out = []
    for v in latest.get("videos", []):
        if v["id"].endswith("l") or v["posted_at"][:10] < TRIAL["since"] or v.get("age_hours", 0) < 24:
            continue
        out.append(int(v["stats"]["viewCount"]))
    return out


def check(now=None):
    """Called by every produce run: end the trial when a stop rule fires."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if state().get("ended"):
        return
    if now.date().isoformat() > TRIAL["until"]:
        end(f"trial period over ({TRIAL['since']}..{TRIAL['until']}); planner decides from the data", now)
        return
    views = trial_views()
    if len(views) >= MIN_N and statistics.median(views) < MIN_MEDIAN:
        end(f"median views of {len(views)} trial-period Shorts = {statistics.median(views):.0f} < {MIN_MEDIAN}", now)


if __name__ == "__main__":
    v = trial_views()
    print("trial:", TRIAL, "state:", state(), "| per_day today:", per_day())
    print("trial-period Shorts >= 24 h:", len(v), "median:", statistics.median(v) if v else None)
