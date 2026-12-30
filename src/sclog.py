"""Star Citizen Game.log reader: turns log lines into a live game-state object."""
import os, re, time
from collections import deque
from datetime import datetime, timezone

import gamepath
import hauls

DEFAULT_LOG = os.path.join(gamepath.LIVE, "Game.log")

MAKERS = {
    "AEGS": "Aegis", "ANVL": "Anvil", "ORIG": "Origin", "MISC": "MISC", "RSI": "RSI", "DRAK": "Drake",
    "CRUS": "Crusader", "ARGO": "Argo", "CNOU": "C.O.", "ESPR": "Esperia", "GAMA": "Gatac", "KRIG": "Kruger",
    "MRAI": "Mirai", "BANU": "Banu", "XIAN": "Aopoa", "TMBL": "Tumbril", "GRIN": "Greycat", "XNAA": "Aopoa",
    "VNCL": "Vanduul", "CRSD": "Crusader",
}
SYSTEMS = ("Stanton", "Pyro", "Nyx", "Castra", "Terra")

TS = re.compile(r"^<(\d{4}-\d\d-\d\dT[\d:.]+)Z>")
TAG = re.compile(r"^<[^>]+> \[\w+\] <([^>]+)>")
NOTIF = re.compile(r'Added notification "(.*?)(?::\s*"|$)')
MISSION_ID = re.compile(r"MissionId: \[([0-9a-f-]{36})\]")
OBJECTIVE_ID = re.compile(r"ObjectiveId: \[([^\]]+)\]")
EM_TAG = re.compile(r"</?EM\d>")


def clean(s):
    return re.sub(r"\s+", " ", EM_TAG.sub("", s)).strip()


def pretty_class(raw):
    """'AEGS_Redeemer_956741137802' -> ('Aegis Redeemer', is_ai)."""
    raw = re.sub(r"_\d{6,}$", "", raw)
    ai = "_AI_" in raw or raw.endswith("_AI")
    raw = re.split(r"_PU_|_AI_|_EA_", raw)[0]
    parts = raw.split("_")
    maker = MAKERS.get(parts[0])
    name = " ".join(parts[1:] if maker else parts)
    return (f"{maker} {name}" if maker else name).strip(), ai


# How a ship went when no one killed it
REASONS = {"Collision": "Collision", "SelfDestruct": "Self-destruct", "BoundaryViolation": "Out of bounds",
           "ShipItemCritical": "Critical failure", "Ejection": "Abandoned"}
# The game's names for NPC killers
NPC_KILLERS = {"PDC": "Defence turret", "SecurityNetwork": "Security forces", "VNCL": "Vanduul defences"}


# Whose ship it was, from its class name (RSI_Aurora_LN_PU_AI_CRIM)
SIDES = {"CRIM": "CRIMINAL", "PIR": "PIRATE", "CIV": "CIVILIAN", "SEC": "SECURITY", "UEE": "UEE", "NT": "NINE TAILS",
         "VNCL": "VANDUUL"}


def ship_side(victim, owner):
    """PLAYER, CRIMINAL, CIVILIAN..., WRECK (a salvage contract's derelict), or NPC when the name doesn't say."""
    if "_Unmanned" in victim:
        return "WRECK"
    if owner != "0":
        return "PLAYER"
    words = re.sub(r"_\d{6,}$", "", victim).split("_")
    return next((SIDES[w] for w in reversed(words) if w in SIDES), "NPC")


def killer_label(killer, killer_id, victim, reason, me, owner="0"):
    """Who or what destroyed a ship, as the feed says it: a player's handle, "You", an NPC, or how it went."""
    if killer in ("none", "", victim) or killer_id in ("0", owner) or reason == "BoundaryViolation":
        return REASONS.get(reason, "Destroyed")      # no one else did it: how it went
    # 5.0 logs a ship shot until it blows up as "SelfDestruct" too, naming who did it: they get the credit
    if killer == me:
        return "You"
    if killer.startswith("StreamingSOC"):            # part of a station or the scenery
        return "Collision"
    if killer.startswith("AIModule_"):
        return next((v for k, v in NPC_KILLERS.items() if f"_{k}" in killer), "NPC defences")
    if killer.startswith("PU_Pilots-"):      # PU_Pilots-Human-Criminal-Pilot_Light_123 -> Criminal pilot
        kind = re.sub(r"_\d{6,}$", "", killer).split("-")
        who = kind[2] if len(kind) > 2 and kind[1] == "Human" else kind[1] if len(kind) > 1 else "NPC"
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", who) + " pilot (NPC)"
    if killer.startswith("SCItem_Debris"):
        return "Debris"
    if re.search(r"_\d{6,}$", killer):         # a ship (an NPC's, or one rammed into it)
        return pretty_class(killer)[0]
    return killer                              # a player's handle


