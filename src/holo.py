"""The ship you're in: its real 3D model as a lit, solid hull (smooth surfaces, shadows in the gaps, crisp
panel edges, blue canopy), outlined and lit from the side in the screen's colour.

Ship data and models come from FleetYards' public API (api.fleetyards.net): the model list is fetched
once a week, and each ship's hologram model (a small glTF file) once, all cached in
~/.cache/sc-datascreen. The models are CIG's ships, shared by FleetYards for fan use: they're kept
on this PC only, never in the repo.

The models are Draco-compressed, so decoding them needs DracoPy (parts.py fetches it). Without it,
the ship's top-view picture is used instead (needs only Pillow); without Pillow, the screen falls back
to its plain drawing. Everything happens on a worker thread; the screen just asks `frames()` each tick.
"""
import json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, urllib.request

try:
    from PIL import Image, ImageFilter
except ImportError:          # no Pillow: no holograms
    Image = ImageFilter = None
try:
    import numpy as np
except ImportError:          # no numpy: only pictures made before (the cache), no new ones
    np = None
import parts

DracoPy = parts.draco()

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
FRAMES = 25          # from banked all the way left to all the way right: the page shows the one that fits the turn
FULL_MODEL_MAX = 8_000_000   # use FleetYards' full model up to this size (bytes), else its lite one
STYLE_VERSION = 8    # bump when the look changes, so saved frames are made again
BANK_DEG = 36        # how far it banks each way (flight.Motion's limit)
TILT_VERSION = 2     # the same for the data screen's hologram alone
PITCH_DEG = 52       # how far above the ship we look from (90: straight down)
LOW_DEG = 22         # the same for the hologram: low, from behind, as if it stood on the desk


