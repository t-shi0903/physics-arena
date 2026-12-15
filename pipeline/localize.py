"""Translated titles + descriptions for every video and playlist (YouTube `localizations`).

Why (2026-12-10, owner: "do everything Claude can do"): a viewer whose YouTube language is Spanish sees our title
and description in Spanish, in search, suggested videos and the Shorts player. Our videos have no speech, so the
title/description are the only language barrier. Views from every country count toward YPP; ad money is highest in
the US/UK/EU, so the language list mixes the biggest non-English audiences we already reach (results/latest.json
by_country_28d on 2026-12-10: ID, VN, PH, BR, JP, KR, IN, AR, TR) with the high-RPM European markets (DE, FR, IT).
Change LANGS from the data (by_country_28d), not by taste.

How:
- Text is translated line by line (cheapest Claude model, ~0.1 cent per video) and cached in
  results/translations.json, so fixed lines (CTA, subscribe line) are translated once for all videos.
  URLs, hashtags, flag-emoji lines and chapter timestamps are never sent; they are kept exactly.
- At upload produce.py puts the localizations into the upload request (no extra quota).
- sync() (collect.yml, twice a day) re-applies them when a description changed after upload (Next/Previous
  episode links, long-form promo), and backfills old videos. 50 quota units per video update, so it is budgeted.
- Without ANTHROPIC_API_KEY nothing is translated and nothing breaks (videos stay English-only).

Usage: python pipeline/localize.py sync [budget_units]   |   python pipeline/localize.py demo
"""
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# code: language name for the prompt. YouTube i18nLanguages codes.
LANGS = {
    "es": "Spanish (Latin American, neutral)",
    "pt": "Portuguese (Brazilian)",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "hi": "Hindi",
    "tr": "Turkish",
    "ar": "Arabic",
}
CACHE = os.path.join(ROOT, "results", "translations.json")
STATE = os.path.join(ROOT, "results", "localized.json")
MODEL = "claude-haiku-5-5"
URL = re.compile(r"((?:https?://|@[A-Za-z0-9])\S*.*)$")   # links and @channel handles stay as they are
TS = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?\s+)(.*)$")
LETTERS = re.compile(r"[A-Za-z]{2,}")

STYLE = ("You translate YouTube titles and description lines for a physics-simulation channel (balls with country "
         "flags fight, race and survive in arenas). Audience: kids and teens who love fast, exciting videos. "
         "Write natural, punchy, native-sounding text (not literal), keep the same meaning and energy, keep every "
         "emoji, number, arrow and symbol, keep 'Physics Arena', 'Physics Lab 3D' and 'World League' as names (you may add a short "
         "translation in brackets only if it reads naturally), translate country names. Never add new claims.")


def _load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def split_line(line):
    """(prefix_kept, text_to_translate, suffix_kept); text '' = keep the whole line as it is."""
    s = line.rstrip()
    if not s or not LETTERS.search(s):
        return line, "", ""
    if all(w.startswith("#") for w in s.split()):          # hashtag line
        return line, "", ""
    pre, suf = "", ""
    m = TS.match(s)
    if m:                                                  # chapter "1:23 Grand final"
        pre, s = m.group(1), m.group(2)
    m = URL.search(s)
    if m:                                                  # "⏮ Previous: Matchday 4 → https://..."
        suf, s = m.group(1), s[:m.start()]
        gap = s[len(s.rstrip()):]
        suf, s = gap + suf, s.rstrip()
    if not LETTERS.search(s):
        return line, "", ""
    return pre, s, suf


def _claude(lines):
    """{lang: [translation per line]} for the given lines (one call)."""
    import anthropic
    client = anthropic.Anthropic(timeout=120.0)
    langs = ", ".join(f"{k} = {v}" for k, v in LANGS.items())
    prompt = ("Translate each line into every language below. Return ONLY a JSON object: keys are the language "
              "codes, values are arrays with exactly one translated string per input line, same order. Keep each "
              f"translation to one line.\nLanguages: {langs}\nLines (JSON array):\n"
              + json.dumps(lines, ensure_ascii=False))
    r = client.messages.create(model=MODEL, max_tokens=16000, thinking={"type": "disabled"},
                               system=STYLE, messages=[{"role": "user", "content": prompt}])
    try:
        import smartreply   # share the prepaid-credit ledger with the comment replies
        smartreply.USAGE["calls"] += 1
        smartreply.USAGE["input_tokens"] += r.usage.input_tokens
        smartreply.USAGE["output_tokens"] += r.usage.output_tokens
    except Exception:  # noqa: BLE001
        pass
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    text = text[text.find("{"): text.rfind("}") + 1]
    out = json.loads(text)
    good = {}
    for code in LANGS:
        arr = out.get(code)
        if isinstance(arr, list) and len(arr) == len(lines) and all(isinstance(x, str) and x.strip() for x in arr):
            good[code] = [" ".join(x.split("\n")).strip() for x in arr]
    return good


