"""The CONTROLS page's buttons: what each one is set to now, and the game action that changes it.

The game takes these by name (sc_telemetry.trigger_action), with `server.game.telemetry.trigger.actions.enabled = 1` in
user.cfg. Only the actions named here can be sent from the screen, so ejecting and self-destruct can't be, whatever asks.
Nearly all are set-to ones ("lights on", not "lights the other way"), so a late or a second tap can't undo the first.
"""
from collections import namedtuple

# key, name, state (True: on, False: off, None: this ship hasn't got it, "text": on its way; missing for a plain push),
# words for on and off, the actions that set it on and off, and which of those need a second tap in the air
Control = namedtuple("Control", "key name state words actions risky")


def _part(key):
    """A part that folds out: the gear, VTOL, wings."""
    return lambda sh: {"DEPLOYED": True, "RETRACTED": False, "DEPLOYING": "Moving", "RETRACTING": "Moving"}.get(sh.get(key))


def _power(key):
    return lambda sh: (sh["power"] or {}).get(key)


def _door(key, yes, no):
    return lambda sh: {yes: True, no: False}.get(sh.get(key))


def _mode(sh):
    m = sh["mode"] or ""
    return True if m.startswith("NAV") else False if m.startswith("SCM") else None


ALL = (
    Control("gear", "Landing gear", _part("gear"), ("Down", "Up"), ("v_deploy_landing_system", "v_retract_landing_system"), ()),
    Control("lights", "Lights", lambda sh: bool(sh["lights_on"]), ("On", "Off"), ("v_lights_on", "v_lights_off"), ()),
    Control("doors", "Doors", _door("doors", "OPENED", "CLOSED"), ("Open", "Closed"), ("v_open_all_doors", "v_close_all_doors"), ("v_open_all_doors",)),
    Control("locks", "Door locks", _door("locks", "LOCKED", "UNLOCKED"), ("Locked", "Unlocked"), ("v_lock_all_doors", "v_unlock_all_doors"), ()),
    Control("vtol", "VTOL", _part("vtol"), ("On", "Off"), ("v_vtol_on", "v_vtol_off"), ("v_vtol_off",)),
    Control("shape", "Wings and arms", _part("shape"), ("Out", "In"), ("v_transform_deploy", "v_transform_retract"), ()),
    Control("mode", "Flight mode", _mode, ("NAV", "SCM"), ("v_master_mode_set_nav", "v_master_mode_set_scm"), ()),
    Control("atc", "Landing", None, ("Ask the tower", ""), ("v_atc_request", ""), ()),
    Control("power", "Main power", _power("powerplants"), ("On", "Off"), ("v_power_set_on", "v_power_set_off"), ("v_power_set_off",)),
    Control("engines", "Engines", _power("engines"), ("On", "Off"), ("v_power_set_thrusters_on", "v_power_set_thrusters_off"), ("v_power_set_thrusters_off",)),
    Control("weapons", "Weapons", _power("weapons"), ("On", "Off"), ("v_power_set_weapons_on", "v_power_set_weapons_off"), ()),
    Control("shields", "Shields", _power("shield_generators"), ("On", "Off"), ("v_power_set_shields_on", "v_power_set_shields_off"), ("v_power_set_shields_off",)),
    Control("ready", "Flight ready", None, ("Start the ship", ""), ("v_flightready", ""), ()),
    Control("loading", "Loading area", None, ("Ask for one", ""), ("v_atc_loading_area_request", ""), ()),
    Control("limiter", "Speed limiter", lambda sh: bool(sh["limiter"]), ("On", "Off"), ("v_ifcs_speed_limiter_on", "v_ifcs_speed_limiter_off"), ()),
    Control("gsafe", "G-safe", lambda sh: bool(sh["gsafe"]), ("On", "Off"), ("v_ifcs_gsafe_on", "v_ifcs_gsafe_off"), ("v_ifcs_gsafe_off",)),
)
ACTIONS = frozenset(a for c in ALL for a in c.actions if a)

SAID = {"OK": "Sent", "MAP_INACTIVE": "Not from this seat", "RATE_LIMITED": "Too quick, try again", "FILTERED": "Turned off in the game",
        "UNKNOWN_ACTION": "Not in this game version", "NO_REPLY": "The game didn't answer"}


def now(c, sh):
    """(state, the action a tap sends or None if there's nothing to do) for a control on this ship."""
    if c.state is None:
        return None, c.actions[0]
    st = c.state(sh)
    return st, c.actions[1] if st is True else c.actions[0] if st is False else None


def offered(sh):
    """{action: its control} for every button that would do something now."""
    return {a: c for c in ALL if (a := now(c, sh)[1])}


def needs_sure(c, action, sh):
    """Whether it takes a second tap: things you'd regret in the air."""
    return action in c.risky and not sh["landed"]


class Panel:
    """The lock, and what the last taps did. Locked to begin with: one tap on the bar unlocks the buttons, and they lock
    again IDLE seconds after the last tap, so a hand brushing the screen does nothing."""
    IDLE = 20
    SURE = 4            # s to tap again in
    BOUNCE = 0.35       # a second tap sooner than this is the same one
    SHOW = 3            # s an answer stays up

    def __init__(self):
        self.until = 0.0
        self.sure = None            # (action, when) waiting for its second tap
        self.said = {}              # control key: (when, text, whether it worked)
        self.sending = False

    def open(self, t):
        return t < self.until

    def left(self, t):
        return max(0, int(self.until - t + 0.99))

    def lock(self):
        self.until, self.sure = 0.0, None

    def unlock(self, t):
        self.until = t + self.IDLE

    def waiting(self, action, t):
        return bool(self.sure and self.sure[0] == action and t - self.sure[1] < self.SURE)

    def answer(self, key, t):
        a = self.said.get(key)
        return a if a and t - a[0] < self.SHOW else None

    def tap(self, action, sh, t):
        """The control to send this action for, or None if the tap isn't to be sent (locked, not on offer, or the first
        of two)."""
        c = offered(sh).get(action) if sh and action in ACTIONS else None
        if not self.open(t) or not c or self.sending:
            return None
        self.unlock(t)
        if needs_sure(c, action, sh):
            if not self.waiting(action, t):
                self.sure = (action, t)
                return None
            if t - self.sure[1] < self.BOUNCE:
                return None
        self.sure = None
        return c
