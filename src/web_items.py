"""Ship sales, Item finder and Crafting tabs, for the web page (were ships.ShipsTab,
itemfinder.ItemFinderTab and crafting.CraftingTab)."""

import threading
import time

import crafting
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
        self.jobs = [self.job]

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("ships_search", "")},
                "by": options([("shop", "Shop"), ("ship", "Ship")], c.get("ships_by", "shop")),
                "page": {"value": "rent" if c.get("ships_tab") == 1 else "buy"}}

    def do_fill(self, p):
        d = self.job.data
        if p:
            self.cfg.update(ships_search=p.get("search", ""), ships_by=p.get("by") or "shop",
                            ships_tab=1 if p.get("page") == "rent" else 0)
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
        tb, nb, gb = self.list(d["buy"], "buy", words, system, by)
        tr, nr, gr = self.list(d["rent"], "rent", words, system, by)
        return {"controls": {"system": options([("", "Any system")] + [(s, s) for s in systems], system)},
                "tables": {"buy": tb, "rent": tr},
                "labels": {"buy": f"For sale ({nb})", "rent": f"Rentals ({nr})"}}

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
        return {}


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
                            "system": options([("", "Any system")] + [(s, s) for s in systems], self.system())}}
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
        src = owned_blueprints.owned(self.cfg.get("craft_mine") or ())[0].get(owned_blueprints.norm(c["name"])) if c else None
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


BOX, TICK = "☐", "☑"          # the Crafting page's Owned column (app.js knows them too)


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
        lines."""
        r = owned_blueprints.rescan_logs()
        if r is None:
            self.scan_note = "Game logs: no Star Citizen game folder found"
        else:
            names, new, n_files = r
            self.scan_note = (f"Game logs: read {n_files} log file{'s' if n_files != 1 else ''}, "
                              + (f"{len(new)} new: {', '.join(new[:5])}{'…' if len(new) > 5 else ''}"
                                 if new else "nothing new"))
        return self.do_fill({})

    def do_own(self, p):
        """Tick a blueprint as yours, or take the tick off. Kept with the settings, by name."""
        b = ((self.d or {}).get("blueprints") or {}).get(p.get("id") or self.cfg.get("craft_bp"))
        if b:
            n = owned_blueprints.norm(b["name"])
            names = [x for x in self.cfg.get("craft_mine") or [] if owned_blueprints.norm(x) != n]
            self.cfg["craft_mine"] = sorted(names + ([b["name"]] if p.get("on") else []), key=str.lower)
            self.save()
        return self.do_fill({})

    def do_want(self, p):
        """Show a blueprint on the data screen's Blueprints page, or take it off. Four at most: the oldest makes way."""
        b = ((self.d or {}).get("blueprints") or {}).get(p.get("id") or self.cfg.get("craft_bp"))
        if b:
            want = [n for n in self.cfg.get("craft_want") or [] if n != b["name"]]
            self.cfg["craft_want"] = (want + ([b["name"]] if p.get("on") else []))[-4:]
            self.save()
        return self.pick(self.cfg.get("craft_bp"))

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
        owned = owned_blueprints.owned(self.cfg.get("craft_mine") or ())[0]
        self.owned = owned
        mine = {g for g, b in d["blueprints"].items() if owned_blueprints.norm(b["name"]) in owned}
        show = self.cfg.get("craft_owned", "")       # "", "mine" (owned only) or "missing" (not owned yet)
        show = show if show in ("mine", "missing") else ""
        out = {"controls": {"category": options([("", "All categories")] + [(c, c) for c in cats], cat),
                            "owned": options([("", "Owned or not"),
                                              ("mine", f"Owned only ({len(mine):,})"),
                                              ("missing", "Not owned yet")], show)},
               "text": {"status": self.scan_note}, "show": {"own": False}}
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
                       ("default" if b["default"] else "event" if ev else "–"), self.mark(b)], id=guid)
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
                row.tooltip(3, tip + (". Click to take your tick off" if self.mark(b) == TICK else ""))
            else:
                row.tooltip(3, "Click if you own this blueprint")
            rows.append(row)
            if guid == cur:
                keep = guid
        out["tables"] = {"bps": table(["Blueprint", "Category", "Missions", "Owned"], rows, sort=(0, "asc"),
                                      selected=keep, tips={3: "☑ ticked by you, ✓ seen in your game logs or Smart Citizen.\n"
                                                              "Click a box (or press Space) to tick one you own."})}
        out["tables"]["bps"]["tick"] = 3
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
                       "receive them, and from Smart Citizen's Blueprints tracker if you mark them there. "
                       "To tick the ones you own yourself, change <i>Owned only</i> above to <i>Not owned yet</i>.")
            elif show == "mine":
                msg = "<b>You don't own any that match.</b> Try fewer words, All categories or <i>Owned or not</i>."
            else:
                msg = "<b>No blueprints match.</b> Try fewer words or All categories."
            out["html"] = {"head": msg, "detail": ""}
            out["tables"]["missions"] = self.mission_table([])
        return out

    def mark(self, b):
        """The Owned column: ✓ from the logs or Smart Citizen, ☑ only ticked here, ☐ not owned."""
        src = self.owned.get(owned_blueprints.norm(b["name"]))
        return BOX if not src else TICK if src == {owned_blueprints.TICKED} else "✓"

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
                + (f"<br><b>Dismantles into:</b> {_esc(gives(b['returns']))}" if b["returns"] else "")
                + (f"<br><span class='green'><b>You own this blueprint</b> ({owned_blueprints.where(src)}).</span>"
                   if src else "")
                + (f"<br><span class='amber'>{_esc(how)}</span>" if how else ""))
        missing = [m["uuid"] for m in self.chances(b) if m["uuid"] not in self.pools]
        if missing and not self.fetching.issuperset(missing):
            # The odds need each mission's reward pools: fetch the ones not seen yet
            self.fetching.update(missing)
            threading.Thread(target=self.fetch, args=(missing, d["version"]), daemon=True).start()
        out = {"html": {"head": head}, "tables": {"missions": self.mission_table(self.mission_list(guid))},
               "select": {"missions": "first"},
               # nothing to tick when the logs or Smart Citizen already say so
               "show": {"own": self.mark(b) != "✓", "want": bool(b["ingredients"])}, "data": {"own": self.mark(b) == TICK, "want": b["name"] in (self.cfg.get("craft_want") or [])},
               "labels": {"own": "I don't own this" if self.mark(b) == TICK else "I own this",
                          "want": "Take off data screen" if b["name"] in (self.cfg.get("craft_want") or []) else "Show on data screen"}}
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
                                   f"{_esc(m['giver'])}  ·  {_esc(m['type'])}  ·  {_esc(', '.join(m['systems'])) or 'system unknown'}"
                                   f"  ·  {'rank ' + _esc(m['rank']) + '  ·  ' if m['rank'] else ''}"
                                   f"{'can be shared' if m['shared'] else 'solo'}  ·  "
                                   f"{'once only' if m['once'] else 'repeatable'}<br>{odds_text}"
                                   + (f"<br><br><span class='soft'>{desc}</span>" if desc else "")}}

    def do_refresh(self, p):
        self.job.start(True)
        return {}


