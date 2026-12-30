"""Stock on Trade routes: places marked empty, and Well stocked only: python tests/test_stock.py"""
import os
import sys
import tempfile
import time

os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import cargo_run    # noqa: E402
import routes       # noqa: E402
import stock        # noqa: E402
import tradedata    # noqa: E402
import web_apps     # noqa: E402

fails, now = 0, time.time()


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


def price(c, t, buy=0, sell=0, level=0, amount=900):
    return {"commodity": c, "terminal": t, "buy": buy, "sell": sell, "stock": amount if buy else 0, "demand": 0,
            "level": level, "updated": now - 3600, "source": "UEX"}


def place(name):
    return {"name": name, "place": name, "system": "Stanton", "near": "", "moon": "", "planet": "", "auto_load": True, "max_box": 32,
            "loading_dock": True}


d = tradedata.Data()
d.commodities = {c: {"id": c, "name": n, "illegal": False, "volatile": False} for c, n in (("1", "Titanium"), ("2", "Scrap"))}
d.terminals = {"a": place("A"), "b": place("B")}
d.ships = [{"name": "RSI Galaxy", "scu": 468, "boxes": []}]
d.prices = [price("1", "a", buy=10, level=3), price("1", "b", sell=20), price("2", "a", buy=5, level=7), price("2", "b", sell=9)]
d.distance = lambda a, b: 10.0


def names(**o):
    return [r.commodity["name"] for r in routes.find(d, routes.Options(scu=700, **o))]


check(names(), ["Titanium", "Scrap"], "any stock: both")
check(names(stocked=True), ["Scrap"], "Well stocked only leaves out Low")
d.prices[0]["level"] = 0
check(names(stocked=True), ["Titanium", "Scrap"], "a level nobody gave isn't held against it")
stock.mark(d.prices[0])
check(names(), ["Scrap"], "marked empty: left out")
d.prices[0]["updated"] = time.time() + 1
check(names(), ["Titanium", "Scrap"], "reported again since: back")
d.prices[0]["updated"] = now - 3600
check(stock.marks(now + stock.KEEP_S + 60), {}, "a mark runs out")
stock.clear()
check(names(), ["Titanium", "Scrap"], "brought back")
check(web_apps.TradeView.stock_text(d.prices[2]), "900 · Full", "how it's written")

v = web_apps.TradeView()
v.cfg = type("Cfg", (dict,), {"save": lambda self: None})(scu=700, same_system=False, max_age_days=7, stocked=False)
v.job.data = d
v.do_fill(None)
v.do_pick({"table": "routes", "id": 0})
v.do_fly({})
check((cargo_run.current() or {}).get("commodity"), "Titanium", "flying the Titanium run")
out = v.do_no_stock({})
check(cargo_run.current(), None, "No stock there drops that run")
check([r["c"][0] for r in out["tables"]["routes"]["rows"]], ["Scrap"], "and the next best is on top")
check(len(out["tables"]["routes"]["rows"][0]["c"]), len(out["tables"]["routes"]["cols"]), "a cell for every column")
check(out["show"]["stock_back"], True, "with a button to bring it back")
check(len(v.do_stock_back({})["tables"]["routes"]["rows"]), 2, "which does")

v.do_pick({"table": "routes", "id": 1})
picked = v.route_key(v.routes[1])
for w in (v, web_apps.TradeView()):         # the same page, and the app started again
    w.job.data, w.cfg = d, v.cfg
    if w is not v:
        w.do_fly({})
        check(web_apps.cargo_run.current()["commodity_id"], picked[0], "straight after a restart too, before the page asks for the list")
    out = w.do_fill({})
    check((w.route_key(w.routes[w.shown_route]), out["select"]["routes"]), (picked, w.shown_route), "the picked route stays picked when the list is made again")
    w.do_fly({})
    check(web_apps.cargo_run.current()["commodity_id"], picked[0], "so Fly this run works")
    web_apps.cargo_run.clear()

web_apps.game_live.cargo_trades = lambda limit=12: [
    {"channel": "LIVE", "time": "2026-12-21T19:44:00", "side": "sell", "scu": 464.0, "unit": u, "where": "B", "name": "Scrap",
     "commodity_id": 2} for u in (0.0, 8.0)]
check(v.price_check().count("<b>Sold</b>"), 1, "a sale at 0 aUEC is left out of the price check, not divided by")

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
