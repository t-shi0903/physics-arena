"""Checks for pipeline/early.py (early-stall watch) and the twist-aware cold open. Fast, no network, no render."""
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "pipeline"), os.path.join(ROOT, "sims")]
import early  # noqa: E402

now = dt.datetime(2026, 12, 13, 9, tzinfo=dt.timezone.utc)
at = lambda h: (now - dt.timedelta(hours=h)).isoformat()   # noqa: E731

# ledger rules: 2 stalls or stall + weak -> AVOID; one stall -> PROBATION for PROBATION_DAYS, lifted by a later ok
assert early.verdict({"videos": [("a", "bad", at(5)), ("b", "bad", at(1))], "bad": 2, "weak": 0, "ok": 0}, now)[0] == "AVOID"
assert early.verdict({"videos": [("a", "weak", at(50)), ("b", "bad", at(5))], "bad": 1, "weak": 1, "ok": 0}, now)[0] == "AVOID"
v, until = early.verdict({"videos": [("a", "bad", at(5))], "bad": 1, "weak": 0, "ok": 0}, now)
assert v == "PROBATION" and until == "2026-12-23", (v, until)
assert early.verdict({"videos": [("a", "bad", at(50)), ("b", "ok", at(5))], "bad": 1, "weak": 0, "ok": 1}, now)[0] is None
assert early.verdict({"videos": [("a", "ok", at(50)), ("b", "weak", at(5))], "bad": 0, "weak": 1, "ok": 1}, now)[0] is None

# interpolation never extrapolates far
c = [(1.0, 100), (5.0, 900)]
assert early.views_at(c, 3.0) == 500 and early.views_at(c, 20.0) is None and early.views_at(c, 5.5) == 900

# cold open windows: state twist (low gravity) = from switch-on to switch-off; instant twist = a short burst
import coldopen  # noqa: E402
assert coldopen.twist_windows([6.02, 11.62], 2.4, 13.0, state=True)[0] == (6.17, 11.62)
w = coldopen.twist_windows([5.4, 9.9], 2.4, 13.0, state=False)
assert w[0][0] > 5.4 and w[0][1] - w[0][0] <= coldopen.TWIST_HOLD
assert coldopen.twist_windows([20.0], 2.4, 13.0) == []

# every twist that variety can pick is known to engine (the vet swap needs both)
import variety  # noqa: E402
from engine import TWISTS  # noqa: E402
assert all(t in TWISTS for f in variety.FORMATS.values() for t in f[0])
print("early_check OK")
