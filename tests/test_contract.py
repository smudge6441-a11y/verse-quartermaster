"""The tracked contract and the quantum calibration from 5.0's telemetry:  python tests/test_contract.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import flight          # noqa: E402
import screen          # noqa: E402
import sc_telemetry    # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


def kept(steps):
    """The title in each frame after the reader has seen it. A step: None (not tracking), or (revision, title or None)."""
    t = sc_telemetry.Telemetry.__new__(sc_telemetry.Telemetry)
    t._contract, t._tracking, out = None, False, []
    for s in steps:
        c = s and {"revision": s[0], "details": s[1] and {"title": s[1]}}
        t._keep_contract({"actor": {"state": {"tracked_contract": c}}})
        out.append(c and c["details"] and c["details"]["title"])
    return out


check(kept([(1, "A"), (1, None), (1, None)]), ["A", "A", "A"], "details sent once are kept")
check(kept([(1, "A"), (2, None), (2, "B"), (2, None)]), ["A", "A", "B", "B"], "a change: the old stay until the new come")
check(kept([(1, "A"), None, (1, None)]), ["A", None, "A"], "tracked again, nothing changed")
check(kept([(1, "A"), None, (2, None), (2, "B")]), ["A", None, None, "B"], "another contract never shows the one before")
check(kept([(1, None)]), [None], "no details yet")
t = sc_telemetry.Telemetry.__new__(sc_telemetry.Telemetry)
t._contract, t._tracking = None, False
check(t._keep_contract({"actor": None}), None, "no character (loading)")

D = {"title": "Haul", "giver_name": "Covalex", "current_objective": {"text": "Collect"}, "objectives_completed": 1,
     "objectives_total": 3, "ends_at_unix_ms": 1_000_000 + 3_900_000}
FR = {"header": {"game_time_unix_ms": 1_000_000}, "actor": {"state": {"tracked_contract": {"revision": 1, "details": D}}}}
c = flight.contract(FR)
check(c, {"id": "", "title": "Haul", "giver": "Covalex", "objective": "Collect", "done": 1, "total": 3, "left": 3900.0}, "the contract, flat")
left = screen.Screen.contract_left
check([left({"left": x})[0] for x in (None, 3900, 840, 30, 0)], [None, "1:05 hours left", "14 min left", "Under a minute left", "Time's up"], "time left")
bar = screen.Screen.contract_bar
C = lambda text, done=0, total=1: {"objective": text, "done": done, "total": total}
check(bar(C("Deliver 0/91 SCU of Silicon to Port Tressler")), (0.0, "0 of 91 SCU"), "cargo not delivered yet")
check(bar(C("Deliver 45/90 SCU of Silicon to Port Tressler")), (0.5, "45 of 90 SCU"), "half the cargo")
check(bar(C("Deliver 1,200/2,400 SCU of Ore")), (0.5, "1,200 of 2,400 SCU"), "thousands")
check(bar(C("Deliver 0/0 SCU of Ore")), (0.0, "0 of 1 done"), "nothing to deliver: no division by zero")
check(bar(C("Deliver 45/90 SCU of Silicon", 1, 3)), (1 / 3, "1 of 3 done"), "several objectives are still counted")
check(bar(C("", 1, 1)), (1.0, "1 of 1 done"), "done")
check(flight.contract({"actor": {"state": {"tracked_contract": None}}}), None, "not tracking one")

seen = []
for line in open(os.path.join(HERE, "screen", "jump.jsonl"), encoding="utf-8"):
    q = flight.snap(flight.norm(json.loads(line)))["ship"]["quantum"]
    seen.append((q["state"], round(q["calib"], 1)))
check(seen[:4], [("IDLE", 0.4), ("IDLE", 0.6), ("IDLE", 0.8), ("IDLE", 1.0)], "calibration in a recorded jump")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
