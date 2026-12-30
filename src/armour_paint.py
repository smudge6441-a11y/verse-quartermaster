"""The colours of your armour, worked out from your own copy of the game, for armour.py.

Game2.dcb in Data.p4k is the game's own table of items: for each it has the model, the material and a palette of three colours.
A material (.mtl) has a part for each part of the model, painted in up to four layers. A mask picture says where each goes: red is
layer 1, green 2, blue 3, and what isn't marked is 4. A layer has a colour of its own and may take one from the palette.
Nothing here comes with this app or is sent anywhere, and the game's files are only read."""
import io
import json
import os
import re
import struct

import numpy as np
from PIL import Image

SIZE = 512                      # of a part's picture
WORN = re.compile(r"_(core|arms|legs|helmet|backpack|undersuit)(_|$)")


# ---------- the table of items ----------
class Items:
    """Game2.dcb: a list of kinds of thing, what each has, and all the things."""
    WIDE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 2, 8: 4, 9: 8, 0xA: 4, 0xB: 4, 0xC: 8, 0xD: 4, 0xE: 16, 0xF: 4, 0x110: 8, 0x210: 8, 0x310: 20}
    PLAIN = {1: "?", 2: "b", 3: "h", 4: "i", 5: "q", 6: "B", 7: "H", 8: "I", 9: "Q", 0xB: "f", 0xC: "d"}

    def __init__(self, b):
        self.b = b
        n = struct.unpack_from("<26I", b, 16)
        kinds, props, enums, maps, self.many = n[:5]
        # how many of each sort of value are kept, in the order they're kept
        kept = dict(zip((1, 2, 3, 4, 5, 6, 7, 8, 9, 0xB, 0xC, 0xE, 0xA, 0xD, 0xF, 0x110, 0x210, 0x310), n[5:23]))
        p = 120
        self.kinds = [struct.unpack_from("<IIHHI", b, p + 16 * i) for i in range(kinds)]
        p += 16 * kinds
        self.props = [struct.unpack_from("<IHHHH", b, p + 12 * i) for i in range(props)]
        p += 12 * props + 8 * enums
        maps = [struct.unpack_from("<II", b, p + 8 * i) for i in range(maps)]
        self.records = p + 8 * len(maps)
        p = self.records + 36 * self.many
        for t in (2, 3, 4, 5, 6, 7, 8, 9, 1, 0xB, 0xC, 0xE, 0xA, 0xD, 0xF, 0x110, 0x210, 0x310):
            p += self.WIDE[t] * kept[t]
        self.text = p + 4 * n[23]
        self.names = self.text + n[24]
        self._of, self._wide, self.at = {}, {}, {}
        p = self.names + n[25]
        for many, kind in maps:
            self.at[kind] = p
            p += many * self.wide(kind)
        if p != len(b):
            raise ValueError("the table of items isn't as expected")

    def _str(self, p):
        return self.b[p:self.b.index(b"\0", p)].decode("utf8", "replace")

    def name(self, kind):
        return self._str(self.names + self.kinds[kind][0])

    def has(self, kind):
        if kind not in self._of:
            _, parent, many, first, _ = self.kinds[kind]
            self._of[kind] = (self.has(parent) if parent != 0xFFFFFFFF else []) + self.props[first:first + many]
        return self._of[kind]

    def wide(self, kind):
        if kind not in self._wide:
            self._wide[kind] = sum(8 if lst else self.wide(k) if t == 0x10 else self.WIDE[t] for _, k, t, lst, _ in self.has(kind))
        return self._wide[kind]

    def read(self, kind, i):
        return self._read(kind, self.at[kind] + i * self.wide(kind))

    def _read(self, kind, p):
        out = {}
        for n, k, t, lst, _ in self.has(kind):
            if lst:
                many, first = struct.unpack_from("<II", self.b, p)
                v, step = [(k, first + j) for j in range(many)] if t == 0x10 else (t, many, first), 8
            elif t == 0x10:
                v, step = self._read(k, p), self.wide(k)
            elif t in self.PLAIN:
                v, step = struct.unpack_from("<" + self.PLAIN[t], self.b, p)[0], self.WIDE[t]
            elif t in (0xA, 0xD, 0xF):
                v, step = self._str(self.text + struct.unpack_from("<I", self.b, p)[0]), 4
            elif t == 0x310:
                v, step = self.b[p + 4:p + 20], 20
            else:
                v, step = self.b[p:p + self.WIDE[t]], self.WIDE[t]
            out[self._str(self.names + n)] = v
            p += step
        return out

    def pointers(self, lst):
        """What a list of pointers points at: (kind, which)."""
        t, many, first = lst
        base = self.text - 4 * struct.unpack_from("<I", self.b, 16 + 4 * 23)[0]
        for u in (0x310, 0x210, 0x110):         # they're kept last, in this order from the end
            base -= self.WIDE[u] * struct.unpack_from("<I", self.b, 16 + 4 * {0x110: 20, 0x210: 21, 0x310: 22}[u])[0]
            if u == t:
                break
        return [q for q in (struct.unpack_from("<II", self.b, base + 8 * (first + j)) for j in range(many)) if q[0] != 0xFFFFFFFF]

    def all(self):
        """(name, kind, which, id) of every record."""
        for i in range(self.many):
            p = self.records + 36 * i
            yield (self._str(self.names + struct.unpack_from("<I", self.b, p)[0]), struct.unpack_from("<I", self.b, p + 12)[0],
                   struct.unpack_from("<H", self.b, p + 32)[0], self.b[p + 16:p + 32])


