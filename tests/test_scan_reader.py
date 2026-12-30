"""scan_reader: markers on screen kept apart and voted on:  python tests/test_scan_reader.py
No game or Tesseract needed: the readings are given, as the OCR would return them."""
import collections
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import scan_reader as sr  # noqa: E402

C = collections.Counter
fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


# Two markers on a cluster of rocks, 40 px apart (closer than reach, 54 px at 1080p): each keeps its own readings
r = sr.ScanReader(lambda t: True)
for n in range(3):
    out = r._settle([(100, 100, C({4210: 2})), (100, 140, C({5000: 2}))], float(n), 1080)
check(out == {4210, 5000} and len(r.tracks) == 2, f"two close markers both confirmed {sorted(out)}")

# A marker that moves a little between passes stays one track
r = sr.ScanReader(lambda t: True)
for n, y in enumerate((100, 110, 120)):
    out = r._settle([(100, y, C({4210: 2}))], float(n), 1080)
check(out == {4210} and len(r.tracks) == 1, "a moving marker keeps its track")

# One misreading among good ones doesn't win; a tie confirms nothing
r = sr.ScanReader(lambda t: True)
out = r._settle([(100, 100, C({4210: 5, 4270: 1}))], 0.0, 1080)
check(out == {4210}, "the reading most agree on wins")
r = sr.ScanReader(lambda t: True)
out = r._settle([(100, 100, C({4210: 3, 4270: 3}))], 0.0, 1080)
check(out == set(), "a tie is a guess: nothing confirmed")

# OCR text to totals: commas read as spaces, letters read for digits, only real signatures
known = {12720, 4300}.__contains__
check(sr.totals_in("12 720", known) == {12720}, "a comma read as a space")
check(sr.totals_in("l2,72O", known) == {12720}, "letters read for digits")
check(sr.totals_in("12,721", known) == set(), "not a signature: dropped")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
