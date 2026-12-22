"""screen_window: finding the data screen's browser processes:  python tests/test_screen_window.py
No browser needed: the command lines are given as /proc shows them."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import screen_window as sw  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


PROFILE = "/home/u/.var/app/org.chromium.Chromium/data/vq-screen"
want = {f"--user-data-dir={PROFILE}"}


def cmd(*args):
    return "\0".join(args).encode() + b"\0"


# Flatpak's wrapper keeps each argument apart
check(sw.started_with(cmd("/usr/bin/bwrap", "--args", "79", "--", "chromium", "--app=http://127.0.0.1:47841/screen",
                          f"--user-data-dir={PROFILE}", "--class=vq-screen"), want), "the bwrap wrapper")
# Chromium's main process rewrites its command line as one string: the one that has to be stopped
check(sw.started_with(cmd(f"/app/chromium/chrome --app=http://127.0.0.1:47841/screen --user-data-dir={PROFILE} "
                          "--class=vq-screen --window-size=1024,600"), want), "Chromium's main process, one string")
# Not ours: your everyday browser, and a profile whose name only starts the same
check(not sw.started_with(cmd("/app/chromium/chrome --user-data-dir=/home/u/.var/app/org.chromium.Chromium/config"),
                          want), "your own browser is left alone")
check(not sw.started_with(cmd(f"chrome --user-data-dir={PROFILE}-old"), want), "a similar profile name is left alone")
# Arguments kept apart are compared whole: a profile "P backup" is not the profile "P"
check(not sw.started_with(cmd("chrome", f"--user-data-dir={PROFILE} backup"), want),
      "a profile with a space after the name is left alone")
check(sw.started_with(cmd("chrome", "--user-data-dir=/tmp/P backup"), {"--user-data-dir=/tmp/P backup"}),
      "a profile with a space in it still matches itself")

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
