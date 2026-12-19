"""Produce and post the next queued video.

Queue item: queue/<id>/item.json
  {
    "id": "2026-12-07a",
    "sim": "shrinking_arena",
    "spec": {...},                 # passed to sims/<sim>.py
    "meta": {"title": ..., "description": ..., "tags": [...]},
    "labels": {...},               # experiment labels (see EXPERIMENTS.md)
    "hypothesis": "..."
  }

Steps: render -> physics/quality gate -> upload (YouTube, Instagram when configured)
-> move to videos/<id>/ with result.json. A failing gate moves the item to queue_rejected/.
"""
import datetime as dt
import importlib
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sims"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

LIMITS = {"short": (12, 59), "long": (480, 1500)}  # seconds


def next_item(kind="short", slot=None):
    """Oldest queued item of this kind ("short" or "long"). Long items post in their own slot (see LONG_SLOT_UTC).
    3D lab Shorts (sims/lab3d.py) are rendered ahead by render3d.yml (pipeline/render3d.py): one whose render is not
    ready yet returns "WAIT" while its slot is more than render3d.WAIT_HOURS away; closer than that the slot goes to
    the next item so posting never stops (the 3D item keeps its place for the following slot)."""
    qdir = os.path.join(ROOT, "queue")
    if not os.path.isdir(qdir):
        return None
    import render3d
    for d in sorted(os.listdir(qdir)):
        f = os.path.join(qdir, d, "item.json")
        if not os.path.isfile(f) or os.path.exists(os.path.join(qdir, d, "render_error.json")):
            continue
        it = json.load(open(f))
        if (it.get("format") == "long") != (kind == "long"):
            continue
        if render3d.is_lab3d(it) and not render3d.ready(d, ROOT):
            if d not in render3d.pending(ROOT):      # render failed twice: skip it, the planner looks at it
                continue
            now = dt.datetime.now(dt.timezone.utc)
            if slot is None or (slot - now).total_seconds() / 3600 > render3d.WAIT_HOURS:
                print(f"{d}: 3D render not ready yet (render3d.yml); waiting")
                return "WAIT"
            print(f"{d}: 3D render not ready and the slot is close; posting the next item instead")
            continue
        if render3d.is_lab3d(it) and it.get("format") == "long":
            # a 3D long-form whose render lost experiments (a failed parallel job) would be rejected for its length:
            # keep it queued until render3d.yml has re-rendered it complete (re-run of the failed jobs)
            try:
                dur = json.load(open(render3d.marker(d, ROOT))).get("duration") or 0
            except (OSError, ValueError):
                dur = 0
            if dur < LIMITS["long"][0]:
                print(f"{d}: 3D long render is {dur:.0f} s (< {LIMITS['long'][0]} s, an experiment is missing); waiting")
                continue
        return d
    return None


def gate(mod, spec, info, fmt="short"):
    MIN_S, MAX_S = LIMITS[fmt]
    problems = []
    try:
        from flags import FLAGS, conflicts
        keys = [k for k, f in FLAGS.items() if f["name"] in set(info.get("participants", []))]
        if conflicts(keys):
            problems.append(f"look-alike or sensitive flag pair in one video: {conflicts(keys)}")
    except Exception as e:  # never let the check itself crash the run
        print("flag check skipped:", e)
    if hasattr(mod, "sanity"):
        s = mod.sanity(spec)
        info["sanity"] = s
        if not s.get("ok"):
            problems.append(f"physics sanity failed: {s}")
        if "pacing_ok" not in s:  # every format must measure boring stretches (engine.pacing)
            problems.append("sanity() does not report pacing (max_quiet); add engine.pacing to this sim")
    try:  # framing (owner 2026-12-10): a frame that ends with a leftover transform shifts the next one sideways
        import engine
        if getattr(engine, "LAST_FRAMING_ERRORS", 0):
            problems.append(f"framing: {engine.LAST_FRAMING_ERRORS} frames leaked a camera transform (picture drifts)")
    except Exception as e:
        print("framing check skipped:", e)
    try:  # layout audit (owner 2026-12-14, after 12-13s): overlapping texts, text off the picture, text over a token
        import engine
        info["layout_audit"] = getattr(engine, "LAST_AUDIT", {})
        if fmt == "short":   # long-form stitches many sims; audited only in the log for now
            problems += engine.audit_problems(info["layout_audit"])
    except Exception as e:
        print("layout audit skipped:", e)
    try:  # ending + ranking a viewer can follow (owner 2026-12-18, pipeline/endcheck.py): no race that ends at the
        # first one out, no league table moving by places nobody saw, no dead tail after the result
        import endcheck
        problems += endcheck.problems(spec, info, fmt)
    except Exception as e:  # noqa: BLE001
        print("end check skipped:", e)
    if not (MIN_S <= info["duration"] <= MAX_S):
        problems.append(f"duration {info['duration']}s outside {MIN_S}-{MAX_S}s")
    return problems


# Posting slots (UTC). 17:47 UTC = 02:47 JST = 18:47 CET / 12:47 ET (Europe evening, US midday);
# 00:47 UTC = 09:47 JST = 19:47 ET / 16:47 PT (US evening). GitHub cron is often delayed or dropped, so the
# workflow runs every 2 h after each slot and posts only if the latest slot has not been filled yet.
SLOTS_UTC = [(17, 47), (0, 47)]
# Extra Shorts slots, each active from a date (owner 2026-12-08: post more often, as early as is safe. Research
# 2026-12-08: YouTube has no new-channel posting cap besides the unpublished daily upload ceiling, which
# upload_block handles; the old "2/day for 14 days" rule was our own caution, so the 3rd slot opens 2026-12-09).
# 10:47 UTC = 11:47 CET / 05:47 ET / 19:47 JST (Europe midday). Actions budget: see ANALYSIS.md 2026-12-08.
EXTRA_SLOTS_UTC = [((10, 47), "2026-12-09")]


# Second channel (owner 2026-12-14: 3D lab Shorts on their own channel "Physics Lab 3D", same machine).
# produce-lab.yml runs this same code from a copy in channels/lab/ (pipeline/lab_root.sh), so ROOT = channels/lab
# and every data folder (queue, videos, results...) is that channel's own. PA_CHANNEL=lab switches off what only the
# 2D channel has (4/day trial, long-form supply, league, comment entries, Facebook/Instagram).
CHANNEL = os.environ.get("PA_CHANNEL", "main")
LAB = CHANNEL == "lab"
LAB_SLOTS_UTC = [(0, 30), (13, 30), (18, 30)]   # 3/day (owner 12-14: earn fast -> learn fast): US evening, EU afternoon, EU evening/US midday


