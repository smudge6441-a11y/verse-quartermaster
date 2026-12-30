"""A desktop notification through notify-send."""

import os
import shutil
import subprocess


def notify(title, text):
    """True if it was shown; nothing happens without notify-send, or if it fails."""
    if os.environ.get("VQ_NO_TOAST"):      # tests/run_fake.py: no real notifications
        return False
    if not shutil.which("notify-send"):
        return False
    try:
        return subprocess.run(["notify-send", "--app-name=Verse Quartermaster", title, text],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
