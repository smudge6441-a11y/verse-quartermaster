"""Ship gun names: the game's class name ('KLWE_LaserRepeater_S3_8773...') -> its in-game name ('CF-337 Panther Repeater').

The names come from the Star Citizen Wiki's public API (api.star-citizen.wiki), fetched once a week in the
background and cached in ~/.cache/sc-datascreen/guns.json. Until then, or for a gun it doesn't list,
the name is spelled out from the class name ('Laser Repeater')."""
import json, os, re, threading, time

from holo import CACHE, UA, _get

PATH = os.path.join(CACHE, "guns.json")
URL = "https://api.star-citizen.wiki/api/v2/items?filter%5Btype%5D=WeaponGun&page%5Bsize%5D=500"
AGE = 7 * 86400

_names = {}


def _load():
    global _names
    try:
        _names = json.load(open(PATH, encoding="utf-8"))
        fresh = time.time() - os.path.getmtime(PATH) < AGE
    except (OSError, ValueError):
        fresh = False
    if fresh:
        return
    try:
        d = json.loads(_get(URL, timeout=30))
        names = {x["class_name"].lower(): x["name"] for x in d.get("data", []) if x.get("class_name") and x.get("name")}
        if names:
            os.makedirs(CACHE, exist_ok=True)
            json.dump(names, open(PATH, "w", encoding="utf-8"))
            _names = names
    except Exception:
        pass  # offline: keep the cache, or the spelled-out names


threading.Thread(target=_load, daemon=True).start()


def name(raw):
    cls = re.sub(r"_\d{6,}$", "", raw or "")
    n = _names.get(cls.lower())
    if n:
        return n
    # 'KLWE_LaserRepeater_S3' -> 'Laser Repeater'
    parts = [p for p in cls.split("_")[1:] if not re.fullmatch(r"S\d+", p)]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", " ".join(parts)) or cls or "Unknown"
