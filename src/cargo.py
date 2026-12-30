"""Cargo grids for the Ship cargo layout page: each ship's grids (Star Citizen Wiki API, extracted from the game
files), the standard crates, a packer that places a load's crates in the grids, and the picture of it.

Sizes are in grid cells: 1 SCU is a 1.25 m cube. A grid also says how big a crate may be (max_size,
per axis) and the largest crate it takes (max_scu_box); a crate goes in only lying a way that fits both."""

import html
import itertools
import re

import wiki as ld
from ship_modules import with_grids

CELL = 1.25
# The standard crates, in cells: long x wide x high (starcitizen.tools, "N-SCU container")
CRATES = {1: (1, 1, 1), 2: (2, 1, 1), 4: (2, 2, 1), 8: (2, 2, 2), 16: (4, 2, 2), 24: (6, 2, 2), 32: (8, 2, 2)}
SIZES = sorted(CRATES, reverse=True)
CACHE_NAME = "cargo_grids.json"
# Colours for the loads in the picture, in order
COLOURS = ["#3fb6ff", "#ffb347", "#7be07b", "#ff7ab6", "#c9a7ff", "#ffe066", "#5ce1d6", "#ff8a65"]


def _cells(m):
    return max(0, round((m or 0) / CELL))


def _grid(g):
    mx = g.get("max_size") or {}
    return {"w": _cells(g.get("width")), "l": _cells(g.get("length")), "h": _cells(g.get("height")),
            "scu": int(g.get("scu") or 0), "box": int(g.get("max_scu_box") or 0),
            "max": [_cells(mx.get("x")), _cells(mx.get("y")), _cells(mx.get("z"))],
            "outside": bool(g.get("external"))}


def _fetch(progress=None):
    out = {}
    for v in ld._wiki_all("vehicles", {}, progress, "ship cargo grids"):
        grids = [_grid(g) for g in v.get("cargo_grids") or []]
        grids = [g for g in grids if g["w"] and g["l"] and g["h"] and g["scu"]]
        name = v.get("game_name") or v.get("name") or ""
        if grids and name and norm(name) not in out:
            out[norm(name)] = {"name": name, "short": v.get("name") or "", "scu": sum(g["scu"] for g in grids),
                               "grids": sorted(grids, key=lambda g: -g["scu"]),
                               "version": (v.get("version") or "").split("-")[0]}
            if v.get("name"):
                out.setdefault(norm(v["name"]), out[norm(name)])
    return out


def load(force=False, progress=None):
    return ld._cached(CACHE_NAME, ld.WIKI_MAX_AGE, lambda: _fetch(progress), force)


def saved():
    """The grids as last downloaded (by the Careers tab), without going online; {} if none yet."""
    import json
    import os
    try:
        with open(os.path.join(ld.CACHE, CACHE_NAME), encoding="utf-8") as f:
            return json.load(f).get("data") or {}
    except (OSError, ValueError):
        return {}


def fit_line(ship_name, scu, terminal_box=0, modules=()):
    """One line for a trade route: how scu SCU of a commodity goes in the ship, or "" if its grids aren't known."""
    ship = with_grids(find(saved(), ship_name), ship_name, modules)
    if not ship or scu <= 0:
        return ""
    hold, left = pack(ship, [(scu, [])], terminal_box or None)
    sizes = [p[7] for p in hold.placed]
    if left:
        return (f"<span class='amber'>Your {html.escape(ship['name'])}'s grids take {hold.scu():,} of these "
                f"{scu:,} SCU as {mix(sizes)}</span> (see Careers → Ship cargo layout)")
    buy = steps(sizes)
    how = ", then ".join(f"{n:,} SCU with max crate {s}" for n, s in buy)
    return f"Fits your {html.escape(ship['name'])} as {mix(sizes)}: buy {how}"


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def find(ships, *names):
    """The Wiki ship for a UEX name: exact, else with edition words dropped from the end
    ("Drake Cutlass Black Best In Show Edition" -> "Drake Cutlass Black")."""
    for name in names:
        words = (name or "").split()
        while words:
            hit = ships.get(norm(" ".join(words)))
            if hit:
                return hit
            words = words[:-1]
            if len(words) < 2:
                break
    return None


# Crates and grids

def turns(size, g):
    """The ways a crate of this size may lie in grid g: (x, y, z) extents in cells."""
    if g["box"] and size > g["box"]:
        return []
    lim = [min(a, b) if b else a for a, b in zip((g["w"], g["l"], g["h"]), g["max"])]
    return [t for t in sorted(set(itertools.permutations(CRATES[size])), key=lambda t: (t[2], -t[1]))
            if all(t[i] <= lim[i] for i in range(3))]


def biggest(ship):
    """The largest crate the ship takes anywhere."""
    return max((s for s in SIZES for g in ship["grids"] if turns(s, g)), default=0)