def _get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def _put(path, write):
    """Make a file with write(path), whole or not at all: one cut short would be found, and used, ever after."""
    part = f"{path}.{os.getpid()}-{threading.get_native_id()}.tmp"
    try:
        write(part)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def _whole(path):
    """Whether a downloaded model (.glb) or picture (.webp) is as long as it says it is."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
        size = os.path.getsize(path)
    except OSError:
        return False
    if head[:4] == b"glTF":
        return len(head) == 12 and struct.unpack("<I", head[8:])[0] <= size
    if head[:4] == b"RIFF":
        return len(head) == 12 and struct.unpack("<I", head[4:8])[0] + 8 <= size
    return size > 0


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
                try:
                    with open(INDEX, encoding="utf-8") as f:
                        self.index = json.load(f)
                except ValueError:      # cut short: fetched again
                    self.index = []
            old = self.index and "extended" not in self.index[0]       # saved before it had the opened-out models
            if not self.index or old or time.time() - os.path.getmtime(INDEX) > max_age:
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
                            # opened out: a Hull C with its cargo spindles extended, a Prospector with its arms out
                            "extended": _g(m, "media", "extendedHoloLite", "url") or _g(m, "media", "extendedHolo", "url"),
                            "top": _g(m, "media", "topView", "smallUrl"),
                            "color": _g(m, "media", "angledViewColored", "mediumUrl"),
                        })
                    if page >= (_g(d, "meta", "pagination", "totalPages") or 1):
                        break
                    page += 1
                if slim:
                    self.index = slim
                    _put(INDEX, lambda p: _write(p, json.dumps(slim).encode()))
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

    @staticmethod
    def extended(ship):
        """The ship opened out, as a ship of its own for frames(); None if FleetYards has no model of that.
        One still picture: a Hull C's has 4.5 million faces, 18 s a frame, and you're in the game."""
        if not ship or not ship.get("extended"):
            return None
        return ship | {"id": (ship["id"] or ship["name"]) + "_extended", "holo": ship["extended"], "top": None, "tilts": False}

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
                    im = render(self._model(ship), *VIEW, size, accent)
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
            strip = os.path.join(CACHE, "frames", "tilt{}-{}_{}_{}_{}x{}.png".format(STYLE_VERSION, TILT_VERSION,
                re.sub(r"\W", "_", ship["id"] or ship["name"]), accent.lstrip("#"), *size))
            if os.path.exists(strip):
                try:
                    im = Image.open(strip)
                    im.load()
                except (OSError, SyntaxError):       # cut short: drawn again
                    os.remove(strip)
                else:
                    n = im.width // size[0]
                    self._jobs[key] = [im.crop((i * size[0], 0, (i + 1) * size[0], size[1])) for i in range(n)]
                    return
            frames = None
            if DracoPy and np is not None and ship.get("holo"):
                parts = self._model(ship)
                if parts:
                    # the level one is shown as soon as it's drawn; the banked ones follow when every one is done
                    tilts = ship.get("tilts", True)
                    room = bank(0) if tilts else 0.0
                    frames = [glow(parts, size, accent, room=room)]
                    if tilts:
                        self._jobs[key] = list(frames)
                        parts = None        # a big model takes a lot of memory, and the helpers load their own
                        try:
                            frames = draw_banks(self._model_file(ship), size, accent, frames[0])
                        except Exception as e:      # the level one stays up; the rest are tried again the next time the app runs
                            self.error = repr(e)
                            return
            if frames is None and np is not None and ship.get("top"):
                frames = [top_view(self._file(ship, "top", ".webp"), size, accent)]
            if frames:
                out = Image.new("RGBA", (size[0] * len(frames), size[1]))
                for i, f in enumerate(frames):
                    out.paste(f, (i * size[0], 0))
                _put(strip, lambda p: out.save(p, "PNG"))
            self._jobs[key] = frames or ("failed", time.time())
        except Exception as e:
            self.error = repr(e)
            self._jobs[key] = ("failed", time.time())

    def _file(self, ship, kind, ext):
        p = os.path.join(CACHE, "models", re.sub(r"\W", "_", ship["id"] or ship["name"]) + "_" + kind + ext)
        if not _whole(p):
            data = _get(ship[kind])
            _put(p, lambda part: _write(part, data))
        return p

    def _model(self, ship):
        return load_glb(self._model_file(ship))

    def _model_file(self, ship):
        return self._file(ship, "holo", "_" + (ship["holo"] or "").rstrip("/").rsplit("/", 1)[-1].split(".")[0] + ".glb")


# ---------- the banked frames, on several cores ----------
HELPER_MB = 700         # the memory to leave each helper (400 is what a big model took)


def helpers():
    """How many frames to draw at once: up to half the cores, as long as there's memory for it."""
    try:
        free = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e6
    except (OSError, ValueError):
        free = 4 * HELPER_MB
    return max(1, min(FRAMES // 2, (os.cpu_count() or 2) // 2, int(free / HELPER_MB)))


def draw_banks(model, size, accent, level):
    """Every frame from banked left to banked right, with the level one already drawn. One frame of a big model takes 20
    seconds, so helper programs draw them side by side (threads would take turns), at the lowest priority."""
    todo = [i for i in range(FRAMES) if i != FRAMES // 2]
    n = helpers()
    with tempfile.TemporaryDirectory(prefix="vq-holo-") as tmp:
        code = "import sys; sys.path[:0] = [sys.argv[1]]; import holo; holo.draw_some(*sys.argv[2:])"
        run = [subprocess.Popen([sys.executable, "-c", code, os.path.dirname(os.path.abspath(__file__)), model, f"{size[0]}x{size[1]}", accent,
                                 ",".join(map(str, todo[k::n])), tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for k in range(n)]
        try:
            if any([p.wait(timeout=900) for p in run]):
                raise RuntimeError("a frame couldn't be drawn")
        finally:
            for p in run:
                if p.poll() is None:
                    p.kill()
        frames = []
        for i in range(FRAMES):
            if i == FRAMES // 2:
                frames.append(level)
            else:
                with Image.open(os.path.join(tmp, f"{i}.png")) as im:
                    frames.append(im.convert("RGBA"))
        return frames


def draw_some(model, size, accent, which, out):
    """A helper's share of draw_banks."""
    _low_priority()
    size, parts = tuple(int(v) for v in size.split("x")), load_glb(model)
    for i in map(int, which.split(",")):
        glow(parts, size, accent, roll=bank(i), room=bank(0)).save(os.path.join(out, f"{i}.png"))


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


# (yaw, pitch) the ship is seen at: nose up, from above and behind. FleetYards' models have the nose at -z and the top at
# +y, and our y runs down the screen: the half turn in pitch puts the nose up the screen and the ship's top towards us
# (without it we'd see its belly)
VIEW = 0.0, math.pi + math.radians(PITCH_DEG)
LOW = 0.0, math.pi + math.radians(LOW_DEG)


def bank(i):
    """How far frame i is rolled, in radians: left wing down first, level in the middle, right wing down last."""
    return math.radians(BANK_DEG * (1 - 2 * i / (FRAMES - 1)))


def _hex(c):
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def _rot(yaw, pitch, roll=0.0):
    cy, sy, cp, sp, cr, sr = (f(a) for a in (yaw, pitch, roll) for f in (math.cos, math.sin))
    return (np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
            @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
            @ np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]], np.float32))


def _box(a, r):
    """a averaged over a (2r+1)-pixel square around each pixel."""
    for ax in (0, 1):
        c = np.cumsum(np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in (0, 1)], mode="edge"), ax, dtype=np.float64)
        n = c.shape[ax]
        a = (np.take(c, range(2 * r + 1, n), ax) - np.take(c, range(n - 2 * r - 1), ax)) / (2 * r + 1)
    return a


