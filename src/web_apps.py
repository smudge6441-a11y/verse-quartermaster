"""Trading (Trade routes and Sell my cargo on Careers), for the web page (was trade.Window). It keeps its own settings file and cache,
as the stand-alone app did."""

import cargo
import cargo_run
import extras
import time

import game_live
from game_live import LIVE
import routes
import trade as tr
import tradedata
from crafting import AMBER, DIM, GREEN, RED, _esc
from web_common import Config, Job, Row, View, liveries, merge, options, table


# ---------------------------------------------------------------- trading



def trade_load(force, progress, use_sctt=True):
    return tradedata.Data().load(force=force, progress=progress, use_sctt=use_sctt)


class TradeView(View):
    name = "trade"

    def __init__(self):
        super().__init__(Config(tr.CONFIG))
        self.job = Job("trade", lambda force, progress: trade_load(force, progress, self.cfg.get("use_sctt", True)))
        self.jobs = [self.job]
        self.routes, self.sales = [], []
        self.live_keys = set()   # settings live game data just changed: the page's old values don't win

    @property
    def d(self):
        return self.job.data

    def status(self):
        self.follow_game()
        return super().status()

    def follow_game(self):
        """5.0 telemetry: the ship you board (and its hold), and with Use my balance ticked, your
        aUEC balance as the budget. A ship picked by hand stays until you board another."""
        d, c = self.d, self.cfg
        if not d:
            return
        bump = False
        cls = LIVE.seated()
        if cls != getattr(self, "_seen", None):
            self._seen = cls
            name = cls and LIVE.match({s["name"]: {"name": s["name"], "short": s["name"], "maker": "", "slug": ""}
                                        for s in d.ships})
            s = next((s for s in d.ships if s["name"] == name), None) if name else None
            if s and c.get("ship") != s["name"]:
                c["ship"], c["scu"] = s["name"], s["scu"]
                self.live_keys |= {"scu"}
                bump = True
        if (mt := game_live.cargo_mtime()) != getattr(self, "_cargo_mtime", None):   # cargo bought or sold in game
            self._cargo_mtime = mt
            bump = True
        if c.get("live_budget") and (b := LIVE.balance()) and b != c.get("budget"):
            c["budget"] = b
            self.live_keys |= {"budget"}
            bump = True
        if bump:
            c.save()
            self.extra_ver = getattr(self, "extra_ver", 0) + 1

    def controls(self):
        c = self.cfg
        return {"budget": {"value": c.get("budget", 0)}, "live_budget": {"value": c.get("live_budget", False)},
                "sctt": {"value": c.get("use_sctt", True)},
                "same": {"value": c.get("same_system", True)},
                "loading": options(list(routes.LOADING.items()), c.get("loading", "any")),
                "sort": options(list(routes.SORTS.items()), c.get("sort", "profit")),
                "max_age": options([(d, label) for d, label in tr.AGES], c.get("max_age_days", 7)),
                "illegal": {"value": c.get("illegal", False)}, "volatile": {"value": c.get("volatile", False)},
                "cargo_scu": {"value": c.get("sell_scu", 100)}, "paid": {"value": c.get("sell_paid", 0)},
                "page": {"value": "sell" if c.get("tab", 0) == 1 else "routes"}}

    def here(self):
        return self.stations.get(self.cfg.get("start", "")) or {"name": "", "terminals": []}

    def options(self):
        c = self.cfg
        s = next((s for s in self.d.ships if s["name"] == c.get("ship")), None) or {}
        return routes.Options(scu=int(c.get("scu", 0) or 0), boxes=s.get("boxes") or [], budget=int(c.get("budget", 0) or 0),
                              system=c.get("system", ""), same_system=c.get("same_system", True),
                              start=self.here()["terminals"], loading=c.get("loading", "any"),
                              illegal=c.get("illegal", False), volatile=c.get("volatile", False),
                              max_age_days=float(c.get("max_age_days", 7) or 7), sort=c.get("sort", "profit"))

    def do_fill(self, p):
        c = self.cfg
        changed = (p or {}).get("_changed", "")
        if changed == "sctt":
            c["use_sctt"] = bool(p.get("sctt"))
            c.save()
            self.job.start(False)
            return {"text": {"status": "Loading prices…"}}
        d = self.d
        if not d:
            return {"text": self.waiting("trade data")["text"],
                    "html": {"detail": f"<b>Couldn't download trade data.</b><br>{self.job.err}" if self.job.err else ""}}
        self.stations = d.stations()
        out = {"controls": {}}
        if p:
            if "page" in p:
                c["tab"] = 1 if p.get("page") == "sell" else 0
            live, self.live_keys = (self.live_keys if not changed else set()), set()
            for k, ck in (("budget", "budget"), ("scu", "scu"), ("cargo_scu", "sell_scu"), ("paid", "sell_paid")):
                if k in p and p[k] not in (None, "") and k not in live:
                    c[ck] = max(0, int(float(p[k])))
            for k, ck in (("same", "same_system"), ("illegal", "illegal"), ("volatile", "volatile"),
                          ("live_budget", "live_budget")):
                if k in p:
                    c[ck] = bool(p[k])
            for k, ck in (("loading", "loading"), ("sort", "sort"), ("system", "system"), ("start", "start"),
                          ("cargo", "sell_commodity"), ("held", "held")):
                if k in p and p[k] != "__sep__":
                    c[ck] = p[k] or ""
            if "max_age" in p:
                c["max_age_days"] = float(p["max_age"] or 7)
                if c["max_age_days"].is_integer():
                    c["max_age_days"] = int(c["max_age_days"])
            if changed == "ship" and p.get("ship"):
                s = next((s for s in d.ships if s["name"] == p["ship"]), None)
                if s:
                    c["ship"], c["scu"] = s["name"], s["scu"]
            if changed == "held":
                self.pick_held(c.get("held", ""))
            if changed == "live_budget" and c.get("live_budget") and (b := LIVE.balance()):
                c["budget"] = b
            if changed == "start" and c.get("start") in self.stations:
                # Follow the player into the system they're in
                c["system"] = self.stations[c["start"]]["system"]
            c.save()
        # Older settings saved a terminal id as the start
        if c.get("start", "") in d.terminals:
            c["start"] = next((k for k, st in self.stations.items() if c["start"] in st["terminals"]), "")
        systems = d.systems()
        editions = liveries(s["name"] for s in d.ships)
        if c.get("ship") in editions:
            c["ship"] = editions[c["ship"]]
        ships = [("", "Pick a ship…")] + [(s["name"], f"{s['name']}  ({s['scu']:,} SCU)") for s in d.ships
                                          if s["name"] not in editions]
        starts = [("", "Anywhere")] + [
            (k, f"{st['system']} · {st['name']}" + (f" ({st['near']})" if st["near"] and st["near"] not in st["name"] else ""))
            for k, st in sorted(self.stations.items(), key=lambda kv: (kv[1]["system"], kv[1]["name"]))]
        sold = {pr["commodity"] for pr in d.prices if pr["sell"] > 0}
        cargo = [("", "Pick a commodity…")] + [(cid, cm["name"]) for cid, cm in
                                                sorted(d.commodities.items(), key=lambda kv: kv[1]["name"]) if cid in sold]
        ship = c.get("ship", "") if any(s["name"] == c.get("ship") for s in d.ships) else ""
        out["controls"] = {"ship": options(ships, ship),
                           "scu": {"value": int(c.get("scu", 0) or 0)},
                           "budget": {"value": int(c.get("budget", 0) or 0)},
                           "system": options([("", "Any system")] + [(s, s) for s in systems],
                                             c.get("system", "Stanton") if c.get("system", "Stanton") in systems else ""),
                           "start": options(starts, c.get("start", "") if c.get("start", "") in self.stations else ""),
                           "cargo": options(cargo, c.get("sell_commodity", "") if c.get("sell_commodity") in sold else ""),
                           "cargo_scu": {"value": int(c.get("sell_scu", 100) or 1)},
                           "paid": {"value": int(c.get("sell_paid", 0) or 0)},
                           "held": self.held_options()}
        if "system" not in c:
            c["system"] = "Stanton" if "Stanton" in systems else ""
        if changed not in ("cargo", "cargo_scu", "paid", "page"):
            merge(out, self.fill_routes())
        merge(out, self.fill_sell())
        merge(out, self.show_run())
        out.setdefault("html", {})["price_check"] = self.price_check()
        return out

    # cargo you hold: the app's record (from Game.log) of what you've bought in game and not sold yet

    def held_options(self):
        lots = game_live.cargo_lots()
        pairs = [("", f"Cargo you're holding ({len(lots)})…" if lots else "No cargo held (recorded from the game log)")]
        for l in lots:
            when = l.get("bought", "")[:10]
            pairs.append((l["key"], f"{l['channel']} · {l['scu']:,.0f} SCU {l.get('name') or 'unknown cargo'}"
                                    + (f" · at {l['where']}" if l.get("where") else "")
                                    + (f" · paid {l['unit']:,.0f}/SCU" if l.get("unit") else "") + (f" · {when}" if when else "")))
        held = self.cfg.get("held", "")
        return options(pairs, held if any(k == held for k, _ in pairs) else "")

    def pick_held(self, key):
        """Fill Sell my cargo from a lot: what it is, how much, what you paid, and I'm at = where it's kept."""
        lot = next((l for l in game_live.cargo_lots() if l["key"] == key), None)
        if not lot:
            return
        c = self.cfg
        if str(lot.get("commodity_id", "")) in self.d.commodities:
            c["sell_commodity"] = str(lot["commodity_id"])
        c["sell_scu"] = max(1, round(lot["scu"]))
        c["sell_paid"] = round(lot.get("unit") or 0)
        where = (lot.get("where") or "").lower()
        st = next((k for k, st in self.stations.items() if where and (st["name"].lower() == where or where in st["name"].lower())), None)
        if st:
            c["start"], c["system"] = st, self.stations[st]["system"]

    def price_check(self):
        """Your own trades (the app's record from Game.log: the price the game actually charged or paid)
        against the UEX price this tab uses at that terminal: is our data right where you trade?"""
        trades = game_live.cargo_trades()
        if not trades or not self.d:
            return ""
        lines = []
        for t in trades:
            what = t.get("name") or "unknown cargo"
            verb = "Bought" if t["side"] == "buy" else "Sold"
            head = (f"<b>{verb}</b> {t['scu']:,.0f} SCU {_esc(what)} at {_esc(t.get('where') or '?')} for "
                    f"<b>{t['unit']:,.2f}</b>/SCU <span class='dim'>({t['channel']}, {t['time'][:16].replace('T', ' ')})</span>")
            where = (t.get("where") or "").lower()
            st = next((st for st in self.stations.values() if where and (st["name"].lower() == where
                                                                        or where in st["name"].lower())), None)
            cid = str(t.get("commodity_id", ""))
            side = "buy" if t["side"] == "buy" else "sell"
            rows = [p for p in self.d.prices if st and p["terminal"] in st["terminals"] and p["commodity"] == cid and p[side] > 0]
            if not cid or cid not in self.d.commodities:
                verdict = "<span class='dim'>can't check: the commodity isn't named yet</span>"
            elif not st:
                verdict = "<span class='dim'>can't check: not a trading place we know</span>"
            elif not rows:
                verdict = f"<span class='{AMBER}'>UEX has no {side} price for it here</span>"
            else:
                r = min(rows, key=lambda r: abs(r[side] - t["unit"]))
                off = (r[side] - t["unit"]) / t["unit"]
                colour = GREEN if abs(off) <= 0.03 else AMBER if abs(off) <= 0.15 else RED
                shown = f"{r[side]:,.2f}" if r[side] < 100 else f"{r[side]:,.0f}"
                verdict = (f"{r['source']} <b>{shown}</b> ({tr.age(r['updated'])}) "
                           + (f"<span class='{colour}'>✓</span>" if abs(off) <= 0.03 else
                              f"<span class='{colour}'>UEX {abs(off):.0%} {'higher' if off > 0 else 'lower'}</span>"))
            lines.append(f"{head} · {verdict}")
        return ("<b>Your trades vs UEX</b> <span class='dim'>(the price the game actually charged or paid, "
                "from the game log; UEX prices are mostly LIVE)</span><br>" + "<br>".join(lines))

    def do_held_remove(self, p):
        """Take the picked lot off the record (lost, or sold where the game didn't log it)."""
        key = (p or {}).get("held") or self.cfg.get("held", "")
        if key and game_live.remove_cargo(key):
            self.cfg["held"] = ""
            self.cfg.save()
        return self.do_fill(None)

    def fill_routes(self):
        o = self.options()
        self.routes, self.shown_route = routes.find(self.d, o) if o.scu else [], None
        cols = ["Commodity", "Buy at", "Sell at", "SCU", "Buy", "Sell", "Margin", "Investment", "Profit", "Distance",
                "Profit / Gm", "Loading", "Prices", "Then carry"]
        tips = {3: "SCU to buy: cargo hold, budget, stock at the seller and\n"
                   "demand at the buyer, whichever is lowest (hover a row to see which).",
                6: "Profit per SCU", 12: "Age of the older of the two prices",
                13: "Best trip starting where you sell, so you don't fly back empty"}
        if not o.scu:
            return {"tables": {"routes": table(cols, [], tips=tips, sortable=False)},
                    "html": {"detail": "Pick your ship (or type a cargo size) to see trade routes."}}
        if not self.routes:
            return {"tables": {"routes": table(cols, [], tips=tips, sortable=False)}, "html": {"detail": self.why_nothing(o)}}
        rows = []
        for i, r in enumerate(self.routes):
            then = (f"{r.then.commodity['name']} → {r.then.dest['name']}  (+{tr.money(r.then.profit)})"
                    if r.then else "nothing worth carrying")
            row = Row([r.commodity["name"], tr.where(r.origin), tr.where(r.dest), f"{r.scu:,}",
                       f"{r.buy['buy']:,.0f}", f"{r.sell['sell']:,.0f}", f"{r.per_scu:,.0f}",
                       tr.money(r.investment), tr.money(r.profit), tr.gm(r.distance),
                       f"{r.per_gm:,.0f}" if r.per_gm is not None else "?",
                       f"{tr.loading(r.origin)} → {tr.loading(r.dest)}", tr.age(r.oldest), then], id=i)
            row.right(3, 4, 5, 6, 7, 8, 9, 10)
            row.bold(8)
            row.color(8, GREEN)
            if r.limited_by != "cargo":
                row.color(3, AMBER)
                row.tooltip(3, f"Limited by {r.limited_by}: {self.limit_text(r)}")
            if time.time() - r.oldest > 3 * 86400:
                row.color(12, AMBER)
            if r.commodity["illegal"] or r.commodity["volatile"]:
                row.color(0, RED)
                row.tooltip(0, ", ".join(x for x, on in (("illegal", r.commodity["illegal"]),
                                                         ("volatile", r.commodity["volatile"])) if on))
            if not r.then:
                row.color(13, DIM)
            rows.append(row)
        out = {"tables": {"routes": table(cols, rows, tips=tips, sortable=False, stretch=13)}}
        return merge(out, self.show_route(0))

    def why_nothing(self, o):
        msg = "<b>No profitable trips with these settings.</b>"
        st = self.here()
        if not st["terminals"]:
            return msg + "<br>Try another system, older prices, or Stay in one system off."
        terms = [self.d.terminals[t] for t in st["terminals"]]
        rows = [p for p in self.d.prices if p["terminal"] in st["terminals"]]
        sells_here = sorted({self.d.commodities[p["commodity"]]["name"] for p in rows if p["buy"] > 0})
        buys_here = sorted({self.d.commodities[p["commodity"]]["name"] for p in rows if p["sell"] > 0})
        if not sells_here:
            msg += f"<br>Nobody has reported anything for sale at {st['name']}."
            if buys_here:
                msg += (f" It buys {', '.join(buys_here[:12])}{'…' if len(buys_here) > 12 else ''}: "
                        "set I'm at to Anywhere to find where to pick those up.")
            return msg
        if o.loading != "any" and not any(t["auto_load"] for t in terms):
            return msg + f"<br>{st['name']} has no auto-loading: set Loading to <i>Any loading</i>."
        return (msg + f"<br>{st['name']} sells {', '.join(sells_here)}, but nowhere in reach pays more "
                f"with these filters. Try older prices, Stay in one system off, or illegal/volatile goods.")

    def limit_text(self, r):
        return {"budget": f"{tr.money(int(self.cfg.get('budget', 0)))} buys {r.scu:,} SCU",
                "stock": f"the seller only has {r.buy['stock']:,} SCU",
                "demand": f"the buyer only wants {r.sell['demand']:,} SCU"}.get(r.limited_by, "")

    def do_pick(self, p):
        try:
            i = int(p.get("id"))
        except (TypeError, ValueError):
            return {}
        return self.show_sale(i) if p.get("table") == "sell" else self.show_route(i)

    # the run you're flying: its stops go to the Stream Deck's CARGO ROUTE key and the data screen

    def show_run(self, note=""):
        r = cargo_run.current()
        text = note
        if r:
            text = (f"Flying: {r['scu']:,} SCU of {r['commodity']}, {r['buy']} → {r['sell']}. Next: "
                    + (f"buy it at {r['buy']}" if r["next"] == "buy" else f"sell it at {r['sell']}")
                    + (". Press CARGO ROUTE on the Stream Deck in the game to set the route." if extras.on() else "."))
            unknown = [p for p in (r["buy"], r["sell"]) if not cargo_run.hcs_name(p)]
            if unknown and extras.on():
                text += f" HCS doesn't know {' or '.join(unknown)}: set that one on the star map yourself."
        return {"text": {"run": text}, "show": {"run_stop": bool(r)}}

    def do_fly(self, p):
        i = getattr(self, "shown_route", None)
        if i is None or not 0 <= i < len(self.routes):
            return self.show_run("Pick a trade route first.")
        cargo_run.choose(self.routes[i])
        return self.show_run()

    def do_fly_stop(self, p):
        cargo_run.clear()
        return self.show_run()

    def show_route(self, i):
        if not 0 <= i < len(self.routes):
            return {}
        r = self.routes[i]
        self.shown_route = i

        def fit(r):
            line = cargo.fit_line(self.cfg.get("ship", ""), r.scu, r.origin["max_box"])
            return f"&nbsp;&nbsp;&nbsp;<span class='dim'>{line}</span><br>" if line else ""

        def leg(r, n):
            src = lambda p: f"{p['source']}, {tr.age(p['updated'])}"
            limit = f" <span class='amber'>(limited by {self.limit_text(r)})</span>" if r.limited_by != "cargo" else ""
            boxes = f", boxes up to {r.origin['max_box']} SCU" if r.origin["max_box"] else ""
            return (f"<b>{n}. At {tr.where(r.origin)}</b> buy <b>{r.scu:,} SCU of {r.commodity['name']}</b>"
                    f" at {r.buy['buy']:,.0f}/SCU = {tr.money(r.investment)}{limit}"
                    f" <span class='dim'>({tr.loading(r.origin)}{boxes}; price from {src(r.buy)})</span><br>"
                    f"{fit(r)}"
                    f"&nbsp;&nbsp;&nbsp;Fly {tr.gm(r.distance)} to <b>{tr.where(r.dest)}</b> and sell at "
                    f"{r.sell['sell']:,.0f}/SCU = {tr.money(r.scu * r.sell['sell'])}"
                    f" <span class='dim'>({tr.loading(r.dest)}; price from {src(r.sell)})</span><br>"
                    f"&nbsp;&nbsp;&nbsp;Profit <b class='green'>{tr.money(r.profit)}</b> ({r.roi:.0%} return)")
        text = leg(r, 1)
        if r.then:
            text += "<br><br>" + leg(r.then, 2)
            text += (f"<br><br>Both legs: <b class='green'>{tr.money(r.profit + r.then.profit)}</b>"
                     + (f" over {r.distance + r.then.distance:,.0f} Gm" if r.distance is not None
                        and r.then.distance is not None else ""))
        text += ("<br><br><span class='dim'>Prices are player reports: stock and prices change as "
                 "people trade, so check the terminal before you buy.</span>")
        return {"html": {"detail": text}, "select": {"routes": i}}

    def fill_sell(self):
        c = self.cfg
        cid, scu, paid = c.get("sell_commodity", ""), int(c.get("sell_scu", 100) or 1), int(c.get("sell_paid", 0) or 0)
        cols = ["Sell at", "Price / SCU", "They take", "Value", "Profit", "Distance", "Loading", "Price", "Then carry"]
        tips = {2: "SCU they'll buy: what you carry, or less if the\nterminal's reported demand is lower.",
                5: "From the station picked in I'm at", 8: "Best trip starting where you sell, so you don't fly on empty"}
        self.sales = []
        if not cid or cid not in self.d.commodities:
            return {"tables": {"sell": table(cols, [], tips=tips, sortable=False)},
                    "html": {"sell_detail": "Pick what you're carrying to see where it sells for the most."}}
        self.sales = routes.sell(self.d, self.options(), cid, scu)
        if not self.sales:
            return {"tables": {"sell": table(cols, [], tips=tips, sortable=False)},
                    "html": {"sell_detail": "<b>Nowhere buys it with these settings.</b><br>"
                                            "Try older prices, Stay in one system off, or Any loading."}}
        best = self.sales[0].value
        rows = []
        for i, s in enumerate(self.sales):
            then = (f"{s.then.commodity['name']} → {s.then.dest['name']}  (+{tr.money(s.then.profit)})"
                    if s.then else "nothing worth carrying")
            row = Row([tr.where(s.dest), f"{s.row['sell']:,.0f}", f"{s.scu:,}", tr.money(s.value),
                       tr.money(s.value - s.scu * paid) if paid else "",
                       tr.gm(s.distance) if self.here()["terminals"] else "",
                       tr.loading(s.dest), tr.age(s.row["updated"]), then], id=i)
            row.right(1, 2, 3, 4, 5)
            row.bold(3)
            if s.value == best:
                row.color(3, GREEN)
            if s.scu < scu:
                row.color(2, AMBER)
                row.tooltip(2, f"Reported demand is only {s.row['demand']:,} SCU")
            if paid and s.value < s.scu * paid:
                row.color(4, RED)
            if time.time() - s.row["updated"] > 3 * 86400:
                row.color(7, AMBER)
            if not s.then:
                row.color(8, DIM)
            rows.append(row)
        return merge({"tables": {"sell": table(cols, rows, tips=tips, sortable=False, stretch=8)}}, self.show_sale(0))

    def show_sale(self, i):
        if not 0 <= i < len(self.sales):
            return {}
        s = self.sales[i]
        c = self.cfg
        name = self.d.commodities[c["sell_commodity"]]["name"]
        paid, carried = int(c.get("sell_paid", 0) or 0), int(c.get("sell_scu", 100) or 1)
        st = self.here()
        fly = f"Fly {tr.gm(s.distance)} from {st['name']} to" if st["terminals"] else "Take it to"
        text = (f"<b>{fly} {tr.where(s.dest)}</b> and sell <b>{s.scu:,} SCU of {name}</b> at "
                f"{s.row['sell']:,.0f}/SCU = <b class='green'>{tr.money(s.value)}</b>"
                f" <span class='dim'>({tr.loading(s.dest)}; price from {s.row['source']}, {tr.age(s.row['updated'])})</span>")
        if paid:
            text += f"<br>Profit on what you paid: <b>{tr.money(s.value - s.scu * paid)}</b>"
        if s.scu < carried:
            text += (f"<br><span class='amber'>They only want {s.row['demand']:,} SCU: sell the other "
                     f"{carried - s.scu:,} SCU at the next place down the list.</span>")
        if s.then:
            r = s.then
            text += (f"<br><br><b>Then at {tr.where(r.origin)}</b> buy <b>{r.scu:,} SCU of {r.commodity['name']}</b> "
                     f"at {r.buy['buy']:,.0f}/SCU, fly {tr.gm(r.distance)} to <b>{tr.where(r.dest)}</b> and sell at "
                     f"{r.sell['sell']:,.0f}/SCU: profit <b class='green'>{tr.money(r.profit)}</b>")
        text += "<br><br><span class='dim'>Prices are player reports: check the terminal before you fly there.</span>"
        return {"html": {"sell_detail": text}, "select": {"sell": i}}

    def do_refresh(self, p):
        self.job.start(True)
        return {}