def slots_on(d):
    if LAB:
        return list(LAB_SLOTS_UTC)
    import slot_trial   # 4/day trial slot (owner 2026-12-11, pipeline/slot_trial.py: auto-stops on upload cap / low views)
    return sorted(SLOTS_UTC + [hm for hm, since in EXTRA_SLOTS_UTC if d.isoformat() >= since] + slot_trial.extra_slots(d))
SLOT_VALID_HOURS = 8      # give up on a slot this long after it started
MIN_GAP_HOURS = float(os.environ.get("PA_MIN_GAP_HOURS", "3"))


def post_times(kind=None, until=None):
    """Publish times of successful posts (scheduled ones included unless until=now); kind="short"/"long" filters."""
    import glob
    out = []
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        if "youtube" not in r:  # only successful posts count
            continue
        if kind:
            it = os.path.join(os.path.dirname(f), "item.json")
            fmt = json.load(open(it)).get("format", "short") if os.path.exists(it) else "short"
            if fmt != kind:
                continue
        t = dt.datetime.fromisoformat(r["posted_at"])
        if until is None or t <= until:
            out.append(t)
    return sorted(out)


def latest_slot(now):
    cands = []
    for days in (0, 1):
        d = (now - dt.timedelta(days=days)).date()
        for h, m in slots_on(d):
            t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc)
            if t <= now:
                cands.append(t)
    return max(cands)


# Long-form gets its own extra slot (owner OK 2026-12-07 for the first tournament; both Shorts slots stay):
# 12:47 UTC = 07:47 ET / 13:47 CET (render ~1 h, so it is out well before the 17:47 Shorts slot). At most one long video per LONG_MIN_DAYS, and only
# items whose id date has arrived.
LONG_SLOT_UTC = (12, 47)
LONG_MIN_DAYS = 2   # was 3 while Actions minutes were capped (repo public since 2026-12-10)
BLOCK_FILE = os.path.join(ROOT, "queue", "upload_block.json")   # set when YouTube says uploadLimitExceeded


def upload_blocked(now):
    if os.path.exists(BLOCK_FILE):
        until = dt.datetime.fromisoformat(json.load(open(BLOCK_FILE))["until"])
        if now < until:
            return f"YouTube upload limit hit; waiting until {until:%Y-%m-%d %H:%M} UTC"
    return None


def long_due(now):
    """Id of a long item to post now (its slot is open), or None."""
    lid = next_item("long")
    if not lid or lid[:10] > now.strftime("%Y-%m-%d"):
        return None
    h, m = LONG_SLOT_UTC
    slot = dt.datetime(now.year, now.month, now.day, h, m, tzinfo=dt.timezone.utc)
    if not (slot <= now <= slot + dt.timedelta(hours=SLOT_VALID_HOURS - 5)):
        return None
    import glob
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "item.json")):
        if json.load(open(f)).get("format") == "long":
            r = os.path.join(os.path.dirname(f), "result.json")
            if os.path.exists(r) and (now - dt.datetime.fromisoformat(json.load(open(r))["posted_at"])).days < LONG_MIN_DAYS:
                return None
    return lid


SHORT_AHEAD_DAYS = float(os.environ.get("PA_SHORT_AHEAD_DAYS", "1.5"))   # owner 2026-12-15: 3 -> 1.5 so fixes reach viewers sooner
LONG_AHEAD_DAYS = float(os.environ.get("PA_LONG_AHEAD_DAYS", "7"))     # long-form: a week ahead (weekly, ~1 h render)
LOOKAHEAD_HOURS = SHORT_AHEAD_DAYS * 24
LONG_RENDER_TRIES = 2   # runs in which a long render may start without finishing (see post_one)
MAX_UPLOADS_24H = int(os.environ.get("PA_MAX_UPLOADS_24H", "6"))   # 6 since the 4/day trial (2026-12-11)      # YouTube daily upload cap (hit once 12-07):
# build the stock up gradually (2 extra a day on top of the 3 that publish) instead of uploading a week at once
# Owner 2026-12-08: videos must go public exactly on time, not when a (late/dropped) GitHub cron starts the render.
# So every produce run renders ahead: each slot that starts within LOOKAHEAD_HOURS gets its video uploaded now as
# private with status.publishAt = slot time, and YouTube itself publishes it on the minute. A slot that already
# started (within SLOT_VALID_HOURS) and is still empty is posted publicly right away (catch-up).
# Things that need a public video (first comment, long->Shorts funnel) wait in result["pending"] and are done by
# finish_published() on the first produce run after the publish time.


def _nearest_slot(p):
    cands = []
    for days in (-1, 0, 1):
        d = (p + dt.timedelta(days=days)).date()
        cands += [dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc) for h, m in slots_on(d)]
    return min(cands, key=lambda t: abs((p - t).total_seconds()))


def _filled(slot, posts):
    # a post fills only the slot nearest to it: since the 4/day trial, slots are 5 h apart, so the old
    # "any post within -2 h..+8 h" window counted the 10:47 post for the 05:47 slot too
    return any(slot - dt.timedelta(hours=2) <= p <= slot + dt.timedelta(hours=SLOT_VALID_HOURS)
               and _nearest_slot(p) == slot for p in posts)


def short_targets(now, posts):
    """Shorts slots to fill now: [(slot_time, publish_at or None)], oldest first."""
    out = []
    past = latest_slot(now)
    if (now - past).total_seconds() / 3600 <= SLOT_VALID_HOURS and not _filled(past, posts):
        if not (posts and [p for p in posts if p <= now] and
                (now - max(p for p in posts if p <= now)).total_seconds() / 3600 < MIN_GAP_HOURS):
            out.append((past, None))
    for days in range(int(SHORT_AHEAD_DAYS) + 2):
        d = (now + dt.timedelta(days=days)).date()
        for h, m in slots_on(d):
            t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc)
            if now < t <= now + dt.timedelta(hours=LOOKAHEAD_HOURS) and not _filled(t, posts):
                out.append((t, t))
    return sorted(out)


