"""Trading (Trade routes and Sell my cargo on Careers), for the web page (was trade.Window). It keeps its own settings file and cache,
as the stand-alone app did."""

import cargo
import cargo_run
import extras
import os
import subprocess
import threading
import time

import game_live
from game_live import LIVE
import routes
import sightings
import stock
import trade as tr
import tradedata
import uex_report as uex
from crafting import AMBER, DIM, GREEN, RED, _esc
from fleet import load_modules
from ship_modules import SHIPS, with_module
from web_common import Config, Job, Row, View, liveries, merge, options, table


# ---------------------------------------------------------------- trading

HERE = "__here__"        # I'm at: Where I am now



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

    def ships(self):
        """UEX's ships, with the cargo your modules give (the Galaxy's)."""
        owned = load_modules()
        return [with_module(s, owned) for s in self.d.ships]

    def own_cargo(self):
        """An old cargo number for a ship whose module decides it (UEX's 468 for the Galaxy) becomes the worked out
        one: it may be in the settings, or in the box of a page that was open before. True if it changed."""
        c = self.cfg
        raw = next((s for s in self.d.ships if s["name"] == c.get("ship")), None)
        if not raw or c.get("scu") not in SHIPS.get(raw["name"], {}).get("was", ()):
            return False
        old, c["scu"] = c["scu"], with_module(raw, load_modules())["scu"]
        return c["scu"] != old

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
            s = next((s for s in self.ships() if s["name"] == name), None) if name else None
            if s and c.get("ship") != s["name"]:
                c["ship"], c["scu"] = s["name"], s["scu"]
                self.live_keys |= {"scu"}
                bump = True
        if self.own_cargo():
            self.live_keys |= {"scu"}
            bump = True
        if (mt := game_live.cargo_mtime()) != getattr(self, "_cargo_mtime", None):   # cargo bought or sold in game
            self._cargo_mtime = mt
            bump = True
        if c.get("live_budget") and (b := LIVE.balance()) and b != c.get("budget"):
            c["budget"] = b
            self.live_keys |= {"budget"}
            bump = True
        if (mt := sightings.mtime()) != getattr(self, "_seen_mtime", None):     # a terminal read from a screenshot
            self._seen_mtime = mt
            bump = True
        if c.get("start") == HERE and getattr(self, "stations", None) and (at := self.station_now()) != getattr(self, "_at", ""):
            self._at = at
            if at:
                c["system"] = self.stations[at]["system"]
            bump = True
        if bump:
            c.save()
            self.extra_ver = getattr(self, "extra_ver", 0) + 1

    def controls(self):
        c = self.cfg
        return {"budget": {"value": c.get("budget", 0)}, "live_budget": {"value": c.get("live_budget", False)},
                "sctt": {"value": c.get("use_sctt", True)},
                "same": {"value": c.get("same_system", True)}, "stocked": {"value": c.get("stocked", True)},
                "careful": {"value": c.get("careful", True)},
                "loading": options(list(routes.LOADING.items()), c.get("loading", "any")),
                "sort": options(list(routes.SORTS.items()), c.get("sort", "profit")),
                "max_age": options([(d, label) for d, label in tr.AGES], c.get("max_age_days", 7)),
                "illegal": {"value": c.get("illegal", False)}, "volatile": {"value": c.get("volatile", False)},
                "cargo_scu": {"value": c.get("sell_scu", 100)}, "paid": {"value": c.get("sell_paid", 0)},
                "page": {"value": "sell" if c.get("tab", 0) == 1 else "routes"}}

    def here(self):
        start = self.cfg.get("start", "")
        return self.stations.get(self.station_now() if start == HERE else start) or {"name": "", "terminals": []}

    def station_now(self):
        """The key of the station you're at in the game (5.0 telemetry), "" when it isn't one that trades or the game's shut."""
        f = LIVE.frame()
        try:
            at = [str(h.get("display_name") or "").lower() for h in f["actor"]["state"]["location"]["hierarchy"]]
        except (KeyError, TypeError, AttributeError):
            return ""
        # the game's Checkmate is UEX's "Checkmate Station"
        names = {n: k for k, st in getattr(self, "stations", {}).items() for n in (st["name"].lower().removesuffix(" station"), st["name"].lower())}
        return next((names[a] for a in reversed(at) if a in names), "")

    def options(self):
        c = self.cfg
        s = next((s for s in self.d.ships if s["name"] == c.get("ship")), None) or {}
        return routes.Options(scu=int(c.get("scu", 0) or 0), boxes=s.get("boxes") or [], budget=int(c.get("budget", 0) or 0),
                              system=c.get("system", ""), same_system=c.get("same_system", True),
                              start=self.here()["terminals"], stocked=c.get("stocked", True), careful=c.get("careful", True), loading=c.get("loading", "any"),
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
                    "html": {"detail": f"<b>Couldn't download trade data.</b><br>{_esc(str(self.job.err))}" if self.job.err else ""}}
        self.stations = d.stations()
        sightings.apply(d)
        out = {"controls": {}}
        if p:
            if "page" in p:
                c["tab"] = 1 if p.get("page") == "sell" else 0
            live, self.live_keys = (self.live_keys if not changed else set()), set()
            for k, ck in (("budget", "budget"), ("scu", "scu"), ("cargo_scu", "sell_scu"), ("paid", "sell_paid")):
                if k in p and p[k] not in (None, "") and k not in live:
                    c[ck] = max(0, int(float(p[k])))
            self.own_cargo()
            for k, ck in (("same", "same_system"), ("illegal", "illegal"), ("volatile", "volatile"),
                          ("live_budget", "live_budget"), ("stocked", "stocked"), ("careful", "careful")):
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
                s = next((s for s in self.ships() if s["name"] == p["ship"]), None)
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
        ships = [("", "Pick a ship…")] + [(s["name"], f"{s['name']}  ({s['scu']:,} SCU)") for s in self.ships()
                                          if s["name"] not in editions]
        now = self.stations.get(self.station_now())
        starts = [("", "Anywhere"), (HERE, "Where I am now" + (f": {now['name']}" if now else " (not at a trading place: anywhere)"))] + [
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
                           "start": options(starts, c.get("start", "") if c.get("start", "") in (HERE, *self.stations) else ""),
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
        # a sale the terminal took nothing of is logged at 0 aUEC: no price to check
        trades = [t for t in game_live.cargo_trades() if t.get("unit")]
        if not trades or not self.d:
            return ""
        lines = []
        for t in trades:
            what = t.get("name") or "unknown cargo"
            verb = "Bought" if t["side"] == "buy" else "Sold"
            scu = f"{t['scu']:,.2f}".rstrip("0").rstrip(".")       # part-filled boxes: 1.2 SCU
            head = (f"<b>{verb}</b> {scu} SCU {_esc(what)} at {_esc(t.get('where') or '?')} for "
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

    # Report to UEX…: a price from your own trades, checked and sent by hand (uex_report.py). One of the extras: without
    # them there's no button for it, and nothing is sent
    def call(self, action, p):
        if action.startswith("uex_") and action != "uex_taken" and not extras.on():
            return {"message": "Sending to UEX is one of the extras, which are off."}
        return super().call(action, p)

    def do_uex_form(self, p):
        d, sent = self.d, uex.sent()
        token, secret = uex.keys()
        if not d:
            return {"message": "The trade data is still loading: try again in a moment."}
        rows = []
        for t in uex.worth_sending(game_live.cargo_trades(200)):
            cid, at = str(t["commodity_id"]), uex.terminals_at(t, d.terminals)
            now = {pr["terminal"]: pr[t["side"]] for pr in d.prices if pr["commodity"] == cid and pr[t["side"]] > 0}
            # the terminals known to trade it first
            at = [k for k in at if k in now] + [k for k in at if k not in now]
            rows.append({"key": uex.key(t), "price": uex.price_of(t), "side": t["side"], "terminals": at, "known": now,
                         "sent": sent.get(uex.key(t)),
                         "label": f"{'Sold' if t['side'] == 'sell' else 'Bought'} {t['scu']:,.0f} SCU {t.get('name') or '?'} · "
                                  f"{t.get('where') or '?'} · {tr.age(uex.when(t))}",
                         "shots": [{"name": os.path.basename(f), "path": f, "after": round(s / 60)} for s, f in uex.shots(uex.when(t))[:8]]})
        places = sorted(((k, f"{t['system']} · {t['place'] or t['name']} · {t.get('title') or t['name']}") for k, t in d.terminals.items()),
                        key=lambda x: x[1])
        return {"form": {"has": bool(token and secret), "saved": [bool(token), bool(secret)], "url": uex.APPS, "trades": rows, "terminals": places,
                         "levels": list(stock.LEVELS.items())}}

    def do_uex_keys(self, p):
        """Save the keys once UEX has accepted them, or {"remove": true} to take them away. An empty box keeps
        the one that's saved."""
        token, secret = (str(p.get(k) or "").strip() or old for k, old in zip(("token", "secret"), uex.keys()))
        if p.get("remove"):
            uex.save_keys("", "")
            return {"ok": True, "message": "UEX keys removed."}
        if not token or not secret or any(not "!" <= ch <= "~" for ch in token + secret):
            return {"message": "Both keys are needed, with no spaces in them."}
        try:
            uex.check(token, secret)
        except uex.Refused as e:
            return {"message": str(e)}
        uex.save_keys(token, secret)
        return {"ok": True, "message": "UEX accepted your keys, and your account can send reports."}

    def uex_pick(self, p):
        """The trade the page picked, and its screenshot if it's one of those offered."""
        t = next((t for t in uex.worth_sending(game_live.cargo_trades(200)) if uex.key(t) == p.get("trade")), None)
        if not t:
            raise uex.Refused("That trade isn't on the list any more.")
        shot = p.get("shot") or ""
        if shot and shot not in [f for _s, f in uex.shots(uex.when(t))]:
            raise uex.Refused("That screenshot isn't there any more.")
        return t, shot

    # and from your terminal screenshots (sightings.py)

    def names(self):
        return {k: c["name"] for k, c in self.d.commodities.items()}

    def do_uex_taken(self, p):
        """terminal_shot.py has saved a screenshot: read it, noting where you are. A desktop note says how it went."""
        name = os.path.basename(str(p.get("file") or ""))
        if not self.d or not os.path.isfile(os.path.join(uex.SHOTS, name)):
            return {"ok": False}
        at = self.stations_now()

        def work():
            try:
                rec = sightings.take(name, at, self.names())
                said = sightings.says(rec)
            except Exception as e:
                said = f"Couldn't read the screenshot: {e}"
            try:
                subprocess.run(["notify-send", "-a", "Verse Quartermaster", "-t", "4000", "Terminal screenshot", said], timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def stations_now(self):
        """The name of the station you're at, or ""."""
        self.stations = self.d.stations()
        return (self.stations.get(self.station_now()) or {}).get("name", "")

    def do_uex_lists(self, p):
        d = self.d
        if not d:
            return {"message": "The trade data is still loading: try again in a moment."}
        for n in sightings.unread()[-6:]:       # taken while the app was shut
            try:
                sightings.take(n, "", self.names())
            except OSError:
                continue
        token, secret = uex.keys()
        sent, out = uex.sent(), []
        for x in sightings.lists():
            at = sightings.terminals(x, d.terminals, d.prices)
            out.append(dict(x, terminals=at, when=tr.age(x["at"]), sent=next((k for k, r in sent.items() if r["at"] == x["at"]), "")))
        known = {}
        for pr in d.prices:
            known.setdefault(pr["terminal"], {})[pr["commodity"]] = pr.get("reported") or [pr["buy"], pr["sell"]]
        places = sorted(((k, f"{t['system']} · {t['place'] or t['name']} · {t.get('title') or t['name']}") for k, t in d.terminals.items()),
                        key=lambda x: x[1])
        return {"has": bool(token and secret), "lists": out, "terminals": places, "known": known, "levels": list(stock.LEVELS.items())}

    def uex_list(self, p):
        x = next((x for x in sightings.lists() if x["key"] == p.get("key")), None)
        if not x:
            raise uex.Refused("Those screenshots aren't on the list any more.")
        return x

    def do_uex_list_shot(self, p):
        try:
            return {"jpeg": sightings.picture(self.uex_list(p)["shots"])}
        except (uex.Refused, OSError) as e:
            return {"message": str(e)}

    def do_uex_list_send(self, p):
        """Send a terminal's list as you checked it. "ask": it needs a yes first."""
        try:
            x, tid, test = self.uex_list(p), str(p.get("terminal") or ""), p.get("test") is not False
            if tid not in self.d.terminals:
                return {"message": "Pick the terminal you were at."}
            seen, rows, odd = {(r["side"], r["id_commodity"]): r for r in x["rows"]}, [], []
            now = {(pr["commodity"], s): (pr.get("reported") or [pr["buy"], pr["sell"]])[i]
                   for pr in self.d.prices if pr["terminal"] == tid for i, s in enumerate(("buy", "sell"))}
            for r in p.get("rows") or []:
                try:
                    row = {"side": r["side"], "id_commodity": int(r["id_commodity"]), "price": float(r["price"]), "scu": int(r["scu"]), "level": int(r["level"])}
                    was = seen[row["side"], row["id_commodity"]]
                except (KeyError, TypeError, ValueError):
                    return {"message": "Every ticked line needs a price, the SCU shown and a stock level."}
                rows.append(row)
                old = now.get((str(row["id_commodity"]), row["side"]), 0)
                if old and abs(row["price"] - old) / old > uex.OFF:
                    odd.append(f"{was['name']}: {row['price']:,.0f}, last reported {old:,.0f}")
                elif not old:
                    odd.append(f"{was['name']}: nobody has reported it there")
                elif not was["sure"] and row["price"] == was["price"]:
                    odd.append(f"{was['name']}: {row['price']:,.0f}, hard to read in the picture")
            if not rows:
                return {"message": "Tick at least one line."}
            if odd and not test and not p.get("sure"):
                return {"ask": "Are these right?\n\n" + "\n".join(odd)}
            uex.send_list(tid, rows, x["at"], sightings.picture(x["shots"]), test)
            if not test:
                sightings.checked(x["shots"], rows)
        except (uex.Refused, OSError) as e:
            return {"message": str(e)}
        return {"ok": True, "message": "Test passed: UEX accepts it as it is. Nothing has been reported yet." if test
                else f"Sent {len(rows)} prices to UEX. Thank you! You can take them back until UEX has used them."}

    def do_uex_shot(self, p):
        try:
            _t, shot = self.uex_pick(p)
            return {"jpeg": uex.picture(shot, width=1800) if shot else ""}
        except (uex.Refused, OSError) as e:
            return {"message": str(e)}

    def do_uex_send(self, p):
        """Send one (test: UEX checks it and keeps nothing in its prices). "ask": it needs a yes first."""
        try:
            t, shot = self.uex_pick(p)
            tid, test = str(p.get("terminal") or ""), p.get("test") is not False
            try:
                price, level = float(p.get("price") or 0), int(p.get("level") or 0)
            except ValueError:
                return {"message": "The price has to be a number."}
            if tid not in self.d.terminals:
                return {"message": "Pick the terminal you were at."}
            if not 0 < price < 1e8 or level not in (0, *stock.LEVELS):
                return {"message": "Put in the price per SCU."}
            if not test and uex.key(t) in uex.sent():
                return {"message": "You've already sent that one."}
            now = next((pr[t["side"]] for pr in self.d.prices if pr["terminal"] == tid
                        and pr["commodity"] == str(t["commodity_id"]) and pr[t["side"]] > 0), 0)
            if not test and not p.get("sure"):
                name = self.d.terminals[tid].get("title") or self.d.terminals[tid]["name"]
                if not now:
                    return {"ask": f"Nobody has reported a price for {t.get('name')} at {name}. Are you sure that's the terminal?"}
                if abs(price - now) / now > uex.OFF:
                    return {"ask": f"The last price reported there is {now:,.0f} and this says {price:,.0f}. Are you sure it's right? A sale the "
                                   "terminal only took part of gives a price that's too low."}
            uex.send(t, tid, price, level, uex.picture(shot, p.get("crop")) if shot else "", test)
        except (uex.Refused, OSError) as e:
            return {"message": str(e)}
        return {"ok": True, "message": "Test passed: UEX accepts it as it is. Nothing has been reported yet." if test
                else "Sent to UEX. Thank you! You can take it back until UEX has used it in its prices."}

    def do_uex_fate(self, p):
        row = uex.sent().get(p.get("trade") or "")
        try:
            says = uex.fate(row["id"], row["at"]) if row and row.get("id") else None
        except uex.Refused as e:
            return {"message": str(e)}
        return {"message": f"UEX says: {says.replace('_', ' ')}" if says else "UEX doesn't show that report."}

    def do_uex_take_back(self, p):
        try:
            uex.take_back(p.get("trade") or "")
        except uex.Refused as e:
            return {"message": str(e)}
        return {"ok": True, "message": "Taken back."}

    def do_held_remove(self, p):
        """Take the picked lot off the record (lost, or sold where the game didn't log it)."""
        key = (p or {}).get("held") or self.cfg.get("held", "")
        if key and game_live.remove_cargo(key):
            self.cfg["held"] = ""
            self.cfg.save()
        return self.do_fill(None)

    def route_key(self, r):
        return [str(r.buy.get("commodity", "")), str(r.buy.get("terminal", "")), str(r.sell.get("terminal", ""))]

    def fill_routes(self):
        """The routes, with the one you'd picked still picked if it's among them: the list is made again whenever
        prices, your ship or your balance change, and after a restart."""
        key = self.cfg.get("picked_route")
        out = self.list_routes()        # with the top one picked
        i = next((i for i, r in enumerate(self.routes) if self.route_key(r) == key), None) if key else None
        return merge(out, self.show_route(i)) if i is not None else out

    def list_routes(self):
        o = self.options()
        self.routes, self.shown_route = routes.find(self.d, o) if o.scu else [], None
        cols = ["Commodity", "Buy at", "Sell at", "SCU", "In stock", "Buy", "Sell", "Margin", "Investment", "Profit", "Distance",
                "Profit / Gm", "Loading", "Prices", "Then carry"]
        tips = {3: "SCU to buy: cargo hold, budget, stock at the seller and\n"
                   "demand at the buyer, whichever is lowest (hover a row to see which).",
                4: "What the seller had when a player last reported it, and how full that is.\nThe game doesn't share live stock.",
                7: "Profit per SCU", 13: "Age of the older of the two prices",
                14: "Best trip starting where you sell, so you don't fly back empty"}
        if not o.scu:
            return {"tables": {"routes": table(cols, [], tips=tips, sortable=False)},
                    "html": {"detail": "Pick your ship (or type a cargo size) to see trade routes."}}
        if not self.routes:
            return {"tables": {"routes": table(cols, [], tips=tips, sortable=False)}, "html": {"detail": self.why_nothing(o)}}
        rows = []
        for i, r in enumerate(self.routes):
            then = (f"{r.then.commodity['name']} → {r.then.dest['name']}  (+{tr.money(r.then.profit)})"
                    if r.then else "nothing worth carrying")
            row = Row([r.commodity["name"], tr.where(r.origin), tr.where(r.dest), f"{r.scu:,}", self.stock_text(r.buy),
                       f"{r.buy['buy']:,.0f}", f"{r.sell['sell']:,.0f}", f"{r.per_scu:,.0f}",
                       tr.money(r.investment), tr.money(r.profit), tr.gm(r.distance),
                       f"{r.per_gm:,.0f}" if r.per_gm is not None else "?",
                       f"{tr.loading(r.origin)} → {tr.loading(r.dest)}", tr.age(r.oldest), then], id=i)
            row.right(3, 5, 6, 7, 8, 9, 10, 11)
            row.bold(9)
            row.color(9, GREEN)
            row.color(4, {1: RED, 2: RED, 3: AMBER}.get(r.buy.get("level")))
            row.tooltip(4, f"Reported {tr.age(r.buy['updated'])}")
            if r.limited_by != "cargo":
                row.color(3, AMBER)
                row.tooltip(3, f"Limited by {r.limited_by}: {self.limit_text(r)}")
            if time.time() - r.oldest > 3 * 86400:
                row.color(13, AMBER)
            if r.commodity["illegal"] or r.commodity["volatile"]:
                row.color(0, RED)
                row.tooltip(0, ", ".join(x for x, on in (("illegal", r.commodity["illegal"]),
                                                         ("volatile", r.commodity["volatile"])) if on))
            if not r.then:
                row.color(14, DIM)
            rows.append(row)
        out = {"tables": {"routes": table(cols, rows, tips=tips, sortable=False, stretch=14)}}
        return merge(out, self.show_route(0))

    def why_nothing(self, o):
        msg = "<b>No profitable trips with these settings.</b>"
        st = self.here()
        if not st["terminals"]:
            return msg + "<br>Try another system, older prices, or Stay in one system or Well stocked only off."
        terms = [self.d.terminals[t] for t in st["terminals"]]
        rows = [p for p in self.d.prices if p["terminal"] in st["terminals"]]
        sells_here = sorted({self.d.commodities[p["commodity"]]["name"] for p in rows if p["buy"] > 0})
        buys_here = sorted({self.d.commodities[p["commodity"]]["name"] for p in rows if p["sell"] > 0})
        if not sells_here:
            msg += f"<br>Nobody has reported anything for sale at {_esc(st['name'])}."
            if buys_here:
                msg += (f" It buys {_esc(', '.join(buys_here[:12]))}{'…' if len(buys_here) > 12 else ''}: "
                        "set I'm at to Anywhere to find where to pick those up.")
            return msg
        if o.loading != "any" and not any(t["auto_load"] for t in terms):
            return msg + f"<br>{_esc(st['name'])} has no auto-loading: set Loading to <i>Any loading</i>."
        return (msg + f"<br>{_esc(st['name'])} sells {_esc(', '.join(sells_here))}, but nowhere in reach pays more "
                f"with these filters. Try older prices, Stay in one system off, or illegal/volatile goods.")

    @staticmethod
    def stock_text(price):
        how = stock.level(price)
        return f"{price['stock']:,}" + (f" · {how}" if how else "") + (" · seen by you" if price.get("source") == "You" else "")

    def limit_text(self, r):
        return {"budget": f"{tr.money(int(self.cfg.get('budget', 0)))} buys {r.scu:,} SCU",
                "stock": f"the seller only has {r.buy['stock']:,} SCU" if r.scu >= r.buy["stock"] else
                         f"{r.buy['stock']:,} SCU was reported {tr.age(r.buy['updated'])}, and some of it will have gone",
                "demand": f"the buyer only wants {r.sell['demand']:,} SCU"}.get(r.limited_by, "")

    def do_pick(self, p):
        try:
            i = int(p.get("id"))
        except (TypeError, ValueError):
            return {}
        if p.get("table") == "sell":
            return self.show_sale(i)
        if 0 <= i < len(self.routes):
            self.cfg["picked_route"] = self.route_key(self.routes[i])
            self.save()
        return self.show_route(i)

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
        return {"text": {"run": text}, "show": {"run_stop": bool(r), "stock_back": bool(stock.marks())}}

    def picked(self):
        """The picked route's place in the list, or None. A page left open over a restart shows a list this app
        hasn't made yet: it's made here."""
        if not self.routes and self.d:
            self.do_fill(None)
        i = getattr(self, "shown_route", None)
        return i if i is not None and 0 <= i < len(self.routes) else None

    def do_fly(self, p):
        i = self.picked()
        if i is None:
            return self.show_run("Pick a trade route first.")
        cargo_run.choose(self.routes[i])
        return self.show_run()

    def do_no_stock(self, p):
        """The picked route's seller has none left: leave it out, and drop the run if it's the one you're flying."""
        i = self.picked()
        if i is None:
            return self.show_run("Pick a trade route first.")
        r, run = self.routes[i], cargo_run.current()
        stock.mark(r.buy)
        if run and run["buy"] == r.origin["place"] and run["commodity_id"] == str(r.buy["commodity"]):
            cargo_run.clear()
        out = self.do_fill(None)
        return merge(out, self.show_run(f"{r.commodity['name']} at {r.origin['place']} is left out for 12 hours, or "
                                        "until a player reports it again."))

    def do_stock_back(self, p):
        """Bring back everything marked No stock."""
        stock.clear()
        return self.do_fill(None)

    def do_fly_stop(self, p):
        cargo_run.clear()
        return self.show_run()

    def show_route(self, i):
        if not 0 <= i < len(self.routes):
            return {}
        r = self.routes[i]
        self.shown_route = i

        def fit(r):
            line = cargo.fit_line(self.cfg.get("ship", ""), r.scu, r.origin["max_box"], load_modules())
            return f"&nbsp;&nbsp;&nbsp;<span class='dim'>{line}</span><br>" if line else ""

        def leg(r, n):
            src = lambda p: f"{_esc(p['source'])}, {tr.age(p['updated'])}"
            limit = f" <span class='amber'>(limited by {self.limit_text(r)})</span>" if r.limited_by != "cargo" else ""
            boxes = f", boxes up to {r.origin['max_box']} SCU" if r.origin["max_box"] else ""
            return (f"<b>{n}. At {_esc(tr.where(r.origin))}</b> buy <b>{r.scu:,} SCU of {_esc(r.commodity['name'])}</b>"
                    f" at {r.buy['buy']:,.0f}/SCU = {tr.money(r.investment)}{limit}"
                    f" <span class='dim'>({tr.loading(r.origin)}{boxes}; stock {self.stock_text(r.buy)}; price and stock from {src(r.buy)})</span><br>"
                    f"{fit(r)}"
                    f"&nbsp;&nbsp;&nbsp;Fly {tr.gm(r.distance)} to <b>{_esc(tr.where(r.dest))}</b> and sell at "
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
        fly = f"Fly {tr.gm(s.distance)} from {_esc(st['name'])} to" if st["terminals"] else "Take it to"
        text = (f"<b>{fly} {_esc(tr.where(s.dest))}</b> and sell <b>{s.scu:,} SCU of {_esc(name)}</b> at "
                f"{s.row['sell']:,.0f}/SCU = <b class='green'>{tr.money(s.value)}</b>"
                f" <span class='dim'>({tr.loading(s.dest)}; price from {_esc(s.row['source'])}, {tr.age(s.row['updated'])})</span>")
        if paid:
            text += f"<br>Profit on what you paid: <b>{tr.money(s.value - s.scu * paid)}</b>"
        if s.scu < carried:
            text += (f"<br><span class='amber'>They only want {s.row['demand']:,} SCU: sell the other "
                     f"{carried - s.scu:,} SCU at the next place down the list.</span>")
        if s.then:
            r = s.then
            text += (f"<br><br><b>Then at {_esc(tr.where(r.origin))}</b> buy <b>{r.scu:,} SCU of {_esc(r.commodity['name'])}</b> "
                     f"at {r.buy['buy']:,.0f}/SCU, fly {tr.gm(r.distance)} to <b>{_esc(tr.where(r.dest))}</b> and sell at "
                     f"{r.sell['sell']:,.0f}/SCU: profit <b class='green'>{tr.money(r.profit)}</b>")
        text += "<br><br><span class='dim'>Prices are player reports: check the terminal before you fly there.</span>"
        return {"html": {"sell_detail": text}, "select": {"sell": i}}

    def do_refresh(self, p):
        self.job.start(True)
        return {}
