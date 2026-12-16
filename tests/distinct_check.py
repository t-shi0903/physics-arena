"""Checks of the 'clearly different' rule (pipeline/distinct.py; owner 2026-12-15). Run: python tests/distinct_check.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
import distinct as d  # noqa: E402


def it(i, sim, **spec):
    return {"id": i, "sim": sim, "spec": spec}


ring = it("a", "shrinking_arena", exits=2, gravity=650, spin_deg_per_s=55, countries=["US"])
ring2 = it("b", "shrinking_arena", exits=2, gravity=650, spin_deg_per_s=55, participants="colors", n=12)
bomb = it("c", "bomb_tag", twists=["giant", "vortex"])
assert d.problems(ring2, [ring, bomb]), "colours/n changes alone must not count"
assert d.problems(ring2, [ring]), "same format back to back"
sw, mr, te = it("x", "sword_battle", n=6), it("y", "marble_race"), it("z", "territory_war")
assert not d.problems(it("e", "shrinking_arena", exits=3, gravity=300), [ring, bomb, sw, mr]), "new ring rule is different"
assert d.problems(it("e2", "shrinking_arena", exits=3, gravity=300), [ring, bomb, sw]), "R3: same format 3 videos ago"
assert d.problems(it("f", "bomb_tag", twists=["vortex"]), [bomb, ring, sw, mr]), "subset twist = slightly different"
assert not d.problems(it("g", "bomb_tag"), [bomb, ring, sw, mr]), "plain is not inside a twist set"
assert not d.problems(it("h", "bomb_tag", twists=["bumpers"]), [bomb, ring, sw, mr])
assert any(p.startswith("R5") for p in d.problems(it("h1", "bomb_tag", twists=["laser"]), [bomb, ring, sw, mr])), \
    "R5: retired (unreadable) twist, owner 2026-12-16"
assert d.problems(it("h2", "bomb_tag", twists=["bumpers", "giant"]), [ring, sw, mr]), "R4: one simple rule per video"
assert not d.problems(it("m2", "marble_race", layout="windmill"), [mr, ring, sw, te] * 1 + [bomb, ring, sw, te])
assert d.problems(it("m3", "marble_race"), [mr, ring, sw, te, bomb]), "same (classic) course within the window"
assert d.problems(it("h3", "bomb_tag"), [bomb, ring, sw, mr, bomb, te], soft=True), "R3 soft: 3rd in 9"
l1 = it("l1", "lab3d", exp="softness", obstacle="pole", shape="sphere")
assert d.problems(it("l2", "lab3d", exp="softness", obstacle="pole", shape="box"), [l1]), "cube vs ball is not different"
assert d.problems(it("l3", "lab3d", exp="softness", obstacle="pins"), [l1]), "lab: same experiment back to back"
assert not d.problems(it("l4", "lab3d", exp="gravity", obstacle="pole"), [l1])
assert d.problems(it("s2", "sword_battle", n=2, growth=1.12), [it("s1", "sword_battle", n=2, growth=1.12), ring])
assert not d.problems(it("s3", "sword_battle", n=6, growth=1.12), [it("s1", "sword_battle", n=2), ring, mr, te])
print("distinct rule OK")
