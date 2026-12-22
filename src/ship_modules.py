"""Ships whose cargo depends on the module fitted. UEX has one number a ship (468 SCU for the Galaxy, which
no module gives), so for these it's worked out: the bare ship plus the module you own that adds the most.

The game doesn't say which module is fitted. Sizes from the game files (Star Citizen Wiki API, 4.10.3), but for
the Cargo Module's middle grid: there it's 2 high (720 SCU in all), while 5.0 LIVE loads 792 SCU in the ship, twice
in its log. 3 high is what makes 792."""

import re


def _grid(w, l, h, box, most):
    """A cargo grid as cargo.py keeps them, in cells of 1.25 m."""
    return {"w": w, "l": l, "h": h, "scu": w * l * h, "box": box, "max": most, "outside": False}


# UEX name: the bare ship's SCU, cargo it was given before (UEX's, and the 4.10.3 one), and its modules as (a word in the module's name, label, cargo grids)
SHIPS = {
    "RSI Galaxy": {"scu": 64, "was": (468, 720), "modules": [
        ("cargo", "Cargo Module", [_grid(4, 16, 4, 16, [2, 8, 2]), _grid(4, 16, 4, 16, [2, 8, 2]),
                                   _grid(6, 12, 3, 16, [2, 8, 2])]),
        ("med", "Med Bay Module", [_grid(1, 2, 2, 4, [2, 1, 2])]),
        ("refinery", "Refinery Module", []),
    ]},
}


def _best(name, owned):
    """(label, grids) of the module in owned (fleet.load_modules) that gives ship name the most cargo, or ("", [])."""
    def words(s):
        return set(re.findall(r"[a-z0-9]+", (s or "").lower()))
    ship = words(name.split(" ", 1)[-1])
    have = [words(m.get("name")) for m in owned or [] if ship <= words(m.get("ship")) | words(m.get("name"))]
    fits = [(label, grids) for key, label, grids in SHIPS[name]["modules"]
            if any(w.startswith(key) for ws in have for w in ws)]
    return max(fits, key=lambda f: sum(g["scu"] for g in f[1]), default=("", []))


def with_module(v, owned):
    """A UEX ship ({"name", "scu", ...}) with its cargo worked out from the modules owned, and "module": which
    one that counts ("" for the bare ship). Any other ship comes back as it is."""
    if v.get("name") not in SHIPS:
        return v
    label, grids = _best(v["name"], owned)
    return dict(v, scu=SHIPS[v["name"]]["scu"] + sum(g["scu"] for g in grids), module=label)


def with_grids(ship, name, owned):
    """The Wiki's cargo grids for the ship UEX calls name (cargo.find), with the module's added. The Wiki lists the
    Galaxy bare and with modules under one name; grids that aren't the bare ship's are left alone."""
    if not ship or name not in SHIPS or ship["scu"] != SHIPS[name]["scu"]:
        return ship
    _label, grids = _best(name, owned)
    return dict(ship, scu=ship["scu"] + sum(g["scu"] for g in grids),
                grids=sorted(ship["grids"] + grids, key=lambda g: -g["scu"]))