def ensure(texts, cache=None):
    """Translate every text not yet in the cache (chunks of 20). Returns the cache (also saved)."""
    cache = _load(CACHE, {}) if cache is None else cache
    todo = [t for t in dict.fromkeys(texts) if t and any(c not in cache.get(t, {}) for c in LANGS)]
    if not todo or not os.environ.get("ANTHROPIC_API_KEY"):
        return cache
    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        try:
            tr = _claude(chunk)
        except Exception as e:  # noqa: BLE001  (never block a post over translations)
            print("translation failed:", str(e)[:200])
            continue
        for code, arr in tr.items():
            for src, dst in zip(chunk, arr):
                cache.setdefault(src, {})[code] = dst
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(cache, open(CACHE, "w"), indent=0, ensure_ascii=False, sort_keys=True)
    try:
        import smartreply
        smartreply.record_usage(ROOT)
    except Exception:  # noqa: BLE001
        pass
    return cache


def texts_of(title, description):
    out = [title]
    for line in (description or "").split("\n"):
        _, t, _ = split_line(line)
        if t:
            out.append(t)
    return out


def build(title, description, cache):
    """{lang: {title, description}} for every language whose translations are all cached."""
    locs = {}
    for code in LANGS:
        tt = cache.get(title, {}).get(code)
        if not tt:
            continue
        lines, ok = [], True
        for line in (description or "").split("\n"):
            pre, t, suf = split_line(line)
            if not t:
                lines.append(line)
                continue
            tr = cache.get(t, {}).get(code)
            if not tr:
                ok = False
                break
            lines.append(pre + tr + suf)
        if ok:
            locs[code] = {"title": tt[:100], "description": "\n".join(lines)[:5000]}
    return locs


def for_upload(title, description):
    """Localizations for a new upload (translates what is missing). {} if translation is unavailable."""
    try:
        cache = ensure(texts_of(title, description))
        return build(title, description, cache)
    except Exception as e:  # noqa: BLE001
        print("localizations skipped:", e)
        return {}


def digest(title, description, locs):
    return hashlib.sha1(json.dumps([title, description, locs], ensure_ascii=False, sort_keys=True)
                        .encode()).hexdigest()[:16]


def video_ids():
    ids = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        r = _load(f, {})
        vid = (r.get("youtube") or {}).get("video_id")
        if vid and not r.get("withdrawn"):
            ids.append(vid)
    return ids


def sync(budget=1000):
    """Make every video's localizations match its current title/description. Spends at most `budget` quota
    units (videos.list = 1 per 50, videos.update = 50). Newest videos first."""
    import youtube
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("no ANTHROPIC_API_KEY: localization skipped")
        return {"skipped": "no key"}
    ids = list(reversed(video_ids()))
    spent = (len(ids) + 49) // 50
    meta = youtube.videos_meta(ids)
    cache = ensure([t for v in meta.values() for t in texts_of(v["snippet"]["title"], v["snippet"].get("description"))])
    state = _load(STATE, {})
    done, errors = [], []
    for vid in ids:
        v = meta.get(vid)
        if not v:
            continue
        sn = v["snippet"]
        locs = build(sn["title"], sn.get("description", ""), cache)
        if not locs:
            continue
        have = v.get("localizations") or {}
        if all(have.get(c) == locs[c] for c in locs) and sn.get("defaultLanguage"):
            state[vid] = digest(sn["title"], sn.get("description", ""), locs)
            continue
        if spent + 50 > budget:
            break
        try:
            youtube.set_localizations(vid, sn, {**have, **locs})
            spent += 50
            state[vid] = digest(sn["title"], sn.get("description", ""), locs)
            done.append(vid)
        except Exception as e:  # noqa: BLE001
            spent += 50
            errors.append(f"{vid}: {str(e)[:150]}")
            if "quotaExceeded" in str(e):
                break
    json.dump(state, open(STATE, "w"), indent=1, sort_keys=True)
    out = {"updated": done, "errors": errors, "units": spent, "videos": len(ids)}
    print(json.dumps(out))
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if cmd == "sync":
        sync(int(sys.argv[2]) if len(sys.argv) > 2 else 1000)
    else:   # demo: show how one description is split (no API call unless a key is set)
        d = ("⏮ Previous: Matchday 4 → https://youtube.com/shorts/abc\n8 countries in a lava race. Which country wins?"
             "\n\n0:00 Start\n1:23 Grand final\n🇺🇸 🇬🇧 🇩🇪\n🔔 Subscribe to follow the league.\n#physics #shorts")
        for line in d.split("\n"):
            print(repr(split_line(line)))
        if os.environ.get("ANTHROPIC_API_KEY"):
            print(json.dumps(for_upload("Don't hold the bomb · Matchday 4", d), ensure_ascii=False, indent=1)[:3000])
