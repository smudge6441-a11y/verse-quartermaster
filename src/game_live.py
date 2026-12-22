"""What the game says right now, from Star Citizen 5.0's local telemetry (sc_telemetry.py, standard
library only): the ship you're seated in, your aUEC balance and what's come in and gone out since
the app started reading. Only on this PC, only reading, and only when it's turned on in the game
(server.game.telemetry.enabled = 1 in the channel's user.cfg); without it everything here is None
and the tabs work as they always have.

The game logs where its telemetry server is in Game.log, so that's read from the channel played
last (LIVE, PTU...) next to the LIVE folder the app already knows (owned_blueprints.game_dirs)."""

import os
import re
import threading
import time

import owned_blueprints
import sc_telemetry
from fleet import Matcher, words

# Maker codes at the front of the game's class names -> the first word of UEX's ship names
MAKERS = {"AEGS": "Aegis", "ANVL": "Anvil", "ARGO": "Argo", "BANU": "Banu", "CNOU": "C.O.", "CRUS": "Crusader",
          "DRAK": "Drake", "ESPR": "Esperia", "GAMA": "Gatac", "GRIN": "Greycat", "KRIG": "Kruger", "MISC": "MISC",
          "MRAI": "Mirai", "ORIG": "Origin", "RSI": "RSI", "TMBL": "Tumbril", "XNAA": "Aopoa", "XIAN": "Aopoa"}
ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}
MARKS = {"mk", "i", "ii", "iii", "iv", "v"}


def ship_name(class_name):
    """ANVL_Hornet_F7C_Mk2 -> "Anvil Hornet F7C Mk II", in words UEX's names are made of."""
    maker, *rest = class_name.split("_")
    words = [MAKERS.get(maker, maker)] + rest
    return re.sub(r"\bMk(\d)\b", lambda m: "Mk " + ROMAN.get(m[1], m[1]), " ".join(words))


def match_class(cls, vehicles):
    """The id in vehicles of the ship with this class name in the game, or ""."""
    name = ship_name(cls)
    if (vid := Matcher(vehicles)(name)):
        return vid
    # UEX often adds a mark the class name doesn't have ("Constellation Mk IV Taurus" for
    # RSI_Constellation_Taurus): the ship whose other words are all in ours, the longest first
    ours = words(name) - MARKS
    fits = [(len(w), vid) for vid, v in vehicles.items() if (w := words(v["name"]) - MARKS) and w <= ours]
    return max(fits)[1] if fits else ""


def own_name(cls, ships, vehicles):
    """The name you gave the ship with this class name (its nickname in My fleet), or "". The game only says the
    model, so with two of a model there's no telling which it is, and neither name is used."""
    if vid := match_class(cls, vehicles):
        mine = [s for s in ships if s.get("vehicle") == vid]
    else:       # the class name can leave the variant out: ORIG_600i for UEX's 600i Explorer
        ours = words(ship_name(cls))
        mine = [s for s in ships if (v := vehicles.get(s.get("vehicle"))) and words(f"{v['maker'].split()[0]} {v['short'].split()[0]}") <= ours]
    return (mine[0].get("nickname") or "").strip() if len(mine) == 1 else ""


def current_log():
    """The Game.log written last, of every channel folder next to the LIVE folders we know."""
    logs = []
    for live in owned_blueprints.game_dirs():
        root = os.path.dirname(live)
        try:
            for d in os.listdir(root):
                p = os.path.join(root, d, "Game.log")
                if os.path.isfile(p):
                    logs.append(p)
        except OSError:
            pass
    return max(logs, key=os.path.getmtime, default=None)


