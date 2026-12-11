"""Ship sales, Item finder and Crafting tabs, for the web page (were ships.ShipsTab,
itemfinder.ItemFinderTab and crafting.CraftingTab)."""

import threading
import time

import concept
import crafting
import fabricator_scan
import itemfinder
import lootplaces
import ships
import owned_blueprints
from crafting import AMBER, BLUE, DIM, GREEN, RED, _esc, _read, fetch_pools, matches, odds, pools_path
from itemfinder import age, listing_url, money, pct
from web_common import Job, Row, View, merge, options, table


class ShipsView(View):
    name = "ships"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.job = Job("ships", ships.load)
        self.concept = Job("concept", concept.load)
        self.jobs = [self.job, self.concept]
        self.picked = ""

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("ships_search", "")},
                "by": options([("shop", "Shop"), ("ship", "Ship")], c.get("ships_by", "shop")),
                "page": {"value": ["buy", "rent", "concept"][c.get("ships_tab", 0) if c.get("ships_tab", 0) in (0, 1, 2) else 0]}}

    def do_fill(self, p):
        d = self.job.data
        if p:
            self.cfg.update(ships_search=p.get("search", ""), ships_by=p.get("by") or "shop",
                            ships_tab={"rent": 1, "concept": 2}.get(p.get("page"), 0))
            if "system" in p:
                self.cfg["ships_system"] = p.get("system") or ""
            self.save()
        if not d:
            return self.waiting("ship prices")
        systems = sorted({r["shop"]["system"] for k in d for r in d[k] if r["shop"]["system"]})
        system = self.cfg.get("ships_system", "")
        system = system if system in systems else ""
        words = self.cfg.get("ships_search", "").strip().lower().split()
        by = self.cfg.get("ships_by", "shop")
        tc, nc, ncs = self.concept_table(words)
        tb, nb, gb = self.list(d["buy"], "buy", words, system, by)
        tr, nr, gr = self.list(d["rent"], "rent", words, system, by)
        unit = "shops" if by == "shop" else "ships"
        return {"controls": {"system": options([("", "Any system")] + [(s, s) for s in systems], system)},
                "tables": {"buy": tb, "rent": tr, "concept": tc},
                "labels": {"buy": f"For sale ({nb})", "rent": f"Rentals ({nr})", "concept": f"Concept ships ({nc})"},
                "html": {"concept": self.concept_detail()},
                "text": {"status": f"Concept ships: {nc}, {ncs} on sale now  ·  stage and details from RSI's ship matrix, "
                                   "pledge prices from UEX and RSI's store" if self.cfg.get("ships_tab") == 2 else
                                   f"For sale: {nb} listings in {gb} {unit}  ·  Rentals: {nr} listings in {gr} {unit}  ·  "
                                   "prices from UEX (player-reported, so check the age)"}}

    def concept_table(self, words):
        rows = []
        for i, e in enumerate(self.concept.data or []):
            if words and not matches(words, f"{e['name']} {e['maker']} {e['role']} {e['size']} {e['stage']} {e.get('test', '')}"):
                continue
            stage = e["stage"] if e.get("named") else e["note"] or e["stage"]     # the note is the tooltip there
            maker = e["name"].split()[0] if e["name"] else e["maker"]     # MISC, not Musashi Industrial and...
            r = Row([e["name"] + ("  ★" if e["owned"] else ""), maker, e["role"], e["size"],
                     f"{e['cargo']:,} SCU" if e["cargo"] else "", e["crew"],
                     money_usd(e["price"]) if e["price"] else "", "On sale" if e["on_sale"] else "",
                     "In " + e["test"] if e.get("test") else "", stage], id=i)
            r.key(4, e["cargo"]).key(6, e["price"]).key(7, int(e["on_sale"])).right(4, 6)
            r.tooltip(1, e["maker"] if e["maker"] != maker else "")
            if e["owned"]:
                r.color(0, GREEN).tooltip(0, "You own " + ("one" if e["owned"] == 1 else f"{e['owned']}"))
            if e["on_sale"]:
                r.color(6, GREEN).color(7, GREEN)
            if e["warbond"] and e["warbond"] != e["price"]:
                r.tooltip(6, f"Warbond (new money): {money_usd(e['warbond'])}")
            if e.get("test"):
                r.color(8, GREEN).tooltip(8, f"The {e['test']} build on your PC has its models and sounds; LIVE doesn't")
            if e.get("named"):
                r.color(9, DIM).tooltip(9, e["note"])
            elif not e["in_matrix"]:
                r.color(9, DIM).tooltip(9, "Not in RSI's ship matrix: UEX lists it as a concept")
            rows.append(r)
        t = table(["Ship", "Maker", "Focus", "Size", "Cargo", "Crew", "Pledge", "Store", "Test build", "Stage"], rows,
                  sort=(0, "asc"), stretch=9, empty="No concept ships match.",
                  tips={6: "Price of the standalone ship in RSI's pledge store, in US dollars",
                        7: "On sale in RSI's pledge store now",
                        8: "In a test build of the game on your PC (PTU, EPTU) and not in LIVE: on its way",
                        9: "How far along it is, from RSI's ship matrix"})
        return t, len(rows), sum(1 for e in (self.concept.data or []) if e["on_sale"])

    def concept_detail(self):
        e = next((x for x in self.concept.data or [] if x["id"] == self.picked), None)
        if not e:
            n = len(self.concept.data or [])
            return ("<span class='dim'>Pick a ship to see what's known about it.</span>" if n else
                    "<span class='dim'>Loading concept ships…</span>")
        dims = " × ".join(f"{x:g}" for x in (e["length"], e["beam"], e["height"]) if x)
        facts = [("Maker", e["maker"]), ("Focus", e["role"]), ("Size", e["size"]),
                 ("Length × beam × height", dims + " m" if dims else ""),
                 ("Mass", f"{e['mass']:,} kg" if e["mass"] else ""),
                 ("Crew", e["crew"]), ("Cargo", f"{e['cargo']:,} SCU" if e["cargo"] else ""),
                 ("SCM speed", f"{e['scm']:g} m/s" if e["scm"] else ""),
                 ("Stage", e["stage"] + (f": {e['note']}" if e["note"] else "")),
                 ("Test build", f"In the {e['test']} on your PC, not in LIVE yet" if e.get("test") else ""),
                 ("Matrix updated", e["updated"]),
                 ("Pledge", (money_usd(e["price"]) + (", on sale now" if e["on_sale"] else ", not on sale now")
                             + (f" (warbond {money_usd(e['warbond'])})" if e["warbond"] and e["warbond"] != e["price"] else ""))
                  if e["price"] else ""),
                 ("In your fleet", ("Yes" if e["owned"] == 1 else f"{e['owned']}") if e["owned"] else "")]
        h = f"<span class='big'><b>{_esc(e['name'])}</b></span><br><table>"
        h += "".join(f"<tr><td class='dim'>{k}</td><td>{_esc(str(v))}</td></tr>" for k, v in facts if v)
        h += "</table>"
        if e["description"]:
            h += f"<p>{_esc(e['description'])}</p>"
        if e.get("named"):
            h += ("<p class='dim'>Only its name is known, from the game's own files: RSI's ship matrix, "
                  "its store and UEX don't list it.</p>")
        elif not e["in_matrix"]:
            h += "<p class='dim'>RSI's ship matrix doesn't list it (UEX lists it as a concept), so there's less to show.</p>"
        if e["url"]:
            h += f"<p><a href='{_esc(e['url'])}' target='_blank' rel='noopener'>Its page on robertsspaceindustries.com</a></p>"
        return h

    def do_pick(self, p):
        if p.get("table") != "concept":
            return {}
        try:
            e = (self.concept.data or [])[int(p.get("id"))]
        except (TypeError, ValueError, IndexError):
            return {}
        self.picked = e["id"]
        return {"html": {"concept": self.concept_detail()}}

    def list(self, rows, kind, words, system, by):
        groups = {}
        for r in rows:
            s, shop = r["ship"], r["shop"]
            if system and shop["system"] != system:
                continue
            if words and not matches(words, f"{s['name']} {s['maker']} {s['role']}"):
                continue
            where = " · ".join(x for x in (shop["place"], shop["near"], shop["system"]) if x and x not in shop["name"])
            key = f"{shop['name']}  ({where})" if where else shop["name"]
            if by == "ship":
                key = s["name"]
            groups.setdefault(key, []).append(r)
        out = []
        for key, rs in groups.items():
            cheapest = min(r["price"] for r in rs)
            g = Row([key + (f"  ·  {len(rs)} ship{'s' if len(rs) != 1 else ''}" if by == "shop"
                            else f"  ·  {len(rs)} shop{'s' if len(rs) != 1 else ''}"),
                     "", "", "", "", f"from {money(cheapest)}", ""])
            g.bold(0)
            g.key(5, cheapest).key(0, key.lower()).right(5)
            out.append(g)
            for r in rs:
                s, shop = r["ship"], r["shop"]
                where = " · ".join(x for x in (shop["name"], shop["place"], shop["near"], shop["system"]) if x)
                c = Row([s["name"] if by == "shop" else where, s["maker"], s["role"],
                         f"{s['scu']:,} SCU" if s["scu"] else "", str(s["crew"]), money(r["price"]), age(r["updated"])])
                c.key(3, s["scu"]).key(5, r["price"]).key(6, -r["updated"]).right(3, 5)
                if by == "ship" and r["price"] == cheapest and len(rs) > 1:
                    c.color(5, GREEN)
                if time.time() - r["updated"] > 60 * 86400:
                    c.color(6, AMBER)
                if r.get("note"):       # not from UEX (ships.KNOWN_BUY)
                    c.c[6] = "PTU, " + c.c[6]
                    c.color(6, AMBER).tooltip(6, r["note"])
                g.add(c)
        expand = bool(words) or (by == "ship" and len(groups) <= 20)
        t = table(["Shop / ship", "Maker", "Role", "Cargo", "Crew", "Price" if kind == "buy" else "Per day",
                   "Price seen"], out, sort=(5, "asc"), tree=True, open_all=expand, open_first=0 if expand else 3,
                  tips={5: "Rental for one day; longer rentals cost more"} if kind == "rent" else None,
                  empty="No ships match.")
        return t, sum(len(rs) for rs in groups.values()), len(groups)

    def do_refresh(self, p):
        self.job.start(True)
        self.concept.start(True)
        return {}


