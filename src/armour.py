"""Your armour, drawn from your own copy of the game, for the data screen's On foot page.

The shapes are Cloud Imperium's. They're read from the Data.p4k of the game installed on this PC, turned into a picture and
kept in ~/.cache; none come with this app and nothing is sent anywhere. It only ever reads the game's files. Without them
(or without Python 3.14's zstd) the page shows the app's own figure instead.

Data.p4k is a zip with zstd in it. A piece is a .skin with its points and triangles in a .skinm beside it, in metres, all
standing in the same place, so they fit together as they are. Backpacks are made about their own middle. Their colours are
worked out in armour_paint.py."""
import hashlib
import json
import math
import os
import pickle
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = Image = None
try:
    from compression import zstd            # Python 3.14
except ImportError:
    try:
        import zstandard as _z

        class zstd:
            @staticmethod
            def decompress(d):
                return _z.ZstdDecompressor().decompressobj().decompress(d)
    except ImportError:
        zstd = None

import game_live

CACHE = os.path.expanduser("~/.cache/sc-datascreen/armour")
STYLE = 2                   # bump when the look changes, so saved pictures are made again
W, H, FRAMES, SWAY = 300, 420, 25, 38
KINDS = ("undersuit", "legs", "torso", "arms", "helmet", "backpack")
MESH, TRIS = 0xB8757777, 0xEECDC168             # the tags of the shape and of its triangles
POINTS = (0x91329AE9, 0xB3A70D5E)
EDGE = (.50, .77, .85)      # the glow round it
KEEP = 12                   # pictures

_lock = threading.Lock()
_busy, _failed = set(), {}


def p4k():
    """The game's data file: beside the Game.log being read, or None."""
    log = game_live.current_log()
    f = log and os.path.join(os.path.dirname(log), "Data.p4k")
    return f if f and os.path.isfile(f) else None


# ---------- the data file ----------
def entries(path):
    """(name in small letters, a function giving [method, packed size, where], or None if it's locked) for every file in it."""
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 70000))
        tail = f.read()
        i = tail.rfind(b"PK\x06\x06")
        if i < 0:
            raise ValueError("not the zip64 we know")
        n, size, at = struct.unpack("<QQQ", tail[i + 32:i + 56])
        f.seek(at)
        d = f.read(size)
    p = 0
    for _ in range(n):
        if d[p:p + 4] != b"PK\x01\x02":
            raise ValueError("the list of files isn't as expected")
        nl, el, cl = struct.unpack_from("<HHH", d, p + 28)

        def entry(p=p, nl=nl, el=el):
            ex = d[p + 46 + nl:p + 46 + nl + el]
            if len(ex) > 168 and ex[168]:       # (that byte: it's locked)
                return None
            method, = struct.unpack_from("<H", d, p + 10)
            packed, full = struct.unpack_from("<II", d, p + 20)
            where, = struct.unpack_from("<I", d, p + 42)
            q = 4               # the 64-bit numbers, for those that say 0xffffffff
            if full == 0xFFFFFFFF:
                q += 8
            if packed == 0xFFFFFFFF:
                packed, = struct.unpack_from("<Q", ex, q)
                q += 8
            if where == 0xFFFFFFFF:
                where, = struct.unpack_from("<Q", ex, q)
            return [method, packed, where]
        yield d[p + 46:p + 46 + nl].lower(), entry
        p += 46 + nl + el + cl


def catalogue(path):
    """{model: [method, packed size, where]} for everything people wear in the game's data file. Kept, as the list is 460 MB."""
    st = os.stat(path)
    kept = os.path.join(CACHE, "models.json")
    try:
        with open(kept, encoding="utf-8") as f:
            d = json.load(f)
        if d["of"] == [path, st.st_size, int(st.st_mtime)]:
            return d["models"]
    except (OSError, ValueError, KeyError):
        pass
    out = {}
    for name, entry in entries(path):
        if name.endswith((b".skinm", b".cgfm", b".cgam")) and b"\\human\\" in name and b"\\female" not in name:
            base = name.rsplit(b"\\", 1)[-1].rsplit(b".", 1)[0].decode("ascii", "replace")
            if base not in out and not re.search(r"_lod\d|_prop", base) and (e := entry()):
                out[base] = e
    os.makedirs(CACHE, exist_ok=True)
    new = f"{kept}.{os.getpid()}"       # two outfits can be drawn at once
    with open(new, "w", encoding="utf-8") as f:
        json.dump({"of": [path, st.st_size, int(st.st_mtime)], "models": out}, f)
    os.replace(new, kept)
    return out


