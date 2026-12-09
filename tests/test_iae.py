"""iae.label on the IAE 2956 schedule:  python tests/test_iae.py"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import iae  # noqa: E402

D = datetime.date
CASES = [
    ("MISC before its day", "Musashi Industrial and Starflight Concern", D(2026, 11, 13), ("IAE 2956: Nov 19–20", "soon")),
    ("Aegis on its day", "Aegis Dynamics", D(2026, 11, 21), ("IAE 2956: Nov 20–21", "today")),
    ("RSI after its day", "Roberts Space Industries", D(2026, 11, 16), ("IAE 2956: Nov 13–14", "over")),
    ("a maker with no day", "Grey's Market", D(2026, 11, 15), None),
    ("after the show", "Aegis Dynamics", D(2026, 11, 28), None),
]
fails = 0
for name, maker, today, want in CASES:
    got = iae.label(maker, today)
    fails += got != want
    print(("ok   " if got == want else "FAIL ") + f"{name}: {got}")
sys.exit(1 if fails else 0)