def money_usd(v):
    return f"${v:,.0f}" if v == int(v) else f"${v:,.2f}"


class FinderView(View):
    name = "finder"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.job = Job("finder", itemfinder.load)
        self.jobs = [self.job]
        self.shown = []         # item keys, by row id

    @property
    def d(self):
        return self.job.data

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("finder_search", "")},
                "source": options([("", "Any way to get it"), ("shops", "Sold in shops"),
                                   ("market", "On the player market"), ("loot", "Lootable"), ("craft", "Craftable")],
                                  c.get("finder_source", ""))}

    def status_line(self):
        d = self.d
        items = d["items"].values()
        n_shop = sum(1 for e in items if any(r["buy"] > 0 for r in e["shops"]))
        n_bought = sum(1 for e in items if any(r["sell"] > 0 for r in e["shops"]))
        n_mkt = sum(len(e["market"]) for e in items)
        return (f"{len(d['items']):,} items  ·  {n_shop:,} sold in shops, {n_bought:,} bought by shops (UEX)  ·  {n_mkt} player "
                f"market posts (UEX)  ·  {sum(1 for e in items if e['loot'] is not None):,} lootable "
                f"(Star Citizen Wiki)" + ("" if d["loot_known"] else ": couldn't download")
                + (f"  ·  loot spots from patch {d['spots']['version']} (Loot Verse)" if d["spots"]
                   else "  ·  loot spots: couldn't download from Loot Verse")
                + (f"  ·  crafting from patch {d['craft_patch']} (Star Citizen Wiki)" if d["craft_patch"] else ""))

    def system(self):
        return self.cfg.get("finder_system", "")

    def shop_rows(self, e):
        s = self.system()
        return [r for r in e["shops"] if not s or r["shop"]["system"] == s]

    def do_fill(self, p):
        if p:
            for k in ("search", "section", "source", "system"):
                if k in p:
                    self.cfg[f"finder_{k}"] = p.get(k) or ""
            self.save()
        d = self.d
        if not d:
            return self.waiting("item data")
        items = d["items"].values()
        sections = sorted({e["cat"].split(" · ")[0] for e in items if e["cat"]})
        systems = sorted({r["shop"]["system"] for e in items for r in e["shops"] if r["shop"]["system"]})
        sec = self.cfg.get("finder_section", "")
        sec = sec if sec in sections else ""
        if self.cfg.get("finder_system", "") not in systems:
            self.cfg["finder_system"] = ""
        out = {"controls": {"section": options([("", "All categories")] + [(s, s) for s in sections], sec),
                            "system": options([("", "Any system")] + [(s, s) for s in systems], self.system())},
               "text": {"status": self.status_line()}}
        words = self.cfg.get("finder_search", "").strip().lower().split()
        src = self.cfg.get("finder_source", "")
        cols = ["Item", "Category", "Sold at", "Cheapest", "Shops pay", "Players", "Loot", "Craft"]
        tips = {2: "Shops that sell it to you",
                3: "Cheapest price a shop sells it for",
                4: "The most a shop pays you for it. Not for sale there unless Sold at says so",
                5: "Player-to-player posts on UEX's marketplace (last couple of days)",
                6: "Can be found as loot: how many places have a loot spot for it",
                7: "Can be crafted: missions that unlock the blueprint, or default"}
        self.shown = []
        if not words and not sec:
            out["tables"] = {"items": table(cols, [], tips=tips, stretch=0)}
            merge(out, self.clear_detail("Type part of an item's name to see every way to get it: shops, the player "
                                         "market, loot and crafting. All the words must match, in any order: "
                                         "<i>arden helmet</i>, <i>fs-9</i>, <i>medpen</i>."))
            return out
        rows = []
        for k, e in d["items"].items():
            if sec and not e["cat"].startswith(sec):
                continue
            if words and not matches(words, f"{k} {e['cat']}"):
                continue
            shops = self.shop_rows(e)
            craft = e["craft"] and (e["craft"]["missions"] or e["craft"]["default"] or e["craft"].get("events"))
            buys = [r["buy"] for r in shops if r["buy"] > 0]
            pays = [r["sell"] for r in shops if r["sell"] > 0]
            per = " / SCU" if any(r.get("per") for r in shops) else ""
            if src == "shops" and not buys or src == "market" and not e["market"] \
                    or src == "loot" and e["loot"] is None or src == "craft" and not craft:
                continue
            if not (shops or e["market"] or e["loot"] is not None or craft):
                continue
            sells = [r for r in e["market"] if r["op"] == "sell"]
            n_spots = d["spots"]["items"][e["spots"]]["n"] if e["spots"] else 0
            row = Row([e["name"], e["cat"], str(len(buys)) if buys else "",
                       money(min(buys)) + per if buys else "", money(max(pays)) + per if pays else "",
                       str(len(e["market"])) if e["market"] else "",
                       (f"{n_spots} place{'s' if n_spots != 1 else ''}" if n_spots else "yes")
                       if e["loot"] is not None else "",
                       ("default" if e["craft"]["default"] else
                        f"{e['craft']['missions']} mission{'s' if e['craft']['missions'] != 1 else ''}"
                        if e["craft"]["missions"] else "event")
                       if craft else ""], id=len(self.shown))
            self.shown.append(k)
            row.key(2, len(buys)).key(3, min(buys) if buys else 1e15).key(4, max(pays) if pays else 0)
            row.key(5, len(e["market"]))
            row.key(6, n_spots if n_spots else 0.5 if e["loot"] is not None else 0)
            row.right(2, 3, 4, 5)
            if sells:
                row.color(5, BLUE)
            if craft:
                row.color(7, GREEN)
            rows.append(row)
            if len(rows) >= 2000:
                break
        out["tables"] = {"items": table(cols, rows, sort=(0, "asc"), tips=tips, stretch=0)}
        if rows:
            out["select"] = {"items": "first"}       # the page picks its top row, as sorted there
            merge(out, self.clear_detail(""))
        else:
            merge(out, self.clear_detail("<b>Nothing matches.</b> Try fewer or shorter words, All categories, "
                                         "Any way to get it, or Any system."))
        return out

    def clear_detail(self, head):
        t = self.detail_tables([], [], [])
        return {"html": {"head": head, "ways": "", "loot_head": ""}, "tables": t, "show": {"to_craft": False}}

    def detail_tables(self, shops, loot, market):
        return {
            "shops": table(["Shop", "Where", "System", "Sells it for", "Pays you", "Price seen"], shops, sort=(3, "asc"),
                           tips={3: "What the shop sells it for. Blank: it doesn't sell it, it only buys it",
                                 4: "What the shop pays when you sell it there"}, stretch=1),
            "loot": table(["Place", "Where", "System", "Spots", "Chance there", "Per spot", "Found in"], loot,
                          sort=(4, "desc"), stretch=6,
                          tips={3: "Loot spots at the place that can hold this item",
                                4: "Chance at least one of its spots has the item when the loot spawns",
                                5: "Best chance for a single spot or crate"}),
            "market": table(["Player", "Selling / buying", "Price", "Stock", "Where", "Posted"], market,
                            sort=(2, "asc"), stretch=4)}

    def loot_rows(self, e):
        if not e["spots"]:
            return [], 0
        rows, total = lootplaces.rows(self.d["spots"], e["spots"])
        s = self.system()
        return [r for r in rows if not s or r["sys"] in (s, "")], total

    def do_pick(self, p):
        try:
            k = self.shown[int(p.get("id"))]
        except (TypeError, ValueError, IndexError):
            return {}
        d = self.d
        e = d["items"][k]
        self.current = e
        shops = self.shop_rows(e)
        buys = [r["buy"] for r in shops if r["buy"] > 0]
        pays = [r["sell"] for r in shops if r["sell"] > 0]
        per = " per SCU" if any(r.get("per") for r in shops) else ""
        head = (f"<span class='big'><b>{_esc(e['name'])}</b></span>  "
                f"<span class='dim'>{_esc(e['cat'])}</span>")
        ways = []
        paid = (f"{len(pays)} buy it from you, for up to <b class='green'>{money(max(pays))}</b>{per}"
                if pays else "")
        if buys:
            ways.append(f"<b>Shops:</b> {len(buys)} sell it, from <b class='green'>{money(min(buys))}</b>{per}"
                        + (f"; {paid}" if paid else ""))
        elif e["shops"] and not shops:
            ways.append("<b>Shops:</b> none in this system (pick Any system)")
        else:
            # UEX's prices are reported by players: none for an item doesn't prove no shop has it
            ways.append(f"<b>Shops:</b> no shop sells it, but {paid}" if paid else
                        "<b>Shops:</b> none reported on UEX <span class='dim'>(players report shop prices, "
                        "so a shop may still sell it)</span>")
        sells = [r for r in e["market"] if r["op"] == "sell"]
        ways.append(f"<b>Player market:</b> {len(sells)} selling"
                    + (f" from {money(min(r['price'] for r in sells))}" if sells else "")
                    + (f", {len(e['market']) - len(sells)} wanting to buy" if len(e["market"]) > len(sells) else ""))
        loot, n_loot = self.loot_rows(e)
        if e["loot"] is not None:
            best = max(loot, key=lambda r: r["chance"], default=None)
            ways.append("<b>Loot:</b> yes" + (f" ({_esc(e['loot'])})" if e["loot"] else "")
                        + (f", {n_loot} place{'s' if n_loot != 1 else ''}; best <b>{_esc(best['name'])}</b> "
                           f"({pct(best['chance'])} over its {best['spots']} spot{'s' if best['spots'] != 1 else ''})"
                           if best else ", no spots in this system (pick Any system)" if n_loot
                           else " <span class='dim'>(no loot spots known: mission or NPC loot, or not on Loot Verse)</span>"))
        else:
            ways.append("<b>Loot:</b> " + ("not lootable" if d["loot_known"] else "unknown"))
        c = e["craft"]
        src = owned_blueprints.owned()[0].get(owned_blueprints.norm(c["name"])) if c else None
        if src:
            ways.append("<b>Crafting:</b> <span class='green'>you own the blueprint</span> "
                        f"<span class='dim'>({owned_blueprints.where(src)})</span>")
        elif c and c["default"]:
            ways.append("<b>Crafting:</b> everyone has the blueprint from the start")
        elif c and c["missions"]:
            ways.append(f"<b>Crafting:</b> {c['missions']} mission{'s' if c['missions'] != 1 else ''} can unlock "
                        "the blueprint (odds in the Crafting tab)")
        elif c and c.get("events"):
            ways.append("<b>Crafting:</b> blueprint is an event reward: " + _esc("; ".join(c["events"])))
        else:
            ways.append("<b>Crafting:</b> " + ("blueprint not unlockable from missions this patch" if c else "no blueprint"))

        best = min(buys) if buys else None
        srows = []
        for r in shops:
            t = r["shop"]
            where = " · ".join(x for x in (t["place"], t["near"]) if x and x not in t["name"])
            unit = " / SCU" if r.get("per") else ""
            row = Row([t["name"], where, t["system"], money(r["buy"]) + unit if r["buy"] else "",
                       money(r["sell"]) + unit if r["sell"] else "", age(r["updated"])])
            row.key(3, r["buy"] or 1e15).key(4, r["sell"]).key(5, -r["updated"]).right(3, 4)
            if r["buy"] and r["buy"] == best:
                row.color(3, GREEN)
            if not best and r["sell"] == max(pays):
                row.color(4, GREEN)
            if time.time() - r["updated"] > 60 * 86400:
                row.color(5, AMBER)
            srows.append(row)
        lrows = []
        for r in loot:
            row = Row([r["name"], r["where"] or "Space / system-wide" if r["sys"] else r["where"],
                       r["sys"] or "any", f"{r['spots']:,}", pct(r["chance"]), pct(r["best"]), ", ".join(r["kinds"])])
            row.key(3, r["spots"]).key(4, r["chance"]).key(5, r["best"]).right(3, 4, 5)
            if r["sites"] > 1:
                row.tooltip(0, f"{r['sites']} sites with this name")
            if not r["sys"]:
                row.color(0, DIM)
                row.tooltip(0, "Random sites the game doesn't tie to one place")
            if r["chance"] >= 0.5:
                row.color(4, GREEN)
            lrows.append(row)
        mrows = []
        for r in e["market"]:
            op = {"sell": "selling", "buy": "wants to buy", "trade": "trade"}.get(r["op"], r["op"])
            where = " · ".join(x for x in (r["location"], r["system"]) if x)
            row = Row([r["user"], op, f"{r['price']:,.0f} {r['currency'].replace('UEC', 'aUEC')}" if r["price"]
                       else "make an offer", f"{r['stock']:,}" if r["stock"] else "", where, age(r["added"])],
                      id=listing_url(r))
            row.key(2, r["price"]).key(3, r["stock"]).key(5, -r["added"]).right(2, 3)
            if r["op"] == "sell":
                row.color(1, BLUE)
            row.tooltip(0, listing_url(r) + "\nDouble-click to open the post on UEX")
            mrows.append(row)
        return {"html": {"head": head, "ways": "<br>".join(ways),
                         "loot_head": "<b>Where to loot it</b> <span class='dim'>(Loot Verse, from the game files"
                                      + (f"; {len(loot)} of {n_loot} places shown" if n_loot > len(loot) else "")
                                      + "; spawns are random, so it may not be there)</span>"},
                "tables": self.detail_tables(srows, lrows, mrows),
                "show": {"to_craft": bool(c)}, "data": {"craft": c["name"] if c else ""}}

    def do_refresh(self, p):
        self.job.start(True)
        return {}


