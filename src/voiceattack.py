"""Tell VoiceAttack what's happening in the game, so it can call it out.

When you plot a quantum route, the data screen runs VoiceAttack's "sc route plotted" command in its
running profile, passing the destination:

    VoiceAttack.exe -command "sc route plotted" -PassedText "\\"Levski\\""

The command reads the destination as {TXT:~passedText1} (see voiceattack/SC Data Screen.vap, which
has the command ready to import). Nothing is sent while VoiceAttack isn't running: -command would
start it."""
import contextlib
import os
import re
import subprocess
import threading

ROUTE_COMMAND = "sc route plotted"

# names written for the eye -> how they should sound
SPOKEN_BODY = {"HUR": "Hurston", "CRU": "Crusader", "ARC": "ArcCorp", "MIC": "microTech"}
ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6"}


def spoken(place):
    """'MIC-L5' -> 'microTech L5'; 'Pyro III L1' -> 'Pyro 3 L1'; 'PYAM-FARSTAT-1-2' -> 'Farstat 1 2'."""
    m = re.fullmatch(r"(HUR|CRU|ARC|MIC)-(L\d)", place)
    if m:
        return f"{SPOKEN_BODY[m[1]]} {m[2]}"
    m = re.fullmatch(r"PYAM-FARSTAT-(\d)-(\d)", place)
    if m:
        return f"Farstat {m[1]} {m[2]}"
    place = re.sub(r"\b(I|II|III|IV|V|VI)\b", lambda r: ROMAN[r[1]], place)
    return re.sub(r'[";]', "", place).strip()


def _own(pid):
    """True if the process runs as you: another account's VoiceAttack.exe is never run or stopped."""
    try:
        return os.stat(f"/proc/{pid}").st_uid == os.getuid()
    except OSError:
        return False


def linux_exe():
    """The path (Windows or Linux) of your VoiceAttack.exe running under Wine, or None when it isn't running."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if not _own(pid):
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                exe = f.read().split(b"\0")[0].decode("utf-8", "replace")
        except OSError:
            continue
        exe = exe.strip()
        if re.split(r"[\\/]", exe)[-1].lower() == "voiceattack.exe":
            if not re.search(r"[\\/]", exe):      # started from its own folder, by name only
                try:
                    exe = os.path.join(os.readlink(f"/proc/{pid}/cwd"), exe)
                except OSError:
                    continue
            return exe
    return None


def wine_command(exe):
    """(the start of a command that runs exe in the game's Wine prefix, its environment)."""
    prefix = os.environ.get("VQ_WINEPREFIX") or os.path.expanduser("~/Games/star-citizen")
    with open(os.path.join(prefix, "sc-launch.sh"), encoding="utf-8") as f:
        path = re.search(r'^\s*export wine_path="(.*)"', f.read(), re.M)[1].replace("$WINEPREFIX", prefix)
    return [os.path.join(path, "wine"), exe], dict(os.environ, WINEPREFIX=prefix, WINEDEBUG="-all")




def close():
    """Close VoiceAttack if it's running: asked first (Wine's taskkill, as if you'd closed it, so it saves
    its settings), stopped if it's still there 10 s later. Returns True if it was running."""
    import signal
    import time
    exe = linux_exe()
    if not exe:
        return False
    try:
        start, env = wine_command("taskkill")
        subprocess.run(start[:1] + ["taskkill", "/IM", "VoiceAttack.exe"], env=env, timeout=15,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, TypeError, subprocess.SubprocessError):
        pass                      # no sc-launch.sh to find Wine by: stopped below instead
    for _ in range(10):
        if not linux_exe():
            return True
        time.sleep(1)
    for pid in pids():
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    return True


def pids():
    """The process ids of your VoiceAttack.exe under Wine."""
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if not _own(pid):
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                exe = f.read().split(b"\0")[0].decode("utf-8", "replace").strip()
        except OSError:
            continue
        if re.split(r"[\\/]", exe)[-1].lower() == "voiceattack.exe":
            out.append(int(pid))
    return out


def run_now(command, text=None):
    """Run a VoiceAttack command in its running profile (the same as saying it). False when VoiceAttack
    isn't running: nothing is sent then, as -command would start it."""
    exe = linux_exe()
    if not exe:
        return False
    args = [exe, "-command", command]
    if text:
        args += ["-PassedText", f'"{text}"']     # a literal: VoiceAttack wants it in escaped quotes
    try:
        start, env = wine_command(exe)
        args = start + args[1:]
        subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, TypeError):      # TypeError: no wine_path in sc-launch.sh
        return False


def run(command, text=None):
    """run_now() in the background: returns at once."""
    threading.Thread(target=run_now, args=(command, text), daemon=True).start()


def route_plotted(place):
    run(ROUTE_COMMAND, spoken(place))
