"""The start of the one-file app (build.py puts it in the file as __main__.py).

The app reads its pages and pictures as ordinary files, so the first run of each version unpacks it to
~/.cache/verse-quartermaster and later runs start from there.

  --install    add Verse Quartermaster to the app menu, started from where this file is now
  --uninstall  take it out of the menu again"""
import os
import shutil
import sys
import tempfile
import zipfile

if sys.version_info < (3, 10):
    sys.exit("Verse Quartermaster needs Python 3.10 or newer. This is " + sys.version.split()[0] + ".")

ME = os.path.abspath(sys.argv[0])
DATA = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "verse-quartermaster")
ENTRY = os.path.join(DATA, "applications", "verse-quartermaster.desktop")
ICON = os.path.join(DATA, "icons", "hicolor", "256x256", "apps", "verse-quartermaster.png")


def unpack():
    """The folder with this version's files, unpacked if it isn't there yet."""
    with zipfile.ZipFile(ME) as z:
        folder = os.path.join(CACHE, z.read("BUILD").decode())
        if not os.path.isdir(folder):
            os.makedirs(CACHE, exist_ok=True)
            part = tempfile.mkdtemp(dir=CACHE, prefix="part-")
            try:
                z.extractall(part, [n for n in z.namelist() if n.startswith("src/")])
                os.rename(part, folder)      # all of it or nothing, even if two start at once
            except OSError:
                shutil.rmtree(part, ignore_errors=True)
                if not os.path.isdir(folder):
                    raise
    return os.path.join(folder, "src")


def value(text):
    """Text as a desktop entry keeps it: one line, whatever is in a folder's name."""
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def quoted(path):
    """A path as a desktop entry's Exec line wants it."""
    for c in '\\"`$':
        path = path.replace(c, "\\" + c)
    return value('"' + path.replace("%", "%%") + '"')


def install(src):
    os.makedirs(os.path.dirname(ENTRY), exist_ok=True)
    os.makedirs(os.path.dirname(ICON), exist_ok=True)
    shutil.copyfile(os.path.join(src, "icon.png"), ICON)
    run = "python3 " + quoted(ME)
    with open(ENTRY, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Verse Quartermaster\n"
                "Comment=Fleet, trading and a cockpit data screen for Star Citizen\n"
                f"Exec={run}\nIcon={value(ICON)}\nCategories=Game;\nActions=screen;\n\n"
                f"[Desktop Action screen]\nName=Data screen\nExec={run} --screen\n")
    print("Verse Quartermaster is in your app menu. Keep this file where it is, or run --install again after moving it.")


def uninstall():
    for path in (ENTRY, ICON):
        if os.path.exists(path):
            os.remove(path)
    print("Taken out of the app menu. Your settings and fleet are still in ~/.config/sc-planner.")


def main():
    if "--uninstall" in sys.argv:
        return uninstall()
    src = unpack()
    if "--install" in sys.argv:
        return install(src)
    sys.path[0] = src
    sys.argv[0] = os.path.join(src, "quartermaster.py")
    import quartermaster
    import updates
    updates.PYZ = ME
    quartermaster.main()


if __name__ == "__main__":
    main()
