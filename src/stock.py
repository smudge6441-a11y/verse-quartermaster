"""Places you found empty: the No stock button on Trade routes. A commodity marked at a terminal is left out of
the routes until a player reports it again after your mark, or for KEEP_S. Kept with the game data.

The game doesn't log how much a terminal has, so stock is otherwise what players last reported to UEX."""
import json
import os
import threading
import time

FILE = os.path.expanduser("~/.local/share/sc-planner/game/no-stock.json")
KEEP_S = 12 * 3600
# UEX's stock levels (commodities_status), from empty to full
LEVELS = {1: "Empty", 2: "Very low", 3: "Low", 4: "Medium", 5: "High", 6: "Very high", 7: "Full"}
GOOD = 4            # "Well stocked only" keeps this and up

_lock = threading.Lock()


def _key(price):
    return f"{price['commodity']}|{price['terminal']}"


def marks(now=None):
    """{"commodity id|terminal id": when marked}, without those that have run out."""
    now = now or time.time()
    try:
        with open(FILE, encoding="utf-8") as f:
            return {k: t for k, t in json.load(f).items() if 0 <= now - t < KEEP_S}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _save(m):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1)
    os.replace(FILE + ".tmp", FILE)


def mark(price):
    """This price row's commodity is out of stock at its terminal."""
    with _lock:
        _save(dict(marks(), **{_key(price): time.time()}))


def clear():
    with _lock:
        _save({})


def empty(price, marked):
    """Whether you marked it (marked: marks()) and nobody has reported it since."""
    return marked.get(_key(price), 0) > price["updated"]


def count_on(price, now=None):
    """The SCU worth planning on: a report's stock counts for less as it gets older, half every 12 hours after the
    first, down to a fifth. Others buy too: 1,166 SCU reported 18 hours before turned out to be 39."""
    hours = max(0.0, ((now or time.time()) - price["updated"]) / 3600 - 1)
    return int(price["stock"] * max(0.2, 0.5 ** (hours / 12)))


def level(price):
    """"Low", or "" when it isn't known."""
    return LEVELS.get(price.get("level"), "")
