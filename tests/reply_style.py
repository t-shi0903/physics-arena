"""Owner 2026-12-08: replies and first comments must be short and witty. Checks length of every reply template
and every queued meta.first_comment. Run: python tests/reply_style.py"""
import glob, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline")); sys.path.insert(0, os.path.join(ROOT, "scripts"))
import engage, metadata  # noqa: E402

MAX_REPLY, MAX_FIRST = 60, 110   # characters (with placeholders filled by a long name)
bad = []
lists = [engage.WIN, engage.SECOND, engage.LAST, engage.MID, engage.RIGGED, engage.REQUEST, engage.AI_REPLIES,
         engage.GREET, engage.FIRST, engage.EMOJI_ONLY, engage.ENTRY_REPLY] + [r for _, r in engage.INTENTS] + [r for _, r in engage.FAQ]
for opts in lists:
    for o in opts:
        t = o.format(p="Netherlands", n="10th", w="Netherlands", c="Netherlands")
        if len(t) > MAX_REPLY:
            bad.append(f"reply too long ({len(t)}): {t}")
for o in metadata.FALLBACK_COMMENTS:
    if len(o) > MAX_FIRST:
        bad.append(f"fallback first comment too long ({len(o)}): {o}")
for f in sorted(glob.glob(os.path.join(ROOT, "queue", "*", "item.json"))):
    fc = json.load(open(f)).get("meta", {}).get("first_comment", "")
    if len(fc) > MAX_FIRST:
        bad.append(f"{f}: first_comment too long ({len(fc)})")
# replies must still answer what the viewer said
assert engage.compose("Ahh almost almost", {}, []) in engage.INTENTS[0][1]
assert engage.compose("I can tell your an ai lmao", {}, []) in engage.AI_REPLIES
import entries  # noqa: E402
for o in entries.TEMPLATES:
    if len(o.format(c="Netherlands")) > MAX_REPLY:
        bad.append(f"entry notice too long: {o}")
print("\n".join(bad) or "reply style OK")
sys.exit(1 if bad else 0)
