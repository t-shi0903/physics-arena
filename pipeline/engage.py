"""Reply to new viewer comments on our recent videos (runs every 2 hours; Claude-free).

- If a comment names a participant of that video (country/color), reply with how it finished.
- Otherwise reply with a short, varied thank-you + question. Never reply to spammy comments (links, very long),
  never reply twice in a thread, cap replies per run.
- Saves a summary to results/comments/<date>.json for the planner's analysis.
Needs the youtube.force-ssl scope; without it the run records that and exits quietly.
"""
import datetime as dt
import glob
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import countries  # noqa: E402
import smartreply  # noqa: E402
import entries  # noqa: E402

# Quota: YouTube Data API = 10,000 units/day. Upload ~1,600 x2, first comment + playlist ~150 x2,
# each reply = 50, each thread list = 1. Caps keep replies <= 3,000 units/day with headroom.
MAX_PER_RUN = 12
MAX_PER_DAY = 60
MAX_PER_VIDEO_DAY = 15   # the first replies on a video matter most; later ones add little
DAYS = 14

# Replies must respond to what the viewer actually said. If nothing fits, the bot does NOT reply;
# the comment is saved for the planner (Claude), who writes a personal reply via engage/outbox.json.
# Follow-ups (a viewer answers our reply) are answered by the same rules, at most MAX_BOT_IN_THREAD bot replies
# per thread; anything the rules can't answer still goes to the planner.
MAX_BOT_IN_THREAD = 3

# Reply style (owner 2026-12-08): "短く・気の利いた・ユーモア". One punchline, <= ~12 words, at most one emoji.
# Never explain how the channel works unless asked; don't end every reply with a question (that reads as a bot).
# tests/reply_style.py enforces the length limit.
WIN = ["{p}?! Okay, Nostradamus 🏆",
       "Called it. {p} won. Buy a lottery ticket 🎟️",
       "{p} won and you knew. Suspicious 🤨",
       "Prophet behavior. {p} took it 🏆",
       "{p} wins. Your pick, your glory 👑"]
SECOND = ["{p} got 2nd. Silver is just gold with anxiety 🥈",
          "2nd place {p}. So close it's rude 😤",
          "{p} took 2nd. The rematch is personal now.",
          "Silver for {p} 🥈 Physics owes them one."]
LAST = ["{p} went out first. Speedrun any% 💀",
        "{p} finished last. Someone had to 🫡",
        "{p}: first out, first in our hearts 😭",
        "{p} left early. Fashionably early 💀"]
MID = ["{p} finished {n}. Peak mid energy 😌",
       "{n} for {p}. Not a win, not a meme.",
       "{p} came {n}. Respectable, but boring 😄",
       "{p}, {n}. Comeback arc loading 💪"]
RIGGED = ["Rigged by gravity, yes 🍎",
          "If I could rig it, my pick would've won 😭",
          "The only thing fixed here is the frame rate 😂"]
REQUEST = ["Writing it down before I forget 📝",
           "Bold request. I like it 👀",
           "Added to the list. The list is getting scary 📝"]
INTENTS = [
    (r"\bALMOST\b|SO CLOSE|NEARLY|\bCLOSE\b",
     ["Almost is the cruelest word in physics 😭",
      "One pixel. ONE pixel 😤",
      "Almost counts in horseshoes. Not in here 😅"]),
    (r"\bNO{2,}\b|\bRIP\b|😭|😢|\bSAD\b|\bROBBED\b",
     ["We don't talk about that ending 😭",
      "Physics has no mercy 😢",
      "Thoughts and prayers for your pick 🫡"]),
    (r"\bLOL\b|\bLMAO\b|😂|🤣|\bHAHA|\bXD\b",
     ["Physics is a comedian, apparently 😂",
      "The balls thank you for laughing 😂",
      "Glad someone enjoyed that chaos 😂"]),
    (r"I KNEW|CALLED IT|TOLD YOU|PREDICTED",
     ["Okay prophet, who wins the next one? 👀",
      "Screenshot or it didn't happen 🧐"]),
    (r"SATISF|\bCOOL\b|\bNICE\b|\bLOVE\b|AMAZING|AWESOME|\bGREAT\b|🔥|\bWOW\b|\bBEST\b|\bGOOD\b",
     ["The balls are blushing 🔴",
      "Telling the physics engine you said that 🔥",
      "Made my code's whole day 🥹"]),
]


