"""My fleet tab, for the web page (was fleet.FleetTab): your ships, and their modules and add-ons."""

import datetime
import html
import re
import threading
import time
import uuid

import fleet
import gamelog
import hangarmanager as hm
import ship_plan
from crafting import AMBER, DIM, GREEN, matches
from fleet import INSURANCE, SIZE_ORDER, SOURCES, Matcher, dollars, load_fleet, load_modules, save_fleet
from itemfinder import money
from ship_modules import with_module
from web_common import Job, Row, View, num, options, table

GROUP_BY = [("role", "Role"), ("maker", "Maker"), ("size", "Size"), ("pledge", "Pledge"), ("source", "Got it from"),
            ("", "Nothing")]


def when(iso):
    """'2026-11-07T16:51:58.000Z' → '7 Nov 16:51' (UTC as stored, shown in local time)."""
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return t.astimezone().strftime("%d %b %H:%M").lstrip("0")
    except (AttributeError, ValueError):
        return "at an unknown time"


OLD_DAYS = 3        # a hangar read longer ago than this shows in amber


def age(iso):
    """Days since an ISO time, by the calendar here; None if it isn't one."""
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except (AttributeError, ValueError):
        return None
    return max((datetime.date.today() - t.date()).days, 0)


GONE = "That ship isn't in your fleet any more: it changed while this was open. Try again."


