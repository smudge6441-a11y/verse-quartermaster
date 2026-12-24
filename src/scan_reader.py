"""Mining and salvage scan signatures read off the game's screen, for the data screen's MINING and
SALVAGE pages.

When you ping and look at rocks, the game puts a small box on each with its RS signature ("12,720").
The game doesn't log these or send them in telemetry, so the screen is the only place they show.
This reads them:
  - the picture comes from the game's XWayland window with libX11 (Star Citizen runs in Wine's X11
    mode; in Wine's Wayland mode, used for HDR, there's no X window to read);
  - the boxes are found by shape, small straight-edged boxes brighter than what's behind them,
    whatever colour your ship's HUD is (Pillow, no numpy);
  - each box is zoomed in on and read several ways by Tesseract, all in one call per pass;
  - a number counts once most readings of that box agree on it, and only if it's a real signature
    (signatures.json, through the names function given).
It only looks while the game is the window in front, and only at the middle 16:9 above the
dashboard. Nothing is saved but the last capture with a reading (last-scan.png), for checking a
misread, unless debug_dir is set: then every few seconds it keeps the capture, the boxes it found and
what Tesseract read (the last 60), for tuning the reader. Needs Pillow and the tesseract command (see parts.py)."""

import collections
import contextlib
import ctypes
import ctypes.util
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import parts

TESSERACT = ["tesseract", "/home/linuxbrew/.linuxbrew/bin/tesseract", "/usr/bin/tesseract"]

# An RS number as the scan markers show it ("12,720"); OCR may put a space after the comma, or
# read the comma as a space
SCAN_NUMBER = re.compile(r"(?<![\d,])(\d{1,3}(?:(?:, ?| )\d{3})+)(?![\d,])")
# Letters OCR mistakes for digits, fixed only inside number-like words
OCR_DIGITS = str.maketrans("OoDQlI|!SBZ", "00001111582")


def tesseract():
    for t in TESSERACT:
        p = shutil.which(t) if os.sep not in t else (t if os.path.isfile(t) else None)
        if p:
            return p
    return None


def why_not():
    """Why scans can't be read here, or None if they can."""
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        return "needs Pillow: run the app with --setup"
    if not tesseract():
        return "needs Tesseract: run the app with --setup"
    if not os.environ.get("DISPLAY"):
        return "no X display to read the game from"
    if not (ctypes.util.find_library("X11") or os.path.exists("/usr/lib64/libX11.so.6")):
        return "needs libX11"
    return None


# ---------------------------------------------------------------- the game's window

class _XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


# Kept for as long as the app runs: Xlib holds on to it after a window is closed
_no_error = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda d, e: 0)


class GameWindow:
    """Star Citizen's XWayland window, read back with libX11."""

    def __init__(self):
        c = ctypes
        lib = c.CDLL(c.util.find_library("X11") or "libX11.so.6")
        lib.XOpenDisplay.restype = c.c_void_p
        lib.XOpenDisplay.argtypes = [c.c_char_p]
        lib.XCloseDisplay.argtypes = [c.c_void_p]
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
        lib.XGetGeometry.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(c.c_ulong), c.POINTER(c.c_int),
                                     c.POINTER(c.c_int), c.POINTER(c.c_uint), c.POINTER(c.c_uint),
                                     c.POINTER(c.c_uint), c.POINTER(c.c_uint)]
        # a window can go between finding and reading it: Xlib's default handler would end the app
        lib.XSetErrorHandler.argtypes = [c.c_void_p]
        lib.XSetErrorHandler(c.cast(_no_error, c.c_void_p))
        self.lib = lib
        self.dpy = lib.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("no X display to read the game from")
        self.root = lib.XDefaultRootWindow(self.dpy)
        self.win = None

    def close(self):
        if self.dpy:
            self.lib.XCloseDisplay(self.dpy)
            self.dpy = None

    def _prop(self, win, name, length=4096):
        c = ctypes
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

    @staticmethod
    def _ids(raw, n):
        w = ctypes.sizeof(ctypes.c_long)
        return [int.from_bytes(raw[i * w:(i + 1) * w], sys.byteorder) for i in range(n)]

    def _is_sc(self, win):
        cls, _, _ = self._prop(win, b"WM_CLASS")
        return bool(cls) and b"starcitizen.exe" in cls.lower()

    def active(self):
        """The game's window if it's the one in front, else None."""
        raw, fmt, n = self._prop(self.root, b"_NET_ACTIVE_WINDOW")
        win = self._ids(raw, n)[0] if raw and fmt == 32 and n else 0
        if not win:
            return None
        if win != self.win:
            self.win = win if self._is_sc(win) else None
        return self.win if win == self.win else None

    def size(self, win):
        c = ctypes
        root, x, y, w, h, bw, depth = c.c_ulong(), c.c_int(), c.c_int(), c.c_uint(), c.c_uint(), c.c_uint(), c.c_uint()
        if not self.lib.XGetGeometry(self.dpy, win, c.byref(root), c.byref(x), c.byref(y), c.byref(w), c.byref(h),
                                     c.byref(bw), c.byref(depth)):
            return None
        return w.value, h.value

    def grab(self, win, x, y, w, h):
        """A PIL RGB image of the window's (x, y, w, h), in window pixels, or None."""
        from PIL import Image
        p = self.lib.XGetImage(self.dpy, win, int(x), int(y), int(w), int(h), 0xFFFFFFFF, 2)  # ZPixmap
        if not p:
            return None
        try:
            im = _XImage.from_address(p)
            if im.bits_per_pixel != 32:
                return None
            raw = ctypes.string_at(im.data, im.bytes_per_line * im.height)
            return Image.frombuffer("RGB", (im.width, im.height), raw, "raw", "BGRX", im.bytes_per_line, 1).copy()
        finally:
            self.lib.XDestroyImage(p)


