"""Linux stand-ins for what fabricator_scan does through user32, GDI and Windows' OCR.

Star Citizen runs under Wine (the LUG Helper's prefix), on a Wayland desktop that won't let one
program move the mouse for another. So:
  - mouse, focus and the game's window go through linux/vq-wine-input.exe, a few lines of user32
    run in the game's own prefix (same wine, same wineserver): SetCursorPos and SendInput reach the
    game exactly as on Windows;
  - the screen is read from the game's XWayland window with libX11 (it runs in X11 mode);
  - the text is read with Tesseract (the tesseract command, e.g. from Homebrew).
Standard library only, like the rest of the app. Coordinates are Wine's screen pixels throughout,
as fabricator_scan uses Windows' screen pixels."""

import array
import ctypes
import ctypes.util
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(HERE, "..", "linux", "vq-wine-input.exe")
PREFIX = os.environ.get("VQ_WINEPREFIX") or os.path.expanduser("~/Games/star-citizen")
TESSERACT = ["tesseract", "/home/linuxbrew/.linuxbrew/bin/tesseract", "/usr/bin/tesseract"]


def wine_binary():
    """The wine the game runs with: sc-launch.sh's wine_path, else the newest runner in the prefix."""
    try:
        with open(os.path.join(PREFIX, "sc-launch.sh"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r'\s*export wine_path="(.*)"\s*$', line)
                if m:
                    path = m[1].replace("$WINEPREFIX", PREFIX).replace("${WINEPREFIX}", PREFIX)
                    if os.path.isfile(os.path.join(path, "wine")):
                        return os.path.join(path, "wine")
    except OSError:
        pass
    runners = sorted(glob.glob(os.path.join(PREFIX, "runners", "*", "bin", "wine")))
    return runners[-1] if runners else shutil.which("wine")


class Pointer:
    """A virtual mouse (uinput). Wine's own SetCursorPos and
    SendInput don't reach the game under Wayland: XWayland refuses to move the pointer, Wine
    snaps back to where the real one is, and the game follows that. The desktop moves its real
    pointer for this device, as for any mouse. Bazzite lets the logged-in user open /dev/uinput
    (it's how Steam Input makes its controllers)."""

    UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045566, 0x40045567
    UI_DEV_SETUP, UI_ABS_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405C5503, 0x401C5504, 0x5501, 0x5502
    EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
    BTN_LEFT, REL_X, REL_Y, REL_WHEEL, ABS_X, ABS_Y = 0x110, 0, 1, 8, 0, 1
    RANGE = 65535

    def __init__(self, screen):
        import fcntl
        import struct
        import time
        self.struct, self.sw, self.sh = struct, screen[0], screen[1]
        try:
            self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            raise RuntimeError(f"Can't make a virtual mouse to drive the game (/dev/uinput: {e.strerror}).") from e
        io = lambda req, arg: fcntl.ioctl(self.fd, req, arg)
        # a plain relative mouse: the game follows relative motion while it holds the pointer,
        # and a device with absolute axes too would be taken for a tablet
        for ev in (self.EV_KEY, self.EV_REL, self.EV_SYN):
            io(self.UI_SET_EVBIT, ev)
        io(self.UI_SET_KEYBIT, self.BTN_LEFT)
        for rel in (self.REL_X, self.REL_Y, self.REL_WHEEL):
            io(self.UI_SET_RELBIT, rel)
        # struct uinput_setup: input_id (bustype BUS_VIRTUAL, vendor, product, version), name[80], ff_effects_max
        io(self.UI_DEV_SETUP, struct.pack("<HHHH80sI", 0x06, 0x1209, 0x5651, 1, b"Verse Quartermaster pointer", 0))
        io(self.UI_DEV_CREATE, 0)
        time.sleep(1.0)                 # the desktop takes a moment to pick up a new device

    def _emit(self, *events):
        data = b"".join(self.struct.pack("<qqHHi", 0, 0, t, c, v) for t, c, v in events)
        os.write(self.fd, data + self.struct.pack("<qqHHi", 0, 0, self.EV_SYN, 0, 0))

    def nudge(self, dx, dy):
        """Relative motion, as a real mouse makes: what the game follows while it holds the
        pointer (a kiosk in use), where an absolute position only nudges it."""
        self._emit((self.EV_REL, self.REL_X, int(dx)), (self.EV_REL, self.REL_Y, int(dy)))

    def button(self, down):
        self._emit((self.EV_KEY, self.BTN_LEFT, 1 if down else 0))

    def wheel(self, notches):
        """Positive is up, as Windows' wheel delta is."""
        self._emit((self.EV_REL, self.REL_WHEEL, notches))

    def close(self):
        import fcntl
        try:
            fcntl.ioctl(self.fd, self.UI_DEV_DESTROY, 0)
        except OSError:
            pass
        os.close(self.fd)


class Wine:
    """vq-wine-input.exe, kept running for the scan."""

    def __init__(self):
        wine = wine_binary()
        if not wine or not os.path.isfile(HELPER):
            raise RuntimeError("Can't reach the game: no Wine runner in the Star Citizen prefix, or "
                               "linux/vq-wine-input.exe is missing.")
        env = dict(os.environ, WINEPREFIX=PREFIX, WINEDEBUG="-all", WINEDLLOVERRIDES="winemenubuilder.exe=d")
        self.p = subprocess.Popen([wine, HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env)
        self.pointer = None             # made on the first move: the scan's virtual mouse
        self.last = None

    def ask(self, line):
        self.p.stdin.write(line.encode() + b"\n")
        self.p.stdin.flush()
        out = self.p.stdout.readline()
        if not out:
            raise RuntimeError("Lost the connection to the game (the Wine helper stopped).")
        return out.decode("utf-8", "replace").strip()

    def game(self):
        """(x, y, w, h) of the game's client area, or None."""
        a = self.ask("game")
        return None if a == "none" else tuple(int(v) for v in a.split())

    def focused(self):
        return self.ask("focused") == "1"

    def screen(self):
        return tuple(int(v) for v in self.ask("screen").split())

    def pos(self):
        return tuple(int(v) for v in self.ask("pos").split())

    def _pointer(self):
        if self.pointer is None:
            self.pointer = Pointer(self.screen())
        return self.pointer

    def move(self, x, y):
        """SetCursorPos, with the virtual mouse (see Pointer). The game holds the pointer while a
        kiosk is in use and follows relative motion, which the desktop accelerates, so it's
        steered there: the distance left, as Wine sees the cursor, until it's within a pixel.
        Wine sees each move a moment later, so it's given time to settle between steps."""
        import time
        p = self._pointer()
        x, y = int(x), int(y)
        self.trace = []
        last = None
        for _ in range(40):
            cx, cy = self.pos()
            if (cx, cy) == last:              # hasn't caught up with the last step yet
                time.sleep(0.04)
                cx, cy = self.pos()
            self.trace.append((cx, cy))
            dx, dy = x - cx, y - cy
            if abs(dx) <= 1 and abs(dy) <= 1:
                break
            # big jumps in steps, and a little under the distance, so acceleration
            # can't fling it past; the last pixels one at a time
            step = max(abs(dx), abs(dy))
            f = min(0.8, 300 / step) if step > 4 else 1.0
            p.nudge(round(dx * f) or (dx > 0) - (dx < 0), round(dy * f) or (dy > 0) - (dy < 0))
            last = (cx, cy)
            time.sleep(0.06)
        self.last = (x, y)

    def send(self, flags, dx=0, dy=0, data=0):
        """SendInput's mouse flags (MOUSEEVENTF_*), with the virtual mouse."""
        p = self._pointer()
        if flags & 0x0001:                              # MOVE
            if flags & 0x8000:                          # ABSOLUTE, 0-65535 across the screen
                sw, sh = self.screen()
                x, y = dx * (sw - 1) / 65535, dy * (sh - 1) / 65535
                self.move(x, y)
            else:                                       # a small real move ("so the UI sees it")
                p.nudge(dx, dy)
                self.last = None
        if flags & 0x0002:                              # LEFTDOWN
            p.button(True)
        if flags & 0x0004:                              # LEFTUP
            p.button(False)
        if flags & 0x0800:                              # WHEEL: 120 a notch, positive is up
            p.wheel(int(data) // 120 if data else 0)

    def close(self):
        if self.pointer:
            self.pointer.close()
            self.pointer = None
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except (OSError, subprocess.SubprocessError):
            self.p.kill()


class _XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


class X11:
    """The game's XWayland window, read back with libX11."""

    def __init__(self):
        c = ctypes
        lib = c.CDLL(c.util.find_library("X11") or "libX11.so.6")
        lib.XOpenDisplay.restype = c.c_void_p
        lib.XOpenDisplay.argtypes = [c.c_char_p]
        lib.XDefaultRootWindow.restype = c.c_ulong
        lib.XDefaultRootWindow.argtypes = [c.c_void_p]
        lib.XInternAtom.restype = c.c_ulong
        lib.XInternAtom.argtypes = [c.c_void_p, c.c_char_p, c.c_int]
        lib.XGetWindowProperty.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_long, c.c_long, c.c_int, c.c_ulong,
                                           c.POINTER(c.c_ulong), c.POINTER(c.c_int), c.POINTER(c.c_ulong),
                                           c.POINTER(c.c_ulong), c.POINTER(c.c_void_p)]
        lib.XFree.argtypes = [c.c_void_p]
        lib.XGetImage.restype = c.c_void_p
        lib.XGetImage.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_int, c.c_uint, c.c_uint, c.c_ulong, c.c_int]
        lib.XDestroyImage.argtypes = [c.c_void_p]
        lib.XTranslateCoordinates.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_int, c.c_int,
                                              c.POINTER(c.c_int), c.POINTER(c.c_int), c.POINTER(c.c_ulong)]
        # a window can go between finding and reading it: Xlib's default handler would end the app
        self._handler = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)(lambda d, e: 0)
        lib.XSetErrorHandler.argtypes = [c.c_void_p]
        lib.XSetErrorHandler(c.cast(self._handler, c.c_void_p))
        self.lib = lib
        self.dpy = lib.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("No X display to read the game from (DISPLAY isn't set).")
        self.root = lib.XDefaultRootWindow(self.dpy)
        self.win = None

    def _prop(self, win, name, length=4096):
        c = self.c = ctypes
        atom = self.lib.XInternAtom(self.dpy, name, False)
        kind, fmt, n, after, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        if self.lib.XGetWindowProperty(self.dpy, win, atom, 0, length, False, 0, c.byref(kind), c.byref(fmt),
                                       c.byref(n), c.byref(after), c.byref(data)) != 0 or not data.value:
            return None, 0, 0
        try:
            size = {8: 1, 16: c.sizeof(c.c_short), 32: c.sizeof(c.c_long)}.get(fmt.value, 1)
            return c.string_at(data.value, n.value * size), fmt.value, n.value
        finally:
            self.lib.XFree(data)

    def _windows(self, raw, n):
        w = ctypes.sizeof(ctypes.c_long)
        return [int.from_bytes(raw[i * w:(i + 1) * w], sys.byteorder) for i in range(n)]

    def _is_sc(self, win):
        cls, _, _ = self._prop(win, b"WM_CLASS")
        return bool(cls) and b"starcitizen.exe" in cls.lower()

    def game(self):
        """The game's X window: the active one if it's the game, else any in the client list."""
        if self.win:
            return self.win
        raw, fmt, n = self._prop(self.root, b"_NET_ACTIVE_WINDOW")
        cands = self._windows(raw, n) if raw and fmt == 32 else []
        raw, fmt, n = self._prop(self.root, b"_NET_CLIENT_LIST")
        cands += self._windows(raw, n) if raw and fmt == 32 else []
        self.win = next((w for w in cands if w and self._is_sc(w)), None)
        return self.win

    def active(self):
        raw, fmt, n = self._prop(self.root, b"_NET_ACTIVE_WINDOW")
        win = self._windows(raw, n)[0] if raw and fmt == 32 and n else 0
        return bool(win) and win == self.game()

    def grab(self, x, y, w, h):
        """BGRA bytes of the game window's (x, y, w, h), in window pixels, or None."""
        win = self.game()
        if not win or w <= 0 or h <= 0:
            return None
        p = self.lib.XGetImage(self.dpy, win, int(x), int(y), int(w), int(h), 0xFFFFFFFF, 2)  # ZPixmap
        if not p:
            return None
        try:
            im = _XImage.from_address(p)
            if im.bits_per_pixel != 32:
                return None
            row = im.width * 4
            raw = ctypes.string_at(im.data, im.bytes_per_line * im.height)
            if im.bytes_per_line != row:
                raw = b"".join(raw[j * im.bytes_per_line:j * im.bytes_per_line + row] for j in range(im.height))
            data = bytearray(raw)
            data[3::4] = b"\xff" * (len(data) // 4)     # X leaves alpha 0: opaque, or a decoder sees nothing
            return im.width, im.height, bytes(data)
        finally:
            self.lib.XDestroyImage(p)


def scale_bgra(w, h, data, scale):
    """Nearest-neighbour resize of BGRA rows: up by a whole factor, or down (0.25: every 4th pixel)."""
    px = array.array("I")
    px.frombytes(data)
    if scale >= 1:
        s = int(round(scale))
        out = array.array("I")
        for j in range(h):
            row = px[j * w:(j + 1) * w]
            wide = array.array("I", (p for p in row for _ in range(s)))
            for _ in range(s):
                out.extend(wide)
        return w * s, h * s, out.tobytes()
    step = max(1, int(round(1 / scale)))
    out = array.array("I")
    for j in range(0, h, step):
        out.extend(px[j * w:(j + 1) * w:step])
    return len(range(0, w, step)), len(range(0, h, step)), out.tobytes()


def text_shot(w, h, data, scale=3, pad=24):
    """A tooltip's inside made easy for Tesseract: its white text black on white, enlarged,
    with a margin (with no margin it misreads the first word of each line; white on teal it
    drops whole lines). The cut between text and fill is halfway from the fill to white, as
    the fill's brightness varies with the game's settings. Returns (w, h, BGRA bytes)."""
    greens = sorted(data[1::4])
    cut = (greens[len(greens) // 2] + 255) / 2          # the fill is most of it
    lut = bytes(0 if g > cut else 255 for g in range(256))
    grey = data[1::4].translate(lut)
    out = bytearray(len(data))
    out[0::4] = out[1::4] = out[2::4] = grey
    out[3::4] = b"\xff" * (len(data) // 4)
    w, h, d = scale_bgra(w, h, bytes(out), scale)
    white = b"\xff" * 4
    W = w + 2 * pad
    rows = [white * W] * pad + [white * pad + d[y * w * 4:(y + 1) * w * 4] + white * pad for y in range(h)]
    rows += [white * W] * pad
    return W, h + 2 * pad, b"".join(rows)


def tesseract():
    for t in TESSERACT:
        p = shutil.which(t) if os.sep not in t else (t if os.path.isfile(t) else None)
        if p:
            return p
    return None


class Ocr:
    """Tesseract with the Windows scanner's Ocr.read: [(x, y, w, h, text)] per line of text."""

    def __init__(self):
        self.exe = tesseract()
        if not self.exe:
            raise RuntimeError("Text recognition needs Tesseract: install it (brew install tesseract).")
        self.dir = tempfile.mkdtemp(prefix="vq-fab-")
        self.n = 0

    def read(self, shot):
        self.n += 1
        path = os.path.join(self.dir, f"{self.n % 8}.bmp")
        shot.bmp(path)
        # a whole screen is sparse text; a strip (the page counter) is one line; a tooltip a block
        psm = "11" if shot.w * shot.h > 2_000_000 else "7" if shot.h < 120 else "6"
        try:
            r = subprocess.run([self.exe, path, "stdout", "--psm", psm, "--dpi", "300", "tsv"],
                               capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError(f"Tesseract failed ({e.__class__.__name__})") from e
        lines = {}
        for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
            f = row.split("\t")
            if len(f) < 12 or f[0] != "5" or not f[11].strip():
                continue
            try:
                key = (int(f[2]), int(f[3]), int(f[4]))
                lines.setdefault(key, []).append((int(f[6]), int(f[7]), int(f[8]), int(f[9]), f[11].strip()))
            except ValueError:
                continue
        out = []
        for _, words in sorted(lines.items()):
            a, b = words[0], words[-1]
            out.append((a[0], a[1], b[0] + b[2] - a[0], a[3], " ".join(w[4] for w in words)))
        return out

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)