def read(path, entry):
    method, packed, where = entry
    with open(path, "rb") as f:
        f.seek(where)
        nl, el = struct.unpack("<HH", f.read(30)[26:30])
        f.seek(where + 30 + nl + el)
        d = f.read(packed)
    return zstd.decompress(d) if method == 100 else d


def words(name):
    """The words in a name, the game's different spellings evened out: cds_legacy_heavyarmor_core_01 -> cds legacy heavy core 01."""
    name = re.sub(r"(light|medium|heavy)armou?r", r"\1", name.lower())
    return [w for w in name.split("_") if w not in ("", "m", "armor", "armour", "combat", "shared")]


def model_for(cls, models):
    """The model an item uses. The variants of one share it, so a name's last numbers go until something fits:
    qrt_utility_heavy_core_01_08_01 -> m_qrt_utility_heavy_core_01. Some are spelt another way: then it's the one from the
    same maker, of the same kind and weight, with most of the same words. None if there isn't one."""
    w = cls.lower().split("_")
    while len(w) > 2:
        for p in ("m_", ""):
            if p + "_".join(w) in models:
                return p + "_".join(w)
        w.pop()
    want = words(cls)
    must = {want[0]} | {x for x in want if x in ("light", "medium", "heavy", "superheavy", "helmet", "core", "arms", "legs", "backpack", "undersuit")}
    first = next((x for x in want if x.isdigit()), None)
    best, score = None, 0
    for m in models:
        have = words(m)
        if must <= set(have) and ("helmet" in must) == ("helmet" in have):
            s = len(set(want) & set(have)) / len(set(want) | set(have)) + (.2 if first and first in have else 0)
            if s > score:
                best, score = m, s
    return best


