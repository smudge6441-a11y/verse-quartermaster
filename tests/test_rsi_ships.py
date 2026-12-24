"""Ships RSI lists and UEX doesn't have yet: added from RSI's ship matrix, and nothing twice."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import fleet  # noqa: E402

bad = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        bad.append(what)


def uex(name, short, maker):
    return {"name": name, "short": short, "slug": "", "maker": maker, "scu": 0, "crew": "1", "roles": [], "size": "",
            "concept": False, "salvage": False, "loaners": []}


def rsi(i, name, maker, status="flight-ready", scm=None, **kw):
    return dict({"id": i, "name": name, "manufacturer": {"name": maker}, "production_status": status, "scm_speed": scm,
                 "size": "Medium", "focus": "Fabrication", "max_crew": 1, "cargocapacity": 2}, **kw)


UEX = {"256": uex("Greycat MTC", "MTC", "Greycat Industrial"), "137": uex("Tumbril Nova Tank", "Nova Tank", "Tumbril"),
       "5": uex("Crusader Ares Star Fighter Ion", "Ares Star Fighter Ion", "Crusader Industries"),
       "6": uex("Argo MPUV Cargo", "MPUV Cargo", "Argo Astronautics"), "7": uex("Argo MPUV Personnel", "MPUV Personnel", "Argo Astronautics")}
MATRIX = [rsi(324, "MFC", "Greycat Industrial"), rsi(1, "MTC", "Greycat Industrial"), rsi(2, "Nova", "Tumbril"),
          rsi(3, "Ares Ion ", "Crusader Industries", scm=200), rsi(4, "MPUV", "Argo Astronautics", scm=150),
          rsi(9, "Newship", "Drake Interplanetary", "in-concept", size="large", cargocapacity=None)]

got = fleet.only_rsi(UEX, MATRIX)
check(sorted(got) == ["rsi-324", "rsi-9"], f"only the ships UEX doesn't have: {sorted(got)}")
m = got["rsi-324"]
check((m["name"], m["short"], m["size"], m["scu"], m["concept"]) == ("Greycat MFC", "MFC", "Vehicle", 2, False)
      and m["roles"] == ["fabrication", "ground vehicle"], f"the MFC as a ground vehicle: {m}")
check(got["rsi-9"]["concept"] and got["rsi-9"]["size"] == "Large" and got["rsi-9"]["scu"] == 0, "a concept ship isn't called a ground vehicle")
every = {**UEX, **got}
check(fleet.Matcher(every)("Greycat Industrial MFC") == "rsi-324", "a hangar's MFC matches it")
later = {**UEX, "300": uex("Greycat MFC", "MFC", "Greycat Industrial")}
check("rsi-324" not in fleet.only_rsi(later, MATRIX), "once UEX has it, UEX's is the one used")
p = fleet.with_store({}, every, {"mfc": {"price": 50.0, "on_sale": True, "upgrade_to": True, "warbond": 0, "on_sale_warbond": False}})
check(p["rsi-324"]["price"] == 50.0 and p["rsi-324"]["on_sale"], f"its price from RSI's store: {p['rsi-324']}")
print("FAILED: " + "; ".join(bad) if bad else "All passed.")
sys.exit(bool(bad))
