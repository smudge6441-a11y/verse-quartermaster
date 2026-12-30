"""fleet.store_sale on SKUs as RSI's upgrade tool listed them (13 Nov 2026):  python tests/test_rsi_store.py"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import fleet  # noqa: E402
from fleet import store_sale, with_sale  # noqa: E402


def ship(msrp, *skus):
    return {"msrp": msrp * 100, "skus": [{"title": t, "price": p * 100, "available": a} for t, p, a in skus]}


CASES = [
    # name, ship, (on_sale, warbond)
    ("300i: standard and warbond", ship(60, ("Standard Edition", 60, True), ("Warbond Edition", 55, True)), (True, 55)),
    ("Hull C: only an old $350 SKU", ship(500, ("Standard Edition", 350, True)), (False, 0)),
    ("Taurus: old $150 SKU beside the $200 one",
     ship(200, ("Standard Edition", 150, True), ("Standard Edition", 200, True)), (True, 0)),
    ("Carrack: BIS warbond, an upgrade SKU and a warbond",
     ship(600, ("BIS Warbond Edition", 560, True), ("Anvil Carrack Upgrade", 500, True), ("Warbond Edition", 570, True)),
     (False, 560)),
    ("Reclaimer: warbond and a BIS upgrade at full price",
     ship(400, ("Warbond Edition", 375, True), ("Aegis Reclaimer Best in Show Edition Upgrade", 400, True)), (False, 375)),
    ("Railen: subscribers only", ship(400, ("Imperator Subscribers Edition", 400, True)), (False, 0)),
    ("Zeus CL: upgrade SKU only", ship(175, ("Standard Upgrade", 150, True)), (False, 0)),
    ("Gladius: not available", ship(90, ("Standard Edition", 90, False)), (False, 0)),
]

fails = 0
for name, s, (sale, wb) in CASES:
    got = store_sale(s)
    ok = got["on_sale"] == sale and got["warbond"] == wb and got["on_sale_warbond"] == bool(wb)
    fails += not ok
    print(("ok   " if ok else "FAIL ") + f"{name}: {got}")
for name, i, want in (("Reclaimer: a store CCU can upgrade into it", 4, True), ("Hull C: no CCU into it", 1, False),
                      ("Zeus CL: upgrade SKU under full price", 6, False), ("300i: on sale, so CCU too", 0, True)):
    ok = store_sale(CASES[i][1])["upgrade_to"] is want
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name)
# with_sale: the store's ship list (sold on their own, 11 Dec 2026) decides what's on sale
store = {"merchantman": dict(store_sale(ship(650, ("Standard Edition", 650, True), ("Warbond Edition", 600, True)))),
         "black cutlass": dict(store_sale(ship(110, ("Standard Edition", 110, True), ("Warbond Edition", 95, True)))),
         "atls": dict(store_sale(ship(40)))}
got = with_sale(store, {"Cutlass Black": 110.0, "ATLS": 40.0, "PTV": 15.0})
for name, cond in (("Merchantman: CCU into it, not sold on its own", got["merchantman"]["upgrade_to"] and not got["merchantman"]["on_sale"]),
                   ("Merchantman: its warbond isn't on sale either", not got["merchantman"]["on_sale_warbond"]),
                   ("Cutlass Black: on sale, warbond too", got["black cutlass"]["on_sale"] and got["black cutlass"]["on_sale_warbond"]),
                   ("ATLS: on sale with no upgrade SKU", got["atls"]["on_sale"] and not got["atls"]["upgrade_to"]),
                   ("PTV: added from the list at its price", got.get("ptv", {}).get("on_sale") and got["ptv"]["price"] == 15.0)):
    fails += not cond
    print(("ok   " if cond else "FAIL ") + name)
# what's an upgrade now is what RSI offers the cheapest ship, not what the SKUs say
listed = [dict(ship(20), id=1, name="Aurora"), dict(ship(500, ("Standard Edition", 500, True)), id=41, name="Hull C"),
          dict(ship(400, ("Standard Edition", 400, True)), id=9, name="Galaxy")]
asked = []


def tool(body):
    q = json.loads(body)
    asked.append(q.get("variables"))
    return {"to": {"ships": [{"id": 9}]}} if "variables" in q else {"ships": listed}


fleet._rsi_upgrade_tool, fleet._rsi_for_sale = tool, lambda: {"Galaxy": 400.0}
got = fleet._rsi_store()
for name, cond in (("asked for the cheapest ship", asked[-1] == {"id": 1}),
                   ("Galaxy: an upgrade to it", got["galaxy"]["upgrade_to"] and got["galaxy"]["on_sale"]),
                   ("Hull C: no upgrade, whatever its SKU says", not got["c hull"]["upgrade_to"] and not got["c hull"]["on_sale"])):
    fails += not cond
    print(("ok   " if cond else "FAIL ") + name)
sys.exit(1 if fails else 0)