def _long_posts():
    import glob
    out = []
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "item.json")):
        if json.load(open(f)).get("format") == "long":
            r = os.path.join(os.path.dirname(f), "result.json")
            if os.path.exists(r) and "youtube" in json.load(open(r)):
                out.append(dt.datetime.fromisoformat(json.load(open(r))["posted_at"]))
    return sorted(out)


def long_target(now):
    """(item_id, slot_time, publish_at or None) for the next long video to upload now, or None."""
    lid = next_item("long")
    if not lid:
        return None
    longs = _long_posts()
    h, m = LONG_SLOT_UTC
    for days in range(-1, int(LONG_AHEAD_DAYS) + 2):
        d = (now + dt.timedelta(days=days)).date()
        slot = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc)
        if lid[:10] > d.isoformat():
            continue
        if longs and (slot - longs[-1]).days < LONG_MIN_DAYS:
            continue
        if slot <= now <= slot + dt.timedelta(hours=SLOT_VALID_HOURS - 5):
            return lid, slot, None
        if now < slot <= now + dt.timedelta(days=LONG_AHEAD_DAYS):
            return lid, slot, slot
    return None


def long_due(now):
    t = long_target(now)
    return t[0] if t else None


def pending_chores(now):
    import glob
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = json.load(open(f))
        if r.get("pending") and dt.datetime.fromisoformat(r["posted_at"]) <= now:
            out.append(f)
    return out


def should_post(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if MIN_GAP_HOURS == 0:          # deliberate manual trigger
        return True, "manual trigger"
    if pending_chores(now):
        return True, "published videos waiting for first comment / funnel"
    try:
        import thumbs
        if thumbs.due(now):
            return True, "thumbnail test: today's style goes up"
    except Exception as e:  # noqa: BLE001
        print("thumbs.due failed:", e)
    blocked = upload_blocked(now)
    if blocked:
        return False, blocked
    posts = post_times("short")
    lt = long_target(now)
    if lt:
        return True, f"long-form for {lt[1]:%Y-%m-%d %H:%M} UTC" + (" (scheduled)" if lt[2] else "")
    st = short_targets(now, posts)
    if st:
        return True, "filling " + ", ".join(f"{t:%m-%d %H:%M}" + (" (scheduled)" if p else " (now)") for t, p in st)
    return False, "all slots in the next %dh already have a video" % LOOKAHEAD_HOURS


def uploads_last_24h(now):
    import glob
    n = 0
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")) + \
            glob.glob(os.path.join(ROOT, "withdrawn", "*", "result.json")):   # withdrawn uploads still count
        r = json.load(open(f))
        if "youtube" in r and "note" not in r["youtube"]:
            t = dt.datetime.fromisoformat(r.get("uploaded_at", r["posted_at"]))
            n += (now - t).total_seconds() < 86400
    return n


def first_comment_text(item, r):
    """The joke + (league) a link back to the previous matchday: the API cannot set the Shorts "related video"
    field (Studio only, checked 2026-12-10), so the description and the first comment carry the link."""
    import metadata
    text = metadata.first_comment(item)
    md = ((r.get("render") or {}).get("league") or {}).get("matchday")
    if md and md > 1:
        import league
        prev = league.episode_video(md - 1)
        if prev:
            text += f"\n⏮ Missed Matchday {md - 1}? https://youtube.com/shorts/{prev}"
    return text


def link_next(r):
    """Series navigation (owner 2026-12-09 "前回の動画も遡れたら"): once matchday N is public, add a
    "Next: Matchday N" link to matchday N-1's description (N's own description already links back to N-1)."""
    import league
    import youtube
    md = r["render"]["league"]["matchday"]
    prev = league.episode_video(md - 1)
    if not prev:
        return {"skipped": "no previous matchday"}
    line = f"⏭ Next: Matchday {md} → https://youtube.com/shorts/{r['youtube']['video_id']}"
    out = {"next_on_prev": youtube.update_description(prev, lambda d: d if line in d else line + "\n\n" + d)}
    back = f"⏮ Previous: Matchday {md - 1} → https://youtube.com/shorts/{prev}"   # older uploads lack it
    out["prev_on_this"] = youtube.update_description(   # previous-episode link always on the first line
        r["youtube"]["video_id"], lambda d: back + "\n" + "\n".join(x for x in d.split("\n") if not x.startswith("⏮")))
    return out


def finish_published(now):
    """First comment and long->Shorts funnel for scheduled videos that have gone public."""
    files = pending_chores(now)
    if not files:
        return
    import metadata
    import youtube
    for f in files:
        r = json.load(open(f))
        item = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
        vid = r["youtube"]["video_id"]
        left = []
        for chore in r["pending"]:
            try:
                if chore == "first_comment":
                    r["first_comment"] = youtube.post_comment_once(vid, first_comment_text(item, r))
                    r.pop("first_comment_error", None)
                elif chore == "playlist":
                    import playlists
                    r["playlist"] = playlists.add_published(item, r)
                    r.pop("playlist_error", None)
                elif chore == "funnel":
                    r["funnel"] = promote_long()
                elif chore == "link_next":
                    r["link_next"] = link_next(r)
                elif chore == "notify_entries":
                    import entries
                    r["notify_entries"] = entries.notify(r, item)
                elif chore == "social":
                    import social
                    if not social.enabled():
                        r["social"] = {"skipped": "META_PAGE_ID/META_PAGE_TOKEN not set"}
                    else:
                        p = social.stash_path(r["id"])
                        if not os.path.exists(p):
                            raise RuntimeError("stashed mp4 missing (Actions cache evicted?)")
                        try:
                            r["social"] = social.publish(p, item, r.get("social"))
                        except Exception as e:
                            r["social"] = getattr(e, "partial", r.get("social") or {})
                            raise
                    r.pop("social_error", None)
            except Exception as e:  # noqa: BLE001
                r[chore + "_error"] = str(e)[:300]
                left.append(chore)
                if chore == "first_comment" and "403" in str(e):
                    # 2026-12-09r: commentThreads 403 after publishAt. Record why (still private? made
                    # for kids?) and publish a scheduled video YouTube left private past its slot.
                    try:
                        st = youtube.stats([vid])
                        r["status_check"] = st[0] if st else {"missing": True}
                        if st and st[0]["privacy"] == "private" and r.get("scheduled") \
                                and now >= dt.datetime.fromisoformat(r["posted_at"]) + dt.timedelta(minutes=30):
                            r["status_check"]["set_public"] = youtube.set_public(vid)
                            r["chore_tries"] = -1   # now public: give the first comment fresh tries
                    except Exception as e2:  # noqa: BLE001
                        r["status_check"] = {"error": str(e2)[:200]}
        r["pending"] = left if left and r.get("chore_tries", 0) < 3 else []
        r["chore_tries"] = r.get("chore_tries", 0) + 1
        json.dump(r, open(f, "w"), indent=1, ensure_ascii=False)
        print("finished published video", r["id"], {k: r.get(k) for k in ("first_comment", "funnel", "social")})
    prune_social()


def prune_social():
    """Keep only stashed cross-post files whose chore is still pending (small Actions cache)."""
    import glob
    import social
    keep = set()
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        if "social" in (r.get("pending") or []):
            keep.add(r["id"])
    social.prune(keep)


def main():
    now = dt.datetime.now(dt.timezone.utc)
    try:   # 4/day trial stop rules (pipeline/slot_trial.py)
        if not LAB:
            import slot_trial
            slot_trial.check(now)
    except Exception as e:  # noqa: BLE001
        print("trial check failed:", e)
    ok, why = should_post(now)
    print(why)
    if not ok:
        return
    finish_published(now)
    try:   # early view curve of every Short < 72 h old (pipeline/early.py): finds stalls hours, not days, later
        import early
        print("early samples:", early.snapshot(now))
    except Exception as e:  # noqa: BLE001
        print("early snapshot failed:", e)
    try:   # detect stalls/drops -> start ON/OFF fix tests -> keep winners (pipeline/autopilot.py; no API units)
        import autopilot
        print("\n".join(autopilot.step(now)))
    except Exception as e:  # noqa: BLE001
        print("autopilot step failed:", e)
    try:   # long-form supply: Tue + Sat items queued 14 days ahead, each one different (pipeline/longgen.py)
        import longgen
        if LAB:   # 3D channel: keep >= 6 experiments queued (render3d renders them ahead)
            import lab3dgen
            print("lab top-up:", lab3dgen.top_up(6, now.date()))
        for it in ([] if LAB else longgen.top_up(now.date())):
            print("queued long item", it["id"], it["meta"]["title"])
    except Exception as e:  # noqa: BLE001
        print("long top-up failed:", e)
    try:   # thumbnail switchback tests: daily style change at the Pacific day boundary (pipeline/thumbs.py)
        import thumbs
        thumbs.rotate(now)
    except Exception as e:  # noqa: BLE001
        print("thumbnail rotation failed:", e)
    if MIN_GAP_HOURS == 0:
        jobs = [("short", None)]
    else:
        if upload_blocked(now):
            return
        lt = long_target(now)
        jobs = sorted(([(lt[1], "long", lt[2])] if lt else []) +
                      [(t, "short", p) for t, p in short_targets(now, post_times("short"))], key=lambda j: j[0])
        room = MAX_UPLOADS_24H - uploads_last_24h(now)
        if room <= 0:
            print(f"{MAX_UPLOADS_24H} uploads in the last 24 h; the rest waits for the next run")
        jobs = [(k, p) for _, k, p in jobs][:max(0, room)]
    for kind, publish_at in jobs:
        res = fill(kind, publish_at)
        if res == "upload_failed":
            sys.exit(1)  # keep the item queued; the next run retries


def fill(kind, publish_at):
    for attempt in range(3 if kind == "short" else 1):
        item_id = next_item(kind, publish_at or dt.datetime.now(dt.timezone.utc))
        if item_id == "WAIT":
            return "waiting"
        if not item_id and kind == "long":
            return None
        if not item_id and LAB:   # the 3D channel never gets 2D fallback items; its queue is filled by lab3dgen
            print("lab queue empty: nothing to post")
            return None
        if not item_id:
            fid = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dz%H%M") + "abcdefghij"[attempt] + str(
                len(os.listdir(os.path.join(ROOT, "videos"))))   # unique even for several fills in one run
            try:   # Claude-free fallback so posting never stops: a never-used format x twist combination
                import variety
                made = variety.fill([fid])
            except Exception as e:  # noqa: BLE001
                print("variety failed, using variants:", e)
                made = []
            if not made:
                import variants
                made = variants.fill([fid])
            print("queue empty -> generated fallback item", made)
            item_id = next_item(kind, dt.datetime.now(dt.timezone.utc))
            if not item_id or item_id == "WAIT":
                print("no fallback possible")
                return None
        res = post_one(item_id, publish_at)
        if res in ("posted", "upload_failed"):
            return res
    print("3 items rejected in a row; giving up this slot")
    return "rejected"


