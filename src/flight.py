"""Flat values for the data screen from a telemetry frame (game_live.LIVE, which reads the game through
sc_telemetry.py), and Replay, which plays a recording (telemetry/samples/*.jsonl) for testing without
the game. From the SC Data Screen, which is now part of Verse Quartermaster."""
import json, math, re, threading, time
from collections import deque

PREFIXES = ("ANNUNCIATOR_STATE_", "VEHICLE_COMPONENT_DEPLOYMENT_STATE_", "VEHICLE_MASTER_MODE_",
            "ACTOR_LOCOMOTION_STATE_", "ACTOR_CREW_ROLE_", "GAME_EVENT_TYPE_", "VEHICLE_TYPE_",
            "COUNTERMEASURE_TYPE_")
LIGHTS = ("pwr", "wpn", "thr", "shld", "cool", "qdrv", "radr", "prox", "hit", "misl")
NO_ALT = 1e9          # the game sends float max for altitude in space


def g(d, *path, default=None):
    for k in path:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    return default if d is None else d


def norm(x):
    """Recorded frames spell enums in full (ANNUNCIATOR_STATE_NOMINAL), the live decoder without
    the prefix (NOMINAL): make both the short form."""
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(v) for v in x]
    if isinstance(x, str):
        for p in PREFIXES:
            if x.startswith(p):
                return x[len(p):]
    return x