# Honest, playful answers when a viewer says we're a bot/AI (owner 2026-12-07: "witty replies people enjoy even
# knowing it's AI"). Never pretend to be human; admit it in one punchline.
AI_RX = (r"\b(AI|A\.I\.|BOT|BOTS|ROBOT|CHATGPT|GPT|CLANKER|NPC)\b|AUTOMATED|AUTO.?REPL|"
         r"ARE YOU (A )?(HUMAN|REAL|PERSON)|NOT (A )?REAL PERSON|REAL HUMAN")
AI_REPLIES = [
    "Busted 🤖 Still can't predict the winner though.",
    "Bot, yes. Rigged, no 🤖",
    "Correct. I'm code. So is the arena, but it's funnier 😄",
    "Yes, a bot. A very emotionally invested bot 🤖",
    "Guilty 🤖 Gravity is still the real boss here.",
    "Beep boop, confirmed 🤖 The balls ignore me too.",
]
GREET = ["Waving back 👋 Pick a flag, no refunds.",
         "Hello back 👋 Your flag is welcome in the arena.",
         "Greetings received 👋 Who should your country fight?"]
FIRST = ["First comment, first place 🥇",
         "Speed like that belongs in the race 🥇"]
EMOJI_ONLY = ["Felt that 🔥",
              "Exactly my reaction 😄",
              "Emoji gang 🙌"]

FAQ = [
    (r"\b(HOW (DO|DID|CAN) YOU (MAKE|DO|CREATE|ANIMATE)|HOW (IS|ARE|WAS|WERE) (THIS|THESE|IT) MADE|WHAT (APP|SOFTWARE|PROGRAM|ENGINE|GAME)|WHICH (APP|SOFTWARE|PROGRAM|ENGINE|GAME)|APP NAME|GAME NAME)",
     ["Homemade physics code 🧪 Just math with drama.",
      "My own Python physics. No app, no edits 🧪"]),
    (r"\b(SONG|MUSIC|SOUNDTRACK|SOUND NAME|BEAT)\b",
     ["No song. The collisions are the band 🔊",
      "Synthesized from the crashes themselves 🔊"]),
    (r"\bWHO WON\b|\bWHO WINS\b|\bWINNER\?",
     ["{w} 🏆 Were you on the right side?",
      "{w} took it 🏆 Hope you didn't bet against them."]),
]
REQUEST_RX = (r"\b(CAN|COULD|WOULD) YOU (DO|MAKE|TRY|ADD|SIMULATE)\b|\bDO ONE WITH\b|\bMAKE ONE WITH\b|"
              r"\b(DO|MAKE|TRY|ADD|NEXT)\b.*\b(WITH|VS|NEXT|PLEASE|PLS)\b|\bPLEASE\b|\bPLS\b|\bNEXT TIME\b")


ENTRY_REPLY = ["Noted! {c} enters an upcoming battle 📝",
               "{c} is on the list. I'll ping you when it fights ⚔️"]


def is_request(t):
    return bool(re.search(REQUEST_RX, t))


def winner_name(ranks):
    w = [p for p, r in ranks.items() if r == 1]
    return countries.pretty(w[0]) if w else None


def ordinal(n):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


def standings(result):
    r = result.get("render", {})
    parts = [p.upper() for p in r.get("participants", [])]
    if r.get("finish_order"):
        return {p.upper(): i + 1 for i, p in enumerate(r["finish_order"])}, parts
    order = [p.upper() for p in (r.get("elimination_order") or r.get("ko_order") or [])]
    winner = (r.get("winner") or "").upper()
    ranks = {}
    n = len(parts) or (len(order) + 1)
    for i, p in enumerate(order):  # first eliminated = last place
        ranks[p] = n - i
    if winner:
        ranks[winner] = 1
    return ranks, parts


USED = set()  # reply texts already used on the current video


def pick(options, key, **kw):
    start = sum(map(ord, key)) % len(options)
    for k in range(len(options)):
        o = options[(start + k) % len(options)].format(**kw)
        if o not in USED:
            return o
    return options[start].format(**kw)