TARGET_FILL = ["US", "GB", "CA", "AU", "DE", "FR", "SE", "NO", "FI", "DK", "NL", "BE", "AT", "IE", "CH", "IT", "PL", "IS"]


def apply_entries(item, spec):
    """Stand-alone countries Shorts: CTA A/B + up to 2 viewer-entered countries (pipeline/entries.py)."""
    import entries
    import flags
    import numpy as np
    rng = np.random.default_rng(sum(map(ord, item["id"])))

    def fill(n, exclude):
        pool = [k for k in TARGET_FILL if k not in exclude and not flags.conflicts(list(exclude) + [k])]
        return flags.pick_distinct(rng, n, pool)
    try:
        took = entries.apply(item, spec, flags.AVOID, fill)
        if took:
            print("viewer entries in this video:", [e["code"] for e in took])
    except Exception as e:  # noqa: BLE001  (never block a post over this)
        print("entries skipped:", e)


# Bump when on-screen rules change so renders kept in actions/cache are made again (flag respect rule 2026-12-10:
# flags upright and whole, no flag-coloured debris, no X over a flag).
RENDER_RULES = "places-shown-2026-12-18"   # races go on until every place is decided (endcheck.py); before: effects-to-end-2026-12-16


START_SIMS = {"bomb_tag", "sword_battle", "shrinking_arena", "survival_ring", "territory_war"}