class Hold:
    """The ship's grids, filled cell by cell. A crate stands on the floor or wholly on crates below it."""

    def __init__(self, ship):
        self.ship = ship
        self.used = [bytearray(g["w"] * g["l"] * g["h"]) for g in ship["grids"]]
        self.placed = []    # (grid, x, y, z, dx, dy, dz, size, load)

    def _i(self, g, x, y, z):
        return (z * g["l"] + y) * g["w"] + x

    def fits(self, gi, x, y, z, t):
        g, u = self.ship["grids"][gi], self.used[gi]
        dx, dy, dz = t
        if x + dx > g["w"] or y + dy > g["l"] or z + dz > g["h"]:
            return False
        for zz in range(z, z + dz):
            for yy in range(y, y + dy):
                for xx in range(x, x + dx):
                    if u[self._i(g, xx, yy, zz)]:
                        return False
        if z:
            for yy in range(y, y + dy):
                for xx in range(x, x + dx):
                    if not u[self._i(g, xx, yy, z - 1)]:
                        return False
        return True

    def put(self, size, load):
        for z in range(max(g["h"] for g in self.ship["grids"])):
            for gi, g in enumerate(self.ship["grids"]):
                if z >= g["h"]:
                    continue
                ts = turns(size, g)
                for y in range(g["l"]):
                    for x in range(g["w"]):
                        for t in ts:
                            if self.fits(gi, x, y, z, t):
                                u = self.used[gi]
                                for zz in range(z, z + t[2]):
                                    for yy in range(y, y + t[1]):
                                        for xx in range(x, x + t[0]):
                                            u[self._i(g, xx, yy, zz)] = 1
                                self.placed.append((gi, x, y, z) + t + (size, load))
                                return True
        return False

    def scu(self):
        return sum(p[7] for p in self.placed)


def split(scu, top, ship):
    """Crates for scu SCU of a commodity, the biggest first, none over top SCU or the ship's sizes."""
    ok = [s for s in SIZES if s <= top and any(turns(s, g) for g in ship["grids"])]
    out, left = [], int(scu)
    for s in ok:
        n, left = divmod(left, s)
        out += [s] * n
    return out if not left else out + [1] * left


def parse(text):
    """A load's cargo as typed: "96" (SCU of a commodity, crates picked for you), or crates such as
    "4x8, 2x16" / "4 × 8 SCU + 2 × 16". Returns (scu or None, [crate sizes], error)."""
    text = (text or "").strip().lower().replace("×", "x").replace("scu", "")
    if not text:
        return None, [], ""
    if re.fullmatch(r"[\d,.\s]+", text):
        n = text.replace(",", "").replace(" ", "")
        try:
            return int(float(n)), [], ""
        except ValueError:
            return None, [], f"“{text}” isn't a number"
    crates = []
    for part in re.split(r"[+,;&]|\band\b", text):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*x\s*(\d+)", part)
        if not m or int(m.group(2)) not in CRATES:
            return None, [], f"“{part}”: write crates as count x size, e.g. 4x8 (sizes {', '.join(map(str, sorted(CRATES)))})"
        crates += [int(m.group(2))] * int(m.group(1))
    return None, crates, ""


def pack(ship, loads, top=None):
    """Pack loads [(scu or None, crates)] in the ship, the biggest crates first. A contract's crates are
    as given; a commodity (scu) starts as the biggest crates the ship takes, and a crate that finds no
    room is split into smaller ones and tried again. Returns (Hold, [(size, load) left over])."""
    top = min(top or 99, biggest(ship) or 1)     # top: a terminal's own crate limit
    crates = []
    for i, (scu, cs) in enumerate(loads):
        crates += [(s, i, bool(scu)) for s in (split(scu, top, ship) if scu else cs)]
    best = None
    # Contracts' crates can't change size and a commodity's can, so contracts first usually packs best;
    # the biggest crates first sometimes does better
    for first in (lambda c: (c[2], -c[0]), lambda c: -c[0]):
        h, left = _fill(ship, list(crates), first)
        if best is None or sum(s for s, _ in left) < sum(s for s, _ in best[1]):
            best = (h, left)
        if not left:
            break
    return best


def _fill(ship, todo, order):
    h, left = Hold(ship), []
    while todo:
        todo.sort(key=order)
        s, i, bulk = todo.pop(0)
        if h.put(s, i):
            continue
        smaller = [x for x in SIZES if x < s and any(turns(x, g) for g in ship["grids"])]
        if bulk and smaller:
            todo += [(x, i, True) for x in split(s, smaller[0], ship)]
        else:
            left.append((s, i))
    return h, left


