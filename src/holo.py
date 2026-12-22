"""The ship you're in, from its real 3D model: a glowing see-through wireframe for the data screen, like the
game's own shield display (Wire), and a lit, solid hull for the hangar's cards (render).

Ship data and models come from FleetYards' public API (api.fleetyards.net): the model list is fetched
once a week, and each ship's hologram model (a small glTF file) once, all cached in
~/.cache/sc-datascreen. The models are CIG's ships, shared by FleetYards for fan use: they're kept
on this PC only, never in the repo.

The models are Draco-compressed, so decoding them needs DracoPy (`pip install DracoPy`). Without it,
the ship's top-view picture is used instead (needs only Pillow); without Pillow, the screen falls back
to its plain drawing. Everything happens on a worker thread; the screen just asks `frames()` each tick.
"""
import json, math, os, queue, re, struct, threading, time, urllib.request

try:
    from PIL import Image, ImageFilter
except ImportError:          # no Pillow: no holograms
    Image = ImageFilter = None
try:
    import numpy as np
except ImportError:          # no numpy: only pictures made before (the cache), no new ones
    np = None
try:
    import DracoPy
except ImportError:
    DracoPy = None

API = "https://api.fleetyards.net/v1/models?perPage=240&page={}"
CACHE = os.path.expanduser("~/.cache/sc-datascreen")   # kept from the old app: its models and pictures are reused
INDEX = os.path.join(CACHE, "fleetyards3.json")
INDEX_AGE = 7 * 86400
INDEX_MISS_AGE = 86400     # a ship you own isn't in it: look for a newer list after a day
UA = {"User-Agent": "verse-quartermaster (cockpit data screen)"}
MAKER_CODES = {"anvl": "anvil", "aegs": "aegis", "orig": "origin", "drak": "drake", "crus": "crusader", "argo": "argo",
               "cnou": "consolidated", "espr": "esperia", "gama": "gatac", "krig": "kruger", "mrai": "mirai",
               "banu": "banu", "xian": "aopoa", "xnaa": "aopoa", "tmbl": "tumbril", "grin": "greycat", "rsi": "roberts",
               "misc": "musashi", "vncl": "vanduul"}
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5"}
FRAMES = 24          # one sway, there and back
FULL_MODEL_MAX = 8_000_000   # use FleetYards' full model up to this size (bytes), else its lite one
STYLE_VERSION = 8    # bump when the look changes, so saved frames are made again
SWAY_DEG = 22        # how far it swings each way (0: still)
SWAY_SECONDS = 12    # one full swing, there and back
PITCH_DEG = 52       # how far above the ship we look from (90: straight down)
WIRE_PITCH_DEG = 33  # the same for the wireframe: as the shields round it are seen (Screen.SEEN)
WIRE_VERSION = 1     # bump when the wireframe's look changes


def _get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def _low_priority():
    """Lowest priority for the calling thread only: drawing a ship can take half a minute, and the game comes first."""
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)
    except Exception:       # it still draws, just at normal priority
        pass


