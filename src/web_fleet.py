"""My fleet and CCU planner tabs, for the web page (were fleet.FleetTab and ccu.CcuTab). The CCU planner
is a list of target ships (and packs) you want, each with its cheapest way from what you have."""

import itertools
import re
import threading
import time

import ccu
import fleet
import iae
import hangarmanager as hm
import salewatch
from ccu import ANY, CASH_ONLY, PACK_ONLY, PAY, Planner, choose_melts, meltable, pool, split
from crafting import AMBER, DIM, GREEN, matches
from fleet import INSURANCE, SIZE_ORDER, SOURCES, Matcher, dollars, load_fleet, load_modules, save_fleet, store_matcher, upgrade_ends
from itemfinder import money
from web_common import SEPARATOR, Job, Row, View, merge, options, table

GROUP_BY = [("role", "Role"), ("maker", "Maker"), ("size", "Size"), ("pledge", "Pledge"), ("source", "Got it from"),
            ("", "Nothing")]


def when(iso):
    """'2026-11-07T16:51:58.000Z' → '7 Nov 16:51' (UTC as stored, shown in local time)."""
    import datetime
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return t.astimezone().strftime("%d %b %H:%M").lstrip("0")
    except (AttributeError, ValueError):
        return "at an unknown time"


class FleetView(View):
    name = "fleet"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.ships, self.buyback = load_fleet()
        self.modules = load_modules()
        if self.modules is None:      # saved before modules were kept: the next auto-import reads them
            self.modules = []
            cfg.pop("fleet_hm_synced", None)
        self.job = Job("fleet", fleet.load)
        self.job.done.append(self.loaded)
        self.jobs = [self.job]
        self.changed = 0            # bumped when ships or buy-back change (CCU planner and the page watch it)
        self.import_waiting = False  # Import pressed before the ship list was there: done once it is
        self.note = ""              # last import, for the status line
        threading.Thread(target=self.watch, daemon=True, name="hangar-manager-watch").start()

    @property
    def d(self):
        return self.job.data

    @property
    def extra_ver(self):
        return self.changed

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
            vs = self.d["vehicles"]
            ask = {(e.get("fy") or "", vs[e["vehicle"]]["short"] if e.get("vehicle") in vs else e["name"])
                   for e in self.ships if not e.get("included_with")}
        try:
            got = fleet.included([(name, fy) for fy, name in ask])
        except Exception:
            return
        with self.lock:
            vs = self.d["vehicles"]
            match = Matcher(vs)
            gone = set(self.cfg.get("fleet_not_included", []))
            old = {(e["included_with"], e["name"]): e for e in self.ships if e.get("included_with")}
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
                    prev = old.get((key, c["name"])) or {}
                    out.append(dict(fleet._ship(c["name"], c["maker"], insurance=e.get("insurance", ""),
                                                pledge=e.get("pledge", ""), pledge_id=e.get("pledge_id", ""),
                                                date=e.get("date", ""), nickname=prev.get("nickname", "")),
                                    vehicle=prev.get("vehicle") or match(f"{c['maker']} {c['name']}") or match(c["name"]),
                                    source=e.get("source") or "Pledge", comes_with=v["name"] if v else e["name"],
                                    imported=bool(e.get("imported")), included_with=key))
            if out != self.ships:
                self.ships = out
                self.persist()

    def owned(self):
        return {e["vehicle"] for e in self.ships if e.get("vehicle")}

    def persist(self):
        save_fleet(self.ships, self.buyback, self.modules)
        self.changed += 1

    # Hangar Manager: its storage folder is looked at every few seconds, and read again when it changes

    def watch(self):
        last = None
        while True:
            time.sleep(5)
            if not self.cfg.get("fleet_auto", True):
                continue
            try:
                now = max((hm.stamp(f) for _b, _p, f in hm.stores()), default=0)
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
            browser, profile, _f, hangar, bb = hm.find()
            export = hm.read(hangar, bb)
        except (hm.NotFound, OSError, ValueError):
            return
        if export["synced"] and export["synced"] == self.cfg.get("fleet_hm_synced"):
            return
        unknown = self.import_export(export)
        self.note = (f"Imported {len(export['ships'])} ships from Hangar Manager ({browser}"
                     f"{'' if profile == 'Default' else ', ' + profile}, synced {when(export['synced'])})" +
                     (f"  ·  {len(set(unknown))} not matched (amber): edit one to pick the ship" if unknown else ""))

    def import_export(self, export):
        self.cfg["fleet_hm_synced"] = export["synced"]
        self.save()
        match = Matcher(self.d["vehicles"]) if self.d else (lambda _n, _s="": "")
        new = [dict(r, vehicle=match(f"{r['maker']} {r['name']}", r["slug"]) or match(r["name"]),
                    source=r.get("source") or "Pledge",
                    imported=True) for r in export["ships"]]
        self.ships = new + [e for e in self.ships if not e.get("imported")]
        if export["buyback"] is not None:
            self.buyback = export["buyback"]
        if export.get("modules") is not None:
            self.modules = export["modules"]
        self.persist()
        self.find_included()
        return [e["name"] for e in new if not e["vehicle"]]

    # Page

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("fleet_search", "")},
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
            self.save()
        if not self.d:
            return self.waiting("ship data")
        words = self.cfg.get("fleet_search", "").strip().lower().split()
        by, flyable = self.cfg.get("fleet_by", "role"), self.cfg.get("fleet_flyable", False)
        vs = self.d["vehicles"]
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
                                         empty="Your fleet is empty: Import from Hangar Manager, or Add ship…")},
               "text": {"status": self.totals(shown)}}
        out["tables"]["bb"], out["labels"], out["tips"] = self.fill_buyback(words)
        out["tables"]["mods"], labels, tips = self.fill_modules(words)
        out["labels"].update(labels)
        out["tips"].update(tips)
        return out

    def row(self, i, e, v):
        vs = self.d["vehicles"]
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
                  paid, f"${pledge['price']:,.0f}" if pledge else "", money(ingame) if ingame else ""], id=i)
        it.key(4, SIZE_ORDER.get(v["size"], 9) if v else 9)
        it.key(5, v["scu"] if v else 0)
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

    def fill_buyback(self, words):
        kinds = {"ship": "Ship", "upgrade": "CCU", "other": "Other"}
        rows = []
        for b in self.buyback:
            frm, to = upgrade_ends(b["name"]) if b["type"] == "upgrade" else ("", "")
            if words and not matches(words, f"{b['name']} {kinds.get(b['type'], b['type'])}"):
                continue
            it = Row([b["name"], kinds.get(b["type"], b["type"]), "Hangar" if b.get("active") else "Buy-back",
                      frm, to, f"${b['value']:,.2f}" if b["value"] else "", b["date"]])
            it.key(5, b["value"]).right(5)
            if b.get("active"):
                it.color(2, GREEN)
            if b.get("url"):
                it.tooltip(0, b["url"])
            rows.append(it)
        ccus = sum(1 for b in self.buyback if b["type"] == "upgrade")
        ships = sum(1 for b in self.buyback if b["type"] == "ship")
        t = table(["Pledge", "Kind", "Where", "Upgrade from", "Upgrade to", "Value", "Date"], rows, sort=(6, "desc"),
                  tips={2: "Hangar: in your hangar now (a CCU not applied yet).\n"
                           "Buy-back: melted, and can be bought back on the RSI site",
                        5: "What you paid, or what buying it back costs. Blank where Hangar Manager has\n"
                           "no buy-back price (its store version doesn't record them)",
                        6: "Bought, or for buy-back the day it was melted"},
                  empty="Import from Hangar Manager to see your buy-back pledges and CCUs")
        label = f"Buy-back & CCUs ({len(rows)})" if self.buyback else "Buy-back & CCUs"
        tip = (f"{ccus} CCUs and {ships} ships among them, from your last Hangar Manager import" if self.buyback
               else "Import from Hangar Manager to see your buy-back pledges and CCUs")
        return t, {"bb": label}, {"bb": tip}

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

    def totals(self, shown):
        if not self.ships:
            return ("Your fleet is empty. Import from Hangar Manager reads your hangar from the Hangar Manager "
                    "browser extension, or Add ship… adds one by hand.")
        vs = [v for _i, _e, v in shown if v]
        flyable = sum(1 for v in vs if not v["concept"])
        cargo = sum(v["scu"] for v in vs)
        pledges = {e.get("pledge_id") or f"row{i}": dollars(e.get("cost")) for i, e, _v in shown
                   if "$" in str(e.get("cost", "")) or "usd" in str(e.get("cost", "")).lower()}
        usd = sum(pledges.values())
        lti = sum(1 for _i, e, _v in shown if e.get("insurance") == "LTI")
        crew = sum(int(m.group()) for v in vs for m in [re.search(r"\d+$", str(v["crew"]))] if m)
        unknown = sum(1 for _i, _e, v in shown if not v)
        parts = [f"{len(shown)} ship{'s' if len(shown) != 1 else ''}" +
                 (f" of {len(self.ships)}" if len(shown) != len(self.ships) else ""),
                 f"{flyable} flyable, {len(vs) - flyable} concept", f"{lti} with LTI", f"{cargo:,} SCU of cargo",
                 f"up to {crew} crew"]
        if usd:
            parts.append(f"pledges ${usd:,.2f}")
        if unknown:
            parts.append(f"{unknown} not matched (amber)")
        line = "  ·  ".join(parts) + "  ·  ship data from UEX"
        return (self.note + "\n" + line) if self.note else line

    # Editing

    def do_import(self, p):
        """Read the hangar the Hangar Manager extension saved in the browser."""
        try:
            browser, profile, _f, hangar, bb = hm.find()
            export = hm.read(hangar, bb)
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
        self.note = f"Imported {len(export['ships'])} ships from Hangar Manager ({where}, synced {when(export['synced'])})"
        msg = (f"Imported {len(export['ships'])} ships from Hangar Manager in {where}, synced "
               f"{when(export['synced'])}.\nBuy-back and CCUs: {len(export['buyback'])}.")
        if unknown:
            msg += (f"\n\n{len(unknown)} didn't match a ship in UEX's list, so they show without stats "
                    f"(edit one to pick the right ship):\n" + ", ".join(sorted(set(unknown))[:20]))
        return dict(self.do_fill({}), message=msg)

    def do_ship_form(self, p):
        """What the Add / Edit ship form needs: the ships to pick from and the entry's fields."""
        i = p.get("index")
        e = self.ships[int(i)] if i is not None and 0 <= int(i) < len(self.ships) else {}
        vs = self.d["vehicles"] if self.d else {}
        return {"form": {"ships": [[vid, v["name"]] for vid, v in sorted(vs.items(), key=lambda x: x[1]["name"].lower())],
                         "vehicle": e.get("vehicle", ""), "name": e.get("name", ""), "nickname": e.get("nickname", ""),
                         "source": e.get("source", "Pledge"), "sources": SOURCES, "insurances": INSURANCE,
                         "insurance": e.get("insurance") or ("LTI" if not e else ""), "pledge": e.get("pledge", ""),
                         "cost": e.get("cost", ""), "edit": bool(e)}}

    def do_save_ship(self, p):
        vs = self.d["vehicles"] if self.d else {}
        vid = p.get("vehicle") if p.get("vehicle") in vs else ""
        name = vs[vid]["name"] if vid else (p.get("name") or "").strip()
        if not name:
            return {"message": "Pick or type a ship."}
        i = p.get("index")
        old = self.ships[int(i)] if i is not None and 0 <= int(i) < len(self.ships) else None
        e = dict(old or {}, vehicle=vid, name=name, nickname=(p.get("nickname") or "").strip(),
                 source=p.get("source") or "Pledge", insurance=(p.get("insurance") or "").strip(),
                 pledge=(p.get("pledge") or "").strip(), cost=(p.get("cost") or "").strip())
        e.setdefault("imported", False)
        if old is not None:
            self.ships[int(i)] = e
        else:
            self.ships.append(e)
        self.persist()
        self.find_included()
        return self.do_fill({})

    def do_remove(self, p):
        sel = {int(i) for i in p.get("sel") or []}
        # A vehicle a ship comes with stays removed: it isn't added back from Fleetyards
        gone = [f"{e['included_with']}|{e['name']}" for i, e in enumerate(self.ships) if i in sel and e.get("included_with")]
        if gone:
            self.cfg["fleet_not_included"] = sorted(set(self.cfg.get("fleet_not_included", [])) | set(gone))
            self.save()
        self.ships = [e for i, e in enumerate(self.ships) if i not in sel]
        self.persist()
        self.find_included()
        return self.do_fill({})

    def do_refresh(self, p):
        self.job.start(True)
        return {}