def pick_start(item, spec):
    """Owner 2026-12-12: the centre burst grabs the eye, but the same opening every time gets stale. Pick the
    opening style (engine.START_STYLES) used least among the last 8 videos, never the previous video's;
    labels.start lets review.py compare them (stayed / 3-s retention)."""
    if item.get("sim") not in START_SIMS or item.get("format") == "long":
        return
    import engine as E
    allowed = E.RADIAL_STARTS if item.get("sim") == "territory_war" else E.START_STYLES
    if spec.get("start") not in allowed:
        recent = []
        vdir = os.path.join(ROOT, "videos")
        for vid in sorted(os.listdir(vdir))[-16:] if os.path.isdir(vdir) else []:
            try:
                it = json.load(open(os.path.join(vdir, vid, "item.json")))
            except (OSError, ValueError):
                continue
            if it.get("sim") in START_SIMS and it.get("format") != "long":
                recent.append(it.get("labels", {}).get("start") or "burst")
        last = recent[-1] if recent else None
        cand = [a for a in allowed if a != last] or list(allowed)
        last_i = {a: max([i for i, r in enumerate(recent) if r == a] or [-1]) for a in cand}
        spec["start"] = min(cand, key=lambda a: (recent.count(a), last_i[a], allowed.index(a)))
    item.setdefault("labels", {})["start"] = spec["start"]


# autopilot lever "qhook" (owner OK 2026-12-19, thread 2Dと3Dの伸び方の違いを分析): ~16 s games + a question headline.
# Length per sim (checked with sanity 2026-12-19): target_seconds where the sim tunes to it, fewer players where the
# length follows the player count (sword ~5 s per KO, bomb ~3 s per fuse).
SHORT_CUT = {"shrinking_arena": {"target_seconds": 16}, "marble_race": {"target_seconds": 16},
             "sword_battle": {"n_max": 4}, "bomb_tag": {"n_max": 6}}


def short_cut(item, spec):
    rule = SHORT_CUT.get(item.get("sim"))
    if not spec.get("short_cut") or not rule:
        return
    if "target_seconds" in rule:
        spec["target_seconds"] = min(float(spec.get("target_seconds") or 22), rule["target_seconds"])
    if "n_max" in rule:
        if spec.get("countries") and len(spec["countries"]) > rule["n_max"]:
            spec["countries"] = spec["countries"][:rule["n_max"]]
        if spec.get("colors") and isinstance(spec["colors"], list) and len(spec["colors"]) > rule["n_max"]:
            spec["colors"] = spec["colors"][:rule["n_max"]]
        if int(spec.get("n") or 0) > rule["n_max"]:
            spec["n"] = rule["n_max"]
    item.setdefault("labels", {})["length_target_s"] = 16


def question_hook(item, spec):
    """Frame-1 line of the sim (shown even when the cold open is off) as the outcome question. Stand-alone Shorts
    only: league matchdays keep their matchday hook (the cold-open headline still asks)."""
    if spec.get("hook_style") != "question" or spec.get("league") or spec.get("hook_text") \
            or (item.get("meta") or {}).get("thumb_text"):   # a hand-written hook stays
        return
    import random
    import thumbs
    q = thumbs.question_of(item, "", "format", random.Random(str(item.get("id"))))
    if item.get("sim") in thumbs.SIM_QUESTION:
        spec["hook_text"] = q
        item.setdefault("labels", {})["hook"] = "question:" + q


# cold_open_ab (owner 2026-12-14) moved into pipeline/autopilot.py as lever "cold_open" (same label, same order).


# outro_ab (2026-12-14, thread 1,000回で止まる壁を破る) moved into pipeline/autopilot.py as lever "outro" (same label,
# same pair order long, long, short, short, crossing cold_open_ab).


def not_before_matchday(md):
    """Earliest publish time for league Matchday md: 30 min after the latest earlier matchday goes public."""
    import glob
    latest = None
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        m = (r.get("render") or {}).get("league", {}).get("matchday")
        if m and m < md and "youtube" in r:
            t = dt.datetime.fromisoformat(r["posted_at"])
            latest = t if latest is None or t > latest else latest
    return latest + dt.timedelta(minutes=30) if latest else None


