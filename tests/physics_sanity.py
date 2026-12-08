"""Physics sanity check for all sims on a set of seeds and for every queued item."""
import glob, json, os, sys
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "sims"))
import importlib

bad = 0
import shrinking_arena as sa
for seed in range(8):
    for spec in ({"seed": seed, "gap_deg": 15}, {"seed": seed, "gap_deg": 20, "participants": "countries", "n": 12, "exits": 2}):
        r = sa.sanity(spec)
        # untuned seeds: judge physics only (no tunneling / pull-back). Pacing and climax depend on prepare()'s
        # tuning and are checked below for every queued item, exactly as the produce gate does.
        if r["max_extra_jump_px"] > 4 or r["pulled_back"]:
            bad += 1
            print("NG", spec, r)
for f in sorted(glob.glob(os.path.join(ROOT, "queue", "*", "item.json"))):
    it = json.load(open(f))
    if it.get("format") == "long":  # long-form sims are checked game by game during render (produce gate)
        print(it["id"], "skip (long-form)")
        continue
    mod = importlib.import_module(it["sim"])
    spec = dict(it["spec"])
    if spec.get("league"):   # league items get their countries/matchday at post time (produce.py)
        sys.path.insert(0, os.path.join(ROOT, "pipeline"))
        import league
        spec, _ = league.prepare_spec(it, spec)
    sp = mod.prepare(spec) if hasattr(mod, "prepare") else it["spec"]
    r = mod.sanity(sp)
    print(it["id"], "ok" if r["ok"] else "NG", r)
    bad += not r["ok"]
print("NG seeds:", bad)
sys.exit(1 if bad else 0)