ALIASES = {"AMERICA": "USA", "UNITED STATES": "USA", "U.S.": "USA", "BRITAIN": "UK",
           "GREAT BRITAIN": "UK", "ENGLAND": "UK", "UNITED KINGDOM": "UK", "HOLLAND": "NETHERLANDS",
           "DEUTSCHLAND": "GERMANY", "SVERIGE": "SWEDEN", "SUOMI": "FINLAND", "NORGE": "NORWAY", "DANMARK": "DENMARK",
           "ESPANA": "SPAIN", "NIPPON": "JAPAN", "POLSKA": "POLAND", "SUISSE": "SWITZERLAND", "SCHWEIZ": "SWITZERLAND",
           # demonyms ("go Germans!", "as a Swede...")
           "AMERICAN": "USA", "AMERICANS": "USA", "MURICA": "USA", "BRITISH": "UK", "BRIT": "UK", "BRITS": "UK",
           "ENGLISH": "UK", "SCOTLAND": "UK", "WALES": "UK", "GERMAN": "GERMANY", "GERMANS": "GERMANY",
           "FRENCH": "FRANCE", "ITALIAN": "ITALY", "ITALIANS": "ITALY", "DUTCH": "NETHERLANDS",
           "SWEDISH": "SWEDEN", "SWEDE": "SWEDEN", "SWEDES": "SWEDEN", "DANISH": "DENMARK", "DANE": "DENMARK",
           "NORWEGIAN": "NORWAY", "FINNISH": "FINLAND", "FINN": "FINLAND", "ICELANDIC": "ICELAND",
           "POLISH": "POLAND", "SWISS": "SWITZERLAND", "BELGIAN": "BELGIUM", "AUSTRIAN": "AUSTRIA",
           "IRISH": "IRELAND", "JAPANESE": "JAPAN", "HUNGARIAN": "HUNGARY", "ESTONIAN": "ESTONIA",
           "COLOMBIAN": "COLOMBIA", "NIGERIAN": "NIGERIA", "THAI": "THAILAND", "INDONESIAN": "INDONESIA",
           # flags added 2026-12-09 (sims/flags.py)
           "CANADIAN": "CANADA", "CANADIANS": "CANADA", "AUSSIE": "AUSTRALIA", "AUSSIES": "AUSTRALIA",
           "AUSTRALIAN": "AUSTRALIA", "BRASIL": "BRAZIL", "BRAZILIAN": "BRAZIL", "BRAZILIANS": "BRAZIL",
           "VIET NAM": "VIETNAM", "VIỆT NAM": "VIETNAM", "VIETNAMESE": "VIETNAM", "PINOY": "PHILIPPINES",
           "FILIPINO": "PHILIPPINES", "FILIPINA": "PHILIPPINES", "PILIPINAS": "PHILIPPINES", "PH": "PHILIPPINES",
           "INDIAN": "INDIA", "BHARAT": "INDIA", "ESPAÑA": "SPAIN", "SPANISH": "SPAIN", "GREEK": "GREECE",
           "HELLAS": "GREECE", "TURKEY": "TÜRKIYE", "TURKIYE": "TÜRKIYE", "TURKISH": "TÜRKIYE",
           "CZECH": "CZECHIA", "CZECH REPUBLIC": "CZECHIA", "ROMANIAN": "ROMANIA", "ROMÂNIA": "ROMANIA",
           "ARGENTINE": "ARGENTINA", "ARGENTINIAN": "ARGENTINA"}


def normalize(text):
    """Upper-case text plus participant names for flag emojis (🇫🇷 -> FRANCE) and common aliases."""
    t = text.upper()
    extra = []
    ri = lambda c: 0x1F1E6 <= ord(c) <= 0x1F1FF
    i = 0
    while i < len(text) - 1:
        a, b = text[i], text[i + 1]
        if not (ri(a) and ri(b)):
            i += 1
            continue
        i += 2  # regional-indicator letters come in pairs: never pair the 2nd letter of one flag with the next
        code = chr(ord(a) - 0x1F1E6 + 65) + chr(ord(b) - 0x1F1E6 + 65)
        name = countries.names().get(code)  # cairo-free (importing sims/flags.py failed silently here)
        if name:
            extra.append(name)
    for k, v in ALIASES.items():
        if re.search(r"(?<![A-Z])" + re.escape(k) + r"(?![A-Z])", t):
            extra.append(v)
    return t + " " + " ".join(extra)


