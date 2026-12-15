"""Think up a reply to each viewer comment from what they said and the conversation so far (owner 2026-12-08:
"毎回返信を考えて答えれるように"). Used by engage.py before the fixed templates.

Uses the Claude API (Claude Haiku 5.5, thinking off, ~0.01 yen per reply) when the ANTHROPIC_API_KEY repository
secret is set (owner added it 2026-12-08 with $5 prepaid; separate from the owner's claude.ai plan). Spend is logged
in engage/api_usage.json and health.py warns when the estimate nears the credit. Without the key, or if the call fails, engage.py falls back to
its fixed templates. (GitHub Models was tried 2026-12-08: every call from Actions returned a plain "OK", unusable.) A reply is rejected (-> None) if it is long, has a link/@handle, or the
model says SKIP (spam, hostility, politics).

Dry run: python pipeline/smartreply.py   (prints replies for sample conversations; used by ops-reply-test.yml)
"""
import json
import os
import re

MAX_CHARS = 120
STYLE = """You write replies for the YouTube channel "Physics Arena" (short physics-simulation battles: countries or
colors as balls/swords/marbles; the winner is decided by real physics code, nothing scripted).

Write ONE reply to the viewer's latest message, in the viewer's language (English if unsure).
Style: a quick, witty one-liner, like a funny friend. HARD LIMIT: 12 words / 80 characters, one sentence (two only if
tiny), at most 1 emoji. Shorter is funnier.
- Actually respond to what they said, and to the conversation so far (don't repeat our earlier lines).
- Punchline first. Never explain how the channel works unless they ask, and then in a few words.
- Don't end with a question every time; only if it's genuinely fun.
- If asked whether you're a bot/AI: admit it honestly, with a joke. Never pretend to be human.
- Use the facts below (placings) only if relevant; never invent results, dates or promises.
- Requests ("do X vs Y"): react with enthusiasm, but don't promise a date.
- Never mock a country or nationality; tease the physics, the luck, or yourself.
- If the message is spam, hateful, political, sexual or about war: output exactly SKIP.
Output only the reply text."""

# Second channel "Physics Lab 3D" (PA_CHANNEL=lab, owner 2026-12-14): single-object 3D experiments, no battles.
LAB_STYLE = STYLE.replace(
    '''"Physics Arena" (short physics-simulation battles: countries or
colors as balls/swords/marbles; the winner is decided by real physics code, nothing scripted).''',
    '''"Physics Lab 3D" (short 3D physics experiments: one setting such as
softness, bounciness or gravity goes from 0% to 100% on the same object; real physics code, rendered in Blender).'''
).replace("Use the facts below (placings) only", "Use the facts below (experiment, values) only").replace(
    "Never mock a country or nationality; tease the physics, the luck, or yourself.",
    "Tease the physics, the object, or yourself. Viewers asking for an experiment: love it, no date promises.")
if os.environ.get("PA_CHANNEL", "main") == "lab":
    STYLE = LAB_STYLE


def _prompt(convo, facts):
    lines = [f"{'VIEWER' if m['by'] == 'viewer' else 'US (channel)'}: {m['text']}" for m in convo]
    return f"Video facts: {facts}\n\nConversation (oldest first):\n" + "\n".join(lines) + "\n\nReply to the last VIEWER message."


def _clean(text):
    if not text:
        return None
    t = text.strip().strip('"').strip()
    if t.upper().startswith("SKIP") or len(t) > MAX_CHARS or "\n" in t:
        return None
    if re.search(r"https?://|www\.|@\w", t):
        return None
    return t


# Cost (owner 2026-12-08: "API料金削減"): cheapest model, thinking off, short prompt, tiny output cap.
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6     # USD per token (prompts under 100K tokens)
USAGE = {"calls": 0, "input_tokens": 0, "output_tokens": 0}