class Replay:
    """A recording played back in real time, looping. `start` skips that many seconds in."""
    def __init__(self, path, start=0.0, speed=1.0):
        self.frames = []
        for line in open(path, encoding="utf-8"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            self.frames.append((d.pop("t"), norm(d)))
        self.start, self.speed = start, speed
        self._evs = deque(maxlen=50)
        self._cur = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        if not self.frames:
            return
        t0 = self.frames[0][0]
        span = self.frames[-1][0] - t0
        while True:
            begin = time.monotonic() - self.start / self.speed
            for t, f in self.frames:
                if t - t0 < self.start:
                    continue
                wait = begin + (t - t0) / self.speed - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._cur = f
                for e in g(f, "events", "events", default=[]):
                    self._evs.append((time.time(), e.get("type")))
            self.start = 0
            if span <= 0:            # one frame, or all at the same time: once a second, not a busy loop
                time.sleep(1)

    def frame(self):
        return self._cur

    status = "REPLAY"

    def events(self):
        return list(self._evs)


class Motion:
    """How the ship leans, for its picture. The game sends no pitch or roll, so it's worked out: it banks into a turn (by
    how fast the heading changes) and lifts its nose in a climb (by how much of the speed is upwards)."""
    BANK, PITCH = 36, 25            # degrees, at the most
    GAP = 0.08                      # s between looks: closer ones get the last answer (two screens can ask)

    def __init__(self):
        self.last = None            # (when, ship, heading)
        self.bank = self.pitch = 0.0

    def see(self, f, now):
        v = g(f, "vehicle", "state")
        if not v:
            self.last, self.bank, self.pitch = None, 0.0, 0.0
            return self.out()
        ins, cls = g(v, "flight", "instruments", default={}), g(v, "class_name", default="")
        heading, speed, climb = (g(ins, k, default=0.0) for k in ("heading", "speed", "vertical_speed_indicator"))
        if self.last and self.last[1] == cls and now - self.last[0] < self.GAP:
            return self.out()
        bank = pitch = 0.0
        if self.last and self.last[1] == cls and now - self.last[0] < 2 and not g(v, "flight", "state", "is_landed"):
            rate = ((heading - self.last[2] + 180) % 360 - 180) / (now - self.last[0])
            if abs(rate) < 200:             # more is the compass flipping over, nose straight up or down
                bank = max(-self.BANK, min(self.BANK, rate * 0.9))
            if speed > 40:                  # slower than that it's hovering up or down, not climbing
                pitch = max(-self.PITCH, min(self.PITCH, math.degrees(math.asin(max(-1.0, min(1.0, climb / speed)))) * 0.6))
        self.last = now, cls, heading
        self.bank += (bank - self.bank) * 0.5
        self.pitch += (pitch - self.pitch) * 0.4
        return self.out()

    def out(self):
        return {"bank": round(self.bank, 1), "pitch": round(self.pitch, 1)}


def gauge(a, name):
    """A vital as a 0-1 fraction, or None. The game leaves out values of 0, so a gauge with a max
    and no current is empty (health while downed, an empty tank)."""
    v = g(a, "vitals", name)
    if not v or not v.get("max"):
        return None
    return max(0.0, min(1.0, v.get("current", 0.0) / v["max"]))


def contract(f):
    """The contract you're tracking (5.0), or None: {"id", "title", "giver", "objective", "done", "total", "left"}, left
    in seconds (None: no time limit), by the game's own clock."""
    c = g(f, "actor", "state", "tracked_contract", "details")
    if not c or not c.get("title"):
        return None
    ends, now = c.get("ends_at_unix_ms"), g(f, "header", "game_time_unix_ms") or time.time() * 1000
    return {"id": c.get("contract_id") or "", "title": c["title"], "giver": c.get("giver_name") or "", "objective": g(c, "current_objective", "text", default=""),
            "done": c.get("objectives_completed") or 0, "total": c.get("objectives_total") or 0,
            "left": max(0, (ends - now) / 1000) if ends else None}


def turret(a):
    """Which turret you're sitting in ("Right turret"), or "" in any other seat. By the seat's name
    (AEGS_Tiburon_SCItem_Remote_Turret_Seat_Right_1044...): a remote turret's role is CREW and its mode COMBAT."""
    if g(a, "state", "locomotion") != "SEATED":
        return ""
    seat = g(a, "state", "seat_name", default="")
    words = [w.lower() for w in re.split(r"[_\W]+|(?<=[a-z])(?=[A-Z])", seat)]
    if "turret" not in words and g(a, "state", "operator_mode") != "TURRET":
        return ""
    where = [w for w in ("front", "rear", "back", "left", "right", "top", "upper", "bottom", "lower") if w in words]
    return " ".join(where + ["turret"]).capitalize()


def snap(f):
    """Flat values from a frame (None when there's no frame). ship is None on foot."""
    if not f:
        return None
    v = g(f, "vehicle", "state")
    a = g(f, "actor")
    out = {
        "seated": g(a, "state", "locomotion") == "SEATED",
        "loco": g(a, "state", "locomotion", default="UNSPECIFIED"),
        "role": g(a, "state", "crew_role", default=""),
        "operator": g(a, "state", "operator_mode", default=""),     # 5.0 only
        "turret": turret(a),
        "uec": int(g(a, "state", "uec_balance", default=0) or 0),
        "hp": gauge(a, "health"),
        "o2": gauge(a, "oxygen"),
        "food": gauge(a, "hunger"),
        "water": gauge(a, "thirst"),
        "temp": g(a, "vitals", "body_temperature", "current"),
        "heart": g(a, "vitals", "heart_rate"),
        "grav": g(a, "vitals", "gravity"),
        "pressure": g(a, "vitals", "pressure"),
        "drunk": g(a, "vitals", "intoxication_level", default=0),
        "ext_temp": g(a, "environment", "external_temperature"),
        "rad": g(a, "environment", "ambient_radiation_rate", default=0.0),
        "breathable": g(a, "environment", "breathable_atmosphere", default=False),
        "contract": contract(f),
        "crimestat": g(a, "state", "crime_stat"),       # 5.0 only
        "armistice": g(a, "state", "location", "armistice_zone"),      # 5.0 only
        # where you are, from the system down, as far as the game has a marker for it (5.0)
        "where": [h.get("display_name") or "" for h in g(a, "state", "location", "hierarchy", default=[])],
        # only with Game Telemetry Debug Info on in the game's options
        "server_fps": g(f, "game", "debug", "server", "fps"),
        "ping": g(f, "game", "debug", "network", "ping_ms"),
        "ship": None,
    }
    if not v:
        return out
    ins = g(v, "flight", "instruments", default={})
    alt = g(ins, "altitude", default=0.0)
    ralt = g(ins, "radar_altitude", default=0.0)
    sh = g(v, "shields")
    faces = g(sh, "faces", default=[])
    out["ship"] = {
        "name": g(v, "name", default=""),
        "class": g(v, "class_name", default=""),
        "maker": g(v, "manufacturer", default=""),
        "type": g(v, "type", default=""),
        "speed": g(ins, "speed", default=0.0),
        "alt": None if alt > NO_ALT else alt,
        "ralt": None if ralt > NO_ALT else ralt,
        "vsi": g(ins, "vertical_speed_indicator", default=0.0),
        "heading": g(ins, "heading", default=0.0),
        "g": g(ins, "g_meter", "current", default=0.0),
        "g_max": g(ins, "g_meter", "max", default=0.0),
        "h2": g(ins, "hydrogen_fuel"),
        # 4.10 sends 0.0 for values it doesn't report (hull, quantum fuel): a ship you're flying
        # can't have 0 hull, and an empty quantum tank is rare, so treat exactly 0 as "no data"
        # (5.0, which sends quantum_travel, does report it: there 0 is an empty tank)
        "qt": g(ins, "quantum_fuel") if g(v, "quantum_travel") is not None else g(ins, "quantum_fuel") or None,
        "quantum": None if g(v, "quantum_travel") is None else {      # 5.0 only
            "state": g(v, "quantum_travel", "state", default="UNSPECIFIED"),
            "spool": g(v, "quantum_travel", "spool_ratio", default=0.0),
            "calib": g(v, "quantum_travel", "calibration_ratio", default=0.0),
            "dest": g(v, "quantum_travel", "destination", "display_name", default=""),
            "eta": g(v, "quantum_travel", "eta_seconds", default=0.0),
            "dist": g(v, "quantum_travel", "remaining_distance_m", default=0.0)},
        "boost": g(ins, "boost", "reserves"),
        "boosting": g(ins, "boost", "engaged", default=False),
        "density": g(ins, "atmospheric_density", default=0.0),
        "landed": g(v, "flight", "state", "is_landed", default=False),
        "gear": g(v, "flight", "state", "gear", default="UNSPECIFIED"),
        "vtol": g(v, "flight", "state", "vtol", default="UNSPECIFIED"),       # UNSPECIFIED: the ship hasn't got it
        "doors": g(v, "doors", "open_state", default=""),
        "locks": g(v, "doors", "lock_state", default=""),
        # for ships that change shape: cargo spindles, mining arms, folding wings
        "shape": g(v, "flight", "state", "transformation", default="UNSPECIFIED"),
        "coupled": g(v, "flight", "settings", "ifcs_coupled", "active", default=False),
        "limiter": g(v, "flight", "settings", "ifcs_speed_limiter", "active", default=False),
        "gsafe": g(v, "flight", "settings", "ifcs_g_safe", "active", default=False),
        "mode": g(v, "master_mode", "mode", default=""),
        "spooled": g(v, "master_mode", "spooled", default=False),
        "lights_on": g(v, "lights_enabled", default=False),
        "hull": g(v, "health") or None,
        "shields": None if sh is None else (list(faces) if faces else [g(sh, "level", default=0.0)]),
        "shield_level": None if sh is None else (sum(faces) / len(faces) if faces else g(sh, "level", default=0.0)),
        # the generators are off (NAV mode, or powered down): shields at 0 are then normal, not shot away
        "shields_off": sh is not None and g(v, "power", "shield_generators") is False,
        "power": g(v, "power", default={}),
        "lights": {k: g(v, "annunciators", k, default="UNSPECIFIED") for k in LIGHTS},
        "weapons": [(w.get("name", ""), w.get("is_powered", False), w.get("ready_to_fire", False))
                    for w in g(f, "weapons", "weapons", default=[])],
        "preset": g(f, "weapons", "preset_name", default=""),
        "cm": {c.get("type"): c.get("amount", 0) for c in g(f, "weapons", "countermeasures", default=[])},
    }
    # 5.0 sends a minor weapons warning all the time, even with every gun powered and ready: only pass it on
    # when a gun isn't (a major one always counts)
    s = out["ship"]
    if s["lights"]["wpn"].startswith("MINOR") and s["weapons"] and all(on and ready for _, on, ready in s["weapons"]):
        s["lights"]["wpn"] = "NOMINAL"
    # a turret seat is sent 0 of every countermeasure (a Tiburon, 2026-12-28): the pilot's, so not known here
    if out["turret"] and not any(s["cm"].values()):
        s["cm"] = {}
    # as a ship powers up it sends exactly 0 for both fuels for a few seconds (a Hull C, 2026-12-26): not known yet
    if s["h2"] == 0 and s["qt"] == 0:
        s["h2"] = s["qt"] = None
    # it also flashes a major thruster warning as a quantum jump starts, with nothing wrong
    if s["quantum"] and s["quantum"]["state"] in ("ALIGNING", "TRAVELING") and s["lights"]["thr"].startswith(("MINOR", "MAJOR")):
        s["lights"]["thr"] = "NOMINAL"
    return out
