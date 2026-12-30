#!/usr/bin/env python3
"""The data screen shows the name you gave a ship in My fleet, matched from the game's class name."""
import os
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import game_live     # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else f"FAIL (got {got!r}, want {want!r})", what)


V = {str(i): {"name": f"{m} {s}", "short": s, "maker": f"{m} Inc", "slug": ""} for i, (m, s) in enumerate(
    [("Origin", "600i Explorer"), ("Origin", "600i Touring"), ("Aegis", "Reclaimer"), ("Aegis", "Sabre Raven"), ("Drake", "Vulture")])}
mine = [{"vehicle": "0", "nickname": "Second Star"}, {"vehicle": "2", "nickname": " Big Claw "}, {"vehicle": "3", "nickname": ""}]
name = lambda cls, ships=mine: game_live.own_name(cls, ships, V)     # noqa: E731
check(name("AEGS_Reclaimer"), "Big Claw", "its nickname")
check(name("ORIG_600i_Explorer"), "Second Star", "the same with a variant")
check(name("ORIG_600i"), "Second Star", "or without one in the class name")
check(name("ORIG_600i_Touring"), "", "not on another variant")
check(name("AEGS_Sabre_Raven"), "", "a ship you haven't named")
check(name("DRAK_Vulture"), "", "a ship that isn't yours")
check(name("AEGS_Reclaimer", mine + [{"vehicle": "2", "nickname": "Other"}]), "", "two of a model: can't tell which it is")
check(name("XX_Unknown"), "", "a ship nobody knows")
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