# ---------------------------------------------------------------- finding and reading the markers

def find_boxes(img, window_h):
    """Where scan markers may be in an RGB image: small straight-edged boxes brighter than what's
    behind them, as (x0, y0, x1, y1), whatever their colour."""
    from PIL import ImageChops, ImageFilter
    grey = img.convert("L")
    # 12: some markers' see-through boxes are only a little brighter than space
    raised = ImageChops.subtract(grey, grey.filter(ImageFilter.BoxBlur(30))).point(lambda v: 255 if v > 12 else 0)
    # close the holes the digits' dark outlines leave in the box
    raised = raised.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    w, h = raised.size
    data = raised.tobytes()
    run = re.compile(rb"\xff{30,500}")
    # follow each row's runs down the image; a box's runs keep the same ends
    done, open_ = [], []          # [x0, x1, y0, y1]
    for y in range(h):
        still = []
        for m in run.finditer(data, y * w, (y + 1) * w):
            s, e = m.start() - y * w, m.end() - y * w
            for o in open_:
                if o[3] == y - 1 and abs(o[0] - s) <= 3 and abs(o[1] - e) <= 3:
                    o[3] = y
                    still.append(o)
                    break
            else:
                still.append([s, e, y, y])
        done += [o for o in open_ if o not in still]
        open_ = still
    lo, hi = window_h * 0.008, window_h * 0.035
    return [(x0, y0, x1, y1 + 1) for x0, x1, y0, y1 in done + open_
            if lo <= y1 - y0 + 1 <= hi and 2.5 <= (x1 - x0) / (y1 - y0 + 1) <= 12]


def variants(img, box):
    """A marker's number made easy for Tesseract, several ways: dark digits on white, enlarged. The pin
    icon on its left is cut off (OCR reads it as a 1: 7,200 for 17,200); where it ends varies, so it's
    cut at two places."""
    from PIL import Image, ImageOps
    x0, y0, x1, y1 = box
    h = y1 - y0
    out = []
    for skip in (1.5, 1.1):
        crop = img.crop((int(x0 + skip * h), y0 - 3, x1 + 3, y1 + 3))
        grey = ImageOps.autocontrast(crop.convert("L"), cutoff=2)
        # red keeps the white digits apart from a coloured box
        red = ImageOps.autocontrast(crop.getchannel("R"), cutoff=2)
        for pic, scale, cut in ((grey, 4, None), (red, 4, None), (grey, 3, 160), (red, 5, 160)):
            big = pic.resize((max(1, crop.width * scale), max(1, crop.height * scale)), Image.LANCZOS)
            if cut:
                big = big.point(lambda v, c=cut: 255 if v > c else 0)
            out.append(ImageOps.invert(big))
    return out