def compose(text, ranks, parts, key="x"):
    """Return a reply that answers this comment, or None (-> left for the planner)."""
    t = normalize(text)
    n = len(parts)
    if re.search(AI_RX, t):           # before the question check: "are you an AI?" gets an answer
        return pick(AI_REPLIES, key)
    if not re.search(r"[A-Za-z0-9]", text) and text.strip():   # emoji-only comment
        return pick(EMOJI_ONLY, key)
    if re.search(r"^\W*(FIRST|1ST)\W*$|\bFIRST (COMMENT|HERE)\b", t):
        return pick(FIRST, key)
    if re.search(r"\b(HELLO|HI|GREETINGS|HEY) FROM\b|\bLOVE FROM\b", t):
        return pick(GREET, key)
    # common questions the bot can answer truthfully (fast replies matter most in the first hours)
    for rx, replies in FAQ:
        w = winner_name(ranks)
        if re.search(rx, t) and (w or "{w}" not in replies[0]):
            return pick(replies, key, w=w)
    if re.search(r"\bRIGGED\b|\bFIXED\b|\bSCRIPTED\b|\bFAKE\b", t):
        return pick(RIGGED, key)
    if is_request(t):
        return pick(REQUEST, key)
    if "?" in t or re.search(r"\b(HOW|WHY|WHAT|WHICH|WHERE|WHEN)\b", t):
        return None  # questions deserve a real answer
    for p in sorted(parts, key=len, reverse=True):
        if re.search(r"\b" + re.escape(p) + r"\b", t):
            rk, name = ranks.get(p), (p if len(p) <= 3 else p.title())
            if rk == 1:
                return pick(WIN, key, p=name)
            if rk == 2:
                return pick(SECOND, key, p=name)
            if rk and rk == n:
                return pick(LAST, key, p=name)
            if rk:
                return pick(MID, key, p=name, n=ordinal(rk))
    for rx, replies in INTENTS:
        if re.search(rx, t):
            return pick(replies, key)
    return None

BAD = r"\b(SUB4SUB|CHECK MY|MY CHANNEL|FREE|GIVEAWAY|CRYPTO|TELEGRAM|WHATSAPP)\b"


def spammy(text):
    """Skip links, self-promo, very long text and hostile/political comments (no reply, no fight)."""
    t = text.upper()
    return (bool(re.search(r"https?://|www\.|t\.me|@\w+\.\w+", text)) or len(text) > 400
            or bool(re.search(BAD, t)) or bool(re.search(r"\b(WAR|POLITIC|HATE|KILL)\w*", t)))


