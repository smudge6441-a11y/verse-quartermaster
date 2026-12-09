"""Windows only: make the Edge app window look like Verse Quartermaster's own, and keep to one running copy.

Edge owns the window, so Windows shows Edge's icon for it and groups it with Edge on the taskbar. This gives the
window its own taskbar identity (AppUserModelID) and icon, and puts them back if Edge changes them."""

import ctypes
import os
import sys
import threading
import time
import uuid
from ctypes import wintypes

APP_ID = "VerseQuartermaster.App"
TITLE = "Verse Quartermaster"
HERE = os.path.dirname(os.path.abspath(__file__))
WM_GETICON, WM_SETICON, SMTO_ABORTIFHUNG = 0x7F, 0x80, 2
VT_LPWSTR = 31

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
ole32 = ctypes.WinDLL("ole32")
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [ENUM, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
                                       wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.POINTER(wintypes.HICON), ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]


class GUID(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]


def _guid(s):
    return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wintypes.USHORT), ("r", wintypes.USHORT * 3), ("p", ctypes.c_void_p), ("q", ctypes.c_void_p)]


IID_STORE = _guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
FMTID_APP = _guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3")
RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME, MODEL_ID = 2, 3, 4, 5


class _Store:
    """A window's IPropertyStore."""

    def __init__(self, hwnd):
        self.p = ctypes.c_void_p()
        if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(IID_STORE), ctypes.byref(self.p)):
            raise OSError("no property store")
        self.vt = ctypes.cast(self.p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

    def _call(self, index, *types):
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(self.vt[index])

    def get(self, pid):
        v, key = PROPVARIANT(), PROPERTYKEY(FMTID_APP, pid)
        if self._call(5, ctypes.c_void_p, ctypes.c_void_p)(self.p, ctypes.byref(key), ctypes.byref(v)):
            return None
        if v.vt != VT_LPWSTR or not v.p:
            return None
        s = ctypes.wstring_at(v.p)
        ole32.CoTaskMemFree(v.p)
        return s

    def set(self, pid, text):
        buf = ctypes.create_unicode_buffer(text)
        v, key = PROPVARIANT(vt=VT_LPWSTR, p=ctypes.addressof(buf)), PROPERTYKEY(FMTID_APP, pid)
        self._call(6, ctypes.c_void_p, ctypes.c_void_p)(self.p, ctypes.byref(key), ctypes.byref(v))

    def close(self):
        self._call(7)(self.p)     # Commit
        self._call(2)(self.p)     # Release


def _icon_file():
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.normpath(os.path.join(HERE, "..", "windows", "icon.ico"))


def _load(size):
    h = wintypes.HICON()
    n = user32.PrivateExtractIconsW(_icon_file(), 0, size, size, ctypes.byref(h), None, 1, 0)
    return h.value if n == 1 and h.value else None


def windows():
    """The app's windows: Chromium's, titled exactly as the page (a normal tab adds the browser's name)."""
    found = []

    def one(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == TITLE or (buf.value.startswith(TITLE + " by ") and " - " not in buf.value):
                user32.GetClassNameW(hwnd, buf, 256)
                if buf.value.startswith("Chrome_WidgetWin"):
                    found.append(hwnd)
        return True

    cb = ENUM(one)
    user32.EnumWindows(cb, 0)
    return found


def _send(hwnd, msg, w, l):
    r = ctypes.c_size_t()
    user32.SendMessageTimeoutW(hwnd, msg, w, l, SMTO_ABORTIFHUNG, 500, ctypes.byref(r))
    return r.value


def dress(hwnd, icons):
    """Give the window our identity and icons where it doesn't have them. True if anything was set."""
    changed = False
    store = _Store(hwnd)
    try:
        if store.get(MODEL_ID) != APP_ID or store.get(RELAUNCH_ICON) != _icon_file() + ",0":
            store.set(RELAUNCH_ICON, _icon_file() + ",0")
            if getattr(sys, "frozen", False):     # pinned to the taskbar, it starts this app, not Edge
                store.set(RELAUNCH_COMMAND, f'"{sys.executable}"')
                store.set(RELAUNCH_NAME, TITLE)
            store.set(MODEL_ID, APP_ID)
            changed = True
    finally:
        store.close()
    for which, icon in icons.items():
        if icon and _send(hwnd, WM_GETICON, which, 0) != icon:
            _send(hwnd, WM_SETICON, which, icon)
            changed = True
    return changed


def _watch():
    ole32.CoInitializeEx(None, 0)
    icons = {1: _load(256) or _load(32), 0: _load(16)}     # ICON_BIG, ICON_SMALL; kept while we run
    while True:
        try:
            for hwnd in windows():
                dress(hwnd, icons)
        except (OSError, ValueError):
            pass
        time.sleep(1)


def start():
    threading.Thread(target=_watch, daemon=True, name="window-icon").start()


_mutex = None


def only_copy():
    """Whether this is the first copy running (held until it exits)."""
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, "Local\\" + APP_ID)
    return ctypes.get_last_error() != 183     # ERROR_ALREADY_EXISTS
