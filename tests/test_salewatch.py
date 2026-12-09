"""salewatch: what's new in RSI's store for the target ships:  python tests/test_salewatch.py"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import salewatch  # noqa: E402

fails = 0


def check(cond, what):
    global fails
    fails += not cond
    print(("ok   " if cond else "FAIL ") + what)


off = {"price": 185, "on_sale": False, "upgrade_to": False, "warbond": 165, "on_sale_warbond": False}
ccu = dict(off, upgrade_to=True)
wb = dict(off, upgrade_to=True, on_sale_warbond=True)
check(salewatch.offers(off) == [], "nothing on sale")
check(salewatch.offers(wb) == ["ccu", "warbond"], f"CCU and warbond {salewatch.offers(wb)}")
check(salewatch.offers(dict(off, on_sale_warbond=True, warbond=0)) == [], "a warbond with no price isn't one")
check(salewatch.news({}, {"104": ["ccu"]}) == [], "a new target is recorded, not news")
check(salewatch.news({"104": []}, {"104": ["ccu"]}) == [("104", ["ccu"])], "store CCUs turn up")
check(salewatch.news({"104": ["ccu", "warbond"]}, {"104": ["ccu"]}) == [], "a warbond ending isn't news")
check(salewatch.message("MISC Hull C", ["ccu", "warbond"], wb) == "MISC Hull C: store CCUs into it on sale, warbond $165",
      salewatch.message("MISC Hull C", ["ccu", "warbond"], wb))

# The CCU planner's check after each store download: records what it saw, alerts on what's new
os.environ["VQ_NO_TOAST"] = "1"
from web_fleet import CcuView  # noqa: E402


class Cfg(dict):
    def save(self):
        pass


v = object.__new__(CcuView)
v.cfg, v.alerts = Cfg(ccu_targets=[{"ship": "104"}, {"pack": "Starter"}]), []
d = {"vehicles": {"104": {"name": "MISC Hull C"}}, "pledge": {"104": off}}
v.fleet = SimpleNamespace(job=SimpleNamespace(stale=False))
v.check_sales(d)
check(v.alerts == [] and v.cfg["ccu_seen"] == {"104": []}, f"first look recorded {v.cfg.get('ccu_seen')}")
d["pledge"]["104"] = wb
v.fleet.job.stale = True
v.check_sales(d)
check(v.alerts == [] and v.cfg["ccu_seen"] == {"104": []}, "out-of-date saved data: no alert, nothing recorded")
v.fleet.job.stale = False
v.check_sales(d)
check(len(v.alerts) == 1 and v.alerts[0][1].startswith("MISC Hull C: store CCUs"), f"alert {v.alerts}")
v.check_sales(d)
check(len(v.alerts) == 1, "no second alert for the same sale")
check(v.alerts_row().c[0].startswith("🔔 Sale alerts (1)"), v.alerts_row().c[0])
v.cfg["ccu_alerts"] = False
d["pledge"]["104"] = dict(wb, on_sale=True)
v.check_sales(d)
check(len(v.alerts) == 1, "Sale alerts off: nothing")
sys.exit(1 if fails else 0)
