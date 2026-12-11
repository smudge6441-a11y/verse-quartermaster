"""Drives every tab of a running app (tests/run_fake.py) through its actions, as the page would, and
checks each reply:  python tests/test_api.py [PORT]"""
import json
import re
import sys
import time
import urllib.request

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47900
BASE = f"http://127.0.0.1:{PORT}"
fails = []


def call(tab, action, **p):
    req = urllib.request.Request(f"{BASE}/api/tab/{tab}/{action}", data=json.dumps(p).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        fails.append(f"{tab}/{action} {p.get('_changed', '')}: {e.code} {body}")
        return {}


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.load(r)


def check(cond, what):
    if not cond:
        fails.append(what)
    print(("ok   " if cond else "FAIL ") + what)


def rows(t):
    return (t or {}).get("rows", [])


def walk(rs):
    for r in rs:
        yield r
        yield from walk(r.get("kids", []))


init = get("/api/init")
C = {name: {k: v.get("value") for k, v in cs.items()} for name, cs in init["controls"].items()}

# ---------------------------------------------------------------- fleet
for _ in range(20):         # Auto-import reads Hangar Manager's store once the ship data is in
    r = call("fleet", "fill", **dict(C["fleet"], _changed=""))
    if rows(r.get("tables", {}).get("ships")):
        break
    time.sleep(0.3)
check("Hangar Manager (Edge" in r["text"]["status"], f"auto-import from Hangar Manager: {r['text']['status'][:90]!r}")
r = call("fleet", "import")
check("Imported 6 ships from Hangar Manager in Edge" in r.get("message", ""), f"fleet import: {r.get('message', '')[:80]!r}")
ships = rows(r["tables"]["ships"])
names = [x["c"][0] for x in walk(ships) if x.get("id") is not None]
check("Drake Cutlass Black" in names and "Zorblax 9000" in names and "Aegis Hammerhead" in names, f"fleet rows {names}")
check("Drake Dragonfly Star Kitten Edition" in names and "Drake Dragonfly Black" not in names, "special edition keeps its name")
for _ in range(50):       # vehicles a ship comes with are looked up on Fleetyards in the background
    comes = [x["c"] for x in walk(rows(call("fleet", "fill", **dict(C["fleet"], search="", _changed=""))["tables"]["ships"]))
             if x.get("id") is not None and x["c"][9].startswith("Comes with")]
    if comes:
        break
    time.sleep(0.1)
check([c[0] for c in comes] == ["Aegis Gladius"] and "Comes with the Aegis Hammerhead" in comes[0][9]
      and comes[0][10] == "", f"vehicle a ship comes with, from Fleetyards: {comes}")
check(r["labels"]["bb"].startswith("Buy-back & CCUs (3)"), f"buy-back label {r['labels']['bb']!r}")
f_ = call("fleet", "fill", **dict(C["fleet"], by="source", search="", _changed="by"))
check(sorted(g["c"][0].split("  ")[0] for g in rows(f_["tables"]["ships"])) == ["Gift / reward", "Pledge"], "fleet by source: gifts apart")
bb = {x["c"][0]: x["c"] for x in rows(r["tables"]["bb"])}
check(bb["Upgrade - Cutlass Black to Carrack Standard Edition"][5] == "$490.00"
      and bb["Standalone Ships - Vulture - 2 Year"][5] == "$175.00"
      and bb["Upgrade - Gladius to Hammerhead"][5] == "", f"buy-back values {bb}")
for by in ("role", "maker", "size", "pledge", "source", ""):
    r = call("fleet", "fill", **dict(C["fleet"], by=by, _changed="by"))
    check(bool(rows(r.get("tables", {}).get("ships"))), f"fleet group by {by or 'nothing'}")
r = call("fleet", "fill", **dict(C["fleet"], by="role", search="lti", _changed="search"))
check(len([x for x in walk(rows(r["tables"]["ships"])) if x.get("id") is not None]) == 1, "fleet search 'lti' finds 1")
f = call("fleet", "ship_form", index=None)["form"]
check(len(f["ships"]) == 11, "ship form lists UEX ships, special editions too")
call("fleet", "fill", **dict(C["fleet"], search="", by="role", _changed="search"))
r = call("fleet", "save_ship", index=None, vehicle="104", name="", nickname="Scrapyard", source="Bought in game",
         insurance="", pledge="", cost="3,500,000 aUEC")
check(any(x["c"][1] == "Scrapyard" for x in walk(rows(r["tables"]["ships"]))), "add a ship by hand")
zid = next(x["id"] for x in walk(rows(call("fleet", "fill", **dict(C["fleet"], search=""))["tables"]["ships"]))
           if x.get("c", [""])[0] == "Zorblax 9000")
r = call("fleet", "save_ship", index=zid, vehicle="106", name="", nickname="", source="Pledge", insurance="LTI",
         pledge="Mystery", cost="$20")
check(any(x["c"][0] == "Anvil Carrack" for x in walk(rows(r["tables"]["ships"]))), "edit a ship: pick its UEX ship")
r = call("fleet", "fill", **dict(C["fleet"], search="", by="role"))
mods = {x["c"][0]: x["c"] for x in rows(r["tables"]["mods"])}
check(mods.get("Carrack - Med Bay Module", [""] * 5)[4] == "$90.00" and mods.get("Gladius Tier 1 Module Left", [""] * 5)[4]
      == "in the pack" and r["labels"]["mods"] == "Modules & add-ons (2)", f"modules page {mods} {r['labels'].get('mods')}")

# ---------------------------------------------------------------- ccu (target ships)
def trows(r):
    """The targets table without the IAE shopping list, which is there only while the show is on."""
    return [t for t in rows(r["tables"]["targets"]) if t["id"] != "days"]


r = call("ccu", "fill", **dict(C["ccu"], _changed=""))
add = [o[0] for o in r["controls"]["add"]["options"] if len(o) < 3]
check("s:106" in add and any(o.startswith("p:") for o in add), f"CCU Add a target has ships and packs: {add[:4]}")
pack0 = next(o for o in add if o.startswith("p:"))
for target in ("s:106", "s:108", pack0):
    r = call("ccu", "fill", **dict(C["ccu"], add=target, _changed="add"))
    tops = trows(r)
    check(r["tables"]["targets"]["selected"] == f"t{len(tops) - 2}", f"CCU add {target}: picked it")
tops = trows(r)
check(len(tops) == 4 and tops[-1]["id"] == "total", f"CCU three targets and a total: {[t['c'][0] for t in tops]}")
check(all(t["c"][2].startswith("$") for t in tops[:3]), f"each target has a cost: {[t['c'][2] for t in tops]}")
total = sum(float(t["c"][2].strip("$").replace(",", "")) for t in tops[:3])
check(abs(total - float(tops[-1]["c"][2].strip("$").replace(",", ""))) < 0.01, "total adds up the targets")
days = next((t for t in rows(r["tables"]["targets"]) if t["id"] == "days"), None)
if days:        # only while IAE is on: each day's purchases, adding up to what's left to buy
    spent = sum(float(d["c"][2].strip("$").replace(",", "")) for d in days["kids"])
    first = [d["c"][0] for d in days["kids"]]
    check(spent <= total + 0.01 and first and all(d["kids"] for d in days["kids"]),
          f"IAE shopping list: {first} ${spent:,.2f} of ${total:,.2f}")
else:
    print("skip IAE shopping list: the show isn't on")
check("still to spend" in r["text"]["status"], f"CCU status {r['text']['status'][:90]!r}")
r = call("ccu", "fill", **dict(C["ccu"], add="s:106", _changed="add"))
check(len(trows(r)) == 4, "adding a target twice keeps one")
f = call("ccu", "from_form", index=1)["form"]
chain = [o[0] for o in f["options"] if o[0].startswith("t:")]
check(chain == ["t:106"], f"start from: the target above it {chain}")
r = call("ccu", "save_from", index=1, **{"from": "t:106"})
top = trows(r)[1]
best = top["kids"][0]["c"][0]
check("your new Anvil Carrack" in best and top["c"][2] == "$125.00", f"chained target upgrades the one above: {best!r} {top['c'][2]}")
r = call("ccu", "save_from", index=0, **{"from": "t:108"})
check(not any(o[0] == "t:108" for o in call("ccu", "from_form", index=0)["form"]["options"]), "no chaining from below")
r = call("ccu", "move_target", index=1, by=-1)      # now above the one it chained from: falls back
tops = trows(r)
check(r["tables"]["targets"]["selected"] == "t0" and tops[0]["c"][0].startswith("1.") and "Hammerhead" in tops[0]["c"][0],
      "move a target up")
check("isn't above it" in tops[0]["kids"][0]["c"][0], f"chain falls back when reordered: {tops[0]['kids'][0]['c'][0]!r}")
r = call("ccu", "save_from", index=0, **{"from": "109"})
r = call("ccu", "fill", **dict(C["ccu"], hangar=False, pay="cash", _changed="hangar"))
check(len(trows(r)) == 4, "CCU targets from scratch, new money only")
r = call("ccu", "remove_target", index=2)
check(len(trows(r)) == 3, "remove a target")
r = call("ccu", "remove_target", index=9)
check("Pick a target" in r.get("message", ""), "remove with nothing picked")
m = call("ccu", "melt_form")["form"]["pledges"]
check(len(m) >= 2, f"melt form: {len(m)} pledges")
r = call("ccu", "save_melts", melt={m[0]["id"]: True})
check("tables" in r, "save melts")
mf = call("ccu", "melting_form")["form"]["pledges"]
check(len(mf) >= 2 and not any(x["on"] for x in mf), f"melting form: {len(mf)} pledges, none ticked")
r = call("ccu", "save_melting", melting={mf[0]["id"]: True})
tops = trows(r)
check(tops[0]["id"] == "melt" and tops[0]["c"][0].startswith("Melting 1 pledge: +$"), f"melting row {tops[0]['c'][0]!r}")
check(call("ccu", "melting_form")["form"]["pledges"][0]["on"], "melting is kept")
money = lambda v: float(v.replace("−", "-").strip("$").replace(",", "") or 0)
bal = next(t for t in tops if t["id"] == "credit")
ins = sum(money(k["c"][5]) for k in bal["kids"])
check(abs(money(bal["c"][5]) - ins) < 0.01 and "left to plan with" in r["text"]["status"],
      f"store credit left adds up: {bal['c'][0]!r} = {[k['c'][5] for k in bal['kids']]}")
r = call("ccu", "save_melting", melting={})
check(trows(r)[0]["id"] != "melt", "stop melting")
pf = call("ccu", "packs_form")["form"]
r = call("ccu", "save_pack", index=None, name="My Duo", price=200, warbond=False, ships=["105", "109"])
check(any(t["c"][0].endswith("My Duo") for t in trows(r)), "add a pack by hand and plan it")
r = call("ccu", "save_pack", index=None, name="", price=1, ships=[])
check("name" in r.get("message", ""), "pack needs a name")
r = call("ccu", "save_pack", index=0, remove=True)
check("tables" in r, "remove a pack")

# ---------------------------------------------------------------- ships
for by in ("shop", "ship"):
    r = call("ships", "fill", **dict(C["ships"], by=by, system="", _changed="by"))
    check(len(rows(r["tables"]["buy"])) > 0 and len(rows(r["tables"]["rent"])) > 0, f"ship sales by {by}: {r['labels']}")
r = call("ships", "fill", **dict(C["ships"], by="shop", system="Stanton", search="gladius", _changed="system"))
check(len(rows(r["tables"]["buy"])) == 1 and r["controls"]["system"]["value"] == "Stanton", "ship sales: search and system")
r = call("ships", "fill", **dict(C["ships"], by="shop", system="", search="", page="concept", _changed="page"))
cs = {x["c"][0]: x for x in rows(r["tables"]["concept"])}
check(set(cs) == {"Aegis Odin", "MISC Starfarer Mk II"}, f"concept ships: UEX's and the matrix's {sorted(cs)}")
check(cs["Aegis Odin"]["c"][6] == "$950" and cs["Aegis Odin"]["c"][7] == "" and cs["Aegis Odin"]["c"][9] == "Hull concept complete" and cs["Aegis Odin"]["c"][8] == "",
      f"concept ship: pledge, not on sale, stage {cs['Aegis Odin']['c']}")
check(r["labels"]["concept"] == "Concept ships (2)" and "Concept ships: 2" in r["text"]["status"], "concept ships: label and status")
r = call("ships", "pick", table="concept", id=cs["Aegis Odin"]["id"])
h = r["html"]["concept"]
check("120 × 60 × 20 m" in h and "4–9" in h and "The Odin, a test ship." in h and "robertsspaceindustries.com/pledge/ships/odin" in h,
      "concept ship details: size, crew, description, RSI page")
r = call("ships", "fill", **dict(C["ships"], by="shop", system="", search="starfarer", page="concept", _changed="search"))
check([x["c"][0] for x in rows(r["tables"]["concept"])] == ["MISC Starfarer Mk II"], "concept ships: search")
r = call("ships", "fill", **dict(C["ships"], by="shop", system="", search="", page="buy", _changed="page"))

# ---------------------------------------------------------------- ship loadout
r = call("loadout", "fill", **dict(C["loadout"], _changed=""))
opts = r["controls"]["ship"]["options"]
check(opts[1][1].startswith("★") and any(o[0] == "v-buccaneer" for o in opts), f"loadout: your ships first {opts[:3]}")
r = call("loadout", "fill", **dict(C["loadout"], ship="v-gladius-pir", _changed="ship"))
lo = r["controls"]["ship"]
check(not any("Pirate" in o[1] for o in lo["options"]) and lo["value"] == "v-gladius",
      f"loadout folds the Gladius Pirate Edition into the Gladius: {lo['value']}")
r = call("loadout", "fill", **dict(C["loadout"], ship="v-gladius", _changed="ship"))
for _ in range(40):
    if rows(r.get("tables", {}).get("slots")):
        break
    time.sleep(0.25)
    r = call("loadout", "poll")
slots = {x["id"]: x["c"] for x in walk(rows(r["tables"]["slots"])) if x.get("id")}
check(slots.get("hardpoint_weapon_left", [""])[2:3] == ["Badger Repeater"] and "hardpoint_missile_rack/*" in slots
      and "stock" in r["html"]["title"], f"loadout: stock hardpoints {slots}")
check("1,200</b> DPS" in r["html"]["totals"], f"loadout: stock totals {r['html']['totals']!r}")
r = call("loadout", "pick", table="slots", id="hardpoint_weapon_left")
ids = [x["id"] for x in rows(r["tables"]["parts"])]
check(ids[0] == "__empty__" and ids[1] == "g-tarantula" and "g-stock" in ids, f"loadout: guns that fit, best first {ids}")
r = call("loadout", "pick", table="parts", id="g-tarantula")
check("(+650)" in r["html"]["totals"] and "64,000 aUEC" in r["html"]["totals"] and "Cousin Crow" in r["html"]["shop"],
      f"loadout: a new gun counts and costs {r['html']['totals']!r}")
call("loadout", "pick", table="slots", id="hardpoint_missile_rack/*")
r = call("loadout", "pick", table="parts", id="m-arrester")
check("Arrester" not in r["html"]["shop"], "loadout: an S3 missile doesn't go on an S2 rack")
r = call("loadout", "fill", **dict(C["loadout"], ship="v-gladius", _changed=""))
check("your build" in r["html"]["title"], "loadout: the build is kept")
r = call("loadout", "reset")
check("stock" in r["html"]["title"] and "nothing to buy" in r["html"]["shop"], "loadout: back to stock")

# ---------------------------------------------------------------- wikelo
for _ in range(40):
    r = call("wikelo", "fill", **dict(C["wikelo"], search="", kind="", _changed=""))
    if rows(r.get("tables", {}).get("contracts")):
        break
    time.sleep(0.25)
groups = {g["c"][0].split("  (")[0]: [k["c"][0] for k in g.get("kids", [])] for g in rows(r["tables"]["contracts"])}
check(groups == {"Ships & vehicles": ["RSI Polaris Wikelo Special"], "Armour": ["Ana Core Endro  (+1 more)"],
                 "Other": ["Polaris Bit"]}, f"wikelo: released contracts by kind {groups}")
r = call("wikelo", "pick", table="contracts", id="wk-1")
needs = {x["c"][0]: x["c"][1:] for x in rows(r["tables"]["needs"])}
check(needs.get("Wikelo Favor", [""])[0] == "50" and "Want Polaris" in needs.get("Polaris Bit", ["", ""])[1]
      and "buy at" in needs.get("Arden-SL Helmet", ["", ""])[1] and "+1,000" in r["html"]["detail"],
      f"wikelo: what to bring and how {needs}")
r = call("wikelo", "pick", table="needs", id="2")
check(r.get("data", {}).get("o_item") == "Arden-SL Helmet", "wikelo: a picked item goes to the Item finder")
r = call("wikelo", "pick", table="contracts", id="wk-2")
check([x["c"][:2] for x in rows(r["tables"]["needs"])] == [["Quantainium", "24 SCU"]], "wikelo: SCU needs")
r = call("wikelo", "fill", **dict(C["wikelo"], search="horn", kind="", _changed="search"))
check(len([k for g in rows(r["tables"]["contracts"]) for k in g.get("kids", [])]) == 1, "wikelo: search by item")
call("wikelo", "fill", **dict(C["wikelo"], search="", kind="", _changed="search"))

# ---------------------------------------------------------------- trade
r = call("trade", "fill", **dict(C["trade"], _changed=""))
ships_o = r["controls"]["ship"]["options"]
check(len(ships_o) > 3, "trade ship list")
r = call("trade", "fill", **dict(C["trade"], ship="Crusader C2 Hercules Starlifter", start="", system="Stanton", _changed="ship"))
check(r["controls"]["scu"]["value"] == 696, f"picking a ship fills its cargo: {r['controls']['scu']}")
p = dict(C["trade"], ship="Crusader C2 Hercules Starlifter", scu=696, start="", system="Stanton")
r = call("trade", "fill", **dict(p, _changed="scu"))
check(len(rows(r["tables"]["routes"])) > 0 and "Profit" in r["html"]["detail"], f"trade routes: {len(rows(r['tables']['routes']))}")
r2 = call("trade", "pick", table="routes", id=1)
check("buy" in r2.get("html", {}).get("detail", ""), "pick a route")
check(not any("Best In Show" in o[1] for o in ships_o), "trade ship list leaves out special editions")
check("Fits your Crusader C2 Hercules Starlifter as" in r2["html"]["detail"] and "max crate" in r2["html"]["detail"],
      "a trade route says how its cargo goes in the C2's grids")
st = next(o[0] for o in r["controls"]["start"]["options"] if "Port Tressler" in o[1])
r = call("trade", "fill", **dict(p, start=st, _changed="start"))
check(r["controls"]["system"]["value"] == "Stanton", "start follows into its system")
r = call("trade", "fill", **dict(p, start="Pyro|Ruin Station", system="Pyro", same=True, _changed="start"))
check("No profitable" in r["html"]["detail"] or rows(r["tables"]["routes"]), "nothing from Ruin Station explains why")
for sort in ("profit", "per_gm", "roi"):
    call("trade", "fill", **dict(p, sort=sort, _changed="sort"))
r = call("trade", "fill", **dict(p, start="", cargo="1", cargo_scu=400, paid=20, page="sell", _changed="cargo"))
check(len(rows(r["tables"]["sell"])) > 0 and "sell" in r["html"]["sell_detail"], "sell my cargo")
r = call("trade", "pick", table="sell", id=0)
check("Profit on what you paid" in r["html"]["sell_detail"], "pick a sale")

# ---------------------------------------------------------------- money
time.sleep(0.5)
r = call("money", "fill", **dict(C["money"], _changed=""))
check(len(rows(r["tables"]["missions"])) > 0, f"missions: {r['text']['status'][:60]!r}")
check("Salvage" in r["html"]["summary"], f"summary: {r['html']['summary'][:120]!r}")
check(r["controls"]["s_hold"]["value"] > 0, "salvage hold filled from the ship")
check(len(rows(r["tables"]["salvage"])) == 3, "salvage buyers")
check(len(r["haul"]["calc"]) == 1, "hauling example row")
mid = next(x["id"] for x in walk(rows(r["tables"]["missions"])) if x.get("id") is not None)
check("<b>" in call("money", "pick", table="missions", id=mid)["html"]["m_info"], "pick a mission")
p = dict(C["money"], m_mine=False, m_paid=False)
r = call("money", "fill", **dict(p, _changed="m_mine"))
check(len(list(x for x in walk(rows(r["tables"]["missions"])) if x.get("id") is not None)) == 5, "all 5 missions without filters")
form = call("money", "ranks_form")["form"]
check(any(g["name"] == "Covalex" for g in form["givers"]), f"ranks form: {[g['name'] for g in form['givers']]}")
r = call("money", "save_ranks", ranks={"Covalex": 9000})
r = call("money", "fill", **dict(C["money"], m_mine=True, m_paid=True, _changed="m_mine"))
titles = [x["c"][0] for x in walk(rows(r["tables"]["missions"])) if x.get("id") is not None]
check("Deliver medical supplies" in titles, f"rank set lets Covalex senior contracts show: {titles}")
r = call("money", "fill", **dict(C["money"], s_ship="104", _changed="s_ship"))
# cargo 420 plus the Reclaimer's 4.10.3 salvage buffer, 448 (money.SALVAGE_BUFFER)
check(r["controls"]["s_hold"]["value"] == 420 + 448, f"salvage: Reclaimer hold, cargo plus buffer ({r['controls']['s_hold']['value']})")
r = call("money", "fill", **dict(C["money"], s_ship="104", s_hold=300, s_fill=90, s_sell=20, _changed="s_hold"))
check("110 min" in r["text"]["s_note"], f"salvage run time: {r['text']['s_note'][:40]!r}")
buyers = {x["c"][0]: x.get("id") for x in rows(r["tables"]["salvage"])}
check(buyers.get("TDD - Area18") == "202" and r["tables"]["salvage"].get("multi"), f"salvage buyers carry their terminal: {buyers}")
r = call("money", "no_land", sel=["202"], names={"202": "TDD - Area18"})
names = [x["c"][0] for x in rows(r["tables"]["salvage"])]
check("TDD - Area18" not in names and "TDD - Area18" in r["text"]["s_note"], f"marked can't land: hidden and named {names}")
form = call("money", "no_land_form")["form"]
check([m["id"] for m in form["marks"]] == ["202"] and "no L ships" in form["marks"][0]["label"], f"marks listed: {form}")
r = call("money", "save_no_land", keep={"202": False})
check("TDD - Area18" in [x["c"][0] for x in rows(r["tables"]["salvage"])], "unmarked: shown again")
r = call("money", "fill", **dict(C["money"], s_material="19", s_hold=300, _changed="s_material"))
ref = [x["c"] for x in rows(r["tables"]["s_refine"])]
check(len(ref) == 3 and any(c[0] == "Admin - Port Tressler" and "13,000" in c[5] for c in ref)
      and any(c[0] == "Ruin Station Trade" and c[5] == "no" for c in ref)
      and any(c[0] == "Refinement Processing - Everus Harbor" and c[4] == "not reported" and "12,500" in c[5] for c in ref),
      f"salvage refineries, all of them, sells here: {ref}")
check("Port Tressler" in r["html"]["s_refine_note"] and "never haul" in r["html"]["s_refine_note"],
      f"refine and sell in one stop: {r['html']['s_refine_note'][:160]!r}")
check("refine and sell at <b>Admin - Port Tressler" in r["html"]["summary"], f"summary: {r['html']['summary'][:200]!r}")
r = call("money", "fill", **dict(C["money"], s_material="63", _changed="s_material"))
check(not rows(r["tables"]["s_refine"]) and "nothing to refine" in r["tables"]["s_refine"]["empty"], "RMC isn't refined")
r = call("money", "fill", **dict(C["money"], s_material="19", s_system="Stanton", _changed="s_system"))
ref = [x["c"][0] for x in rows(r["tables"]["s_refine"])]
check(sorted(ref) == ["Admin - Port Tressler", "Refinement Processing - Everus Harbor"]
      and len(rows(r["tables"]["salvage"])) == 2, f"salvage in Stanton only: {ref}")
r = call("money", "fill", **dict(C["money"], s_material="19", s_system="Pyro", _changed="s_system"))
check("Ruin Station Trade" in r["html"]["s_refine_note"] and "haul it" in r["html"]["s_refine_note"],
      f"Pyro: refine at Ruin, nothing buys it there: {r['html']['s_refine_note'][:140]!r}")
r = call("money", "fill", **dict(C["money"], s_material="19", s_system="", _changed="s_system"))
check(len(rows(r["tables"]["s_refine"])) == 3, "salvage, any system again")
r = call("money", "fill", **dict(C["money"], s_material="19", s_system="", s_hold=1000, s_rpct=50, s_rcost_scu=10,
                                 _changed="s_rpct"))
cash = lambda v: float(v.replace(",", "").split()[0].lstrip("$"))
top = rows(r["tables"]["salvage"])[0]["c"]
bonus = re.search(r"([+-][\d.]+)% at ", r["text"]["s_note"])
want = cash(top[4]) * 1000 * 0.5 * (1 + (float(bonus.group(1)) if bonus else 0) / 100) - 10 * 1000
check("Refined first: 1,000 SCU" in r["text"]["s_note"] and abs(cash(top[5]) - want) < 0.005 * want,   # the price shown is rounded
      f"construction materials refined before they're sold: {top[4]} x refined - 10/SCU = {top[5]} (want {want:,.0f})")
r = call("money", "fill", **dict(C["money"], s_material="63", s_hold=1000, _changed="s_material"))
top = rows(r["tables"]["salvage"])[0]["c"]
check(abs(cash(top[5]) - cash(top[4]) * 1000) < 2 and "Refined first" not in r["text"]["s_note"], "RMC sells as it comes")
rows_h = [{"name": "A", "pay": "48000", "scu": "96", "min": "25"}, {"name": "B", "pay": "90,000", "scu": "800", "min": "40"}]
r = call("money", "fill", **dict(C["money"], h_ship="102", h_rows=rows_h, _changed="h_rows"))
check(r["haul"]["calc"][1][0] == "2" and r["haul"]["best"] == 0, f"hauling, rows saved by 2.5: {r['haul']}")
check("<svg" in r["html"]["h_grid"] and "Doesn't fit" in r["html"]["h_info"], "hauling: 896 SCU drawn in a 696 SCU C2, too much")
rows_h = [{"on": True, "name": "Laranite", "cargo": "600", "pay": "", "min": ""},
          {"on": True, "name": "Covalex", "cargo": "4x8, 2x16", "pay": "30000", "min": "20"},
          {"on": False, "name": "Not loaded", "cargo": "10x32", "pay": "1", "min": "1"}]
r = call("money", "fill", **dict(C["money"], h_ship="102", h_rows=rows_h, _changed="h_rows"))
info = r["html"]["h_info"]
check("Everything fits" in info and "664 of 696 SCU" in info and "max crate 32" in info and "Not loaded" not in info,
      f"hauling: Laranite and a contract fit the C2 together, the unticked load left out: {info[:300]}")
check(r["html"]["h_grid"].count("Hold ") == 8, "hauling: the C2 drawn as two grids of four layers")
rows_h = [{"on": True, "name": "Big crates", "cargo": "2x32", "pay": "9000", "min": "10"},
          {"on": True, "name": "Bad", "cargo": "3 boxes", "pay": "", "min": ""}]
r = call("money", "fill", **dict(C["money"], h_ship="101", h_rows=rows_h, _changed="h_rows"))
ho = r["controls"]["h_ship"]["options"]
check(not any("Best In Show" in o[1] for o in ho) and any("Cutlass Black" in o[1] for o in ho),
      "hauling ship list leaves out special editions")
check(r["haul"]["calc"][0][0] == "won't fit" and "Doesn't fit" in r["html"]["h_info"]
      and "count x size" in r["html"]["h_info"], f"hauling: 32s in a Cutlass, and a typo: {r['haul']}")
rows_h = [{"on": True, "name": "Fill", "cargo": "46", "pay": "", "min": ""}]
r = call("money", "fill", **dict(C["money"], h_ship="101", h_rows=rows_h, _changed="h_rows"))
check("Everything fits" in r["html"]["h_info"] and "buy 40 SCU with <b>max crate 2</b>, then buy 6 SCU with <b>max crate 1</b>"
      in r["html"]["h_info"], f"hauling: a full Cutlass, bought in two steps: {r['html']['h_info'][:400]}")
for way in ("", "loot", "shop", "craft", "mine", "none"):
    r = call("money", "fill", **dict(C["money"], o_way=way, o_odd=True, _changed="o_way"))
    n = len(rows(r["tables"]["orders"]))
    print(f"     buy orders way={way or 'any'}: {n}")
r = call("money", "fill", **dict(C["money"], o_way="", o_odd=False, _changed="o_way"))
ords = rows(r["tables"]["orders"])
check(len(ords) == 4, f"buy orders, odd hidden: {[o['c'][0] for o in ords]}")
for o in ords:
    for _ in range(10):
        rp = call("money", "pick", table="orders", id=o["id"])
        if not rp.get("poll"):
            break
        time.sleep(0.4)
    check("wants" in rp["html"]["o_info"], f"pick order {o['c'][0]}: page {rp.get('page')}")
    if o["c"][0] == "Arden-SL Helmet":
        check(len(rows(rp["tables"]["o_loot"])) == 2 and rp["page"]["oways"] == "loot", "order: loot places")
    if "Killshot" in o["c"][0]:
        check(len(rows(rp["tables"]["o_make"])) == 1, f"order: make it {rows(rp['tables']['o_make'])}")
r = call("money", "posts")
check("Downloading" in r["text"]["o_note"], "refresh posts")

# mining: UEX alone, then with a Strata key
N = dict(C["money"], n_kind="ship", n_search="", n_system="")
r = call("money", "fill", **dict(N, _changed="n_kind"))
ores_ = {x["c"][0]: x["c"] for x in rows(r["tables"]["n_ores"])}
check({"Quantainium", "Titanium", "Hadanite"} <= set(ores_), f"mining without a key: UEX's ores {sorted(ores_)}")
check(ores_["Quantainium"][4] == "refined" and ores_["Quantainium"][3] == "96 aUEC", f"quantainium sold refined: {ores_['Quantainium']}")
check(ores_["Hadanite"][4] == "raw", "hadanite sold raw")
check("Strata API key" in r["html"]["n_note"] and not rows(r["tables"]["n_places"]), "no key: asks for one")
check(call("money", "strata_form")["form"]["has"] is False, "strata form: no key")
r = call("money", "save_strata_key", key="celd_wrong000000000")
check("didn't accept" in r.get("message", "") and "tables" not in r, f"bad key turned down: {r.get('message')!r}")
r = call("money", "save_strata_key", key="nonsense")
check("start with celd_" in r.get("message", ""), "key that isn't one")
r = call("money", "save_strata_key", key="celd_testkey123456")
check("saved" in r.get("message", ""), f"good key saved: {r.get('message')!r}")
for _ in range(20):
    r = call("money", "fill", **dict(N, _changed="n_kind"))
    if rows(r["tables"]["n_places"]):
        break
    time.sleep(0.3)
ores_ = {x["c"][0]: x for x in rows(r["tables"]["n_ores"])}
check(set(ores_) == {"Quantainium", "Titanium"}, f"ship ores from Strata: {sorted(ores_)}")
check(ores_["Titanium"]["c"][6] == "Admin - Everus Harbor +1 more (+9%)" and "Port Tressler" in ores_["Titanium"]["tip"]["6"],
      f"best refinery, with the tie: {ores_['Titanium']['c'][6]} {ores_["Titanium"].get("tip")}")
places_ = rows(r["tables"]["n_places"])
check([p["c"][0] for p in places_][0] == "Lyria", f"richest place first: {[p['c'][:4] for p in places_]}")
check(any("1 like it" in p["c"][0] for p in places_), "identical clusters folded into one row")
check("celd.space" in r["html"]["n_note"], "Strata credited")
check("Mining:" in call("money", "fill", **dict(N, _changed=""))["html"]["summary"], "mining in the summary")
rp = call("money", "pick", table="n_ores", id=ores_["Quantainium"]["id"])
check(len(rows(rp["tables"]["n_where"])) == 2 and len(rows(rp["tables"]["n_refine"])) == 2
      and rp["page"]["nways"] == "where", "pick an ore: where it is, refineries")
check(len(rows(rp["tables"]["n_sell"])) == 3, f"pick an ore: buyers {[x['c'] for x in rows(rp['tables']['n_sell'])]}")
r = call("money", "fill", **dict(N, n_system="Pyro", _changed="n_system"))
check([p["c"][1] for p in rows(r["tables"]["n_places"])] == ["Pyro"], "system filter on places")
r = call("money", "fill", **dict(N, n_kind="fps", _changed="n_kind"))
check([x["c"][0] for x in rows(r["tables"]["n_ores"])] == ["Hadanite"], "by-hand ores")
r = call("money", "fill", **dict(N, n_search="quant", _changed="n_search"))
check(len(rows(r["tables"]["n_ores"])) == 1 and len(rows(r["tables"]["n_places"])) == 2, "mining search")
check(call("money", "strata_form")["form"]["has"] is True, "strata form: key saved")
r = call("money", "save_strata_key", key="")
check("removed" in r.get("message", "") and not rows(r["tables"]["n_places"]), "key removed")

# ---------------------------------------------------------------- finder
r = call("finder", "fill", **dict(C["finder"], search="", section="", _changed="search"))
check("Type part" in r["html"]["head"], "finder starts empty")
r = call("finder", "fill", **dict(C["finder"], search="arden", _changed="search"))
items = rows(r["tables"]["items"])
check(len(items) == 1 and r.get("select") == {"items": "first"}, f"finder 'arden': {[i['c'] for i in items]}")
r = call("finder", "pick", table="items", id=items[0]["id"])
check("Shops:" in r["html"]["ways"] and len(rows(r["tables"]["loot"])) == 2 and len(rows(r["tables"]["market"])) == 2,
      "finder item detail: shops, loot, market")
check(r["show"]["to_craft"] and r["data"]["craft"] == "Arden-SL Helmet", "finder links to crafting")
for src in ("shops", "market", "loot", "craft"):
    r = call("finder", "fill", **dict(C["finder"], search="", section="Armor", source=src, _changed="source"))
    print(f"     finder Armor/{src}: {len(rows(r.get('tables', {}).get('items')))}")
r = call("finder", "fill", **dict(C["finder"], search="cf-337", section="", source="", system="Pyro", _changed="system"))
it = rows(r["tables"]["items"])
check(len(it) == 1 and it[0]["c"][2] == "1", "finder system filter on shops")

# ---------------------------------------------------------------- crafting
r = call("crafting", "fill", **dict(C["crafting"], search="", _changed=""))
bps = rows(r["tables"]["bps"])
check(len(bps) == 3, f"crafting: unlockable blueprints {[b['c'][0] for b in bps]}")
r = call("crafting", "pick", table="bps", id="bp-fs9")
for _ in range(20):
    if not r.get("poll"):
        break
    time.sleep(0.3)
    r = call("crafting", "pick", table="bps", id="bp-fs9")
ms = rows(r["tables"]["missions"])
check(len(ms) == 2 and all("%" in m["c"][6] for m in ms), f"crafting odds: {[m['c'][6] for m in ms]}")
r = call("crafting", "pick", table="missions", id=ms[0]["id"])
check("chance per completion" in r["html"]["detail"], "crafting mission detail")
r = call("crafting", "fill", **dict(C["crafting"], search="bracer", unlockable=True, _changed="search"))
check("No mission unlocks" in r["html"]["head"], "default blueprint explained")
r = call("crafting", "fill", **dict(C["crafting"], search="bracer", unlockable=False, _changed="unlockable"))
check(len(rows(r["tables"]["bps"])) == 1, "untick shows defaults")
# Owned blueprints (run_fake): Smart Citizen has FS-9 LMG; the game logs have FS-9 LMG (an old log) and
# Killshot Rifle (Game.log). Arden-SL Helmet only shows in an echo line, which doesn't count.
r = call("crafting", "fill", **dict(C["crafting"], search="", _changed=""))
own = {b["c"][0]: b["c"][3] for b in rows(r["tables"]["bps"])}
check(own == {"Arden-SL Helmet": "", "FS-9 LMG": "✓", "Killshot Rifle": "✓"}
      and "you own 2 (1 marked in Smart Citizen, 2 in your game logs)" in r["text"]["status"],
      f"crafting: owned from Smart Citizen and the game logs {own} {r['text']['status']!r}")
check([o[1] for o in r["controls"]["owned"]["options"]] == ["Owned or not", "Owned only (2)", "Not owned yet"],
      f"owned filter choices: {r['controls']['owned']['options']}")
r = call("crafting", "pick", table="bps", id="bp-fs9")
check("You own this blueprint</b> (marked in Smart Citizen and received in game" in r["html"]["head"],
      "owned blueprint says where from")
r = call("crafting", "pick", table="bps", id="bp-killshot")
check("You own this blueprint</b> (received in game, from your logs)" in r["html"]["head"], "owned from the logs only")
r = call("crafting", "fill", **dict(C["crafting"], search="", owned="missing", _changed="owned"))
check([b["c"][0] for b in rows(r["tables"]["bps"])] == ["Arden-SL Helmet"], "not owned yet")
r = call("crafting", "fill", **dict(C["crafting"], search="fs-9", owned="missing", _changed="search"))
check("You own it" in r["html"]["head"], "searching a hidden owned one explains")
r = call("crafting", "fill", **dict(C["crafting"], search="", owned="mine", _changed="owned"))
check(sorted(b["c"][0] for b in rows(r["tables"]["bps"])) == ["FS-9 LMG", "Killshot Rifle"]
      and r["controls"]["owned"]["value"] == "mine", "owned only")
call("crafting", "fill", **dict(C["crafting"], search="", owned="", _changed="owned"))

# ---------------------------------------------------------------- refinery jobs (typed in)
r = call("money", "jobs")
check(rows(r["tables"]["r_jobs"]) == [] and "No refinery jobs" in r["tables"]["r_jobs"]["empty"], "no refinery jobs yet")
form = call("money", "job_form")["form"]
check(any(x[0] == "11" and "Everus Harbor" in x[1] for x in form["refineries"]) and form["job"] is None
      and any(m[0] == "19" for m in form["materials"]) and "Dinyx Solventation" in form["methods"],
      f"job form: refineries, refined materials, methods: {form['materials']}")
mat19 = next(m[1] for m in form["materials"] if m[0] == "19")
r = call("money", "save_job", refinery="", where="", items=[], hours="1", minutes="0", cost="0")
check("tables" not in r and "refinery" in r.get("message", ""), f"a job with no refinery is turned down: {r.get('message')}")
r = call("money", "save_job", refinery="11", where="", items=[{"name": mat19, "scu": "", "mat": "19"}], hours="1", minutes="0")
jr = rows(r["tables"]["r_jobs"])
check(len(jr) == 1 and jr[0]["c"][2] == mat19 and jr[0]["c"][7] == "" and "13,000/SCU" in jr[0]["tip"]["7"]
      and "SCU" not in r["html"]["r_note"].split(".")[0], f"a job with no amounts: no worth, price in the tip: {jr and jr[0]}")
call("money", "job_remove", sel=[jr[0]["id"]])
r = call("money", "save_job", refinery="11", where="typed", items=[{"name": mat19, "scu": "10", "mat": "19"}],
         hours="2", minutes="30", cost="20000", method="Dinyx Solventation", note="first")
jr = rows(r["tables"]["r_jobs"])
check(len(jr) == 1 and jr[0]["c"][0] == "Refinement Processing - Everus Harbor" and jr[0]["c"][1] == "Stanton"
      and jr[0]["c"][4] == "2h 30m" and "20,000" in jr[0]["c"][6], f"job added, at the refinery picked: {jr and jr[0]['c']}")
check("130,000" in jr[0]["c"][7] and "110,000" in jr[0]["c"][8], f"worth and profit from UEX's price: {jr[0]['c'][7:9]}")
check("1 job at refineries" in r["html"]["r_note"] and "next in 2h 30m" in r["html"]["summary"]
      and len(r["data"]["r_due"]) == 1, f"note and summary: {r['html']['summary'][-80:]!r}")
jid = jr[0]["id"]
r = call("money", "save_job", id=jid, where="Shubin SMO-13", items=[{"name": "Odd stuff", "scu": "4"}],
         hours="0", minutes="0", new_time=True, cost="0")
jr = rows(r["tables"]["r_jobs"])
check(len(jr) == 1 and jr[0]["id"] == jid and jr[0]["c"][0] == "Shubin SMO-13" and jr[0]["c"][4] == "Ready to collect"
      and jr[0]["c"][7] == "", f"edited: a refinery typed in, ready, no price: {jr[0]['c']}")
check("1 ready" in r["html"]["summary"] and "Ready to collect at <b>Shubin SMO-13" in r["html"]["r_note"], "ready is called out")
check(call("money", "job_form", id=jid)["form"]["job"]["items"][0]["name"] == "Odd stuff", "the form opens the job to edit")
r = call("money", "job_collect", sel=[jid])
check(rows(r["tables"]["r_jobs"]) == [] and "1 collected job hidden" in r["html"]["r_note"]
      and "Refinery:" not in r["html"]["summary"] and r["data"]["r_due"] == [], "collected: hidden, off the summary")
r = call("money", "fill", **dict(C["money"], r_done=True, _changed="r_done"))
check([x["c"][4] for x in rows(r["tables"]["r_jobs"])] == ["Collected"], "Show collected lists it")
# The page's first "jobs" call comes before its checkboxes show the saved settings: it sends them unticked
call("money", "jobs", r_auto=False, r_done=False, r_recycle=False)
check(get("/api/init")["controls"]["money"]["r_auto"]["value"] is True
      and get("/api/init")["controls"]["money"]["r_done"]["value"] is True,
      "the jobs refresh never changes the switches (Read screenshots turned off at every start)")
r = call("money", "job_collect", sel=[jid])
check([x["c"][4] for x in rows(r["tables"]["r_jobs"])] == ["Ready to collect"], "Collected again takes it back")
r = call("money", "job_remove", sel=[jid])
check(rows(r["tables"]["r_jobs"]) == [], "removed")
r = call("money", "fill", **dict(C["money"], _changed=""))
check("r_jobs" in r["tables"] and "salvage" in r["tables"], "the whole tab's fill carries the jobs table")

print()
print("FAILED:\n  " + "\n  ".join(fails) if fails else "All passed.")
sys.exit(1 if fails else 0)
