"""Star Citizen's Game.log, read for what the game doesn't say anywhere else: downs, deaths, quantum
jumps, crimes, sales, where you are and the cargo you buy and sell. Taken from the SC Log Overlay (the
old session HUD), which this app now stands in for; game_companion.py runs it while the game does.

  - Session: one Game.log's stats, fed line by line
  - patch_totals: the same for every earlier session on this version (logbackups), cached
  - CargoLedger: the cargo you've bought and not sold (cargo.json), read by the Trading tab
  - money.json: income and spending per session from the telemetry's balance
  - sessions.jsonl: one line per finished session

Notes on what the log can and can't tell us (2026 builds):
  - Downs = the "Incapacitated" HUD notification (reliable).
  - Deaths = respawns: an OnClientSpawned once the PU has finished loading
    ("Loading screen for pu/Pyro/..."). A return to the menu also spawns, logged
    just before "Loading screen for Frontend_Main", so a spawn only counts if no
    menu load follows within 2 s. Catches backspace, bleed-out and Klescher;
    downs you're revived from aren't deaths. Release from Klescher also spawns
    you, followed by a new jurisdiction, so a spawn inside Klescher waits 10 s
    and doesn't count if you leave Klescher in that time.
  - QT start isn't logged, only arrivals, so we count jumps rather than time.
  - Mission payouts aren't logged at all: "earned" is cargo and item shop sales only."""

import contextlib
import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

DATA = Path.home() / ".local/share/sc-planner/game"
CACHE = DATA / "backups.json"          # patch_totals' cache of each logbackups file
HISTORY = DATA / "sessions.jsonl"
# The Game.log being read; set_game_log() moves it to the channel being played (LIVE, PTU...)
GAME_LOG = Path(os.environ.get("SC_GAME_LOG") or Path.home() / "Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE/Game.log")
LOG_BACKUPS = GAME_LOG.parent / "logbackups"
USER_AGENT = "verse-quartermaster"


TS = re.compile(r"^<(\d{4}-\d\d-\d\dT[\d:.]+)Z>")
BUILD = re.compile(r'BackupNameAttachment=" Build\((\d+)\)')
VERSION = re.compile(r"ProductVersion: (\d+\.\d+)")
BRANCH = re.compile(r"^<[^>]*> Branch: sc-alpha-(\d+(?:\.\d+)+)")  # full patch for display, e.g. 4.10.2
# The branch can lag the patch (4.10.3 LIVE and PTU log sc-alpha-4.10.0), so the
# RSI Launcher's log is asked first: "SC LIVE 4.10.3-live.13165946", by build
# the launcher runs in the game's Wine prefix: its drive_c, the Wine user's AppData
_drive_c = next((p for p in GAME_LOG.parents if p.name == "drive_c"), Path.home() / "Games/star-citizen/drive_c")
LAUNCHER_LOG = _drive_c / "users" / (os.environ.get("USER") or Path.home().name) / \
    "AppData/Roaming/rsilauncher/logs/log.log"
LAUNCHER_PATCH = re.compile(r"SC [A-Z-]+ (\d+(?:\.\d+)+)-[a-z-]+\.(\d+)")
_launcher_patches = (None, {})  # (log mtime, {build: patch})


def launcher_patch(build):
    """The patch the RSI Launcher installed as this build ("4.10.3"), or None."""
    global _launcher_patches
    if not build:
        return None
    try:
        mtime = LAUNCHER_LOG.stat().st_mtime
        if mtime != _launcher_patches[0]:
            text = LAUNCHER_LOG.read_text(encoding="utf-8", errors="replace")
            _launcher_patches = (mtime, {b: v for v, b in LAUNCHER_PATCH.findall(text)})
    except OSError:
        return None
    return _launcher_patches[1].get(build)


# HOTFIX runs on LIVE's servers with the same account, so what you do there counts as LIVE. The others are test servers
LIVE_CHANNELS = ("LIVE", "HOTFIX")


def account(log):
    """Whose money, cargo and sessions this Game.log has: "LIVE" for LIVE and HOTFIX, else its folder (PTU...)."""
    folder = Path(log).parent.name
    return "LIVE" if folder in LIVE_CHANNELS else folder


_installed = (None, None)       # ((Game.log path, file id), (patch, channel))


def installed_patch(log):
    """(patch, channel) of the game build that wrote this Game.log: ("4.3.2", "LIVE"), from the launcher's
    name for its build, else its branch. (None, channel) if the log doesn't say; (None, None) without a log.
    Reads the log's first 256 KB, where the build is, once per new log (the game starts a new file each launch)."""
    global _installed
    if not log:
        return None, None
    try:
        st = os.stat(log)
    except OSError:
        return None, None
    key = (log, st.st_ino)
    if _installed[0] == key and _installed[1][0]:
        return _installed[1]
    build = branch = None
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            head = f.read(256 * 1024)
    except OSError:
        head = ""
    if (m := BUILD.search(head)):
        build = m[1]
    if (m := re.search(r"Branch: sc-alpha-(\d+(?:\.\d+)+)", head)):
        branch = m[1]
    out = (launcher_patch(build) or branch, os.path.basename(os.path.dirname(log)) or None)
    _installed = (key, out)
    return out


HANDLE = re.compile(r"AccountLoginCharacterStatus_Character> .* name (\S+) - state STATE_CURRENT")
NOTIFY = re.compile(r'<SHUDEvent_OnNotification> Added notification "([^"]*)')
QT_ARRIVED = re.compile(r"<Quantum Drive Arrived.*?\| NOT AUTH \| (\w+?)_(\d{6,})\[")
# Leaving the pilot seat is logged; sitting down isn't, but navigation lines name the ship while seated
SEAT_LEFT = re.compile(r"ClearDriver: Local client .* control token for '(\w+?)_(\d{6,})'")
NAV = re.compile(r"\[ItemNavigation\].*?\| NOT AUTH \| (\w+?)_(\d{6,})\[")
# Names whatever you're controlling now: your character on foot, or a vehicle with
# no nav system (ATLS suits like the Ikti). Infrequent, but the only sign of those
ACTOR = re.compile(r"<ActorAction_ResetActionState> .*?Player: (\w+?)(?:_(\d{6,}))? ")
MAKERS = {"ARGO": "Argo", "ANVL": "Anvil", "AEGS": "Aegis", "DRAK": "Drake", "ORIG": "Origin",
          "CRUS": "Crusader", "CNOU": "C.O.", "GRIN": "Greycat", "TMBL": "Tumbril", "MRAI": "Mirai",
          "ESPR": "Esperia", "KRIG": "Kruger", "BANU": "Banu", "XNAA": "Aopoa", "GAMA": "Gatac",
          "RSI": "RSI", "MISC": "MISC"}
QT_ROUTE = re.compile(r"Successfully calculated route to (\S+)")
JOINED = re.compile(r"You have joined channel '(.+) : (\S+)'")
# a ship blown up: its id, owner, why, and who did it (AI ships have owner [0])
DESTROYED = re.compile(r"<Vehicle Destroyed> Vehicle '[^']*' \[(\d+)\] .*?\(owner player \[(\d+)\].*?"
                       r"destroyed: reason \[(\w+)\].*? killer '([^']*)' \[(\d+)\]")
LEFT = re.compile(r"You have left the channel '(.+) : (\S+)'")
JURISDICTION = re.compile(r"Entered (.+?) Jurisdiction")
# Plotting a QT route logs where you are now, by its in-game name ("New Babbage",
# "Pyro I", "Nyx System"); it's the only plain current-location line in the log
START_LOC = re.compile(r"Projected Start Location is (.+?) for route to destination")
LOADING = re.compile(r"Loading screen for (\w+)")
LOADING_CLOSED = re.compile(r"closed after ([\d.]+) seconds")
JUMP_POINT = re.compile(r"rs_ext_([a-z]+)-([a-z]+)_jp", re.I)

