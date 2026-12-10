"""Flag respect rule (CLAUDE.md, owner 2026-12-10): static checks that every sim keeps flags upright and whole,
eliminations never burst a flag into flag-coloured debris, and sensitive pairs never meet in one video.
    python tests/flag_respect.py   (no rendering, ~1 s)"""
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sims"))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
bad = []
for f in glob.glob(os.path.join(ROOT, "sims", "*.py")) + glob.glob(os.path.join(ROOT, "pipeline", "*.py")):
    src = open(f, encoding="utf-8").read()
    name = os.path.relpath(f, ROOT)
    for m in re.finditer(r"\.burst\([^\n]*flag_colors", src):
        bad.append(f"{name}: flag-coloured burst (use FX.knockout / KO_SPARKS): {m.group(0)[:80]}")
    if re.search(r"move_to\(x - (\w+), y - \1\); ctx\.line_to\(x \+ \1, y \+ \1\)", src):
        bad.append(f"{name}: X drawn over a flag disc (use a ring outside it)")
    if re.search(r"rotate\([^)]*\)\s*\n\s*draw_flag", src):
        bad.append(f"{name}: flag drawn rotated")
    for w in ("TERRITORY WAR", "CONQUER", "INVADE", "BLOWN UP", "LAND GRAB", "BLITZ"):
        for m in re.finditer(rf'"[^"\n]*{w}[^"\n]*"', src, re.I):
            bad.append(f"{name}: war/conquest wording on screen or in text: {m.group(0)}")

import flags  # noqa: E402
import variety  # noqa: E402
assert flags.conflicts(["RU", "UA"]) and flags.conflicts(["GR", "TR"]) and not flags.conflicts(["US", "GB"])
assert any({"GR", "TR"} == g for g in variety.similar()), "variety must avoid sensitive pairs"
for k in ("SA", "AF", "IR", "IQ", "PS", "KP", "TW", "XK"):
    if k in flags.FLAGS:
        bad.append(f"flags.FLAGS has {k}: religious-script or disputed flag")
import league  # noqa: E402
if flags.conflicts(league.ROSTER):
    bad.append(f"league roster has a conflicting pair: {flags.conflicts(league.ROSTER)}")
import json  # noqa: E402
for f in glob.glob(os.path.join(ROOT, "queue*", "*", "item.json")):
    if "queue_rejected" in f:
        continue
    it = json.load(open(f))
    c = (it.get("spec") or {}).get("countries") or []
    if flags.sensitive(c):
        bad.append(f"{os.path.relpath(f, ROOT)}: sensitive pair {flags.sensitive(c)}")
    t = json.dumps(it.get("meta", {}))
    if re.search(r"territory war|conquer|invad|blown up", t, re.I):
        bad.append(f"{os.path.relpath(f, ROOT)}: war/conquest wording in meta")
print("\n".join(bad) or "flag respect: OK")
sys.exit(1 if bad else 0)