def _surface(parts, Wd, Ht, yaw, pitch, roll=0.0, room=0.0):
    """What's nearest at each pixel: (depth, in pixels and inf where there's no ship; normal; is it glass).
    Every triangle is covered with points closer together than a pixel, and the nearest point wins.
    room: the furthest it rolls, so that every frame is the same size and none is cut off."""
    R = _rot(yaw, pitch, roll)
    c = (np.min([p.min(0) for p, *_ in parts], 0) + np.max([p.max(0) for p, *_ in parts], 0)) / 2
    Vs = [(p - c) @ R.T for p, *_ in parts]
    ends = Vs if not room else [(p - c) @ _rot(yaw, pitch, r).T for p, *_ in parts for r in (-room, 0.0, room)]
    lo, hi = np.min([v.min(0) for v in ends], 0), np.max([v.max(0) for v in ends], 0)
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


def render(parts, yaw, pitch, size, accent, ss=4, roll=0.0, room=0.0):
    """One picture of the ship, drawn at 4x and scaled down."""
    Z, N, glass = _surface(parts, size[0] * ss, size[1] * ss, yaw, pitch, roll, room)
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


def glow(parts, size, color, ss=3, roll=0.0, room=0.0):
    """The ship as a hologram, for the data screen: see-through and all one colour, bright round its edges and along its
    panels, with the projector's lines across it. The lines go with the ship as it banks."""
    Z, N, _ = _surface(parts, size[0] * ss, size[1] * ss, *LOW, roll, room)
    M = np.isfinite(Z)
    z = np.where(M, Z, 0).astype(np.float64)
    N = N / (np.linalg.norm(N, axis=2, keepdims=True) + 1e-9)
    N = np.where(N[..., 2:] > 0, -N, N)
    rim = (1 - np.abs(N[..., 2])) ** 2.2
    lit = np.clip(N @ (np.array([-0.4, -0.75, -0.5]) / 0.985), 0, 1)
    R = _rot(*LOW, roll)            # how high up the ship each pixel is, for the lines
    row, across = np.mgrid[:Z.shape[0], :Z.shape[1]]
    high = (across - Z.shape[1] / 2) * R[0, 1] + (row - Z.shape[0] / 2) * R[1, 1] + z * R[2, 1]
    lo, hi = np.percentile(high[M], (1, 99)) if M.any() else (0, 1)
    up = np.clip((high - lo) / max(hi - lo, 1e-6), 0, 1)
    lines = 0.62 + 0.38 * np.clip((np.abs((high / (4.2 * ss)) % 1 - 0.5) * 2 - 0.2) / 0.35, 0, 1)
    step, fold = np.zeros_like(z), np.zeros_like(z)
    for ax in (0, 1):
        both = np.roll(M, 1, ax) & M
        step = np.maximum(step, np.where(both, np.abs(z - np.roll(z, 1, ax)), 0))
        fold = np.maximum(fold, np.where(both, 1 - (N * np.roll(N, 1, ax)).sum(2), 0))
    edge = np.clip((step - 2.5 * ss) / (8 * ss), 0, 1) * 0.9 + np.clip((fold - 0.08) * 1.6, 0, 1) * 0.55
    outline = M & ~(np.roll(M, ss, 0) & np.roll(M, -ss, 0) & np.roll(M, ss, 1) & np.roll(M, -ss, 1))
    v = (0.16 + 0.34 * lit + 0.75 * rim) * lines * (1.25 - 0.4 * up) + edge * 0.8      # brighter near the projector, below
    v = np.where(outline, np.maximum(v, 0.95), v) * M
    a = np.clip(0.30 + v * 0.85, 0, 1) * M
    rgb = np.clip(v, 0, 1.6)[..., None] * _hex(color).astype(np.float64) + np.clip(v - 0.75, 0, 1)[..., None] * 0.75

    def down(x):
        return x.reshape(size[1], ss, size[0], ss, -1).mean((1, 3))
    alpha = down(a)
    rgb = np.clip(down(rgb * a[..., None]) / np.maximum(alpha, 1e-6), 0, 1)
    im = Image.fromarray((np.dstack([rgb, alpha]) * 255).astype(np.uint8), "RGBA")
    out = Image.new("RGBA", size, color)
    out.putalpha(im.getchannel("A").filter(ImageFilter.GaussianBlur(size[0] / 50)).point(lambda x: int(x * 0.3)))
    out.alpha_composite(im)
    return out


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