# Jump tunnels aren't logged, so the system comes from names that give it away
SYSTEMS = ("Stanton", "Pyro", "Nyx", "Magnus", "Castra", "Terra")
SYSTEM_ABBR = {"stan": "Stanton"}
SYSTEM_COLOURS = {"Stanton": "44FF44", "Nyx": "4DA6FF", "Pyro": "FF5555"}
SYSTEM_PLACES = {
    "Stanton": r"new ?babbage|microtech|hurston|lorville|arccorp|area ?18|crusader|orison|everus|tressler|"
               r"baijini|seraphim|grim ?hex|klescher|aberdeen|arial|magda|ita|daymar|cellin|yela|lyria|"
               r"wala|calliope|clio|euterpe|(cru|arc|hur|mic)-l\d",
    "Pyro": r"ruin station|checkmate|orbituary|starlight|gaslight|patch city|rat's nest|bloom|monox|"
            r"terminus|endgame|rough & ready|pyam",
    "Nyx": r"levski|delamar|keeger|glaciem",
}
# The planet (or moon) a place belongs to, for "Stanton · microTech · New Babbage".
# Only places whose parent is certain; anything else shows without one
PLACE_BODY = [
    (r"lorville|everus|hur-l\d|arial|aberdeen|magda|ita|klescher", "Hurston"),
    (r"new ?babbage|tressler|mic-l\d|calliope|clio|euterpe", "microTech"),
    (r"area ?18|baijini|arc-l\d|lyria|wala", "ArcCorp"),
    (r"orison|seraphim|cru-l\d|cellin|daymar|yela|grim ?hex", "Crusader"),
    (r"levski", "Delamar"),
]
ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V", "6": "VI"}
# Things loading near you (door sensors etc.) name the planet's container:
# pu/system/stanton/stanton4.socpak is microTech. QT arrivals at planets often
# aren't logged at all, so this is how a QT to New Babbage shows up as microTech
PLANET_CONTAINER = re.compile(r"pu/system/([a-z]+)/([a-z]+)(\d)([a-z]?)\.socpak", re.I)
STANTON_BODIES = {"1": "Hurston", "2": "Crusader", "3": "ArcCorp", "4": "microTech",
                  "1a": "Arial", "1b": "Aberdeen", "1c": "Magda", "1d": "Ita",
                  "2a": "Cellin", "2b": "Daymar", "2c": "Yela",
                  "3a": "Lyria", "3b": "Wala",
                  "4a": "Calliope", "4b": "Clio", "4c": "Euterpe"}


MOONS = {name for key, name in STANTON_BODIES.items() if not key.isdigit()}
# Pyro's planets that have names in game (and at UEX); the rest are "Pyro I", "Pyro V"
PYRO_NAMES = {"2": "Monox", "3": "Bloom", "6": "Terminus"}


def pyro_body(num):
    """Pyro planet by number: 3 -> Bloom, 5 -> Pyro V."""
    return PYRO_NAMES.get(num, f"Pyro {ROMAN.get(num, num)}")


def orbit_station(planet, point=None):
    """UEX's station at planet's Lagrange point, or in its low orbit with no
    point: ("Bloom", "1") -> Starlight Service Station, ("Crusader",) -> Seraphim
    Station. None unless exactly one station is there."""
    want = (f"{planet} Lagrange Point {point}" if point else planet).lower()
    found = {v[3] for v in PLACES.values() if len(v) > 4 and v[4] and v[4].lower() == want}
    return found.pop() if len(found) == 1 else None


def pyro_station(num, point=None):
    """Station at Pyro planet num's Lagrange point (or low orbit): (3, 1) ->
    Starlight Service Station. UEX names a few planets by number in its orbits
    (Pyro VI Lagrange Point 3 is Terminus's), so both names are tried."""
    for planet in dict.fromkeys((pyro_body(num), f"Pyro {ROMAN.get(num, num)}")):
        if (name := orbit_station(planet, point)):
            return name
    return None


def pyro_rest_stop(num, point):
    """Station at Pyro planet num's Lagrange point: (2, 4) -> Checkmate Station.
    "Pyro 3 L5 rest stop" if UEX has none there, or several (Bloom L5)."""
    return pyro_station(num, point) or f"Pyro {num} L{point} rest stop"


def container_body(m):
    """(system, planet or moon) for a PLANET_CONTAINER match, or None."""
    system, num, moon = m[1].title(), m[3], m[4].lower()
    if system == "Stanton":
        body = STANTON_BODIES.get(num + moon)
    elif system == "Pyro" and not moon:   # Pyro's moons aren't named here
        body = pyro_body(num)
    else:
        body = None
    return (system, body) if body else None


# Every outpost, station, city and moon with its system / planet / moon, from
# UEX's public API (refreshed weekly in the background, kept for offline use).
# Names as the game shows them, e.g. "Shubin Mining Facility SMO-22" -> microTech
PLACES_FILE = CACHE.parent / "places.json"
UEX_API = "https://api.uexcorp.space/2.0/"
PLACES_MAX_AGE = 7 * 86400
# place_key(name) -> [system, planet, moon or None, name, orbit or None]. The orbit is
# kept for stations only ("Bloom Lagrange Point 1", or "Crusader" in low orbit)
PLACES = {}
GAME_CASE = {"microtech": "microTech", "arccorp": "ArcCorp"}
# Stanton's rest stops by planet number, as the game's ids number them (RR_S3_L4)
LAGRANGE = {"1": "HUR", "2": "CRU", "3": "ARC", "4": "MIC"}
LAGRANGE_BODY = {code: STANTON_BODIES[num] for num, code in LAGRANGE.items()}  # CRU -> Crusader
# QT targets a mission puts out in space (MISSION_QT_..._Beacon), as the HUD names them
MISSION_POINTS = ("mission beacon", "bounty beacon")
# Asteroid belts and rings, from their QT ids (rs_asmbl_keeger_02)
BELTS = {"keeger": "Keeger Belt", "glaciem": "Glaciem Ring", "aaron": "Aaron Halo"}


def place_key(name):
    """Lookup key: letters and digits only, and 0 read as O (UEX writes SM0-22,
    the game SMO-22)."""
    return re.sub(r"[^a-z0-9]", "", name.lower()).replace("0", "o")


# Location ids the name rules don't know, so new places after a patch can be
# added: one row each (first seen, kind, id, shown as). None keeps them in memory
UNKNOWN_FILE = DATA / "unknown-places.tsv"
UNKNOWN_SEEN = None   # id -> shown as, loaded from UNKNOWN_FILE on first use


def note_unknown(kind, raw, shown):
    """Remember a location id that only got the generic tidy-up ("route" for a
    QT target, "station" for an inventory location), unless UEX knows the name."""
    global UNKNOWN_SEEN
    if not PLACES or place_key(shown) in PLACES:
        return   # (no place list yet: everything would look unknown)
    key = re.sub(r"_?\{[0-9A-Fa-f-]+\}(\.socpak)?$|_\d{6,}$", "", raw)
    if UNKNOWN_SEEN is None:
        UNKNOWN_SEEN = {}
        with contextlib.suppress(OSError, AttributeError):   # (AttributeError: UNKNOWN_FILE None)
            for row in UNKNOWN_FILE.read_text().splitlines()[1:]:
                if len(cols := row.split("\t")) >= 4:
                    UNKNOWN_SEEN[cols[2]] = cols[3]
    if key in UNKNOWN_SEEN:
        return
    UNKNOWN_SEEN[key] = shown
    if UNKNOWN_FILE is None:
        return
    with contextlib.suppress(OSError):
        UNKNOWN_FILE.parent.mkdir(parents=True, exist_ok=True)
        new = not UNKNOWN_FILE.exists()
        with UNKNOWN_FILE.open("a") as f:
            if new:
                f.write("first seen\tkind\tid\tshown as\n")
            f.write(f"{dt.date.today()}\t{kind}\t{key}\t{shown}\n")


def load_places():
    global PLACES
    try:
        PLACES = json.loads(PLACES_FILE.read_text())
    except (OSError, ValueError):
        PLACES = {}


# Other players' ships we've crewed, by vehicle id -> [ship, owner]. After a relog
# the game doesn't log joining the ship's channel again, only its navigation lines
CREW_FILE = CACHE.parent / "crew-ships.json"
CREW_SHIPS = {}


def load_crew_ships():
    global CREW_SHIPS
    try:
        CREW_SHIPS = json.loads(CREW_FILE.read_text())
    except (OSError, ValueError):
        CREW_SHIPS = {}


def remember_crew_ship(vid, crew):
    if CREW_SHIPS.get(vid) == list(crew):
        return
    CREW_SHIPS.pop(vid, None)
    CREW_SHIPS[vid] = list(crew)
    for old in list(CREW_SHIPS)[:-50]:  # the latest 50 are plenty
        del CREW_SHIPS[old]
    with contextlib.suppress(OSError):
        CREW_FILE.parent.mkdir(parents=True, exist_ok=True)
        CREW_FILE.write_text(json.dumps(CREW_SHIPS))