# Game.log names places by their internal codes; these turn them into the names the game shows.
ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V", "6": "VI"}
REST_STOP_BODY = {"HUR": "HUR", "CRU": "CRU", "ARC": "ARC", "MIC": "MIC",       # RR_MIC_L5
                  "S1": "HUR", "S2": "CRU", "S3": "ARC", "S4": "MIC"}            # LOC_RR_S4_L5
LEO_STATION = {"HUR": "Everus Harbor", "CRU": "Seraphim Station", "ARC": "Baijini Point",
               "MIC": "Port Tressler"}
SYSTEM_CODE = {"stan": "Stanton", "stanton": "Stanton", "pyro": "Pyro", "nyx": "Nyx",
               "castra": "Castra", "magnus": "Magnus", "terra": "Terra"}
PLANET = {("Stanton", "1"): "Hurston", ("Stanton", "2"): "Crusader", ("Stanton", "3"): "ArcCorp",
          ("Stanton", "4"): "microTech"}
PLACE_WORDS = {   # whole internal names (lower case, numbers off) -> name
    "levski all": "Levski", "new babbage": "New Babbage", "area18": "Area18",
    "object container rest stop": "Rest stop", "object container lorville city": "Lorville",
    "nav point dynamic": "Nav point", "party member marker": "Party member",
    "prison mine stanton1b": "Klescher Rehabilitation", "microtech": "microTech",
    "comm array": "Comm array", "qv extraction station": "QV extraction station",
}


def _words(s):
    """'RayariHydro_Deltana' -> 'Rayari Hydro Deltana'."""
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s.replace("_", " ").replace("-", " "))
    return re.sub(r"\s+", " ", s).strip()


def _gateway(a, b):
    """The jump point station in system a that leads to b: the game names it after b."""
    return f"{SYSTEM_CODE.get(b.lower(), b.title())} Gateway"


# Pyro's stations have their own names in the game's text (global.ini key RR_<planet>[_<point>], no point =
# the one in low orbit). Read from the game's global.ini next to Game.log; this copy (4.x) is the fallback.
PYRO_STATIONS = {
    "RR_P1_L2": "PYAM-FARSTAT-1-2", "RR_P1_L3": "PYAM-FARSTAT-1-3", "RR_P1_L5": "PYAM-FARSTAT-1-5",
    "RR_P2": "PYAM-FARSTAT-2-0", "RR_P2_L3": "PYAM-FARSTAT-2-3", "RR_P2_L4": "Checkmate",
    "RR_P3": "Orbituary", "RR_P3_L1": "Starlight Service Station", "RR_P3_L3": "Patch City",
    "RR_P3_L5": "PYAM-FARSTAT-3-5", "RR_P5_L1": "PYAM-FARSTAT-5-1", "RR_P5_L2": "Gaslight",
    "RR_P5_L3": "PYAM-FARSTAT-5-3", "RR_P5_L4": "Rod's Fuel 'N Supplies", "RR_P5_L5": "Rat's Nest",
    "RR_P6": "Ruin Station", "RR_P6_L2": "PYAM-FARSTAT-6-2", "RR_P6_L3": "Endgame",
    "RR_P6_L4": "Dudley & Daughters", "RR_P6_L5": "Megumi Refueling",
}
_game_names = None


def game_station_names(ini=None):
    """RR_P* station names from the game's own global.ini (read once), else the built-in copy."""
    global _game_names
    if _game_names is None:
        _game_names = dict(PYRO_STATIONS)
        ini = ini or os.path.join(os.path.dirname(DEFAULT_LOG), "data", "Localization", "english", "global.ini")
        try:
            with open(ini, encoding="utf-8-sig", errors="replace") as fh:
                for line in fh:
                    if line.startswith("RR_P"):
                        k, _, v = line.rstrip("\r\n").partition("=")
                        k = k.replace(",P", "")
                        if re.fullmatch(r"RR_P\d(_L\d)?", k) and v.strip():
                            _game_names[k] = v.strip()
        except OSError:
            pass
    return _game_names


