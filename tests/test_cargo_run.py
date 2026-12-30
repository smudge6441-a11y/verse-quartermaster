"""Checks cargo_run.py: the run's stops in turn, and what HCS is asked for:  python tests/test_cargo_run.py"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import cargo_run as cr  # noqa: E402

_dir = tempfile.mkdtemp(prefix="vq-run-")
cr.FILE, cr.SALES = os.path.join(_dir, "run.json"), os.path.join(_dir, "sales.json")
fails, said = [], []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


def ask(command):
    said.append(command)
    return True


def route(buy, sell):
    return NS(commodity={"name": "Laranite"}, buy={"commodity": "42"}, scu=100, origin={"place": buy}, dest={"place": sell},
              investment=1000, profit=500)


def press(**kw):
    if cr.current():
        cr._run["sent"] = 0
    return cr.go(run=kw.pop("run", ask), **kw)


check(cr.hcs_name("HUR-L2 Faithful Dream Station") == "Faithful Dream Station", "HUR-L2 as HCS says it")
check(cr.hcs_name("HDMS-Hadley") == "Hadley" and cr.hcs_name("New Babbage") == "New Babbage", "others too")
check(cr.hcs_name("Pyro Gateway (Stanton)") is None and cr.hcs_name("Rappel") is None and cr.hcs_name("") is None, "and not what it can't tell")
check(cr.same_place("HUR L2", "HUR-L2 Faithful Dream Station"), "the log's HUR L2 is HUR-L2")
check(cr.same_place("Faithful Dream Station", "HUR-L2 Faithful Dream Station") and cr.same_place("Area18", "Area 18"), "with or without the point")
check(not cr.same_place("HUR L2", "HUR-L1 Green Glade Station") and not cr.same_place("Hurston", "HUR L2")
      and not cr.same_place(None, "New Babbage"), "but not its neighbour")

check(press()[0] is False and not said, "no run: nothing is sent")
cr.choose(route("HUR-L2 Faithful Dream Station", "New Babbage"))
check(press()[0] and said[-1] == "set a course to Faithful Dream Station", "first to where it's bought")
check(cr.go(run=ask)[0] is False and len(said) == 1, "a second press straight after is ignored")
cr.see("New Babbage")
check(cr.current()["next"] == "buy", "passing the far end first changes nothing")
cr.see("HUR L2")
check(press()[0] and said[-1] == "set a course to New Babbage", "been there: on to where it's sold")
cr.see("HUR L2")
check(cr.current()["next"] == "sell", "still there: still the far end")
cr._run = None
check(cr.current()["next"] == "sell", "kept over a restart")
cr.see("New Babbage")
check(cr.current()["next"] == "buy", "sold: round again")
old, new = "2020-01-01T00:00:00Z", time.strftime("%Y-%m-%dT%H:%M:%S.000", time.gmtime(time.time() + 5))
cr.see(None, [{"commodity_id": "42", "bought": old}, {"commodity_id": "7", "bought": new}])
check(cr.current()["next"] == "buy", "cargo from before, or another kind, doesn't count")
cr.see(None, [{"commodity_id": 42, "scu": 100, "bought": new}])
check(cr.current()["next"] == "sell", "bought it: on, even if the place isn't known")
n = len(said)
check(press(busy="in a jump") == (False, "in a jump") and len(said) == n, "not in a quantum jump")
check(press(run=lambda c: False) == (False, "VoiceAttack isn't running"), "VoiceAttack closed: it says so")

# the run as a load on the HAULING page
import hauls  # noqa: E402


def lot(ago, scu=100):
    return {"commodity_id": 42, "scu": scu, "bought": time.strftime("%Y-%m-%dT%H:%M:%S.000", time.gmtime(time.time() - ago))}


def stops(here, *lots):
    return [(x["place"], x["here"], *(hauls.words(x[k]) for k in ("load", "drop")), x["contracts"]) for x in hauls.stops([cr.job(here, lots)], here)]


BP, EH = "Baijini Point", "Everus Harbor"
cr.choose(route(BP, EH))
check(stops(None) == [(BP, False, "100 Laranite", "", 0), (EH, False, "", "100 Laranite", 0)], "picked: load it, then drop it")
check(cr.job(None, [lot(7200)])["drops"][0]["loaded"] is False, "cargo from hours ago isn't this run's")
cr.see(BP)
check(stops(BP)[0][:3] == (BP, True, "100 Laranite"), "there, not bought yet: still to load")
cr.see("Hurston")
check(stops("Hurston")[0][0] == BP, "drifted off: still to load")
cr.see("Quantum travel", jumping=True)
check(stops(None) == [(EH, False, "", "100 Laranite", 0)], "jumped away with nothing on record: taken as bought")
cr.choose(route(BP, EH))
PT = "Port Tressler"
cr.see(PT, [lot(60, 96)])
check(cr.current()["next"] == "sell" and stops(PT, lot(60, 96)) == [(PT, True, "96 Laranite", "", 0), (EH, False, "", "96 Laranite", 0)],
      "bought somewhere else just before picking it: to load there, as much as you got")
cr.see("Stanton space", [lot(60, 96)])
check(cr.job("Stanton space", [lot(60, 96)])["drops"][0]["loaded"] is False, "out at the loading dock: not aboard yet")
cr._run = None
cr.see("Quantum travel", [lot(60, 96)], jumping=True)
check(stops(None, lot(60, 96)) == [(EH, False, "", "96 Laranite", 0)], "jumped away with it: aboard")
cr.see(EH, [lot(60, 96)])
check(stops(EH, lot(60, 96)) == [(EH, True, "", "96 Laranite", 0)], "at the far end, not sold yet: drop it here")
check(stops(EH)[0][:3] == (BP, False, "100 Laranite"), "sold: round again")
cr.clear()
check(cr.job() is None, "no run, no load")


def trade(side, ago, scu, unit):
    return {"time": lot(ago)["bought"], "side": side, "guid": "g", "scu": scu, "unit": unit, "commodity_id": 42, "channel": "LIVE",
            **({"paid": scu * unit} if side == "sell" else {})}


# what the runs made
day = time.time() - 9000
check(cr.totals("LIVE", day) == (0, 0), "nothing sold yet")
old = [trade("buy", 8000, 50, 1), trade("sell", 7000, 50, 9), trade("buy", 6000, 500, 1), dict(trade("buy", 5, 500, 1), channel="PTU")]
cr.choose(route(BP, EH))
b1 = old + [trade("buy", -10, 100, 10)]
cr.see(BP, [lot(-10)], b1)
check(cr.totals("LIVE", day) == (0, 0), "a sale from before you picked it isn't the run's")
cr.see(None, [lot(-10)], b1, jumping=True)
s1 = b1 + [trade("sell", -20, 60, 25)]
cr.see(EH, [lot(-10, 40)], s1)
check(cr.totals("LIVE", day) == (1, 900), "sold some: what it made, less what it cost")
s2 = s1 + [trade("sell", -30, 40, 25)]
cr.see(EH, [], s2)
cr.see(EH, [], s2)
check(cr.totals("LIVE", day) == (1, 1500) and cr.current()["next"] == "buy", "the rest of it: still one delivery, and counted once")
cr._run = cr._sales = None
check(cr.totals("LIVE", day) == (1, 1500), "kept over a restart")
check(cr.totals("PTU", day) == (0, 0) and cr.totals("LIVE", time.time() + 99) == (0, 0), "not on another channel, or another day")
cr.see(EH, [], s1)
check(cr.totals("LIVE", day) == (1, 900), "a sale the shop turned down comes off again")
r2 = s2 + [trade("buy", -40, 100, 10), trade("sell", -50, 100, 8)]
cr.see(None, [], r2)
check(cr.totals("LIVE", day) == (2, 1300), "the next round, sold at a loss")
cr.clear()
cr.see(None, [], r2 + [trade("sell", -60, 9, 99)])
check(cr.totals("LIVE", day) == (2, 1300), "stopped: the totals stay, and later sales aren't a run's")
cr.choose(route(BP, EH))
cr.see(PT, [lot(60)], [trade("buy", 60, 100, 10)])
cr.see(PT, [], [trade("buy", 60, 100, 10), trade("sell", -70, 100, 20)])
check(cr.current()["next"] == "buy", "sold somewhere else: round again")
cr.clear()
cr.choose(route("Rappel", "New Babbage"))
check(press()[0] is False and len(said) == n, "a place HCS doesn't know isn't sent")
cr.clear()
check(cr.current() is None, "stopped")

print("All passed." if not fails else f"{len(fails)} failed")
sys.exit(bool(fails))