def refresh_places():
    """Download the place lists if ours is over a week old. Quietly does nothing
    when offline; the copy on disk (or the built-in tables) is used instead."""
    global PLACES
    import urllib.request
    try:
        # (an older copy without the names or orbits is fetched again)
        if (time.time() - PLACES_FILE.stat().st_mtime < PLACES_MAX_AGE
                and all(len(v) > 4 for v in list(PLACES.values())[:1])):
            return
    except OSError:
        pass
    out = {}
    try:
        for kind in ("moons", "cities", "space_stations", "outposts"):
            req = urllib.request.Request(UEX_API + kind, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as r:
                rows = json.load(r).get("data") or []
            for row in rows:
                if not row.get("name"):
                    continue
                planet = row.get("planet_name")
                moon = None if kind == "moons" else row.get("moon_name")
                orbit = None
                if kind == "space_stations" and not moon and not row.get("is_decommissioned"):
                    orbit = row.get("orbit_name")
                    if (m := re.fullmatch(r"(.+) Lagrange Point \d", orbit or "")):
                        # its planet by the orbit: UEX has Endgame (Pyro VI L3) under Pyro IV
                        planet = m[1]
                if (m := re.fullmatch(r"Pyro ([IVX]+)", planet or "")):
                    num = next((k for k, v in ROMAN.items() if v == m[1]), None)
                    planet = pyro_body(num) if num else planet   # Pyro VI -> Terminus
                planet = GAME_CASE.get((planet or "").lower(), planet)
                out[place_key(row["name"])] = [row.get("star_system_name"), planet, moon, row["name"], orbit]
    except Exception:  # noqa: BLE001 - network, JSON, anything: keep what we have
        return
    if out:
        PLACES_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PLACES_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(out))
        tmp.replace(PLACES_FILE)
        PLACES = out


def station_name(code):
    """A rest stop's full name from its code, as UEX has it: "ARC-L4" -> "ARC-L4
    Faint Glen Station". The code as it is if UEX doesn't know it, or has several
    names it could be short for ("Shubin Mining Facility", "ArcCorp")."""
    if (m := re.fullmatch(r"([A-Z]{3})-LEO", code)) and m[1] in LAGRANGE_BODY:
        return orbit_station(LAGRANGE_BODY[m[1]]) or code   # CRU-LEO -> Seraphim Station
    key = place_key(code)
    found = {v[3] for k, v in PLACES.items() if k.startswith(key) and len(v) > 3 and v[3]}
    return found.pop() if len(found) == 1 else code


# A guessed name (a QT target that doesn't say which station it is), until the
# station names itself on arrival
GUESS = " (probably)"


def body_of(place):
    """The planet a place belongs to (or the moon, for an outpost on one), or
    None. Pyro's planets are numbered: "Pyro 3 L5 rest stop" -> Bloom."""
    if not place:
        return None
    place = place.removesuffix(GUESS)
    if (p := PLACES.get(place_key(place))) and (p[2] or p[1]):
        return p[2] or p[1]
    if (m := re.match(r"Pyro (\d)\b", place)):
        return pyro_body(m[1])
    for pattern, body in PLACE_BODY:
        if re.search(rf"(?<![a-z])({pattern})(?![a-z])", place, re.I):
            return body
    return None
# Jurisdictions that only exist in one system (UEE and Ungoverned are in several).
# Stanton's company ones are left out: they've been announced at Levski and in Nyx
JURISDICTION_SYSTEM = {"Klescher Rehabilitation": "Stanton", "People's Alliance": "Nyx",
                       "Rough & Ready": "Pyro", "Citizens for Prosperity": "Pyro", "Headhunters": "Pyro"}
# Opening your inventory names the station you're at: Stanton4_NewBabbage, Nyx_Levski,
# RR_P2_L4 (a Pyro rest stop), RR_ARC_L1, RR_JP_PyroStanton (Pyro's side of the jump)
INVENTORY_AT = re.compile(r"<RequestLocationInventory> .*? for Location\[([^\]]+)\]")
REST_STOP_SYSTEM = {"P": "Pyro", "S": "Stanton", "ARC": "Stanton", "CRU": "Stanton", "HUR": "Stanton",
                    "MIC": "Stanton"}
# Commodity sales: amount is the aUEC paid for the whole lot. A successful sale
# logs no response; a refused one logs an error about a second later.
# Mission payouts aren't logged at all, so "earned" is cargo and item shop sales only.
SELL = re.compile(r"<CEntityComponentCommodityUIProvider::SendCommoditySellRequest> .*?amount\[([\d.]+)\]")
SELL_FAILED = "Commodity Transaction Response Error"
# Item shop sales (weapons, armour, clothes, ship parts): SendShopSellRequest with
# client_price for the whole quantity, then a ShopFlowResponse with result[Success]
# type[Selling] (seen at Levski's cargo office shop, 4.10.3). Refinery ore sales
# log no amount at all, so they can't be counted
SHOP_SELL = re.compile(r"<CEntityComponentShop\w*::Send\w*Sell\w*Request> .*?client_price\[([\d.]+)\]")
SHOP_SOLD = re.compile(r"<CEntityComponentShop\w*::RmShopFlowResponse> .*?result\[(\w+)\] type\[Selling\]")
# Cargo bought at a commodity kiosk: the lot's total price, the price per centi-SCU, the commodity's
# game GUID (the log never names it) and the quantity in cSCU. Sales name the GUID and SCU too
CARGO_BUY = re.compile(r"<CEntityComponentCommodityUIProvider::SendCommodityBuyRequest> .*?shopName\[([^\]]*)\]"
                       r".*?price\[([\d.]+)\] shopPricePerCentiSCU\[([\d.]+)\] resourceGUID\[([0-9a-f-]+)\]"
                       r".*?quantity\[([\d.]+) cSCU\]")
CARGO_SELL = re.compile(r"SendCommoditySellRequest> .*?shopName\[([^\]]*)\].*?amount\[([\d.]+)\]"
                        r".*?resourceGUID\[([0-9a-f-]+)\].*?quantity\[([\d.]+)\]")
# Sold straight from the ship (CargoGrid) or a hangar (Location), the quantity is everything you have there, and only
# the box list says what you picked. For ResourceContainer sales it's the other way round: the list can miss boxes
SELL_PICKED = re.compile(r"transactionMode\[(?:CargoGrid|Location)\]")
SHOP_ID = re.compile(r"\bshopId\[(\d+)\]")
SELL_BOXES = re.compile(r"boxSize\[([\d.]+)\] \| unitAmount\[([\d.]+)\]")


def sold_scu(line, quantity):
    """How many SCU a sale line really sells."""
    boxes = sum(float(size) * float(n) for size, n in SELL_BOXES.findall(line)) if SELL_PICKED.search(line) else 0
    return min(boxes, quantity) if boxes else quantity


# The server you're on, logged as you join: pub_euw1b_13165946_050 (live/ptu, region, build, number)
SHARD = re.compile(r"New Shard Id: ((pub|ptu|eptu|tp)_([a-z]+\d)[a-z]?_\d+_(\d+))")
SHARD_REGIONS = {"use1": "US East", "use2": "US East", "usw1": "US West", "usw2": "US West", "euw1": "EU West",
                 "euw2": "EU West", "euc1": "EU Central", "eun1": "EU North", "apse1": "Asia SE",
                 "apse2": "Australia", "ape1": "Asia East", "apne1": "Asia NE", "sae1": "S. America"}


def vehicle_name(cls):
    """ARGO_ATLS_GEO_IKTI_NTLS -> Argo ATLS GEO Ikti."""
    maker, *rest = cls.split("_")
    rest = [w for w in rest if w != "NTLS"]          # a build tag, not part of the name
    return " ".join([MAKERS.get(maker, maker)] + [w if len(w) < 4 or w in ("ATLS",) else w.title() for w in rest])