def scu(n):
    return f"{n:,.4f}".rstrip("0").rstrip(".") + " SCU"


def gives(returns):
    return "  ·  ".join(f"{scu(n)} {m}" for m, n in returns)


class DismantleView(View):
    """What items break down into: pick a metal for the items that give it, or search for an item. The
    amounts come with the blueprints (crafting.load), the prices from the Item finder's shops."""
    name = "dismantle"

    def __init__(self, cfg, crafting_view, finder):
        super().__init__(cfg)
        self.crafting, self.finder = crafting_view, finder
        self.jobs = [crafting_view.job]
        self.shown = []             # blueprints, by row id
        self.cheapest = {}          # item key -> (price, shop), from the Item finder's data
        self._prices_ver = None

    @property
    def d(self):
        return self.crafting.job.data

    @property
    def extra_ver(self):
        return self.finder.job.ver      # its prices fill the Cheapest column when they come in

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("dis_search", "")}, "sold": {"value": c.get("dis_sold", False)}}

    def prices(self):
        job = self.finder.job
        if self._prices_ver != job.ver and job.data:
            self.cheapest = {}
            for k, e in job.data["items"].items():
                buys = [r for r in e["shops"] if r["buy"] > 0]
                if buys:
                    r = min(buys, key=lambda r: r["buy"])
                    self.cheapest[k] = (r["buy"], r["shop"])
            self._prices_ver = job.ver
        return self.cheapest

    def items(self):
        """Every item that can be dismantled, once: several blueprints can make the same item."""
        out = {}
        for b in self.d["blueprints"].values():
            if b["returns"]:
                out.setdefault((b["name"], str(b["returns"])), b)
        return list(out.values())

    def do_fill(self, p):
        if p:
            self.cfg.update(dis_search=p.get("search", ""), dis_sold=bool(p.get("sold")))
            self.save()
        if not self.d:
            return self.waiting("blueprint data")
        prices, only_sold = self.prices(), self.cfg.get("dis_sold", False)
        items = [b for b in self.items() if not only_sold or itemfinder.key(b["name"]) in prices]
        metals = {}
        for b in items:
            for m, n in b["returns"]:
                metals.setdefault(m, []).append(n)
        words = self.cfg.get("dis_search", "").strip().lower().split()
        found = [m for m in metals if words and matches(words, m)]
        metal = self.cfg.get("dis_metal", "")
        if p.get("_changed") == "search" and words:
            # a metal's name picks it; anything else is an item, looked for in all the metals
            metal = max(found, key=lambda m: len(metals[m])) if found else ""
        if metal not in metals or (found and metal and metal not in found):
            metal = ""
        self.cfg["dis_metal"] = metal
        rows = [Row(["All metals", f"{len(items):,}", ""], id="").key(0, " ").key(2, 1e15).right(1, 2)]
        for m, ns in metals.items():
            if not found or m in found:
                row = Row([m, f"{len(ns):,}", scu(max(ns))], id=m)
                rows.append(row.key(0, m).key(1, len(ns)).key(2, max(ns)).right(1, 2))
        out_rows, self.shown = [], []
        for b in items:
            if metal and not any(m == metal for m, n in b["returns"]):
                continue
            if words and not found and not matches(words, f"{b['name']} {b['category']}"):
                continue
            if found and not metal and not any(m in found for m, n in b["returns"]):
                continue
            price = prices.get(itemfinder.key(b["name"]))
            n = next((n for m, n in b["returns"] if m == metal), None) if metal else sum(n for m, n in b["returns"])
            rest = [r for r in b["returns"] if r[0] != metal]
            row = Row([b["name"], b["category"], scu(n), gives(rest), f"{price[0]:,.0f}" if price else "",
                       f"{price[0] / n:,.0f}" if price else ""], id=len(self.shown))
            row.key(2, n).key(4, price[0] if price else 1e15).key(5, price[0] / n if price else 1e15).right(2, 4, 5)
            self.shown.append(b)
            out_rows.append(row)
        cols = ["Item", "Category", metal or "Total", "Also gives" if metal else "Gives", "Cheapest", "Per SCU"]
        tips = {2: "What one item gives back", 4: "Cheapest price a shop sells the item for, in aUEC",
                5: "What a SCU costs if you buy the item to dismantle it, in aUEC"}
        patch = self.d["version"].split("-")[0]
        out = {"tables": {"metals": table(["Ore / metal", "Items", "Most from one"], rows, sort=(0, "asc"), selected=metal),
                          "items": table(cols, out_rows, sort=(2, "desc"), tips=tips,
                                         empty="No item breaks down into that. Try fewer words, or untick Sold in shops only.")},
               "text": {"status": f"Amounts are from the Star Citizen Wiki's {patch} game files; "
                                  "a newer patch can give different amounts." if patch else ""},
               "html": {"head": ""}}
        if out_rows:
            out["select"] = {"items": "first"}
        return out

    def do_pick(self, p):
        if p.get("table") == "metals":
            self.cfg["dis_metal"] = p.get("id") or ""
            self.save()
            return self.do_fill({})
        try:
            b = self.shown[int(p.get("id"))]
        except (TypeError, ValueError, IndexError):
            return {"html": {"head": ""}}
        price = self.prices().get(itemfinder.key(b["name"]))
        where = ""
        if price:
            shop = price[1]
            where = (f"<br><b>Cheapest:</b> {price[0]:,.0f} aUEC at {_esc(shop.get('name') or '?')}"
                     + (f", {_esc(shop['system'])}" if shop.get("system") else ""))
        return {"html": {"head": f"<span class='big'><b>{_esc(b['name'])}</b></span>  <span class='dim'>{_esc(b['category'])}</span><br>"
                                 f"<b>Dismantles into:</b> {_esc(gives(b['returns']))}<br>"
                                 f"<b>Crafting it needs:</b> {_esc('  ·  '.join(b['ingredients'])) or '?'}{where}"},
                "data": {"craft": b["name"], "o_item": b["name"]}}

    def do_refresh(self, p):
        self.crafting.job.start(True)
        return {}
