""""Comment your country and it enters a battle" (2026-12-09, subscriber lever; thread 登録者を増やして収益化を早める).

Why: subscribers per 1k views were ~1 (6 subs from ~8,000 views). A viewer who gets a reply saying "your country is
in today's battle" has a concrete reason to come back and to subscribe, and comments are also a ranking signal.
The loop is fully automatic (no Claude needed):

1. engage.py: a top-level comment that names a country we can draw (sims/flags.py) which was NOT in that video is
   an entry ("Brazil!" under a video without Brazil). Appended to engage/entries.json (engage.py is the only writer).
2. produce.py, before rendering a stand-alone countries Short (not league, not long, no region/country in the
   title or hook): up to MAX_PER_VIDEO oldest open entries replace the last participants. The used threads are stored
   in the item (labels.requested = codes, spec.entries = [{code, thread}]), so "used" is derived from videos/ and
   queue/ (no second writer on entries.json -> no push conflicts between engage and produce).
3. After the video is public (result.pending "notify_entries"), produce.py replies to each entry's comment thread.

CTA A/B (labels.cta): stand-alone countries Shorts alternate between the usual end pill ("daily") and
"join" = "SUBSCRIBE + COMMENT YOUR COUNTRY TO ENTER" with a matching description line. Compare subs_per_1k and
comments_per_1k by labels.cta (review.py), n >= 6 per arm before concluding.
Since 2026-12-12 (owner: the on-screen button should only ask for LIKE + SUBSCRIBE) engine.cta draws the same two
buttons for both arms, so the A/B only differs in the description line now.
"""
import datetime as dt
import glob
import json
import os
import re

import countries

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "engage", "entries.json")
MAX_PER_VIDEO = 2
MAX_AGE_DAYS = 21          # an entry older than this is dropped (the commenter has moved on)
JOIN_CTA = "SUBSCRIBE + COMMENT YOUR COUNTRY TO ENTER"
JOIN_LINE = ("🌍 Comment your country: commented countries enter upcoming battles, "
             "and I reply to you when yours fights.")
# titles/hooks that promise a specific line-up must not get extra countries
REGION_RX = r"\b(EUROPE|EUROPEAN|NORDIC|NORTHERN|SCANDINAVIA|WESTERN|BIG ?5|VS\.?|DERBY|NEIGHBOU?RS)\b"


def load():
    try:
        return json.load(open(PATH))
    except Exception:  # noqa: BLE001
        return []


def found_countries(norm_text):
    """Country codes named in an already-normalized (upper-case + aliases + flag emoji) comment."""
    out = []
    for code, name in sorted(countries.names().items(), key=lambda kv: -len(kv[1])):
        if re.search(r"(?<![A-Z])" + re.escape(name) + r"(?![A-Z])", norm_text) and code not in out:
            out.append(code)
    return out


def add_from_comment(norm_text, thread, video_item_id, video_participants, author, now):
    """engage.py: record an entry if the comment names a drawable country that was not in the video.
    video_participants: upper-case names of the video's participants. Returns the entry or None."""
    entries = load()
    if any(e["thread"] == thread for e in entries):
        return None
    parts = {p.upper() for p in video_participants}
    codes = [c for c in found_countries(norm_text) if countries.names()[c].upper() not in parts]
    if not codes:
        return None
    e = {"code": codes[0], "thread": thread, "video": video_item_id, "author": author or "",
         "at": now.isoformat()}
    entries.append(e)
    json.dump(entries, open(PATH, "w"), indent=1, ensure_ascii=False)
    return e


def used_threads():
    used = set()
    for base in ("queue", "videos", "queue_rejected"):
        for f in glob.glob(os.path.join(ROOT, base, "*", "item.json")):
            try:
                it = json.load(open(f))
            except Exception:  # noqa: BLE001
                continue
            for e in it.get("spec", {}).get("entries", []) or []:
                used.add(e["thread"])
    return used