def pretty_place(raw):
    """Best-effort readable name for an internal QT destination id."""
    original = raw
    raw = re.sub(r"_?\{[0-9A-Fa-f-]+\}\.socpak$", "", raw)
    raw = re.sub(r"^LOC_|_LOC$|_\d{6,}$", "", raw)
    low = raw.lower()
    if low.startswith("navpoint_dynamic"):
        return "map marker"
    if low.startswith("partymembermarker"):
        return "party member"
    if low.startswith("mission_qt"):  # MISSION_QT_Quantum_Beacon_LongRange, MISSION_QT_Bounty_Beacon
        return MISSION_POINTS[1] if "bounty" in low else MISSION_POINTS[0]
    if "encounter" in low:
        return "encounter site"
    if (m := re.match(r"rs_ext_(\w+?)-(\w+?)_jp\d*$", low)):
        sys_name = {"stan": "Stanton"}
        return f"{sys_name.get(m[1], m[1].title())}–{sys_name.get(m[2], m[2].title())} jump point"
    if (m := re.fullmatch(r"rs_ext_(hur|cru|arc|mic)-leo\d*", low)):   # rs_ext_cru-leo1 -> Seraphim Station
        return station_name(f"{m[1].upper()}-LEO")
    if (m := re.fullmatch(r"pyro(\d)", low)):   # the planet itself: pyro5 -> Pyro V
        return pyro_body(m[1])
    if (m := re.fullmatch(r"stanton(\d[a-z]?)", low)) and m[1] in STANTON_BODIES:   # stanton2b -> Daymar
        return STANTON_BODIES[m[1]]
    if (m := re.match(r"rs_ext_pyro(\d)_l(\d)$", low)):
        return pyro_rest_stop(m[1], m[2])
    if (m := re.match(r"rs_ext_pyro(\d)_leo$", low)):   # low orbit: rs_ext_pyro3_leo is Orbituary
        return pyro_station(m[1]) or f"{pyro_body(m[1])} orbit"
    if low.startswith("ab_pyro_final_set_dungeon"):
        # Pyro's abandoned stations. -001 was the route to PYAM-SUPVISR-3-4
        return "PYAM-SUPVISR-3-4" if low.endswith("-001") else "abandoned station"
    if (m := re.match(r"rs_ext_(\D+)(\d*)_l(\d)$", low)):
        return f"{m[1].title()} {m[2]} L{m[3]} rest stop".replace("  ", " ")
    if (m := re.match(r"rr_s(\d)_l(\d)$", low)) and m[1] in LAGRANGE:  # RR_S3_L4 -> ARC-L4 ...
        return station_name(f"{LAGRANGE[m[1]]}-L{m[2]}")
    if (m := re.match(r"social_\d+_([a-z]+)_segment_rckcrk_(\d+)$", low)):
        return f"{BELTS.get(m[1], m[1].title())} · Rockcracker {int(m[2])}"
    if (m := re.match(r"rs_asmbl_([a-z]+)_\d+$", low)):
        return BELTS.get(m[1], m[1].title())
    if low.startswith("hurdyn_cluster_"):   # like Shubin's: the outpost names itself on arrival (HDMS-Anderson)
        return "HDMS outpost"
    if low.startswith("rayari_cluster_"):
        return "Rayari outpost"
    if low.startswith("ab_collector_gas"):
        return "abandoned gas collector"
    if raw == "ObjectContainer_RestStop":    # a planet's orbital station (Port Tressler), which one isn't said
        return "orbital station"
    if low.startswith("shubin_cluster_"):
        # the QT target id only; the facility's code (SMO-22) arrives with the
        # next route plotted from there ("Projected Start Location is ...")
        return "Shubin Mining Facility"
    if (m := re.match(r"OOC_[A-Za-z]+_\d+[a-z]?_(\w+)$", raw)):   # OOC_Stanton_4b_Clio -> Clio
        name = m[1].replace("_", " ")
        return {"microtech": "microTech", "arccorp": "ArcCorp"}.get(name.lower(), name)
    raw = re.sub(r"^ObjectContainer_|^em_", lambda m: "" if m[0] != "em_" else "emergency_", raw)
    raw = re.sub(r"_\d{3}_", "_", raw)
    raw = re.sub(r"_all-\d+$|-\d{3}$", "", raw, flags=re.I)  # levski_all-001 -> levski
    raw = re.sub(r"_City$", "", raw)  # Lorville_City -> Lorville, as UEX names it
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw).replace("_", " ").split()
    name = " ".join(w if w.isupper() else w.capitalize() for w in words)
    note_unknown("route", original, name)
    return name


def system_of(place):
    """The star system a place name is in, or None if it doesn't say. A
    "<System> Gateway" is the station leading *to* that system, and a jump point
    has a system at each end, so those are None too."""
    if not place or re.search(r"gateway|jump point", place, re.I):
        return None
    place = place.removesuffix(GUESS)
    if (p := PLACES.get(place_key(place))) and p[0]:
        return p[0]
    # letters-only edges, so ids like OOC_Stanton_4 and levski_all-001 match too
    for name in SYSTEMS:
        if re.search(rf"(?<![a-z]){name}", place, re.I):
            return name
    for name, pattern in SYSTEM_PLACES.items():
        if re.search(rf"(?<![a-z])({pattern})(?![a-z])", place, re.I):
            return name
    return None


def inventory_system(loc_id):
    """System for a RequestLocationInventory location id, or None."""
    if (m := re.match(r"RR_JP_([A-Z][a-z]+)", loc_id)):
        return m[1] if m[1] in SYSTEMS else None
    if (m := re.match(r"RR_([A-Z]+)\d*_", loc_id)):
        return REST_STOP_SYSTEM.get(m[1])
    return system_of(loc_id)


def inventory_place(loc_id):
    """Readable name for a RequestLocationInventory location id."""
    original = loc_id
    if (m := re.match(r"RR_JP_[A-Z][a-z]+([A-Z][a-z]+)$", loc_id)):
        return f"{m[1]} Gateway"  # RR_JP_PyroStanton: Pyro's station for the jump to Stanton
    if (m := re.match(r"RR_P(\d)_L(\d)$", loc_id)):
        return pyro_rest_stop(m[1], m[2])  # as pretty_place names the QT target
    if (m := re.match(r"RR_P(\d)_LEO$", loc_id)):
        return pyro_station(m[1]) or f"{pyro_body(m[1])} orbit"  # RR_P3_LEO -> Orbituary
    if (m := re.match(r"RR_S(\d)_(L\d)$", loc_id)) and m[1] in LAGRANGE:
        return station_name(f"{LAGRANGE[m[1]]}-{m[2]}")  # RR_S3_L4 -> ARC-L4 ...
    if (m := re.match(r"RR_([A-Z]+\d*)_([A-Z]+\d*)$", loc_id)):
        return station_name(f"{m[1]}-{m[2]}")  # RR_ARC_L1 -> ARC-L1 ...
    if (m := re.search(r"_HurdynMining_HDMS([A-Za-z]+)$", loc_id)):
        return f"HDMS-{m[1]}"   # Stanton1b_HurdynMining_HDMSAnderson, as UEX names it
    if (m := re.search(r"_RayariHydro_([A-Za-z]+)$", loc_id)):
        return f"Rayari {m[1]} Research Outpost"   # Stanton4a_RayariHydro_Anvik
    if (m := re.fullmatch(r"Outpost_[A-Z]+_\w+?_([A-Za-z]+)(?:_\d+)?", loc_id)):
        return m[1]   # Outpost_PAF_Stanton2b_Attritus_1 -> Attritus
    if loc_id.startswith("PrisonMine_"):
        return "Klescher"
    if (m := re.search(r"Shubin_([A-Za-z]+)_(\d+)$", loc_id)):
        return f"Shubin Mining Facility {m[1]}-{m[2]}"   # Stanton4a_Shubin_SMCa_6, as UEX names it
    if (m := re.match(r"AsteroidClusterBase_[A-Za-z]+_(?:Social_)?([A-Za-z]+)_\d+$", loc_id)):
        return BELTS.get(m[1].lower(), m[1])  # a base in the Keeger Belt
    loc_id = re.sub(r"^AsteroidClusterBase_|_\d+$", "", loc_id)
    loc_id = re.sub(rf"^({'|'.join(SYSTEMS)})\w*?_", "", loc_id)  # Stanton4_, Nyx_
    loc_id = re.sub(r"^Social_", "", loc_id)
    # QVExtraction -> QV Extraction
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", loc_id).replace("_", " ").split()
    name = " ".join(words)
    note_unknown("station", original, name)
    return name


