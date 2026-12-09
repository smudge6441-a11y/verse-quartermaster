"""Sale alerts for the CCU planner's target ships: what RSI's pledge store offers for each one, and a Windows
notification when something new turns up (the ship on sale, a store CCU into it, a warbond). Alerts only: you
buy in the store yourself."""

import os
import subprocess
from xml.sax.saxutils import escape

APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
WHAT = {"on_sale": "on sale", "ccu": "store CCUs into it on sale", "warbond": "warbond on sale"}


def offers(p):
    """The store's offers for one ship's pledge prices (fleet.with_store): a sorted list of WHAT's keys."""
    p = p or {}
    out = []
    if p.get("on_sale"):
        out.append("on_sale")
    if p.get("upgrade_to"):
        out.append("ccu")
    if p.get("on_sale_warbond") and 0 < (p.get("warbond") or 0) < (p.get("price") or 0):
        out.append("warbond")
    return out


def news(seen, now):
    """{vid: offers} last seen and now → [(vid, new offers)]. A ship not seen before only gets recorded:
    adding a target that's already on sale isn't news."""
    out = []
    for vid, have in now.items():
        if vid in seen:
            new = [k for k in have if k not in seen[vid]]
            if new:
                out.append((vid, new))
    return out


def message(name, new, p):
    bits = []
    for k in new:
        if k == "warbond":
            bits.append(f"warbond ${p.get('warbond', 0):,.0f}")
        elif k == "on_sale":
            bits.append(f"on sale ${p.get('price', 0):,.0f}")
        else:
            bits.append("store CCUs into it on sale")
    return f"{name}: " + ", ".join(bits)


def notify(title, text):
    """A Windows notification (toast), through PowerShell; nothing elsewhere or if it fails."""
    if os.name != "nt" or os.environ.get("VQ_NO_TOAST"):      # tests/run_fake.py: no real notifications
        return False
    xml = (f"<toast><visual><binding template='ToastGeneric'><text>{escape(title)}</text>"
           f"<text>{escape(text)}</text></binding></visual></toast>")
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml($env:VQ_TOAST);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:VQ_APP).Show("
        "[Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           env=dict(os.environ, VQ_TOAST=xml, VQ_APP=APP_ID), capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
