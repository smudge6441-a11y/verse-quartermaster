"""Which ships a test build of the game (PTU, EPTU, tech preview) has that LIVE doesn't, read from the
names of the files in each channel's Data.p4k: nothing is unpacked, only its list of files is read.

A ship being built for the next patch arrives in the test build with its models, animations and sounds
under its own name (the Anvil Auxilia in 5.0's PTU: about 290 files LIVE doesn't have). The game's text
file is no help: it has names for concepts years before they're made."""

import json
import os
import re
import struct
from pathlib import Path

from crafting import CACHE

# Where a vehicle's own files live
VEHICLE_FILES = re.compile(
    rb"Data\\(?:Objects\\Spaceships\\Ships|Objects\\Vehicles|Animations\\Vehicles|Animations\\Spaceships"
    rb"|Libs\\GameAudio)\\[^\x00-\x1f]{1,300}?\.[A-Za-z0-9]{1,12}")
TEST_CHANNELS = ("PTU", "EPTU", "TECH-PREVIEW", "HOTFIX")
CHUNK = 64 << 20
MIN_FILES = 10      # fewer than this is a shared prop or a holo model, not the ship


def _central_directory(path):
    """(offset, size) of a zip64 archive's file list."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 70000))
        tail = f.read()
        loc = tail.rfind(b"PK\x06\x07")
        if loc < 0:
            raise ValueError(f"{path}: not a zip64 archive")
        f.seek(struct.unpack_from("<Q", tail, loc + 8)[0])
        rec = f.read(56)
        if rec[:4] != b"PK\x06\x06":
            raise ValueError(f"{path}: no zip64 end record")
        cdsize, cdoff = struct.unpack_from("<QQ", rec, 40)
        return cdoff, cdsize


def vehicle_files(path):
    """The names (lower case) of the vehicle files in a Data.p4k, read in chunks of its file list."""
    off, size = _central_directory(path)
    names, carry = set(), b""
    with open(path, "rb") as f:
        f.seek(off)
        left = size
        while left > 0:
            buf = carry + f.read(min(CHUNK, left))
            left -= CHUNK
            # A name that starts in the last 400 bytes may run past the chunk: it's read with the next one
            cut = len(buf) - 400 if left > 0 else len(buf)
            for m in VEHICLE_FILES.finditer(buf):
                if m.start() < cut:
                    names.add(m.group().decode("utf-8", "replace").lower())
            carry = buf[cut:] if left > 0 else b""
    return names


def _cached_files(p4k):
    """vehicle_files, saved per build (by the archive's size and time) so each build is read once."""
    st = p4k.stat()
    key = f"{st.st_size}-{int(st.st_mtime)}"
    path = os.path.join(CACHE, f"gamefiles-{p4k.parent.name.lower()}.json")
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("key") == key:
            return set(d["files"])
    except (OSError, ValueError, KeyError):
        pass
    files = vehicle_files(p4k)
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"key": key, "files": sorted(files)}, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass
    return files


def new_in_test(game_root):
    """{channel: vehicle files it has that LIVE doesn't} for each test channel installed beside LIVE."""
    root = Path(game_root)
    live = root / "LIVE" / "Data.p4k"
    if not live.is_file():
        return {}
    out = {}
    have = None
    for ch in TEST_CHANNELS:
        p4k = root / ch / "Data.p4k"
        if not p4k.is_file():
            continue
        if have is None:
            have = _cached_files(live)
        out[ch] = _cached_files(p4k) - have
    return out


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def in_build(name, files):
    """Whether a ship ("Anvil Auxilia": the name without its maker) has its own files among files."""
    words = name.split()[1:] or name.split()
    want = _squash("".join(words))
    if len(want) < 3:
        return False
    hits = sum(1 for f in files if want in _squash(f.rsplit("\\", 1)[-1]))
    return hits >= MIN_FILES