def table(b):
    """{item: [its model, its material, its palette: three of (paint, metal)]} for what people wear, from Game2.dcb."""
    d = Items(b)
    everything = list(d.all())
    by_id = {i: (k, n) for _, k, n, i in everything}
    kinds = {k: d.name(k) for k in {k for _, k, _, _ in everything}}
    colours, out = {}, {}

    def palette(i):
        if i not in by_id:
            return None
        if i not in colours:
            root = d.read(*by_id[i])["root"]
            colours[i] = [[[root[e][c][x] for x in "rgb"] for c in ("tintColor", "specColor")] for e in ("entryA", "entryB", "entryC")]
        return colours[i]
    for name, kind, n, _ in everything:
        cls = name.split(".", 1)[-1].lower()
        if kinds[kind] != "EntityClassDefinition" or not WORN.search(cls):
            continue
        for k, i in d.pointers(d.read(kind, n)["Components"]):
            if d.name(k) != "SGeometryResourceParams":
                continue
            top = d.read(k, i)["Geometry"]
            g = next((s for s in (d.read(*q) for q in top["SubGeometry"]) if s["Tags"].lower() == "male"), top)["Geometry"]
            model = g["Geometry"]["path"].lower().replace("/", "\\")
            if "\\human\\" in model and "crate" not in model:
                out[cls] = [model, g["Material"]["path"].lower().replace("/", "\\"), palette(g["Palette"]["RootRecord"])]
    return out


# ---------- materials ----------
def xml(b):
    """The game's packed XML: [tag, {attribute: value}, [children]]."""
    if b[:8] != b"CryXmlB\0":
        raise ValueError("not a material we know")
    nodes, many, attrs, _, _, _, text, _ = struct.unpack_from("<8I", b, 12)

    def s(o):
        return b[text + o:b.index(b"\0", text + o)].decode("utf8", "replace")
    out = []
    for i in range(many):
        tag, _, n, _, parent, first, _, _ = struct.unpack_from("<IIHHiiii", b, nodes + 28 * i)
        out.append([s(tag), dict((s(k), s(v)) for k, v in struct.iter_unpack("<II", b[attrs + 8 * first:attrs + 8 * (first + n)])), []])
        if parent >= 0:
            out[parent][2].append(out[-1])
    return out[0]


