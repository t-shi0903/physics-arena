"""Every 3D lab experiment has its OWN punchline that fits what the variable does when pushed too far (owner
2026-12-19: "毎回爆破落ちじゃなくて ... 柔らかすぎて液体みたいになっちゃう、大きすぎて垂れちゃう ... その時の形式とか変数とか
状況に合わせて"). A new experiment in sims/lab3d.EXPERIMENTS must add a sims/lab3d_burst.FINALE entry with a kind
(burst / melt / sag / flatten / exit) and an outcome word; the lineup must not fall back to one kind."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sims"))
import lab3d as L  # noqa: E402
import lab3d_burst as B  # noqa: E402

missing = [e for e in L.EXPERIMENTS if e not in B.FINALE]
assert not missing, f"experiments without a punchline (lab3d_burst.FINALE): {missing}"
for e, f in B.FINALE.items():
    assert f.get("kind") in B.KINDS, f"FINALE[{e!r}] kind {f.get('kind')!r} not in {B.KINDS}"
    assert f.get("word", "").endswith("!") and len(f["word"]) <= 8, f"FINALE[{e!r}] word must be a short outcome word"
    for st, o in f.get("by_stage", {}).items():
        assert set(o) <= {"kind", "word"} and o.get("kind", f["kind"]) in B.KINDS, f"FINALE[{e!r}].by_stage[{st!r}]"
    if f["kind"] in B.GOO:
        assert f["kind"] in B.GOO and all(k in B.GOO[f["kind"]] for k in ("visc", "coh", "fric", "drag", "start"))
kinds = [f["kind"] for f in B.FINALE.values()]
top = max(kinds.count(k) for k in set(kinds))
assert top <= len(kinds) // 2, f"one punchline kind dominates the lineup: {kinds}"
assert len(set(f["word"] for f in B.FINALE.values())) >= 5, "outcome words too alike"
print("lab3d finale check OK:", ", ".join(f"{e}={f['kind']}/{f['word']}" for e, f in B.FINALE.items()))
