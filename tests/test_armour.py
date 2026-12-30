"""Reading armour from the game's data file (armour.py), on a tiny made-up one:  python tests/test_armour.py"""
import os
import struct
import sys
import tempfile
import time

os.environ["HOME"] = HOME = tempfile.mkdtemp(prefix="vq-home-")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import armour       # noqa: E402

fails = 0


def check(got, want, what):
    global fails
    fails += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"{got!r} not {want!r}")


def model(lo, hi):
    """A box, as the game keeps one: a header, one part, the triangles, the points."""
    pts = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    tris = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    head = struct.pack("<5I", 0, 5, len(pts), len(tris), 1) + struct.pack("<f3f3f", 0, *lo, *hi)
    body = head.ljust(168, b"\0") + struct.pack("<4I", 0, 0, len(tris), 0).ljust(48, b"\0")
    body += struct.pack("<II", armour.TRIS, 2) + struct.pack(f"<{len(tris)}H", *tris) + b"\0" * 4
    body += struct.pack("<II", armour.POINTS[0], 20) + b"".join(struct.pack("<3f", *p) + b"\0" * 8 for p in pts)
    return struct.pack("<4sIII", b"#ivo", 0x900, 1, 16) + struct.pack("<IIQ", armour.MESH, 0x900, 32) + body


def p4k(path, files):
    """The zip64 the game uses, stored without packing."""
    out, cat = b"", b""
    for name, d, locked in files:
        n = name.encode()
        ex = struct.pack("<HH3Q", 1, 24, len(d), len(d), len(out)).ljust(168, b"\0") + bytes([locked]) + b"\0" * 7
        cat += b"PK\x01\x02" + b"\0" * 6 + struct.pack("<H", 0) + b"\0" * 8 + struct.pack("<II", 0xFFFFFFFF, 0xFFFFFFFF) + struct.pack("<HHH", len(n), len(ex), 0) + b"\0" * 8 + struct.pack("<I", 0xFFFFFFFF) + n + ex
        out += b"PK\x03\x14".ljust(26, b"\0") + struct.pack("<HH", len(n), 0) + n + d
    end = b"PK\x06\x06".ljust(32, b"\0") + struct.pack("<3Q", len(files), len(cat), len(out))
    with open(path, "wb") as f:
        f.write(out + cat + end)


M = "Data\\Objects\\Characters\\Human\\male_v7\\armor\\x\\"
live = os.path.join(HOME, "LIVE")
os.makedirs(live)
f = os.path.join(live, "Data.p4k")
p4k(f, [(M + "m_abc_heavy_core_01.skinm", model((-.2, -.2, .9), (.2, .2, 1.6)), 0), (M + "m_abc_heavy_core_01_lod1.skinm", b"x", 0), (M + "m_abc_heavy_arms_01.skinm", model((-.7, -.1, 0), (.7, .1, .2)), 0),
        (M + "m_abc_heavyarmor_legs_01.skinm", model((-.2, -.1, 0), (.2, .1, .9)), 0), (M + "m_abc_heavy_helmet_01.skinm", b"x", 1), (M.replace("male_v7", "female_v2") + "f_abc_heavy_core_01.skinm", b"x", 0),
        ("Data\\Objects\\Characters\\Human\\backpack\\abc_heavy_backpack_01.cgam", model((-.2, -.3, 0), (.2, .3, .3)), 0), ("Data\\Objects\\Ships\\abc_heavy_core_02.cgam", b"x", 0)])
before = (os.path.getsize(f), os.path.getmtime(f))
models = armour.catalogue(f)
check(sorted(models), ["abc_heavy_backpack_01", "m_abc_heavy_arms_01", "m_abc_heavy_core_01", "m_abc_heavyarmor_legs_01"], "what people wear: no ships, no far-off versions, nothing locked")
check(armour.model_for("abc_heavy_core_01_08_01", models), "m_abc_heavy_core_01", "a variant uses the one shape")
check(armour.model_for("abc_armor_heavy_legs_01_02", models), "m_abc_heavyarmor_legs_01", "spelt another way")
check((armour.model_for("xyz_heavy_core_01", models), armour.model_for("abc_light_core_01", models)), (None, None), "not another maker's, nor another weight")
if armour.np is None:
    print("skip the drawing: no numpy or Pillow")