def _station(body, point):
    """('MIC', 'L5') -> 'MIC-L5'; ('CRU', 'LEO') -> 'Seraphim Station'; ('P3', 'LEO') -> 'Orbituary'."""
    point = point.upper()
    if body.startswith("P") and body[1:].isdigit():
        key = f"RR_{body}" if point.startswith("LEO") else f"RR_{body}_{point}"
        name = game_station_names().get(key)
        if name:
            return name
        return f"Pyro {ROMAN.get(body[1:], body[1:])} " + ("station" if point.startswith("LEO") else point)
    body = REST_STOP_BODY.get(body, body)
    if point.startswith("LEO"):
        return LEO_STATION.get(body, f"{body} station")
    return f"{body}-{point}"


SHARD_AREA = {"us": "US", "eu": "EU", "ap": "Asia-Pacific", "sa": "South America", "ca": "Canada", "me": "Middle East", "af": "Africa"}
SHARD_DIR = {"e": "East", "w": "West", "c": "Central", "n": "North", "s": "South",
             "ne": "Northeast", "nw": "Northwest", "se": "Southeast", "sw": "Southwest"}


def shard_info(shard):
    """'pub_euw1b_13165946_360' -> {'region': 'EU West', 'zone': '1b', 'build': '13165946', 'server': '360'},
    or None if it isn't a shard id in that shape. The region code is the cloud region's short name."""
    m = re.match(r"(?:pub|ptu|tech|evo)?_?([a-z]{2})([a-z]{1,2})(\d+)([a-z]?)_(\d+)_(\d+)$", shard or "")
    if not m:
        return None
    area, d, n, z, build, server = m.groups()
    region = f"{SHARD_AREA.get(area, area.upper())} {SHARD_DIR.get(d, d.upper())}"
    short = f"{area.upper()} {SHARD_DIR.get(d, d.upper())}"      # "US East", "AP Southeast": for the bottom bar
    return {"region": region, "short": short, "zone": n + z, "build": build, "server": server}


def pretty_place(raw):
    """A Game.log place code -> (name as the game shows it, system or None).
    'Stanton2_Orison' -> ('Orison', 'Stanton'); 'levski_all-001' -> ('Levski', None);
    'RR_MIC_L5' -> ('MIC-L5', 'Stanton'); 'RR_JP_NyxCastra' -> ('Castra Gateway', 'Nyx')."""
    raw = re.sub(r"_?\{[0-9A-Fa-f-]+\}\.socpak$", "", raw)       # hurdyn_cluster_004_sand_red_{GUID}.socpak
    raw = re.sub(r"_\d{6,}$", "", raw)
    raw = re.sub(r"(^LOC_|_LOC$)", "", raw)
    plain = re.sub(r"[-_ ]?\d{3}$", "", raw)                     # levski_all-001, Keeger_002
    key = _words(plain).lower()
    if key in PLACE_WORDS:
        return PLACE_WORDS[key], None
    if raw.startswith("MISSION_QT_"):
        return "Mission marker", None

    m = re.match(r"RR_JP_([A-Z][a-z]+)([A-Z][a-z]+)$", raw)       # RR_JP_NyxCastra
    if m:
        return _gateway(*m.groups()), m[1]
    m = re.match(r"rs_ext_([a-z]+)-([a-z]+)_jp\d*$", raw, re.I)   # rs_ext_nyx-castra_jp1
    if m:
        return _gateway(*m.groups()), SYSTEM_CODE.get(m[1].lower())
    m = re.match(r"RR_([A-Z]+\d?|S\d)_(L\d|LEO)$", raw)           # RR_MIC_L5, RR_P3_LEO, RR_S4_L5
    if m:
        return _station(*m.groups()), "Pyro" if m[1].startswith("P") and m[1] != "P" else "Stanton"
    # rooms and zones inside a station: RestStop_Pyro_Rundown_RR_P3_LEO_Orb_Entry, ContestedZone_RR_P3_LEO_RewardRoom
    m = re.search(r"(?:^|_)RR_(P\d|HUR|CRU|ARC|MIC)_(L\d|LEO)(?:_|$)", raw)
    if m:
        return _station(*m.groups()), "Pyro" if m[1].startswith("P") else "Stanton"
    m = re.match(r"rs_ext_(hur|cru|arc|mic)-(l\d|leo)\d*$", raw, re.I)   # rs_ext_cru-leo1
    if m:
        return _station(m[1].upper(), m[2]), "Stanton"
    m = re.match(r"rs_ext_pyro(\d)_(l\d|leo)$", raw, re.I)        # rs_ext_pyro3_l1
    if m:
        return _station("P" + m[1], m[2]), "Pyro"
    m = re.match(r"OOC_([A-Za-z]+)_?(\d)([a-z]?)_(\w+)$", raw)    # OOC_Stanton_2c_Yela
    if m:
        name = _words(m[4])
        return PLACE_WORDS.get(name.lower(), name), m[1]
    m = re.match(r"pyro(\d)$", raw, re.I)
    if m:
        return f"Pyro {ROMAN.get(m[1], m[1])}", "Pyro"
    if re.search(r"keeger", raw, re.I):
        return "Keeger", "Nyx"
    m = re.match(r"(\w+?)_cluster_\d+", raw)                      # shubin_cluster_002_frost
    if m:
        return f"{m[1].title()} cluster", None
    if re.match(r"(Region\w_\d?base_)?ab_", raw):
        sysm = re.search(r"(stanton|pyro|nyx)", raw, re.I)
        return (("Gas collector" if "collector_gas" in raw else "Asteroid base"),
                sysm[1].title() if sysm else None)
    m = re.match(r"Outpost_(\w+?)_(Stanton|Pyro|Nyx)\d\w?_([A-Za-z]+)(?:_(\d+))?$", raw)   # Outpost_PAF_Stanton2b_Attritus_3
    if m:
        kind, system, name, n = m.groups()
        if kind.isupper() and len(kind) <= 4:                    # game: "Attritus OLP", "Attritus PAF-III"
            return f"{name} {kind}" + (f"-{ROMAN.get(n, n)}" if n else ""), system
        return f"{name} outpost" + (f" {n}" if n else ""), system
    m = re.match(r"Stanton(\d)([a-d]?)_ASD_Delv\w*?_Facility_0*(\d+)$", raw)   # Stanton4b_ASD_Delve_Facility_009
    if m:
        return f"Onyx Facility S{m[1]}{m[2].upper()}{m[3]}", "Stanton"

    system = None
    for s in SYSTEMS:
        if raw.startswith(s):
            system = s
            raw = re.sub(rf"^{s}\d*[a-z]?_?", "", raw) or s
            break
    raw = re.sub(r"_\d{3}$", "", raw)
    m = re.match(r"HurdynMining_HDMS_?(\w+)$", raw)               # game: "HDMS-Stanhope"
    if m:
        return "HDMS-" + _words(m[1]), system
    m = re.match(r"RayariHydro_(\w+)$", raw)                      # game: "Rayari Deltana Research Outpost"
    if m:
        return f"Rayari {_words(m[1])} Research Outpost", system
    raw = re.sub(r"^TSG_", "", raw)
    words = _words(raw)
    return (PLACE_WORDS.get(words.lower(), words) or system or raw), system