def _g(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def tokens(s):
    s = re.sub(r"_\d{6,}$", "", s or "").lower().replace("-", "")
    words = [ROMAN.get(w, w) for w in re.split(r"[^a-z0-9]+", s) if w]
    words = [MAKER_CODES.get(w, w) for w in words]
    return {t for w in words for t in re.findall(r"[a-z]+|\d+", w)}


_ships = None
_ships_lock = threading.Lock()


def shared():
    """The one Ships the data screen and the hangar both use; None without Pillow."""
    global _ships
    with _ships_lock:
        if _ships is None and Image is not None:
            _ships = Ships()
        return _ships


class Ships:
    """FleetYards' ship list (slimmed) and the hologram frames, made on demand."""

    def __init__(self):
        self.index = []
        self.error = None
        self._jobs = {}        # key -> frames list, or None while working, or "failed"
        self._stills = {}      # file -> True while it's queued, or when it failed
        self._queue = queue.Queue()
        self._newer = None     # newer_list's thread; False if there was no need
        self._lock = threading.Lock()
        os.makedirs(os.path.join(CACHE, "models"), exist_ok=True)
        os.makedirs(os.path.join(CACHE, "frames"), exist_ok=True)
        threading.Thread(target=self._load_index, daemon=True).start()

    # ---------- the ship list ----------
    def _load_index(self, max_age=INDEX_AGE):
        try:
            if os.path.exists(INDEX):
                self.index = json.load(open(INDEX, encoding="utf-8"))
            if not self.index or time.time() - os.path.getmtime(INDEX) > max_age:
                slim, page = [], 1
                while True:
                    d = json.loads(_get(API.format(page)))
                    for m in d["items"]:
                        slim.append({
                            "id": (m.get("scIdentifier") or "").lower(), "name": m.get("name"),
                            "maker": _g(m, "manufacturer", "name") or "", "maker_code": _g(m, "manufacturer", "code") or "",
                            "focus": ", ".join(m.get("fociLabels") or []) or m.get("classificationLabel") or "",
                            "size": m.get("sizeLabel") or _g(m, "metrics", "sizeLabel") or "",
                            "length": _g(m, "metrics", "length"), "beam": _g(m, "metrics", "beam"),
                            "height": _g(m, "metrics", "height"),
                            "scm": _g(m, "speeds", "scmSpeed"), "boost": _g(m, "speeds", "scmSpeedBoosted"),
                            "max": _g(m, "speeds", "maxSpeed"),
                            # the full model where it isn't huge (sharper panel lines), else the lite one
                            "holo": (_g(m, "media", "holo", "url")
                                     if (_g(m, "media", "holo", "size") or 1e12) <= FULL_MODEL_MAX or not _g(m, "media", "holoLite", "url")
                                     else _g(m, "media", "holoLite", "url")) or m.get("holo"),
                            "top": _g(m, "media", "topView", "smallUrl"),
                            "color": _g(m, "media", "angledViewColored", "mediumUrl"),
                        })
                    if page >= (_g(d, "meta", "pagination", "totalPages") or 1):
                        break
                    page += 1
                if slim:
                    self.index = slim
                    with open(INDEX, "w", encoding="utf-8") as f:
                        json.dump(slim, f)
        except Exception as e:          # offline: keep whatever we had
            self.error = repr(e)

    def newer_list(self):
        """Look for a newer ship list, for a ship that isn't in this one: True while it's being fetched.
        Asked once a run, and only if the list is over a day old."""
        with self._lock:
            if self._newer is None:
                try:
                    old = time.time() - os.path.getmtime(INDEX) > INDEX_MISS_AGE
                except OSError:
                    old = False         # none saved: the first download is on its way, or failed
                self._newer = threading.Thread(target=self._load_index, args=(INDEX_MISS_AGE,), daemon=True) if old else False
                if self._newer:
                    self._newer.start()
            return bool(self._newer) and self._newer.is_alive()

    def find(self, *names):
        """The best match for the game's class name (ANVL_Hornet_F7C_Mk2_123) or a display name."""
        if not self.index:
            return None
        for n in names:
            if not n:
                continue
            key = re.sub(r"_\d{6,}$", "", n).lower()
            for m in self.index:
                if m["id"] and m["id"] == key:
                    return m
        best, score = None, 0.0
        for n in names:
            q = tokens(n)
            if not q:
                continue
            for m in self.index:
                c = tokens(m["name"]) | tokens(m["maker"]) | tokens(m["id"])
                s = len(q & c) / len(q | c)
                if s > score:
                    best, score = m, s
        return best if score >= 0.4 else None

    def exact(self, *names):
        """The ship with one of these names or Fleetyards slugs, and no other: a ship it doesn't have is None."""
        def plain(s):
            return re.sub(r"[^a-z0-9]", "", (s or "").lower())
        for n in filter(None, map(plain, names)):
            for m in self.index:
                if n in (plain(m["name"]), plain(m["id"])):
                    return m
        return None

    # ---------- one still picture (the hangar's cards) ----------
    def still(self, ship, accent, size):
        """The PNG file of the ship in its own colours, or of one hologram frame if there's no such picture;
        None while it's being made, False if it can't be. One ship at a time: a big model takes a lot of memory."""
        if not ship:
            return False
        path = os.path.join(CACHE, "frames", "{}{}_{}_{}_{}x{}.png".format(
            "color" if ship.get("color") else "still", STYLE_VERSION,
            re.sub(r"\W", "_", ship["id"] or ship["name"]), accent.lstrip("#"), *size))
        if os.path.exists(path):
            return path
        with self._lock:
            was = self._stills.get(path)
            if was is True:
                return None
            if was and time.time() - was < 120:      # failed: try again after 2 minutes
                return False
            self._stills[path] = True
            self._queue.put((path, ship, accent, size))
            if not getattr(self, "_drawing", False):
                self._drawing = True
                threading.Thread(target=self._draw_stills, daemon=True, name="hangar-holograms").start()
        return None

    def _draw_stills(self):
        _low_priority()
        while True:
            path, ship, accent, size = self._queue.get()
            try:
                if ship.get("color"):
                    im = in_color(self._file(ship, "color", ".webp"), size, accent)
                elif DracoPy and np is not None and ship.get("holo"):
                    im = render(self._model(ship), *sway(0), size, accent)
                elif np is not None and ship.get("top"):
                    im = top_view(self._file(ship, "top", ".webp"), size, accent)
                else:
                    raise ValueError("no picture")
                im.save(path + ".tmp", "PNG")
                os.replace(path + ".tmp", path)
                self._stills.pop(path, None)
            except Exception as e:
                self.error = repr(e)
                self._stills[path] = time.time()

    # ---------- hologram frames ----------
    def frames(self, ship, accent, size):
        """PIL RGBA frames for this ship in this colour and size, or None while they're being made
        (or if they can't be). Cheap to call every tick."""
        if Image is None or not ship:
            return None
        key = (ship["id"] or ship["name"], accent, size)
        with self._lock:
            if key in self._jobs:
                f = self._jobs[key]
                if isinstance(f, list):
                    return f
                if not (isinstance(f, tuple) and time.time() - f[1] > 120):   # failed: try again after 2 minutes
                    return None
            self._jobs[key] = None
        threading.Thread(target=self._make, args=(key, ship, accent, size), daemon=True).start()
        return None

    def _make(self, key, ship, accent, size):
        try:
            _low_priority()
            # made before? one strip of frames per ship, colour and size
            strip = os.path.join(CACHE, "frames", "wire{}_{}_{}_{}x{}.png".format(WIRE_VERSION,
                re.sub(r"\W", "_", ship["id"] or ship["name"]), accent.lstrip("#"), *size))
            if os.path.exists(strip):
                im = Image.open(strip)
                im.load()
                n = im.width // size[0]
                self._jobs[key] = [im.crop((i * size[0], 0, (i + 1) * size[0], size[1])) for i in range(n)]
                return
            frames = None
            if DracoPy and np is not None and ship.get("holo"):
                parts = self._model(ship)
                if parts:
                    # the first frame is shown as soon as it's drawn; the swing follows when every frame is done
                    wire = Wire(parts, size)
                    del parts
                    frames = [wire.frame(sway(0)[0], accent)]
                    if SWAY_DEG:
                        self._jobs[key] = list(frames)
                        frames += [wire.frame(sway(i)[0], accent) for i in range(1, FRAMES)]
            if frames is None and np is not None and ship.get("top"):
                frames = [top_view(self._file(ship, "top", ".webp"), size, accent)]
            if frames:
                out = Image.new("RGBA", (size[0] * len(frames), size[1]))
                for i, f in enumerate(frames):
                    out.paste(f, (i * size[0], 0))
                out.save(strip)
            self._jobs[key] = frames or ("failed", time.time())
        except Exception as e:
            self.error = repr(e)
            self._jobs[key] = ("failed", time.time())

    def _file(self, ship, kind, ext):
        p = os.path.join(CACHE, "models", re.sub(r"\W", "_", ship["id"] or ship["name"]) + "_" + kind + ext)
        if not os.path.exists(p):
            data = _get(ship[kind])
            with open(p, "wb") as f:
                f.write(data)
        return p

    def _model(self, ship):
        return load_glb(self._file(ship, "holo", "_" + (ship["holo"] or "").rstrip("/").rsplit("/", 1)[-1].split(".")[0] + ".glb"))


# ---------- glTF + Draco ----------
def load_glb(path):
    """[(points Nx3, normals Nx3, faces Mx3, is_glass)] from a Draco-compressed .glb (node transforms are identity
    in FleetYards' models, so they're not applied)."""
    b = open(path, "rb").read()
    jl = struct.unpack_from("<I", b, 12)[0]
    gj = json.loads(b[20:20 + jl])
    binb = b[20 + jl + 8:]
    out = []
    for mesh in gj["meshes"]:
        glass = "window" in (mesh.get("name") or "").lower() or "glass" in (mesh.get("name") or "").lower()
        for pr in mesh["primitives"]:
            ext = _g(pr, "extensions", "KHR_draco_mesh_compression")
            if not ext:
                continue
            bv = gj["bufferViews"][ext["bufferView"]]
            o = bv.get("byteOffset", 0)
            m = DracoPy.decode(binb[o:o + bv["byteLength"]])
            p, f = np.asarray(m.points, np.float32).reshape(-1, 3), np.asarray(m.faces).reshape(-1, 3)
            n = getattr(m, "normals", None)
            n = None if n is None else np.asarray(n, np.float32).reshape(-1, 3)
            if n is None or len(n) != len(p):       # none in the model: average the faces around each point
                fn, n = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]]), np.zeros_like(p)
                for k in range(3):
                    np.add.at(n, f[:, k], fn)
            out.append((p, n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-9), f, glass))
    return out


