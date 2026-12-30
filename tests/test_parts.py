"""parts: what --setup fetches and keeps:  python tests/test_parts.py   (offline, in a throwaway folder)"""
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import parts  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


with tempfile.TemporaryDirectory() as tmp:
    parts.HOME, parts.TESSDATA = os.path.join(tmp, "parts"), os.path.join(tmp, "parts", "tessdata")
    web = {}
    parts.urllib.request.urlopen = lambda req, timeout=0: Reply(web[req.full_url])
    check("TESSDATA_PREFIX" not in parts.tess_env() or parts.tess_env()["TESSDATA_PREFIX"] != parts.TESSDATA,
          "nothing fetched: Tesseract's own files are used")
    check(parts.renew() is False and not os.path.exists(parts.HOME), "nothing is fetched before --setup")

    web[parts.TESS_URL] = b"not the file"
    try:
        parts.fetch_tessdata()
        check(False, "a wrong file is refused")
    except ValueError:
        check(not os.path.exists(parts.TESSDATA), "a wrong file is refused, and leaves nothing behind")
    parts.TESS_SHA = hashlib.sha256(b"not the file").hexdigest()
    parts.fetch_tessdata()
    check(parts.tess_env()["TESSDATA_PREFIX"] == parts.TESSDATA and os.path.isfile(os.path.join(parts.TESSDATA, "configs", "tsv")),
          "the right one is kept, with Tesseract's settings beside it")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("DracoPy_test.py", "x = 1")
        z.writestr("dracopy.dist-info/RECORD", "")
    whl = buf.getvalue()
    parts._tag = lambda: "cp399"
    parts.DRACO_SHA["cp399"] = hashlib.sha256(whl).hexdigest()
    web[parts.DRACO_INDEX] = json.dumps({"urls": [{"url": "https://x/other", "digests": {"sha256": "0"}},
                                                  {"url": "https://x/whl", "digests": {"sha256": parts.DRACO_SHA["cp399"]}}]}).encode()
    web["https://x/whl"] = whl
    parts.fetch_draco()
    check(os.listdir(parts._draco_dir()) == ["DracoPy_test.py"], "the build for this Python is unpacked")
    parts._tag = lambda: "cp999"
    try:
        parts.fetch_draco()
        check(False, "a Python with no build says so")
    except ValueError as e:
        check("no DracoPy build" in str(e), "a Python with no build says so")

    for text, want in (('ID=cachyos\nID_LIKE=arch\n', "arch"), ('ID=bazzite\nID_LIKE="fedora"\n', "bazzite"),
                       ('ID=linuxmint\nID_LIKE="ubuntu debian"\n', "debian"), ("ID=nixos\n", "")):
        p = os.path.join(tmp, "os-release")
        with open(p, "w") as f:
            f.write(text)
        check(parts.distro(p) == want, f"{text.split()[0]}: {want or 'no command'}")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
