#!/usr/bin/env python3
"""Star Citizen Trade Planner: pick your ship and where you are, see what to buy,
where to sell it and what to carry on the next leg.
Data: UEX (terminals, ships, prices, distances) + SC Trade Tools (crowdsourced prices)."""

import json
import os
import sys
import time


import tradedata as data
import routes
from crafting import AMBER, DIM, GREEN, RED

if os.name == "nt":
    CONFIG = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "sc-trade", "config.json")
else:
    CONFIG = os.path.expanduser("~/.config/sc-trade/config.json")
AGES = [(1, "1 day"), (3, "3 days"), (7, "7 days"), (14, "14 days"), (30, "30 days")]


def load_config():
    try:
        with open(CONFIG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)


def money(v):
    return f"{v:,.0f} aUEC"


def age(ts):
    days = (time.time() - ts) / 86400 if ts else None
    if days is None:
        return ""
    if days < 1 / 24:
        return "just now"
    return f"{days * 24:.0f} h ago" if days < 1 else f"{days:.0f} d ago"


def where(t):
    """'Seraphim Station (Stanton · Crusader)'"""
    around = " · ".join(x for x in (t["system"], t["moon"] or t["planet"]) if x and x not in t["name"])
    return t["name"] + (f"  ({around})" if around else "")


def gm(dist):
    return "?" if dist is None else ("same orbit" if dist == 0 else f"{dist:,.0f} Gm")


def loading(t):
    if t["auto_load"]:
        return "auto-load"
    if t["freight_elevator"]:
        return "freight elevator"
    if t["loading_dock"] or t["docking_port"]:
        return "dock"
    return "manual"