class FleetView(View):
    name = "fleet"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.ships = load_fleet()
        self.give_ids()
        self.modules = load_modules()
        if self.modules is None:      # saved before modules were kept: the next auto-import reads them
            self.modules = []
            cfg.pop("fleet_hm_synced", None)
        self.job = Job("fleet", fleet.load)
        self.job.done.append(self.loaded)
        self.jobs = [self.job]
        self.changed = 0            # bumped when the ships change (the page watches it)
        self.import_waiting = False  # Import pressed before the ship list was there: done once it is
        threading.Thread(target=self.watch, daemon=True, name="hangar-manager-watch").start()

    @property
    def d(self):
        return self.job.data

    @property
    def vehicles(self):
        """UEX's ships, with the cargo your modules give (the Galaxy's)."""
        return {vid: with_module(v, self.modules) for vid, v in self.d["vehicles"].items()}

    @property
    def extra_ver(self):
        ver = self.changed + datetime.date.today().toordinal()     # a new day: "3 days ago" moves on
        if self.cfg.get("fleet_plan"):      # the plan goes by your balance
            try:
                ver += int(gamelog.SPENDS_FILE.stat().st_mtime)
            except OSError:
                pass
        return ver

    def loaded(self, d):
        with self.lock:
            # Ships saved before the data was there (or before UEX added them) get matched now
            match = Matcher(d["vehicles"])
            changed = False
            for e in self.ships:
                if not e.get("vehicle") or e["vehicle"] not in d["vehicles"]:
                    vid = match(f"{e.get('maker', '')} {e['name']}", e.get("slug", "")) or match(e["name"])
                    if vid:
                        e["vehicle"], changed = vid, True
            if changed:
                self.persist()
            if self.import_waiting:
                self.import_waiting = False
                self.cfg.pop("fleet_hm_synced", None)
                self.sync_hangar(True)
            self.sync_hangar()          # Hangar Manager may have updated while the app was closed
        self.find_included()

    # Vehicles your ships come with (the 600i's G12): from Fleetyards, added to the fleet in the background

    @staticmethod
    def parent_key(e):
        return f"{e.get('pledge_id', '')}|{e['name']}"

    def find_included(self):
        threading.Thread(target=self._find_included, daemon=True, name="fleet-included").start()

    def _find_included(self):
        with self.lock:
            if not self.d:
                return
            vs = self.vehicles
            ask = {(e.get("fy") or "", vs[e["vehicle"]]["short"] if e.get("vehicle") in vs else e["name"])
                   for e in self.ships if not e.get("included_with")}
        try:
            got = fleet.included([(name, fy) for fy, name in ask])
        except Exception:
            return
        with self.lock:
            vs = self.vehicles
            match = Matcher(vs)
            gone = set(self.cfg.get("fleet_not_included", []))
            old = [e for e in self.ships if e.get("included_with")]

            def before(parent, key, name):
                """What this ship's vehicle was in the list until now, each used once: two 600i have a G12 each."""
                same = [e for e in old if e["name"] == name]
                prev = next((e for e in same if e.get("included_id") == parent["id"]), None) or next(
                    (e for e in same if not e.get("included_id") and e["included_with"] == key), None)
                if prev:
                    old.remove(prev)
                return prev or {}

            out = []
            for e in self.ships:
                if e.get("included_with"):
                    continue
                out.append(e)
                v = vs.get(e.get("vehicle") or "")
                key = self.parent_key(e)
                for c in got.get(v["short"] if v else e["name"], []):
                    if f"{key}|{c['name']}" in gone:
                        continue
                    prev = before(e, key, c["name"])
                    out.append(dict(fleet._ship(c["name"], c["maker"], insurance=e.get("insurance", ""),
                                                pledge=e.get("pledge", ""), pledge_id=e.get("pledge_id", ""),
                                                date=e.get("date", ""), nickname=prev.get("nickname", "")),
                                    vehicle=prev.get("vehicle") or match(f"{c['maker']} {c['name']}") or match(c["name"]),
                                    source=e.get("source") or "Pledge", comes_with=v["name"] if v else e["name"],
                                    imported=bool(e.get("imported")), included_with=key, included_id=e["id"],
                                    id=prev.get("id") or uuid.uuid4().hex[:12]))
            if out != self.ships:
                self.ships = out
                self.persist()

    def owned(self):
        return {e["vehicle"] for e in self.ships if e.get("vehicle")}

    def give_ids(self):
        """Each ship has an id of its own: its place in the list can change while a form is open."""
        seen = set()
        for e in self.ships:
            if not e.get("id") or e["id"] in seen:
                e["id"] = uuid.uuid4().hex[:12]
            seen.add(e["id"])

    def find(self, sid):
        """Where the ship with this id is in the list, or None if it's gone."""
        return next((i for i, e in enumerate(self.ships) if e["id"] == sid), None)

    def persist(self):
        self.give_ids()
        save_fleet(self.ships, self.modules)
        self.changed += 1

    # Hangar Manager: its storage folder is looked at every few seconds, and read again when it changes

    def watch(self):
        last = None
        while True:
            time.sleep(5)
            if not self.cfg.get("fleet_auto", True):
                continue
            try:
                now = max((hm.stamp(f) for _b, _p, f in hm.stores(others=self.cfg.get("fleet_hm_others") is True)), default=0)
            except OSError:
                continue
            if now != last:
                if last is not None:
                    time.sleep(2)       # let the browser finish writing
                    with self.lock:
                        self.sync_hangar()
                last = now

    def sync_hangar(self, asked=False):
        """Import from Hangar Manager if it's on and the extension has saved a newer hangar."""
        if not ((asked or self.cfg.get("fleet_auto", True)) and self.d):
            return
        try:
            browser, profile, _f, hangar = hm.find(others=self.cfg.get("fleet_hm_others") is True)
            export = hm.read(hangar)
        except (hm.NotFound, OSError, ValueError):
            return
        if export["synced"] and export["stamp"] == self.cfg.get("fleet_hm_synced"):
            if export["checked"] != self.cfg.get("fleet_hm_checked"):     # read again, nothing new in it
                self.cfg["fleet_hm_checked"] = export["checked"]
                self.save()
                self.changed += 1
            return
        self.import_export(export)

    def import_export(self, export):
        match = Matcher(self.d["vehicles"]) if self.d else (lambda _n, _s="": "")
        new = [dict(r, vehicle=match(f"{r['maker']} {r['name']}", r["slug"]) or match(r["name"]),
                    source=r.get("source") or "Pledge",
                    imported=True) for r in export["ships"]]
        # a ship that was in the last import keeps its id and the name you gave it. Editing a ship puts UEX's name for the
        # model on it, so it's known by its UEX ship where it has one
        key = lambda e: (e.get("pledge_id"), e.get("vehicle") or e["name"])     # noqa: E731
        had = {}
        for e in self.ships:
            if e.get("imported") and not e.get("included_with"):
                had.setdefault(key(e), []).append(e)
        for e in new:
            if had.get(key(e)):
                old = next((o for o in had[key(e)] if o["name"] == e["name"]), had[key(e)][0])
                had[key(e)].remove(old)
                e["id"], e["nickname"] = old["id"], e.get("nickname") or old.get("nickname", "")
        kept = {e["id"] for e in new if e.get("id")}
        # what those ships come with stays too, until find_included goes through it again
        self.ships = new + [e for e in self.ships if not e.get("imported") or e.get("included_id") in kept]
        if export.get("modules") is not None:
            self.modules = export["modules"]
        self.persist()
        # only once the fleet is saved: if that fails, the import is tried again
        self.cfg["fleet_hm_synced"] = export["stamp"]
        self.cfg["fleet_hm_checked"] = export["checked"]
        self.save()
        self.find_included()
        return [e["name"] for e in new if not e["vehicle"]]

    # Page

    def controls(self):
        c = self.cfg
        return {"credit": {"value": c.get("fleet_credit", "")},
                "search": {"value": c.get("fleet_search", "")},
                "by": options(GROUP_BY, c.get("fleet_by", "role")),
                "flyable": {"value": c.get("fleet_flyable", False)},
                "auto": {"value": c.get("fleet_auto", True),
                         "tip": "Import your hangar by itself whenever Hangar Manager saves a newer one\n"
                                "(it does when you open its page on the RSI site)"}}

    def do_fill(self, p):
        if p:
            self.cfg.update(fleet_search=p.get("search", ""), fleet_by=p.get("by", "role"),
                            fleet_flyable=bool(p.get("flyable")))
            if bool(p.get("auto", True)) != self.cfg.get("fleet_auto", True):
                self.cfg["fleet_auto"] = bool(p.get("auto"))
                if self.cfg["fleet_auto"]:
                    self.save()
                    self.sync_hangar()
            if "credit" in p:
                self.cfg["fleet_credit"] = "" if p["credit"] is None else max(num(p["credit"]), 0)
            self.save()
        if not self.d:
            return self.waiting("ship data")
        words = self.cfg.get("fleet_search", "").strip().lower().split()
        by, flyable = self.cfg.get("fleet_by", "role"), self.cfg.get("fleet_flyable", False)
        vs = self.vehicles
        groups, shown = {}, []
        for i, e in enumerate(self.ships):
            v = vs.get(e.get("vehicle") or "")
            if flyable and v and v["concept"]:
                continue
            text = " ".join([e["name"], e.get("nickname", ""), e.get("pledge", ""), e.get("insurance", ""),
                             e.get("source", ""), "comes with " + e["comes_with"] if e.get("comes_with") else "", *(([v["maker"], v["size"]] + v["roles"]) if v else [])])
            if words and not matches(words, text):
                continue
            shown.append((i, e, v))
            if by == "role":
                key = (v["roles"][0] if v and v["roles"] else "other").capitalize()
            elif by == "maker":
                key = (v["maker"] if v else e.get("maker")) or "Unknown maker"
            elif by == "size":
                key = (v["size"] if v else "") or "Unknown size"
            elif by == "pledge":
                key = e.get("pledge") or e.get("source") or "No pledge"
            elif by == "source":
                key = e.get("source") or "Pledge"
            else:
                key = ""
            groups.setdefault(key, []).append((i, e, v))
        rows = []
        for key, members in groups.items():
            if key:
                g = Row([f"{key}  ·  {len(members)} ship{'s' if len(members) != 1 else ''}"] + [""] * 12)
                g.bold(0)
                g.key(0, key.lower())
                if by == "size":
                    g.key(4, SIZE_ORDER.get(key, 9))
                cargo = sum(v["scu"] for _i, _e, v in members if v)
                if cargo:
                    g.c[5] = f"{cargo:,} SCU"
                    g.key(5, cargo).right(5)
                rows.append(g)
                for i, e, v in members:
                    g.add(self.row(i, e, v))
            else:
                rows += [self.row(i, e, v) for i, e, v in members]
        cols = ["Ship", "Name", "Maker", "Role", "Size", "Cargo", "Crew", "Insurance", "In game", "Pledge", "Paid",
                "Store price", "In-game price"]
        tips = {8: "Flyable this patch, or a concept with the loaners you get instead",
                11: "Ship's standalone price in the RSI pledge store (USD), from UEX",
                12: "Cheapest in-game shop price, from UEX (player-reported)"}
        out = {"tables": {"ships": table(cols, rows, sort=(0, "asc"), tips=tips, tree=bool(by), open_all=True,
                                         multi=True, stretch=9,
                                         empty="Your fleet is empty: Import from Hangar Manager, or Add ship…")}}
        out["text"] = dict(self.hangar_age(), tokens=ship_plan.next_tokens(datetime.date.today()))
        out["tables"]["plan"], total = self.fill_plan()
        out["html"] = {"readout": self.readout(), "plan_total": total}
        out["tables"]["mods"], out["labels"], out["tips"] = self.fill_modules(words)
        return out

    def holo(self, ship):
        """The picture file for a ship's hangar card (its row's "ship": the UEX ship, and a special edition's
        own name, as it has its own picture: the Star Kitten Dragonfly is pink); None while it's being drawn, False if there's none."""
        import holo
        import screen
        vid, _, special = ship.partition("~")
        ships, v = holo.shared(), self.d and self.vehicles.get(vid)
        if not (ships and v):
            return False
        if not ships.index:
            return False if ships.error else None      # its ship list is still downloading
        mine = [e for e in self.ships if e.get("vehicle") == vid
                and (e["name"] == special if special else not fleet.edition(e["name"]))]
        names = [*(e.get("fy") for e in mine), *(e["name"] for e in mine), v["short"]]
        ship = ships.exact(*names)
        if not ship and ships.newer_list():
            return None
        return ships.still(ship or ships.exact(*names), screen.THEME[0], (660, 375))

    def readout(self):
        """The strip over the fleet: the whole of it, whatever the search shows."""
        if not self.ships:
            return ""
        ships = self.vehicles
        vs = [ships.get(e.get("vehicle") or "") for e in self.ships]
        known = [v for v in vs if v]
        fly = sum(not v["concept"] for v in known)
        crew = sum(max([int(n) for n in re.findall(r"\d+", str(v["crew"]))] or [0]) for v in known)
        lost = len(vs) - len(known)
        cells = [("Ships", f"{len(vs):,}", "", "Every ship and vehicle in your fleet"
                  + (f"; {lost} not matched to a ship, so not in the other figures" if lost else "")),
                 ("Flyable", f"{fly:,}", f"of {len(vs):,}", "In the game this patch"),
                 ("In concept", f"{len(known) - fly:,}", "", "Not in the game yet: you get loaners instead"),
                 ("Cargo", f"{sum(v['scu'] or 0 for v in known):,.0f}", "SCU", "Every ship's cargo together, concepts too"),
                 ("Crew", f"{crew:,}", "seats", "Everyone it takes to fully crew every ship, concepts too")]
        return "".join(f'<div title="{html.escape(tip)}"><span>{name}</span><b>{n}</b><i>{unit}</i></div>'
                       for name, n, unit, tip in cells)

    def hangar_age(self):
        """When your hangar was last read from RSI: in "hangar_old" (amber) once it's a few days ago."""
        at = self.cfg.get("fleet_hm_checked") or ""
        days = age(at)
        if days is None:
            return {"hangar_age": "Hangar not imported yet", "hangar_old": ""}
        ago = "today" if not days else "yesterday" if days == 1 else f"{days} days ago"
        text = f"Hangar last updated {when(at)} ({ago})"
        return {"hangar_age": "", "hangar_old": text} if days >= OLD_DAYS else {"hangar_age": text, "hangar_old": ""}

    def row(self, i, e, v):
        vs = self.vehicles
        if v:
            if v["concept"]:
                loaners = [vs[x]["name"] for x in v["loaners"] if x in vs and x != e.get("vehicle")]
                status = "Concept" + (f" · loaners: {', '.join(loaners)}" if loaners else "")
            else:
                status = "Flyable"
        else:
            status = ""
        pledge = self.d["pledge"].get(e.get("vehicle") or "")
        ingame = self.d["ingame"].get(e.get("vehicle") or "")
        paid = e.get("cost", "")
        # A special edition keeps its own name (its livery), with its base ship's stats and prices
        special = bool(v) and fleet.edition(e["name"])
        shown = (f"{v['maker'].split()[0]} {e['name']}" if v["maker"] and not e["name"].startswith(v["maker"].split()[0])
                 else e["name"]) if special else v["name"] if v else e["name"]
        it = Row([shown, e.get("nickname", ""), v["maker"] if v else e.get("maker", ""),
                  ", ".join(v["roles"][:3]) if v else "", v["size"] if v else "",
                  f"{v['scu']:,} SCU" if v and v["scu"] else "", str(v["crew"]) if v else "",
                  e.get("insurance", ""), status,
                  " · ".join(x for x in (f"Comes with the {e['comes_with']}" if e.get("comes_with") else "",
                                         e.get("pledge", ""), e.get("source", "") if e.get("source") != "Pledge" else "")
                             if x),
                  paid, f"${pledge['price']:,.0f}" if pledge else "", money(ingame) if ingame else ""], id=e["id"])
        it.ship = (f"{e['vehicle']}~{e['name']}" if special else e["vehicle"]) if v else None
        it.key(4, SIZE_ORDER.get(v["size"], 9) if v else 9)
        it.key(5, v["scu"] if v else 0)
        if v and v.get("module"):
            it.tip[5] = f"With your {v['module']} fitted"
        it.key(10, dollars(paid))
        it.key(11, pledge["price"] if pledge else 0)
        it.key(12, ingame or 0)
        it.right(5, 10, 11, 12)
        if not v:
            it.color(0, AMBER)
            it.tooltip(0, "Not matched to a ship in UEX's list: Edit… to pick the ship")
        elif v["concept"]:
            it.color(8, AMBER)
        else:
            it.color(8, GREEN)
        if special:
            it.tooltip(0, f"A special edition of the {v['name']}: stats and prices are the {v['name']}'s")
        if e.get("insurance") == "LTI":
            it.color(7, GREEN)
        if e.get("warbond"):
            it.tooltip(9, "Warbond pledge")
        if e.get("date"):
            it.tooltip(10, f"Pledged {e['date']}")
        return it

    def fill_modules(self, words):
        """Ship modules and add-ons: what each is for, and what it cost when bought on its own."""
        names = {e["name"].lower() for e in self.ships}
        rows = []
        for i, m in enumerate(self.modules):
            if words and not matches(words, f"{m['name']} {m.get('ship', '')} {m.get('pledge', '')}"):
                continue
            ship = m.get("ship", "")
            # "F7 Hornet Mk II" (a kit) fits your "F7C Hornet Mk II": each word starts one of the ship's
            have = not ship or any(all(any(x.startswith(w) for x in n.split()) for w in ship.lower().split())
                                   for n in names)
            it = Row([m["name"], ship, m.get("pledge", ""), m.get("insurance", ""),
                      "in the pack" if m.get("in_pack") else f"${m.get('value', 0):,.2f}", m.get("date", "")], id=f"m{i}")
            it.key(4, m.get("value", 0)).right(4)
            if m.get("in_pack"):
                it.color(4, DIM).tooltip(4, "Comes with the pledge it's in: no price of its own. Melting that pledge "
                                            "melts this too")
            if not have:
                it.color(1, AMBER).tooltip(1, f"No {ship} in your fleet now: upgraded or melted? The module stays "
                                              "in your hangar either way")
            if m.get("insurance") == "LTI":
                it.color(3, GREEN)
            rows.append(it)
        bought = [m for m in self.modules if not m.get("in_pack")]
        value = sum(m.get("value", 0) for m in bought)
        t = table(["Module / add-on", "For", "Pledge", "Insurance", "Value", "Date"], rows, sort=(1, "asc"),
                  tips={4: "What you paid for it as an add-on (USD). Modules that came in a pack have no price "
                           "of their own"},
                  empty="Import from Hangar Manager to see your ship modules and add-ons")
        label = f"Modules & add-ons ({len(rows)})" if self.modules else "Modules & add-ons"
        tip = (f"{len(bought)} bought as add-ons, ${value:,.2f} in all; {len(self.modules) - len(bought)} in packs"
               if self.modules else "Import from Hangar Manager to see your ship modules and add-ons")
        return t, {"mods": label}, {"mods": tip}

    # Plan: the ships you want next (ship_plan.py)

    @property
    def plan(self):
        return self.cfg.setdefault("fleet_plan", [])

    def fill_plan(self):
        """The plan's table, and the strip over it: (table, html)."""
        vs, balance = self.vehicles, gamelog.last_balance()
        steps, credit, auec = ship_plan.work_out(self.plan, self.ships, self.d["pledge"], self.d["ingame"],
                                                 num(self.cfg.get("fleet_credit")), balance)
        colours = {"done": GREEN, "ready": GREEN, "check": AMBER, "short": AMBER, "wait": DIM}
        rows = []
        for n, s in enumerate(steps, 1):
            how = {"auec": "Buy in game", "credit": "Buy with store credit"}.get(s["how"])
            if not how:
                how = ("Upgrade the " if s["how"] == "upgrade" else "Melt the ") + (s["from"]["name"] if s["from"] else "?")
                if s["how"] == "melt" and not s["from"]:
                    how = "Buy with store credit (melted)"
            store = (self.d["pledge"].get(s["vehicle"]) or {}).get("price") or 0
            paid = s["cost"] is not None
            r = Row([n, vs[s["vehicle"]]["name"] if s["vehicle"] in vs else "?", how, f"${store:,.0f}" if store else "",
                     money(s["auec"]) if s["auec"] else "",
                     ("" if s["cost"] >= 0 else "+") + f"${abs(s['cost']):,.0f}" if paid else "",
                     s["text"]], id=s["id"])
            r.right(3, 4, 5).bold(1).color(6, colours[s["state"]])
            if paid and s["cost"] < 0:
                r.tooltip(5, "Melting gives more than the ship costs: this much is left over")
            if s["how"] == "melt" and s["from"]:
                r.tooltip(2, f"Melting gives {s['from']['cost']} of store credit, and takes everything in that pledge")
            if s["state"] == "done":
                r.cls = "dim"
            rows.append(r)
        cols = ["", "Ship", "How", "Store price", "In-game price", "Store credit used", "Now"]
        tips = {3: "In RSI's store, before tax", 4: "Cheapest in-game shop price, from UEX (player-reported)",
                6: "Whether you can do it now: RSI's store is checked every 6 hours, or when you press Refresh ship data"}
        t = table(cols, rows, tips=tips, stretch=6, sortable=False,
                  empty="No ships planned yet: Add to plan…")
        if not steps:
            return t, ""
        cells = [("Store credit after", f"-${-credit:,.0f}" if credit < 0 else f"${credit:,.0f}", "",
                  "Your store credit once everything planned from RSI is bought, before tax")]
        if balance is not None:
            cells += [("aUEC now", f"{balance:,.0f}", "", "Your balance when Quartermaster last saw it change"),
                      ("aUEC after", f"{auec:,.0f}", "", "Once everything planned in game is bought")]
        return t, "".join(f'<div title="{html.escape(tip)}"><span>{name}</span><b>{n}</b><i>{unit}</i></div>'
                          for name, n, unit, tip in cells)

    def do_plan_form(self, p):
        """What the Add / Edit form needs."""
        if not self.d:
            return {"message": "The ship list is still downloading. Try again in a moment."}
        it = next((x for x in self.plan if x["id"] == p.get("id")), None)
        if p.get("id") and not it:
            return {"message": "That ship isn't in the plan any more."}
        return {"form": {"ships": [[vid, v["name"]] for vid, v in sorted(self.vehicles.items(), key=lambda x: x[1]["name"].lower())],
                         "hows": ship_plan.HOW, "uses": ship_plan.USES_SHIP, "edit": bool(it),
                         "from_ships": [[e["id"], f"{e['name']} ({e['cost']})"] for e in ship_plan.usable(self.ships)],
                         "vehicle": it["vehicle"] if it else "", "how": it["how"] if it else "auec",
                         "from": it.get("from", "") if it else ""}}

    def do_plan_save(self, p):
        if not self.d:
            return {"message": "The ship list is still downloading. Try again in a moment."}
        vid, how = p.get("vehicle"), p.get("how")
        if vid not in self.d["vehicles"] or how not in dict(ship_plan.HOW):
            return {"message": "Pick a ship from the list."}
        src = p.get("from") if how in ship_plan.USES_SHIP else ""
        if how in ship_plan.USES_SHIP and src not in {e["id"] for e in ship_plan.usable(self.ships)}:
            return {"message": "Pick which of your ships to use."}
        old = next((x for x in self.plan if x["id"] == p.get("id")), None)
        if p.get("id") and not old:
            return {"message": "That ship isn't in the plan any more."}
        if any(x["vehicle"] == vid and x is not old for x in self.plan):
            return {"message": "That ship is already in the plan."}
        if old is None and vid in self.owned():
            return {"message": "That ship is already in your fleet."}
        new = {"vehicle": vid, "how": how, "from": src}
        if old:
            old.update(new)
        else:
            self.plan.append(dict(new, id=uuid.uuid4().hex[:12]))
        self.save()
        return self.do_fill({})

    def do_plan_remove(self, p):
        self.cfg["fleet_plan"] = [x for x in self.plan if x["id"] not in set(p.get("sel") or [])]
        self.save()
        return self.do_fill({})

    def do_import(self, p):
        """Read the hangar the Hangar Manager extension saved in the browser."""
        try:
            browser, profile, _f, hangar = hm.find(others=self.cfg.get("fleet_hm_others") is True)
            export = hm.read(hangar)
        except hm.NotFound as e:
            return {"message": str(e)}
        except (OSError, ValueError) as e:
            return {"message": f"Couldn't read Hangar Manager's data:\n{e}"}
        if not export["ships"]:
            return {"message": "Hangar Manager's hangar has no ships in it. Open its page on the RSI site and let it "
                               "load your hangar, then import again."}
        if not self.d and self.job.busy:     # without the ship list nothing would match
            self.import_waiting = True
            return {"message": "The ship list is still downloading. Your hangar will be imported as soon as it's here."}
        unknown = self.import_export(export)
        where = browser + ("" if profile == "Default" else f", {profile}")
        msg = (f"Imported {len(export['ships'])} ships from Hangar Manager in {where}, synced "
               f"{when(export['synced'])}.")
        if unknown:
            msg += (f"\n\n{len(unknown)} didn't match a ship in UEX's list, so they show without stats "
                    f"(edit one to pick the right ship):\n" + ", ".join(sorted(set(unknown))[:20]))
        return dict(self.do_fill({}), message=msg)

    def do_ship_form(self, p):
        """What the Add / Edit ship form needs: the ships to pick from and the entry's fields."""
        i = self.find(p["id"]) if p.get("id") else None
        if p.get("id") and i is None:
            return {"message": GONE}
        e = self.ships[i] if i is not None else {}
        vs = self.vehicles if self.d else {}
        return {"form": {"ships": [[vid, v["name"]] for vid, v in sorted(vs.items(), key=lambda x: x[1]["name"].lower())],
                         "vehicle": e.get("vehicle", ""), "name": e.get("name", ""), "nickname": e.get("nickname", ""),
                         "source": e.get("source", "Pledge"), "sources": SOURCES, "insurances": INSURANCE,
                         "insurance": e.get("insurance") or ("LTI" if not e else ""), "pledge": e.get("pledge", ""),
                         "cost": e.get("cost", ""), "edit": bool(e)}}

    def do_save_ship(self, p):
        vs = self.vehicles if self.d else {}
        vid = p.get("vehicle") if p.get("vehicle") in vs else ""
        name = vs[vid]["name"] if vid else (p.get("name") or "").strip()
        if not name:
            return {"message": "Pick or type a ship."}
        i = self.find(p["id"]) if p.get("id") else None
        if p.get("id") and i is None:
            return dict(self.do_fill({}), message=GONE)
        old = self.ships[i] if i is not None else None
        e = dict(old or {}, vehicle=vid, name=name, nickname=(p.get("nickname") or "").strip(),
                 source=p.get("source") or "Pledge", insurance=(p.get("insurance") or "").strip(),
                 pledge=(p.get("pledge") or "").strip(), cost=(p.get("cost") or "").strip())
        e.setdefault("imported", False)
        if old is not None:
            self.ships[i] = e
        else:
            self.ships.append(e)
        self.persist()
        self.find_included()
        return self.do_fill({})

    def do_remove(self, p):
        sel = set(p.get("sel") or [])
        # A vehicle a ship comes with stays removed: it isn't added back from Fleetyards
        gone = [f"{e['included_with']}|{e['name']}" for e in self.ships if e["id"] in sel and e.get("included_with")]
        if gone:
            self.cfg["fleet_not_included"] = sorted(set(self.cfg.get("fleet_not_included", [])) | set(gone))
            self.save()
        self.ships = [e for e in self.ships if e["id"] not in sel]
        self.persist()
        self.find_included()
        return self.do_fill({})

    def do_refresh(self, p):
        self.job.start(True)
        return {}