def _claude(prompt):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    import anthropic
    client = anthropic.Anthropic(timeout=30.0)
    r = client.messages.create(
        model=MODEL,
        max_tokens=100,
        thinking={"type": "disabled"},
        output_config={"effort": "low"},
        system=STYLE,
        messages=[{"role": "user", "content": prompt}],
    )
    USAGE["calls"] += 1
    USAGE["input_tokens"] += r.usage.input_tokens
    USAGE["output_tokens"] += r.usage.output_tokens
    if r.stop_reason in ("refusal", "max_tokens"):
        return None
    return "".join(b.text for b in r.content if b.type == "text")


def usd(u):
    return u.get("input_tokens", 0) * PRICE_IN + u.get("output_tokens", 0) * PRICE_OUT


def record_usage(root):
    """Add this run's API usage to engage/api_usage.json (health.py warns before the prepaid credit runs out)."""
    if not USAGE["calls"]:
        return
    path = os.path.join(root, "engage", "api_usage.json")
    led = json.load(open(path)) if os.path.exists(path) else {
        "credit_usd": 5.0, "credit_since": "2026-12-08", "calls": 0, "input_tokens": 0, "output_tokens": 0}
    for k in ("calls", "input_tokens", "output_tokens"):
        led[k] = led.get(k, 0) + USAGE[k]
    led["spent_usd_est"] = round(usd(led), 4)
    json.dump(led, open(path, "w"), indent=1)


LAST_ERRORS = []


def reply(convo, facts):
    """convo: [{"by": "viewer"|"us", "text": ...}] oldest first, last one from the viewer. Returns text or None."""
    prompt = _prompt(convo, facts)
    for fn in (_claude,):
        try:
            out = _clean(fn(prompt))
            if out:
                return out
        except Exception as e:  # provider down / rate-limited -> next provider, then templates
            LAST_ERRORS.append(f"{fn.__name__}: {str(e)[:200]}")
    return None


def facts_for(result, item=None):
    """One line of video facts for the prompt: title, rule, final placings."""
    if (item or {}).get("sim") == "lab3d_long":
        return (f"title: {item.get('meta', {}).get('title', '')}; a long 3D compilation: "
                + "; ".join(f"{e['exp']} on a {e['shape']} hitting {e['obstacle']}" for e in item["spec"]["experiments"])
                + "; each swept 0-100% in 10% steps; no winner")
    if (item or {}).get("sim") == "lab3d":   # 3D lab: what was swept and over which values
        sp = item.get("spec", {})
        return (f"title: {item.get('meta', {}).get('title', '')}; experiment: {sp.get('exp')} swept over "
                f"{sp.get('values')} on a {sp.get('shape', 'box')} hitting {sp.get('obstacle')}; no winner, it is an experiment")
    r = result.get("render", {})
    order = r.get("finish_order") or list(reversed(r.get("elimination_order") or r.get("ko_order") or []))
    if r.get("winner") and (not order or order[0] != r["winner"]):
        order = [r["winner"]] + [p for p in order if p != r["winner"]]
    title = (item or {}).get("meta", {}).get("title") or result.get("youtube", {}).get("title", "")
    places = ", ".join(f"{i + 1}. {p}" for i, p in enumerate(order[:12]))
    return f"title: {title}; placings (1 = winner): {places or 'unknown'}"


if __name__ == "__main__":
    samples = [
        [{"by": "viewer", "text": "Ahh almost almost"}],
        [{"by": "viewer", "text": "Ahh almost almost"}, {"by": "us", "text": "Right?? So close it hurts 😅"},
         {"by": "viewer", "text": "I can tell your an ai lmao should be obvious"},
         {"by": "viewer", "text": "What's 2+2?"}],
        [{"by": "viewer", "text": "Germany got robbed 😭"}],
        [{"by": "viewer", "text": "do brazil vs argentina next"}],
        [{"by": "viewer", "text": "how is this made?"}],
    ]
    facts = "title: 8 countries enter. Only 1 survives.; placings (1 = winner): 1. USA, 2. Germany, 3. France, 8. Japan"
    for c in samples:
        print(json.dumps(c[-1]["text"], ensure_ascii=False), "->", reply(c, facts))
    print("errors:", LAST_ERRORS)
    print("usage:", USAGE, f"= ${usd(USAGE):.5f} for {USAGE['calls']} replies")