# ---------- a shape ----------
def shape(d):
    """(points, triangles, which of its materials each triangle is, where each point is on their pictures) from a .skinm, .cgfm or .cgam."""
    if d[:4] != b"#ivo":
        raise ValueError("not a model we know")
    n, at = struct.unpack_from("<II", d, 8)
    off = next(o for t, _, o in (struct.unpack_from("<IIQ", d, at + 16 * i) for i in range(n)) if t == MESH)
    _, nv, ni, parts = struct.unpack_from("<4I", d, off + 4)
    q = d.index(struct.pack("<I", TRIS), off + 160 + 48 * parts)
    wide, = struct.unpack_from("<I", d, q + 4)
    tris = np.frombuffer(d, f"<u{wide}", ni, q + 8).astype(np.int64).reshape(-1, 3)
    after = q + 8 + ni * wide
    mat = np.zeros(len(tris), int)
    for k in range(parts):          # each part: its material, its first index and how many
        m, first, many = struct.unpack_from("<III", d, off + 168 + 48 * k)
        if first % 3 == 0 and first + many <= ni:
            mat[first // 3:(first + many) // 3] = m & 0xFFFF
    p = next(p for p in (d.find(struct.pack("<I", t), after, after + 64) for t in POINTS) if p >= 0)
    step, = struct.unpack_from("<I", d, p + 4)
    raw = np.frombuffer(d, np.uint8, nv * step, p + 8).reshape(nv, step)
    if step == 20:
        pts = raw[:, :12].copy().view("<f4").astype(float)
    elif step == 16:                # shorts, over the box it fills
        lo, hi = (np.array(struct.unpack_from("<3f", d, off + k)) for k in (24, 36))
        pts = raw[:, :6].copy().view("<i2") / 32767 * np.maximum((hi - lo) / 2, 1) + (hi + lo) / 2
    else:
        raise ValueError(f"points of {step} bytes")
    if tris.max() >= nv or not np.isfinite(pts).all() or np.abs(pts).max() > 5:
        raise ValueError("the points don't make sense")
    uv = np.nan_to_num(raw[:, step - 4:].copy().view("<f2").astype(float))
    return pts, tris, mat, uv


def lowered(pts, deg=40):
    """The arms brought down from the pose the game keeps them in, bending at the shoulder."""
    out = pts.copy()
    for side in (-1, 1):
        x, z = pts[:, 0] * side, pts[:, 2]
        dx, dz = x - .19, z - 1.5
        along, off = dx * .87 - dz * .49, np.abs(dx * .49 + dz * .87)
        k = np.clip((along + .05) / .16, 0, 1) * ((off < .24) & (x > .1))
        a = np.radians(deg) * k * k * (3 - 2 * k)
        c, s = np.cos(a), np.sin(a)
        on = k > 0
        out[on, 0] = ((.19 + dx * c + dz * s) * side)[on]
        out[on, 2] = (1.5 - dx * s + dz * c)[on]
    return out


def dress(path, wear):
    """({kind: model}, {kind: a picture for each of its materials}) for {kind: the item's class}. The pictures are left out if they can't be read."""
    models = catalogue(path)
    try:
        import armour_paint
        items, files = armour_paint.lists(path, CACHE, entries, read)
        paint = armour_paint.Paint(files, lambda e: read(path, e))
    except Exception as e:          # the shapes will do without
        print(f"armour colours: {e!r}", file=sys.stderr)
        items = {}
    names, paints = {}, {}
    for kind, cls in wear.items():
        it = items.get(cls.lower())
        own = it and it[0].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
        m = own if own in models else model_for(cls, models)
        if not m:
            continue
        names[kind] = m
        if it:
            try:
                p = paint.of(*it)
                if p:
                    paints[kind] = p
            except Exception as e:
                print(f"armour colours: {cls}: {e!r}", file=sys.stderr)
    return names, paints


def load(path, names, paints=None):
    """[(points, triangles, its colours)] for {kind: model}, dressed and standing up. Its colours: how light each triangle is, or
    (which material each is, where each point is on their pictures, the pictures)."""
    models, out = catalogue(path), []
    back = None
    for kind in KINDS:
        if not names.get(kind):
            continue
        pts, tris, mat, uv = shape(read(path, models[names[kind]]))
        if kind in ("torso", "arms", "helmet") and pts[:, 2].max() < 1.3:       # a couple are kept lying at the feet
            continue
        if kind == "backpack" and pts[:, 2].max() < 1:      # about its own middle and lying flat: stood up against your back
            pts = np.stack([pts[:, 0], -pts[:, 2], pts[:, 1]], 1)
            pts = pts - [(pts[:, 0].min() + pts[:, 0].max()) / 2, np.quantile(pts[:, 1], .97), (pts[:, 2].min() + pts[:, 2].max()) / 2]
            pts = pts + [0, (back if back is not None else -.12) + .05, 1.30]
        elif kind in ("undersuit", "arms", "torso"):
            if kind != "arms":
                mid = (np.abs(pts[:, 0]) < .12) & (np.abs(pts[:, 2] - 1.36) < .12)
                back = float(pts[mid, 1].min()) if mid.any() else back
            pts = lowered(pts)
        if (paints or {}).get(kind):
            out.append((pts, tris, (mat, uv, paints[kind])))
            continue
        # most pieces keep their plates in the first material and their cloth in the next
        out.append((pts, tris, np.full(len(tris), .32) if kind == "undersuit" else np.array([1.0, .42, .60, .75])[np.minimum(mat, 3)] if mat.any() else np.full(len(tris), .8)))
    return out


# ---------- the picture ----------
def colour(light, tris, j, b):
    """The colour at points inside triangles j, b being how near each is to its corners."""
    if not isinstance(light, tuple):
        return light[j][:, None] * np.array([.80, .82, .86])
    mat, uv, pics = light
    at = np.einsum("ij,ijk->ik", b, uv[tris[j]]) % 1
    which, out = np.minimum(mat[j], len(pics) - 1), np.empty((len(j), 3))
    for k in np.unique(which):
        im, m = pics[k], which == k
        h, w = im.shape[:2]
        out[m] = im[(at[m, 1] * h).astype(int) % h, (at[m, 0] * w).astype(int) % w] / 255
    return out


def picture(parts, turn, ss=2):
    """One view of it, W x H, as a hologram."""
    w, h, s = W * ss, H * ss, 206 * ss
    c, n = math.cos(turn), -math.sin(turn)
    near, norm, tone = np.full(w * h, -9e9), np.zeros((w * h, 3)), np.zeros((w * h, 3))
    for pts, tris, light in parts:
        # you face us, so your left (the game's -x) is on our right
        v = np.stack([pts[:, 1] * n - pts[:, 0] * c, pts[:, 2], pts[:, 0] * n + pts[:, 1] * c], 1)
        t = v[tris]
        face = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        vn = np.stack([np.bincount(tris.ravel(), np.repeat(face[:, k], 3), len(pts)) for k in range(3)], 1)
        vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]
        # enough points over each triangle to cover the pixels under it
        flat = np.abs(face[:, 2]) / 2 * s * s
        long = np.sqrt((np.diff(np.concatenate([t, t[:, :1]], 1)[:, :, :2], axis=1) ** 2).sum(2)).max(1) * s
        cnt = np.clip(flat * 9 + long * 2 + 4, 4, 20000).astype(int)
        j = np.repeat(np.arange(len(t)), cnt)
        r = np.random.default_rng(7).random((len(j), 2))
        over = r.sum(1) > 1
        r[over] = 1 - r[over]
        b = np.stack([1 - r.sum(1), r[:, 0], r[:, 1]], 1)
        q = np.einsum("ij,ijk->ik", b, t[j])
        px, py = (w / 2 + q[:, 0] * s).astype(int), (h * .952 - q[:, 1] * s).astype(int)
        g = (px >= 0) & (px < w) & (py >= 0) & (py < h)
        at, z, j, b = (py * w + px)[g], q[g, 2], j[g], b[g]
        o = np.argsort(z, kind="stable")
        top = np.full(w * h, -1)
        top[at[o]] = o
        m = np.flatnonzero(top >= 0)
        m = m[z[top[m]] > near[m]]
        k = top[m]
        near[m], tone[m] = z[k], colour(light, tris, j[k], b[k])
        norm[m] = np.einsum("ij,ijk->ik", b[k], vn[tris[j[k]]])
    near, norm, tone = near.reshape(h, w), norm.reshape(h, w, 3), tone.reshape(h, w, 3)
    # a pixel the points missed, with all its neighbours well in front of it, takes the nearest of them
    for _ in range(2):
        about = [(d, ax) for ax in (0, 1) for d in (1, -1)]
        zs = np.stack([np.roll(near, d, ax) for d, ax in about])
        hole = np.sort(zs, 0)[1] > near + .015
        pick = np.argsort(zs, 0)[2]
        for i, (d, ax) in enumerate(about):
            m = hole & (pick == i)
            norm[m], tone[m] = np.roll(norm, d, ax)[m], np.roll(tone, d, ax)[m]
        near = np.where(hole, np.take_along_axis(zs, pick[None], 0)[0], near)
    on = near > -9e8
    norm = norm / np.maximum(np.linalg.norm(norm, axis=2), 1e-9)[..., None]
    norm *= np.where(norm[..., 2:] < 0, -1, 1)              # both sides of a sheet
    key, fill = (np.clip(norm @ (np.array(d) / np.linalg.norm(d)), 0, 1) for d in ((-.45, .75, .6), (.8, .1, .35)))
    rim = (1 - np.clip(norm[..., 2], 0, 1)) ** 2.4
    # lines where a plate ends or the surface bends
    line = np.zeros((h, w))
    z = np.where(on, near, -9)
    for ax in (0, 1):
        for d in (1, -1):
            step = z - np.roll(z, d, ax)
            line = np.maximum(line, np.clip((step - .012) / .03, 0, 1))
            line = np.maximum(line, np.clip((.80 - (norm * np.roll(norm, d, ax)).sum(2)) / .7, 0, 1) * .45 * on)
    spec = np.clip(norm @ np.array([-.25, .45, .86]), 0, 1) ** 24
    rgb = np.clip(tone, 0, 1) ** .8 * (.22 + 1.25 * key ** 1.2 + .45 * fill)[..., None] + (spec * .16)[..., None]     # a little lighter than life: the page is dark
    rgb = rgb + (rim * .28 + line * .3)[..., None] * np.array(EDGE)
    rgb *= (.90 + .10 * np.cos(np.arange(h) / ss * 2 * np.pi / 3))[:, None, None]           # the projector's lines
    a = np.where(on, .93, 0)
    im = Image.fromarray((np.dstack([np.clip(rgb, 0, 1) ** .85, a]) * 255).astype(np.uint8), "RGBA")
    return im.convert("RGBa").resize((W, H), Image.LANCZOS).convert("RGBA")       # by way of RGBa, so its edges don't go dark


