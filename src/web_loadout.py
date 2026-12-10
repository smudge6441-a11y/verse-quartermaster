"""Ship loadout tab, for the web page: an Erkul-style calculator. Pick a ship, pick a hardpoint, pick
a part for it, and see what the build adds up to next to the stock ship and what it costs in shops.
Each ship's changes are kept in the settings, so a build is still there next time."""

import os
import threading

import loadout as lo
import loadout_data as data
from crafting import DIM, GREEN, RED, _esc
from fleet import norm
from game_live import LIVE
from web_common import SEPARATOR, Config, Job, Row, View, liveries, merge, options, table

if os.name == "nt":
    CONFIG = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "sc-loadout", "config.json")
else:
    CONFIG = os.path.expanduser("~/.config/sc-loadout/config.json")


def aUEC(v):
    return f"{v:,.0f} aUEC"


def n0(v):
    return f"{v:,.0f}" if v else ""


def counted(names):
    return lo.counted(list(names))


class LoadoutView(View):
    name = "loadout"

    def __init__(self, fleet_view=None):
        super().__init__(Config(CONFIG))
        self.fleet = fleet_view
        self.job = Job("loadout", lambda force, progress: data.Data().load(force=force, progress=progress))
        self.jobs = [self.job]
        self.ship = None            # the picked ship with every hardpoint (fetched once per ship)
        self.loading, self.ship_err = None, ""
        self.sel = None             # the picked hardpoint's path

    @property
    def d(self):
        return self.job.data

    def status(self):
        self.follow_game()
        return super().status()

    def follow_game(self):
        """Star Citizen 5.0 telemetry: sit in a ship in game and it's picked here (once per boarding,
        so one you pick by hand stays until you board another)."""
        cls = LIVE.seated()
        if not self.d or cls == getattr(self, "_seen", None):
            return
        self._seen = cls
        v = cls and next((v for v in self.d.vehicles if v["class_name"].lower() == cls.lower()), None)
        if v and self.cfg.get("ship") != v["uuid"]:
            self.cfg["ship"] = v["uuid"]
            self.sel = None
            self.save()
            self.extra_ver = getattr(self, "extra_ver", 0) + 1

    # ---------------------------------------------------------- settings

    def controls(self):
        return {"shops_only": {"value": self.cfg.get("shops_only", False)}}

    def changes(self):
        return (self.cfg.get("builds") or {}).get(self.cfg.get("ship", ""), {})

    def set_changes(self, ch):
        builds = dict(self.cfg.get("builds") or {})
        if ch:
            builds[self.cfg["ship"]] = ch
        else:
            builds.pop(self.cfg["ship"], None)
        self.cfg["builds"] = builds
        self.save()

    def listing(self, item):
        system = self.cfg.get("system", "")
        return next((r for r in self.d.listings.get(item["uuid"], []) if not system or r["system"] == system), None)

    def owned(self):
        """Wiki ships you own (My fleet), by name."""
        names = {norm(s.get("name")) for s in (self.fleet.ships if self.fleet else [])}
        return [v for v in self.d.vehicles if norm(v["name"]) in names or norm(v["game_name"]) in names]

    # ---------------------------------------------------------- filling

    def do_fill(self, p):
        changed = p.get("_changed", "")
        if p:
            if "shops_only" in p:
                self.cfg["shops_only"] = bool(p["shops_only"])
            if "system" in p:
                self.cfg["system"] = p.get("system") or ""
            if changed == "ship" and p.get("ship") and p["ship"] != "__sep__":
                self.cfg["ship"] = p["ship"]
                self.sel = None
            self.save()
        d = self.d
        if not d:
            return merge(self.empty("Couldn't download ship data" if self.job.err and not self.job.busy
                                    else "Loading ship data…"), self.waiting("ship data"))
        systems = d.systems()
        if self.cfg.get("system", "") not in systems:
            self.cfg["system"] = ""
        # Special editions fold into their base ship (same loadout); owning one shows the base as yours
        editions = liveries(v["game_name"] for v in d.vehicles)
        by_name = {v["game_name"]: v for v in d.vehicles}
        mine = list({id(v): v for v in (by_name.get(editions.get(v["game_name"]), v) for v in self.owned())}.values())
        listed = [v for v in d.vehicles if v["game_name"] not in editions]
        ships = ([("", "Pick a ship…")] + [(v["uuid"], f"★ {v['game_name']}") for v in mine]
                 + ([SEPARATOR] if mine else []) + [(v["uuid"], v["game_name"]) for v in listed])
        want = self.cfg.get("ship", "")
        ed = next((v for v in d.vehicles if v["uuid"] == want and v["game_name"] in editions), None)
        if ed:
            want = self.cfg["ship"] = by_name[editions[ed["game_name"]]]["uuid"]
        if not any(v["uuid"] == want for v in d.vehicles):
            want = ""
        uex = data.cache_age("uex_prices.json") or 0
        out = {"controls": {"ship": options(ships, want),
                            "system": options([("", "Any system")] + [(s, s) for s in systems], self.cfg["system"]),
                            "shops_only": {"value": self.cfg.get("shops_only", False)}},
               "text": {"status": f"Game data {d.version}  ·  {len(d.vehicles)} ships, {len(d.items):,} parts, "
                                  f"{sum(1 for u in d.items if u in d.listings):,} sold in shops (UEX prices "
                                  f"fetched {uex / 3600:.0f} h ago)  ·  ★ ships in My fleet"}}
        if not want:
            return merge(out, self.empty("Pick a ship"))
        if self.ship and self.ship["uuid"] == want:
            return merge(out, self.show())
        return merge(out, self.fetch(want))

    def empty(self, title, note=""):
        return {"html": {"title": _esc(title), "totals": note, "parts_head": "", "shop": ""},
                "tables": {"slots": table(["Hardpoint"], [], empty=""), "parts": table(["Part"], [], empty="")}}

    def fetch(self, uuid):
        """A ship's full hardpoints come from the Wiki the first time: fetched in the background."""
        v = next(v for v in self.d.vehicles if v["uuid"] == uuid)
        if self.loading != uuid:
            self.loading, self.ship_err = uuid, ""
            threading.Thread(target=self._fetch, args=(v,), daemon=True).start()
        return merge(self.empty(f"{v['game_name']}: loading its hardpoints…"), {"poll": 500})

    def _fetch(self, v):
        try:
            ship, err = self.d.ship(v), ""
        except Exception as e:
            ship, err = None, str(e) or e.__class__.__name__
        with self.lock:
            if self.loading == v["uuid"]:
                self.loading = None
                if ship:
                    self.ship = ship
                else:
                    self.ship_err = err

    def do_poll(self, p):
        if self.ship and self.ship["uuid"] == self.cfg.get("ship"):
            return self.show()
        if self.ship_err and not self.loading:
            return self.empty("Couldn't load that ship", _esc(self.ship_err))
        return {"poll": 500}

    # ---------------------------------------------------------- picking

    def do_pick(self, p):
        if not self.ship or self.ship["uuid"] != self.cfg.get("ship"):
            return {}
        if p.get("table") == "slots":
            self.sel = p.get("id")
            return self.parts()
        if p.get("table") == "parts" and self.sel:
            b = lo.Build(self.d, self.ship, self.changes())
            self.set_changes(b.set(self.sel, p.get("id")))
            return self.show()
        return {}

    def do_reset(self, p):
        if self.ship and self.ship["uuid"] == self.cfg.get("ship"):
            self.set_changes({})
            return self.show()
        return {}

    def do_refresh(self, p):
        self.ship = None
        self.job.start(True)
        return {"text": {"status": "Downloading ship data…"}}

    # ---------------------------------------------------------- the build's hardpoints

    def show(self):
        b = lo.Build(self.d, self.ship, self.changes())
        if self.sel and not b.find(self.sel):
            self.sel = None
        title = _esc(self.ship["game_name"]) + (" <span class='green'>· your build</span>" if b.ch
                                                else " <span class='dim'>· stock</span>")
        out = {"html": {"title": title, "totals": self.totals_html(b), "shop": self.shop_html(b)},
               "tables": {"slots": self.slots_table(b)}}
        return merge(out, self.parts(b))

    def slot_row(self, n):
        if n.kind == "missiles":
            fitted = ", ".join(counted(it["name"] for _, _, it in n.ports if it)) or "empty"
            stat = f"{sum((it.get('stats') or {}).get('damage', 0) for _, _, it in n.ports if it):,.0f} damage"
        else:
            fitted = n.item["name"] if n.item else "empty"
            stat = self.key_stat(n.item) if n.item else ""
        r = Row([n.label, f"S{n.size}" if n.size else "", fitted, stat], id=n.path)
        if n.kind in ("turret", "pdc"):
            r.bold(0)
        elif n.changed:
            r.color(2, GREEN)
            if n.kind == "missiles":
                r.tooltip(2, f"Stock: {len(n.ports)}× {n.stock['name']}" if n.stock else "Comes with the rack above")
            else:
                r.tooltip(2, f"Stock: {n.stock['name'] if n.stock else 'empty'}" if n.port and not self._under(n)
                          else "Comes with the part above")
        if not n.editable:
            r.color(0, DIM)
            r.tooltip(0, "The turret stays; pick its guns under it" if n.kind == "turret" else
                      "Point defence: fixed, and not sold in shops" if n.kind == "pdc" else "Can't be changed")
        r.kids = [self.slot_row(k) for k in n.kids]
        if r.kids:
            r.open = True
        return r

    def _under(self, n):
        return any(n.path.startswith(k + "/") for k in self.changes())

    def slots_table(self, b):
        groups = {}
        for n in b.nodes:
            groups.setdefault(n.group, []).append(n)
        rows = []
        for g in lo.GROUPS:
            if g in groups:
                gr = Row([g, "", "", ""]).bold(0)
                gr.kids = [self.slot_row(n) for n in sorted(groups[g], key=lambda n: n.label)]
                gr.open = True
                rows.append(gr)
        return table(["Hardpoint", "Size", "Fitted", "Main stat"], rows, tree=True, sortable=False, stretch=2,
                     selected=self.sel, empty="The Wiki lists no hardpoints for this ship.",
                     tips={2: "Green: changed from the stock ship (hover for what it had)"})

    @staticmethod
    def key_stat(it):
        s = it.get("stats") or {}
        t = it["type"]
        if t == "WeaponGun":
            return f"{s.get('dps', 0):,.0f} DPS · {s.get('alpha', 0):,.0f} alpha"
        if t == "Missile":
            return f"{s.get('damage', 0):,.0f} damage"
        if t == "Shield":
            return f"{s.get('hp', 0):,.0f} HP · {s.get('regen', 0):,.0f}/s"
        if t == "PowerPlant":
            return f"{s.get('power_gen') or s.get('power', 0):,.0f} power"
        if t == "Cooler":
            return f"{s.get('cool_gen') or s.get('cooling', 0):,.0f} cooling"
        if t == "QuantumDrive":
            return f"{s.get('speed', 0) / 1e6:,.0f} Mm/s"
        if t == "Radar":
            return f"{s.get('assist', 0):,.0f} m aim assist"
        if t == "MissileLauncher":
            ms = [p for p in it.get("ports") or [] if p["type"] == "Missile"]
            return f"holds {len(ms)}× S{ms[0]['max']}" if ms else ""
        return ""

    # ---------------------------------------------------------- parts for the picked hardpoint

    def parts(self, b=None):
        b = b or lo.Build(self.d, self.ship, self.changes())
        n = b.find(self.sel) if self.sel else None
        none = {"tables": {"parts": table(["Part"], [], empty="")}}
        if not n:
            return merge({"html": {"parts_head": "<span class='dim'>Pick a hardpoint above to see the parts that fit it.</span>"}}, none)
        if not n.editable:
            return merge({"html": {"parts_head": f"<b>{_esc(n.label)}</b> <span class='dim'>can't be changed.</span>"}}, none)
        cur = (n.ports[0][2] if n.ports else None) if n.kind == "missiles" else n.item
        cur_id = cur["uuid"] if cur else lo.EMPTY
        shops_only = self.cfg.get("shops_only", False)
        cands = b.candidates(n)
        if shops_only:
            cands = [c for c in cands if self.listing(c) or c["uuid"] == cur_id]
        cols, fn = self.part_cols(n.kind if n.kind != "comp" else n.port["type"])
        blank = [""] * (len(cols) - 1)
        head_rows = []
        if n.changed and n.stock:
            head_rows.append(Row([f"↺ Back to stock ({n.stock['name']})"] + blank, id=lo.STOCK).color(0, DIM))
        head_rows.append(Row(["(empty)"] + blank, id=lo.EMPTY).color(0, DIM))
        cur_score = fn(cur)[-3] if cur and cur.get("stats") else None
        scored = []
        for c in cands:
            cells = fn(c)
            score = cells[-3]
            r = Row([c["name"], f"S{c['size']}"] + cells[:-3] + cells[-2:], id=c["uuid"])
            r.right(*range(2, len(cols) - 1))
            if c["uuid"] == cur_id:
                r.bold(0)
            if not self.listing(c):
                r.color(len(cols) - 1, DIM)
            if cur_score is not None and score is not None and c["uuid"] != cur_id:
                if score > cur_score:
                    r.color(0, GREEN)
                elif score < cur_score:
                    r.color(0, RED)
            scored.append((score if score is not None else -1, r))
        rows = head_rows + [r for _, r in sorted(scored, key=lambda x: -x[0])]
        head = (f"<b>{_esc(n.label)}</b> (S{n.size}): <b>{_esc(cur['name']) if cur else 'empty'}</b>"
                + (" <span class='dim'>· picking one changes every missile on the rack</span>" if n.kind == "missiles" else "")
                + f"  <span class='dim'>· {len(cands)} part{'s' if len(cands) != 1 else ''} fit"
                + (" (sold in shops only)" if shops_only else "") + " · click one to fit it</span>")
        return {"html": {"parts_head": head},
                "tables": {"parts": table(cols, rows, sortable=True, selected=cur_id, empty="Nothing else fits here.",
                                          tips={0: "Green: better than what's fitted now on its main stat, red: worse"})}}

    def part_cols(self, t):
        """Columns for a hardpoint's parts, and a function giving an item's cells after its name and
        size: [...stats, main score (not shown, None for none), price, where]."""
        def price(it):
            ls = self.listing(it)
            if not ls:
                return ["", "not sold in shops"]
            return [f"{ls['price']:,.0f}",
                    f"{ls['terminal_name']}  ({ls['system']}{' · ' + ls['place'] if ls['place'] else ''})"]

        if t == "gun":
            def f(it):
                s = it.get("stats") or {}
                if it["type"] == "Turret":
                    guns = [p for p in it.get("ports") or [] if p["type"] == "WeaponGun"]
                    return (["mount", f"{len(guns)}× S{guns[0]['max']} gun" if guns else "", "", "", "", ""]
                            + [None] + price(it))
                return ([s.get("kind", ""), n0(s.get("dps")), n0(s.get("sustained")), n0(s.get("alpha")),
                         n0(s.get("range")), n0(s.get("speed")), s.get("dps", 0)] + price(it))
            return ["Gun or mount", "Size", "Type", "DPS", "Sustained", "Alpha", "Range (m)", "Speed (m/s)",
                    "Price", "Where"], f
        if t == "missiles":
            def f(it):
                s = it.get("stats") or {}
                return [s.get("signal", ""), n0(s.get("damage")), n0(s.get("lock_range")), s.get("damage", 0)] + price(it)
            return ["Missile", "Size", "Tracks", "Damage", "Lock range (m)", "Price", "Where"], f
        if t == "rack":
            def f(it):
                ms = [p for p in it.get("ports") or [] if p["type"] == "Missile"]
                return [f"{len(ms)}× S{ms[0]['max']}" if ms else "", len(ms) * (ms[0]["max"] if ms else 0)] + price(it)
            return ["Rack", "Size", "Holds", "Price", "Where"], f
        main = {"Shield": ("HP", lambda s: s.get("hp", 0)),
                "PowerPlant": ("Power", lambda s: s.get("power_gen") or s.get("power", 0)),
                "Cooler": ("Cooling", lambda s: s.get("cool_gen") or s.get("cooling", 0)),
                "QuantumDrive": ("Speed (Mm/s)", lambda s: s.get("speed", 0) / 1e6),
                "Radar": ("Aim assist (m)", lambda s: s.get("assist", 0))}.get(t, ("", lambda s: 0))
        extra = {"Shield": ("Regen /s", lambda s: s.get("regen", 0)),
                 "QuantumDrive": ("Cooldown (s)", lambda s: s.get("cooldown", 0))}.get(t)

        def f(it):
            s = it.get("stats") or {}
            cells = [it.get("grade", ""), it.get("class", ""), n0(main[1](s))]
            if extra:
                cells.append(n0(extra[1](s)))
            return cells + [n0((s.get("power_use") or [0, 0])[1]), n0(s.get("em")), n0(s.get("ir")), main[1](s)] + price(it)
        return (["Component", "Size", "Grade", "Class", main[0]] + ([extra[0]] if extra else [])
                + ["Power use", "EM", "IR", "Price", "Where"], f)

    # ---------------------------------------------------------- totals and shopping

    def totals_html(self, b):
        now = b.totals()
        stock = lo.Build(self.d, self.ship).totals()

        def val(k, worse_if_up=False, scale=1):
            v, s = now[k] / scale, stock[k] / scale
            txt = f"<b>{v:,.0f}</b>"
            if round(v) != round(s):
                good = (v > s) != worse_if_up
                txt += f" <span class='{'green' if good else 'red'}'>({'+' if v > s else '−'}{abs(v - s):,.0f})</span>"
            return txt

        bits = []
        if now["dps"] or stock["dps"]:
            bits.append(f"Pilot guns: {val('dps')} DPS, {val('sustained')} sustained, {val('alpha')} alpha")
        if now["t_dps"] or stock["t_dps"]:
            bits.append(f"Turrets: {val('t_dps')} DPS, {val('t_alpha')} alpha")
        if now["missiles"] or stock["missiles"]:
            bits.append(f"Missiles: {val('missiles')}, {val('m_damage')} damage")
        if now["shield_hp"] or stock["shield_hp"]:
            bits.append(f"Shields: {val('shield_hp')} HP, {val('shield_regen')}/s regen")
        if now["power_gen"] or stock["power_gen"]:
            p = f"Power: {val('power_gen')} made"
            if now["has_power"]:
                p += f", about {val('power_use', True)} drawn in combat"
            bits.append(p)
        if now["cool_gen"] or stock["cool_gen"]:
            c = f"Cooling: {val('cool_gen')} made"
            if now["has_power"]:
                c += f", about {val('cool_use', True)} used"
                if now["cool_use"] > now["cool_gen"]:
                    c += " <span class='red'>(runs hot)</span>"
            bits.append(c)
        if now["em"] or now["ir"]:
            bits.append(f"Signature in combat: EM {val('em', True)}, IR {val('ir', True)}")
        if now["qt"] or stock["qt"]:
            bits.append(f"Quantum: {val('qt', scale=1e6)} Mm/s")
        buy = b.to_buy(self.listing)
        if buy:
            cost = sum(ls["price"] for _, ls in buy if ls)
            missing = sum(1 for _, ls in buy if not ls)
            bits.append(f"Changes cost <b>{aUEC(cost)}</b>"
                        + (f" <span class='amber'>+ {missing} part{'s' if missing > 1 else ''} not sold in shops</span>"
                           if missing else ""))
        if b.ch:
            bits.append("<span class='dim'>(in brackets: against the stock ship)</span>")
        return "<br>".join(bits)

    def shop_html(self, b):
        buy = b.to_buy(self.listing)
        if not buy:
            return "<span class='dim'>Stock loadout: nothing to buy. Change a part to start a shopping list.</span>"
        shops = {}
        for it, ls in buy:
            k = (ls["terminal_name"], ls["system"], ls["place"]) if ls else None
            shops.setdefault(k, []).append((it, ls))
        out = ["<b>Shopping list</b> <span class='dim'>(cheapest shop for each part"
               + (f" in {_esc(self.cfg['system'])}" if self.cfg.get("system") else "") + ")</span>"]
        for k, rows in sorted(shops.items(), key=lambda kv: (kv[0] is None, -sum(ls["price"] for _, ls in kv[1] if ls))):
            names = ", ".join(counted(it["name"] for it, _ in rows))
            if k is None:
                out.append(f"<span class='amber'>Not sold in shops</span> (loot, mission rewards or pledges): {_esc(names)}")
            else:
                place = f"{k[1]}{' · ' + k[2] if k[2] else ''}"
                out.append(f"<b>{_esc(k[0])}</b> <span class='dim'>({_esc(place)})</span>: {_esc(names)}"
                           f" = <b>{aUEC(sum(ls['price'] for _, ls in rows))}</b>")
        return "<br>".join(out)
