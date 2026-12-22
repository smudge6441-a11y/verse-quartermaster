"""Price reports to UEX, against a pretend UEX: python tests/test_uex.py"""
import base64
import datetime as dt
import io
import json
import os
import stat
import sys
import tempfile
import time

HOME = os.environ["HOME"] = tempfile.mkdtemp(prefix="vq-home-")
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"), os.path.dirname(os.path.abspath(__file__))]
import fake_api             # noqa: E402
fake_api.install()
from PIL import Image       # noqa: E402
import tradedata            # noqa: E402
import uex_report as uex    # noqa: E402
import web_apps             # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


now = time.time()


def trade(ago, unit, scu=100.0, guid="g1", **o):
    at = dt.datetime.fromtimestamp(now - ago, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000")
    return {"channel": "LIVE", "time": at, "side": "sell", "guid": guid, "scu": scu, "unit": unit, "shop": "SCShop_Admin_x",
            "where": "MIC-L1 Shallow Frontier Station", "name": "Construction Materials", "commodity_id": 19, "logged": scu, **o}


good = trade(600, 13004.5, 112.0)
trades = [good, trade(700, 900.0, 336.0), trade(5000, 13023.8, 1.2, guid="g2", logged=2.0), trade(4 * 86400, 12600.0, guid="g3"),
          trade(100, 0.0, guid="g4"), trade(100, 50.0, guid="g5", channel="PTU"), trade(100, 50.0, guid="g6", commodity_id=None)]
check([uex.key(t) for t in uex.worth_sending(trades)], [uex.key(good)],
      "only prices that can be trusted: not part-filled, part-taken, old, unsold, PTU or unnamed")
web_apps.game_live.cargo_trades = lambda limit=12: trades
v = web_apps.TradeView()
d = v.job.data = tradedata.Data()
T = lambda title, place: {"name": place, "title": title, "place": place, "system": "Stanton"}    # noqa: E731
M = "MIC-L1 Shallow Frontier Station"
d.terminals = {"239": T("Ore Sales - MIC-L1", M), "54": T("Admin - MIC-L1", M), "66": T("Admin - Port Tressler", "Port Tressler")}
d.prices = [{"commodity": "19", "terminal": t, "buy": 0, "sell": p, "source": "UEX", "updated": now} for t, p in (("54", 12000), ("66", 30000))]
shots = os.path.join(HOME, "Pictures", "Screenshots")
os.makedirs(shots)
pic = os.path.join(shots, "a.png")
Image.effect_noise((2000, 1000), 90).save(pic)
os.utime(pic, (now - 540, now - 540))
other = os.path.join(HOME, "private.png")
Image.new("RGB", (50, 50)).save(other)

small, big = trade(900, 13023.8, 2.0, guid="g9"), trade(400, 13004.5, 112.0, guid="g9")
check([t["scu"] for t in uex.worth_sending([small, big, trade(500, 700.0, 300.0, guid="g9")])], [112.0], "the biggest of the sales near the best price")
check((uex.terminals_at(dict(good, where="Stanton"), d.terminals), uex.terminals_at(dict(good, where="Tressler"), d.terminals)), ([], ["66"]), "a system's name isn't a place")

# the keys
check("isn't a Datarunner" in v.do_uex_keys({"token": "good-token", "secret": "no-runner"})["message"], True, "an account that can't report is told so")
check("access token" in v.do_uex_keys({"token": "bad", "secret": "good-secret"})["message"], True, "a wrong token is told apart")
check((v.do_uex_keys({"token": "", "secret": ""}).get("ok"), os.path.exists(uex.KEYS)), (None, False), "empty boxes save nothing")
check((v.do_uex_keys({"token": "good-token", "secret": "good-secret"}).get("ok"), stat.S_IMODE(os.stat(uex.KEYS).st_mode)), (True, 0o600), "good keys are kept, for you only")
v.do_uex_keys({"token": "", "secret": ""})
uex.save_keys("good-token", "")
v.do_uex_keys({"token": "", "secret": "good-secret"})
check(uex.keys(), ("good-token", "good-secret"), "empty boxes don't lose them")
form = v.do_uex_form({})["form"]
check("good-secret" in json.dumps(form) or "good-token" in json.dumps(form), False, "the page never gets the keys back")
row = form["trades"][0]
check((row["terminals"], row["price"], [s["name"] for s in row["shots"]]), (["54", "239"], 13004, ["a.png"]), "the right terminal first, the price and the screenshot")

# sending
p = {"trade": row["key"], "terminal": "54", "price": "13004", "level": "0", "shot": pic, "crop": [0.25, 0.5, 0.75, 1]}
fake_api.REPORTS.clear()
check((v.do_uex_send(p).get("ok"), uex.sent()), (True, {}), "a test, unless told otherwise, and it isn't kept as sent")
body = fake_api.REPORTS[-1][2]
check((body["is_production"], body["id_terminal"], body["prices"]), (0, 54, [{"id_commodity": 19, "price_sell": 13004.0, "is_missing": 0}]), "what a report says")
check(abs(body["date_added"] - (now - 600)) < 2, True, "with the trade's time")
check(Image.open(io.BytesIO(base64.b64decode(body["screenshot"]))).size, (1000, 500), "and only the part of the screenshot in the box")
fake_api.REPORTS.clear()
check(("Are you sure" in v.do_uex_send(dict(p, terminal="66", test=False)).get("ask", ""), fake_api.REPORTS), (True, []), "far from UEX's price: asks first, sends nothing")
check("Are you sure" in v.do_uex_send(dict(p, terminal="239", test=False)).get("ask", ""), True, "so does a terminal UEX has no price at")
check(("isn't there" in v.do_uex_send(dict(p, shot=other))["message"], fake_api.REPORTS), (True, []), "no other picture on the PC can be sent")
check("wants a screenshot" in v.do_uex_send(dict(p, shot="", test=False))["message"] and not uex.sent(), True, "UEX's refusal is passed on")
check((v.do_uex_send(dict(p, test=False)).get("ok"), uex.sent()[row["key"]]["id"], fake_api.REPORTS[-1][2]["is_production"]), (True, 77, 1), "sent for real")
check("already" in v.do_uex_send(dict(p, test=False))["message"], True, "not twice")
check(v.do_uex_fate({"trade": row["key"]})["message"], "UEX says: pending", "what became of it, from your own report")
check((v.do_uex_take_back({"trade": row["key"]}).get("ok"), uex.sent(), fake_api.REPORTS[-1][:2]), (True, {}, ("DELETE", "/2.0/data_remove/id/77/")), "taken back")
v.do_uex_keys({"remove": True})
check(os.path.exists(uex.KEYS), False, "the keys can be removed")
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