def steps(sizes):
    """How to buy a commodity as these crates: [(SCU, max crate setting)], as few purchases as it takes.
    The terminal fills a purchase with the biggest crates up to the setting, then smaller ones."""
    left, out = sorted(sizes, reverse=True), []
    while left:
        s = left[0]
        whole = sum(left)
        if sorted(_greedy(whole, s), reverse=True) == left:
            out.append((whole, s))
            break
        part = [x for x in left if x == s]
        out.append((sum(part), s))
        left = left[len(part):]
    return out


def _greedy(scu, top):
    out = []
    for s in SIZES:
        if s <= top:
            n, scu = divmod(scu, s)
            out += [s] * n
    return out


def trips(ship, load):
    """How many trips one load takes in the ship: (trips, crates that fit nowhere)."""
    scu, cs = load
    crates = sorted(split(scu, biggest(ship) or 1, ship) if scu else cs, reverse=True)
    never = [s for s in crates if not any(turns(s, g) for g in ship["grids"])]
    crates = [s for s in crates if s not in never]
    n = 0
    while crates and n < 99:
        h = Hold(ship)
        crates = [s for s in crates if not h.put(s, 0)]
        n += 1
    return n, never


# The picture

def mix(sizes):
    """[16, 16, 4] -> "2× 16 + 1× 4"."""
    n = {}
    for s in sorted(sizes, reverse=True):
        n[s] = n.get(s, 0) + 1
    return " + ".join(f"{c}× {s}" for s, c in n.items())


def svg(ship, hold, names=()):
    """A top-down picture of each grid, one panel per layer (floor first), with the crates drawn in."""
    cells = sum(g["w"] * g["l"] * g["h"] for g in ship["grids"])
    px, gap, pad = (40 if cells <= 80 else 32 if cells <= 300 else 26), 18, 24     # small holds drawn bigger
    panels = []     # (grid index, layer)
    for gi, g in enumerate(ship["grids"]):
        for z in range(g["h"]):
            panels.append((gi, z))
    width = 1000
    x = y = 0
    row_h = 0
    pos = []
    def col(g):     # a panel's width: the grid, or its label if that's wider
        return max(g["w"] * px, 150)

    for gi, z in panels:
        g = ship["grids"][gi]
        w, h = col(g), g["l"] * px + pad
        if x and x + w > width:
            x, y, row_h = 0, y + row_h + gap, 0
        pos.append((x, y))
        x += w + gap
        row_h = max(row_h, h)
    total_w = max((p[0] + col(ship["grids"][gi]) for p, (gi, _z) in zip(pos, panels)), default=0)
    total_h = y + row_h
    out = [f'<svg class="cargo-svg" width="{total_w + 4}" height="{total_h + 4}" viewBox="-2 -2 {total_w + 4} {total_h + 4}" '
           f'xmlns="http://www.w3.org/2000/svg">']
    for (gi, z), (ox, oy) in zip(panels, pos):
        g = ship["grids"][gi]
        layer = "floor" if z == 0 else f"layer {z + 1}"
        out.append(f'<text x="{ox}" y="{oy + 15}" class="cg-t">Hold {gi + 1}{" (outside)" if g["outside"] else ""} · {layer}</text>')
        oy += pad
        out.append(f'<rect x="{ox}" y="{oy}" width="{g["w"] * px}" height="{g["l"] * px}" class="cg-bg"/>')
        for i in range(1, g["w"]):
            out.append(f'<line x1="{ox + i * px}" y1="{oy}" x2="{ox + i * px}" y2="{oy + g["l"] * px}" class="cg-l"/>')
        for i in range(1, g["l"]):
            out.append(f'<line x1="{ox}" y1="{oy + i * px}" x2="{ox + g["w"] * px}" y2="{oy + i * px}" class="cg-l"/>')
        for (pg, cx, cy, cz, dx, dy, dz, size, load) in hold.placed:
            if pg != gi or not cz <= z < cz + dz:
                continue
            col = COLOURS[load % len(COLOURS)]
            top = z > cz      # the upper part of a crate that stands on this layer from below
            tip = html.escape(f"{names[load] if load < len(names) else 'Load'} · {size} SCU crate")
            out.append(f'<g><title>{tip}</title><rect x="{ox + cx * px + 2}" y="{oy + cy * px + 2}" width="{dx * px - 4}" '
                       f'height="{dy * px - 4}" rx="3" fill="{col}" fill-opacity="{0.35 if top else 0.9}" stroke="{col}"/>')
            fs = 12 if min(dx, dy) > 1 or size < 10 else 10
            label = "↑" if top else str(size)
            out.append(f'<text x="{ox + (cx + dx / 2) * px}" y="{oy + (cy + dy / 2) * px + 4}" class="cg-n" '
                       f'font-size="{fs}">{label}</text></g>')
    out.append("</svg>")
    return "".join(out)
