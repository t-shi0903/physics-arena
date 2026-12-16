"""Every live twist (sims/engine.py TWISTS minus RETIRED_TWISTS) has a readability card in pipeline/effects.py
(owner 2026-12-16: only effects a muted first-time viewer can read, and they act to the end of the video)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
import effects  # noqa: E402

live = effects.live_twists()
missing = [t for t in live if t not in effects.CARDS]
assert not missing, f"live twists without an effects.CARDS entry: {missing}"
for t in live:
    c = effects.CARDS[t]
    for k in ("since", "seen", "says", "end"):
        assert c.get(k), f"effects.CARDS[{t!r}] lacks {k!r}"
assert "spinner" in live and "orbit" in live
print("effects check OK:", ", ".join(live))
