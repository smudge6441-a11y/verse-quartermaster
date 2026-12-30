"""My fleet's plan: what each step costs, and what can be done now:  python tests/test_ship_plan.py"""
import datetime
import os
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import fleet                 # noqa: E402
import gamelog               # noqa: E402
import web_fleet as w        # noqa: E402
from ship_plan import next_tokens, usable, work_out   # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", what)


def own(sid, vid, name, cost, **kw):
    return dict(fleet._ship(name, cost=cost), id=sid, vehicle=vid, source="Pledge", **kw)


def sold(price, on_sale, upgrade_to):
    return {"price": price, "on_sale": on_sale, "upgrade_to": upgrade_to}


SHIPS = [own("r", "R", "Reclaimer", "$400.00 USD"), own("o", "O", "600i", "$475.00 USD"),
         own("g", "G", "G12", "", comes_with="600i"), dict(own("p", "P", "PTV", "$0.00 USD"), source="Gift / reward")]
STORE = {"R": sold(400, False, False), "O": sold(475, True, True), "H": sold(500, False, True), "M": sold(315, True, True)}
NONE = dict(STORE, H=sold(500, False, False), M=sold(315, True, False))
INGAME = {"H": 15_000_000, "M": 8_000_000}


def step(vid, how, src=""):
    return {"id": vid + how, "vehicle": vid, "how": how, "from": src}


def run(plan, store=STORE, credit=0, balance=None, ships=SHIPS):
    steps, left, auec = work_out(plan, ships, store, INGAME, credit, balance)
    return [(s["state"], s["cost"]) for s in steps], left, auec, [s["text"] for s in steps]


check([e["id"] for e in usable(SHIPS)] == ["r", "o"], "only pledged ships can be melted or upgraded")
check(run([step("H", "upgrade", "r"), step("M", "credit")], credit=415)[:2] == ([("ready", 100), ("ready", 315)], 0), "both with $415")
got = run([step("H", "upgrade", "r"), step("M", "credit")], credit=100)
check(got[0] == [("ready", 100), ("short", 315)] and got[3][1] == "$315 short", f"the second is short with $100 {got}")
got = run([step("M", "melt", "r"), step("H", "upgrade", "o")])
check(got[:2] == ([("ready", -85), ("ready", 25)], 60), f"melt one, upgrade the other: $60 left {got}")
got = run([step("H", "upgrade", "r"), step("M", "melt", "r")], credit=1000)
check(got[0][1] == ("wait", None) and got[1] == 900, "one ship isn't used twice")
got = run([step("H", "melt", "r"), step("M", "melt", "o")], NONE, 1000)
check(got[0][0][0] == "wait" and "Don't melt the Reclaimer yet" in got[3][0], f"nothing sold: don't melt {got[3][0]}")
check(got[0][1][0] == "check" and "Don't melt the 600i yet" in got[3][1], "listed for sale without an upgrade: check first")
check(run([step("H", "upgrade", "o")], NONE, 1000)[0][0][0] == "wait", "no upgrade to it: wait")
check("Only sold as an upgrade" in run([step("H", "credit")], credit=1000)[3][0], "an upgrade-only ship can't be bought")
check(run([step("M", "upgrade", "r")], credit=1000)[0] == [("wait", None)], "no upgrade to a cheaper ship")
check(run([step("M", "melt", "gone")], credit=400)[:2] == ([("ready", 315)], 85), "melted already: its credit is in the balance")
got = run([step("H", "auec"), step("M", "auec")], balance=16_000_000)
check([s[0] for s in got[0]] == ["ready", "short"] and got[2] == -7_000_000 and got[3][1] == "7,000,000 aUEC to go", f"in game, one after the other {got}")
check(run([step("H", "auec")])[0][0][0] == "check", "balance not known")
check(run([step("R", "credit")], credit=5)[:2] == ([("done", None)], 5), "a ship you have costs nothing")


on = lambda *d: next_tokens(datetime.date(*d))     # noqa: E731
check(on(2026, 12, 23) == "Next buy-back token: Mon 4 Jan 2027 (in 12 days), then 5 Apr, 5 Jul, 4 Oct", on(2026, 12, 23))
check("(tomorrow)" in on(2027, 1, 3) and "4 Jan 2027 (today)" in on(2027, 1, 4) and "Mon 5 Apr" in on(2027, 1, 5), "today, tomorrow, and on to the next")
check(on(2027, 10, 4) == "Next buy-back token: Mon 4 Oct 2027 (today)" and "not known yet" in on(2027, 10, 5), "after the last one known")


class Cfg(dict):
    saves = 0

    def save(self):
        self.saves += 1


class Job:
    err, busy, ver = "", False, 0
    data = {"vehicles": {k: {"name": n, "short": n, "maker": "Aegis", "slug": n, "scu": 0, "crew": "1", "roles": [], "size": "", "concept": False,
                             "loaners": []} for k, n in (("H", "Hull <C>"), ("M", "MOTH"), ("R", "Reclaimer"), ("O", "600i"))},
            "pledge": STORE, "ingame": INGAME}


v = w.FleetView(Cfg())
v.job, v.ships = Job(), SHIPS
gamelog.add_changes([(1.0, -5, 14_000_000)])
r = v.do_fill({})
check(not r["html"]["plan_total"] and "buy-back token" in r["text"]["tokens"], "an empty plan has no totals, but has the tokens")
check("Pick which" in v.do_plan_save({"vehicle": "H", "how": "melt", "from": "g"})["message"], "a ship that comes with another can't be melted")
r = v.do_plan_save({"vehicle": "H", "how": "auec"})
row = r["tables"]["plan"]["rows"][0]
check(row["c"][6] == "1,000,000 aUEC to go" and "14,000,000" in r["html"]["plan_total"], f"goes by your balance {row['c']}")
check("already in the plan" in v.do_plan_save({"vehicle": "H", "how": "auec"})["message"], "not planned twice")
check("already in your fleet" in v.do_plan_save({"vehicle": "R", "how": "auec"})["message"], "nor a ship you have")
r = v.do_plan_save({"id": row["id"], "vehicle": "H", "how": "upgrade", "from": "r"})
check(r["tables"]["plan"]["rows"][0]["c"][5:] == ["$100", "$100 short"], "edited to an upgrade")
r = v.do_fill({"credit": 250, "by": "role"})
check(r["tables"]["plan"]["rows"][0]["c"][6] == "You can do this now" and "$150" in r["html"]["plan_total"], "with your store credit")
v.do_fill({"by": "role"})
check(v.cfg["fleet_credit"] == 250, "a page without the box leaves the credit alone")
check(v.do_plan_form({"id": row["id"]})["form"]["from"] == "r" and v.cfg.saves, "the form has what was picked")
check(not v.do_plan_remove({"sel": [row["id"]]})["tables"]["plan"]["rows"], "taken out")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
