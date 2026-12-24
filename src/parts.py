"""The optional parts the app can fetch for itself:  verse-quartermaster.pyz --setup

- Tesseract's small English file. Distros ship different ones: Arch and CachyOS have the big one, which is slower and
  misreads the game's terminals (a refinery's work order not at all). The readers are tuned with the small one.
- DracoPy, for the ships' 3D models. No distro has it, not all have pip, and a new Python version needs another build.

Both go in ~/.local/share/sc-planner/parts, come from a fixed version, and are only kept if their SHA-256 matches.
Nothing is fetched until --setup is run once. After that a Python update gets its own DracoPy when the app starts."""
import contextlib
import hashlib
import importlib
import io
import json
import os
import platform
import shutil
import sys
import sysconfig
import tempfile
import urllib.request
import zipfile

HOME = os.path.join(os.path.expanduser("~/.local/share/sc-planner"), "parts")
TESSDATA = os.path.join(HOME, "tessdata")
TESS_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/eng.traineddata"
TESS_SHA = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
DRACO = "2.2.0"
DRACO_INDEX = f"https://pypi.org/pypi/DracoPy/{DRACO}/json"
DRACO_SHA = {       # its x86_64 Linux build for each Python: the game needs an x86_64 PC anyway
    "cp310": "606cc60cd330d9815d7be9da8d63e0fee70de37038b2a61b36e13b97ed3fd2bc",
    "cp311": "f7e12ddbc6d0cded9c9bc52d8fa20cd1a85ca90c975920f84bef6b138e8b7e8f",
    "cp312": "862a3e20c129d05ef1cdf54216c8b122fb0e46ecfd01112d86ed1736e58a5209",
    "cp313": "ea0fc4a58554e74cf796ee058dbd434d4081923c206fdeac286c73f571eb4328",
    "cp314": "6d81fd39267d77af05ed6c9fe05243351d91952c80c163785182565226074391",
    "cp315": "728ad0afbc3723d94b943eea1d39f11d1af6af9dcd70c7bfe38a7262aaf467f1"}
LIMIT = 30_000_000

# What the distro's own packages are called. Matched on os-release's ID, then its ID_LIKE
PACKAGES = {
    "bazzite": "brew install tesseract\npip install --user pillow numpy",
    "arch": "sudo pacman -S --needed tesseract tesseract-data-eng python-pillow python-numpy",
    "fedora": "sudo dnf install tesseract python3-pillow python3-numpy",
    "debian": "sudo apt install tesseract-ocr python3-pil python3-numpy"}


def _tag():
    """This Python's name in a wheel, "cp314"; "" for one there's no build for."""
    free = sysconfig.get_config_var("Py_GIL_DISABLED")
    ok = sys.implementation.name == "cpython" and not free and platform.machine() == "x86_64" and platform.libc_ver()[0] == "glibc"
    return f"cp{sys.version_info[0]}{sys.version_info[1]}" if ok else ""


def _draco_dir():
    return os.path.join(HOME, f"dracopy-{DRACO}-{_tag()}")


def tess_env():
    """The environment to run Tesseract in: with the small English file if --setup has fetched it."""
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    if os.path.isfile(os.path.join(TESSDATA, "eng.traineddata")):
        env["TESSDATA_PREFIX"] = TESSDATA
    return env


def draco():
    """The DracoPy module, installed or fetched here, or None."""
    d = _draco_dir()
    if _tag() and os.path.isdir(d) and d not in sys.path:
        sys.path.append(d)          # last: an installed one comes first
        importlib.invalidate_caches()
    try:
        import DracoPy
        return DracoPy
    except ImportError:
        return None


def _get(url, sha=None):
    req = urllib.request.Request(url, headers={"User-Agent": "verse-quartermaster"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("the file is far bigger than it should be")
    if sha and hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("the file isn't the one expected, so it wasn't kept")
    return data


def _put(folder, files):
    """Write {name: bytes} as folder: all of it or nothing."""
    os.makedirs(HOME, exist_ok=True)
    part = tempfile.mkdtemp(dir=HOME, prefix="part-")
    try:
        for name, data in files.items():
            path = os.path.join(part, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        shutil.rmtree(folder, ignore_errors=True)
        os.rename(part, folder)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def fetch_tessdata():
    _put(TESSDATA, {"eng.traineddata": _get(TESS_URL, TESS_SHA),
                    "configs/tsv": b"tessedit_create_tsv 1\n"})     # Tesseract looks for its settings beside it


def fetch_draco():
    tag = _tag()
    sha = DRACO_SHA.get(tag)
    if not sha:
        raise ValueError(f"there's no DracoPy build for this Python ({platform.python_version()}, {platform.machine()}) yet")
    url = next(u["url"] for u in json.loads(_get(DRACO_INDEX))["urls"] if u["digests"]["sha256"] == sha)
    with zipfile.ZipFile(io.BytesIO(_get(url, sha))) as z:
        _put(_draco_dir(), {n: z.read(n) for n in z.namelist() if n.endswith((".so", ".py")) or "LICENSE" in n})


def renew():
    """After a Python update: this Python's DracoPy, if --setup had fetched one before. True if it's there now."""
    with contextlib.suppress(OSError):
        if any(n.startswith("dracopy-") for n in os.listdir(HOME)) and not draco():
            fetch_draco()
            return bool(draco())
    return False


def distro(path="/etc/os-release"):
    """This distro's key in PACKAGES, or ""."""
    d = {}
    with contextlib.suppress(OSError):
        with open(path, encoding="utf-8") as f:
            d = dict(ln.strip().replace('"', "").split("=", 1) for ln in f if "=" in ln)
    ids = [d.get("ID", ""), d.get("VARIANT_ID", ""), *d.get("ID_LIKE", "").split()]
    return next((i.split("-")[0] for i in ids if i.split("-")[0] in PACKAGES), "")


def setup():
    """--setup: fetch both, then say what the distro still has to provide. Returns the exit code."""
    failed = False
    for name, have, fetch in (
            ("Tesseract's language file", lambda: os.path.isfile(os.path.join(TESSDATA, "eng.traineddata")), fetch_tessdata),
            ("DracoPy (3D ships)", lambda: os.path.isdir(_draco_dir()) and _tag(), fetch_draco)):
        if have():
            print(f"ok       {name}")
            continue
        print(f"getting  {name}…", flush=True)
        try:
            fetch()
            print(f"ok       {name}")
        except Exception as e:
            failed = True
            print(f"FAILED   {name}: {e}")
    import scan_reader
    missing = [] if scan_reader.tesseract() else ["Tesseract"]
    for mod, name in (("PIL", "Pillow"), ("numpy", "numpy")):
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(name)
    if missing:
        print("missing  " + ", ".join(missing))
        cmd = PACKAGES.get(distro())
        print(f"\nInstall what's missing with:\n\n{cmd}\n" if cmd else "\nInstall what's missing with your distro's package manager.")
    else:
        print("ok       Tesseract, Pillow and numpy")
    if not (failed or missing):
        print("\nAll set. If Verse Quartermaster is running, quit it and start it again.")
    return 1 if failed or missing else 0
