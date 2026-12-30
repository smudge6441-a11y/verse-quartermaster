"""--terminal: a screenshot of a commodity terminal, for the app to read (sightings.py). Put it on a key in your desktop's
shortcuts. It uses the first screenshot tool it finds; the picture is saved in uex_report.SHOTS and goes nowhere else."""
import json
import os
import shutil
import subprocess
import time
import urllib.request

import extras
import uex_report

# Each takes one picture without asking; the file's name goes on the end
TOOLS = (["spectacle", "--background", "--nonotify", "--current", "--output"],     # KDE: the screen the mouse is on
         ["grim"],                                                              # Sway, Hyprland and other wlroots desktops
         ["gnome-screenshot", "-f"], ["xfce4-screenshooter", "--fullscreen", "--save"], ["scrot"])


def note(title, text="", ms=2500):
    try:
        subprocess.run(["notify-send", "-a", "Verse Quartermaster", "-t", str(ms), title, text], timeout=5)
    except (OSError, subprocess.SubprocessError):
        print(title, text, flush=True)


def shoot(path):
    """Take the picture. Returns why it couldn't, or ""."""
    tool = next((t for t in TOOLS if shutil.which(t[0])), None)
    if not tool:
        return "No screenshot tool found: install " + ", ".join(t[0] for t in TOOLS[:-1]) + f" or {TOOLS[-1][0]}"
    try:
        subprocess.run([*tool, path], timeout=15, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{tool[0]}: {e}"
    for _ in range(40):         # some are back before the file is written
        if os.path.exists(path) and os.path.getsize(path):
            return ""
        time.sleep(0.1)
    return f"{tool[0]} saved nothing"


def take(url):
    """The key was pressed. url: the running app's address, or None. True if there's a picture."""
    os.makedirs(uex_report.SHOTS, exist_ok=True)
    name = time.strftime("UEX_%Y%m%d_%H%M%S.png")
    if why := shoot(os.path.join(uex_report.SHOTS, name)):
        note("Terminal screenshot failed", why, 6000)
        return False
    try:
        req = urllib.request.Request(url + "api/tab/trade/uex_taken", json.dumps({"file": name}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            if json.load(r).get("ok"):
                return True         # the app says what it read
    except (OSError, ValueError, TypeError):
        pass
    note("Terminal screenshot saved", "It'll be read when you open UEX… in Quartermaster" if extras.on() else
         "Quartermaster isn't ready to read it. Start it, then press the key again")
    return True