def post_one(item_id, publish_at=None):
    src = os.path.join(ROOT, "queue", item_id)
    item = json.load(open(os.path.join(src, "item.json")))
    mod = importlib.import_module(item["sim"])
    spec = item["spec"]
    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    mp4 = os.path.join(ROOT, "out", f"{item_id}.mp4")
    cached = mp4 + ".info.json"          # a render kept by actions/cache after a failed upload (long renders ~1 h)
    league_new, md = None, None
    if os.path.exists(mp4) and os.path.exists(cached) and json.load(open(cached)).get("render_rules") != RENDER_RULES:
        print(f"cached render predates render rules {RENDER_RULES}: re-rendering")
        os.remove(cached)
    if os.path.exists(mp4) and os.path.exists(cached):
        md_c = (json.load(open(cached)).get("league") or {}).get("matchday")
        if md_c:
            import league
            if md_c != league.load()["matchday"] + 1:   # another matchday went up meanwhile: card is stale
                print(f"cached render is matchday {md_c}, next is {league.load()['matchday'] + 1}: re-rendering")
                os.remove(cached)
    if os.path.exists(mp4) and os.path.exists(cached):
        info = json.load(open(cached))
        spec, problems = info["spec"], []
        md = (info.get("league") or {}).get("matchday")
        if md:
            import league
            league_new, _ = league.apply(league.load(), league.ranking_from_info(info), md)
        for k in ("entries", "cta_text"):           # the render's line-up/CTA, not the queue file's
            if info["spec"].get(k):
                item["spec"][k] = info["spec"][k]
        import entries
        if entries.cta_variant(item):
            item.setdefault("labels", {})["cta"] = entries.cta_variant(item)
        if item["spec"].get("entries"):
            item["labels"]["requested"] = [e["code"] for e in item["spec"]["entries"]]
        if item.get("format", "short") != "long":
            item.setdefault("labels", {})["cold_open"] = "on" if info.get("cold_open") else "off"
            if info["spec"].get("cold_open_ab"):
                item["labels"]["cold_open_ab"] = info["spec"]["cold_open_ab"]
            if info["spec"].get("outro_ab"):
                item["labels"]["outro_ab"] = info["spec"]["outro_ab"]
        try:
            import autopilot
            autopilot.restore_labels(item, info["spec"])
        except Exception as e:  # noqa: BLE001
            print("autopilot.restore_labels skipped:", e)
        print("reusing cached render", mp4)
    else:
        if item.get("format") == "long":
            # A long render (~1.5 h on Actions) that hits the step timeout dies without an error being recorded,
            # and every later run would start it again (150 Actions min each, 2,000/month free). Count attempts
            # in the queue folder (committed by the always() step) and give up after LONG_RENDER_TRIES.
            af = os.path.join(src, "render_attempts.json")
            tries = json.load(open(af)) if os.path.exists(af) else []
            if len(tries) >= LONG_RENDER_TRIES:
                dst = os.path.join(ROOT, "queue_rejected", item_id)
                os.makedirs(os.path.join(ROOT, "queue_rejected"), exist_ok=True)
                shutil.move(src, dst)
                json.dump({"problems": [f"long render did not finish in {len(tries)} runs (timeout?)"],
                           "attempts": tries}, open(os.path.join(dst, "rejected.json"), "w"), indent=1)
                print("REJECTED long item after unfinished renders", tries)
                return "rejected"
            tries.append(dt.datetime.now(dt.timezone.utc).isoformat())
            json.dump(tries, open(af, "w"), indent=1)
        if item.get("format", "short") != "long":
            # early-stall watch (pipeline/early.py, 2026-12-13): a twist that stalled / kept few viewers is swapped
            # for a good one before rendering (same id, slot and participants), so a known-weak element is not re-run
            try:
                import early
                item, note = early.vet(item, os.path.join(src, "item.json"))
                if note:
                    print("early.vet swapped twist:", note)
                    spec = item["spec"]
            except Exception as e:  # noqa: BLE001
                print("early.vet skipped:", e)
            # owner 2026-12-15 "ちょっと違う動画はいらん": another format than the previous video, and conditions this
            # format has not had in the last 12 Shorts (pipeline/distinct.py); otherwise re-planned in this slot
            try:
                import distinct
                item, note = distinct.enforce(item, os.path.join(src, "item.json"))
                if note:
                    print("distinct:", note)
                    spec = item["spec"]
            except Exception as e:  # noqa: BLE001
                print("distinct skipped:", e)
        try:
            try:   # self-running fix tests (pipeline/autopilot.py, owner 2026-12-14): arms of running A/Bs + winners
                import autopilot   # (before the league pick since 2026-12-19: short_cut changes n)
                item, spec = autopilot.assign(item, spec)
            except Exception as e:  # noqa: BLE001
                print("autopilot.assign skipped:", e)
            short_cut(item, spec)
            if not spec.get("league"):
                apply_entries(item, spec)   # CTA A/B + "comment your country to enter" (pipeline/entries.py)
            if spec.get("league"):
                import league
                spec, md = league.prepare_spec(item, spec)
            question_hook(item, spec)
            pick_start(item, spec)   # rotating opening style (owner 2026-12-12)
            import engine as _E
            _E.CTA_ON = spec.get("end_cta", True) is not False
            if hasattr(mod, "prepare"):
                spec = mod.prepare(spec)
            info = mod.render(spec, mp4)
            info["spec"] = spec
            problems = gate(mod, spec, info, item.get("format", "short"))
            if not problems and md:
                league_new = league.finish(item, info, mp4, md)
            if not problems and item.get("format", "short") != "long":
                # cold open (pipeline/coldopen.py, 2026-12-11): ~1.2 s teaser of this video's own busiest moment
                # + rewind, so the swipe decision is made on action instead of a calm layout
                try:
                    import coldopen
                    co = coldopen.apply(mp4, info, dict(item, spec=spec), max_seconds=LIMITS["short"][1])
                    if co:
                        info["cold_open"] = co
                except Exception as e:  # noqa: BLE001  (never block a post over the teaser)
                    print("cold open skipped:", e)
                item.setdefault("labels", {})["cold_open"] = "on" if info.get("cold_open") else "off"
                if spec.get("loop_end"):   # autopilot lever loop_end (2026-12-15): last 0.35 s fade into the opening
                    try:
                        import loopend
                        lp = loopend.apply(mp4, max_seconds=LIMITS["short"][1])
                        if lp:
                            info["loop_end"] = lp
                    except Exception as e:  # noqa: BLE001
                        print("loop end skipped:", e)
            if not problems:
                info["render_rules"] = RENDER_RULES
                json.dump(info, open(cached, "w"), ensure_ascii=False)
                if os.path.exists(os.path.join(src, "render_attempts.json")):   # it finished: not a stuck render
                    os.remove(os.path.join(src, "render_attempts.json"))
        except Exception as e:  # a crashing sim must not block the queue forever
            import traceback
            info, problems = {"error": traceback.format_exc()[-2000:]}, [f"render crashed: {e}"]
    if problems:
        dst = os.path.join(ROOT, "queue_rejected", item_id)
        os.makedirs(os.path.join(ROOT, "queue_rejected"), exist_ok=True)
        shutil.move(src, dst)
        json.dump({"problems": problems, "render": info}, open(os.path.join(dst, "rejected.json"), "w"), indent=1)
        print("REJECTED", problems)
        return "rejected"

    import metadata
    meta = dict(item["meta"])
    try:   # title levers of running/decided autopilot tests (e.g. lab title pattern)
        import autopilot
        meta = autopilot.apply_meta(item, meta)
    except Exception as e:  # noqa: BLE001
        print("autopilot.apply_meta skipped:", e)
    if md:
        meta["title"] = meta["title"].replace("{md}", str(md))
        item["meta"] = dict(item["meta"], title=meta["title"])
    n_q, n_v = (item.get("labels") or {}).get("n"), len(info.get("experiments") or [])
    if item.get("sim") == "lab3d_long" and n_q and n_v and n_v != n_q:
        # 3D long: experiments that failed their checks are left out at compose time (2026-12-17) -> honest count
        import re
        for k in ("title", "lead"):
            if meta.get(k):
                meta[k] = re.sub(rf"\b{n_q}\b", str(n_v), meta[k])
        item["meta"] = dict(item["meta"], title=meta["title"])
    if md:   # series navigation: the league playlist link goes into the description
        try:
            import youtube
            info["league"]["playlist"] = youtube.ensure_playlist(metadata.series(item), "Physics Arena series")
        except Exception as e:  # noqa: BLE001
            print("league playlist lookup failed:", e)
    meta["description"] = metadata.description(item, info)
    try:   # translated title/description (pipeline/localize.py); no extra quota inside the upload request
        import localize
        meta["localizations"] = localize.for_upload(meta["title"], meta["description"])
    except Exception as e:  # noqa: BLE001  (never block a post over translations)
        print("localizations skipped:", e)
    meta.setdefault("privacy", os.environ.get("PA_PRIVACY", "public"))
    now = dt.datetime.now(dt.timezone.utc)
    md = (info.get("league") or {}).get("matchday")
    if md:   # owner 2026-12-10: matchdays never go public out of order (MD5 once went out before MD4)
        after = not_before_matchday(md)
        if after and (publish_at or now) < after:
            print(f"Matchday {md}: held until Matchday {md - 1} is public ({after.isoformat()})")
            publish_at = after
    if publish_at and publish_at > now + dt.timedelta(minutes=10):
        meta["publish_at"] = publish_at.strftime("%Y-%m-%dT%H:%M:%SZ")   # YouTube publishes it on the minute
    else:
        publish_at = None
    result = {"id": item_id, "posted_at": (publish_at or now).isoformat(), "uploaded_at": now.isoformat(),
              "render": info}
    if publish_at:
        result["scheduled"] = True

    import youtube
    try:
        existing = youtube.recent_titles()
    except Exception as e:
        existing = {}
        print("could not list recent uploads:", e)
    # a withdrawn upload (pipeline/withdraw.py, kept private) keeps its title on the channel: it must not count as
    # "already uploaded", or the re-render is never posted (12-10: MD5 re-render was recorded as the old private video)
    import glob as _glob
    gone = {item.get("labels", {}).get("redo_of")}
    for f in _glob.glob(os.path.join(ROOT, "withdrawn", "*", "result.json")):
        try:
            gone.add(json.load(open(f)).get("youtube", {}).get("video_id"))
        except Exception:
            pass
    existing = {k: v for k, v in existing.items() if v not in gone}
    if meta["title"] in existing:
        # already uploaded (e.g. a previous run posted but failed to record): record it, don't post twice
        result["youtube"] = {"video_id": existing[meta["title"]], "status": {}, "title": meta["title"],
                             "note": "already on channel; not uploaded again"}
    try:
        if "youtube" not in result:
            result["youtube"] = youtube.upload(mp4, meta)
    except Exception as e:  # keep going so the failure is recorded
        result["youtube_error"] = str(e)

    if "youtube" in result and "note" not in result["youtube"]:
        vid = result["youtube"]["video_id"]
        extra = []
        # Thumbnail experiment (pipeline/thumbs.py): every style rendered into videos/<id>/thumbs/, the first arm
        # of this video's switchback test goes up now, rotate() alternates it daily after publishing.
        # Physics Lab 3D cannot set custom thumbnails yet (no phone-verified "intermediate features", 12-14): skip
        # the 50-unit call that is refused every time (shared quota). LAB_THUMBS=1 turns it back on once unlocked.
        no_thumbs = LAB and not os.environ.get("LAB_THUMBS")
        try:
            import thumbs
            test, first = (None, None) if no_thumbs else thumbs.start_test(item, info, mp4, src)
        except Exception as e:  # noqa: BLE001  (never block a post over a thumbnail)
            print("thumbnail test skipped:", e)
            test, first = None, None
        if test:
            def _thumb(test=test, first=first):
                try:
                    out = youtube.set_thumbnail(vid, first)
                except Exception as e:
                    thumbs.record_upload_error(test["kind"], e)
                    raise
                result["thumb_test"] = test
                return out
            extra.append(("thumbnail", _thumb))
        elif info.get("thumbnail") and os.path.exists(info["thumbnail"]):  # long-form: custom thumbnail
            extra.append(("thumbnail", lambda: youtube.set_thumbnail(vid, info["thumbnail"])))
        elif no_thumbs:
            pass
        elif item.get("format") != "long" and shorts_thumbnail(mp4, at=1.0 + float((info.get("cold_open") or {}).get("seconds") or 0)):
            # Shorts: the hook frame (big question + every participant, no spoiler) instead of YouTube's random
            # mid-video frame. Shown on the channel's Shorts tab, home and search (not in the Shorts feed).
            # Custom Shorts thumbnails rolled out to YPP channels first (2026-07): before that the API may
            # refuse; the error is recorded as thumbnail_error and the post stands.
            extra.append(("thumbnail", lambda: youtube.set_thumbnail(vid, mp4 + ".thumb.png")))
        later = () if publish_at else (("first_comment", lambda: youtube.post_comment_once(vid, first_comment_text(item, result))),)
        # playlists (pipeline/playlists.py): only public videos go in (a scheduled one would show as "private
        # video" at the top), at their place in the playlist's order; scheduled ones get it as a pending chore
        now_pl = () if publish_at else (("playlist", lambda: __import__("playlists").add_published(item, result)),)
        for name, fn in tuple(extra) + later + now_pl:
            try:
                result[name] = fn()
            except Exception as e:  # e.g. missing youtube.force-ssl scope: posting still succeeded
                result[name + "_error"] = str(e)[:300]

    # Facebook Page + Instagram reels (owner 2026-12-09, pipeline/social.py). Kept in social/ (Actions cache) and
    # posted when the YouTube video goes public; a Short posted right now is cross-posted right away.
    social_pending = False
    # "note" = the video was already on the channel (an earlier run uploaded it and its commit was lost). If it is
    # still scheduled, that run's pending chores were lost with it, so the cross-post must be queued again
    # (2026-12-10r/11p were never cross-posted this way). An immediate post may already have been cross-posted.
    if "youtube" in result and ("note" not in result["youtube"] or publish_at) and item.get("format") != "long":
        import social
        if social.enabled():
            social.stash(mp4, item_id)
            social_pending = True
            if not publish_at:
                try:
                    result["social"] = social.publish(mp4, item, title=meta["title"])
                    social_pending = False
                except Exception as e:  # noqa: BLE001  (YouTube post stands; retried as a pending chore)
                    result["social"] = getattr(e, "partial", {})
                    result["social_error"] = str(e)[:500]

    if "youtube" not in result:
        # upload failed (quota, network...): keep the item queued and retry next run; give up after 3 tries
        ef = os.path.join(src, "upload_errors.json")
        errs = json.load(open(ef)) if os.path.exists(ef) else []
        err = result.get("youtube_error", "")
        if "uploadLimitExceeded" in err or "exceeded the number of videos" in err:
            # channel-level daily cap: not this item's fault -> don't count a try, pause all uploads for 6 h
            until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=6)
            json.dump({"until": until.isoformat(), "error": err[:300]}, open(BLOCK_FILE, "w"), indent=1)
            print("UPLOAD LIMIT: paused until", until)
            try:
                import slot_trial
                slot_trial.end("YouTube uploadLimitExceeded: " + err[:120])
            except Exception as e:  # noqa: BLE001
                print("trial stop failed:", e)
            return "upload_failed"
        if "quotaExceeded" in err:
            # API quota for the day is used up (resets at midnight Pacific, ~08:00 UTC): not this item's fault
            now_ = dt.datetime.now(dt.timezone.utc)
            until = now_.replace(hour=8, minute=5, second=0, microsecond=0)
            if until <= now_:
                until += dt.timedelta(days=1)
            json.dump({"until": until.isoformat(), "error": err[:300]}, open(BLOCK_FILE, "w"), indent=1)
            print("API QUOTA: paused until", until)
            return "upload_failed"
        errs.append({"at": result["posted_at"], "error": err[:500]})
        json.dump(errs, open(ef, "w"), indent=1)
        print("UPLOAD FAILED", errs[-1])
        if len(errs) >= 3:
            shutil.move(src, os.path.join(ROOT, "queue_rejected", item_id))
        return "upload_failed"
    if league_new:
        import league
        league.save(league_new)
    # title with {md} resolved, labels.cta / requested entries as rendered
    json.dump(item, open(os.path.join(src, "item.json"), "w"), indent=1, ensure_ascii=False)
    if os.path.exists(BLOCK_FILE):
        os.remove(BLOCK_FILE)
    ensure_sheet(info, mp4)
    for f in (mp4, cached, mp4 + ".thumb.png"):   # keep the Actions cache small
        if os.path.exists(f):
            os.remove(f)
    dst = os.path.join(ROOT, "videos", item_id)
    shutil.move(src, dst)
    keep_sheet(info, dst)
    if publish_at:   # comments and links need a public video: finish_published() does these after publishAt
        result["pending"] = (["first_comment"] + (["funnel"] if item.get("format") == "long" else []) +
                             ["playlist"] +
                             (["link_next"] if md else []) + (["social"] if social_pending else []) +
                             (["notify_entries"] if item["spec"].get("entries") else []))
    else:
        if social_pending:
            result["pending"] = ["social"]
        if item.get("format") == "long" and "note" not in result["youtube"]:
            result["funnel"] = promote_long()   # point recent Shorts at this new long video
        if item["spec"].get("entries"):
            import entries
            result["notify_entries"] = entries.notify(result, item)
        if md:
            try:
                result["link_next"] = link_next(result)
            except Exception as e:  # noqa: BLE001
                result["link_next_error"] = str(e)[:300]
    json.dump(result, open(os.path.join(dst, "result.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in result.items() if k != "render"}, indent=1, ensure_ascii=False))
    return "posted"


def shorts_thumbnail(mp4, at=1.0):
    """PNG of the hook frame (~1 s in) for a Short's thumbnail; False if it could not be made."""
    try:
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", mp4, "-frames:v", "1",
                        mp4 + ".thumb.png"], check=True, timeout=60)
        return os.path.getsize(mp4 + ".thumb.png") < 2_000_000   # API limit 2 MB
    except Exception as e:  # noqa: BLE001
        print("no Shorts thumbnail:", e)
        return False


def ensure_sheet(info, mp4):
    """Sims without their own contact sheet (e.g. the ring): tile one frame every 2 s from the video."""
    if (info.get("contact_sheet") and os.path.exists(info["contact_sheet"])) or not os.path.exists(mp4):
        return
    try:
        import subprocess
        out = mp4 + ".sheet.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf",
                        "fps=0.5,scale=270:-1,tile=8x2", "-frames:v", "1", out], check=True, timeout=120)
        info["contact_sheet"] = out
    except Exception as e:  # noqa: BLE001
        print("no sheet:", e)