class Session:
    """Stats for one Game.log, built up line by line."""

    def __init__(self):
        self.handle = None
        self.build = None
        self.version = None
        self.branch = None
        self.start = None
        self.last = None
        self.ended = None
        self.downs = 0
        self.deaths = 0
        self.in_pu = False  # PU loaded, so the next spawn is a respawn
        self.pending_spawn = None
        self.spawn_wait = 2
        self.qt_jumps = 0
        self.crimes = 0
        self.earned = 0
        self.last_sale = 0
        self.cargo_sold = False   # that sale is in cargo_events
        self.shop_sale = 0   # an item shop sale waiting for its response
        self.qt_dest = None
        self.qt_dest_raw = None
        self.last_dest = None
        self.ship = None
        self.parked = None  # (vehicle id, name) of the ship we got out of
        self.ship_from_actor = False  # ship came from an ACTOR line, so on-foot clears it
        self.crew_of = None  # (ship, owner): crewing another player's ship, from its channel
        self.jurisdiction = None
        self.armistice = False
        self.system = None
        self.body_hint = None  # planet of a location the table doesn't know (an outpost)
        self.location = None  # in-game name of where we are, if the log has said
        self.inventory_at = None  # (location id, name) of the last station inventory loaded
        self.route = None  # where the plotted QT route goes, until we arrive
        self.prison_since = None  # sentence length isn't logged, so we time it ourselves
        self.prison_seconds = 0  # finished stays in Klescher this session
        self.prison_first = None  # first jurisdiction was Klescher (logged in while inside)
        self.prison_login = None  # when that first Klescher entry happened
        self.last_down = None
        self.flash = None  # (text, colour, log time)
        # cargo bought and sold this session, for the cargo record (CargoLedger): (log time, "buy", guid,
        # SCU, cost, price per SCU, shop, where) or (log time, "sell", guid, SCU, where, amount, shop),
        # or (log time, "unsold") when the game then turns that sale down
        # A trade made before the log had said which station this is only has the system for its place. Once the
        # name is known and the same shop shows up again: (log time, "place", [those trades' log times], where)
        self.cargo_events = []
        self.unplaced = {}      # shop id: log times of its trades with only the system for a place
        self.shard = None   # ("EU West", "050", "pub_euw1b_..._050")
        self.kills = 0          # ships you destroyed this session (not your own, not self-destructs)
        self.killed = set()     # their vehicle ids: a ship can be logged at each damage level
        self.contracts_done = 0
        self.contracts_failed = 0

    def feed(self, line):
        m = TS.match(line)
        if not m:
            return
        t = dt.datetime.fromisoformat(m[1]).replace(tzinfo=dt.timezone.utc)
        if self.start is None:
            self.start = t
        self.last = t
        if self.pending_spawn and (t - self.pending_spawn).total_seconds() > self.spawn_wait:
            self.pending_spawn = None
            self.deaths += 1
            self.ship = self.parked = self.crew_of = None
            self.location = self.route = None  # respawned in a medical bed somewhere
            self.flash = ("DIED", "#ff5555", t)

        if self.build is None and (m := BUILD.search(line)):
            self.build = m[1]
        elif self.version is None and (m := VERSION.search(line)):
            self.version = m[1]
        elif self.branch is None and (m := BRANCH.search(line)):
            self.branch = m[1]
        elif (m := HANDLE.search(line)):
            self.handle = m[1]
        elif (m := NOTIFY.search(line)):
            self._notification(m[1], t)
        elif "<Vehicle Destroyed>" in line and (m := DESTROYED.search(line)):
            vid, owner, reason, killer, killer_id = m.groups()
            if (killer == self.handle and reason != "SelfDestruct" and owner != killer_id
                    and vid not in self.killed):
                self.killed.add(vid)
                self.kills += 1
        elif (m := START_LOC.search(line)):
            self._at(m[1].strip())
        elif (m := INVENTORY_AT.search(line)):
            # The station or outpost you're at: the game loads its inventory as you
            # arrive. Kept when we already have a fuller name for the same place
            # (a route's "HUR-L5 High Course Station" beats the id's "HUR-L5")
            sys_name, name = inventory_system(m[1]), inventory_place(m[1])
            self.inventory_at = (m[1], name)
            if sys_name and not (self.location and place_key(name) in place_key(self.location)
                                 and not self.location.endswith(GUESS)):
                self.system, self.location = sys_name, name   # (and a guess is confirmed or corrected)
            if (self.location == name and body_of(name) is None
                    and (b := re.search(r"Stanton(\d[a-z]?)_", m[1])) and b[1] in STANTON_BODIES):
                # an outpost UEX doesn't list: its moon from the id beats a guess
                # from the planet we flew past (Outpost_PAF_Stanton2b_Attritus: Daymar)
                self.body_hint = STANTON_BODIES[b[1]]
            if self.route and place_key(name) in place_key(self.route):
                self.route = None  # got there another way than QT
        elif "/system/" in line and (m := PLANET_CONTAINER.search(line)) and (found := container_body(m)):
            # Near a planet or moon. Keeps a location that's already on it
            # (New Babbage on microTech); otherwise that's where we are now
            sys_name, body = found
            on_it = self.location == body or (body_of(self.location) == body and self.location not in MOONS)
            unplaced = (self.location and sys_name == self.system and body_of(self.location) is None
                        and not re.search(r"gateway|jump point", self.location, re.I))
            if unplaced and self.body_hint in (None, body):
                self.body_hint = body     # an outpost the table doesn't know: it's on this planet
            elif not on_it:               # (a moon isn't "on" its planet: Euterpe -> microTech moves)
                self.system, self.location = sys_name, body
        elif (m := QT_ROUTE.search(line)):
            # since PTU 13461600 a destination is only a number, which names nothing
            self.qt_dest = "map marker" if m[1].isdigit() else pretty_place(m[1])
            self.qt_dest_raw = m[1]
            if self.qt_dest == "orbital station" and (guess := self._orbital_guess()):
                self.qt_dest = guess + GUESS   # "Port Tressler (probably)" from around microTech
            if self.location and place_key(self.qt_dest) == place_key(self.location):
                self.location = None  # plotting to where we "arrived": the jump stopped short
            if self.qt_dest not in ("map marker", "party member"):
                self.route = self.qt_dest
        elif (m := QT_ARRIVED.search(line)):
            self.qt_jumps += 1
            self.last_dest = self.qt_dest
            self._arrived(self.qt_dest_raw, self.qt_dest)
            self._seated(m[1], m[2])
            self.flash = (f"QT arrived{': ' + self.last_dest if self.last_dest else ''}", "#7fc8ff", t)
        elif (m := SEAT_LEFT.search(line)):
            if self.ship:
                self.parked = (m[2], self.ship)
            self.ship = None
        elif (m := NAV.search(line)) and "PostInitialize" not in line:  # those fire for ships loading in nearby
            self._seated(m[1], m[2])
        elif (m := ACTOR.search(line)) and "ui_entity" not in m[1]:
            if m[2] and m[1].split("_")[0] in MAKERS:      # driving a vehicle
                self.ship, self.ship_from_actor = vehicle_name(m[1]), True
            elif m[1] == self.handle and self.ship_from_actor:  # back on foot
                self.ship, self.ship_from_actor = None, False
        elif "<Join PU>" in line or "Loading screen for Frontend" in line:
            self.in_pu = False
            self.pending_spawn = None
            # back at the menu: leaving a crewed ship's channel isn't logged then, so
            # forget it; a relog into it is picked up again from CREW_SHIPS
            self.ship = self.crew_of = None
            self.ship_from_actor = False
        elif (m := LOADING.search(line)):
            self.in_pu = True
            # logging in: "pu" is Stanton, other systems are named
            system = "Stanton" if m[1].lower() == "pu" else m[1].title()
            # 5.0 names where you are (the station's inventory) while the loading screen is still
            # up, so a place found since it opened is kept; one from before the load is forgotten
            opened = t - dt.timedelta(seconds=float(c[1])) if (c := LOADING_CLOSED.search(line)) else t
            if not (self.location and self.location_at and self.location_at >= opened
                    and (self.system in (None, system))):
                self.location = self.route = None
            self.system = system
            self.unplaced.clear()       # another server: its shops have other ids
        elif "OnClientSpawned" in line:
            if self.in_pu:
                self.pending_spawn = t
                self.spawn_wait = 10 if self.in_prison() else 2
        elif (m := CARGO_BUY.search(line)):
            self._unplaced(line)
            self.cargo_events.append((TS.match(line)[1], "buy", m[4], float(m[5]) / 100, float(m[2]),
                                      float(m[3]) * 100, m[1], self.location or self.system or ""))
        elif (m := SELL.search(line)):
            self.last_sale = round(float(m[1]))
            self.earned += self.last_sale
            self.cargo_sold = bool(c := CARGO_SELL.search(line))
            if c:
                self._unplaced(line)
                self.cargo_events.append((TS.match(line)[1], "sell", c[3], sold_scu(line, float(c[4])),
                                          self.location or self.system or "", float(c[2]), c[1]))
        elif (m := SHARD.search(line)):
            region = SHARD_REGIONS.get(m[3], m[3].upper())
            self.shard = (("PTU " if m[2] != "pub" else "") + region, m[4], m[1])
        elif (m := SHOP_SELL.search(line)):
            self.shop_sale = round(float(m[1]))
        elif (m := SHOP_SOLD.search(line)):
            if m[1] == "Success":
                self.earned += self.shop_sale
            self.shop_sale = 0
        elif SELL_FAILED in line and "type[Selling]" in line:
            self.earned -= self.last_sale
            self.last_sale = 0
            if self.cargo_sold:
                self.cargo_events.append((TS.match(line)[1], "unsold"))
                self.cargo_sold = False
        elif "CCIGBroker::FastShutdown" in line:
            self.ended = t
        if self.unplaced and self._at_station() and (m := SHOP_ID.search(line)) and m[1] in self.unplaced:
            self.cargo_events.append((TS.match(line)[1], "place", self.unplaced.pop(m[1]), self.location))

    def _at_station(self):
        """True if the log has said which place we're at, not just the planet or a guess."""
        return bool(self.location) and not self.location.endswith(GUESS) and self.location not in (
            *STANTON_BODIES.values(), *PYRO_NAMES.values())

    def _unplaced(self, line):
        """Remember a cargo trade the log hasn't given a place for."""
        if not self.location and (m := SHOP_ID.search(line)):
            self.unplaced.setdefault(m[1], []).append(TS.match(line)[1])

    def _notification(self, text, t):
        if text.startswith("Incapacitated:"):
            # one down can raise the tip more than once; ignore repeats within 30 s
            if not self.last_down or (t - self.last_down).total_seconds() > 30:
                self.downs += 1
                self.flash = ("DOWNED", "#ff5555", t)
            self.last_down = t
        elif text.startswith("Crime Committed:"):
            # one "Added notification" per crime; the queue echoes it again, unprefixed
            self.crimes += 1
            self.flash = (text.split("\n")[0].replace("Crime Committed", "CRIME").rstrip(": "), "#ffb050", t)
        elif text.startswith("Contract Complete:"):
            self.contracts_done += 1
        elif text.startswith("Contract Failed:"):
            self.contracts_failed += 1
        elif text.startswith("Entering Armistice Zone"):
            self.armistice = True
        elif text.startswith(("Leaving Armistice Zone", "Exiting Armistice Zone")):
            self.armistice = False
        elif (m := JOINED.search(text)):
            # Each ship has a channel named after its owner: "RSI Polaris : Some_Pilot".
            # Joining someone else's means we're crew there; our own ship stays parked
            self.ship = m[1]
            if m[2] == self.handle:
                self.parked = self.crew_of = None
            else:
                self.crew_of = (m[1], m[2])
        elif (m := LEFT.search(text)) and m[2] in (self.handle, self.crew_of and self.crew_of[1]):
            if m[1] == self.ship:
                self.ship = None
            if self.crew_of and self.crew_of == (m[1], m[2]):
                self.crew_of = None
            elif self.parked and m[1] == self.parked[1]:
                self.parked = None
        elif (m := JURISDICTION.match(text)):
            if self.pending_spawn and self.in_prison() and not m[1].startswith("Klescher"):
                self.pending_spawn = None  # released from Klescher, not a death
            self.jurisdiction = m[1]
            # only a fallback: at Levski the game has announced "microTech" jurisdiction
            self.system = self.system or JURISDICTION_SYSTEM.get(m[1])
            if self.prison_first is None:
                self.prison_first = m[1].startswith("Klescher")
                self.prison_login = t if self.prison_first else None
            if not m[1].startswith("Klescher"):
                if self.prison_since:
                    self.prison_seconds += int((t - self.prison_since).total_seconds())
                self.prison_since = None
            elif not self.prison_since:
                self.prison_since = t

    @property
    def location(self):
        return self._location

    @location.setter
    def location(self, value):
        if value != getattr(self, "_location", None):
            self.body_hint = None      # the hint belonged to the old location
            self.location_at = self.last   # log time it was set
        self._location = value

    def ship_label(self):
        """The ship for the HUD, with its owner's name when it's someone else's:
        "RSI Polaris (Detonator-Orgun)"."""
        if self.ship and self.crew_of and self.crew_of[0] == self.ship:
            return f"{self.ship} ({self.crew_of[1]})"
        return self.ship

    def place(self):
        """"System · Planet · Location" for the HUD, and "→ destination" while a
        QT route is plotted; any part may be missing."""
        loc = self.location if self.location != self.system else None
        body = body_of(loc) or (self.body_hint if loc else None)
        if body and loc and loc.lower() == body.lower():
            body = None                  # at the planet itself: "Stanton · microTech"
        elif body and loc:
            loc = re.sub(r"^Pyro \d+ ", "", loc)   # "Pyro 3 L5 rest stop" under Bloom
        here = " · ".join(x for x in (self.system, body, loc) if x)
        if self.route and self.route != loc:
            # within the same belt, only the new part: "Keeger Belt → Rockcracker 112"
            route = self.route[len(loc) + 3:] if loc and self.route.startswith(loc + " · ") else self.route
            return f"{here} → {route}" if here else f"→ {route}"   # "Stanton → New Babbage" out in space
        return here

    def _at(self, place):
        """A route was plotted from place: that's where we are."""
        if (m := re.fullmatch(r"(\w+)(?: System)?", place)) and m[1] in SYSTEMS:
            # Out in space. Near the place we last got to, if we're still in its
            # system: the game says "Nyx System" from the middle of the Keeger Belt
            if m[1] != self.system:
                self.location = None
            self.system = m[1]
            return
        if (m := re.fullmatch(r"PYR(\d) L(\d)", place)):
            place = pyro_rest_stop(m[1], m[2])   # "PYR2 L4" is Checkmate Station
        is_body = (place in STANTON_BODIES.values() or place in PYRO_NAMES.values()
                   or re.fullmatch(r"Pyro [IVX]+", place))
        if not is_body and place_key(place) not in PLACES and not re.search(r"gateway", place, re.I):
            place = station_name(place)          # "Checkmate" -> "Checkmate Station", as UEX has it
        if (is_body and self.location and self.location != place and body_of(self.location) in (None, place)
                and not re.search(r"gateway|jump point", self.location, re.I)):
            # From an outpost the game names only the planet or moon ("Calliope",
            # not "Shubin Mining Facility SMCa-6"): keep the outpost, note its body
            if body_of(self.location) is None and not self._moon_of(self.body_hint, place):
                self.body_hint = place   # (but "Crusader" doesn't undo Daymar, one of its moons)
            return
        if not is_body and self.location in MISSION_POINTS:
            # QT'd to a mission beacon: the game names the nearest QT point as the
            # start ("PYR3 L1" from a bounty beacon in its zone), not where we are
            self.body_hint = body_of(place) or self.body_hint
            return
        self.location = place
        if (sys_name := system_of(place)):
            self.system = sys_name
        elif (m := re.fullmatch(r"(\w+) Gateway", place)) and self.system == m[1]:
            # the gateway back to the system we were in, so we've jumped out of it.
            # Which system we're in now isn't safe to guess from the jump point's
            # name: "stan-magnus" has led to a Stanton Gateway next to Levski (Nyx)
            self.system = None

    def _orbital_guess(self):
        """The low-orbit station of the planet we're at (or whose moon we're on):
        an "orbital station" QT target is usually that one. None if we don't
        know the planet, it has no such station, or we're already there."""
        if self.location in STANTON_BODIES.values() or self.location in PYRO_NAMES.values():
            body = self.location            # at the planet itself
        else:
            body = body_of(self.location) or (self.body_hint if self.location else None)
        key = next((k for k, v in STANTON_BODIES.items() if v == body), None)
        if key and not key.isdigit():
            body = STANTON_BODIES[key[0]]   # on Calliope: microTech's station
        station = orbit_station(body) if body else None
        return station if station and station != self.location else None

    @staticmethod
    def _moon_of(moon, planet):
        """True if moon is one of planet's moons (Daymar, Crusader)."""
        key = next((k for k, v in STANTON_BODIES.items() if v == moon), None)
        return bool(key) and not key.isdigit() and STANTON_BODIES.get(key[0]) == planet

    def _arrived(self, raw, pretty):
        """QT arrival at raw (destination id) / pretty (readable name)."""
        self.route = None
        if not raw:  # no route logged since the last arrival, so we don't know where
            self.location = None
            return
        self.qt_dest_raw = None
        if pretty in ("map marker", "party member"):
            self.location = None  # the name says nothing about where that is
            return
        self.location = pretty
        if (m := JUMP_POINT.search(raw)):  # the jump point in the first-named system
            self.system = SYSTEM_ABBR.get(m[1].lower(), m[1].title())
        else:
            self.system = system_of(raw) or system_of(pretty) or self.system

    def _seated(self, cls, vid):
        """A navigation line for vid: we're in its seat again."""
        if self.crew_of and self.ship == self.crew_of[0]:
            # aboard the crewed ship: note its id, if the class fits the channel's
            # name (RSI_Constellation_Phoenix_GS for "RSI Constellation Mk IV Phoenix")
            if any(w.lower() in self.ship.lower() for w in cls.split("_")[1:] if len(w) > 2):
                remember_crew_ship(vid, self.crew_of)
                return
            # a different vehicle's nav: we've left the crewed ship for it
            self.ship = self.crew_of = None
        if not self.ship and vid in CREW_SHIPS:
            self.ship, owner = CREW_SHIPS[vid]
            self.crew_of = (self.ship, owner)
        elif not self.ship:
            self.ship = self.parked[1] if self.parked and self.parked[0] == vid else cls.replace("_", " ")

    def patch(self):
        """The full patch for display: the launcher's name for this build, else the branch."""
        return launcher_patch(self.build) or self.branch or self.version

    def in_prison(self):
        return bool(self.jurisdiction and self.jurisdiction.startswith("Klescher"))

    def duration(self, now=None):
        """Seconds played; pass now for a live session, else it ends at the last log line."""
        if not self.start:
            return 0
        end = self.ended or now or self.last
        return max(0, int((end - self.start).total_seconds()))

    def prison_time(self, now=None):
        """Seconds in Klescher this session, including a stay still going on."""
        total = self.prison_seconds
        if self.prison_since:
            end = self.ended or now or self.last
            total += max(0, int((end - self.prison_since).total_seconds()))
        return total

    def summary(self):
        return {"handle": self.handle, "start": self.start.isoformat() if self.start else None,
                "minutes": round(self.duration() / 60, 1), "downs": self.downs,
                "deaths": self.deaths, "qt_jumps": self.qt_jumps, "earned": self.earned, "crimes": self.crimes,
                "prison": self.prison_time()}


