#!/usr/bin/env python3
"""Build Verse Quartermaster as one file, dist/verse-quartermaster.pyz:  python3 packaging/build.py

It needs only Python, and downloads nothing. Files git ignores are left out."""
import hashlib
import io
import os
import subprocess
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dist", "verse-quartermaster.pyz")


def read(name):
    with open(os.path.join(ROOT, name), "rb") as f:
        return f.read()


names = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "src"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
files = {n: read(n) for n in sorted(filter(None, names.split("\0")))}
files["__main__.py"] = read("packaging/launcher.py")
files["LICENSE"] = read("LICENSE")
digest = hashlib.sha256()
for name, data in files.items():
    digest.update(f"{name}\0{len(data)}\0".encode() + data)
files["BUILD"] = digest.hexdigest()[:16].encode()      # names the folder it unpacks to

packed = io.BytesIO()
with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
    for name, data in files.items():
        info = zipfile.ZipInfo(name)                    # a fixed date: the same code gives the same file
        info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
        z.writestr(info, data)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "wb") as f:
    f.write(b"#!/usr/bin/env python3\n" + packed.getvalue())
os.chmod(OUT, 0o755)
print(f"{OUT}  {os.path.getsize(OUT) / 1e6:.1f} MB, {len(files)} files")
