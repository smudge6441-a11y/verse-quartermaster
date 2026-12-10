"""Make money tab, for the web page (was money.MoneyTab with its Missions, Salvage, Hauling and
buyorders.OrdersPage pages, plus Mining). Controls are named by page: m_ missions, s_ salvage,
h_ hauling, o_ buy orders, n_ mining, r_ refinery jobs."""

import math
import threading
import time
import uuid

import cargo
import mining
import money as mn
from fleet import PADS
from game_live import LIVE
from buyorders import WAYS, load_materials, materials, orders
from crafting import AMBER, DIM, GREEN, RED, _esc, matches
from itemfinder import MARKET, MARKET_MAX_AGE, _cached, _market, age, listing_url, money, pct
import lootplaces
import refinery as rf
import refscreen
import salewatch
from web_common import Job, Row, View, liveries, merge, num, options, table

PAGES = ["missions", "salvage", "hauling", "orders", "mining", "refinery", "piracy"]   # piracy: links only, in the page


# A ship's size label (fleet.PADS) back to the pad it needs
PAD_OF = {label: pad for pad, label in PADS.items()}


def _haul_row(r):
    """A Hauling row as saved, also from 2.5 and before (which had SCU, not cargo)."""
    cargo_ = r.get("cargo")
    if cargo_ is None:
        cargo_ = str(r.get("scu") or "")
    return {"on": bool(r.get("on", True)), "name": str(r.get("name") or ""), "cargo": str(cargo_),
            "pay": r.get("pay", ""), "min": r.get("min", "")}