def sway(i):
    """(yaw, pitch) for frame i: nose up, seen from above and behind, drifting a few degrees side to
    side, slowly, like the cockpit's shield display (it barely moves)."""
    import math
    t = 2 * math.pi * i / FRAMES
    # FleetYards' models have the nose at -z and the top at +y, and our y runs down the screen: the half turn
    # in pitch puts the nose up the screen and the ship's top towards us (without it we'd see its belly)
    return math.radians(SWAY_DEG * math.sin(t)), math.pi + math.radians(PITCH_DEG)


def _hex(c):
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def _rot(yaw, pitch):
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    return (np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
            @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32))


def _box(a, r):
    """a averaged over a (2r+1)-pixel square around each pixel."""
    for ax in (0, 1):
        c = np.cumsum(np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in (0, 1)], mode="edge"), ax, dtype=np.float64)
        n = c.shape[ax]
        a = (np.take(c, range(2 * r + 1, n), ax) - np.take(c, range(n - 2 * r - 1), ax)) / (2 * r + 1)
    return a


def _surface(parts, Wd, Ht, yaw, pitch):
    """What's nearest at each pixel: (depth, in pixels and inf where there's no ship; normal; is it glass).
    Every triangle is covered with points closer together than a pixel, and the nearest point wins."""
    R = _rot(yaw, pitch)
    c = (np.min([p.min(0) for p, *_ in parts], 0) + np.max([p.max(0) for p, *_ in parts], 0)) / 2
    Vs = [(p - c) @ R.T for p, *_ in parts]
    lo, hi = np.min([v.min(0) for v in Vs], 0), np.max([v.max(0) for v in Vs], 0)
    span, mid = max((hi[0] - lo[0]) / (Wd * 0.90), (hi[1] - lo[1]) / (Ht * 0.92)), (lo + hi) / 2
    Z, Nm, G = np.full(Wd * Ht, np.inf, np.float32), np.zeros((Wd * Ht, 3), np.float32), np.zeros(Wd * Ht, bool)
    for (_, n, F, glass), V in zip(parts, Vs):
        S = np.stack([(V[:, 0] - mid[0]) / span + Wd / 2, (V[:, 1] - mid[1]) / span + Ht / 2, V[:, 2] / span], 1).astype(np.float32)
        n = n @ R.T
        T = S[F][:, :, :2]
        longest = np.abs(T - np.roll(T, 1, 1)).max((1, 2))
        # points along a side: 1 (just the middle) for a triangle under a pixel, else the next power of 2
        K = np.where(longest <= 0.7, 1, np.minimum(2 ** np.ceil(np.log2(np.maximum(longest * 1.5, 1.01))), 1024)).astype(int)
        for k in np.unique(K):
            i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1))
            ok = i + j <= k
            bc = (np.stack([i[ok], j[ok], k - i[ok] - j[ok]], 1) / k if k > 1 else np.full((1, 3), 1 / 3)).astype(np.float32)
            ids = np.flatnonzero(K == k)
            step = max(1, 2_000_000 // len(bc))
            for q in range(0, len(ids), step):
                f = F[ids[q:q + step]]
                pts = np.einsum("sb,tbc->tsc", bc, S[f]).reshape(-1, 3)
                x, y = pts[:, 0].astype(np.int64), pts[:, 1].astype(np.int64)
                at = np.where((x >= 0) & (x < Wd) & (y >= 0) & (y < Ht), y * Wd + x, -1)
                w = np.flatnonzero((at >= 0) & (pts[:, 2] < Z[at]))
                w = w[np.argsort(-pts[w, 2], kind="stable")]       # far first: the nearest is written last
                Z[at[w]] = pts[w, 2]
                Nm[at[w]] = np.einsum("wb,wbc->wc", bc[w % len(bc)], n[f[w // len(bc)]])
                G[at[w]] = glass
    return Z.reshape(Ht, Wd), Nm.reshape(Ht, Wd, 3), G.reshape(Ht, Wd)


def render(parts, yaw, pitch, size, accent, ss=4):
    """One picture of the ship, drawn at 4x and scaled down."""
    Z, N, glass = _surface(parts, size[0] * ss, size[1] * ss, yaw, pitch)
    M = np.isfinite(Z)
    z, m = np.where(M, Z, 0).astype(np.float64), M.astype(np.float64)
    N = N / (np.linalg.norm(N, axis=2, keepdims=True) + 1e-9)
    N = np.where(N[..., 2:] > 0, -N, N)          # towards us, whichever way the panel was modelled
    # shadow in the gaps: how far each pixel lies behind what's around it, near and wide
    ao = np.zeros_like(z)
    for r, k in ((2 * ss, 1.0), (6 * ss, 0.8), (16 * ss, 0.5)):
        around = _box(z * m, r) / np.maximum(_box(m, r), 1e-6)
        ao += k * np.clip((z - around) / (r * 1.1), 0, 1)
    ao = np.clip(1 - ao * 0.75, 0.12, 1)

    def unit(*v):
        return np.array(v) / np.linalg.norm(v)
    key, fill = unit(-0.55, -0.6, -0.6), unit(0.8, 0.25, -0.5)      # above left, and a weak one from the right
    lit = np.clip(N @ key, 0, 1)
    shine = np.clip(N @ unit(*(key + [0, 0, -1])), 0, 1) ** 36
    rim = (1 - np.abs(N[..., 2])) ** 3
    v = np.clip((0.10 + 0.72 * lit + 0.16 * np.clip(N @ fill, 0, 1)) * ao + 0.22 * rim * ao, 0, 1)
    # panel edges: a step in depth or a sharp fold between neighbouring pixels
    step, fold = np.zeros_like(z), np.zeros_like(z)
    for ax in (0, 1):
        both = np.roll(M, 1, ax) & M
        step = np.maximum(step, np.where(both, np.abs(z - np.roll(z, 1, ax)), 0))
        fold = np.maximum(fold, np.where(both, 1 - (N * np.roll(N, 1, ax)).sum(2), 0))
    edge = np.clip((step - 3 * ss) / (8 * ss), 0, 1) * 0.5 + np.clip((fold - 0.12) * 1.2, 0, 1) * 0.35
    outline = M & ~(np.roll(M, ss, 0) & np.roll(M, -ss, 0) & np.roll(M, ss, 1) & np.roll(M, -ss, 1))
    a = _hex(accent).astype(np.float64)
    v, lit, shine, rim, edge = (x[..., None] for x in (v, lit, shine, rim, edge))
    rgb = np.array([0.80, 0.84, 0.90]) * v + shine * 0.5 + (rim + edge) * 0.35 * a
    canopy = np.array([0.10, 0.55, 0.75]) * (0.35 + 0.9 * lit) + shine * 0.9 + rim * 0.5
    rgb = np.where(glass[..., None], canopy, rgb)
    rgb = np.clip(np.where(outline[..., None], np.maximum(rgb, a * 0.85), rgb), 0, 1) * m[..., None]

    def down(x):      # to screen size (box average: anti-aliasing)
        return x.reshape(size[1], ss, size[0], ss, -1).mean((1, 3))
    alpha = down(m)
    rgb = np.clip(down(rgb) / np.maximum(alpha, 1e-6), 0, 1)
    im = Image.fromarray((np.dstack([rgb, alpha]) * 255).astype(np.uint8), "RGBA").filter(ImageFilter.UnsharpMask(0.8, 60, 0))
    glow = Image.new("RGBA", size, accent)        # a soft glow in the screen's colour behind it
    glow.putalpha(im.getchannel("A").filter(ImageFilter.GaussianBlur(5)).point(lambda x: int(x * 0.22)))
    glow.alpha_composite(im)
    return glow


class Wire:
    """The ship as the game's own shield display draws it: a see-through glowing wireframe. Every panel edge is a
    line, near and far alike, over a faint glass skin. The model is turned into points once; a frame only turns
    them and adds up the light, so a whole swing takes little longer than one picture."""
    SS = 3
    MOST = 2_500_000        # points, at most, for the lines and for the skin

    def __init__(self, parts, size):
        self.size, rnd = size, np.random.default_rng(1)
        c = (np.min([p.min(0) for p, *_ in parts], 0) + np.max([p.max(0) for p, *_ in parts], 0)) / 2
        self.corners = np.concatenate([p[::max(1, len(p) // 20000)] - c for p, *_ in parts])
        T = np.concatenate([(p - c)[f] for p, _, f, _ in parts]).astype(np.float32)         # triangles, x 3 corners
        fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        area = np.linalg.norm(fn, axis=1)
        T, fn, area = T[area > 1e-10], fn[area > 1e-10], area[area > 1e-10]
        fn /= area[:, None]
        px = np.ptp(self.corners, 0).max() / (max(size) * self.SS * 0.9)        # about one pixel, in the model's units
        # the edges worth a line: open ones, and folds between two panels
        near = np.round(T.reshape(-1, 3) / (px * 0.05)).astype(np.int64)
        _, ids = np.unique(near, axis=0, return_inverse=True)
        ids = ids.reshape(-1, 3)
        e = np.sort(np.concatenate([ids[:, [0, 1]], ids[:, [1, 2]], ids[:, [2, 0]]]), 1)
        ends = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
        face = np.tile(np.arange(len(T)), 3)
        k = e[:, 0] * (ids.max() + 1) + e[:, 1]
        o = np.argsort(k, kind="stable")
        k, ends, face = k[o], ends[o], face[o]
        first = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
        many = np.diff(np.r_[first, len(k)])
        fold = np.where(many > 1, 1 - (fn[face[first]] * fn[face[np.minimum(first + 1, len(k) - 1)]]).sum(1), 1.0)
        keep = fold > 0.06      # sharper than about 20 degrees
        a, b, w = ends[first[keep], 0], ends[first[keep], 1], np.clip(fold[keep] * 1.6, 0.25, 1)
        n = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / (px * 0.7))).astype(np.int64)
        if n.sum() > self.MOST:
            n = np.maximum(1, n * self.MOST // n.sum())
        i = np.repeat(np.arange(len(n)), n)
        t = ((np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[i])[:, None].astype(np.float32)
        self.line, self.line_w = a[i] + (b - a)[i] * t, w[i].astype(np.float32)
        # the skin: points spread evenly over it, brightest where it's seen edge on
        m = int(min(self.MOST, max(200_000, area.sum() / 2 / px ** 2 * 1.5)))
        i = np.minimum(np.searchsorted(np.cumsum(area) / area.sum(), rnd.random(m)), len(area) - 1)
        u, v = rnd.random((2, m, 1), dtype=np.float32)
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        self.skin, self.skin_n = T[i, 0] + (T[i, 1] - T[i, 0]) * u + (T[i, 2] - T[i, 0]) * v, fn[i].astype(np.float32)
        self.expose = None

    def frame(self, yaw, accent):
        ss, (w, h) = self.SS, self.size
        W, H, R = w * ss, h * ss, _rot(yaw, math.pi + math.radians(WIRE_PITCH_DEG)).T
        q = self.corners @ R
        lo, hi = q.min(0), q.max(0)
        span, mid = max((hi[0] - lo[0]) / (W * 0.90), (hi[1] - lo[1]) / (H * 0.92)), (lo + hi) / 2

        def light(pts, much):
            v = pts @ R
            x, y = ((v[:, 0] - mid[0]) / span + W / 2).astype(np.int64), ((v[:, 1] - mid[1]) / span + H / 2).astype(np.int64)
            ok = (x >= 0) & (x < W) & (y >= 0) & (y < H)
            far = (v[:, 2] - lo[2]) / (hi[2] - lo[2] + 1e-9)
            sums = np.bincount(y[ok] * W + x[ok], (much * (1 - 0.55 * far))[ok], W * H).reshape(H, W)
            return sums.reshape(h, ss, w, ss).mean((1, 3))
        lines = light(self.line, self.line_w)
        skin = light(self.skin, (1 - np.abs(self.skin_n @ R[:, 2])) ** 2 + 0.12)
        if self.expose is None:         # as bright for a big, detailed ship as for a small one, and steady over the swing
            self.expose = [1 / max(1e-6, np.percentile(x[x > 0], p)) if (x > 0).any() else 1 for x, p in ((lines, 88), (skin, 90))]
        v = 1 - np.exp(-(1.5 * lines * self.expose[0] + 0.38 * skin * self.expose[1]))
        a = _hex(accent).astype(np.float64)
        rgb = a + (1 - a) * np.clip(v * 1.5, 0, 1)[..., None]          # white where it's brightest
        im = Image.fromarray((np.dstack([rgb, np.clip(v * 1.08, 0, 1)]) * 255).astype(np.uint8), "RGBA")
        glow = Image.new("RGBA", self.size, accent)
        glow.putalpha(im.getchannel("A").filter(ImageFilter.GaussianBlur(4)).point(lambda x: int(x * 0.3)))
        glow.alpha_composite(im)
        return glow


def in_color(path, size, accent):
    """FleetYards' picture of the ship in its own paint, from above and in front: lifted a little, as most
    are dark grey, with a soft glow in the accent colour behind it."""
    im = Image.open(path).convert("RGBA")
    im = im.crop(im.getchannel("A").getbbox())
    im.thumbnail((int(size[0] * 0.92), int(size[1] * 0.92)), Image.LANCZOS)
    r, g, b, a = im.split()
    lift = [round(255 * (x / 255) ** 0.72) for x in range(256)]
    im = Image.merge("RGBA", (r.point(lift), g.point(lift), b.point(lift), a))
    pic = Image.new("RGBA", size, (0, 0, 0, 0))
    pic.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    out = Image.new("RGBA", size, accent)
    out.putalpha(pic.getchannel("A").filter(ImageFilter.GaussianBlur(size[1] / 40)).point(lambda x: int(x * 0.3)))
    out.alpha_composite(pic)
    return out


def top_view(path, size, accent):
    """The flat top-view picture as a hologram (used when DracoPy isn't installed)."""
    im = Image.open(path).convert("RGBA").rotate(-90, expand=True)   # nose left -> nose up
    im.thumbnail((int(size[0] * 0.8), int(size[1] * 0.86)), Image.LANCZOS)
    L = np.asarray(im.convert("L"), np.float32) / 255
    A = np.asarray(im.getchannel("A"), np.float32) / 255
    e = np.asarray(im.convert("L").filter(ImageFilter.FIND_EDGES), np.float32) / 255
    v = np.clip(L * 0.35 + e * 2.2, 0, 1)
    a = _hex(accent)
    rgb = v[..., None] * a + (v[..., None] ** 3) * (1 - a) * 0.8
    alpha = np.clip(A * (0.25 + v), 0, 1)
    alpha[::3] *= 0.6
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    pic = Image.fromarray((np.dstack([np.clip(rgb, 0, 1), alpha]) * 255).astype(np.uint8), "RGBA")
    out.alpha_composite(pic, ((size[0] - pic.width) // 2, (size[1] - pic.height) // 2))
    return out
