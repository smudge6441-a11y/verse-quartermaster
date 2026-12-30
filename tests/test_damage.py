"""Damage to your ship, as COMBAT shows it:  python tests/test_damage.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from screen import Damage    # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


def sh(hull=1.0, shield=1.0, hit=False, off=False, cls="F8C"):
    return {"class": cls, "name": cls, "hull": hull, "shield_level": shield, "shields_off": off,
            "lights": {"hit": "MAJOR_FLASHING" if hit else "NOMINAL"}}


def run(*looks):
    d = Damage()
    for t, s in looks:
        d.see(s, t)
    return d


def sums(d):
    return round(d.lost, 3), d.low, d.last


check(sums(run((1, sh()), (2, sh()))), (0.0, None, None), "nothing yet")
check(sums(run((1, sh()), (2, sh(shield=.6, hit=True)), (3, sh(shield=.4)))), (0.0, .4, 2), "shields took it: no hull lost")
d = run((1, sh()), (2, sh(.94, 0.0, True)), (3, sh(.90, 0.0, True)))
check((sums(d), round(d.hit, 3), d.recent(4), d.recent(9)), ((.1, 0.0, 3), .1, True, False), "two hull hits close together are one call-out")
check(sums(run((1, sh(.8)), (2, sh(.8)))), (0.0, None, None), "a ship already damaged when you sit down isn't a hit")
check(sums(run((1, sh(.9)), (2, sh(1.0)))), (0.0, None, None), "repairs aren't damage")
check(sums(run((1, sh()), (2, sh(None)), (3, sh()))), (0.0, None, None), "a gap in the readings isn't damage")
check(sums(run((1, sh()), (2, sh(shield=0.0, off=True)))), (0.0, None, None), "shields off for NAV isn't damage")
check(sums(run((1, sh()), (2, sh(.9, .2, True)), (200, sh(.85, .7, True)))), (.05, .7, 200), "a new fight starts from nothing")
check(sums(run((1, sh()), (2, sh(.9, .2, True)), (200, sh(.9)))), (.1, .2, 2), "the last fight stays on show")
check(sums(run((1, sh()), (2, sh(.9, .2, True)), (5, None), (9, sh(.9)))), (.1, .2, 2), "out of the seat and back")
check(sums(run((1, sh()), (2, sh(.9, .2, True)), (9, sh(cls="Galaxy")))), (0.0, None, None), "another ship starts afresh")
check(sums(run((1, sh()), (2, sh(.9964, .1, True)))), (.004, .1, 2), "the small losses the game really reports count")
check(round(run(*[(t, sh(1 - t * .0001)) for t in range(1, 41)]).lost, 3) >= .003, True, "a slow trickle adds up")
check([Damage.left(x) for x in (1.0, .99642, .9, .877, .29)], ["100%", "99.6%", "90.0%", "87%", "29%"], "never rounded up to 100%")
check([Damage.pct(x) for x in (.0036, .05, .13)], ["0.4%", "5.0%", "13%"], "small losses keep a decimal")
def faces(*fs, off=False):
    return dict(sh(), shields=list(fs), shields_off=off)


check(run((1, faces(1, 1, 1, 1)), (2, faces(1, 1, .8, 1))).from_side(3), "LEFT", "the side that lost its shield is where the shots come from")
check(run((1, faces(1, 1, 1, 1)), (2, faces(1, .9, 1, 1))).from_side(20), None, "not once it's a while ago")
check(run((1, faces(1, 1, 1, 1)), (2, faces(.7, .7, .7, .7))).from_side(3), None, "all of them down alike is the power, not a hit")
check(run((1, faces(1)), (2, faces(.5))).from_side(3), None, "one shield all round has no sides")
check(run((1, faces(.2, .2, .2, .2)), (2, faces(.4, .3, .3, .3))).from_side(3), None, "recharging isn't a hit")
check(run((1, faces(1, 1, 1, 1)), (2, faces(0, 0, 0, 0, off=True)), (3, faces(0, 1, 1, 1))).from_side(4), None, "coming back from NAV isn't a hit")

import flight    # noqa: E402


def seat(name, mode="COMBAT", loco="SEATED"):
    return flight.turret({"state": {"locomotion": loco, "seat_name": name, "operator_mode": mode}})


check(seat("AEGS_Tiburon_SCItem_Remote_Turret_Seat_Right_1044268544817"), "Right turret", "a remote turret, by its seat's name")
check(seat("SCItem_Seat_Pilot_123456"), "", "the pilot's seat isn't a turret")
check(seat("Some_Gunner_Seat_123456", "TURRET"), "Turret", "a turret the seat's name doesn't say")
check(seat("AEGS_Tiburon_SCItem_Remote_Turret_Seat_Right_1", loco="ON_FOOT"), "", "not once you're out of it")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
