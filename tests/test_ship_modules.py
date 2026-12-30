"""Cargo of a ship whose module decides it (the Galaxy): python tests/test_ship_modules.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
import cargo                                        # noqa: E402
import web_apps                                     # noqa: E402
from ship_modules import with_grids, with_module    # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


def mod(name, ship="Galaxy"):
    return {"name": name, "ship": ship}


CARGO, MED, REF = mod("Galaxy - Cargo Module"), mod("Galaxy - Med Bay Module"), mod("Galaxy - Refinery Module")
UEX = {"name": "RSI Galaxy", "scu": 468}
for owned, want, what in (([], 64, "no module: the bare ship"), (None, 64, "modules not read yet"),
                          ([CARGO], 792, "Cargo Module"), ([MED], 68, "Med Bay Module"), ([REF], 64, "Refinery Module"),
                          ([MED, CARGO], 792, "two modules: the one with more cargo"),
                          ([mod("Retaliator - Cargo Module", "Retaliator")], 64, "another ship's cargo module")):
    check(with_module(UEX, owned)["scu"], want, what)
check(UEX["scu"], 468, "UEX's own data isn't changed")
other = {"name": "Drake Corsair", "scu": 72}
check(with_module(other, [CARGO]) is other, True, "other ships are left alone")

side = {"w": 2, "l": 4, "h": 4, "scu": 32, "box": 16, "max": [2, 4, 2], "outside": False}
wiki = {"name": "RSI Galaxy", "short": "Galaxy", "scu": 64, "grids": [side, dict(side)]}
full = with_grids(wiki, "RSI Galaxy", [MED, CARGO])
check((full["scu"], len(full["grids"])), (792, 5), "the Cargo Module's grids join the ship's")
check((wiki["scu"], len(wiki["grids"])), (64, 2), "the saved grids aren't changed")
check(with_grids(full, "RSI Galaxy", [CARGO])["scu"], 792, "grids that have the module already don't get it twice")
check(with_grids(None, "RSI Galaxy", [CARGO]), None, "no grids known")
hold, left = cargo.pack(full, [(792, [])])
check((hold.scu(), bool(left)), (792, False), "792 SCU of a commodity packs in full")

# Trade routes: a page left open with UEX's 468 in its cargo box doesn't bring it back
web_apps.load_modules = lambda: [CARGO]
v = web_apps.TradeView()
v.cfg = type("Cfg", (dict,), {"save": lambda self: None})(ship="RSI Galaxy", scu=468)
v.job.data = type("Data", (), {"ships": [UEX, other]})()
check((v.own_cargo(), v.cfg["scu"]), (True, 792), "468 becomes 792")
v.cfg["scu"] = 720
check((v.own_cargo(), v.cfg["scu"]), (True, 792), "so does the 4.10.3 figure")
check((v.own_cargo(), v.cfg["scu"]), (False, 792), "792 stays")
v.cfg["scu"] = 68
check((v.own_cargo(), v.cfg["scu"]), (False, 68), "a number typed in is kept")
v.cfg.update(ship="Drake Corsair", scu=72)
check((v.own_cargo(), v.cfg["scu"]), (False, 72), "another ship's cargo is left alone")

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
