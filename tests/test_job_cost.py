"""A refinery job's cost, taken from the balance when its screenshot adds it:  python tests/test_job_cost.py"""
import os
import sys
import threading
import tempfile
import types
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import gamelog    # noqa: E402
import refscreen    # noqa: E402
import web_money    # noqa: E402

fails = 0
T = 1_000_000.0
# from a real session: a shop, the refinery's 639 seconds before the order showed as running, a shop after
REAL = [[T - 1895, -78094, 12418717], [T - 25, -639, 12418078], [T + 119, -19447, 12398631]]


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


def cost(changes, jobs=(), **job):
    j = {"id": "a", "cost": 0, **job}
    refscreen.paid([*jobs, j], j, changes, T)
    return j["cost"]


check(cost(REAL), 639, "the spend just before the screenshot")
check(cost(REAL[:1]), 0, "nothing spent in time: left blank")
check(cost([*REAL, [T - 60, -500, 1]]), 0, "two spends: left blank, not guessed")
check(cost([[T - 30, 900, 1], *REAL]), 639, "money coming in isn't a cost")
check(cost(REAL, cost=70), 70, "a cost already read stays")
check(cost([*REAL, [T - 90, -500, 1]], jobs=[{"id": "b", "paid_at": T - 90}]), 639, "another job's payment isn't used again")

with tempfile.TemporaryDirectory() as d:
    gamelog.SPENDS_FILE = Path(d) / "x" / "changes.json"
    check(gamelog.load_changes(), [], "no file yet")
    gamelog.add_changes([tuple(c) for c in REAL[:2]])
    check(gamelog.add_changes(REAL), REAL, "saved once each, in order")
    check(gamelog.load_changes(), REAL, "still there after a restart")
    gamelog.SPENDS_FILE.write_text("{broken")
    check(gamelog.load_changes(), [], "a broken file is no trouble")

    # the whole import, with the screenshot's text already read
    def shot(*amounts, **extra):
        gamelog.SPENDS_FILE.unlink(missing_ok=True)
        v = types.SimpleNamespace(jobs=[], shot_note="", shots_ver=0, save=lambda: None, lock=threading.RLock())
        v.ref_jobs = lambda: v.jobs
        refscreen.read = lambda *a: [{"refinery": "242", "where": "MIC-L1", "left": 3600, "items": [
            {"mat": "19", "name": "Construction Materials", "scu": n}], **extra} for n in amounts]
        web_money.LIVE = types.SimpleNamespace(tel=types.SimpleNamespace(money=types.SimpleNamespace(changes=REAL)), frame=lambda: None)
        web_money.notify = types.SimpleNamespace(notify=lambda *a: None)
        web_money.MoneyView.read_shot(v, "x.png", T, {"refineries": {"242": {"name": "MIC-L1", "system": "Stanton"}}})
        return [j["cost"] for j in v.jobs], "639" in v.shot_note
    check(shot(12.0), ([639], True), "a new job gets its cost, and the note says so")
    check(shot(12.0, 103.2), ([0, 0], False), "two new jobs at once: neither is guessed")
    check(shot(12.0, setup=True), ([0], False), "SETUP, before Confirm: not paid yet")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