else:
    pts, tris, mat, uv = armour.shape(armour.read(f, models["m_abc_heavy_core_01"]))
    check((len(pts), len(tris), pts.max(0).round(2).tolist()), (8, 12, [.2, .2, 1.6]), "a shape")
    names = {"torso": "m_abc_heavy_core_01", "arms": "m_abc_heavy_arms_01", "legs": "m_abc_heavyarmor_legs_01", "backpack": "abc_heavy_backpack_01"}
    parts = armour.load(f, names)
    check(len(parts), 3, "arms kept lying at the feet are left off")
    pack = parts[-1][0]
    check((bool(pack[:, 1].max() < 0), pack[:, 2].min().round(1), pack[:, 2].max().round(1)), (True, 1.0, 1.6), "the backpack is on the back")
    im = armour.picture(parts, 0)
    check((im.size, im.getpixel((150, 200))[3] > 200, im.getpixel((5, 5))[3]), ((armour.W, armour.H), True, 0), "a picture, see-through round it")
    pic = armour.np.array([[[255, 0, 0], [0, 0, 255]]], armour.np.uint8)        # red where u is under a half, blue over it
    side = (pts, tris, (mat, armour.np.stack([(pts[:, 0] > 0).astype(float) * .9, pts[:, 2] * 0], 1), [pic]))
    im = armour.picture([side], 0)
    left, right = (im.getpixel((x, 200)) for x in (118, 182))
    check((left[2] > left[0], right[0] > right[2]), (True, True), "its right hand side is on our left, so writing reads the right way round")
    import armour_paint as ap
    layers = [["Layer", {"Name": f"BaseLayer{k}", "Path": "", "TintColor": c, "PaletteTint": t}, []] for k, c, t in ((1, "1,0,0", "0"), (2, "0,1,0", "0"), (3, "1,1,1", "2"), (4, "1,1,1", "1"))]
    skin = ["Material", {"Shader": "LayerBlend_V2"}, [["Textures", {}, [["Texture", {"Map": "TexSlot12", "File": "mask.tif"}, []]]], ["MatLayers", {}, layers]]]
    paint = ap.Paint({}, None)
    mask = armour.np.zeros((ap.SIZE, ap.SIZE, 4))
    for k in range(3):
        mask[:, 128 * k:128 * k + 128, k] = 1
    paint.picture = lambda f, most=0: mask
    paint.layer = lambda f: (armour.np.ones(3), armour.np.zeros(3), 1, None)
    three = [[[255, 255, 0], [0, 0, 0]], [[0, 0, 255], [0, 0, 0]], [[9, 9, 9], [0, 0, 0]]]
    got = (paint.part(skin, three)[0, [60, 190, 320, 450]] * 255).round().astype(int).tolist()
    check(got, [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 0]], "red is layer 1, green 2, blue 3, and the rest 4, with the palette's colours in order")
    paint.layer = lambda f: (armour.np.zeros(3), armour.np.ones(3), 2, None)
    three[0][1] = [0, 255, 255]
    check((paint.part(skin, three)[0, 450] * 255).round().astype(int).tolist(), [0, 255, 255], "bare metal takes the palette's metal colour")
    names, paints = armour.dress(f, {"torso": "abc_heavy_core_01_01"})
    check((names, paints), ({"torso": "m_abc_heavy_core_01"}, {}), "no table of items: the shape without its colours")
    armour.game_live.current_log = lambda: os.path.join(live, "Game.log")
    if armour.zstd:
        wear = {"torso": "abc_heavy_core_01_01", "helmet": "none_heavy_helmet_01"}
        check(armour.ready(wear), "", "being drawn")
        t = time.time()
        while armour.ready(wear) == "" and time.time() - t < 60:
            time.sleep(.2)
        key = armour.ready(wear)
        check(bool(key) and armour.Image.open(armour.file(key)).size, (armour.W * armour.FRAMES, armour.H), "then every view in one file")
        check(armour.ready({"helmet": "none_heavy_helmet_01"}), "", "one with no model is tried")
        t = time.time()
        while armour.ready({"helmet": "none_heavy_helmet_01"}) == "" and time.time() - t < 60:
            time.sleep(.2)
        check(armour.ready({"helmet": "none_heavy_helmet_01"}), None, "and then the app's own figure shows")
check([armour.file(k) for k in ("../../etc/passwd", "", "a" * 15)], [None] * 3, "only its own pictures are handed out")
check((os.path.getsize(f), os.path.getmtime(f)), before, "the game's file isn't touched")
os.remove(f)
check(armour.ready({"torso": "abc_heavy_core_01"}), None, "no game on this PC")
print("\nAll passed." if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