# Income and spending from the telemetry's aUEC balance, per game session (Game.log), kept here
# as the log doesn't have them: {"LIVE/2026-11-20T12:00:54.396000+00:00": {"version": "5.0",
# "income": 0, "spent": 19415, "end": iso}}. Everything that moves the balance counts: sales,
# mission pay, refinery sales, transfers to and from other players, fines, buying.
MONEY_FILE = DATA / "money.json"


def load_money():
    try:
        return json.loads(MONEY_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_money(entries):
    MONEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MONEY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1))
    tmp.replace(MONEY_FILE)


# Each change of that balance with its time, newest last: [[unix time, change, new balance], ...]. A refinery job
# from a screenshot gets its cost from here (refscreen.paid)
SPENDS_FILE = DATA / "balance-changes.json"
SPENDS_KEPT = 500


def load_changes():
    try:
        return [c for c in json.loads(SPENDS_FILE.read_text()) if len(c) == 3]
    except (OSError, ValueError, TypeError):
        return []


def last_balance():
    """Your aUEC when it last changed, or None if no change has been seen."""
    return next((c[2] for c in reversed(load_changes())), None)


_changes_lock = threading.Lock()


def add_changes(new):
    """Saves the changes not in the file yet; returns them all."""
    with _changes_lock:
        old = load_changes()
        seen = {(c[0], c[1]) for c in old}
        new = [list(c) for c in new if (c[0], c[1]) not in seen]
        if new:
            old = sorted(old + new)[-SPENDS_KEPT:]
            SPENDS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = SPENDS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(old))
            tmp.replace(SPENDS_FILE)
        return old


