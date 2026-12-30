"""Which side of the ship each shield face is drawn on:  python tests/test_shields.py
The game sends them as Front, Back, Left, Right (VehicleShields.faces in CIG's types.proto)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from screen import Screen    # noqa: E402

fails = 0


def drawn(faces):
    """{side: is it drawn as a live panel (not the dashed empty one)}, with only the failing faces "red"."""
    s, out = Screen.__new__(Screen), {}

    def poly(pts, fill, line, width=1, dash=None):
        if len(pts) == 8:
            return      # an end of a slab: too small to say which side it's on
        xs, ys = pts[::2], pts[1::2]
        x, y = (min(xs) + max(xs)) / 2 / 206, (min(ys) + max(ys)) / 2 / 130
        side = ("RIGHT" if x > 0 else "LEFT") if abs(x) > abs(y) else ("BACK" if y > 0 else "FRONT")
        now = "none" if dash else "failing" if "red" in fill else "ok"
        assert out.setdefault(side, now) == now, f"{side} is both {out[side]} and {now}"
    s.poly, s.line = poly, lambda *a, **k: None
    s.shield_panels(0, 0, faces, rx=206, ry=172)
    return out


def check(faces, want, what):
    global fails
    got = drawn(faces)
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got} not {want}")


ALL = ("FRONT", "BACK", "LEFT", "RIGHT")
for i, side in enumerate(ALL):
    check([.1 if j == i else 1.0 for j in range(4)], {s: "failing" if s == side else "ok" for s in ALL}, f"face {i} is {side}")
check([1.0, .1], {"FRONT": "ok", "BACK": "failing", "LEFT": "none", "RIGHT": "none"}, "two faces: front and back")
check([.1], dict.fromkeys(ALL, "failing"), "a bubble lights all four")
check(None, dict.fromkeys(ALL, "none"), "no shields")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