class MoneyView(View):
    name = "money"

    def __init__(self, cfg, fleet_view, finder_view, trade_view=None):
        super().__init__(cfg)
        self.fleet, self.finder, self.trade = fleet_view, finder_view, trade_view
        self.job = Job("money", mn.load)
        self.mats = Job("materials", lambda force, progress: load_materials())
        self.market = Job("market", lambda force, progress: _cached(MARKET, MARKET_MAX_AGE, _market, True))
        self.market.done.append(self.market_loaded)
        finder_view.job.done.append(lambda d: self.mats.data is None and not self.mats.busy and self.mats.start())
        self.mine_uex = Job("mining", mining.load_uex)
        self.grids = Job("cargo", cargo.load)       # ships' cargo grids, for Hauling
        self.mine_strata = Job("strata", self.load_strata)
        self.jobs = [self.job, self.mine_uex, self.mine_strata, self.grids]
        self.best = {"salvage": 0, "hauling": 0, "orders": None, "type": None, "mining": None}
        self.o_rows, self.o_ver, self.o_shown = [], None, []
        self.m_shown = []
        self.n_shown, self.n_pick = [], ""
        self.shot_note, self.shots_ver = "", 0     # the last refinery screenshot read, for the Refinery jobs page
        threading.Thread(target=self.watch_shots, daemon=True, name="refinery-screenshots").start()

    # Refinery jobs from screenshots: a new screenshot of a refinery's work order adds the job (refscreen.py)

    def watch_shots(self):
        if not self.cfg.get("refinery_shots_since"):
            self.cfg["refinery_shots_since"] = time.time()     # from now on: not every screenshot you ever took
            self.save()
        dirs, looked = [], 0
        while True:
            time.sleep(4)
            if not self.cfg.get("refinery_auto", True):
                continue
            u = self.mine_uex.data
            if not u:
                if not self.mine_uex.busy and not self.mine_uex.err:
                    self.mine_uex.start()
                continue
            if time.time() - looked > 600:
                dirs, looked = refscreen.folders(), time.time()
            for t, path in refscreen.new_images(dirs, self.cfg["refinery_shots_since"]):
                if time.time() - t < 2:
                    break       # still being written: next time
                try:
                    self.read_shot(path, t, u)
                except Exception as e:      # one bad file never stops the watcher
                    self.shot_note = f"Couldn't read {path}: {e}"
                self.cfg["refinery_shots_since"] = t
                self.save()

    def read_shot(self, path, t, u):
        mats = [(m["id"], m["name"]) for m in u.get("minerals") or [] if m["refined"] and m["name"]]
        orders = refscreen.read(path, u.get("refineries") or {}, mats)
        if not orders:
            return
        notes, new = [], []
        for order in orders:
            ref = (u.get("refineries") or {}).get(order["refinery"]) or {}
            job, what = refscreen.upsert(self.ref_jobs(), order, t, uuid.uuid4().hex[:10])
            if ref and not job.get("system"):
                job["system"] = ref.get("system", "")
            when = (time.strftime("%a %H:%M", time.localtime(job["ready"])) if order["left"] is not None
                    else "time not read")
            text = f"{job['where']}: {rf.label(job)}, ready {when}" + (
                " (from SETUP: delete it if you cancelled)" if order.get("setup") and what == "added" else "")
            notes.append({"added": "added", "updated": "filled in", "same": "already listed"}[what] + f": {text}")
            if what != "same":
                new.append(f"{what.capitalize()}: {text}")
        # Read: the screenshot has done its job (only refinery work orders, never your other screenshots)
        gone = self.cfg.get("refinery_recycle", False) and refscreen.recycle(path)
        self.shot_note = (f"Screenshot at {time.strftime('%H:%M', time.localtime(t))}: " + "; ".join(notes)
                          + (", then sent to the Recycle Bin" if gone else ""))
        if new:
            self.save()
            self.shots_ver += 1
            salewatch.notify("Verse Quartermaster: refinery jobs", "\n".join(new))

    def load_strata(self, force, progress):
        # Never fails the tab: without a key, or with one Strata turns down, mining shows UEX's data alone
        try:
            return mining.load_strata(self.cfg.get("strata_key", ""), force, progress)
        except Exception as e:
            return {"error": str(e) or e.__class__.__name__}

    @property
    def d(self):
        return self.job.data

    def status(self):
        self.follow_game()
        s = super().status()
        s["ver"] += self.finder.job.ver + self.mats.ver + self.market.ver + self.shots_ver
        return s

    def market_loaded(self, market):
        with self.lock:
            if self.finder.d:
                self.finder.d["market"] = market
            self.o_ver = None

    def controls(self):
        c = self.cfg
        out = {"page": {"value": PAGES[c.get("money_tab", 0) if c.get("money_tab", 0) in range(len(PAGES)) else 0]},
               "m_search": {"value": c.get("money_search", "")}, "m_paid": {"value": c.get("money_paid", True)},
               "m_legal": {"value": c.get("money_legal", False)}, "m_mine": {"value": c.get("money_mine", True)},
               "m_repeat": {"value": c.get("money_repeat", False)},
               "s_material": options([(cid, label) for label, cid in mn.MATERIALS], c.get("salvage_material", 63)),
               "s_sell": {"value": c.get("salvage_sell_min", 15)},
               "s_rpct": {"value": c.get("salvage_refine_pct", mn.REFINE_PCT)},
               "s_rcost_scu": {"value": c.get("salvage_refine_scu", mn.REFINE_COST)},
               "h_rows": {"value": [_haul_row(r) for r in c.get("haul_contracts") or [
                   {"name": "Example: Covalex, Lorville to Everus Harbor", "cargo": "4x8, 2x16", "pay": 48000, "min": 25}]]},
               "o_search": {"value": c.get("orders_search", "")},
               "o_way": options([(w, label) for label, w in WAYS], c.get("orders_way", "loot")),
               "o_odd": {"value": c.get("orders_odd", False)},
               "n_search": {"value": c.get("mining_search", "")},
               "n_kind": options(mining.KINDS, c.get("mining_kind", "ship")),
               "r_done": {"value": c.get("refinery_show_done", False)},
               "r_auto": {"value": c.get("refinery_auto", True)},
               "r_recycle": {"value": c.get("refinery_recycle", False)}}
        return out

    def follow_game(self):
        """5.0 telemetry: board a salvage ship in game and it's the salvage ship here (once per
        boarding); income since the app started reading goes on the summary line."""
        if not self.d:
            return
        bump = False
        cls = LIVE.seated()
        if cls != getattr(self, "_seen", None):
            self._seen = cls
            vs = self.d["vehicles"]
            vid = cls and LIVE.match(vs)
            if vid and vs[vid]["salvage"] and vs[vid]["scu"] and self.cfg.get("salvage_ship") != vid:
                self.cfg["salvage_ship"] = vid
                self.cfg.save()
                bump = True
        m = LIVE.money()
        seen = m and (m["income"], m["spent"])
        if seen != getattr(self, "_money", None):
            self._money = seen
            bump = True
        if bump:
            self.extra_ver = getattr(self, "extra_ver", 0) + 1

    def live_income(self):
        """ "In game since 14:05: +1,250,000 aUEC (553,000 aUEC/h), spent 300,000 aUEC", from 5.0's
        telemetry: what you really make, against the estimates on this tab. None without it."""
        m = LIVE.money()
        if not m or not (m["income"] or m["spent"]):
            return None
        since = time.strftime("%H:%M", time.localtime(time.time() - m["seconds"]))
        text = f"In game since {since}: <b>+{money(m['income'])}</b>"
        if m["seconds"] >= 600 and m["income"]:
            text += f" ({money(m['income'] * 3600 / m['seconds'])}/h)"
        if m["spent"]:
            text += f", spent {money(m['spent'])}"
        return text

    def ship_options(self, keep, cfg_key):
        """Ships that pass keep(v), yours first (★); the value picked, or your ship with the biggest hold."""
        vs, owned = self.d["vehicles"], set(self.fleet.owned())
        # Special editions fold into their base ship: owning one counts as owning the base
        by_name = {v["name"]: vid for vid, v in vs.items()}
        base = {by_name[e]: by_name[b] for e, b in liveries(by_name).items()}
        owned |= {base[vid] for vid in owned if vid in base}
        rows = sorted(((vid, v) for vid, v in vs.items() if keep(v) and vid not in base),
                      key=lambda x: (x[0] not in owned, x[1]["name"].lower()))
        opts = [(vid, ("★ " if vid in owned else "") + f"{v['name']}  ({v['scu']:,} SCU)") for vid, v in rows]
        want = self.cfg.get(cfg_key, "")
        want = base.get(want, want)
        if want not in vs or not keep(vs[want]):
            mine = [(vs[vid]["scu"], vid) for vid, _v in rows if vid in owned]
            want = max(mine)[1] if mine else (rows[0][0] if rows else "")
        return opts, want

    def do_fill(self, p):
        c = self.cfg
        changed = (p or {}).get("_changed", "")
        if p and "page" in p:
            c["money_tab"] = PAGES.index(p["page"]) if p["page"] in PAGES else 0
        if changed == "page":
            c.save()
            return {}
        part = changed[:2] if changed[1:2] == "_" else ""
        if part == "r_":
            # Your refinery jobs don't wait for the downloads: they're yours, typed in
            out = self.refinery(p)
            c.save()
            return merge(out, self.summary())
        if not self.d:
            return self.waiting("missions or prices")
        out = {}
        if part in ("", "m_"):
            merge(out, self.missions(p, part == ""))
        if part in ("", "s_"):
            merge(out, self.salvage(p, changed))
        if part in ("", "h_"):
            merge(out, self.hauling(p))
        if part in ("", "o_"):
            merge(out, self.buy_orders(p, part == ""))
        if part in ("", "n_"):
            merge(out, self.mining(p))
        if part == "":
            merge(out, self.refinery(p))
        c.save()
        return merge(out, self.summary())

    # Missions

    def missions(self, p, first):
        c = self.cfg
        rows_in = self.d["missions"]
        systems = sorted({s for m in rows_in for s in m["systems"]})
        if p:
            c.update(money_search=p.get("m_search", ""), money_paid=bool(p.get("m_paid")),
                     money_legal=bool(p.get("m_legal")), money_repeat=bool(p.get("m_repeat")),
                     money_mine=bool(p.get("m_mine")))
            if "m_system" in p:
                c["money_system"] = p.get("m_system") or ""
        system = c.get("money_system", "") if c.get("money_system", "") in systems else ""
        words = c.get("money_search", "").strip().lower().split()
        ranks = c.get("money_ranks", {})
        groups = {}
        for m in rows_in:
            if c.get("money_paid", True) and not m["pay"]:
                continue
            if c.get("money_legal") and m["illegal"] or c.get("money_repeat") and m["once"]:
                continue
            if c.get("money_mine", True) and m["rep"] > ranks.get(m["faction"], 0):
                continue
            if system and m["systems"] and system not in m["systems"]:
                continue
            if words and not matches(words, f"{m['title']} {m['giver']} {m['type']} {' '.join(m['systems'])} "
                                            f"{' '.join(m['hauling'])}"):
                continue
            groups.setdefault(m["type"], []).append(m)
        rows, self.m_shown, best_type = [], [], None
        for kind, ms in groups.items():
            best = max(max(m["pay"], m["pay_max"]) for m in ms)
            g = Row([f"{kind}  ·  {len(ms)} contract{'s' if len(ms) != 1 else ''}", "", "",
                     f"up to {money(best)}" if best else "", "", "", "", "", ""]).bold(0)
            g.key(3, best).key(0, kind.lower()).right(3)
            if best and (not best_type or best > best_type[1]):
                best_type = (kind, best)
            rows.append(g)
            for m in ms:
                pay = money(m["pay"]) if m["pay"] else ""
                if m["pay_max"] > m["pay"]:
                    pay = f"{m['pay']:,}–{m['pay_max']:,} aUEC"
                cd = m["cooldown"]
                it = Row([m["title"], m["giver"], ", ".join(m["systems"]), pay, m["rank"],
                          "once" if m["once"] else "yes", "yes" if m["shared"] else "", "illegal" if m["illegal"] else "",
                          (f"{cd // 60} min" if cd >= 60 else f"{cd} s") if cd else ""], id=len(self.m_shown))
                self.m_shown.append(m)
                it.key(3, max(m["pay"], m["pay_max"])).key(8, cd).right(3)
                if m["illegal"]:
                    it.color(7, RED)
                if m["once"]:
                    it.color(5, AMBER)
                g.add(it)
        self.best["type"] = best_type
        n = sum(len(ms) for ms in groups.values())
        nopay = sum(1 for m in rows_in if not m["pay"])
        self.m_count = (n, len(groups), nopay)
        out = {"tables": {"missions": table(["Type / mission", "Given by", "System", "Pay", "Rank needed", "Repeat",
                                             "Share", "Legal", "Cooldown"], rows, sort=(3, "desc"), tree=True,
                                            open_all=bool(words) or len(groups) <= 3,
                                            tips={3: "The contract's base reward in aUEC. Some pay more with rank or a "
                                                     "bigger haul; a range shows the most it can pay"},
                                            empty="No contracts match these filters.")},
               "html": {"m_info": ""},
               "text": {"status": f"{n} missions in {len(groups)} types  ·  {nopay} of {len(rows_in)} contracts have "
                                  "no pay listed (the game works it out when it offers them)  ·  missions from the "
                                  "Star Citizen Wiki, prices and ships from UEX"}}
        if first or "m_system" not in (p or {}):
            out["controls"] = {"m_system": options([("", "Any system")] + [(s, s) for s in systems], system)}
        return out

    def ladders(self):
        out = {}
        for m in self.d["missions"]:
            if m["rank"]:
                out.setdefault(m["faction"], {}).setdefault(m["rep"], set()).add(m["rank"])
        return {f: [(r, " / ".join(sorted(names))) for r, names in sorted(rs.items())] for f, rs in out.items()}

    def do_ranks_form(self, p):
        ranks = self.cfg.get("money_ranks", {})
        ladders = self.ladders()
        return {"form": {"givers": [{"name": f, "value": ranks.get(f, 0),
                                     "options": [[0, "New (0 rep)"]] + [[rep, f"{names}  ({rep:,} rep)"]
                                                                         for rep, names in ladders[f] if rep > 0]}
                                    for f in sorted((f for f in ladders if f), key=str.lower)]}}

    def do_save_ranks(self, p):
        self.cfg["money_ranks"] = {f: int(v) for f, v in (p.get("ranks") or {}).items() if int(v or 0)}
        self.save()
        return self.do_fill({"_changed": "m_ranks"})

    # Salvage

    def salvage(self, p, changed):
        c = self.cfg
        opts, vid = self.ship_options(lambda v: v["salvage"] and v["scu"], "salvage_ship")
        if p and p.get("s_ship") in self.d["vehicles"] and changed != "":
            vid = p["s_ship"]
        v = self.d["vehicles"].get(vid)
        runs = c.setdefault("salvage_runs", {})
        out = {"controls": {"s_ship": options(opts, vid)}}
        if v and (changed in ("", "s_ship") or not p):
            saved = runs.get(vid, {})
            if saved and not saved.get("buffer") and saved.get("hold") == v["scu"]                     and saved.get("fill") == mn.fill_guess(v["scu"]):
                saved = {}      # left at the old cargo-only defaults: use cargo plus buffer (4.10.3)
            load = mn.salvage_load(v)
            hold, fill_m = saved.get("hold", load), saved.get("fill", mn.fill_guess(load))
            out["controls"].update(s_hold={"value": hold}, s_fill={"value": fill_m})
        else:
            hold, fill_m = max(1, int(num(p.get("s_hold"), 1))), max(1, int(num(p.get("s_fill"), 1)))
        sell_m = max(0, int(num((p or {}).get("s_sell", c.get("salvage_sell_min", 15)), 15)))
        mat = str((p or {}).get("s_material") or c.get("salvage_material", 63))
        u = self.mine_uex.data
        systems = sorted({r["system"] for rs in self.d["sell"].values() for r in rs if r["system"]}
                         | ({t["system"] for t in u["terminals"].values() if t["system"]} if u else set()))
        if p and "s_system" in p:
            c["salvage_system"] = p.get("s_system") or ""
        system = c.get("salvage_system", "") if c.get("salvage_system", "") in systems else ""
        out["controls"]["s_system"] = options([("", "Any system")] + [(x, x) for x in systems], system)
        if vid:
            runs[vid] = {"hold": hold, "fill": fill_m, "buffer": True}
        c.update(salvage_ship=vid, salvage_material=int(mat), salvage_sell_min=sell_m)
        minutes = fill_m + sell_m
        pad = PAD_OF.get((v or {}).get("size", ""))
        # Construction materials are refined before they're sold: what a buyer pays for is the refined SCU
        refine = self.salvage_refine(mat, system, pad)
        sold, rcost, rnote = hold, 0, ""
        if int(mat) in mn.REFINED:
            pct = max(0.0, min(100.0, num((p or {}).get("s_rpct", c.get("salvage_refine_pct", mn.REFINE_PCT)),
                                          mn.REFINE_PCT)))
            # aUEC per SCU going in (salvage_refine_cost and s_rcost were a flat cost a job: not carried over)
            per = max(0.0, num((p or {}).get("s_rcost_scu", c.get("salvage_refine_scu", mn.REFINE_COST)), mn.REFINE_COST))
            c.pop("salvage_refine_cost", None)
            # Kept only once you type your own: the page sends back what the box shows every time, and saving
            # that would keep a starting figure as yours after the starting figure changes (81% did)
            changed = (p or {}).get("_changed")
            if changed == "s_rpct":
                c["salvage_refine_pct"] = pct
            if changed == "s_rcost_scu":
                c["salvage_refine_scu"] = per
            rcost = per * hold
            best_ref = self.best.get("salvage_refine")
            bonus = (best_ref[0] or 0) if best_ref else 0
            sold = mn.refined_scu(hold, pct, bonus)
            rnote = (f"Refined first: {hold:,} SCU of raw salvage gives {sold:,.1f} SCU of Construction Materials "
                     f"({pct:g}% yield" + (f", {bonus:+g}% at {best_ref[1]}" if bonus else "")
                     + f"), less {rcost:,.0f} aUEC to refine it ({per:,g} aUEC an SCU). Nobody publishes these for "
                     f"construction material: {mn.REFINE_PCT}% and {mn.REFINE_COST} aUEC an SCU were measured on a "
                     "Reclaimer load at ARC-L4 (Dinyx Solventation, 4.10.2). Put in what your own jobs give. "
                     "The refining time (about 45 hours a load) isn't counted: the job runs while you salvage the "
                     "next one. ")
        landing = self.d.get("landing") or {}
        best, rows, hidden = 0, [], []
        for r in self.d["sell"].get(mat, []):
            if system and r["system"] != system:
                continue
            fits, how = mn.lands(pad, landing.get(r.get("terminal", "")), self.no_land_mark(r.get("terminal", "")))
            if fits is False:
                hidden.append(r["place"])
                continue
            run = r["price"] * sold - rcost
            hour = mn.per_hour(run, minutes)
            best = max(best, hour)
            it = Row([r["place"], r["near"], r["system"], how, money(r["price"]), money(run), money(hour),
                      age(r["updated"])])
            it.id = r.get("terminal") or None
            for col, val in ((4, r["price"]), (5, run), (6, hour), (7, -r["updated"])):
                it.key(col, val)
            it.right(4, 5, 6)
            if fits is None:
                it.color(3, AMBER).tooltip(3, "UEX doesn't know this place's landing pads: check your ship fits")
            if time.time() - r["updated"] > 30 * 86400:
                it.color(7, AMBER)
            rows.append(it)
        for it in rows:
            if it.k.get(6) == best:
                it.color(6, GREEN)
        self.best["salvage"] = best
        out["tables"] = {"salvage": table(["Buyer", "Near", "System", "Lands", "Price / SCU", "Per run", "Per hour",
                                           "Price seen"],
                                          rows, sort=(6, "desc"), multi=True,
                                          tips={3: f"Where your {pad} ship sets down: a pad big enough, or a docking "
                                                   "port (large and capital ships)"} if pad else None,
                                          empty="No buyer has reported a price"
                                          + (f" in {system}" if system else "")
                                          + (" that your ship can land at." if hidden else "."))}
        buf = mn.salvage_buffer(v or {})
        out["text"] = {"s_note": (f"Hold starts as your ship's {v['scu']:,} SCU cargo plus its {buf:,} SCU salvage "
                                  "buffer. " if v and buf else "")
                                 + rnote + f"A run is {minutes} min ({fill_m} filling, {sell_m} selling). Per hour assumes you keep "
                                 "going back to back. Prices are UEX's, reported by players: check the age. Selling "
                                 "components you pull off wrecks pays on top of this, at item shops (see Item finder)."
                                 + (f" Hidden, your {pad} ship can't land there (too small, or you marked it): "
                                    f"{', '.join(sorted(set(hidden)))}." if hidden else "")}
        return merge(out, refine)

    def no_land_mark(self, tid):
        """The smallest pad size you marked as not fitting at a terminal's place, or None."""
        return (self.cfg.get("no_land") or {}).get(tid or "", {}).get("pad")

    def do_no_land(self, p):
        """Marks the picked buyers and refineries as places your salvage ship can't land at."""
        v = self.d["vehicles"].get(self.cfg.get("salvage_ship", "")) if self.d else None
        pad = PAD_OF.get((v or {}).get("size", ""))
        if not pad:
            return {"message": "Pick your salvage ship first: the mark is for ships its size and bigger."}
        marks = self.cfg.setdefault("no_land", {})
        names = p.get("names") or {}
        for tid in p.get("sel") or []:
            tid = str(tid)
            old = marks.get(tid, {}).get("pad")
            # A mark for a smaller size already covers this ship
            if not (old in mn.PAD_SIZES and mn.PAD_SIZES.index(old) <= mn.PAD_SIZES.index(pad)):
                marks[tid] = {"pad": pad, "name": str(names.get(tid) or tid)}
        self.save()
        return self.do_fill({})

    def do_no_land_form(self, p):
        marks = self.cfg.get("no_land") or {}
        return {"form": {"marks": [{"id": k, "label": f"{m.get('name') or k}  ·  no {m.get('pad')} ships"}
                                   for k, m in sorted(marks.items(), key=lambda x: (x[1].get("name") or "").lower())]}}

    def do_save_no_land(self, p):
        keep = {str(k) for k, on in (p.get("keep") or {}).items() if on}
        self.cfg["no_land"] = {k: m for k, m in (self.cfg.get("no_land") or {}).items() if k in keep}
        self.save()
        return self.do_fill({})

    def salvage_refine(self, mat, system="", pad=""):
        """Where to refine what you salvaged: the refineries with the best yield bonus for the raw
        material that refines into it (structural salvage → CMAT). RMC isn't refined."""
        cols = ["Refinery", "System", "Lands", "Refines", "Yield bonus", "Sells here", "Seen"]
        landing = self.d.get("landing") or {}
        self.best["salvage_refine"] = None
        u = self.mine_uex.data
        if not u:
            err = self.mine_uex.err
            return {"tables": {"s_refine": table(cols, [], empty="Loading refinery yields from UEX…" if not err
                                                 else "Couldn't download refinery yields from UEX.")},
                    "html": {"s_refine_note": ""}}
        terms = u["terminals"]
        made = next((m for m in u["minerals"] if m["id"] == mat), None)
        raws = [m for m in u["minerals"] if m["parent"] == mat and m["raw"]] if made and made["refined"] else []
        if not raws:
            name = made["name"] if made else "This"
            return {"tables": {"s_refine": table(cols, [], empty=f"{name} sells as it comes off the hull: "
                                                                 "there's nothing to refine.")},
                    "html": {"s_refine_note": ""}}
        # A refinery's own station often has a terminal that buys the refined material: refine and sell
        # in one stop, with no hauling the load anywhere else
        buys = {}
        for price, tid, up, _d in u["refined"].get(mat) or []:
            t = terms.get(tid)
            if t and t["place"] and (not system or t["system"] == system):
                k = (t["place"], t["system"])
                if k not in buys or price > buys[k][0]:
                    buys[k] = (price, t["name"], up)
        # Every refinery, with the best yield players have reported there for this material (if any):
        # a refinery takes it whether or not anyone has reported its yield
        refs = {tid: dict(t) for tid, t in (u.get("refineries") or {}).items()}
        got = {}
        for m in raws:
            for v, t, n, sy, up in u["yields"].get(m["id"]) or []:
                refs.setdefault(t, dict(terms.get(t, {"name": n, "system": sy, "place": ""})))
                if t not in got or v > got[t][0]:
                    got[t] = (v, m["name"], up)
        rows, best, hidden = [], None, []
        for tid, shop in refs.items():
            if system and shop["system"] != system:
                continue
            fits, how = mn.lands(pad, landing.get(tid), self.no_land_mark(tid))
            if fits is False:
                hidden.append(shop["name"])
                continue
            here = buys.get((shop["place"], shop["system"])) if shop["place"] else None
            y = got.get(tid)
            v = y[0] if y else None
            r = Row([shop["name"], shop["system"], how, y[1] if y else "", f"{v:+g}%" if y else "not reported",
                     f"{money(here[0])} / SCU" if here else "no", age(y[2]) if y else ""])
            r.id = tid
            r.key(4, v if y else -999).key(5, (here[0] if here else 0) + (v or 0) / 1000)
            r.key(6, -y[2] if y else -10 ** 12).right(4, 5)
            r.color(4, (GREEN if v > 0 else RED if v < 0 else "") if y else DIM)
            if fits is None:
                r.color(2, AMBER).tooltip(2, "UEX doesn't know this place's landing pads: check your ship fits")
            if here:
                r.color(5, GREEN).tooltip(5, f"{here[1]} buys {made['name']}: price seen {age(here[2])}")
            else:
                r.color(5, DIM)
            if y and time.time() - y[2] > 30 * 86400:
                r.color(6, AMBER)
            rows.append(r)
            score = (bool(here), v or 0, here[0] if here else 0)
            if not best or score > best[0]:
                best = (score, v, [shop["name"]], shop["system"], here)
            elif score == best[0] and shop["name"] not in best[2]:
                best[2].append(shop["name"])     # a tie: name them all, not whichever came first
        name = (" or ".join(best[2][:3]) + (f" (and {len(best[2]) - 3} more)" if len(best[2]) > 3 else "")) if best else ""
        self.best["salvage_refine"] = (best[1], name, bool(best[4])) if best else None
        yld = lambda v: f"{v:+g}% yield" if v is not None else "yield not reported yet"
        bits = []
        if best:
            _s, v, _n, sy, here = best
            bits.append(f"Best place to refine: <b>{_esc(name)}</b> ("
                        + (f"{_esc(sy)}, " if len(best[2]) == 1 else "") + f"{yld(v)})"
                        + (f", and it buys the {_esc(made['name'])} back for <b>{money(here[0])}</b>/SCU, so you "
                           "never haul the load anywhere else." if here else
                           ". No terminal at a refinery has reported buying it: you'll have to haul it to a buyer."))
        if hidden:
            bits.append(f"Hidden, your {pad} ship can't land there (too small, or you marked it): {_esc(', '.join(sorted(set(hidden))))}.")
        return {"tables": {"s_refine": table(cols, rows, sort=(5, "desc"), multi=True,
                                             tips={4: "How much more (or less) refined material this refinery gives "
                                                      "back than the standard (UEX, player-reported)",
                                                   5: "What a terminal at the same station pays for the refined "
                                                      "material: refine and sell there, with no hauling in between"},
                                             empty="No refinery" + (f" in {system}." if system else "."))},
                "html": {"s_refine_note": " ".join(bits + [
                    "Every refinery takes it: yields are UEX's, reported by players, and \"not reported\" only means "
                    "nobody has yet."])}}

    # Hauling: your loads (contracts' crates, or SCU of a commodity) in the ship's cargo grids

    def hauling(self, p):
        c = self.cfg
        opts, vid = self.ship_options(lambda v: v["scu"] >= 1 and "ground vehicle" not in v["roles"], "haul_ship")
        if p and p.get("h_ship") in self.d["vehicles"] and any(o[0] == p["h_ship"] for o in opts):
            vid = p["h_ship"]
        v = self.d["vehicles"].get(vid) or {}
        ship = cargo.find(self.grids.data or {}, v.get("name"), v.get("short"))
        hold = ship["scu"] if ship else v.get("scu") or 0
        rows = (p or {}).get("h_rows")
        rows = [_haul_row(r) for r in (rows if rows is not None else self.controls()["h_rows"]["value"])]
        calc, best, loads, errs = [], (0, -1), [], []
        for i, r in enumerate(rows):
            scu, crates, err = cargo.parse(r["cargo"])
            if err:
                errs.append(f"{_esc(r['name'] or f'Row {i + 1}')}: {_esc(err)}")
            loads.append((scu, crates))
            total = scu or sum(crates)
            pay, mins = num(r["pay"]), num(r["min"])
            never = []
            if ship and total:
                n, never = cargo.trips(ship, (scu, crates))
            else:
                n = math.ceil(total / hold) if hold and total else 1
            hour = 0 if never else mn.per_hour(pay, n * mins)
            calc.append(["won't fit" if never else str(n) if hold and total else "",
                         "" if never or not mins else f"{n * mins:g} min",
                         money(hour) if hour else "", money(pay / total) if total and pay else ""])
            if hour > best[0]:
                best = (hour, i)
        self.best["hauling"] = best[0]
        c.update(haul_contracts=[{k: (int(x) if isinstance(x, float) and x.is_integer() else x) for k, x in r.items()}
                                 for r in rows], haul_ship=vid)
        pic, info = self.haul_picture(v, ship, rows, loads, errs)
        return {"controls": {"h_ship": options(opts, vid)}, "haul": {"calc": calc, "best": best[1]},
                "html": {"h_grid": pic, "h_info": info}}

    def haul_picture(self, v, ship, rows, loads, errs):
        """The picture of the ticked loads in the grids, and what it says, for the right of it."""
        name = _esc(v.get("name") or "this ship")
        if not ship:
            why = ("Downloading the ships' cargo grids…" if self.grids.busy and self.grids.data is None else
                   f"The Star Citizen Wiki has no cargo grid for the {name}" +
                   (" yet (a concept ship, or not flyable)." if v.get("concept") else "."))
            return f'<div class="cargo-none dim">{why}</div>', ""
        on = [i for i, r in enumerate(rows) if r["on"] and (loads[i][0] or loads[i][1])]
        hold, left = cargo.pack(ship, [loads[i] for i in on])
        names = [rows[i]["name"] or f"Load {i + 1}" for i in on]
        top = cargo.biggest(ship)
        grids = ship["grids"]
        out = [f'<h3>{name}</h3><p>{ship["scu"]:,} SCU in {len(grids)} grid{"s" if len(grids) > 1 else ""}, '
               f'crates up to <b>{top} SCU</b>.</p><ul class="cargo-grids">']
        for gi, g in enumerate(grids):
            out.append(f'<li>Hold {gi + 1}: {g["scu"]:,} SCU, {g["w"]} × {g["l"]} cells, {g["h"]} high'
                       f'{", outside" if g["outside"] else ""} · crates up to {max((s for s in cargo.SIZES if cargo.turns(s, g)), default=0)}</li>')
        out.append("</ul>")
        used = hold.scu()
        if not on:
            out.append('<p class="dim">Tick a load in the table below to see it in the hold.</p>')
        elif left:
            want = sum(loads[i][0] or sum(loads[i][1]) for i in on)
            close = (" It's under the ship's SCU, so another arrangement may squeeze it in, but leave room to spare."
                     if want <= ship["scu"] else "")
            out.append(f'<p class="red"><b>Doesn\'t fit:</b> {cargo.mix([s for s, _ in left])} SCU '
                       f'({sum(s for s, _ in left):,} SCU) left over.{close}</p>')
        else:
            out.append(f'<p class="green"><b>Everything fits:</b> {used:,} of {ship["scu"]:,} SCU, '
                       f'{ship["scu"] - used:,} SCU free.</p>')
        for k, i in enumerate(on):
            mine = [pl[7] for pl in hold.placed if pl[8] == k]
            out.append(f'<div class="cargo-load"><i style="background:{cargo.COLOURS[k % len(cargo.COLOURS)]}"></i>'
                       f'<b>{_esc(names[k])}</b>: ')
            if loads[i][0]:
                buy = cargo.steps(mine)
                out.append(f'{loads[i][0]:,} SCU as {cargo.mix(mine) or "nothing"}.')
                if buy:
                    out.append("<br>At the terminal: " + ", then ".join(
                        f"buy {scu:,} SCU with <b>max crate {s}</b>" for scu, s in buy) + ".")
            else:
                out.append(f'{cargo.mix(loads[i][1])} SCU crates' +
                           ("" if len(mine) == len(loads[i][1]) else f', <span class="red">{len(loads[i][1]) - len(mine)} don\'t fit</span>') + ".")
            out.append("</div>")
        if on:
            out.append('<p class="dim">Load each hold\'s floor first, biggest crates first, then the layers above '
                       '(↑ marks the top of a crate standing on the layer below). This is one way it all fits; '
                       'any arrangement with the same crates works.</p>')
        out += [f'<p class="red">{e}</p>' for e in errs]
        out.append(f'<p class="dim">Grid sizes: Star Citizen Wiki, from the game files'
                   f'{" (" + _esc(ship["version"]) + ")" if ship.get("version") else ""}.</p>')
        return cargo.svg(ship, hold, names), "".join(out)

    # Buy orders

    def buy_orders(self, p, first):
        c = self.cfg
        fd = self.finder.d
        if not fd:
            return {"text": {"o_note": "Waiting for the Item finder to load…"}}
        if self.o_ver != (self.finder.job.ver, self.market.ver):
            self.o_rows = orders(fd, fd["market"])
            self.o_ver = (self.finder.job.ver, self.market.ver)
        sections = sorted({o["cat"].split(" · ")[0] for o in self.o_rows if o["cat"]})
        systems = sorted({r["shop"]["system"] for e in fd["items"].values() for r in e["shops"] if r["shop"]["system"]})
        if p:
            c.update(orders_search=p.get("o_search", ""), orders_way=p.get("o_way", ""), orders_odd=bool(p.get("o_odd")))
            for k in ("section", "system"):
                if f"o_{k}" in p:
                    c[f"orders_{k}"] = p.get(f"o_{k}") or ""
        sec = c.get("orders_section", "") if c.get("orders_section", "") in sections else ""
        self.o_system = c.get("orders_system", "") if c.get("orders_system", "") in systems else ""
        words = c.get("orders_search", "").strip().lower().split()
        way, odd = c.get("orders_way", "loot"), c.get("orders_odd", False)
        rows, self.o_shown = [], []
        for o in self.o_rows:
            pp = o["post"]
            if o["odd"] and not odd:
                continue
            if way == "none" and o["ways"] or way and way != "none" and way not in o["ways"]:
                continue
            if sec and not o["cat"].startswith(sec):
                continue
            if words and not matches(words, f"{o['name']} {pp['title']} {o['cat']} {pp['about']}"):
                continue
            loot = self.loot_rows(o["e"]) if "loot" in o["ways"] else []
            shops = self.shop_rows(o["e"])
            top = max(loot, key=lambda r: r["chance"], default=None)
            cheap = min(shops, key=lambda r: r["buy"], default=None)
            place = (f"{top['name']} ({pct(top['chance'])})" if top
                     else f"{cheap['shop']['name']} ({money(cheap['buy'])})" if cheap and "shop" in o["ways"] else "")
            unit = "" if pp["unit"] == "unit" else f" / {pp['unit']}"
            total = pp["price"] * pp["stock"] if pp["price"] and pp["stock"] else 0
            row = Row([o["name"], money(pp["price"]) + unit if pp["price"] else "make an offer",
                       f"{pp['stock']:,}" if pp["stock"] else "", money(total) if total else "",
                       f"Q{pp['quality']}+" if pp["quality"] else "", ", ".join(o["ways"]) or "?", place,
                       money(o["profit"]) if o["profit"] is not None else "", pp["user"], age(pp["added"])],
                      id=len(self.o_shown))
            self.o_shown.append(o)
            row.key(1, pp["price"]).key(2, pp["stock"]).key(3, total).key(4, pp["quality"])
            row.key(7, o["profit"] if o["profit"] is not None else -1e15).key(9, -pp["added"])
            row.right(1, 2, 3, 7)
            if o["odd"]:
                row.color(1, AMBER)
                row.tooltip(1, "Odd post: " + o["odd"])
            if "loot" in o["ways"]:
                row.color(5, GREEN)
            if not o["ways"]:
                row.color(5, DIM)
            if o["profit"] is not None and o["profit"] > 0:
                row.color(7, GREEN)
            row.tooltip(0, pp["title"])
            rows.append(row)
        best = None
        for o in self.o_rows:
            pp = o["post"]
            if "loot" in o["ways"] and not o["odd"] and pp["price"] and (not best or pp["price"] > best[1]):
                best = (o["name"], pp["price"], "" if pp["unit"] == "unit" else f" / {pp['unit']}")
        self.best["orders"] = best
        n_odd = sum(1 for o in self.o_rows if o["odd"])
        oldest = min((o["post"]["added"] for o in self.o_rows), default=0)
        out = {"controls": {"o_section": options([("", "All categories")] + [(s, s) for s in sections], sec),
                            "o_system": options([("", "Any system")] + [(s, s) for s in systems], self.o_system)},
               "tables": {"orders": table(["Wanted", "Pays", "Wants", "Total", "Quality", "Get it by", "Best place",
                                           "Shop margin", "Buyer", "Posted"], rows, sort=(1, "desc"),
                                          tips={1: "What the buyer pays, per unit unless it says otherwise",
                                                2: "How many they want, where they say",
                                                4: "The lowest quality they'll take, where they say (crafted and mined "
                                                   "items have a quality up to 1000)",
                                                6: "The likeliest loot place in the system you picked, or else the "
                                                   "cheapest shop",
                                                7: "What they pay less the cheapest shop price: buy it there and sell it on"},
                                          empty="No buy posts match these filters.")},
               "text": {"o_note": f"{len(rows)} of {len(self.o_rows)} buy posts shown  ·  {n_odd} odd, "
                                  + ("shown in amber" if odd else "hidden") +
                                  f"  ·  posts from UEX's marketplace, the newest 500, back to {age(oldest)}  ·  "
                                  "loot from Loot Verse; spawns are random, so it may not be there. Agree the trade with "
                                  "the buyer on UEX before you go."}}
        if rows:
            out["select"] = {"orders": "first"}
        merge(out, self.pick_order(None))
        return out

    def loot_rows(self, e):
        if not e or not e["spots"]:
            return []
        s = self.o_system
        return [r for r in lootplaces.rows(self.finder.d["spots"], e["spots"])[0] if not s or not r["sys"] or r["sys"] == s]

    def shop_rows(self, e):
        s = self.o_system
        return [r for r in (e["shops"] if e else []) if r["buy"] > 0 and not r.get("per") and (not s or r["shop"]["system"] == s)]

    def do_pick(self, p):
        if p.get("table") == "missions":
            return self.show_mission(p.get("id"))
        if p.get("table") == "orders":
            try:
                return self.pick_order(self.o_shown[int(p.get("id"))])
            except (TypeError, ValueError, IndexError):
                return self.pick_order(None)
        if p.get("table") == "n_ores" and self.mine_uex.data:
            try:
                o = self.n_shown[int(p.get("id"))]
            except (TypeError, ValueError, IndexError):
                return {}
            out = self.pick_ore(o, self.mine_uex.data)
            out["page"] = {"nways": "where"}
            return out
        return {}

    def show_mission(self, i):
        try:
            m = self.m_shown[int(i)]
        except (TypeError, ValueError, IndexError):
            return {"html": {"m_info": ""}}
        bits = [f"<b>{_esc(m['title'])}</b>"]
        facts = [x for x in (m["giver"], m["type"], ", ".join(m["systems"]),
                             f"needs {m['rank']} ({m['rep']:,} rep with {m['faction']})" if m["rank"] else "",
                             f"about {m['minutes']:g} min" if m["minutes"] else "",
                             "combat" if m["combat"] else "") if x]
        bits.append(_esc(" · ".join(facts)))
        if m["hauling"]:
            bits.append("Carry: " + _esc(", ".join(dict.fromkeys(m["hauling"]))))
        if m["description"]:
            bits.append(_esc(m["description"]).replace("\n", "<br>"))
        return {"html": {"m_info": "<br>".join(bits)}}

    def way_tables(self, loot, shops, make):
        return {"o_loot": table(["Loot place", "Where", "System", "Chance there", "Found in"], loot, sort=(3, "desc"),
                                tips={3: "Chance at least one of its loot spots has the item (Loot Verse)"}),
                "o_shops": table(["Shop", "System", "Price", "Price seen"], shops, sort=(2, "asc")),
                "o_make": table(["Material", "Per craft", "Cheapest to buy at", "Price / SCU", "Cost", "Mine its ore at",
                                 "Or loot at"], make, sortable=False,
                                tips={2: "The cheapest trade terminal selling it (UEX, player-reported)",
                                      5: "Moons, planets and places UEX lists for it or its ore",
                                      6: "Likeliest loot place (Loot Verse)"})}

    def pick_order(self, o):
        if not o:
            return {"html": {"o_info": "Pick a post to see how to get the item and where."},
                    "tables": self.way_tables([], [], []), "show": {"o_open": False, "o_finder": False}}
        p, e = o["post"], o["e"]
        unit = "" if p["unit"] == "unit" else f" per {p['unit']}"
        bits = [f"<b>{_esc(p['user'])}</b> wants <b>{_esc(o['name'])}</b>"
                + (f" ×{p['stock']:,}" if p["stock"] else "")
                + (f" for <b>{money(p['price'])}</b>{unit}" if p["price"] else ", make an offer")
                + (f" · quality {p['quality']} or better" if p["quality"] else "")
                + (f" · wants it {_esc(p['source'].replace('_', ' '))}" if p["source"] else "")
                + (f" · {_esc(' · '.join(x for x in (p['location'], p['system']) if x))}"
                   if p["location"] or p["system"] else "")
                + f" · posted {age(p['added'])}"]
        if p["title"] != o["name"]:
            bits.append(f"<i>{_esc(p['title'])}</i>")
        about = " · ".join(x.strip() for x in p["about"].splitlines() if x.strip())
        if about and about != p["title"]:
            bits.append(f"<span class='dim'>{_esc(about[:300] + ('…' if len(about) > 300 else ''))}</span>")
        if o["crafted"] and "craft" not in o["ways"]:
            bits.append("<span class='dim'>They want it crafted (or a quality), and no blueprint for it is known this "
                        "patch</span>")
        how = []
        if "loot" in o["ways"]:
            how.append("<b>Loot it</b>: places below, likeliest first")
        if "shop" in o["ways"]:
            s = o["shop"]
            how.append(f"<b>Buy it</b> at {_esc(s['shop']['name'])} ({_esc(s['shop']['system'])}) for "
                       f"{money(s['buy'])} and sell it on" + (f" for {money(o['profit'])} more" if o["profit"] else ""))
        m = self.mats.data
        mats = materials(m, self.finder.d["spots"], e["craft"]["ingredients"]) if "craft" in o["ways"] and m else []
        if "craft" in o["ways"]:
            c = e["craft"]
            cost = sum(x["amount"] * x["buy"]["price"] for x in mats if x["scu"] and x["buy"])
            whole = bool(mats) and all(x["scu"] and x["buy"] for x in mats)
            how.append("<b>Craft it</b>: " + ("default blueprint" if c["default"] else
                                              f"blueprint from {c['missions']} mission{'s' if c['missions'] != 1 else ''}"
                                              if c["missions"] else "blueprint from an event")
                       + (f"; materials about {money(cost)} at trade terminals"
                          + (f", so {money(p['price'] - cost)} margin" if p["price"] and p["unit"] == "unit" else "")
                          if whole and cost else "") + " (see Make it)"
                       + (f". They want quality {p['quality']}: that takes ore of about that quality, which you mine "
                          "and refine, as terminals sell it at a set quality" if p["quality"] else ""))
            if c["from"] and not c["default"]:
                bits.append("Blueprint from: " + _esc("; ".join(f"{t} ({g}{', ' + s if s else ''})"
                                                                 for g, t, s in c["from"][:4]))
                            + (f" and {len(c['from']) - 4} more" if len(c["from"]) > 4 else ""))
        if "mine" in o["ways"]:
            how.append("<b>Mine or harvest it</b>" + (" (it's a harvestable)" if "Harvest" in o["cat"] else ""))
        if not how:
            how.append("<span class='dim'>Not matched to a known item, or no way to get it is known: check the post "
                       "on UEX</span>")
        bits.append(" · ".join(how))
        if o["odd"]:
            bits.append(f"<span class='amber'>Odd post: {_esc(o['odd'])}</span>")

        loot = []
        for r in self.loot_rows(e):
            row = Row([r["name"], r["where"] or "Space / system-wide" if r["sys"] else r["where"], r["sys"] or "any",
                       pct(r["chance"]), ", ".join(r["kinds"])]).key(3, r["chance"]).right(3)
            if r["chance"] >= 0.5:
                row.color(3, GREEN)
            if not r["sys"]:
                row.color(0, DIM)
            loot.append(row)
        shops = []
        for r in self.shop_rows(e):
            row = Row([r["shop"]["name"], r["shop"]["system"], money(r["buy"]), age(r["updated"])])
            row.key(2, r["buy"]).key(3, -r["updated"]).right(2)
            if time.time() - r["updated"] > 60 * 86400:
                row.color(3, AMBER)
            shops.append(row)
        make = []
        for x in mats:
            b = x["buy"]
            amt = (f"{x['amount']:g} SCU" if x["scu"] else f"{x['amount']:g}×") if x["amount"] else ""
            cost = x["amount"] * b["price"] if b and x["scu"] else 0
            row = Row([x["name"], amt, f"{b['shop']['name']} ({b['shop']['system']})" if b else "",
                       money(b["price"]) if b else "", money(cost) if cost else "",
                       ", ".join(x["mine"][:8]) + (f" +{len(x['mine']) - 8} more" if len(x["mine"]) > 8 else ""),
                       f"{x['loot']['name']} ({pct(x['loot']['chance'])})" if x["loot"] else ""]).right(1, 3, 4)
            row.tooltip(5, "\n".join(x["mine"]))
            if b and time.time() - b["updated"] > 60 * 86400:
                row.color(3, AMBER)
            make.append(row)
        if "craft" in o["ways"] and m is None:
            make.append(Row(["Loading materials from UEX…"]))
        elif "craft" in o["ways"] and not m:
            make.append(Row(["Couldn't download materials from UEX"]))
        out = {"html": {"o_info": "<br>".join(bits)}, "tables": self.way_tables(loot, shops, make),
               "show": {"o_open": True, "o_finder": bool(e)},
               "data": {"o_url": listing_url(p), "o_item": e["name"] if e else ""}}
        page = "loot" if "loot" in o["ways"] else "shops" if "shop" in o["ways"] else "make" if "craft" in o["ways"] else ""
        if page:
            out["page"] = {"oways": page}
        if "craft" in o["ways"] and m is None:
            out["poll"] = 1500
        return out

    # Mining

    def strata(self):
        s = self.mine_strata.data or {}
        return {} if s.get("error") else s

    def mining(self, p):
        c = self.cfg
        u = self.mine_uex.data
        if not u:
            err = self.mine_uex.err
            return {"html": {"n_note": _esc(f"Couldn't download ore prices from UEX: {err}. Check your connection, "
                                            "then Refresh." if err else "Loading ore prices from UEX…")}}
        s = self.strata()
        systems = sorted({x["system"] for x in (s.get("locations") or {}).values() if x["system"]}
                         | {t["system"] for t in u["terminals"].values() if t["system"]})
        if p and "n_kind" in p:
            c.update(mining_search=p.get("n_search", ""), mining_kind=p.get("n_kind", "ship"))
            if "n_system" in p:
                c["mining_system"] = p.get("n_system") or ""
        system = c.get("mining_system", "") if c.get("mining_system", "") in systems else ""
        kind = c.get("mining_kind", "ship")
        words = c.get("mining_search", "").strip().lower().split()
        every = mining.ores(u, s, system)
        kinds = [o for o in every if not s or not kind or o["kind"] == kind]
        shown = [o for o in kinds if not words or matches(words, f"{o['full']} {o['rarity']}")]
        best_value = max((o["value"] for o in shown), default=0)
        rows, self.n_shown = [], []
        for o in shown:
            sell = o["sell_refined"] if o["how"] == "refined" else o["sell_raw"]
            y = o["yields"][0] if o["refined"] and o["yields"] else None
            ties = [x["shop"]["name"] for x in o["yields"] if x["bonus"] == y["bonus"]] if y else []
            w = (o["where"] or [None])[0]
            if w:
                place = f"{w['name']} ({pct(w['share'])})"
            elif o["places"]:
                place = o["places"][0] + (f" +{len(o['places']) - 1} more" if len(o["places"]) > 1 else "")
            else:
                place = ""
            row = Row([o["name"], mining.kind_label(o["kind"]), o["rarity"], money(o["value"]) if o["value"] else "",
                       o["how"], f"{sell['shop']['name']} ({sell['shop']['system']})" if sell else "",
                       (f"{ties[0]}" + (f" +{len(ties) - 1} more" if len(ties) > 1 else "") + f" ({y['bonus']:+g}%)")
                       if y else "", place,
                       f"{o['sig']:,}" if o["sig"] else "",
                       f"{o['instability']:g}" if o["instability"] is not None else "",
                       f"{o['resistance']:g}" if o["resistance"] is not None else ""], id=len(self.n_shown))
            self.n_shown.append(o)
            row.key(2, mining.RARITY.get(o["rarity"], 0)).key(3, o["value"]).key(6, y["bonus"] if y else -999)
            row.key(7, w["share"] if w else -1).key(8, o["sig"] or 0).key(9, o["instability"] or 0)
            row.key(10, o["resistance"] or 0).right(3, 8, 9, 10)
            if o["value"] and o["value"] == best_value:
                row.color(3, GREEN)
            if not o["value"]:
                row.color(0, DIM)
            if sell:
                row.tooltip(5, f"Price seen {age(sell['updated'])}" + (f" · buys up to {sell['demand']:,} SCU"
                                                                        if sell["demand"] else ""))
                if time.time() - sell["updated"] > 30 * 86400:
                    row.color(5, AMBER)
            if len(ties) > 1:
                row.tooltip(6, f"All {y['bonus']:+g}%:\n" + "\n".join(ties))
            if o["where"]:
                row.tooltip(7, "\n".join(f"{x['name']} ({x['system']}): {pct(x['share'])}" for x in o["where"][:12]))
            rows.append(row)

        # Where to mine: places by worth, each with its ores
        plc = []
        spots = mining.places(kinds, s) if s else []
        if words:
            spots = [x for x in spots if any(matches(words, f"{o['full']} {o['rarity']}") for o, _sh in x["ores"])]
        for x in spots[:400]:
            g = Row([x["name"], x["system"], mining.type_label(x["type"]), money(x["worth"]) if x["worth"] else "",
                     ", ".join(f"{o['name']} {pct(sh)}" for o, sh in x["ores"][:3])])
            g.key(3, x["worth"]).right(3)
            if len(x["names"]) > 1:
                g.tooltip(0, "\n".join(x["names"][:40]) + (f"\n…and {len(x['names']) - 40} more"
                                                            if len(x["names"]) > 40 else ""))
            for o, sh in x["ores"]:
                k = Row([o["name"], "", f"{pct(sh)} of the rocks", money(sh * o["value"]) if o["value"] else "",
                         f"{money(o['value'])} / SCU {o['how']}" if o["value"] else "no price on UEX"])
                k.key(3, sh * o["value"]).right(3)
                if not o["value"]:
                    k.color(4, DIM)
                g.add(k)
            plc.append(g)
        top = next((o for o in sorted(kinds, key=lambda o: -o["value"]) if o["value"]), None)
        self.best["mining"] = (top["name"], top["value"], spots[0]["name"] if spots else "") if top else None

        if not c.get("strata_key"):
            key_note = (f"Add a free <a href='{mining.STRATA_KEYS}' target='_blank' rel='noopener'>Strata API key</a> "
                        "(Strata key…) to see where each ore is and which places have the richest rocks.")
        elif self.mine_strata.busy and not s:
            key_note = "Downloading where each ore is from Strata…"
        elif (self.mine_strata.data or {}).get("error"):
            key_note = f"<span class='amber'>{_esc(self.mine_strata.data['error'])}</span>"
        else:
            key_note = (f"Ores and where they are: <a href='{mining.STRATA_SITE}' target='_blank' rel='noopener'>"
                        f"{_esc(s.get('attribution') or mining.ATTRIBUTION)}</a>.")
        unit = (" Hand and ROC ores are priced per SCU like the rest, but you carry them in far smaller amounts."
                if kind != "ship" else "")
        out = {"controls": {"n_system": options([("", "Any system")] + [(x, x) for x in systems], system)},
               "tables": {"n_ores": table(["Ore", "Mined by", "Rarity", "Sells for / SCU", "Sold", "Best buyer",
                                           "Best refinery", "Best place", "Signature", "Instability", "Resistance"],
                                          rows, sort=(3, "desc"),
                                          tips={3: "The best price a trade terminal pays per SCU (UEX, player-reported): "
                                                   "refined where it's refined, else raw",
                                                4: "Refined at a refinery first, or sold raw as it comes out of the rock",
                                                6: "The refinery with the best yield bonus for this ore (UEX)",
                                                7: "Where the most of the rocks hold it (Strata)",
                                                8: "What it shows on your scanner (Strata)",
                                                9: "How unstable a rock with it is to crack: higher is harder (Strata)",
                                                10: "How hard its rock is to break (Strata)"},
                                          empty="No ores match these filters."),
                          "n_places": table(["Place", "System", "Type", "Rocks worth / SCU", "Best ores"], plc,
                                            sort=(3, "desc"), tree=True,
                                            tips={3: "Each ore's share of the rocks there times what it sells for, "
                                                     "added up. A rough guide for comparing places: rocks also hold "
                                                     "inert material"},
                                            empty="Needs a Strata key." if not s else "No places match these filters.")},
               "html": {"n_note": f"{len(rows)} ores · prices and refinery yields from UEX, reported by players · "
                                  + key_note + unit}}
        if rows:
            top_i = max(range(len(self.n_shown)), key=lambda i: self.n_shown[i]["value"])     # the table starts by price
            want = next((i for i, o in enumerate(self.n_shown) if o["full"] + o["kind"] == self.n_pick), top_i)
            out["select"] = {"n_ores": want}
            merge(out, self.pick_ore(self.n_shown[want], u))
        else:
            merge(out, self.pick_ore(None, u))
        return out

    def pick_ore(self, o, u):
        empty = {"tables": {"n_where": table(["Place", "System", "Kind of place", "Share of the rocks", "Amount"], []),
                            "n_refine": table(["Refinery", "System", "Yield bonus", "Seen"], []),
                            "n_sell": table(["Buyer", "System", "Sold", "Price / SCU", "Buys up to", "Price seen"], [])},
                 "labels": {"n_where_l": "Where it is", "n_refine_l": "Refine and sell"}}
        if not o:
            return empty
        self.n_pick = o["full"] + o["kind"]
        where = []
        for w in o["where"] or []:
            r = Row([w["name"], w["system"], w["group"], pct(w["share"]), w["tier"]])
            r.key(3, w["share"]).right(3)
            if w["rank"] >= 100:
                r.color(3, GREEN)
            where.append(r)
        if o["where"] is None:
            where = [Row([x, "", "", "", ""]) for x in o["places"]] or [Row(["UEX doesn't say where it's found"])]
        refine = []
        for y in o["yields"] if o["refined"] else []:
            r = Row([y["shop"]["name"], y["shop"]["system"], f"{y['bonus']:+g}%", age(y["updated"])])
            r.key(2, y["bonus"]).key(3, -y["updated"]).right(2)
            r.color(2, GREEN if y["bonus"] > 0 else RED if y["bonus"] < 0 else "")
            refine.append(r)
        sell = []
        for what, m, prices in (("refined", o["refined"], u["refined"]), ("raw", o["raw"], u["raw"])):
            rows = (prices.get(m["id"]) or (u["refined"].get(m["id"]) if what == "raw" else None) or []) if m else []
            for price, tid, up, demand in rows:
                t = u["terminals"].get(tid)
                if not t or self.cfg.get("mining_system") and t["system"] != self.cfg.get("mining_system"):
                    continue
                r = Row([t["name"], t["system"], what, money(price), f"{demand:,} SCU" if demand else "", age(up)])
                r.key(3, price).key(4, demand).key(5, -up).right(3, 4)
                if time.time() - up > 30 * 86400:
                    r.color(5, AMBER)
                sell.append(r)
        out = {"tables": {"n_where": table(["Place", "System", "Kind of place", "Share of the rocks", "Amount"], where,
                                           sort=(3, "desc") if o["where"] is not None else None,
                                           tips={3: "Share of the rocks there that hold it (Strata)",
                                                 4: "Strata's band for that share, from Negligible to Pure"},
                                           empty="Not found in this system."),
                          "n_refine": table(["Refinery", "System", "Yield bonus", "Seen"], refine, sort=(2, "desc"),
                                            tips={2: "How much more (or less) refined ore this refinery gives back "
                                                     "than the standard (UEX, player-reported)"},
                                            empty="Sold raw: no refining needed." if not o["refined"]
                                            else "No refinery yields reported."),
                          "n_sell": table(["Buyer", "System", "Sold", "Price / SCU", "Buys up to", "Price seen"], sell,
                                          sort=(3, "desc"), empty="No buyer has reported a price.")},
               "labels": {"n_where_l": f"Where {o['name']} is", "n_refine_l": f"Refine and sell {o['name']}"}}
        return out

    def do_strata_form(self, p):
        k = self.cfg.get("strata_key", "")
        return {"form": {"has": bool(k), "masked": f"{k[:6]}…{k[-4:]}" if len(k) > 12 else ("set" if k else ""),
                         "url": mining.STRATA_KEYS}}

    def do_save_strata_key(self, p):
        k = str(p.get("key") or "").strip()
        if k:
            if not k.startswith("celd_"):
                return {"message": "That doesn't look like a Strata key: they start with celd_"}
            why = mining.check_key(k)
            if why:
                return {"message": why}
        self.cfg["strata_key"] = k
        self.save()
        if k:
            self.mine_strata.start(True)
        else:
            self.mine_strata.data = {}
            self.mine_strata.ver += 1
        out = self.do_fill({"_changed": "n_kind"})
        out["message"] = ("Strata key saved. Downloading where each ore is (a few seconds)…" if k
                          else "Strata key removed.")
        return out

    # Refinery jobs (typed in by hand)

    def ref_jobs(self):
        js = self.cfg.get("refinery_jobs")
        if not isinstance(js, list):
            js = self.cfg["refinery_jobs"] = []
        return js

    def due(self):
        """The jobs still at a refinery, for the page to say when each is ready: [[key, ready, where, what]]."""
        return [[f"{j['id']}:{int(j['ready'])}", j["ready"], j["where"], rf.label(j) or "Your job"]
                for j in self.ref_jobs() if not j.get("done")]

    def refinery(self, p):
        c, now = self.cfg, time.time()
        if p and "r_done" in p:
            c["refinery_show_done"] = bool(p["r_done"])
        if p and "r_auto" in p:
            c["refinery_auto"] = bool(p["r_auto"])
        if p and "r_recycle" in p:
            c["refinery_recycle"] = bool(p["r_recycle"])
        show_done = c.get("refinery_show_done", False)
        u = self.mine_uex.data or {}
        prices, terms = u.get("refined") or {}, u.get("terminals") or {}
        rows, ready, worth_all, scu, collected = [], [], 0, 0, 0
        for j in self.ref_jobs():
            if j.get("done"):
                collected += 1
                if not show_done:
                    continue
            val, lines = rf.worth(j["items"], prices, terms, j.get("system", ""))
            done, is_ready = bool(j.get("done")), j["ready"] <= now
            status = "Collected" if done else ("Ready to collect" if is_ready else rf.left(j["ready"], now))
            at = time.strftime("%a %H:%M", time.localtime(j["ready"]))
            r = Row([j["where"], j.get("system", ""), rf.label(j), j.get("method", ""), status, at, money(j["cost"]) if j["cost"] else "",
                     money(val) if val is not None else "", money(val - j["cost"]) if val is not None else "",
                     j.get("note", "")], id=j["id"])
            r.key(4, (2 if done else 0 if is_ready else 1) * 10 ** 11 + j["ready"]).key(5, j["ready"])
            r.key(6, j["cost"]).key(7, val or 0).key(8, (val - j["cost"]) if val is not None else -10 ** 12)
            r.right(4, 6, 7, 8)
            if lines:
                r.tooltip(7, "\n".join(lines + ["Best price players have reported, in the refinery's system "
                                                "if anyone there buys it"]))
            if done:
                r.cls = "dim"
            elif is_ready:
                r.color(4, GREEN).bold(4)
                ready.append(j["where"])
            if not done:
                worth_all += val or 0
                scu += sum(it["scu"] for it in j["items"])
            rows.append(r)
        waiting = sum(1 for j in self.ref_jobs() if not j.get("done"))
        bits = []
        if waiting:
            bits.append(f"{waiting} job{'s' if waiting != 1 else ''} at refineries"
                        + (f", {scu:,.0f} SCU" if scu else "")
                        + (f", worth about <b>{money(worth_all)}</b>" if worth_all else "") + ".")
        if ready:
            bits.append(f"Ready to collect at <b>{_esc(', '.join(dict.fromkeys(ready)))}</b>.")
        if collected and not show_done:
            bits.append(f"{collected} collected job{'s' if collected != 1 else ''} hidden.")
        if c.get("refinery_auto", True):
            bits.append("With <b>Read screenshots</b> on, take a screenshot of a refinery's work order (Win+Shift+S, "
                        "Win+Print Screen, or the game's own with HDR off) and the job is added here, or filled in if "
                        "it's already on the list. Its input and cost aren't on that screen: add them with Edit.")
            if self.shot_note:
                bits.append(_esc(self.shot_note) + ".")
        else:
            bits.append("The game doesn't share refinery jobs, so put each in as you start it: time left counts down "
                        "from when you save it.")
        bits.append("Pick one and click Collected when you've picked it up.")
        return {"tables": {"r_jobs": table(["Refinery", "System", "Materials", "Method", "Time left", "Ready at",
                                            "Cost", "Worth", "Profit", "Note"], rows, sort=(4, "asc"), multi=True,
                                           tips={7: "What the refined materials sell for at the best price reported "
                                                    "(UEX): a guess, as prices move. Empty until the job has an "
                                                    "amount in SCU: add it with Edit once you know it",
                                                 8: "Worth less what the job cost"},
                                           empty="No refinery jobs yet. Start one in the game, then click Add job "
                                                 "and put in where it is and the time left.")},
                "html": {"r_note": " ".join(bits)},
                "data": {"r_due": self.due()}}

    def do_jobs(self, p):
        """The jobs alone, for the page to keep time left moving without filling the whole tab. Never changes
        the page's switches: the page's first call comes before its checkboxes show the saved settings, and
        sending them unticked turned Read screenshots off at every start."""
        out = self.refinery({})
        self.cfg.save()
        return merge(out, self.summary())

    def do_job_form(self, p):
        u = self.mine_uex.data or {}
        refs = u.get("refineries") or {}
        mats = sorted(((m["id"], m["name"]) for m in u.get("minerals") or [] if m["refined"] and m["name"]),
                      key=lambda x: x[1].lower())
        job = next((dict(j) for j in self.ref_jobs() if j["id"] == p.get("id")), None)
        if job:
            s = max(0, job["ready"] - time.time())
            mins = int(-(-s // 60))
            job["hours"], job["minutes"] = mins // 60, mins % 60
        return {"form": {"refineries": [[tid, f"{r['name']}  ({r['system']})" if r["system"] else r["name"]]
                                        for tid, r in sorted(refs.items(), key=lambda x: x[1]["name"].lower())],
                         "materials": mats, "methods": rf.METHODS, "job": job}}

    def do_save_job(self, p):
        js = self.ref_jobs()
        old = next((j for j in js if j["id"] == p.get("id")), None) if p.get("id") else None
        ref = ((self.mine_uex.data or {}).get("refineries") or {}).get(str(p.get("refinery") or ""))
        if ref:
            p = dict(p, where=ref["name"], system=ref["system"])
        else:
            same = old and old.get("where") == str(p.get("where") or "").strip()
            p = dict(p, refinery=old.get("refinery", "") if same else "", system=old.get("system", "") if same else "")
        job, why = rf.parse(p, old=old)
        if not job:
            return {"message": why}
        if old:
            js[js.index(old)] = job
        else:
            js.append(job)
        self.save()
        return merge(merge(self.refinery({}), self.summary()), {"select": {"r_jobs": job["id"]}})

    def do_job_collect(self, p):
        """Collected: marks the picked jobs picked up; if they all were already, takes that back."""
        ids = {str(i) for i in p.get("sel") or []}
        picked = [j for j in self.ref_jobs() if j["id"] in ids]
        undo = bool(picked) and all(j.get("done") for j in picked)
        for j in picked:
            j["done"] = not undo
        self.save()
        return merge(self.refinery({}), self.summary())

    def do_job_remove(self, p):
        ids = {str(i) for i in p.get("sel") or []}
        self.cfg["refinery_jobs"] = [j for j in self.ref_jobs() if j["id"] not in ids]
        self.save()
        return merge(self.refinery({}), self.summary())

    # Summary line at the top of the tab

    def summary(self):
        b = self.best
        bits = [live] if (live := self.live_income()) else []
        if self.trade and self.trade.routes:
            t = self.trade.routes[0]     # the best one for the ship, budget and sort on Trade routes
            bits.append(f"Trading: <b>{_esc(t.commodity['name'])}</b> to {_esc(t.dest['name'])}, "
                        f"<b>{money(t.profit)}</b> a trip")
        if b["salvage"]:
            r = b.get("salvage_refine")
            bits.append(f"Salvage: <b>{money(b['salvage'])}</b>/h at the best buyer"
                        + (f", refine{' and sell' if r[2] else ''} at <b>{_esc(r[1])}</b>" + (f" ({r[0]:+g}%)" if r[0] is not None else "")
                           if r else ""))
        if b["hauling"]:
            bits.append(f"Hauling: <b>{money(b['hauling'])}</b>/h on your best contract")
        if b["orders"]:
            bits.append(f"Loot for a player: <b>{_esc(b['orders'][0])}</b> ({money(b['orders'][1])}{b['orders'][2]})")
        if b["mining"]:
            name, value, where = b["mining"]
            bits.append(f"Mining: <b>{_esc(name)}</b> ({money(value)}/SCU)"
                        + (f", richest rocks at <b>{_esc(where)}</b>" if where else ""))
        jobs = [j for j in self.ref_jobs() if not j.get("done")]
        if jobs:
            now = time.time()
            n = sum(1 for j in jobs if j["ready"] <= now)
            nxt = min((j["ready"] for j in jobs if j["ready"] > now), default=None)
            bits.append("Refinery: " + ", ".join(
                ([f"<b>{n} ready</b>"] if n else []) + ([f"next in {rf.left(nxt, now)}"] if nxt else [])))
        if b["type"]:
            bits.append(f"Best-paying contracts listed: <b>{_esc(b['type'][0])}</b> (up to {money(b['type'][1])})")
        return {"html": {"summary": "  ·  ".join(bits)}}

    def do_refresh(self, p):
        self.job.start(True)
        self.mine_uex.start(True)
        if self.cfg.get("strata_key"):
            self.mine_strata.start(True)
        if self.finder.d:
            self.market.start(True)
        return {}

    def do_posts(self, p):
        """Refresh posts: the marketplace again (the rest comes from the Item finder)."""
        if not self.finder.d:
            return {}
        self.market.start(True)
        return {"text": {"o_note": "Downloading UEX marketplace posts…"}}