def ocr_lines(exe, pictures, gap=36):
    """Tesseract's text for each picture, all read in one call: they're stacked on a white page with
    space between, and each word goes to the picture it's on. Returns [text] in order."""
    from PIL import Image
    if not pictures:
        return []
    width = max(p.width for p in pictures) + 2 * gap
    height = sum(p.height + gap for p in pictures) + gap
    page = Image.new("L", (width, height), 255)
    spans, y = [], gap
    for p in pictures:
        page.paste(p, (gap, y))
        spans.append((y - gap // 2, y + p.height + gap // 2))
        y += p.height + gap
    buf = io.BytesIO()
    page.save(buf, "PNG")
    r = subprocess.run([exe, "stdin", "stdout", "--psm", "11", "--dpi", "300", "-c",
                        "tessedit_char_whitelist=0123456789,", "tsv"],
                       input=buf.getvalue(), capture_output=True, timeout=20, env=parts.tess_env())
    words = [[] for _ in pictures]
    for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        try:
            left, top, hgt = int(f[6]), int(f[7]), int(f[9])
        except ValueError:
            continue
        mid = top + hgt / 2
        for i, (a, b) in enumerate(spans):
            if a <= mid < b:
                words[i].append((left, f[11].strip()))
                break
    return [" ".join(t for _, t in sorted(ws)) for ws in words]


def totals_in(text, known):
    """The RS totals in a line of OCR text for which known(total) is true."""
    text = " ".join(w.translate(OCR_DIGITS) if sum(c.isdigit() for c in w) >= 2 else w for w in text.split())
    return {t for m in SCAN_NUMBER.finditer(text) if known(t := int(re.sub(r"\D", "", m[1])))}


# ---------------------------------------------------------------- the reader

class ScanReader:
    """Reads the scan markers about once a second while it's started and the game is in front. A
    marker's readings add up over VOTE_S, followed by where it is on screen; a total counts when most
    of them agree on it, and stays HOLD_S after it was last seen."""

    INTERVAL_S = 1.0
    HOLD_S = 10
    VOTE_S = 6
    AREA = (0.04, 0.70)      # top and bottom of the area read, as parts of the window height
    MAX_BOXES = 10           # boxes read per pass

    def __init__(self, known, save_dir=None, log=print):
        self.known = known           # total -> True if it's a real signature
        self.save_dir = save_dir     # where last-scan.png goes, or None
        self.debug_dir = None        # set: keep captures and readings there
        self.last = ([], [])         # the last pass's boxes, and Tesseract's text for each box
        self.log = log
        self.seen = {}               # total -> monotonic time last seen (confirmed)
        self.tracks = []             # [x, y, deque of (time, total)]
        self.state = "off"           # off, waiting (game not in front), reading, or a problem
        self.stop_event = threading.Event()
        self.thread = None
        self.lock = threading.Lock()

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive() and not self.stop_event.is_set())

    def start(self):
        if self.running:
            return
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(self.stop_event,), name="scan-reader", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.state = "off"
        with self.lock:
            self.seen.clear()
            self.tracks = []

    def totals(self):
        """The totals seen in the last HOLD_S, newest first."""
        now = time.monotonic()
        with self.lock:
            return [t for t, at in sorted(self.seen.items(), key=lambda kv: -kv[1]) if now - at < self.HOLD_S]

    def _run(self, stop):
        with contextlib.suppress(OSError, AttributeError):     # the game comes first
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
        problem = why_not()
        if problem:
            self.state = problem
            self.log(f"scan reader: {problem}")
            return
        exe = tesseract()
        try:
            game = GameWindow()
        except Exception as e:
            self.state = str(e)
            self.log(f"scan reader: {e}")
            return
        saved, said, debugged, n = 0, None, 0, 0
        try:
            while not stop.wait(self.INTERVAL_S):
                try:
                    img, window_h = self._grab(game)
                    if img is None:
                        self.state = "waiting"
                        continue
                    self.state = "reading"
                    markers = self._read(exe, img, window_h)
                except Exception as e:
                    markers, img = [], None
                    if repr(e) != said:          # said once, not every second
                        said = repr(e)
                        self.log(f"scan reader: {said}")
                    continue
                now = time.monotonic()
                totals = self._settle(markers, now, window_h)
                if self.debug_dir and now - debugged > 3:
                    debugged, n = now, n + 1
                    with contextlib.suppress(OSError):
                        self._debug(img, totals, n % 60)
                if totals and markers and self.save_dir and now - saved > 15:
                    saved = now
                    with contextlib.suppress(OSError):
                        os.makedirs(self.save_dir, exist_ok=True)
                        img.save(os.path.join(self.save_dir, "last-scan.png"))
                        with open(os.path.join(self.save_dir, "last-scan.txt"), "w") as f:
                            f.write(" ".join(f"{t:,}" for t in sorted(totals)) + "\n")
                with self.lock:
                    for t in totals:
                        self.seen[t] = now
        finally:
            game.close()

    def _grab(self, game):
        """(the middle 16:9 of the game's window above the dashboard, the window's height), or
        (None, 0) when the game isn't in front."""
        win = game.active()
        size = game.size(win) if win else None
        if not size or size[0] < 100 or size[1] < 100:
            return None, 0
        w, h = size
        cw = min(w, h * 16 // 9)
        y0 = int(h * self.AREA[0])
        return game.grab(win, (w - cw) // 2, y0, cw, int(h * self.AREA[1]) - y0), h

    def _read(self, exe, img, window_h):
        """[(x, y, Counter of total: readings)] for each marker box in img."""
        boxes = find_boxes(img, window_h)[:self.MAX_BOXES]
        pics, owner = [], []
        for i, box in enumerate(boxes):
            for p in variants(img, box):
                pics.append(p)
                owner.append(i)
        readings = [collections.Counter() for _ in boxes]
        texts = [[] for _ in boxes]
        for i, text in zip(owner, ocr_lines(exe, pics)):
            texts[i].append(text)
            readings[i].update(totals_in(text, self.known))
        self.last = (boxes, texts)
        return [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, r) for b, r in zip(boxes, readings) if r]

    def _debug(self, img, totals, n):
        """Keep this pass for tuning: the capture, the same with the boxes found drawn on, and what was read."""
        import json
        from PIL import ImageDraw
        os.makedirs(self.debug_dir, exist_ok=True)
        boxes, texts = self.last
        img.save(os.path.join(self.debug_dir, f"{n:02d}.png"))
        marked = img.copy()
        draw = ImageDraw.Draw(marked)
        for b in boxes:
            draw.rectangle(b, outline=(255, 0, 255))
        marked.save(os.path.join(self.debug_dir, f"{n:02d}-boxes.png"))
        with open(os.path.join(self.debug_dir, f"{n:02d}.json"), "w") as f:
            json.dump({"time": time.strftime("%H:%M:%S"), "boxes": boxes, "read": texts,
                       "confirmed": sorted(totals)}, f)

    def _settle(self, markers, now, window_h):
        """The totals confirmed now. Only a total most readings of a marker agree on counts: a 1/7 or
        3/8 mix-up can turn one real signature into another (4,210 Quartz, 4,270 Iron)."""
        reach = window_h * 0.05      # how far a marker may move between passes
        # each marker to its own track: the closest pairs first, and a track taken by one marker can't take
        # another (markers on a cluster of rocks sit closer together than reach)
        pairs = sorted((abs(t[0] - m[0]) + abs(t[1] - m[1]), i, j) for i, m in enumerate(markers)
                       for j, t in enumerate(self.tracks))
        mine, taken = {}, set()
        for d, i, j in pairs:
            if d <= reach and i not in mine and j not in taken:
                mine[i] = self.tracks[j]
                taken.add(j)
        for i, (x, y, readings) in enumerate(markers):
            track = mine.get(i)
            if track is None:
                track = [x, y, collections.deque()]
                self.tracks.append(track)
            track[0], track[1] = x, y
            track[2].extend((now, t) for t, n in readings.items() for _ in range(n))
        totals = set()
        for track in self.tracks:
            while track[2] and now - track[2][0][0] > self.VOTE_S:
                track[2].popleft()
            ranked = collections.Counter(t for _, t in track[2]).most_common(2)
            if ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > 1.5 * ranked[1][1]):
                totals.add(ranked[0][0])
        self.tracks = [t for t in self.tracks if t[2]]
        return totals