def parse_ts(s):
    try:
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None



def after_colon(text):
    """The part of a notification after its "Title:" (an empty string if it has none)."""
    return text.split(":", 1)[1].strip() if ":" in text else ""

class GameState:
    def __init__(self):
        self.recall = None          # looks up the hauling totals before this session: recall(when this log started)
        self.routes_plotted = 0     # counts up with every new route (never reset), for callouts
        self.reset()

    def reset(self):
        self.player = None
        self.player_id = None
        self.build = None
        self.session_start = None
        self.last_ts = None
        self.shard = None
        self.shard_time = None
        self.server = None
        self.location = None
        self.system = None
        self.ship = None            # full ship name
        self.ship_seen = None       # time we got into it
        self.ship_class = None      # the game's name for it (ANVL_Hornet_F7C_Mk2), when the log gives it
        self.on_foot = True
        self.loading_area = False   # at a loading dock: the game has shown a "Cargo Transfer" tip here
        self.qt_dest = None
        self.qt_state = None        # "PLOTTED" / "ARRIVED"
        self.qt_time = None
        self.qt_jumps = 0
        self.armistice = None
        self.monitored = None
        self.jurisdiction = None
        self.contracts = {}         # mission id -> title
        self.contracts_done = 0
        self.contracts_failed = 0
        self.hauls = hauls.Hauls()
        self.ended = set()          # mission ids already counted from their EndMission line
        self.objective = None
        self.objective_mid = None   # the mission it belongs to
        self.objective_time = None
        self.objectives_done = 0
        self.zone_changes = 0
        self.salvage = {}           # mission id -> salvage claim being worked (see on_salvage_notification)
        self.salvage_done = deque(maxlen=20)   # (completed at, claim, wreck, where, minutes taken)
        self.kills = 0
        self.kill_list = deque(maxlen=12)
        # COMBAT's kill feed: (time, "you" / "lost" / "near" / "crash", who or how, ship, {side, cause, class})
        self.feed_list = deque(maxlen=30)
        self.tally = {}             # who -> ships they've destroyed near you this session ("You" for yours)
        self.destroyed = set()      # vehicle ids already counted
        self.lost = 0               # your own ships destroyed this session
        self.crimes = deque(maxlen=12)
        self.crimestat_ups = 0
        self.events = deque(maxlen=60)
        self.gear = {}              # item id -> (class, port): what's on you (gear.py)
        self.lines = 0

    # ---------- helpers ----------
    def ev(self, kind, text):
        if kind == "zone":
            self.zone_changes += 1
        self.events.append((self.last_ts, kind, text))

    def set_ship(self, name, cls=None):
        if name and name != self.ship:
            self.ship = name
            self.ship_class = cls
            self.ship_seen = self.last_ts
            self.ev("ship", f"Boarded {name}")
        elif cls:
            self.ship_class = cls
        self.on_foot = False

    # ---------- main entry ----------
    def feed(self, line):
        self.lines += 1
        m = TS.match(line)
        if m:
            t = parse_ts(m.group(1))
            if t:
                self.last_ts = t
                if self.session_start is None:
                    self.session_start = t
        if "Log started on" in line:
            self.reset_session()
            return
        if self.recall and self.session_start and self.hauls.base is None:
            self.hauls.recall(*self.recall(self.session_start))
        if self.build is None and "FileVersion" in line:
            m = re.search(r"FileVersion:?\s*([\d.]+)", line)
            if m:
                self.build = m.group(1)
        if self.player is None and 'nickname="' in line:
            m = re.search(r'nickname="([^"]+)"', line)
            if m:
                self.player = m.group(1)
        m = TAG.match(line)
        if not m:
            return
        tag = m.group(1)
        h = getattr(self, "on_" + re.sub(r"\W", "_", tag.split(" - ")[0]).lower(), None)
        if h:
            h(line)

    def reset_session(self):
        start = self.last_ts
        player, build, player_id = self.player, self.build, self.player_id
        self.reset()
        self.session_start = self.last_ts = start
        self.player, self.build, self.player_id = player, build, player_id

    # ---------- handlers (named after the log tag) ----------
    def on_join_pu(self, line):
        m = re.search(r"shard\[([^\]]+)\]", line)
        if m:
            self.shard = m.group(1)
            self.shard_time = self.last_ts
            self.ev("net", f"Joined shard {self.shard}")
        m = re.search(r"address\[([^\]]+)\]", line)
        self.server = m.group(1) if m else None

    def on_attachmentreceived(self, line):
        """Something put on you: armour, a gun, a magazine. Your body comes first when you spawn: what was on the last one is
        gone. Taking something off isn't logged, but a thing is only ever in one place, and a place holds one thing."""
        m = re.search(r"Player\[([^\]]*)\] Attachment\[[^,\]]+, ([^,\]]+), (\d+)\].*?Port\[([^\]]+)\]", line)
        if not m or self.player and m.group(1) != self.player:
            return
        cls, item, port = m.group(2), m.group(3), m.group(4)
        if re.fullmatch(r"2000000\d{5}", item):       # the main menu's stand-in, not you (seen in 5.0)
            return
        if port == "Body_ItemPort":
            self.gear = {}
        elif port != "magazine_attach":      # that one is the magazine in a gun, and every gun has one
            self.gear = {k: v for k, v in self.gear.items() if v[1] != port} | {item: (cls, port)}

    def on_requestlocationinventory(self, line):
        m = re.search(r"Player\[([^\]]+)\] requested inventory for Location\[([^\]]+)\]", line)
        if m:
            self.player = self.player or m.group(1)
            place, system = pretty_place(m.group(2))
            if place != self.location:
                self.ev("loc", f"At {place}")
            self.location = place
            self.system = system or self.system
            self.on_foot = True

    def on_player_selected_quantum_target(self, line):
        m = re.search(r"Player has selected point (\S+) as their destination", line)
        if m:
            # since PTU 13461600 the point is only a number: the place isn't named (the telemetry says it)
            dest, system = (None, None) if m.group(1).isdigit() else pretty_place(m.group(1))
            if dest != self.qt_dest or self.qt_state != "PLOTTED":
                self.ev("qt", f"Route plotted to {dest}" if dest else "Route plotted")
                self.routes_plotted += 1
            self.qt_dest, self.qt_state, self.qt_time = dest, "PLOTTED", self.last_ts
            self.system = system or self.system
        m = re.search(r"\|\s*([A-Z]{3,4}_\w+?_\d{6,})\[", line)
        if m:
            cls = re.sub(r"_\d{6,}$", "", m.group(1))
            if not self.ship:
                self.set_ship(pretty_class(cls)[0], cls)
            elif pretty_class(cls)[0].split(" ")[-1].lower() in self.ship.lower().replace("-", ""):
                self.ship_class = cls
        self.on_foot = False

    def on_quantum_drive_arrived(self, line):
        if "Final Destination" not in line:
            return
        self.qt_state, self.qt_time = "ARRIVED", self.last_ts
        self.loading_area = False
        self.qt_jumps += 1
        if self.qt_dest:
            self.location = self.qt_dest
            self.ev("qt", f"Arrived at {self.qt_dest}")
        else:
            self.location = None      # somewhere else now, and the log doesn't say where
            self.ev("qt", "Quantum arrival")
        self.on_foot = False

    def on_vehicle_control_flow(self, line):
        if "releasing control token" in line:
            self.on_foot = True
            m = re.search(r"control token for '([A-Z]{3,4}_\w+?)_\d{6,}'", line)
            if m:
                self.ship_class = m.group(1)

    def on_accountlogincharacterstatus_character(self, line):
        """'geid 200000000001 - ... - name Some_Pilot': your id, which your own ships' owner field carries."""
        m = re.search(r"geid (\d+) .*?- name (\S+)", line)
        if m:
            self.player_id, self.player = m.group(1), self.player or m.group(2)

    def on_vehicle_destroyed(self, line):
        """Every ship destroyed near you (only full destruction, level 2, and each ship once), for the kill
        feed: yours ("you"), your own ships lost ("lost"), other people's kills ("near"), and ships that
        went without one ("crash"). The game logs no deaths on foot any more, so this is ships only."""
        m = re.search(r"Vehicle '([^']+)' \[(\d+)\].*?\(owner player \[(\d+)\].*?reason \[(\w+)\] "
                      r"level \[(\d)\] -> \[(\d)\].*?killer '([^']+)' \[(\d+)\]", line)
        if not m:
            return
        victim, vid, owner, reason, _, to, killer, killer_id = m.groups()
        if to != "2" or vid in self.destroyed:
            return
        self.destroyed.add(vid)
        name, _ai = pretty_class(victim)
        mine = owner != "0" and owner == self.player_id
        info = {"side": ship_side(victim, owner), "cause": REASONS.get(reason, reason),
                "class": re.split(r"_PU_|_AI_|_EA_|_Unmanned|_\d{6,}$", victim)[0]}
        ship = name.split(" Unmanned")[0]
        if self.player and killer == self.player and not mine and reason != "SelfDestruct":
            self.player_id = self.player_id or killer_id
            label = name + ("" if owner != "0" else " (AI)")
            self.kills += 1
            self.kill_list.append((self.last_ts, label))
            self.feed_list.append((self.last_ts, "you", self.player, ship, info))
            self.tally["You"] = self.tally.get("You", 0) + 1
            self.ev("kill", f"Destroyed {label}")
        elif mine:
            by = killer_label(killer, killer_id, victim, reason, self.player, owner)
            self.lost += 1
            if self.ship and ship.lower() in self.ship.lower():       # the one you were flying, not one parked somewhere
                self.hauls.wrecked()
            self.feed_list.append((self.last_ts, "lost", by, ship, info))
            self.ev("lost", f"Lost your {name}: {by}")
        else:
            by = killer_label(killer, killer_id, victim, reason, self.player, owner)
            if by in REASONS.values() or by in ("Destroyed", "You") or info["side"] == "WRECK" or reason == "GameRules":
                # a crash, a self-destruct or the game clearing a ship away: shown, but no one's kill
                self.feed_list.append((self.last_ts, "crash", by if by in REASONS.values() else "Destroyed", ship, info))
                return
            self.feed_list.append((self.last_ts, "near", by, ship, info))
            self.tally[by] = self.tally.get(by, 0) + 1

    def on_endmission(self, line):
        m = re.search(r"MissionId\[([^\]]+)\] Player\[([^\]]+)\] PlayerId\[(\d+)\] CompletionType\[(\w+)\]", line)
        if m:
            mid, player, pid, kind = m.groups()
            self.player, self.player_id = player, pid
            title = self.contracts.pop(mid, None)
            self.hauls.ended(mid, kind == "Complete", self.last_ts)
            if mid == self.objective_mid:
                self.objective = self.objective_mid = None
            # counted here: some contracts (5.0's cargo hauls) end with no "Contract Complete" notification
            if title is not None and kind in ("Complete", "Fail"):
                self.ended.add(mid)
                if kind == "Complete":
                    self.contracts_done += 1
                    self.ev("mission", f"Complete: {title}")
                else:
                    self.contracts_failed += 1
                    self.ev("fail", f"Contract Failed: {title}")
            if kind != "Complete":        # a completed claim is counted by its "Contract Complete" notification
                self.salvage.pop(mid, None)

    def on_playerleft(self, line):
        """You're off a contract: abandoned, or dropped because you left the game for the menu, which logs nothing else. It
        never comes for a completed one. Somebody else leaving a shared contract logs it too, with their id."""
        m = re.search(r"mission_id (\S+) - player_id (\d+)", line)
        if m and m[2] == self.player_id:
            self.contracts.pop(m[1], None)
            self.salvage.pop(m[1], None)
            self.hauls.ended(m[1], False, self.last_ts)
            if m[1] == self.objective_mid:
                self.objective = self.objective_mid = None

    def on_clocalmissionphasemarker__createmarker(self, line):
        m = re.search(r"missionId \[([^\]]+)\].*? contract \[([^\]]*)\].*?objectiveId \[([^\]]+)\]", line)
        if m:
            self.hauls.marker(m.group(1), m.group(3), m.group(2))

    def on_objectiveupserted(self, line):
        m = re.search(r"mission_id (\S+) - objective_id (\S+) - state MISSION_OBJECTIVE_STATE_(COMPLETED|INPROGRESS) - created (\d)", line)
        if m and m[3] == "COMPLETED":
            self.hauls.completed(m[1], m[2])
        elif m and m[4] == "0":         # not when it's first made
            self.hauls.started(m[1], m[2])

    def on_salvage_notification(self, text, low, mid):
        """Salvage claims, from their contract's notifications:
            Contract Accepted:  Claim #77890: Anvil Terrapin Salvage Rights
            New Objective: Locate Salvage Claim #77890        (stage LOCATE)
            New Objective: Salvage the Origin 890 Jump at Glaciem Ring Cluster.   (stage SALVAGE)
            Contract Complete: Claim #77890: Anvil Terrapin Salvage Rights"""
        m = re.match(r"contract accepted:\s*claim #(\d+):\s*(.+?)\s*salvage rights", low)
        if m:
            wreck = re.search(r"claim #\d+:\s*(.+?)\s*salvage rights", text, re.I).group(1)
            self.salvage[mid] = {"claim": m.group(1), "wreck": wreck, "where": None, "stage": "LOCATE",
                                 "accepted": self.last_ts}
            return
        claim = self.salvage.get(mid)
        if not claim:
            return
        m = re.match(r"new objective:\s*salvage the (.+?) at (.+?)\.?$", text, re.I)
        if m:
            claim.update(wreck=m.group(1), where=m.group(2), stage="SALVAGE")
        elif low.startswith("contract complete"):
            took = (self.last_ts - claim["accepted"]) / 60 if self.last_ts and claim["accepted"] else None
            self.salvage_done.append((self.last_ts, claim["claim"], claim["wreck"], claim["where"], took))
            self.salvage.pop(mid, None)
        elif re.match(r"contract (failed|abandoned|withdrawn)", low):
            self.salvage.pop(mid, None)

    def on_shudevent_onnotification(self, line):
        m = NOTIF.search(line)
        if not m:
            return
        text = clean(m.group(1))
        mm = MISSION_ID.search(line)
        mid = mm.group(1) if mm else None
        low = text.lower()
        if mid:
            self.on_salvage_notification(text, low, mid)

        if low.startswith("entering armistice"):
            self.armistice = True; self.ev("zone", "Armistice zone entered")
        elif low.startswith("leaving armistice"):
            self.armistice = False; self.ev("zone", "Left armistice zone")
        elif low.startswith("entered monitored space"):
            self.monitored = True
        elif low.startswith("exited monitored space") or low.startswith("left monitored space"):
            self.monitored = False; self.ev("zone", "Monitored space lost")
        elif low.startswith("entered ") and "jurisdiction" in low:
            j = text[8:].replace(" Jurisdiction", "").strip()
            if j != self.jurisdiction:
                self.ev("zone", f"{j} jurisdiction")
            self.jurisdiction = j
            if j in ("People's Alliance",):
                self.system = "Nyx"
            elif j in ("UEE", "Crusader", "microTech", "Hurston", "ArcCorp") and self.system not in ("Stanton",):
                self.system = self.system or "Stanton"
        elif low.startswith("you have joined channel"):
            m2 = re.search(r"channel '(.+?) : ([^']+)'", text)
            if m2:
                self.set_ship(m2.group(1))
        elif low.startswith("cargo transfer"):
            self.loading_area = True
        elif low.startswith("contract accepted"):
            title = after_colon(text)
            if mid:
                self.contracts[mid] = title
                self.hauls.accepted(mid, title)
            self.ev("mission", f"Accepted: {title}")
        elif low.startswith("contract complete"):
            title = after_colon(text)
            if mid:
                self.contracts.pop(mid, None)
            self.objective = None
            if mid not in self.ended:
                self.contracts_done += 1
                self.ev("mission", f"Complete: {title}")
        elif re.match(r"contract (failed|abandoned|withdrawn)", low):
            if mid:
                self.contracts.pop(mid, None)
            self.objective = None
            if mid not in self.ended:
                self.contracts_failed += 1
                self.ev("fail", text)
        elif low.startswith("new objective"):
            self.objective = after_colon(text).rstrip(":") or None
            self.objective_mid = mid
            self.objective_time = self.last_ts
            if self.objective:
                self.ev("obj", f"Objective: {self.objective}")
                if mid and (oid := OBJECTIVE_ID.search(line)):
                    self.hauls.objective(mid, oid.group(1), self.objective)
        elif m2 := re.match(r"awarded ([\d,]+) auec", low):
            self.hauls.awarded(hauls.number(m2.group(1)), self.last_ts)
        elif low.startswith("objective complete"):
            self.objectives_done += 1
            self.ev("obj", text)
        elif low.startswith("crime committed"):
            c = after_colon(text)
            self.crimes.append((self.last_ts, c))
            self.ev("crime", f"Crime: {c}")
        elif low.startswith("crimestat rating increased"):
            self.crimestat_ups += 1
            self.ev("crime", "CrimeStat increased")
        elif low.startswith("medical bed") or "respawn" in low:
            self.ev("med", text)
        elif low.startswith("hangar request completed"):
            self.ev("info", "Hangar ready")