class CargoPrices:
    """Names the cargo you've bought, from UEX's prices in the Trading tab's cache (tradedata.py: read
    in the background, at most once an hour, fetched again only when that cache is old). The log only
    gives a GUID, so the commodity is the one UEX lists at that price (within 1%) where you bought it,
    else the only commodity anywhere at that price; once named, a GUID is remembered in cargo-names.json."""
    NAMES = CACHE.parent / "cargo-names.json"
    GENERIC = {"scshop", "cargooffice", "commodities", "adminoffice", "admin", "office", "station", "socialstation",
               "shop", "kiosk", "lt", "base", "commodity"}

    def __init__(self):
        self.rows, self.at, self.busy = [], 0.0, False
        try:
            self.names = json.loads(self.NAMES.read_text())
        except (OSError, ValueError):
            self.names = {}

    def _fetch(self):
        try:
            import tradedata
            prices = tradedata._cached("uex_prices3.json", tradedata.PRICE_MAX_AGE, tradedata._uex_prices)
            terms = tradedata._cached("terminals.json", tradedata.STATIC_MAX_AGE, tradedata._terminals)
            comms = tradedata._cached("commodities.json", tradedata.STATIC_MAX_AGE, tradedata._commodities)
            self.rows = [{"id_commodity": int(r["commodity"]), "commodity_name": comms[r["commodity"]]["name"],
                          "id_terminal": int(r["terminal"]), "terminal_name": terms[r["terminal"]]["name"],
                          "price_buy": r["buy"], "price_sell": r["sell"]}
                         for r in prices if r["commodity"] in comms and r["terminal"] in terms]
            self.at = time.time()
        except Exception as e:
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} cargo prices: {e!r}", flush=True)
        finally:
            self.busy = False

    def refresh(self):
        if not self.busy and time.time() - self.at > 3600:
            self.busy = True
            threading.Thread(target=self._fetch, daemon=True).start()

    def name(self, guid, lot, side="buy"):
        """(commodity id, name) for a lot (or a trade: side "sell" matches sale prices), or None."""
        if guid in self.names:
            return tuple(self.names[guid])
        unit, key = lot["unit"], "price_" + side
        near = [r for r in self.rows if r.get(key) and unit and abs(r[key] - unit) / unit < 0.01]
        words = [w for w in re.split(r"[_\W]+", lot["shop"].lower()) if len(w) >= 4 and w not in self.GENERIC]
        here = [r for r in near if any(w in re.sub(r"\W", "", (r["terminal_name"] or "").lower()) for w in words)]
        for pool in (here, near):
            found = {(r["id_commodity"], r["commodity_name"]) for r in pool}
            if len(found) == 1:
                self.names[guid] = list(found.pop())
                with contextlib.suppress(OSError):
                    self.NAMES.parent.mkdir(parents=True, exist_ok=True)
                    self.NAMES.write_text(json.dumps(self.names))
                return tuple(self.names[guid])
        return None


cargo_lock = threading.RLock()     # held from reading cargo.json to writing it: the companion and the page both do


class CargoLedger:
    """The cargo you hold, kept in cargo.json across game sessions, apart for each account (LIVE,
    which HOTFIX shares, PTU...: see account()): {"LIVE": {"applied": log time of the last event counted, "lots": {"guid|where": {"scu",
    "cost", "unit", "shop", "where", "bought", "name", "commodity_id"}}}}. A lot is one commodity
    bought at one place, so Waste at Port Tressler and Waste at Everus Harbor stay apart. Purchases
    add to their lot. A sale comes out of that commodity's lot where you sell it, else (you moved
    it: moving isn't logged) its oldest lot. Replaying a log never counts an event twice. Verse
    Quartermaster's Trading tab reads it, and can remove a lot that was lost.
    "trades" keeps your last TRADES buys and sales with the price per SCU actually paid or got, so
    Verse Quartermaster can check its UEX prices against them. The game logs a sale in whole SCU, rounded
    up, so two 1 SCU boxes holding 1.2 between them say 2: part_filled() puts that right."""
    TRADES = 200
    QUOTES_S = 1800     # how long a price asked for at a terminal says what its other sales there were worth
    PART_FILLED = 0.9   # below this share of the best price, boxes were part-filled (less is the price moving)
    FILE = DATA / "cargo.json"
    waiting = None      # the ledger holding something that couldn't be written yet

    def __init__(self):
        self.data, self.mtime = {}, None
        self.unsaved = False        # what's in data couldn't be written yet

    def load(self):
        if self.unsaved:
            return self.data
        try:
            mtime = self.FILE.stat().st_mtime
            if mtime != self.mtime:
                self.data, self.mtime = json.loads(self.FILE.read_text()), mtime
        except (OSError, ValueError):
            pass
        return self.data

    def save(self):
        self.FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(self.FILE)
        self.mtime = self.FILE.stat().st_mtime
        self.unsaved = False
        CargoLedger.waiting = None

    def flush(self):
        """Try again to write what couldn't be."""
        if self.unsaved:
            with cargo_lock, contextlib.suppress(OSError):
                self.save()

    def lots(self, channel):
        return self.load().get(channel, {}).get("lots", {})

    def part_filled(self, ch, ev):
        """Work out what was really in the boxes of the sales at this terminal, after sale ev there. As the SCU
        logged is never less than what's in the boxes, amount / SCU is never more than the real price: the best
        of the recent ones (sales turned down too, they have a price as well) is the nearest to it."""
        at = dt.datetime.fromisoformat(ev[0])
        recent = lambda t: 0 <= (at - dt.datetime.fromisoformat(t)).total_seconds() <= self.QUOTES_S     # noqa: E731
        key = [ev[2], ev[6], ev[4]]                     # commodity, shop, place
        quotes = ch["quotes"] = [q for q in ch.get("quotes", []) if recent(q[0])] + [[ev[0], ev[5] / ev[3], key]]
        best = max(q[1] for q in quotes if q[2] == key)
        for t in ch["trades"]:
            if "paid" not in t or [t["guid"], t["shop"], t["where"]] != key or not recent(t["time"]):
                continue
            t["scu"], t["unit"] = t["logged"], t["paid"] / t["logged"]
            real = t["paid"] / best if best else 0
            if t["logged"] - 1 < real < t["logged"] * self.PART_FILLED:
                t["scu"], t["unit"] = round(real, 2), best

    @staticmethod
    def _place(ch, times, where):
        """Give the trades made at these times their place, now it's known; True if any lacked it."""
        found = [t for t in ch.get("trades", []) if t["time"] in times and t["where"] in ("", *SYSTEMS)]
        lots = ch["lots"]
        for t in found:
            old, new = f"{t['guid']}|{t['where']}", f"{t['guid']}|{where}"
            t["where"] = where
            if t["side"] == "buy" and old in lots and lots[old].get("bought") in times:
                lot = lots.pop(old)
                if (there := lots.get(new)):
                    lot["scu"] += there["scu"]
                    lot["cost"] += there["cost"]
                    lot["unit"] = lot["cost"] / lot["scu"] if lot["scu"] else lot["unit"]
                    lot["bought"] = min(lot["bought"], there.get("bought", lot["bought"]))
                lots[new] = dict(lot, where=where)
        for q in ch.get("quotes", []):
            if q[0] in times:
                q[2][2] = where
        return bool(found)

    def apply(self, channel, events):
        """Count the events newer than the last one counted; True if anything changed."""
        with cargo_lock:
            return self._apply(channel, events)

    def _apply(self, channel, events):
        ch = self.load().setdefault(channel, {"applied": "", "lots": {}})
        changed = False
        for ev in events:
            if ev[1] == "place":        # not a trade, and safe to do again
                changed = self._place(ch, ev[2], ev[3]) or changed
                continue
            if ev[0] <= ch["applied"]:
                continue
            ch["applied"], changed = ev[0], True
            lots = ch["lots"]
            for key in [k for k in lots if "|" not in k]:   # a record from before lots had places
                lot = lots.pop(key)
                lots[f"{key}|{lot.get('where', '')}"] = lot
            trades = ch.setdefault("trades", [])
            if ev[1] == "buy":
                _, _, guid, scu, cost, unit, shop, where = ev
                trades.append({"time": ev[0], "side": "buy", "guid": guid, "scu": scu, "unit": unit,
                               "shop": shop, "where": where})
                del trades[:-self.TRADES]
                lot = lots.setdefault(f"{guid}|{where}", {"scu": 0.0, "cost": 0.0, "bought": ev[0]})
                lot["scu"] += scu
                lot["cost"] += cost
                lot["unit"] = lot["cost"] / lot["scu"] if lot["scu"] else unit   # average paid per SCU
                lot.update(shop=shop, where=where)
                continue
            if ev[1] == "unsold":       # the game turned the last sale down: its cargo is still yours
                sale = ch.pop("last_sale", None) or {"lots": {}}
                for key, was in sale["lots"].items():
                    lot = lots.setdefault(key, dict(was, scu=0.0, cost=0.0))
                    lot["scu"] += was["scu"]
                    lot["cost"] += was["cost"]
                    if lot["scu"]:
                        lot["unit"] = lot["cost"] / lot["scu"]
                ch["trades"] = [t for t in trades if (t["side"], t["time"]) != ("sell", sale.get("time"))]
                continue
            ch["last_sale"] = {"time": ev[0], "lots": {}}       # what it takes out of each lot
            guid, left = ev[2], ev[3]
            where = ev[4] if len(ev) > 4 else ""
            if len(ev) > 6 and ev[3]:
                trades.append({"time": ev[0], "side": "sell", "guid": guid, "scu": ev[3], "unit": ev[5] / ev[3],
                               "shop": ev[6], "where": where, "logged": ev[3], "paid": ev[5]})
                del trades[:-self.TRADES]
                self.part_filled(ch, ev)
            mine = sorted((k for k in lots if k.split("|", 1)[0] == guid),
                          key=lambda k: (lots[k].get("where") != where, lots[k].get("bought", "")))
            for key in mine:   # this place's lot first, then the oldest
                if left <= 0:
                    break
                lot = lots[key]
                sold = min(left, lot["scu"])
                cost = lot["cost"] * sold / lot["scu"] if lot["scu"] else 0
                left -= sold
                if lot["scu"] - sold <= 0.01:       # a crumb left over goes with it
                    ch["last_sale"]["lots"][key] = lots.pop(key)
                    continue
                ch["last_sale"]["lots"][key] = dict(lot, scu=sold, cost=cost)
                lot["cost"] -= cost
                lot["scu"] -= sold
        if changed:
            self.unsaved, CargoLedger.waiting = True, self      # until save() is through
            with contextlib.suppress(OSError):
                self.save()
        return changed


