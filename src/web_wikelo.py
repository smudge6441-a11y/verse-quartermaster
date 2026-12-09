"""Wikelo tab, for the web page: Wikelo's trades (ships, armour, weapons and favours), what each
gives and what to bring, and how to get each item, from the Item finder's data (shops, loot spots,
crafting) and from Wikelo's own contracts (a Polaris Bit or a Wikelo Favor is a trade of its own)."""

import lootplaces
import wikelo
from crafting import AMBER, DIM, GREEN, _esc
from itemfinder import key, money
from web_common import Job, Row, View, merge, options, table


def need_text(n):
    if n["scu"]:
        return f"{n['scu']:g} SCU"
    return f"{n['amount']:,}" if n["amount"] else ""


class WikeloView(View):
    name = "wikelo"

    def __init__(self, cfg, finder_view):
        super().__init__(cfg)
        self.finder = finder_view
        self.job = Job("wikelo", wikelo.load)
        self.jobs = [self.job]
        self.sel = None             # picked contract uuid
        # How to get each item comes from the Item finder's data: show it once that has loaded
        finder_view.job.done.append(lambda d: setattr(self, "extra_ver", getattr(self, "extra_ver", 0) + 1))

    @property
    def d(self):
        return self.job.data

    def controls(self):
        c = self.cfg
        return {"search": {"value": c.get("wk_search", "")}, "kind": {"value": c.get("wk_kind", "")}}

    def do_fill(self, p):
        if p:
            if "search" in p:
                self.cfg["wk_search"] = p.get("search") or ""
            if "kind" in p:
                self.cfg["wk_kind"] = p.get("kind") or ""
            self.save()
        if not self.d:
            return merge({"html": {"detail": ""}}, self.waiting("Wikelo's contracts"))
        out = {"controls": {"kind": options([("", "Every kind")] + [(k, k) for k in wikelo.KINDS], self.cfg.get("wk_kind", ""))},
               "tables": {"contracts": self.contracts_table()},
               "text": {"status": f"{len(self.d)} contracts from the Star Citizen Wiki (game files"
                                  + (f", {self.d[0]['version']}" if self.d and self.d[0]["version"] else "")
                                  + ")  ·  bring the items to Wikelo's Emporium; ranks needed aren't in the game data"}}
        return merge(out, self.show(self.sel))

    def shown(self):
        t = (self.cfg.get("wk_search") or "").lower().strip()
        kind = self.cfg.get("wk_kind", "")
        for c in self.d:
            if kind and c["kind"] != kind:
                continue
            text = " ".join([c["title"]] + [r["name"] for r in c["rewards"]] + [n["name"] for n in c["needs"]]).lower()
            if t and not all(w in text for w in t.split()):
                continue
            yield c

    def contracts_table(self):
        groups = {}
        for c in self.shown():
            groups.setdefault(c["kind"], []).append(c)
        rows = []
        for k in wikelo.KINDS:
            if k not in groups:
                continue
            g = Row([f"{k}  ({len(groups[k])})", "", "", ""]).bold(0)
            for c in sorted(groups[k], key=lambda c: c["rewards"][0]["name"]):
                main = c["rewards"][0]
                extra = len(c["rewards"]) - 1
                r = Row([main["name"] + (f"  (+{extra} more)" if extra else ""), c["title"], str(len(c["needs"])),
                         f"+{c['rep']:,}" if c["rep"] else ""], id=c["uuid"])
                r.right(2, 3)
                r.key(2, len(c["needs"])).key(3, c["rep"])
                r.tooltip(0, "\n".join(f"{x['amount']}× {x['name']}" for x in c["rewards"]))
                g.kids.append(r)
            g.open = True
            rows.append(g)
        return table(["Reward", "Contract", "Items", "Reputation"], rows, tree=True, stretch=0, selected=self.sel,
                     empty="No contracts match.", tips={2: "How many different items it asks for",
                                                       3: "Wikelo reputation it gives"})

    # ---------------------------------------------------------- a contract

    def do_pick(self, p):
        if p.get("table") == "contracts":
            self.sel = p.get("id")
            return self.show(self.sel)
        if p.get("table") == "needs":
            c = self.contract(self.sel)
            try:
                n = c["needs"][int(p.get("id"))]
            except (TypeError, ValueError, IndexError):
                return {}
            return {"data": {"o_item": n["name"]}, "show": {"to_finder": True}}
        return {}

    def contract(self, uuid):
        return next((c for c in self.d or [] if c["uuid"] == uuid), None)

    def show(self, uuid):
        c = self.contract(uuid)
        if not c:
            return {"html": {"detail": "<span class='dim'>Pick a contract to see what Wikelo gives and what to bring.</span>"},
                    "tables": {"needs": table(["Bring"], [], empty="")}, "show": {"to_finder": False}}
        gives = "<br>".join(f"{r['amount']}× <b>{_esc(r['name'])}</b>" if r["amount"] > 1 else f"<b>{_esc(r['name'])}</b>"
                            for r in c["rewards"])
        bits = [f"<span class='big'><b>{_esc(c['title'])}</b></span>",
                f"<b>Gives:</b><br>{gives}",
                " · ".join(x for x in [f"Reputation <b>+{c['rep']:,}</b>" if c["rep"] else "",
                                       "once per player" if c["once"] else "", c["type"]] if x),
                f"<span class='dim'>{_esc(c['description']).replace(chr(10), '<br>')}</span>"]
        rows = []
        for i, n in enumerate(c["needs"]):
            how, color = self.how(n["name"])
            r = Row([n["name"], need_text(n), how], id=str(i))
            r.right(1)
            if color:
                r.color(2, color)
            rows.append(r)
        return {"html": {"detail": "<br><br>".join(b for b in bits if b)},
                "tables": {"needs": table(["Bring", "How many", "How to get it"], rows, stretch=2, sortable=False,
                                          empty="Nothing listed.",
                                          tips={2: "From the Item finder: the cheapest shop, the best loot spot, crafting,\n"
                                                   "or another Wikelo trade. Pick a row and Show in Item finder for more."})},
                "show": {"to_finder": False}}

    def how(self, name):
        """A short line on how to get an item, and a colour for it."""
        ways = []
        from_wikelo = [c for c in self.d or [] if any(key(r["name"]) == key(name) for r in c["rewards"])]
        if from_wikelo:
            ways.append("Wikelo trade: " + ", ".join(f"“{c['title']}”" for c in from_wikelo[:2]))
        fd = self.finder.d if self.finder else None
        e = fd["items"].get(key(name)) if fd else None
        if e:
            buys = [s for s in e["shops"] if s["buy"] > 0]
            if buys:
                s = min(buys, key=lambda s: s["buy"])
                unit = "/SCU" if s.get("per") else ""
                ways.append(f"buy at {s['shop']['name']} ({money(s['buy'])}{unit})")
            if e["spots"]:
                places, _ = lootplaces.rows(fd["spots"], e["spots"])
                best = max(places, key=lambda r: r["chance"], default=None)
                ways.append(f"loot, best at {best['name']}" if best else "loot")
            elif e["loot"] is not None:
                ways.append("loot (mission or NPC drops)")
            if e["craft"] and (e["craft"]["missions"] or e["craft"]["default"] or e["craft"].get("events")):
                ways.append("craft it")
            sells = [r for r in e["market"] if r["op"] == "sell"]
            if sells:
                ways.append(f"{len(sells)} player{'s' if len(sells) != 1 else ''} selling on UEX")
        if ways:
            return "; ".join(ways), GREEN if e and any(s["buy"] > 0 for s in e["shops"]) else None
        if not fd:
            return "(loading the Item finder's data…)", DIM
        return "not known: mission reward, event or salvage", AMBER