def newest_channel_log(path):
    """Of the Game.logs in the channel folders beside path's (LIVE, PTU, EPTU...), the one written
    last: the channel being played, as the game makes a new log at each launch. path if none."""
    best, best_t = path, -1.0
    root = os.path.dirname(os.path.dirname(path))
    try:
        for d in os.listdir(root):
            log = os.path.join(root, d, "Game.log")
            try:
                t = os.path.getmtime(log)
            except OSError:
                continue
            if t > best_t:
                best, best_t = log, t
    except OSError:
        pass
    return best


class LogTail:
    """Reads Game.log from the start, then follows it. Copes with the game restarting (file rewritten).
    follow (the default when path is the LIVE log): switch to another channel's Game.log (PTU, EPTU...)
    when that one is written later, so the PTU is followed when you play it."""

    def __init__(self, path, state, follow=None):
        self.follow = path == DEFAULT_LOG if follow is None else follow
        self.state = state
        self.path = newest_channel_log(path) if self.follow else path
        self.pos = 0
        self.ino = None     # which file it is: a new log can already be longer than what was read of the old
        self.buf = ""
        self.ok = False
        self.checked = time.time()

    def channel(self):
        """The folder the log is in: LIVE, PTU..."""
        return os.path.basename(os.path.dirname(self.path))

    def poll(self, max_bytes=8_000_000):
        if self.follow and time.time() - self.checked > 5:
            self.checked = time.time()
            log = newest_channel_log(self.path)
            if log != self.path:          # another channel launched: start on its log
                self.path, self.pos, self.buf, self.ino = log, 0, "", None
                self.state.reset()
        try:
            st = os.stat(self.path)
        except OSError:
            self.ok = False
            return 0
        self.ok = True
        size = st.st_size
        if size < self.pos or self.ino not in (None, st.st_ino):      # game restarted: new log
            self.pos, self.buf = 0, ""
            self.state.reset()
        self.ino = st.st_ino
        if size == self.pos:
            return 0
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(max_bytes)
        self.pos += len(data)
        text = self.buf + data.decode("utf-8", "replace")
        lines = text.split("\n")
        self.buf = lines.pop()
        for ln in lines:
            try:
                self.state.feed(ln.rstrip("\r"))
            except Exception as e:      # one odd line mustn't lose the lines after it: the offset has moved on
                print(f"sclog: skipped a line ({e!r}): {ln[:200]}", flush=True)
        return len(lines)