def find_game_log(cfg):
    """Game.log from the config, else the usual install folder."""
    if cfg.get("game_log"):
        return Path(cfg["game_log"])
    return GAME_LOG


def current_game_log(log):
    """The Game.log of the channel being played: of the channel folders next to
    this one (LIVE, PTU, EPTU...), the one whose Game.log was written last. SC
    writes to it all session and makes a new one at each launch."""
    log = Path(log)
    try:
        logs = [d / "Game.log" for d in log.parent.parent.iterdir() if (d / "Game.log").is_file()]
        return max(logs, key=lambda p: p.stat().st_mtime) if logs else log
    except OSError:
        return log


def set_game_log(path):
    global GAME_LOG, LOG_BACKUPS
    GAME_LOG = Path(path)
    LOG_BACKUPS = GAME_LOG.parent / "logbackups"


def parse_file(path):
    s = Session()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s.feed(line)
    return s


def patch_totals(version, since=None):
    """Totals for every finished session on this version (e.g. 4.10, so hotfix
    builds keep counting), from logbackups. Each backup is parsed once and
    cached by name/size/mtime. since (an ISO time, from "Reset patch
    stats") leaves out sessions that ended before it."""
    totals = {"sessions": 0, "seconds": 0, "downs": 0, "deaths": 0, "qt_jumps": 0, "earned": 0, "crimes": 0, "prison": 0,
              "prison_out_since": None}
    if not version:
        return totals
    if since:
        since = dt.datetime.fromisoformat(since)
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    # LIVE and HOTFIX count together. These folders' entries are rebuilt below; other channels' (PTU...) are kept
    here = LOG_BACKUPS.parent
    folders = [here.parent / c for c in LIVE_CHANNELS] if here.name in LIVE_CHANNELS else [here]
    names = tuple(f"{d.name}/" for d in folders)
    fresh = {k: v for k, v in cache.items() if not k.startswith(names)}
    backups = [p for d in folders for p in (d / "logbackups").glob("Game Build(*.log")]
    # oldest first, so a Klescher stay can be followed across logouts
    for path in sorted(backups, key=lambda p: p.stat().st_mtime):
        st = path.stat()
        key = f"{path.parent.parent.name}/{path.name}|{st.st_size}|{int(st.st_mtime)}"
        if cache.get(key, {}).get("v") != 7:  # bump when Session counting changes
            s = parse_file(path)
            cache[key] = {"v": 7, "version": s.version, "seconds": s.duration(), "downs": s.downs,
                          "deaths": s.deaths, "qt_jumps": s.qt_jumps, "earned": s.earned,
                          "crimes": s.crimes, "prison": s.prison_time(),
                          "prison_login": s.prison_login.isoformat() if s.prison_login else None,
                          "prison_open_end": (s.ended or s.last).isoformat() if s.prison_since else None}
        fresh[key] = cache[key]
        if cache[key]["version"] != version:
            continue
        if since and dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc) < since:
            continue
        totals["sessions"] += 1
        for k in ("seconds", "downs", "deaths", "qt_jumps", "earned", "crimes", "prison"):
            totals[k] += cache[key][k]
        # Logged out inside Klescher and back in inside it: the sentence ran on in
        # between, so count the gap as real prison time
        b = cache[key]
        totals["prison"] += prison_gap(totals["prison_out_since"], b["prison_login"])
        totals["prison_out_since"] = b["prison_open_end"]
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(fresh))
    return totals


def prison_gap(out_since, back_in):
    """Seconds between logging out inside Klescher and logging back in inside it."""
    if not out_since or not back_in:
        return 0
    gap = dt.datetime.fromisoformat(back_in) - dt.datetime.fromisoformat(out_since)
    return max(0, int(gap.total_seconds()))


def save_history(session):
    """Add the session to sessions.jsonl, or bring its line up to date if it's there already (the app
    was restarted mid-session: the log is read from its start again, so the later line is the whole
    session)."""
    if not session.start or session.duration() < 60:
        return
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(session.summary())
    mark = f'"start": "{session.start.isoformat()}"'
    lines = HISTORY.read_text().splitlines() if HISTORY.exists() else []
    if any(mark in old for old in lines):
        new = [line if mark in old else old for old in lines]
        if new != lines:
            tmp = HISTORY.with_suffix(".tmp")
            tmp.write_text("\n".join(new) + "\n")
            tmp.replace(HISTORY)
        return
    with HISTORY.open("a") as f:
        f.write(line + "\n")


class LogTail:
    """Follows Game.log, starting over when SC replaces it for a new session.
    The file is reopened for each read rather than held open, so SC can move Game.log into
    logbackups at its next launch."""

    def __init__(self, path):
        self.path = path
        self.ino = None
        self.pos = 0
        self.buf = b""

    def read_lines(self):
        """Returns (new_session, lines)."""
        try:
            st = self.path.stat()
        except OSError:
            return False, []
        new = False
        if self.ino is None or st.st_ino != self.ino or st.st_size < self.pos:
            self.ino, self.pos, self.buf, new = st.st_ino, 0, b"", True
        if st.st_size == self.pos:
            return new, []
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return new, []
        self.pos += len(data)
        *lines, self.buf = (self.buf + data).split(b"\n")
        return new, [line.decode("utf-8", "replace").rstrip("\r") for line in lines]
