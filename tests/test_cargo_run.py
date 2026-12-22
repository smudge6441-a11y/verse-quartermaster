"""Checks cargo_run.py: the run's stops in turn, and what HCS is asked for:  python tests/test_cargo_run.py"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import cargo_run as cr  # noqa: E402

cr.FILE = os.path.join(tempfile.mkdtemp(prefix="vq-run-"), "run.json")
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
cr.see(None, [{"commodity_id": 42, "bought": new}])
check(cr.current()["next"] == "sell", "bought it: on, even if the place isn't known")
n = len(said)
check(press(busy="in a jump") == (False, "in a jump") and len(said) == n, "not in a quantum jump")
check(press(run=lambda c: False) == (False, "VoiceAttack isn't running"), "VoiceAttack closed: it says so")
cr.choose(route("Rappel", "New Babbage"))
check(press()[0] is False and len(said) == n, "a place HCS doesn't know isn't sent")
cr.clear()
check(cr.current() is None, "stopped")

print("All passed." if not fails else f"{len(fails)} failed")
sys.exit(bool(fails))
