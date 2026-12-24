"""The cargo record when the game turns a sale down, and both log readers when the game replaces its log:
python tests/test_cargo_ledger.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import gamelog as g          # noqa: E402
import sc_telemetry          # noqa: E402
import sclog                 # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", what)


GUID = "0a1b2c3d-0000-0000-0000-000000000001"
SELL = ("<2026-12-20T10:00:{:02}.000Z> <CEntityComponentCommodityUIProvider::SendCommoditySellRequest> shopName[TDD] "
        "amount[{}] resourceGUID[" + GUID + "] quantity[{}]")
FAILED = "<2026-12-20T10:00:{:02}.000Z> <X> Commodity Transaction Response Error type[Selling]"
s = g.Session()
led = g.CargoLedger()
led.apply("LIVE", [("2026-12-20T09:00:00.000", "buy", GUID, 10.0, 1000.0, 100.0, "TDD", "A"),
                   ("2026-12-20T09:01:00.000", "buy", GUID, 5.0, 750.0, 150.0, "TDD", "B")])
before = {k: (v["scu"], v["cost"]) for k, v in led.lots("LIVE").items()}
held = lambda: {k: (round(v["scu"], 6), round(v["cost"], 6)) for k, v in led.lots("LIVE").items()}     # noqa: E731


def feed(*lines):
    for ln in lines:
        s.feed(ln)
    events, s.cargo_events[:] = list(s.cargo_events), []
    led.apply("LIVE", events)
    return events


sold = feed(SELL.format(1, 2000, 12))
check(len(held()) == 1 and s.earned == 2000, "a sale comes out of both lots")
no = feed(FAILED.format(2))
check(held() == before and s.earned == 0, f"turned down after it was counted: the cargo is back {held()}")
check(not [t for t in led.data["LIVE"]["trades"] if t["side"] == "sell"], "and it's not among your trades")
led.apply("LIVE", sold + no)
check(held() == before, "the same log lines again change nothing")
feed(SELL.format(3, 500, 4), FAILED.format(4))
check(held() == before, "both lines read at once")
feed(FAILED.format(5))
check(held() == before and s.earned == 0, "an error with no sale before it changes nothing")
feed(SELL.format(6, 500, 4))
check(sum(v[0] for v in held().values()) == 11, "a sale that goes through stays sold")

# writing the record fails once: nothing is lost, and it's written later
save, led.save = led.save, lambda: (_ for _ in ()).throw(OSError("disk full"))
led.apply("LIVE", [("2026-12-20T11:00:00.000", "buy", GUID, 3.0, 300.0, 100.0, "TDD", "C")])
led.save = save
check(g.CargoLedger().lots("LIVE").get(GUID + "|C") is None and led.lots("LIVE")[GUID + "|C"]["scu"] == 3, "not written yet, but kept")
led.flush()
check(g.CargoLedger().lots("LIVE")[GUID + "|C"]["scu"] == 3, "and written the next time")
import game_live             # noqa: E402
check(game_live.remove_cargo(f"LIVE|{GUID}|C") and GUID + "|C" not in led.lots("LIVE"), "a lot taken off on the page is gone")

real_save, led.save = led.save, lambda: (_ for _ in ()).throw(OSError("disk full"))
led.apply("LIVE", [("2026-12-20T12:00:00.000", "buy", GUID, 4.0, 400.0, 100.0, "TDD", "D"),
                   ("2026-12-20T12:00:01.000", "buy", GUID, 1.0, 100.0, 100.0, "TDD", "E")])
led.save = real_save
check(game_live.remove_cargo(f"LIVE|{GUID}|D"), "a lot not written yet can be taken off")
led.flush()
now = g.CargoLedger().lots("LIVE")
check(GUID + "|D" not in now and now[GUID + "|E"]["scu"] == 1, "it stays off, and the purchase beside it is kept")

# a sale turned down after more was bought, and one that took a crumb with it
OTHER = "0f0f0f0f-0000-0000-0000-00000000000f"
led.apply("LIVE", [("2026-12-20T13:00:00.000", "buy", OTHER, 10.0, 100.0, 10.0, "TDD", "F"),
                   ("2026-12-20T13:01:00.000", "sell", OTHER, 5.0, "F"),
                   ("2026-12-20T13:01:01.000", "buy", OTHER, 5.0, 150.0, 30.0, "TDD", "F"),
                   ("2026-12-20T13:01:02.000", "unsold")])
lot = led.lots("LIVE")[OTHER + "|F"]
check((lot["scu"], lot["cost"]) == (15, 250) and abs(lot["unit"] - 250 / 15) < 1e-9, f"the average price is worked out again {lot}")
led.apply("LIVE", [("2026-12-20T14:00:00.000", "buy", OTHER, 1.0, 100.0, 100.0, "TDD", "G"),
                   ("2026-12-20T14:01:00.000", "sell", OTHER, 0.995, "G"),
                   ("2026-12-20T14:01:01.000", "unsold")])
lot = led.lots("LIVE")[OTHER + "|G"]
check((lot["scu"], lot["cost"]) == (1, 100), f"the whole lot comes back {lot}")

# only some of the boxes picked: real lines from 22 Dec 2026, where the quantity is the whole hold
PICK = "0d0d0d0d-0000-0000-0000-00000000000d"
BOXES = ("<2026-12-20T14:30:{:02}.000Z> <CEntityComponentCommodityUIProvider::SendCommoditySellRequest> shopName[Admin] "
         "amount[{}] resourceGUID[" + PICK + "] autoLoading[1] quantity[{}] transactionMode[{}] Cargo Box Data:  {}")
led.apply("LIVE", [("2026-12-20T14:30:00.000", "buy", PICK, 792.0, 2585341.0, 3264.3, "Admin", "P")])
picked = lambda: sum(v["scu"] for k, v in led.lots("LIVE").items() if k.startswith(PICK))     # noqa: E731
feed(BOXES.format(1, 123700, 792, "CargoGrid", "[boxSize[4] | unitAmount[9]]"))
check(picked() == 756, f"36 of 792 SCU sold from the ship: 756 left {picked()}")
feed(BOXES.format(2, 0, 756, "CargoGrid", ""), FAILED.replace("10:00", "14:30").format(3))
check(picked() == 756, f"no boxes picked and turned down: nothing goes {picked()}")
feed(BOXES.format(4, 2290749, 756, "Location", "[boxSize[4] | unitAmount[175]]"))
check(picked() == 56, f"700 more from a hangar: 56 left {picked()}")
check([round(t["unit"]) for t in led.data["LIVE"]["trades"] if t["guid"] == PICK][1:] == [3436, 3272], "with the price per SCU really paid")
led.apply("LIVE", [("2026-12-20T14:31:00.000", "buy", PICK, 710.0, 100.0, 1.0, "Admin", "P")])
feed(BOXES.replace("14:30", "14:32").format(5, 2253936, 766, "ResourceContainer", "[boxSize[1] | unitAmount[38]] [boxSize[4] | unitAmount[58]]"))
check(picked() == 0, f"a box list that misses some: the quantity counts {picked()}")

# part-filled boxes: the game logs 1.2 SCU as 2 (a real sale at MIC-L1, 22 Dec 2026)
PART = "0c0c0c0c-0000-0000-0000-00000000000c"


def sell(at, scu, paid, where="M"):
    return (f"2026-12-20T{at}.000", "sell", PART, float(scu), where, float(paid), "Admin")


def sales():
    return [(t["scu"], round(t["unit"])) for t in led.data["LIVE"]["trades"] if t["guid"] == PART]


led.apply("LIVE", [sell("15:00:00", 116, 1500338), ("2026-12-20T15:00:01.000", "unsold"), sell("15:00:05", 2, 15627)])
check(sales() == [(1.21, 12934)], f"a sale turned down gives the price for part-filled boxes {sales()}")
led.apply("LIVE", [sell("15:00:15", 112, 1458664), ("2026-12-20T15:00:16.000", "unsold"), sell("15:00:20", 2, 26047)])
check(sales() == [(1.2, 13024), (2, 13024)], f"a better price after it puts it right, and full boxes stay as logged {sales()}")
led.apply("LIVE", [sell("15:01:00", 4, 50000), sell("15:02:00", 336, 181759)])
check(sales()[2:] == [(4, 12500), (336, 541)], f"a price that moved a little, or a sale only part taken, stays as logged {sales()}")
led.apply("LIVE", [sell("15:03:00", 2, 15000, "N"), sell("16:30:00", 2, 15000)])
check(sales()[4:] == [(2, 7500), (2, 7500)], f"prices from another place, or long before, don't count {sales()}")

# the patch's totals: only LIVE's money, and a reset during a session
import datetime as dt        # noqa: E402
import game_companion as gc  # noqa: E402


class Cfg(dict):
    def save(self):
        pass


c = gc.Companion(Cfg(game={"enabled": True}), None)
c.session.version, c.session.start = "5.0", dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
c.money_key, c.money_now = "LIVE/now", (100, 10)
c.money_hist = {"LIVE/a": {"version": "5.0", "income": 1000, "spent": 50, "end": "2026"},
                "PTU/b": {"version": "5.0", "income": 9_000_000, "spent": 1, "end": "2026"}}
check(c.money_totals() == (1100, 60, 100), f"PTU money isn't in LIVE's totals {c.money_totals()}")
c.session.deaths = 2
c.reset_patch()
check(c.patch_now()["deaths"] == 0 and c.money_totals() == (0, 0, 100), "a reset starts from nothing, and the session keeps its income")
c.session.deaths, c.money_now = 3, (150, 30)
check(c.patch_now()["deaths"] == 1 and c.money_totals() == (50, 20, 150), f"what comes after it counts {c.money_totals()}")

# the game moves Game.log away and starts one that's already longer than what was read
with tempfile.TemporaryDirectory() as tmp:
    log = Path(tmp, "Game.log")
    line = "<GameTelemetry> Local services server is running on 127.0.0.1:{}\n"
    log.write_text(line.format(2942))
    find = sc_telemetry.AddressFinder(str(log))
    state = type("S", (), {"resets": 0, "lines": None, "feed": lambda self, ln: self.lines.append(ln),
                           "reset": lambda self: (setattr(self, "resets", self.resets + 1), self.lines.clear())})()
    state.lines = []
    tail = sclog.LogTail(str(log), state, follow=False)
    tail.poll()
    check(find() == "127.0.0.1:2942" and find() == "127.0.0.1:2942" and not state.resets, "the first log read")
    log.rename(Path(tmp, "old.log"))
    log.write_text(line.format(3000) + "more\n" * 50)
    tail.poll()
    check(find() == "127.0.0.1:3000", "telemetry's address comes from the new log")
    check(state.resets == 1 and "3000" in state.lines[0], "the data screen reads the new log from its start")
# trades made before the log says which station it is get its name once the same shop shows up with it known
g.CargoLedger.FILE = Path(tempfile.mkdtemp(prefix="vq-place-"), "cargo.json")
s, led = g.Session(), g.CargoLedger()
s.system = "Stanton"
AT = "<2026-12-23T13:{}.000Z> "
KIOSK = AT + ("<CEntityComponentCommodityUIProvider::SendCommoditySellRequest> shopId[{}] shopName[Admin] amount[{}] resourceGUID["
              + GUID + "] quantity[{}] transactionMode[ResourceContainer]")
BUY = AT + ("<CEntityComponentCommodityUIProvider::SendCommodityBuyRequest> shopId[7] shopName[Admin] price[500] "
            "shopPricePerCentiSCU[1] resourceGUID[" + GUID + "] quantity[500 cSCU]")
places = lambda: [t["where"] for t in led.data["LIVE"]["trades"]]     # noqa: E731
first = feed(KIOSK.format("10:23", 7, 200, 2), KIOSK.format("10:30", 8, 100, 1), BUY.format("10:42"))
check(places() == ["Stanton"] * 3, "no station yet: only the system")
s.location = "microTech"
check(not feed(KIOSK.format("11:00", 7, 100, 1) + " ")[1:] and places()[0] == "Stanton", "a planet isn't a station")
s.location = "MIC-L1 Shallow Frontier Station"
check(not feed(AT.format("13:46") + "<X> shopId[9]"), "another shop says nothing about them")
last = feed(KIOSK.format("16:07", 7, 8800, 88))
MIC = "MIC-L1 Shallow Frontier Station"
check(places() == [MIC, "Stanton", MIC, "microTech", MIC], f"the same shop names its earlier trades only {places()}")
was = json.dumps(led.data)
led.apply("LIVE", first + last)
check(json.dumps(led.data) == was, "the same log again changes nothing")
s, led = g.Session(), g.CargoLedger()
s.system = "Stanton"
led.data = {"LIVE": {"applied": "", "lots": {}}}
led.unsaved = True
feed(BUY.format("20:00"))
s.location = MIC
feed(AT.format("20:05") + "<X> shopId[7]")
lots = led.lots("LIVE")
check(list(lots) == [f"{GUID}|{MIC}"] and lots[f"{GUID}|{MIC}"]["scu"] == 5 and lots[f"{GUID}|{MIC}"]["where"] == MIC,
      "cargo you hold moves to the station too")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
