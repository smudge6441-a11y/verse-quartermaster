#!/usr/bin/env python3
"""The SALVAGE page's prices: the best place in your system that isn't full, by when it was reported."""
import os
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import oreprices     # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


H, now = 3600, 1_800_000_000
o = oreprices.OrePrices()
o.rows = {"construction materials": [
    (15000, "ARC-L4", "Stanton", now - H, 7, "You"), (13000, "ARC-L3", "Stanton", now - 46 * H, 1, "UEX"),
    (13000, "CRU-L4", "Stanton", now - 2 * H, 1, "UEX"), (14000, "MIC-L2", "Stanton", now - 60 * H, 1, "UEX"),
    (20000, "Orbituary", "Pyro", now - H, 1, "UEX")]}
best = lambda *a: o.best_now("Construction Materials", *a, now=now)     # noqa: E731
check(best("Stanton"), (13000, "CRU-L4", now - 2 * H, "UEX"), "not the full one or the old one; of two paying the same, the newer report")
check(best("Pyro")[1], "Orbituary", "only the system you're in")
check(best(None)[1], "Orbituary", "any system when it isn't known")
check(best("Nyx"), None, "nowhere there buys it")
o.rows["construction materials"] = [(14000, "MIC-L2", "Stanton", now - 60 * H, 1, "UEX")]
check(best("Stanton")[1], "MIC-L2", "an old report when there's nothing newer")
o.rows["construction materials"] = [(15000, "ARC-L4", "Stanton", now - H, 7, "You")]
check(best("Stanton")[1], "ARC-L4", "a full shop when it's the only one")
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