class CraftingView(View):
    name = "crafting"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.job = Job("crafting", crafting.load)
        self.job.done.append(self.loaded)
        self.jobs = [self.job]
        self.pools = {}
        self.fetching = set()
        self.mission_rows = []
        self.owned = {}             # {normalised name: sources}, read again on every fill
        self.scan_note = ""         # how the last Scan game logs went, for the status line

    @property
    def d(self):
        return self.job.data

    def do_scan(self, p):
        """Scan game logs: read every Game.log / logbackups file again for "Received Blueprint"
        lines. (The old in-game fabricator OCR scan, fabricator_scan, is no longer offered;
        its last result still counts as a source.)"""
        r = owned_blueprints.rescan_logs()
        if r is None:
            self.scan_note = "Game logs: no Star Citizen game folder found"
        else:
            names, new, n_files = r
            self.scan_note = (f"Game logs: read {n_files} log file{'s' if n_files != 1 else ''}, "
                              + (f"{len(new)} new: {', '.join(new[:5])}{'…' if len(new) > 5 else ''}"
                                 if new else "nothing new"))
        return self.do_fill({})

    def loaded(self, d):
        self.pools = (_read(pools_path(d["version"])) or {}).get("data") or {}

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("craft_search", "")}, "unlockable": {"value": c.get("craft_unlockable", True)},
                "legal": {"value": c.get("craft_legal", False)}}

    def chances(self, b):
        out = [self.d["missions"][e["m"]] for e in b["missions"]]
        if self.cfg.get("craft_legal", False):
            out = [m for m in out if not m["illegal"]]
        return out

    def do_fill(self, p):
        if p:
            self.cfg.update(craft_search=p.get("search", ""), craft_unlockable=bool(p.get("unlockable")),
                            craft_legal=bool(p.get("legal")))
            if "category" in p:
                self.cfg["craft_category"] = p.get("category") or ""
            if "owned" in p:
                self.cfg["craft_owned"] = p.get("owned") or ""
            self.save()
        d = self.d
        if not d:
            return self.waiting("blueprint data")
        cats = sorted({b["category"] for b in d["blueprints"].values()})
        cat = self.cfg.get("craft_category", "")
        cat = cat if cat in cats else ""
        n = sum(1 for b in d["blueprints"].values() if b["missions"])
        owned, counts = owned_blueprints.owned()
        self.owned = owned
        found = any(v is not None for v in counts.values())
        mine = {g for g, b in d["blueprints"].items() if owned_blueprints.norm(b["name"]) in owned}
        show = self.cfg.get("craft_owned", "")       # "", "mine" (owned only) or "missing" (not owned yet)
        show = show if show in ("mine", "missing") and found else ""
        scan = fabricator_scan.load()
        label = {owned_blueprints.SMART_CITIZEN: "marked in Smart Citizen", owned_blueprints.GAME_LOGS: "in your game logs",
                 owned_blueprints.FABRICATOR: f"on your fabricator (scanned {scan['scanned'] if scan else '?'})"}
        from_where = ", ".join(f"{n:,} {label[s]}" for s, n in counts.items() if n is not None)
        out = {"controls": {"category": options([("", "All categories")] + [(c, c) for c in cats], cat),
                            "owned": options([("", "Owned or not"),
                                              ("mine", f"Owned only ({len(mine):,})", not found),
                                              ("missing", "Not owned yet", not found)], show)},
               "text": {"status": f"Patch {d['version']}  ·  {len(d['blueprints']):,} blueprints, {n:,} from "
                                  f"{len(d['missions']):,} missions  ·  data from the Star Citizen Wiki  ·  "
                                  + (f"you own {len(mine):,} ({from_where})" if found
                                     else "owned blueprints: no game logs or Smart Citizen found")
                                  + (f"  ·  {self.scan_note}" if self.scan_note else "")}}
        words = self.cfg.get("craft_search", "").strip().lower().split()
        unlockable = self.cfg.get("craft_unlockable", True)
        cur = self.cfg.get("craft_bp")
        rows, hidden, keep, n_owned_hidden = [], [], None, 0
        for guid, b in d["blueprints"].items():
            if words and not matches(words, f"{b['name']} {b['category']}"):
                continue
            if cat and b["category"] != cat:
                continue
            if show == "missing" and guid in mine:
                n_owned_hidden += 1
                continue
            if show == "mine" and guid not in mine:
                continue
            ms = self.chances(b)
            # Owned only shows all you own, even ones no mission gives any more
            ev = b.get("events") or []
            if unlockable and not ms and not ev and show != "mine":
                hidden.append(b)
                continue
            row = Row([b["name"], b["category"], str(len({m["debug"] for m in ms})) if ms else
                       ("default" if b["default"] else "event" if ev else "–"), "✓" if guid in mine else ""], id=guid)
            row.key(2, len(ms)).right(2).key(3, guid in mine)
            if ev:
                row.tooltip(2, "\n".join(ev))
            if not ms and not ev:
                for c in range(3):
                    row.color(c, DIM)
            if guid in mine:            # the whole row green: you have it already
                for c in range(4):
                    row.color(c, GREEN)
                tip = f"You own this blueprint ({owned_blueprints.where(owned[owned_blueprints.norm(b['name'])])})"
                row.tooltip(0, tip)
                row.tooltip(3, tip)
            rows.append(row)
            if guid == cur:
                keep = guid
        out["tables"] = {"bps": table(["Blueprint", "Category", "Missions", "Owned"], rows, sort=(0, "asc"),
                                      selected=keep)}
        if keep:
            merge(out, self.pick(keep))
        elif rows and words:
            out["select"] = {"bps": "first"}
        else:
            if rows:
                msg = f"<b>{len(rows):,} blueprints.</b> Pick one to see which missions can unlock it."
            elif hidden and words:
                defaults = [b["name"] for b in hidden if b["default"]]
                msg = (f"<b>No mission unlocks {'it' if len(hidden) == 1 else 'these'} in this patch.</b> "
                       f"{len(hidden)} blueprint{'s' if len(hidden) != 1 else ''} match"
                       f"{'es' if len(hidden) == 1 else ''}"
                       + (f"; {', '.join(_esc(n) for n in defaults[:3])} "
                          f"{'is a default' if len(defaults) == 1 else 'are defaults'} everyone has from the start"
                          if defaults else "")
                       + ". Untick <i>Only ones missions or events can unlock</i> to see them"
                       + (" (or untick Legal missions only)" if self.cfg.get("craft_legal") else "") + ".")
            elif n_owned_hidden:
                msg = (f"<b>You own {'it' if n_owned_hidden == 1 else f'all {n_owned_hidden} that match'}.</b> "
                       "Pick <i>Owned or not</i> to see them.")
            elif show == "mine" and not mine:
                msg = ("<b>No owned blueprints found yet.</b> VQ picks them up from your game logs as you "
                       "receive them, from Smart Citizen's Blueprints tracker if you mark them there, and from "
                       "your last fabricator scan. Press <i>Scan game logs</i> to read every log again.")
            elif show == "mine":
                msg = "<b>You don't own any that match.</b> Try fewer words, All categories or <i>Owned or not</i>."
            else:
                msg = "<b>No blueprints match.</b> Try fewer words or All categories."
            out["html"] = {"head": msg, "detail": ""}
            out["tables"]["missions"] = self.mission_table([])
        return out

    def do_pick(self, p):
        if p.get("table") == "missions":
            return self.pick_mission(p.get("id"))
        return self.pick(p.get("id"))

    def do_poll(self, p):
        """The page asks again while a blueprint's odds load."""
        return self.pick(self.cfg.get("craft_bp"))

    def pick(self, guid):
        d = self.d
        if not d or guid not in d["blueprints"]:
            return {}
        self.cfg["craft_bp"] = guid
        self.save()
        b = d["blueprints"][guid]
        mins = b["time"] / 60
        when = f"{mins:.0f} min" if mins >= 1 else f"{b['time']} s"
        ev = b.get("events") or []
        how = ("Everyone has this one from the start." if b["default"] else
               "" if b["missions"] else
               "Event reward: " + "; ".join(ev) + ". (Not in the Wiki's mission data.)" if ev else
               "No mission rewards this in this patch.")
        src = self.owned.get(owned_blueprints.norm(b["name"]))
        head = (f"<span class='big{' green' if src else ''}'><b>{_esc(b['name'])}</b></span>  "
                f"<span class='dim'>{_esc(b['category'])}  ·  crafts in {when}</span><br>"
                f"<b>Needs:</b> {_esc('  ·  '.join(b['ingredients'])) or '?'}"
                + (f"<br><span class='green'><b>You own this blueprint</b> ({owned_blueprints.where(src)}).</span>"
                   if src else "")
                + (f"<br><span class='amber'>{how}</span>" if how else ""))
        missing = [m["uuid"] for m in self.chances(b) if m["uuid"] not in self.pools]
        if missing and not self.fetching.issuperset(missing):
            # The odds need each mission's reward pools: fetch the ones not seen yet
            self.fetching.update(missing)
            threading.Thread(target=self.fetch, args=(missing, d["version"]), daemon=True).start()
        out = {"html": {"head": head}, "tables": {"missions": self.mission_table(self.mission_list(guid))},
               "select": {"missions": "first"}}
        if missing:
            out["poll"] = 1500          # ask again shortly: the odds are coming
        return out

    def fetch(self, uuids, version):
        try:
            got = fetch_pools(uuids, version)
        except Exception:
            got = {}
        with self.lock:
            self.pools.update(got)
            # Ones the Wiki didn't give: stop asking, show "?"
            for u in uuids:
                self.pools.setdefault(u, [])
            self.fetching.difference_update(uuids)

    def mission_list(self, guid):
        b = self.d["blueprints"][guid]
        rows = []
        self.mission_rows = []
        for m in self.chances(b):
            pools = self.pools.get(m["uuid"])
            if pools is None:
                chance, size, text = None, 0, "loading…"
            else:
                chance, size = odds(pools, guid)
                text = (f"{chance:.0%}  (guaranteed)" if chance >= 0.999 and size == 1
                        else f"{chance:.0%}  (1 of {size})" if size else "?")
            row = Row([m["title"], m["giver"], m["type"], ", ".join(m["systems"]) or "?",
                       f"{m['pay']:,} aUEC" if m["pay"] else "", m["rank"], text,
                       "once" if m["once"] else "yes", "illegal" if m["illegal"] else "legal"], id=len(self.mission_rows))
            self.mission_rows.append((m, chance, size, pools))
            row.key(4, m["pay"]).key(6, chance if chance is not None else -1).right(4, 6)
            row.tooltip(0, m["debug"])
            if chance is not None and chance >= 0.999:
                row.color(6, GREEN)
            elif chance is None:
                row.color(6, DIM)
            if m["illegal"]:
                row.color(8, RED)
            if m["once"]:
                row.color(7, AMBER)
            rows.append(row)
        return rows

    def mission_table(self, rows):
        return table(["Mission", "Given by", "Type", "System", "Pay", "Rank needed", "Chance", "Repeatable", "Legal"],
                     rows, sort=(6, "desc"),
                     tips={6: "Chance of this blueprint per completion: each reward pool\n"
                              "that pays out gives one of its blueprints."},
                     empty="No mission rewards this blueprint with these filters.")

    def pick_mission(self, i):
        try:
            m, chance, size, pools = self.mission_rows[int(i)]
        except (TypeError, ValueError, IndexError):
            return {"html": {"detail": ""}}
        if chance is None:
            odds_text = "Loading this mission's reward pools from the Wiki…"
        elif chance >= 0.999 and size == 1:
            odds_text = "This blueprint is guaranteed."
        elif not size:
            odds_text = "The Wiki doesn't list this mission's reward pools, so the chance isn't known."
        else:
            odds_text = (f"Each completion gives one blueprint from each reward pool that pays out "
                         f"({len(pools)} pool{'s' if len(pools) != 1 else ''}); this one is in a pool of "
                         f"{size}: {chance:.0%} chance per completion.")
        desc = _esc(m["description"]).replace("\n", "<br>")
        return {"html": {"detail": f"<b>{_esc(m['title'])}</b>  <span class='dim'>({_esc(m['debug'])})</span><br>"
                                   f"{_esc(m['giver'])}  ·  {_esc(m['type'])}  ·  {', '.join(m['systems']) or 'system unknown'}"
                                   f"  ·  {'rank ' + _esc(m['rank']) + '  ·  ' if m['rank'] else ''}"
                                   f"{'can be shared' if m['shared'] else 'solo'}  ·  "
                                   f"{'once only' if m['once'] else 'repeatable'}<br>{odds_text}"
                                   + (f"<br><br><span class='soft'>{desc}</span>" if desc else "")}}

    def do_refresh(self, p):
        self.job.start(True)
        return {}