def draw(path, wear, out, share=None):
    """The whole turn, side by side in one file, and beside it a .json of what it's made of. Run in a program of its own.
    share: the views for one helper to do; its out is where the first one left the pieces."""
    os.nice(19)
    turn = [math.radians(SWAY * (2 * i / (FRAMES - 1) - 1)) for i in range(FRAMES)]
    if share is not None:
        with open(os.path.join(out, "parts.pickle"), "rb") as f:        # our own, just made
            parts = pickle.load(f)
        for i in map(int, share.split(",")):
            picture(parts, turn[i]).save(os.path.join(out, f"{i}.png"))
        return
    wear = json.loads(wear)
    names, paints = dress(path, wear)
    if not names:
        raise ValueError("none of it has a model")
    parts = load(path, names, paints)
    n = max(1, min(8, (os.cpu_count() or 2) // 4))
    with tempfile.TemporaryDirectory(prefix="vq-armour-") as tmp:
        with open(os.path.join(tmp, "parts.pickle"), "wb") as f:
            pickle.dump(parts, f)
        run = [_start(path, "", tmp, ",".join(map(str, range(k, FRAMES, n)))) for k in range(n)]
        try:
            if any([p.wait(timeout=300) for p in run]):
                raise RuntimeError("a view couldn't be drawn")
        finally:
            for p in run:
                if p.poll() is None:
                    p.kill()
        strip = Image.new("RGBA", (W * FRAMES, H))
        for i in range(FRAMES):
            with Image.open(os.path.join(tmp, f"{i}.png")) as im:
                strip.paste(im, (W * i, 0))
    with open(out[:-5] + ".json", "w", encoding="utf-8") as f:
        json.dump({"missing": [k for k in wear if k not in names], "models": names, "coloured": sorted(paints)}, f)
    strip.save(out + ".new", "WEBP", quality=86, method=4)
    os.replace(out + ".new", out)


def _start(*a):
    a = [x if isinstance(x, str) else json.dumps(x) for x in a]
    code = "import sys; sys.path[:0] = [sys.argv[1]]; import armour; armour.draw(*sys.argv[2:])"
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    return subprocess.Popen([sys.executable, "-c", code, os.path.dirname(os.path.abspath(__file__)), *a], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


# ---------- for the page ----------
def file(key):
    return os.path.join(CACHE, key + ".webp") if re.fullmatch(r"[0-9a-f]{16}", key) else None


def _make(path, wear, key):
    try:
        p = _start(path, wear, file(key))
        err = p.communicate(timeout=400)[1]
        if err and not p.returncode:
            print(err.decode(errors="replace").strip(), file=sys.stderr)
        if p.returncode:
            raise RuntimeError(err.decode(errors="replace").strip().splitlines()[-1:])
        old = sorted((f for f in os.listdir(CACHE) if f.endswith(".webp")), key=lambda f: os.path.getmtime(os.path.join(CACHE, f)))[:-KEEP]
        for f in old:
            for e in (".webp", ".json"):
                try:
                    os.remove(os.path.join(CACHE, f[:-5] + e))
                except OSError:
                    pass
    except Exception as e:          # a game update can change how they're stored: the app's own figure shows
        print(f"armour: {e}", file=sys.stderr)
        _failed[key] = time.time()
    finally:
        with _lock:
            _busy.discard(key)


def ready(wear):
    """The key of the picture for {kind: the item's class} once it's drawn, "" while it's being made, None if it can't be."""
    if np is None or zstd is None or not wear:
        return None
    path = p4k()
    if not path:
        return None
    key = hashlib.sha1(json.dumps([STYLE, int(os.path.getmtime(path)), sorted(wear.items())]).encode()).hexdigest()[:16]
    if os.path.isfile(file(key)):
        return key
    if time.time() - _failed.get(key, 0) < 3600:
        return None
    with _lock:
        if key not in _busy:
            _busy.add(key)
            threading.Thread(target=_make, args=(path, wear, key), daemon=True, name="armour").start()
    return ""
