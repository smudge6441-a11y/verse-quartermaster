"""Fuel a ship hasn't reported yet isn't an empty tank:  python tests/test_fuel.py"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import flight  # noqa: E402

fails = 0
with open(os.path.join(HERE, "screen", "m60-scm.jsonl"), encoding="utf-8") as f:
    frame = json.loads(f.readline())
for what, h2, qt, want in (("both 0 as it powers up", 0.0, 0.0, (None, None)), ("no hydrogen left", 0.0, 0.5, (0.0, 0.5)),
                           ("no quantum fuel left", 0.5, 0.0, (0.5, 0.0)), ("nearly out of both", 0.004, 0.004, (0.004, 0.004))):
    fr = copy.deepcopy(frame)
    fr["vehicle"]["state"]["flight"]["instruments"].update(hydrogen_fuel=h2, quantum_fuel=qt)
    sh = flight.snap(fr)["ship"]
    ok = (sh["h2"], sh["qt"]) == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {what}: {sh['h2']}, {sh['qt']}")
sys.exit(1 if fails else 0)