class Live:
    """Starts reading on first use; ver() changes when the seated ship or the balance does, so a tab
    can fill itself again."""

    def __init__(self):
        self.finder = sc_telemetry.AddressFinder()
        self.tel = None
        self.started = None      # when we first saw a balance (for income per hour)
        self.passphrase_setting = ""   # the one typed into Telemetry… (server.py sets it); "" = the game's own
        self._lock = threading.Lock()

    def _address(self):
        log = current_log()
        if log:
            self.finder.set_log(log)
        return self.finder()

    def passphrase(self):
        """What to send the game: the one in the settings, else the one the game saved for the channel
        played last (5.0 builds from PTU 13392454 ask for one; older ones take none)."""
        return self.passphrase_setting or self.finder.passphrase() or sc_telemetry.passphrase_for(current_log())

    def set_passphrase(self, value):
        """A new passphrase from the settings: connect again with it."""
        self.passphrase_setting = value or ""
        if self.tel and self.tel._call:
            self.tel._call.close()   # the reader connects again, with the new one, in a few seconds

    def state(self):
        """For Telemetry…: {"address", "connected", "frames", "error"} (no passphrase in it)."""
        t = self.tel
        return {"address": t.connected_to if t else None, "connected": bool(t and t.connected_to),
                "frames": t.frames if t else 0, "error": t.error if t else None}

    def _ensure(self):
        with self._lock:
            if self.tel is None:
                self.tel = sc_telemetry.Telemetry(self._address, self.passphrase)

    def frame(self):
        self._ensure()
        return self.tel.latest()

    def seated(self):
        """The game's class name of the vehicle you're seated in ("ANVL_Asgard"), or None."""
        f = self.frame()
        v = f and f["vehicle"] and f["vehicle"]["state"]
        return v["class_name"] if v and v["class_name"] else None

    def balance(self):
        """Your aUEC balance now, or None (no telemetry, or not in the game)."""
        f = self.frame()
        a = f and f["actor"] and f["actor"]["state"]
        return a["uec_balance"] or None if a else None

    def money(self):
        """{"income", "spent", "seconds"} since we started reading, or None before the first balance."""
        self._ensure()
        m = self.tel.money
        if m.balance is None and not m.income and not m.spent:
            return None
        if self.started is None:
            self.started = time.time()
        return {"income": m.income, "spent": m.spent, "seconds": time.time() - self.started}

    def ver(self):
        f = self.frame()
        return hash((self.seated(), self.balance())) if f else 0

    def match(self, vehicles):
        """The id in vehicles ({id: {"name", "short", "maker", "slug"}}, as fleet's UEX list) of the
        ship you're seated in, or ""."""
        cls = self.seated()
        return match_class(cls, vehicles) if cls else ""


LIVE = Live()


# ---------------------------------------------------------------- cargo you hold

def cargo_file():
    """The cargo record (cargo.json, kept by game_companion from Game.log): what you've bought and not
    sold, per channel."""
    import gamelog
    return str(gamelog.CargoLedger.FILE)


def cargo_lots():
    """[{"key": "LIVE|guid", "channel", "scu", "cost", "unit", "where", "bought", "name", "commodity_id"}],
    biggest first; [] without the record."""
    import json
    try:
        with open(cargo_file(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for channel, ch in data.items():
        for guid, lot in (ch.get("lots") or {}).items():
            if lot.get("scu", 0) > 0:
                out.append(dict(lot, key=f"{channel}|{guid}", channel=channel))
    return sorted(out, key=lambda l: (l["channel"] != "LIVE", -l["scu"]))


def cargo_mtime():
    try:
        return os.path.getmtime(cargo_file())
    except OSError:
        return 0


def remove_cargo(key):
    """Take a lot off the record (lost to a crash, pirates, a server error...)."""
    import json
    import gamelog
    channel, guid = key.split("|", 1)
    path = cargo_file()
    with gamelog.cargo_lock:        # the companion may be adding a purchase
        if gamelog.CargoLedger.waiting:     # or have one it couldn't write: that goes first, or it would undo this
            gamelog.CargoLedger.waiting.save()
        return _remove_cargo(json, path, channel, guid)


def _remove_cargo(json, path, channel, guid):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    if guid not in (data.get(channel) or {}).get("lots", {}):
        return False
    del data[channel]["lots"][guid]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return True


def cargo_trades(limit=12):
    """Your latest commodity trades from the cargo record, newest first: [{"channel", "time",
    "side" (buy/sell), "scu", "unit" (aUEC per SCU), "where", "shop", "name", "commodity_id"}]."""
    import json
    try:
        with open(cargo_file(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = [dict(t, channel=ch) for ch, v in data.items() for t in (v.get("trades") or [])]
    return sorted(out, key=lambda t: t.get("time", ""), reverse=True)[:limit]