def child(node, tag):
    return next((c for c in node[2] if c[0] == tag), [tag, {}, []])


def pictures(node):
    return {t[1].get("Map"): t[1].get("File") for t in child(node, "Textures")[2]}


def numbers(s):
    return np.array([float(x) for x in s.split(",")][:3])


def linear(c):
    c = np.asarray(c, float)
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def shown(c):
    return np.where(c <= .0031308, c * 12.92, 1.055 * np.maximum(c, 1e-9) ** (1 / 2.4) - .055)


def fit(im, w, h, how=Image.BOX):
    return np.dstack([np.asarray(Image.fromarray(im[..., k].astype("float32")).resize((w, h), how)) for k in range(im.shape[2])]).astype(float)


class Paint:
    def __init__(self, files, read):
        """files: what's in the game's data file, by name in small letters; read: one of those -> its bytes."""
        self.files, self.read, self._layers = files, read, {}

    def _name(self, path):
        return "data\\" + path.lower().replace("/", "\\")

    def picture(self, path, most=SIZE):
        """A .dds as numbers 0 to 1, no bigger than most. Its sizes are in files of their own: .dds.7 is the biggest."""
        base = self._name(path).rsplit(".", 1)[0] + ".dds"
        if base not in self.files:
            return None
        b = self.read(self.files[base])
        if b[:4] != b"DDS ":
            return None
        h, w = struct.unpack_from("<II", b, 12)
        four = b[84:88]
        head = 148 if four == b"DX10" else 128
        sort = struct.unpack_from("<I", b, 128)[0] if head == 148 else 0
        block = 8 if four in (b"DXT1", b"BC4U", b"ATI1") or sort in (70, 71, 72, 79, 80, 81) else 16

        def need():
            return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block
        d = None
        for i in range(12, 0, -1):
            e = self.files.get(f"{base}.{i}")
            if e:
                if max(w, h) <= most:
                    d = self.read(e)
                    break
                w, h = max(1, w // 2), max(1, h // 2)
        if d is None or len(d) < need():
            d = b[head:]
            while need() > len(d) and max(w, h) > 1:
                w, h = max(1, w // 2), max(1, h // 2)
        hd = bytearray(b[:head])
        struct.pack_into("<II", hd, 12, h, w)
        struct.pack_into("<I", hd, 28, 1)
        try:
            return np.asarray(Image.open(io.BytesIO(bytes(hd) + d)).convert("RGBA")) / 255
        except Exception:           # a sort Pillow can't read
            return None

    def layer(self, path):
        """What a layer is made of: (paint, metal, which of them the palette goes on: 0 neither, 1 paint, 2 metal; its pattern if it has one)."""
        path = path.lower()
        if path not in self._layers:
            e, got = self.files.get(self._name(path)), (np.full(3, .3), np.full(3, .04), 1, None)
            if e:
                x = xml(self.read(e))
                x = next(iter(child(x, "SubMaterials")[2]), x)
                paint, metal = numbers(x[1].get("Diffuse", "1,1,1")), numbers(x[1].get("Specular", "0,0,0"))
                f = pictures(x).get("TexSlot1")
                im = self.picture(f, 256) if f else None
                pattern = None
                if im is not None:
                    im = linear(im[..., :3])
                    if im.std() > .02:
                        pattern = im
                    else:
                        paint = paint * im.mean((0, 1))
                got = paint, metal, int(float(child(x, "PublicParams")[1].get("TintMode", "1"))), pattern
            self._layers[path] = got
        return self._layers[path]

    def part(self, m, palette):
        """The picture of one part of a material, SIZE x SIZE."""
        files = pictures(m)
        layers = {int(n[-1]): la[1] for la in child(m, "MatLayers")[2] if (n := la[1].get("Name", "")).startswith("BaseLayer") and n[-1].isdigit()}
        if not layers:
            if "glass" in m[1].get("Shader", "").lower():
                im = np.full((1, 1, 3), .03)
            else:
                f = files.get("TexSlot1")
                t = self.picture(f) if f else None
                im = (linear(t[..., :3]) if t is not None else np.ones((1, 1, 3))) * numbers(m[1].get("Diffuse", "1,1,1"))
            return shown(np.clip(im, 0, 1))
        cols = {}
        for k, la in layers.items():
            paint, metal, mode, pattern = self.layer(la.get("Path", ""))
            own, slot = numbers(la.get("TintColor", "1,1,1")), int(la.get("PaletteTint") or 0)
            tint, shine = linear(np.array(palette[slot - 1]) / 255) if palette and 1 <= slot <= 3 else np.ones((2, 3))
            if pattern is not None:         # repeated fewer times than in the game, or its lines would run together at this size
                n = min(2, max(1, round(float(la.get("UVTiling", "1")))))
                paint = paint * fit(np.tile(pattern, (n, n, 1)), SIZE, SIZE)
            cols[k] = np.maximum(metal * own * shine, paint * own) if mode == 2 else paint * own * (tint if mode == 1 else 1)
        im = np.broadcast_to(cols.get(4, cols[max(cols)]), (SIZE, SIZE, 3)).copy()
        mask = self.picture(files["TexSlot12"]) if files.get("TexSlot12") else None
        if mask is not None:
            mask = fit(mask[..., :3], SIZE, SIZE) if mask.shape[:2] != (SIZE, SIZE) else mask
            for k in (1, 2, 3):
                if k in cols:
                    im += (cols[k] - im) * mask[..., k - 1:k]
        signs = self.picture(files["TexSlot9"]) if files.get("TexSlot9") and "DECAL" in m[1].get("StringGenMask", "") else None
        if signs is not None:
            signs = fit(signs, SIZE, SIZE) if signs.shape[:2] != (SIZE, SIZE) else signs
            im += (linear(signs[..., :3]) - im) * signs[..., 3:]
        return shown(np.clip(im, 0, 1))

    def of(self, model, material, palette):
        """A picture for each part of an item's material, as bytes 0 to 255. None if it has no material we can find."""
        m = material or model.rsplit(".", 1)[0]
        m = m[:-4] if m.endswith(".mtl") else m
        e = next((self.files[f] for x in ("", "_01", "_01_01") if (f := self._name(m + x + ".mtl")) in self.files), None)
        if e is None:
            return None
        x = xml(self.read(e))
        return [(self.part(p, palette) * 255).round().astype(np.uint8) for p in child(x, "SubMaterials")[2] or [x]]


# ---------- kept lists ----------
def lists(path, cache, entries, read):
    """(the table of items, {file: where it is}) for a Data.p4k. Kept, and made again when the game is updated."""
    st = os.stat(path)
    of, kept = [1, path, st.st_size, int(st.st_mtime)], os.path.join(cache, "paint.json")
    try:
        with open(kept, encoding="utf-8") as f:
            d = json.load(f)
        if d["of"] == of:
            return d["items"], d["files"]
    except (OSError, ValueError, KeyError):
        pass
    files, db = {}, None
    for name, entry in entries(path):
        if name == b"data\\game2.dcb":
            db = entry()
        elif name.startswith((b"data\\objects\\characters\\human\\", b"data\\materials\\layers\\", b"data\\textures\\layers\\")) and (name.endswith((b".mtl", b".dds")) or b".dds." in name[-8:]):
            e = entry()
            if e:
                files[name.decode("ascii", "replace")] = e
    if not db:
        raise ValueError("no table of items")
    items = table(read(path, db))
    os.makedirs(cache, exist_ok=True)
    new = f"{kept}.{os.getpid()}"       # two outfits can be drawn at once
    with open(new, "w", encoding="utf-8") as f:
        json.dump({"of": of, "items": items, "files": files}, f)
    os.replace(new, kept)
    return items, files