def open_entries(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    used = used_threads()
    out, codes = [], set()
    for e in load():
        if e["thread"] in used or e["code"] in codes:
            continue
        if (now - dt.datetime.fromisoformat(e["at"])).days > MAX_AGE_DAYS:
            continue
        out.append(e)
        codes.add(e["code"])
    return out


def eligible(item):
    spec = item.get("spec", {})
    if item.get("format") == "long" or spec.get("league") or spec.get("participants") != "countries":
        return False
    text = " ".join(str(x) for x in (item.get("meta", {}).get("title", ""), spec.get("hook_text", ""),
                                      spec.get("hook_sub", ""))).upper()
    if re.search(REGION_RX, text):
        return False
    if any(re.search(r"(?<![A-Z])" + re.escape(n) + r"(?![A-Z])", text) for n in countries.names().values()):
        return False
    return True


def cta_variant(item):
    """A/B: alternate by day and slot so both arms get every slot and format over time."""
    if not eligible(item):
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})([a-z]?)", item["id"])
    if not m:
        return "daily"
    day = dt.date.fromisoformat(m.group(1)).toordinal()
    return "join" if (day + ord(m.group(2) or "a")) % 2 else "daily"


def apply(item, spec, similar_groups, pick_fill):
    """produce.py, before prepare/render: set the CTA variant and swap in open entries. Mutates item + spec.
    pick_fill(n, exclude) -> n target-market country codes (used when the item left the line-up to the sim)."""
    variant = cta_variant(item)
    if not variant:
        return []
    item.setdefault("labels", {})["cta"] = variant
    if variant == "join" and not spec.get("cta_text"):
        spec["cta_text"] = JOIN_CTA
    n = spec.get("n") or len(spec.get("countries") or []) or 8
    take = []
    for e in open_entries():
        if len(take) < MAX_PER_VIDEO and e["code"] not in spec.get("countries", []) and \
                not any(len(g & {x["code"] for x in take + [e]}) > 1 for g in similar_groups):
            take.append(e)
    if not take:
        return []
    mine = [e["code"] for e in take]
    base = [k for k in (spec.get("countries") or []) if k not in mine]
    base = [k for k in base if not any(len(g & set(mine + [k])) > 1 for g in similar_groups)]
    if len(base) < n - len(mine):
        base += pick_fill(n - len(mine) - len(base), set(base + mine))
    keys = base[:n - len(mine)] + mine
    spec["countries"] = keys
    spec["n"] = len(keys)
    spec["entries"] = [{"code": e["code"], "thread": e["thread"]} for e in take]
    item["labels"]["requested"] = mine
    return take


TEMPLATES = ["You asked. {c} is in today's battle ⚔️",
             "{c} made the roster. Go watch them fight 👀",
             "{c} just entered the arena. Good luck 🍀",
             "Done. {c} is fighting on the channel now 🔥"]


def notify(result, item):
    """After publish: reply to every entry's comment thread. Returns {thread: reply_id or error}."""
    import smartreply
    import youtube
    out = {}
    title = item.get("meta", {}).get("title", "")
    for i, e in enumerate(item.get("spec", {}).get("entries", []) or []):
        c = countries.pretty(countries.names().get(e["code"], e["code"]))
        facts = (f"NEWS for this viewer: because they commented, {c} was added to our new video '{title}', "
                 f"which just went live on the channel. Tell them {c} is in it. No result spoilers, no link.")
        msg = None
        try:
            msg = smartreply.reply([{"by": "viewer", "text": f"(earlier comment) {c}!"}], facts)
        except Exception:  # noqa: BLE001
            msg = None
        msg = msg or TEMPLATES[(sum(map(ord, e["thread"])) + i) % len(TEMPLATES)].format(c=c)
        try:
            out[e["thread"]] = youtube.reply_once(e["thread"], msg, since=result.get("posted_at")) or msg
        except Exception as ex:  # noqa: BLE001
            out[e["thread"]] = f"error: {str(ex)[:200]}"
    return out