def keep_sheet(info, dst):
    """Save a small JPEG of the contact sheet with the posted video, so the planner can look at the frames
    (hook, dead spots, ending) of a video that did well or badly when it analyses results (CLAUDE.md step 2)."""
    src = info.get("contact_sheet")
    if not src or not os.path.exists(src):
        return
    try:
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vf", "scale=iw*0.6:-1", "-q:v", "6",
                        os.path.join(dst, "sheet.jpg")], check=True, timeout=60)
    except Exception as e:  # never fail a successful post over this
        print("sheet not kept:", e)


def promote_long(n=20):
    """Rewrite the promo line of the n most recent Shorts so they link the newest long video (50 quota units each)."""
    import glob
    import metadata
    import youtube
    lv = metadata.latest_long(ROOT)
    if not lv:
        return {"skipped": "no long video"}
    done, errors = 0, []
    shorts = []
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        it_f = os.path.join(os.path.dirname(f), "item.json")
        if os.path.exists(it_f) and json.load(open(it_f)).get("format") == "long":
            continue
        if r.get("youtube", {}).get("video_id"):
            shorts.append((r["posted_at"], r["youtube"]["video_id"]))
    import related   # same long the Studio "related video" points to: the newest long containing the Short's format
    vs = related.videos()
    sim_of = {v["video_id"]: v["sim"] for v in vs}
    for _, vid in sorted(shorts)[-n:]:
        lv_v = lv
        try:
            t, _hit = related.long_for(sim_of.get(vid), vs=vs)
            if t:
                lv_v = {"video_id": t["video_id"], "title": t["item"]["meta"]["title"],
                        "minutes": max(1, round((t["result"].get("render") or {}).get("duration", 600) / 60))}
        except Exception:
            pass
        try:
            youtube.update_description(vid, lambda d, lv_v=lv_v: metadata.with_promo(d, lv_v))
            done += 1
        except Exception as e:
            errors.append(f"{vid}: {str(e)[:120]}")
    return {"long": lv["video_id"], "updated": done, "errors": errors[:5]}


if __name__ == "__main__":
    main()
