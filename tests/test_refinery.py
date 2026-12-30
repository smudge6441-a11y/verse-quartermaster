"""Checks refinery.py, the refinery jobs you type in:  python tests/test_refinery.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import refinery as rf  # noqa: E402

fails = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


NOW = 1_000_000
good = {"where": "ARC-L1", "items": [{"name": "Quantainium", "scu": "32", "mat": "7"}, {"name": "", "scu": ""}],
        "hours": "3", "minutes": "5", "cost": "12,500", "method": "Dinyx Solventation"}
job, why = rf.parse(good, now=NOW)
check(job and not why and job["ready"] == NOW + 3 * 3600 + 300 and job["start"] == NOW, "a job: ready in 3h 05m")
check(job["cost"] == 12500 and job["items"] == [{"mat": "7", "name": "Quantainium", "scu": 32.0}],
      "cost with a comma, and the empty line dropped")
check(rf.parse(dict(good, items=[]), now=NOW)[0]["items"] == [], "no materials: fine, a job is a place and a time")
check(rf.parse(dict(good, where=" "), now=NOW)[0] is None, "no refinery: turned down")
unknown = rf.parse(dict(good, items=[{"name": "Gold", "scu": "", "mat": "7"}, {"name": "Iron", "scu": "3"}]), now=NOW)[0]
check(unknown["items"][0]["scu"] == 0 and rf.label(unknown) == "Gold, Iron 3 SCU", "no amount: kept, with no SCU shown")
check(rf.parse(dict(good, items=[{"name": "Gold", "scu": "-2"}]), now=NOW)[0] is None, "a minus amount: turned down")
check(rf.parse(dict(good, items=[{"name": "", "scu": "4"}]), now=NOW)[0] is None, "SCU with no name: turned down")
check(rf.parse(dict(good, cost="lots"), now=NOW)[0] is None, "a cost that isn't a number: turned down")
check(rf.parse(dict(good, hours="900"), now=NOW)[0] is None, "900 hours: a typo")
check(rf.parse(dict(good, hours="", minutes=""), now=NOW)[0]["ready"] == NOW, "no time left: ready now")

# Editing keeps the id, the start and the ready time, unless the time left was changed
later = NOW + 3600
edit, _ = rf.parse(dict(good, hours="2", minutes="5", note="Sam's"), now=later, old=job)
check(edit["id"] == job["id"] and edit["start"] == NOW and edit["ready"] == job["ready"] and edit["note"] == "Sam's",
      "edit without touching the time: still ready when it was")
edit, _ = rf.parse(dict(good, hours="1", minutes="0", new_time=True), now=later, old=job)
check(edit["ready"] == later + 3600, "edit with a new time left: counted from now")

check(rf.left(NOW + 3 * 3600 + 300, NOW) == "3h 05m", "3h 05m left")
check(rf.left(NOW + 12 * 60, NOW) == "12m", "12m left")
check(rf.left(NOW + 20, NOW) == "1m", "20 seconds isn't ready yet")
check(rf.left(NOW + 26 * 3600, NOW) == "1d 2h", "more than a day")
check(rf.left(NOW, NOW) == "Ready" and rf.left(NOW - 500, NOW) == "Ready", "ready")

terms = {"1": {"name": "TDD Orison", "system": "Stanton"}, "2": {"name": "Ruin Station", "system": "Pyro"}}
prices = {"7": [[90000, "2", 0, 0], [88000, "1", 0, 0]]}
items = [{"mat": "7", "name": "Quantainium", "scu": 10}, {"mat": "", "name": "Mystery", "scu": 5}]
check(rf.worth(items, prices, terms, "Stanton")[0] == 880000, "worth: the best price in the refinery's system")
check(rf.worth(items, prices, terms, "Nyx")[0] == 900000, "nobody in the system buys it: the best anywhere")
val, lines = rf.worth(items, prices, terms)
check(val == 900000 and "TDD" not in lines[0] and "no price" in lines[1], f"a material with no price is named: {lines}")
check(rf.worth(items[1:], prices, terms)[0] is None, "no price at all: no worth, not 0")
check(rf.label(job) == "Quantainium 32 SCU", "one-line label")
val, lines = rf.worth([{"mat": "7", "name": "Quantainium", "scu": 0}], prices, terms, "Stanton")
check(val is None and "88,000/SCU" in lines[0], f"no amount: no worth, but the price per SCU is there: {lines}")

# A saved job the form didn't make: no cost, and a number for its id
old = {"id": 1, "ready": NOW, "where": "ARC-L1", "items": [{"name": "Gold"}]}
check(rf.fill(old) == {"id": "1", "ready": NOW, "where": "ARC-L1", "cost": 0, "items": [{"mat": "", "name": "Gold", "scu": 0}]},
      "a saved job with parts missing: filled in, and its id as text")
check(rf.fill(dict(job)) == job, "a job from the form is left as it was")

import web_money  # noqa: E402


class Page:
    """Just enough of the Money tab to show, collect and remove its jobs."""
    cfg = {"refinery_jobs": [{"id": 1, "ready": NOW, "where": "ARC-L1", "items": [{"name": "Gold", "scu": 4}]},
                             {"id": 2, "ready": NOW, "where": "Port Tressler", "items": []}]}
    mine_uex = type("Uex", (), {"data": None})()
    shot_note = ""
    save = summary = lambda self: {}


tab = next(c for c in vars(web_money).values() if isinstance(c, type) and "refinery" in vars(c))
for n in ("ref_jobs", "due", "refinery", "do_job_collect", "do_job_remove"):
    setattr(Page, n, vars(tab)[n])
page = Page()
check("r_jobs" in page.refinery({})["tables"], "the Refinery page shows jobs with no cost")
page.do_job_collect({"sel": ["1"]})
check([bool(j.get("done")) for j in page.ref_jobs()] == [True, False], "Collected works on one with a number for its id")
page.do_job_remove({"sel": ["2"]})
check([j["id"] for j in page.ref_jobs()] == ["1"], "and so does Remove")

print("\n" + ("\n".join("FAILED: " + f for f in fails) if fails else "All passed."))
sys.exit(1 if fails else 0)