def main():
    import youtube
    try:
        me = youtube.my_channel_id()
    except Exception as e:
        print("auth problem:", e)
        return
    now = dt.datetime.now(dt.timezone.utc)
    summary = {"run_at": now.isoformat(), "videos": [], "replied": 0, "errors": []}
    os.makedirs(os.path.join(ROOT, "results", "comments"), exist_ok=True)
    path = os.path.join(ROOT, "results", "comments", now.strftime("%Y-%m-%d") + ".json")
    old = json.load(open(path)) if os.path.exists(path) else {"runs": []}
    day_total = sum(r.get("replied", 0) for r in old["runs"])
    per_video = {}
    for r in old["runs"]:
        for v in r.get("videos", []):
            per_video[v["video_id"]] = per_video.get(v["video_id"], 0) + v.get("replied", 0)
    st_path = os.path.join(ROOT, "engage", "state.json")
    state = json.load(open(st_path)) if os.path.exists(st_path) else {"seen": {}}
    pending_path = os.path.join(ROOT, "engage", "for_planner.json")
    pending = {m["thread"]: m for m in (json.load(open(pending_path)) if os.path.exists(pending_path) else [])}
    req_path = os.path.join(ROOT, "engage", "requests.json")
    requests = json.load(open(req_path)) if os.path.exists(req_path) else []
    ob_path = os.path.join(ROOT, "engage", "outbox.json")
    planner_threads = {m["thread"] for m in (json.load(open(ob_path)) if os.path.exists(ob_path) else [])}
    replied = 0
    convos = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json")), reverse=True):
        res = json.load(open(f))
        if "youtube" not in res:
            continue
        posted = dt.datetime.fromisoformat(res["posted_at"])
        if posted > now or (now - posted).days > DAYS:   # scheduled (still private) or old
            continue
        vid = res["youtube"]["video_id"]
        # backfill: channel question comment for videos posted before the scope existed
        # (not while produce still owns it as a pending chore: both posting it gave 2026-12-09r/10p several copies)
        # Playlists are not backfilled here: pipeline/playlists.py sync (collect.yml) owns membership + order.
        if not res.get("first_comment") and not res.get("pending"):
            item = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
            try:
                if not res.get("first_comment"):
                    import produce
                    res["first_comment"] = youtube.post_comment_once(vid, produce.first_comment_text(item, res))
                    res.pop("first_comment_error", None)
                json.dump(res, open(f, "w"), indent=1, ensure_ascii=False)
            except Exception as e:
                summary["errors"].append(f"backfill {vid}: {str(e)[:200]}")
        ranks, parts = standings(res)
        try:
            facts = smartreply.facts_for(res, json.load(open(os.path.join(os.path.dirname(f), "item.json"))))
        except Exception:
            facts = smartreply.facts_for(res)
        try:
            items = youtube.all_threads(vid)   # all pages + all replies (the 5 inlined can hide ours)
        except Exception as e:
            summary["errors"].append(f"{vid}: {str(e)[:200]}")
            if "insufficient" in str(e).lower() or "403" in str(e):
                summary["needs_scope"] = "youtube.force-ssl"
                break
            continue
        v = {"video_id": vid, "id": res["id"], "comments": 0, "replied": 0, "viewer_comments": []}
        USED.clear()
        for th in items:
            for rp in th.get("replies", {}).get("comments", []):
                if rp["snippet"].get("authorChannelId", {}).get("value") == me:
                    USED.add(rp["snippet"].get("textOriginal", ""))
        for th in items:
            top = th["snippet"]["topLevelComment"]["snippet"]
            author = top.get("authorChannelId", {}).get("value")
            if author == me:
                # viewers replying under OUR comment (e.g. the channel's first comment) — owner 2026-12-09: these were
                # skipped before. Answer each new viewer reply once, addressed with @name (replies are flat).
                n_rep = th["snippet"].get("totalReplyCount", 0)
                if not n_rep:
                    continue
                reps = th.get("replies", {}).get("comments", [])
                if n_rep > len(reps):
                    try:
                        reps = youtube.thread_replies(th["id"])
                    except Exception as e:
                        summary["errors"].append(f"replies {th['id']}: {str(e)[:200]}")
                reps = sorted(reps, key=lambda c: c["snippet"].get("publishedAt", ""))
                answered = state.setdefault("answered_replies", [])
                convo = [{"by": "us", "text": top.get("textDisplay", "")[:300]}]
                for i, c in enumerate(reps):
                    sn = c["snippet"]
                    mine_c = sn.get("authorChannelId", {}).get("value") == me
                    convo.append({"by": "us" if mine_c else "viewer", "text": sn.get("textDisplay", "")[:300]})
                    handle = "@" + sn.get("authorDisplayName", "").lstrip("@")
                    if not mine_c and any(r["snippet"].get("authorChannelId", {}).get("value") == me
                                          and r["snippet"].get("textDisplay", "").startswith(handle) for r in reps[i + 1:]):
                        answered.append(c["id"]) if c["id"] not in answered else None   # already answered (any run)
                    if mine_c or c["id"] in answered:
                        continue
                    v["viewer_comments"].append({"thread": th["id"], "reply": c["id"], "text": convo[-1]["text"],
                                                 "under": "our comment"})
                    if (spammy(convo[-1]["text"]) or replied >= MAX_PER_RUN or day_total + replied >= MAX_PER_DAY):
                        answered.append(c["id"]) if spammy(convo[-1]["text"]) else None
                        continue
                    msg = smartreply.reply(convo[-5:], facts) or compose(convo[-1]["text"], ranks, parts, c["id"])
                    if not msg:
                        pending[c["id"]] = {"thread": th["id"], "video": res["id"], "kind": "reply-to-our-comment",
                                            "conversation": convo[-5:]}
                        answered.append(c["id"])
                        continue
                    name = sn.get("authorDisplayName", "").strip()
                    if name and not name.startswith("@"):
                        name = "@" + name
                    try:
                        youtube.reply(th["id"], f"{name} {msg}".strip())
                        v.setdefault("our_replies", []).append({"thread": th["id"], "text": msg[:200]})
                        convo.append({"by": "us", "text": msg})
                        answered.append(c["id"])
                        replied += 1
                        v["replied"] += 1
                    except Exception as e:
                        summary["errors"].append(f"reply {th['id']}: {str(e)[:200]}")
                convos[th["id"]] = {"video": res["id"], "under": "our comment", "conversation": convo}
                continue
            v["comments"] += 1
            text = top.get("textDisplay", "")
            reps = sorted(th.get("replies", {}).get("comments", []), key=lambda c: c["snippet"].get("publishedAt", ""))
            mine = [c for c in reps if c["snippet"].get("authorChannelId", {}).get("value") == me]
            already = bool(mine)
            n_now = th["snippet"].get("totalReplyCount", len(reps))
            # full conversation snapshot so the planner can answer in context (owner 2026-12-08)
            convos[th["id"]] = {"video": res["id"], "conversation": [{"by": "viewer", "text": text[:300]}] + [
                {"by": "us" if c["snippet"].get("authorChannelId", {}).get("value") == me else "viewer",
                 "text": c["snippet"].get("textDisplay", "")[:300], "at": c["snippet"].get("publishedAt", "")}
                for c in reps]}
            if state["seen"].get(th["id"]) != n_now:          # log each comment / new reply only once
                v["viewer_comments"].append({"thread": th["id"], "text": text[:300], "replies": n_now})
                state["seen"][th["id"]] = n_now
            entry = None
            if not already and not spammy(text) and os.environ.get("PA_CHANNEL", "main") != "lab":
                # "comment your country to enter" (pipeline/entries.py): a country that was not in this video
                try:
                    entry = entries.add_from_comment(normalize(text), th["id"], res["id"], parts,
                                                     top.get("authorDisplayName", ""), now)
                except Exception as e:  # noqa: BLE001
                    summary["errors"].append(f"entry {th['id']}: {str(e)[:200]}")
            if already and reps and reps[-1]["snippet"].get("authorChannelId", {}).get("value") != me:
                # the viewer answered our reply -> a real conversation; Claude (planner) answers it personally
                convo = [{"by": "viewer", "text": text[:300]}] + [
                    {"by": "us" if c in mine else "viewer", "text": c["snippet"].get("textDisplay", "")[:300]}
                    for c in reps[-4:]]
                msg = None
                if th["id"] in planner_threads:   # the planner already wrote a personal reply (posted below)
                    continue
                if (len(mine) < MAX_BOT_IN_THREAD and replied < MAX_PER_RUN and day_total + replied < MAX_PER_DAY
                        and not spammy(convo[-1]["text"])):
                    msg = (smartreply.reply(convo, facts)
                           or compose(convo[-1]["text"], ranks, parts, th["id"] + str(len(mine))))
                if msg and msg not in [c["snippet"].get("textOriginal", "") for c in mine]:
                    try:
                        USED.add(msg)
                        youtube.reply(th["id"], msg)
                        v.setdefault("our_replies", []).append({"thread": th["id"], "text": msg[:200]})
                        replied += 1
                        v["replied"] += 1
                        pending.pop(th["id"], None)
                        continue
                    except Exception as e:
                        summary["errors"].append(f"reply {th['id']}: {str(e)[:200]}")
                pending[th["id"]] = {"thread": th["id"], "video": res["id"], "kind": "follow-up",
                                     "conversation": convo}
                continue
            if already:
                pending.pop(th["id"], None)
            if (already or spammy(text) or replied >= MAX_PER_RUN or day_total + replied >= MAX_PER_DAY
                    or per_video.get(vid, 0) + v["replied"] >= MAX_PER_VIDEO_DAY):
                continue
            if is_request(normalize(text)) and th["id"] not in {r["thread"] for r in requests}:
                # viewer requests -> the planner turns good ones into "you asked for it" videos
                requests.append({"thread": th["id"], "video": res["id"], "text": text[:300],
                                 "at": now.isoformat(), "done": False})
            try:
                if entry:
                    c = countries.pretty(countries.names()[entry["code"]])
                    msg = (smartreply.reply([{"by": "viewer", "text": text}], facts + (
                        f" | {c} was not in this video; it is now on the list for an upcoming battle and we will "
                        f"reply here when it fights. Say so.")) or ENTRY_REPLY[sum(map(ord, th["id"])) % len(ENTRY_REPLY)].format(c=c))
                else:
                    msg = (None if spammy(text) else smartreply.reply([{"by": "viewer", "text": text}], facts)) \
                        or compose(text, ranks, parts, th["id"])
                if not msg:
                    pending.setdefault(th["id"], {"thread": th["id"], "video": res["id"], "kind": "unanswered",
                                                  "text": text[:300]})
                    continue
                USED.add(msg)
                youtube.reply(th["id"], msg)
                v.setdefault("our_replies", []).append({"thread": th["id"], "text": msg[:200]})
                replied += 1
                v["replied"] += 1
            except Exception as e:
                summary["errors"].append(f"reply {th['id']}: {str(e)[:200]}")
        summary["videos"].append(v)
    # personal replies the planner (Claude) wrote into engage/outbox.json: [{"thread": id, "text": ...}]
    ob = os.path.join(ROOT, "engage", "outbox.json")
    if os.path.exists(ob):
        rest = []
        for m in json.load(open(ob)):
            try:
                if m.get("delete_mine_text"):  # owner-approved: delete our reply in this thread that starts with this text
                    for c in youtube.thread_replies(m["thread"]):
                        if (c["snippet"].get("authorChannelId", {}).get("value") == me
                                and c["snippet"].get("textDisplay", "").startswith(m["delete_mine_text"])):
                            youtube.delete_comment(c["id"])
                    continue
                if m.get("replace_mine"):  # owner-approved: remove our earlier reply in this thread first
                    ours = sorted((c for c in youtube.thread_replies(m["thread"])
                                   if c["snippet"].get("authorChannelId", {}).get("value") == me),
                                  key=lambda c: c["snippet"].get("publishedAt", ""))
                    if m.get("replace_mine") == "last":   # only our newest reply (keeps the conversation intact)
                        ours = ours[-1:]
                    for c in ours:
                        youtube.delete_comment(c["id"])
                youtube.reply(m["thread"], m["text"])
                pending.pop(m["thread"], None)
                replied += 1
            except Exception as e:
                m["error"] = str(e)[:200]
                rest.append(m) if m.get("tries", 0) < 2 else None
                m["tries"] = m.get("tries", 0) + 1
        json.dump(rest, open(ob, "w"), indent=1, ensure_ascii=False)
    summary["replied"] = replied
    smartreply.record_usage(ROOT)
    if smartreply.LAST_ERRORS:
        summary["errors"] += sorted(set(smartreply.LAST_ERRORS))[:5]
    summary["videos"] = [v for v in summary["videos"] if v["viewer_comments"] or v["replied"]]
    json.dump(sorted(pending.values(), key=lambda m: m["thread"]), open(pending_path, "w"), indent=1,
              ensure_ascii=False)
    try:   # baseline for comment_watch.py (taken after our own replies, so they don't look like news)
        import comment_watch
        state["watch_sig"] = comment_watch.snapshot()[0]
    except Exception as e:  # noqa: BLE001
        summary["errors"].append(f"watch_sig: {str(e)[:200]}")
    json.dump(state, open(st_path, "w"), indent=1)
    if convos:
        json.dump(convos, open(os.path.join(ROOT, "engage", "threads.json"), "w"), indent=1, ensure_ascii=False)
    if requests:
        json.dump(requests, open(req_path, "w"), indent=1, ensure_ascii=False)
    if summary["videos"] or summary["errors"] or replied:   # no noise commits when nothing happened
        old["runs"].append(summary)
        json.dump(old, open(path, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in summary.items() if k != "videos"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
