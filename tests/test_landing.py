"""Checks money.lands: which places a ship of each pad size can land at:  python tests/test_landing.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from money import lands  # noqa: E402

fails = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


outpost_m = {"pads": ["S", "M"], "dock": False}
outpost_l = {"pads": ["L"], "dock": False}
station = {"pads": ["S", "M", "L"], "dock": True}
unknown = {"pads": None, "dock": False}
unknown_dock = {"pads": None, "dock": True}

check(lands("XL", outpost_m) == (False, "pads up to M, no docking port"), "a capital ship can't land at an M outpost")
check(lands("XL", outpost_l)[0] is False, "nor at an L-only outpost without a docking port")
check(lands("XL", station) == (True, "docking port only"), "it docks at a station with a docking port")
check(lands("XL", {"pads": ["S", "M", "L", "XL"], "dock": True}) == (True, "XL pad"), "a hangar that fits is shown before the docking port")
check(lands("L", outpost_l) == (True, "L pad"), "a large ship lands on an L pad")
check(lands("M", outpost_m) == (True, "M pad"), "a medium ship lands on an M pad")
check(lands("S", outpost_l) == (True, "L pad"), "a small ship takes a bigger pad")
check(lands("M", {"pads": ["S"], "dock": True})[0] is False, "a docking port is no use to a medium ship")
check(lands("XL", unknown) == (None, "not known"), "no pad sizes: not known, not hidden")
check(lands("XL", unknown_dock) == (True, "docking port only"), "no pad sizes but a docking port: a capital ship docks")
check(lands("XL", None) == (None, "not known"), "a place UEX doesn't have: not known")
check(lands("", station) == (None, ""), "no ship picked: nothing to say")
check(lands("XL", station, mark="XL") == (False, "you marked it: no XL ships"), "your mark wins over a docking port")
check(lands("XL", unknown, mark="L")[0] is False, "a mark for L covers XL ships too")
check(lands("M", station, mark="XL") == (True, "M pad"), "a mark for XL leaves smaller ships alone")

print("\n" + ("\n".join("FAILED: " + f for f in fails) if fails else "All passed."))
sys.exit(1 if fails else 0)