WATCH, WATCH_IAE = 2 * 3600, 15 * 60       # how often the sale watcher asks RSI's store (seconds)


class CcuView(View):
    name = "ccu"

    def __init__(self, cfg, fleet_view):
        super().__init__(cfg)
        self.fleet = fleet_view
        self.job = Job("ccu", ccu.load)
        self.jobs = [self.job, fleet_view.job]
        self.melts = []
        self.alerts = []            # [(time, text)]: sale alerts since the app started, newest last
        fleet_view.job.done.append(self.check_sales)
        threading.Thread(target=self.watch_sales, daemon=True, name="ccu-sale-watch").start()

    # Sale alerts: RSI's store is asked again every so often, and anything new for a target ship (on sale, a
    # store CCU into it, a warbond) is a Windows notification and a row at the top of the list

    def watch_sales(self):
        wait = 60           # soon after start: what's on sale now is what the next check compares with
        while True:
            every = WATCH_IAE if iae.on() else WATCH
            time.sleep(wait)
            wait = every
            if self.cfg.get("ccu_alerts", True) and self.fleet.d and any("ship" in t for t in self.cfg.get("ccu_targets", [])):
                self.fleet.job.start(False, every - 60)

    def check_sales(self, d):
        if not self.cfg.get("ccu_alerts", True) or self.fleet.job.stale:      # days-old offers aren't news
            return
        vids = [t["ship"] for t in self.cfg.get("ccu_targets", []) if "ship" in t and t["ship"] in d["pledge"]]
        now = {vid: salewatch.offers(d["pledge"][vid]) for vid in vids}
        seen = self.cfg.get("ccu_seen", {})
        for vid, new in salewatch.news(seen, now):
            text = salewatch.message(d["vehicles"].get(vid, {}).get("name", "?"), new, d["pledge"][vid])
            self.alerts.append((time.strftime("%d %b %H:%M").lstrip("0"), text))
            salewatch.notify("Verse Quartermaster: sale alert", text + ". Check RSI's pledge store before you buy.")
        if now != {k: seen.get(k) for k in now} or set(seen) - set(now):
            self.cfg["ccu_seen"] = now
            self.save()

    def alerts_row(self):
        r = Row([f"🔔 Sale alerts ({len(self.alerts)}): {self.alerts[-1][1]}", "Since the app started", "", "", "", ""],
                id="alerts")
        r.color(0, AMBER).bold(0)
        r.tooltip(0, "New in RSI's pledge store for your target ships since the app started. The store is checked every "
                     f"{WATCH_IAE // 60} minutes during {iae.EVENT}, every {WATCH // 3600} hours otherwise, while the app runs")
        r.open = False
        for at, text in reversed(self.alerts):
            r.add(Row([text, at, "", "", "", ""]))
        return r

    @property
    def extra_ver(self):
        return self.fleet.changed

    @property
    def d(self):
        return self.fleet.d if self.job.data is not None or self.job.err else None

    @property
    def wiki(self):
        return self.job.data or []

    def status(self):
        s = super().status()
        s["ready"] = self.fleet.d is not None and not self.job.busy
        return s

    def controls(self):
        c = self.cfg
        return {"warbond": {"value": c.get("ccu_warbond", True)}, "on_sale": {"value": c.get("ccu_on_sale", True)},
                "hangar": {"value": c.get("ccu_hangar", True)}, "buyback": {"value": c.get("ccu_buyback", True)},
                "pay": options([(k, label) for label, k in PAY], c.get("ccu_pay", "melt")),
                "credit": {"value": c.get("ccu_credit", 0)}, "alerts": {"value": c.get("ccu_alerts", True)}}

    def prepare(self):
        """Your ships, CCUs and the packs, matched to UEX's ships; returns the Add a target choices."""
        d = self.d
        vs, prices = d["vehicles"], d["pledge"]
        match = Matcher(vs)
        self.ccus, self.bb_ships = pool(self.fleet.buyback, match)
        self.pack_only = frozenset(vid for vid, v in vs.items() if PACK_ONLY.search(v["name"]))
        # Pledges you're melting: their ships aren't yours to upgrade any more, their value is store credit
        ids = set(self.cfg.get("ccu_melting", []))
        self.planned = [m for m in meltable(self.fleet.ships, set()) if m["id"] in ids]
        gone = {m["id"] for m in self.planned}
        self.melting_vids = {v for m in self.planned for v in m["vehicles"]}
        self.owned = {}
        for e in self.fleet.ships:
            if e.get("vehicle") in vs and e.get("pledge_id") not in gone:
                self.owned.setdefault(e["vehicle"], e)
        self.packs = {}
        store_match = store_matcher(vs)       # RSI's store leaves out "Starlifter", "Star Runner"...
        for i, p in enumerate(self.wiki):
            vids = [match(re.sub(r"Star Fighter", "Starfighter", n)) or store_match(n) for n in p["ships"]]
            self.packs[f"wiki{i}"] = dict(p, ships=[v for v in vids if v],
                                          warbond=p.get("warbond", "warbond" in p["name"].lower()),
                                          unmatched=[n for n, v in zip(p["ships"], vids) if not v])
        for i, p in enumerate(self.cfg.get("ccu_packs", [])):
            self.packs[f"mine{i}"] = dict(p, where="Added by you", unmatched=[])
        by_name = sorted(vs.items(), key=lambda x: x[1]["name"].lower())
        add = [(f"s:{vid}", v["name"] + self.sale_tag(vid))
               for vid, v in by_name if vid in prices and prices[vid].get("price") and vid not in self.pack_only]
        add.append(SEPARATOR)
        add += [(f"p:{p['name']}", f"Pack: {p['name']} (${p['price']:,.0f})" + ("  · Concierge" if p.get("concierge") else "")
                 + ("  · Unlocked for you" if p.get("unlocked") else ""))
                for _k, p in sorted(self.packs.items(), key=lambda x: x[1]["name"].lower())]
        return add

    def sale_tag(self, vid):
        p = self.d["pledge"].get(vid, {})
        tag = "" if p.get("on_sale") else "  (CCU only)" if p.get("upgrade_to") else "  (not on sale)"
        if p.get("on_sale_warbond") and 0 < (p.get("warbond") or 0) < (p.get("price") or 0):
            tag += f"  · warbond ${p['warbond']:,.0f}"
        return tag

    # Target ships: cfg["ccu_targets"] = [{"ship": vid} or {"pack": name}, with "from": "" (the cheapest
    # of your ships), a ship of yours, or "t:<vid>" (upgrade a ship target above this one)]

    def targets(self):
        if "ccu_targets" not in self.cfg:     # from the old From/To planner: its target, if a ship
            to = self.cfg.get("ccu_to", "")
            self.cfg["ccu_targets"] = [{"ship": to}] if to and to in (self.d or {}).get("pledge", {}) else []
        return self.cfg["ccu_targets"]

    def target_name(self, t):
        return f"the {t['pack']}" if "pack" in t else self.ship_name(t["ship"])

    def pack_named(self, name):
        return next((p for p in self.packs.values() if p["name"].lower() == (name or "").lower()), None)

    def do_fill(self, p):
        if p:
            self.cfg.update(ccu_warbond=bool(p.get("warbond")), ccu_hangar=bool(p.get("hangar")),
                            ccu_buyback=bool(p.get("buyback")), ccu_on_sale=bool(p.get("on_sale")),
                            ccu_pay=p.get("pay") or "melt", ccu_credit=max(0.0, float(p.get("credit") or 0)))
            if "alerts" in p:       # a page from before Sale alerts doesn't send it: leave it as it is
                self.cfg["ccu_alerts"] = bool(p["alerts"])
            self.save()
        if not self.d:
            return self.waiting("ship data")
        add_opts = self.prepare()
        select = None
        if p.get("_changed") == "add" and p.get("add"):      # picked in Add a target: add it to the list
            kind, _, key = p["add"].partition(":")
            t = {"ship": key} if kind == "s" else {"pack": key} if kind == "p" else None
            ts = self.targets()
            if t and not any(x.get("ship") == t.get("ship") and x.get("pack") == t.get("pack") for x in ts):
                ts.append(t)
                self.save()
            select = next((f"t{i}" for i, x in enumerate(ts)
                           if x.get("ship") == t.get("ship") and x.get("pack") == t.get("pack")), None) if t else None
        out = {"controls": {"add": options(add_opts, "")}}
        merge(out, self.plan_all(select))
        return out

    def edit_targets(self, p, fn):
        ts = self.targets()
        try:
            i = int(p.get("index"))
        except (TypeError, ValueError):
            return {"message": "Pick a target ship in the list first."}
        if not 0 <= i < len(ts):
            return {"message": "Pick a target ship in the list first."}
        sel = fn(ts, i)
        self.save()
        out = self.do_fill({})
        if sel is not None and "tables" in out:
            out["tables"]["targets"]["selected"] = f"t{sel}"
        return out

    def do_remove_target(self, p):
        def rm(ts, i):
            gone = ts.pop(i)
            for t in ts:        # a target that upgraded the removed one goes back to the cheapest way
                if gone.get("ship") and t.get("from") == f"t:{gone['ship']}":
                    t.pop("from", None)
            return min(i, len(ts) - 1) if ts else None
        return self.edit_targets(p, rm)

    def do_move_target(self, p):
        def mv(ts, i):
            j = max(0, min(len(ts) - 1, i + (1 if (p.get("by") or 0) > 0 else -1)))
            ts.insert(j, ts.pop(i))
            return j
        return self.edit_targets(p, mv)

    def do_from_form(self, p):
        """The choices for where a target is upgraded from: the cheapest way, one of your ships, or
        (chaining) a ship target above it."""
        if not self.d:
            return {"message": "The ship data hasn't loaded yet."}
        self.prepare()
        ts = self.targets()
        try:
            i = int(p.get("index"))
            t = ts[i]
        except (TypeError, ValueError, IndexError):
            return {"message": "Pick a target ship in the list first."}
        opts = [("", "The cheapest way (from whichever of my ships, or from scratch)")]
        opts += [(f"t:{x['ship']}", f"↑ Upgrade target {n + 1}, the {self.ship_name(x['ship'])} (you give it up)")
                 for n, x in enumerate(ts[:i]) if x.get("ship") and x.get("ship") != t.get("ship")]
        opts += [(vid, f"★ My {self.ship_name(vid)}") for vid in sorted(self.owned, key=self.ship_name)
                 if vid != t.get("ship")]
        return {"form": {"name": self.target_name(t), "options": [list(o) for o in opts], "value": t.get("from", "")}}

    def do_save_from(self, p):
        def setfrom(ts, i):
            v = p.get("from") or ""
            if v:
                ts[i]["from"] = v
            else:
                ts[i].pop("from", None)
            return i
        return self.edit_targets(p, setfrom)

    # Plan

    def planners(self, guess=frozenset()):
        d = self.d
        args = (d["vehicles"], d["pledge"], self.ccus, self.bb_ships)
        kw = dict(buyback=self.cfg.get("ccu_buyback", True), on_sale=self.cfg.get("ccu_on_sale", True),
                  pack_only=self.pack_only, guess=guess)
        warbond = self.cfg.get("ccu_warbond", True)
        out = [Planner(*args, warbond=warbond, **kw)]
        if warbond and self.cfg.get("ccu_pay", "melt") != "cash":
            out.append(Planner(*args, warbond=False, **kw))
        return out

    def rank(self, plans, keep):
        """Each plan's new money (alone, with your store credit and the pledges you'd melt), best first."""
        pay = self.cfg.get("ccu_pay", "melt")
        credit = self.credit_have()
        for pl in plans:
            uses = {ss[0][1] for _h, ss in pl["groups"] if ss and ss[0][1]}
            melt = meltable(self.fleet.ships, keep | uses) if pay == "melt" else []
            pl["melt"] = [m for m in melt if self.may_melt(m)]
            pool_ = credit + sum(m["value"] for m in pl["melt"])
            pl["cash"] = pl["cash_only"] + max(0, pl["creditable"] - pool_) if pay != "cash" else pl["total"]
            pl["effective"] = pl["total"] + pl["given_value"] - min(credit, pl["creditable"])
        plans.sort(key=lambda pl: (bool(pl.get("pack_only")), bool(pl.get("guess")), round(pl["effective"], 2),
                                   round(pl["cash"], 2), pl["n"]))
        return plans

    def plan_target(self, t, above):
        """(ranked plans, start note) for one target, planned alone. above: ship targets higher in the list."""
        planners = self.planners()
        frm = t.get("from", "")
        note = ""
        if frm.startswith("t:"):
            if frm[2:] not in above:
                note, frm = "the target it upgraded isn't above it any more: the cheapest way instead", ""
        elif frm and frm not in self.owned:
            note, frm = "the ship it upgraded isn't in your fleet any more: the cheapest way instead", ""
        if "pack" in t:
            pack = self.pack_named(t["pack"])
            if not pack:
                return None, "not in RSI's store or the Wiki's list any more"
            src = frm[2:] if frm.startswith("t:") else frm or ANY
            return self.rank(self.pack_plans(planners, src, pack, chained=frm.startswith("t:")), set()), note
        to = t["ship"]
        if to not in self.d["vehicles"]:
            return None, "not in UEX's ship list any more"
        if frm.startswith("t:"):
            plans = self.ship_plans(planners, frm[2:], to, chained=True)
        else:
            plans = self.ship_plans(planners, frm or ANY, to)
        p = self.d["pledge"].get(to, {})
        if (self.cfg.get("ccu_on_sale", True) and not (p.get("on_sale") or p.get("upgrade_to"))
                and p.get("price") and to not in self.pack_only):
            # Not on sale now: also plan it at its last store price, for when it's back, paid with credit
            guess = self.planners(frozenset({to}))[-1:]
            sp = (self.ship_plans(guess, frm[2:], to, chained=True) if frm.startswith("t:")
                  else self.ship_plans(guess, frm or ANY, to))
            for pl in sp:
                if any(s[0].endswith("(when on sale)") for _h, ss in pl["groups"] for s in ss):
                    day = self.iae_day(to)
                    soon = f", {day[0]}" if day and day[1] != "over" else ""
                    pl.update(guess=True, label=f"When it's back on sale (${p['price']:,.0f}{soon}): " + pl["label"],
                              base="guess " + pl["base"])
                    plans.append(pl)
        src = frm[2:] if frm.startswith("t:") else frm
        if src and not any(ss and ss[0][1] == src for pl in plans for _h, ss in pl["groups"]):
            note = (f"no upgrade from the {self.ship_name(src)} to it: it costs as much or more, or the "
                    "upgrade isn't on sale")
        plans = self.rank(plans, {to})
        if src:     # you picked where it starts: that plan first, the rest under Other ways
            plans.sort(key=lambda pl: not any(ss and ss[0][1] == src for _h, ss in pl["groups"]))
        return plans, note

    def iae_day(self, vid):
        """("IAE 2956: Nov 19–20", "today"/"soon"/"over") for a ship's maker during the show, or None."""
        return iae.label((self.d["vehicles"].get(vid) or {}).get("maker", ""))

    def ship_status(self, vid):
        """What's on sale for a target ship: (text, colour, tip)."""
        p = self.d["pledge"].get(vid, {})
        bits, colour = [], DIM
        if vid in self.pack_only:
            bits.append("Only in packs")
        elif p.get("on_sale"):
            bits.append(f"On sale ${p.get('price', 0):,.0f}")
            colour = GREEN
        elif p.get("upgrade_to"):
            bits.append(f"CCU only, ${p.get('price', 0):,.0f}")
            colour = GREEN
        elif p.get("price"):
            bits.append(f"Not on sale (was ${p['price']:,.0f})")
        else:
            bits.append("No store price")
        wb = p.get("warbond") or 0
        if 0 < wb < (p.get("price") or 0):
            if p.get("on_sale_warbond"):
                bits.append(f"warbond ${wb:,.0f}")
                colour = AMBER
            else:
                bits.append(f"warbond ${wb:,.0f} when on sale")
        day = self.iae_day(vid)
        if day:
            text, when = day
            bits.append(text + {"today": " (today)", "over": " (over)", "soon": ""}[when])
            if when == "today" and colour == DIM:
                colour = AMBER
        if vid in self.owned:
            bits.append("you have one")
        elif vid in self.melting_vids:
            bits.append("yours goes in the melt")
        tip = ("RSI's pledge store: " + ", ".join(bits) + ".\nWarbonds are new money only, and only on sale now and then"
               + (f"\n{iae.EVENT}: the days RSI's schedule puts this ship's maker on sale. A guide: RSI may change it"
                  if day else ""))
        return "  ·  ".join(bits), colour, tip

    def plan_all(self, select=None):
        ts = self.targets()
        self.melts = []
        pay = self.cfg.get("ccu_pay", "melt")
        credit = self.credit_have()
        rows, running, bests, above, named = [], 0.0, [], set(), []
        if self.alerts:
            rows.append(self.alerts_row())
        if self.planned:
            rows.append(self.melting_row(pay))
        for i, t in enumerate(ts):
            plans, note = self.plan_target(t, above)
            if "ship" in t:
                above.add(t["ship"])
                status, colour, tip = self.ship_status(t["ship"])
            else:
                pack = self.pack_named(t["pack"])
                status = (f"Pack ${pack['price']:,.0f}" + ("  ·  warbond" if pack.get("warbond") else "")
                          + (f"  ·  {pack.get('where')}" if pack.get("where") else "")) if pack else "Pack"
                colour, tip = (AMBER if pack and pack.get("warbond") else GREEN if pack else DIM), ""
            name = self.ship_name(t["ship"]) if "ship" in t else f"Pack: {t['pack']}"
            if not plans:
                why = note or ("it isn't on sale now (untick On sale now to plan for when it is), or has no store price")
                r = Row([f"{i + 1}. {name}", status, "", "", "", ""], id=f"t{i}")
                r.color(1, colour).tooltip(1, tip)
                r.add(Row([f"No way to get {self.target_name(t)} found: {why}.", "", "", "", "", ""])).color(0, AMBER)
                r.bold(0)
                rows.append(r)
                continue
            best = plans[0]
            bests.append(best)
            named.append((name, best))
            running += best["total"]
            used_credit = best["total"] - best["cash"]
            r = Row([f"{i + 1}. {name}", status, f"${best['total']:,.2f}", f"${running:,.2f}",
                     f"${best['cash']:,.2f}", f"${used_credit:,.2f}" if used_credit > 0.005 else ""], id=f"t{i}")
            r.right(2, 3, 4, 5).bold(0, 2)
            r.color(1, colour).tooltip(1, tip)
            r.tooltip(0, f"Best: {best['label']}" + (f"\nNote: {note}" if note else ""))
            r.tooltip(4, "New money for this target alone, after your store credit and the pledges you'd melt")
            r.open = True
            way = r.add(self.show_plan(best, True, credit, [], funding=False))
            way.c[0] = "★ " + best["label"] + (f"  ({note})" if note else "")
            way.open = True
            others = [pl for pl in plans[1:] if pl["base"] != best["base"]]
            seen, alts = set(), []
            for pl in others:
                if pl["base"] in seen or len(alts) >= 4:
                    continue
                seen.add(pl["base"])
                alts.append(pl)
            if alts:
                o = r.add(Row([f"Other ways ({len(alts)})", "", "", "", "", ""]))
                o.open = False
                o.color(0, DIM)
                for pl in alts:
                    o.add(self.show_plan(pl, False, credit, [], funding=False)).open = False
            rows.append(r)
        status = "Add the ships (or packs) you want with Add a target above."
        used = 0.0
        if bests:
            total = sum(pl["total"] for pl in bests)
            cash_only = sum(pl["cash_only"] for pl in bests)
            creditable = sum(pl["creditable"] for pl in bests)
            keep = {t["ship"] for t in ts if "ship" in t}
            uses = {ss[0][1] for pl in bests for _h, ss in pl["groups"] if ss and ss[0][1]}
            melt = [m for m in meltable(self.fleet.ships, keep | uses) if self.may_melt(m)] if pay == "melt" else []
            if pay == "cash":
                cash = total
            else:
                cash = cash_only + max(0, creditable - credit - sum(m["value"] for m in melt))
            used = total - cash
            tr = Row([f"Still to spend on {'all ' if len(bests) > 1 else ''}{len(bests)} target"
                      f"{'s' * (len(bests) != 1)}", "", f"${total:,.2f}", "", f"${cash:,.2f}",
                      f"${used:,.2f}" if used > 0.005 else ""], id="total")
            tr.right(2, 4, 5).bold()
            tr.color(0, GREEN)
            tr.cls = "best"
            tr.tooltip(0, "Each target its best way, added up. Targets are planned one at a time, so two of them "
                          "may upgrade the same ship of yours or use the same CCU: check the steps before you buy")
            if cash_only:
                tr.add(self.money_row("Warbond: new money only", cash=cash_only,
                                      tip="Warbond ships and CCUs can't be paid with store credit")).color(0, AMBER)
            if used > 0.005:
                self.funding(tr, used, credit, melt)
            tr.open = True
            rows.append(tr)
            status = (f"{len(ts)} target{'s' * (len(ts) != 1)}: ${total:,.2f} still to spend, ${cash:,.2f} of it new money"
                      + (f" (warbond ${cash_only:,.2f})" if cash_only else "")
                      + (f", melting {len(self.melts)} pledge{'s' * (len(self.melts) != 1)}" if self.melts else ""))
            if len(bests) < len(ts):
                status += f"  ·  {len(ts) - len(bests)} with no way found"
        days = self.days_row(named, pay)
        if days:
            rows.append(days)
        bal, left = self.credit_row(pay, used)
        if bal:
            rows.append(bal)
            status += f"  ·  ${left:,.2f} store credit left to plan with"
        for r in rows:
            self.ids(r, r.id)
        return {"tables": {"targets": self.tree(rows, select)}, "text": {"status": status + self.footer()}}

    def days_row(self, named, pay):
        """The best plans' purchases by the IAE day RSI's schedule puts each ship's maker on sale, in date order,
        with the store credit left after each day. None outside the show, or when no purchase has a day."""
        BOUGHT = {"You have one", "Your CCU"}           # nothing to buy
        groups = {}
        for name, pl in named:
            for _h, steps in pl["groups"]:
                for st in steps:
                    how, a, b, cost = st[:4]
                    if how in BOUGHT or cost <= 0:
                        continue
                    sl = None if how.startswith("Buy back") or not b else iae.slot(
                        (self.d["vehicles"].get(b) or {}).get("maker", ""))
                    key = (sl[0], sl[1], sl[2]) if sl and sl[2] != "over" else ("9999", "Any time", "")
                    groups.setdefault(key, []).append((name, st))
        if not any(k[0] != "9999" for k in groups):
            return None
        credit = self.credit_have() + sum(m["value"] for m in self.melts) if pay != "cash" else 0.0
        r = Row([f"{iae.EVENT} shopping list: what to buy on which day", "", "", "", "", f"${credit:,.2f}"], id="days")
        r.right(5).bold(0)
        r.color(0, GREEN)
        r.tooltip(0, "Each target's best way, its purchases put on the day RSI's schedule puts the ship's maker on sale "
                     "(warbonds and CCUs into a maker's ships usually turn up on its day). Store credit is used first, "
                     "warbonds need new money. Any time: buy-backs, packs, makers with no day")
        r.tooltip(5, "Store credit to start with: what you have, from the pledges you're melting and the ones the plan melts")
        r.open = True
        running = 0.0
        for (first, text, when), items in sorted(groups.items()):
            cost = sum(st[3] for _n, st in items)
            cash = sum(st[3] for _n, st in items if st[0] in CASH_ONLY)
            rest = cost - cash
            use = min(credit, rest)
            credit -= use
            cash += rest - use
            running += cost
            title = text.replace(f"{iae.EVENT}: ", "") if first != "9999" else text
            d = r.add(Row([title + {"today": "  (today)", "soon": "", "": ""}[when],
                           f"{len(items)} to buy", f"${cost:,.2f}", f"${running:,.2f}", f"${cash:,.2f}",
                           f"${credit:,.2f} left"]))
            d.right(2, 3, 4, 5).bold(0)
            d.color(0, AMBER if when == "today" else None)
            d.tooltip(5, "Store credit left after this day")
            d.open = True
            for name, (how, a, b, c, note, _id) in items:
                what = f"{self.ship_name(a)} → {self.ship_name(b)}" if a and b and a != b else (
                    self.ship_name(b) if b else "the pack")
                it = d.add(Row([f"{name}: {what}", how, f"${c:,.2f}", "", "", ""]).right(2))
                it.color(1, AMBER if how in CASH_ONLY else None)
        return r

    def credit_have(self):
        """Store credit you have, and the credit from the pledges you're melting. None with Pay with New money."""
        if self.cfg.get("ccu_pay", "melt") == "cash":
            return 0.0
        return float(self.cfg.get("ccu_credit", 0)) + sum(m["value"] for m in self.planned)

    def credit_row(self, pay, used):
        """Store credit in and out: what you have, from the pledges you're melting and the ones the plan melts,
        less what the targets use. None when there's no credit at all."""
        own = float(self.cfg.get("ccu_credit", 0))
        planned = sum(m["value"] for m in self.planned)
        picked = sum(m["value"] for m in self.melts)
        if own + planned + picked < 0.005:
            return None, 0.0
        counted = pay != "cash"
        left = (own + planned + picked - used) if counted else own + planned
        r = Row([f"Store credit left to plan with: ${left:,.2f}", "", "", "", "", f"${left:,.2f}"], id="credit")
        r.right(5).bold()
        r.color(0, GREEN).color(5, GREEN)
        r.tooltip(0, "What's left of your store credit once the targets above are paid for: add more targets to "
                     "plan how to spend it. Store credit can't buy warbonds")
        r.open = True
        r.add(self.money_row("Store credit you have", credit=own, tip="Store credit you have $ above"))
        for m in self.planned:
            r.add(self.money_row(f"Melting {m['name']}", credit=m["value"],
                                 tip="Pledges I'm melting…: " + ", ".join(m["ships"])))
        for m in self.melts:
            r.add(self.money_row(f"The plan melts your {', '.join(m['ships'])}", credit=m["value"],
                                 tip=f"Pledge: {m['name']}, from Pledges I'd melt…")).color(0, AMBER)
        if counted:
            r.add(Row(["Spent on the targets", "", "", "", "", f"−${used:,.2f}"]).right(5)).color(5, AMBER if used > 0.005 else None)
        else:
            r.add(self.money_row("Pay with is New money, so the targets use none of it")).color(0, DIM)
        return r, left

    def melting_row(self, pay):
        value = sum(m["value"] for m in self.planned)
        r = Row([f"Melting {len(self.planned)} pledge{'s' * (len(self.planned) != 1)}: +${value:,.2f} store credit",
                 "Pledges I'm melting…", "", "", "", f"${value:,.2f}"], id="melt")
        r.right(5).bold(0)
        r.color(0, AMBER)
        r.tooltip(0, "Planned melts: their ships no longer count as yours, and their credit pays for the targets.\n"
                     "You can buy a melted pledge back later, at a price, but not get its insurance back for free")
        r.open = False
        if pay == "cash":
            r.add(Row(["Pay with is New money, so this credit isn't counted", "", "", "", "", ""])).color(0, DIM)
        for m in self.planned:
            k = r.add(Row([f"{m['name']}: you lose {', '.join(m['ships'])}" + ("  ·  LTI" if m["lti"] else ""),
                           "", "", "", "", f"${m['value']:,.2f}"]).right(5))
            if m["lti"]:
                k.color(0, AMBER).tooltip(0, "Lifetime insurance on these ships is gone with the pledge")
        return r

    def ids(self, row, top, n=None):
        """Every row in a target's tree gets an id, so clicking anywhere in it picks the target."""
        n = n if n is not None else itertools.count(1)
        for k in row.kids:
            if k.id is None:
                k.id = f"{top}:{next(n)}"
            self.ids(k, top, n)

    def tree(self, rows, select=None):
        return table(["Target / plan", "On sale · how", "Cost", "Running total", "New money", "Store credit"], rows,
                     tree=True, sortable=False, selected=select,
                     empty="No target ships yet: pick one in Add a target above",
                     tips={1: "A target: what RSI's pledge store has on sale now. A step: how you get it",
                           2: "USD, RSI pledge store prices (UEX where RSI doesn't say)",
                           3: "Targets: the cost of this one and every one above it. Steps: within the plan",
                           4: "What the plan costs you in new money, with the pay option above",
                           5: "Store credit the plan uses: what you have, then from melting"})

    def ship_name(self, vid):
        return self.d["vehicles"][vid]["name"] if vid in self.d["vehicles"] else "?"

    def plan_of(self, label, groups, extra=None, chained=""):
        """chained: a ship target the plan upgrades, not one of yours it gives up."""
        steps = [s for _h, ss in groups for s in ss]
        cash, creditable = split(steps)
        given = [ss[0][1] for _h, ss in groups if ss and ss[0][1] in self.owned and ss[0][0] != "You have one"
                 and ss[0][1] != chained]
        value = sum(float(self.d["pledge"].get(v, {}).get("price", 0)) for v in given)
        base = label
        if len(given) == 1:
            label += f"  ·  gives up your {self.ship_name(given[0])} (${value:,.0f} in the store)"
        elif given:
            label += f"  ·  gives up {len(given)} of your ships (${value:,.0f} in the store)"
        pl = {"label": label, "base": base, "groups": groups, "total": cash + creditable, "cash_only": cash,
              "creditable": creditable, "n": len(steps), "given": given, "given_value": value}
        pl.update(extra or {})
        if len(given) > 1:
            pl["tip"] = "Gives up " + ", ".join(self.ship_name(v) for v in given)
        return pl

    def starts(self, frm, to=""):
        return [v for v in self.owned if v != to] if frm == ANY else [frm]

    def ship_plans(self, planners, frm, to, chained=False):
        """chained: frm is a ship target above this one, upgraded into this one once you have it."""
        plans = []
        target = self.ship_name(to)
        for p in planners:
            for first in self.starts(frm, to):
                mine = p.mine([first]).get(to)
                if not (mine and mine[1]):
                    continue
                start, yours = self.ship_name(first), first in self.owned and not chained
                ins = self.owned[first].get("insurance") if yours else ""
                whose = "your new " if chained else "your " if yours else "a "
                plans.append(self.plan_of(f"Upgrade {whose}{start} to the {target}" +
                                          ("  ·  gives up that target" if chained else ""),
                                          [("", mine[1])], {"tip": f"The upgraded ship keeps your {start}'s "
                                                                   f"insurance ({ins})" if ins else ""},
                                          chained=first if chained else ""))
            fresh = None if self.cfg.get("ccu_hangar", True) else p.routes(p.fresh()).get(to)
            if fresh and (len(fresh[1]) > 1 or fresh[1][0][0] == "Buy back"):
                plans.append(self.plan_of(f"Get the {target} from scratch" +
                                          (", keeping your ships" if frm == ANY else
                                           f", keeping your {self.ship_name(frm)}" if frm in self.owned else ""),
                                          [("", fresh[1])]))
            cost, how = p.store(to)
            if cost:
                plans.append(self.plan_of(f"Buy the {target} outright", [("", [(how, "", to, float(cost), "", "")])],
                                          {"dim": True}))
        return plans

    def pack_plans(self, planners, frm, pack, chained=False):
        plans = []
        for p in planners:
            out = p.pack(pack["ships"], self.starts(frm), fresh_ok=not self.cfg.get("ccu_hangar", True))
            groups, missing, only = [], list(pack.get("unmatched", [])), []
            for vid, cost, steps in out:
                if cost is None:
                    (only if vid in self.pack_only else missing).append(self.ship_name(vid))
                    continue
                first = steps[0][1] if steps else ""
                note = ("  (you have one)" if steps[0][0] == "You have one" else
                        f"  (upgrading your {'new ' if chained else ''}{self.ship_name(first)})") if first else ""
                groups.append((self.ship_name(vid) + note, steps))
            plans.append(self.plan_of(f"{pack['name']}: each ship the cheapest way" +
                                      (f", but without the {', '.join(only)}" if only else ""), groups,
                                      {"missing": missing, "pack_only": only}, chained=frm if chained else ""))
        how = "Buy pack (warbond)" if pack.get("warbond") else "Buy pack"
        plans.append(self.plan_of(f"Buy the {pack['name']}", [("", [(how, "", "", float(pack["price"]),
                                                                       pack.get("where", ""), "")])],
                                  {"dim": True, "pack": pack}))
        return plans

    def money_row(self, text, cash=None, credit=None, tip=""):
        it = Row([text, "", "", "", f"${cash:,.2f}" if cash is not None else "",
                  f"${credit:,.2f}" if credit is not None else ""])
        it.right(4, 5)
        it.tooltip(0, tip)
        return it

    def show_plan(self, pl, best, credit, melt, funding=True):
        used_credit = pl["total"] - pl["cash"]
        h = Row([("★ Best: " if best else "") + pl["label"], "", f"${pl['total']:,.2f}", "",
                 f"${pl['cash']:,.2f}", f"${used_credit:,.2f}" if used_credit > 0.005 else ""])
        h.right(2, 4, 5)
        if best:
            h.bold()
            h.color(0, GREEN)
            h.cls = "best"
        elif pl.get("dim"):
            h.color(0, DIM)
        h.tooltip(0, pl.get("tip"))
        total = 0.0
        for heading, steps in pl["groups"]:
            parent = h
            if heading:
                parent = h.add(Row([heading, "", f"${sum(s[3] for s in steps):,.2f}", "", "", ""]).right(2))
            total = self.steps(parent, steps, total, pl.get("pack"))
        if pl.get("pack_only"):
            h.add(self.money_row(f"Only in packs: {', '.join(pl['pack_only'])}",
                                 tip="RSI doesn't sell these on their own or let you upgrade into them").color(0, AMBER))
        if pl.get("missing"):
            h.add(self.money_row(f"Not counted: {', '.join(pl['missing'])}",
                                 tip="No store price in UEX, or not matched to a ship in UEX's list").color(0, AMBER))
        if used_credit > 0.005 and best and funding:
            self.funding(h, used_credit, credit, melt)
        return h

    def steps(self, parent, steps, total, pack=None):
        colours = {"You have one": GREEN, "Your CCU": GREEN, "Buy back CCU": GREEN, "Buy back": GREEN,
                   "Warbond CCU": AMBER, "Buy (warbond)": AMBER, "Buy pack (warbond)": AMBER, "Not on sale": DIM,
                   "Store CCU (when on sale)": DIM, "Buy (when on sale)": DIM}
        for n, (how, a, b, cost, note, _id) in enumerate(steps, 1):
            total += cost
            what = pack["name"] if pack else f"{self.ship_name(a) + ' → ' if a and a != b else ''}{self.ship_name(b)}"
            it = Row([f"{n}. {what}", how, f"${cost:,.2f}", f"${total:,.2f}", "", ""]).right(2, 3)
            it.color(1, colours.get(how))
            tip = (note + ("\nWarbond: new money only" if how in CASH_ONLY else "")).strip()
            it.tooltip(0, tip)
            it.tooltip(1, tip)
            parent.add(it)
        return total

    def funding(self, h, need, credit, melt):
        f = h.add(Row(["Paying with store credit", "", "", "", "", f"${need:,.2f}"]).right(5))
        have = min(credit, need)
        if have > 0.005:
            f.add(self.money_row("Store credit you have" + (", with the pledges you're melting"
                                                            if getattr(self, "planned", None) else ""), credit=have))
        picks = choose_melts(melt, need - have) or []
        for p in picks:
            f.add(self.money_row(f"Melt your {', '.join(p['ships'])}", credit=p["value"],
                                 tip=f"Pledge: {p['name']}\nGives ${p['value']:,.2f} store credit; you lose "
                                     f"{', '.join(p['ships'])}" + (" and its lifetime insurance" if p["lti"] else ""))
                  .color(0, AMBER))
        left = have + sum(p["value"] for p in picks) - need
        if picks and left > 0.005:
            f.add(self.money_row(f"Store credit left over: ${left:,.2f}"))
        self.melts = picks

    def may_melt(self, p):
        if p["id"] in self.cfg.get("ccu_melting", []):
            return False            # already melting it: its credit is counted
        return self.cfg.get("ccu_melt", {}).get(p["id"], not p["lti"])

    def footer(self):
        n = len(self.ccus)
        hangar = sum(1 for c in self.ccus if c["hangar"])
        bits = [f"{hangar} CCUs in your hangar, {n - hangar} in buy-back, {len(self.bb_ships)} ships in buy-back"
                if self.fleet.buyback else "import from Hangar Manager on My fleet to count your CCUs and buy-back"]
        if self.job.err:
            bits.append(f"couldn't load the Wiki's packs: {self.job.err}")
        read = next((p["read"] for p in self.wiki if p.get("read")), "")
        packs = (f"Packs from RSI's store as Hangar Manager read it signed in on {read}" if read else
                 "Packs from the Star Citizen Wiki (sync Hangar Manager signed in for RSI's own list)")
        return ("  ·  " + "  ·  ".join(bits) +
                ".\nWhich ships and warbonds are on sale: RSI's pledge store, checked every 6 hours (every hour during "
                f"{iae.EVENT}, every {WATCH_IAE // 60} minutes for your target ships with Sale alerts on). " + packs +
                ". What's on sale changes all the time and some ships are limited, so treat this as a guide and check the pledge "
                "store before you buy.")

    # Dialogs

    def do_melt_form(self, p):
        return {"form": {"pledges": [{"id": m["id"], "label": f"{', '.join(m['ships'])}  ·  ${m['value']:,.2f}"
                                      + ("  ·  LTI" if m["lti"] else ""), "tip": f"Pledge: {m['name']}",
                                      "on": self.may_melt(m)}
                                     for m in sorted(meltable(self.fleet.ships, set()), key=lambda m: -m["value"])]}}

    def do_melting_form(self, p):
        ids = set(self.cfg.get("ccu_melting", []))
        return {"form": {"pledges": [{"id": m["id"], "label": f"{m['name']}  ·  {', '.join(m['ships'])}  ·  "
                                      f"${m['value']:,.2f}" + ("  ·  LTI" if m["lti"] else ""), "on": m["id"] in ids}
                                     for m in sorted(meltable(self.fleet.ships, set()), key=lambda m: -m["value"])]}}

    def do_save_melting(self, p):
        self.cfg["ccu_melting"] = [k for k, v in (p.get("melting") or {}).items() if v]
        self.save()
        return self.do_fill({})

    def do_save_melts(self, p):
        self.cfg["ccu_melt"] = {k: bool(v) for k, v in (p.get("melt") or {}).items()}
        self.save()
        return self.do_fill({})

    def do_packs_form(self, p):
        vs = self.d["vehicles"] if self.d else {}
        return {"form": {"packs": self.cfg.get("ccu_packs", []),
                         "ships": [[vid, v["name"]] for vid, v in sorted(vs.items(), key=lambda x: x[1]["name"].lower())]}}

    def do_save_pack(self, p):
        packs = list(self.cfg.get("ccu_packs", []))
        i = p.get("index")
        if p.get("remove"):
            if i is not None and 0 <= int(i) < len(packs):
                del packs[int(i)]
            self.cfg["ccu_packs"] = packs
            self.save()
            return self.do_fill({})
        pack = {"name": (p.get("name") or "").strip(), "price": max(0.0, float(p.get("price") or 0)),
                "warbond": bool(p.get("warbond")), "ships": [s for s in p.get("ships") or [] if s]}
        if not pack["name"] or not pack["ships"]:
            return {"message": "Give the pack a name and at least one ship."}
        if i is None or not 0 <= int(i) < len(packs):
            packs.append(pack)
            i = len(packs) - 1
        else:
            packs[int(i)] = pack
        self.cfg["ccu_packs"] = packs
        ts = self.targets()
        old = (p.get("old_name") or "").lower()
        hit = next((t for t in ts if "pack" in t and t["pack"].lower() in {old, pack["name"].lower()} - {""}), None)
        if hit:
            hit["pack"] = pack["name"]          # renamed: the target follows it
        else:
            ts.append({"pack": pack["name"]})
        self.save()
        return self.do_fill({})

    def do_refresh(self, p):
        self.job.start(True)
        return {}
