"""Read the blueprints you own off the in-game fabricator screen.

The game keeps no local copy of your blueprint list (the fabricator asks CIG's servers for it), and
mission rewards can grant blueprints without a "Received Blueprint" line in Game.log (the BR-2
Shotgun's magazine, for one), so the fabricator is the only place they all show. With a Fabrication
Kiosk open on its BLUEPRINTS tab, filtered to Owned, the scan:
  - finds the kiosk on screen from its BLUEPRINTS tab and page counter,
  - goes to page 1, hovers every tile and reads the name in its tooltip with Windows' own OCR,
  - clicks the next-page arrow until the counter says it's on the last page.
It only moves and clicks the mouse and looks at the screen: nothing is read from or written to the
game's memory or files. Windows only lets the game take clicks while it's the focused window, so
the scan waits for that (click the fabricator's empty grid once).

Standard library only, like the rest of the app: the screen is captured with GDI through ctypes,
and the OCR is Windows.Media.Ocr in one PowerShell process kept open for the whole scan.

The names read are matched to the wiki's blueprint names (match) and saved in
blueprints-from-fabricator.json (sc-planner folder); owned_blueprints reads them from there."""

import ctypes
import difflib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
from ctypes import wintypes

from crafting import BASE

MEMORY = os.path.join(BASE, "blueprints-from-fabricator.json")
GAME_TITLE = "Star Citizen"

# The kiosk as measured on a 5120x1440 screen (the BLUEPRINTS tab, patch 4.10). The scan finds the
# BLUEPRINTS tab and the page counter on the real screen and maps these through them, so the
# kiosk can be anywhere on screen and any size.
REF_TAB = (1660, 154)                        # centre of the "BLUEPRINTS" tab label
REF_COUNTER = (1800, 1314)                   # centre of the "1/14" page counter
REF_TAB_WIDTH = 136                          # the BLUEPRINTS label's width as OCR reads it (only a rough scale)
TILE_COLS = [1572, 1724, 1876, 2028]         # tile centres across
TILE_Y0, TILE_Y1, TILE_STEP = 420, 1250, 76  # hover rows, half a tile apart so every tile is hit
FIRST_PAGE = (1606, 1314)
NEXT_PAGE = (1910, 1314)
COUNTER_BOX = (1700, 1280, 1900, 1350)
TOOLTIP_REACH = (600, 180)                   # how far right and down of the cursor a tooltip can reach
# A page can hold more rows than the grid shows (page 3 of 14 did), so the grid is scrolled with
# the mouse wheel. GRID_BOX is the visible grid, used to see how far a scroll moved it.
GRID_BOX = (1500, 400, 2090, 1270)
GRID_WHEEL = (2104, 830)                     # on the grid's scrollbar: it scrolls, and no tooltip opens

_win = sys.platform == "win32"
_user = ctypes.windll.user32 if _win else None
_gdi = ctypes.windll.gdi32 if _win else None
# Linux: the game runs under Wine; linux_desk stands in for user32, GDI and Windows' OCR
# (_desk: the Wine helper for mouse, focus and the game's window; _x11: the screen)
_linux = sys.platform.startswith("linux")
_desk = _x11 = None


def _set_cursor(x, y):
    if _linux:
        _desk.move(x, y)
    else:
        _user.SetCursorPos(int(x), int(y))


def _get_cursor():
    if _linux:
        return _desk.pos()
    p = wintypes.POINT()
    _user.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _screen():
    return _desk.screen() if _linux else (_user.GetSystemMetrics(0), _user.GetSystemMetrics(1))


class _MI(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mi", _MI)]


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def _send(flags, dx=0, dy=0, data=0):
    if _linux:
        _desk.send(flags, dx, dy, data)
        return
    i = _INPUT(0, _MI(dx, dy, data & 0xFFFFFFFF, flags, 0, 0))
    _user.SendInput(1, ctypes.byref(i), ctypes.sizeof(i))


class Shot:
    """A screen capture: w x h pixels, BGRA rows top to bottom."""

    def __init__(self, w, h, data):
        self.w, self.h, self.data = w, h, data

    def rgb(self, x, y):
        o = (y * self.w + x) * 4
        d = self.data
        return d[o + 2], d[o + 1], d[o]

    def bmp(self, path):
        """Save as a 32-bit .bmp (bottom-up rows, which every decoder reads)."""
        row = self.w * 4
        rows = b"".join(self.data[y * row:(y + 1) * row] for y in range(self.h - 1, -1, -1))
        head = struct.pack("<2sIHHI", b"BM", 54 + len(rows), 0, 0, 54)
        info = struct.pack("<IiiHHIIiiII", 40, self.w, self.h, 1, 32, 0, len(rows), 2835, 2835, 0, 0)
        with open(path, "wb") as f:
            f.write(head + info + rows)


def capture(x0, y0, x1, y1, scale=1):
    """The screen rectangle (x0, y0)-(x1, y1), optionally scaled up (for OCR of small text)."""
    w, h = max(1, int(x1 - x0)), max(1, int(y1 - y0))
    if _linux:
        import linux_desk
        g = _desk.game()                        # screen pixels to the game window's own
        got = _x11.grab(x0 - g[0], y0 - g[1], w, h) if g else None
        if not got:
            raise RuntimeError("Couldn't read the game's window.")
        return Shot(*(linux_desk.scale_bgra(*got, scale) if scale != 1 else got))
    W, H = int(w * scale), int(h * scale)
    src = _user.GetDC(0)
    mem = _gdi.CreateCompatibleDC(src)
    bmp = _gdi.CreateCompatibleBitmap(src, W, H)
    old = _gdi.SelectObject(mem, bmp)
    try:
        if scale != 1:
            _gdi.SetStretchBltMode(mem, 4)          # HALFTONE: smooth, so OCR sees clean letters
            _gdi.SetBrushOrgEx(mem, 0, 0, None)
        _gdi.StretchBlt(mem, 0, 0, W, H, src, int(x0), int(y0), w, h, 0x00CC0020)
        bih = _BIH(ctypes.sizeof(_BIH), W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(W * H * 4)
        _gdi.GetDIBits(mem, bmp, 0, H, buf, ctypes.byref(bih), 0)
        return Shot(W, H, buf.raw)
    finally:
        _gdi.SelectObject(mem, old)
        _gdi.DeleteObject(bmp)
        _gdi.DeleteDC(mem)
        _user.ReleaseDC(0, src)


# Windows.Media.Ocr, as in refscreen, but kept running: it reads an image path per line on stdin
# and answers with one line per text line (x, y, width, height, text), then a line "<<end>>".
OCR_LOOP_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(); $task.Result }
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
[Console]::OutputEncoding = [Text.Encoding]::UTF8
while ($true) {
  $p = [Console]::In.ReadLine()
  if ($p -eq $null -or $p -eq '') { break }
  $stream = $null; $bmp = $null
  try {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    foreach ($l in $res.Lines) {
      $ws = @($l.Words); $a = $ws[0].BoundingRect; $b = $ws[$ws.Count - 1].BoundingRect
      "{0}`t{1}`t{2}`t{3}`t{4}" -f [int]$a.X, [int]$a.Y, [int]($b.X + $b.Width - $a.X), [int]$a.Height, $l.Text
    }
  } catch { } finally {
    if ($bmp) { $bmp.Dispose() }
    if ($stream) { $stream.Dispose() }
  }
  "<<end>>"
}
"""


class Ocr:
    """One PowerShell running Windows' OCR for the whole scan."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="vq-fab-")
        self.n = 0
        self.p = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", OCR_LOOP_PS],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def read(self, shot):
        """[(x, y, w, h, text)] for each line of text in a Shot (in the shot's own pixels)."""
        # A new file every time: Windows' image decoder can keep an old one mapped for a while,
        # and writing over a mapped file fails (OSError 22), which once stopped a whole scan.
        for _ in range(3):
            self.n += 1
            path = os.path.join(self.dir, f"{self.n}.bmp")
            try:
                shot.bmp(path)
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("couldn't save a screenshot for text recognition")
        self._tidy()
        self.p.stdin.write(path.encode("utf-8") + b"\n")
        self.p.stdin.flush()
        out = []
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError("Windows' text recognition stopped")
            ln = ln.decode("utf-8", "replace").rstrip("\r\n")
            if ln == "<<end>>":
                return out
            bits = ln.split("\t", 4)
            if len(bits) == 5:
                try:
                    out.append((int(bits[0]), int(bits[1]), int(bits[2]), int(bits[3]), bits[4].strip()))
                except ValueError:
                    pass

    def _tidy(self):
        """Delete the screenshots already read; any still held open go on a later try."""
        for f in os.listdir(self.dir):
            try:
                if int(f.split(".")[0]) < self.n - 4:
                    os.remove(os.path.join(self.dir, f))
            except (OSError, ValueError):
                pass

    def close(self):
        try:
            self.p.stdin.write(b"\n")
            self.p.stdin.flush()
            self.p.wait(5)
        except (OSError, subprocess.SubprocessError):
            self.p.kill()
        for f in os.listdir(self.dir):
            try:
                os.remove(os.path.join(self.dir, f))
            except OSError:
                pass
        try:
            os.rmdir(self.dir)
        except OSError:
            pass


def game_window():
    """The game's window handle, or None. (Its title is "Star Citizen " with a trailing space.)"""
    if _linux:
        return _desk.game() is not None and _x11.game() is not None
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        b = ctypes.create_unicode_buffer(64)
        _user.GetWindowTextW(h, b, 64)
        if b.value.strip() == GAME_TITLE and _user.IsWindowVisible(h):
            r = wintypes.RECT()
            _user.GetClientRect(h, ctypes.byref(r))
            if r.right > 800:
                found.append(h)
        return True

    _user.EnumWindows(each, 0)
    return found[0] if found else None


def row_profile(shot):
    """Each row's average brightness: enough to tell how far a grid scrolled."""
    out = []
    for j in range(shot.h):
        o = j * shot.w * 4
        row = shot.data[o:o + shot.w * 4]
        out.append(sum(row[1::4]) / shot.w)        # the green channel, every pixel
    return out


def scroll_shift(before, after, min_overlap=0.2):
    """How many rows the grid moved up between two row profiles (0 if it didn't move),
    or None if they don't line up at all (it moved further than the grid's height)."""
    h = min(len(before), len(after))
    best = (None, 8.0)                              # mean difference must beat this to count
    for s in range(0, int(h * (1 - min_overlap)) + 1):
        n = h - s
        d = sum(abs(before[s + j] - after[j]) for j in range(n)) / n
        if d < best[1]:
            best = (s, d)
    return best[0]


def _teal(r, g, b):
    return r < 30 and g >= 24 and b <= g <= b * 1.25 + 4


def tooltip_box(shot, k=1.0):
    """Where a tooltip is in `shot` (whose top-left is the cursor; tooltips open just below and
    right of it), as (x0, y0, x1, y1), or None if there isn't one. k is the kiosk's scale.

    The tooltip's fill is teal, about (2, 113, 106) on Windows; section headers ("AMMO", "ARMOR")
    are a darker teal, about (1, 96, 91), and mustn't count, or they stretch the box and it's
    rejected. How bright the screen is varies (the game's brightness and gamma, Wine: about half
    that on Linux), so the fill is told by how bright it is next to the rest of the picture: at
    least 1.5x its median (the header is about 1.43x, the tooltip about 1.7x) and within 10% of
    the brightest teal that fills an area (the header is about 0.85 of the tooltip)."""
    pts, greens = [], []
    for j in range(0, shot.h, 2):
        for i in range(0, shot.w, 2):
            r, g, b = shot.rgb(i, j)
            greens.append(g)
            if _teal(r, g, b):
                pts.append((i, j, g))
    if not pts:
        return None
    greens.sort()
    floor = 1.5 * greens[len(greens) // 2]
    # the fill's level: the brightest green that covers a real area (text edges are bright
    # teal too, but few); within 10% of it is fill, which leaves out a header (~15% darker)
    buckets = {}
    for *_, g in pts:
        if g >= floor:
            buckets[g // 4] = buckets.get(g // 4, 0) + 1
    if not buckets:
        return None
    most = max(buckets.values())
    ref = 4 * max(b for b, n in buckets.items() if n >= 0.25 * most) + 2
    keep = [(i, j) for i, j, g in pts if g >= floor and 0.9 * ref <= g <= 1.1 * ref]
    if len(keep) < 800 * k * k:
        return None
    # The tooltip is a solid fill: its box is the rows and columns that are mostly fill, so
    # stray teal nearby (tile outlines, the page buttons' borders) doesn't stretch it, and
    # teal that's only outlines isn't taken for a tooltip at all
    rows, cols = {}, {}
    for i, j in keep:
        rows[j] = rows.get(j, 0) + 1
        cols[i] = cols.get(i, 0) + 1
    rmax, cmax = max(rows.values()), max(cols.values())
    ys = sorted(j for j, n in rows.items() if n >= 0.5 * rmax)
    xs = sorted(i for i, n in cols.items() if n >= 0.5 * cmax)
    box = (xs[0], ys[0], xs[-1] + 2, ys[-1] + 2)
    inside = sum(1 for i, j in keep if box[0] <= i < box[2] and box[1] <= j < box[3])
    area = ((box[2] - box[0]) // 2) * ((box[3] - box[1]) // 2)
    if area <= 0 or inside < 0.55 * area:
        return None
    if box[0] > 90 * k or box[1] > 90 * k or box[2] - box[0] < 80 * k:
        return None
    return box


# what OCR reads for digits in the page counter ("1/1S" is 1/15)
_DIGIT_LOOKALIKES = str.maketrans({"S": "5", "s": "5", "O": "0", "o": "0", "D": "0", "I": "1", "l": "1",
                                   "|": "1", "!": "1", "B": "8", "Z": "2", "z": "2", "G": "6"})


class Scanner:
    def __init__(self, log=print):
        global _desk, _x11
        if _linux:
            import linux_desk
            _desk, _x11 = linux_desk.Wine(), linux_desk.X11()
        else:
            _user.SetProcessDPIAware()
        self.hwnd = game_window()
        if not self.hwnd:
            if _desk:
                _desk.close()
            raise RuntimeError("Star Citizen isn't running (no game window found).")
        self.log = log
        if _linux:
            import linux_desk
            self.ocr = linux_desk.Ocr()
        else:
            self.ocr = Ocr()
        self.k, self.off = 1.0, (0, 0)
        self.found, self.pages = [], 0
        self.on_page = None

    def close(self):
        self.ocr.close()
        if _desk:
            _desk.close()

    def pt(self, x, y):
        """Kiosk coordinates (as measured, see REF_*) to screen pixels."""
        return int(self.off[0] + x * self.k), int(self.off[1] + y * self.k)

    def focused(self):
        if _linux:  # in front for Wine and for the desktop (Wine's own idea can lag the desktop's)
            return _desk.focused() and _x11.active()
        return _user.GetForegroundWindow() == self.hwnd

    def wait_focus(self, timeout=300):
        t = time.time()
        while not self.focused():
            if time.time() - t > timeout:
                raise RuntimeError("Star Citizen never got focus. Click on the fabricator's empty grid, then scan again.")
            time.sleep(0.3)

    def locate(self):
        """Find the kiosk: OCR the whole screen for the BLUEPRINTS tab and the page counter."""
        sw, sh = _screen()
        lines = self.ocr.read(capture(0, 0, sw, sh))
        tabs = [(x + w / 2, y + h / 2) for x, y, w, h, t in lines if t.replace(" ", "").upper() == "BLUEPRINTS"]
        counters = [(x + w / 2, y + h / 2) for x, y, w, h, t in lines
                    if re.fullmatch(r"[\dIl]{1,3}\s*/\s*[\dIl]{1,3}", t)]
        if not counters:
            # The page counter is small, and Tesseract can miss it on the whole screen: the
            # BLUEPRINTS label's width (REF_TAB_WIDTH at scale 1) says roughly where it is, and
            # that patch is read again enlarged
            for (tx, ty), (_, _, w, _, _) in zip(tabs, (l for l in lines
                                                         if l[4].replace(" ", "").upper() == "BLUEPRINTS")):
                k = w / REF_TAB_WIDTH
                cx = tx + (REF_COUNTER[0] - REF_TAB[0]) * k
                cy = ty + (REF_COUNTER[1] - REF_TAB[1]) * k
                if (at := self.counter_at(cx, cy, k)):
                    counters.append(at[1])
        for tab in tabs:
            below = [c for c in counters if c[1] > tab[1]]
            if not below:
                continue
            c = min(below, key=lambda c: abs(c[0] - tab[0]))
            k = (c[1] - tab[1]) / (REF_COUNTER[1] - REF_TAB[1])
            if 0.3 < k < 3:
                self.k = k
                self.off = (tab[0] - REF_TAB[0] * k, tab[1] - REF_TAB[1] * k)
                return
        raise RuntimeError("Couldn't find the fabricator on screen. Open a Fabrication Kiosk on its BLUEPRINTS "
                           "tab, with Show: Owned ticked, and keep Verse Quartermaster's window off it.")

    def hover(self, x, y):
        _set_cursor(*self.pt(x, y))

    def click(self, x, y):
        self.wait_focus()
        sx, sy = self.pt(x, y)
        _set_cursor(sx - 3, sy)
        time.sleep(0.08)
        _send(1, 3, 0)          # a real move, so the game's UI sees the cursor arrive
        time.sleep(0.12)
        _send(2)
        time.sleep(0.1)
        _send(4)

    def wheel(self, notches):
        """Scroll the grid: positive is down."""
        self.wait_focus()
        _set_cursor(*self.pt(*GRID_WHEEL))
        time.sleep(0.1)
        _send(1, 0, 0)                          # a real move, so the game knows where the cursor is
        time.sleep(0.05)
        step = -1 if notches > 0 else 1
        for _ in range(abs(notches)):
            _send(0x0800, data=120 * step)
            time.sleep(0.04)
        time.sleep(0.6)                         # let the list finish its scroll animation

    def grid(self):
        """The visible grid's row profile, with the cursor parked on the scrollbar."""
        x0, y0 = self.pt(*GRID_BOX[:2])
        x1, y1 = self.pt(*GRID_BOX[2:])
        return row_profile(capture(x0, y0, x1, y1, 0.25))

    def calibrate(self):
        """How many wheel notches move the grid about 70% of its height (some overlap, so no
        row is skipped). Measured once, on the first page that scrolls at all."""
        top = self.grid()
        self.wheel(1)
        s = scroll_shift(top, self.grid())
        self.wheel(-1)
        if not s:
            return None                         # this page doesn't scroll (or it can't be told)
        return max(1, int(0.7 * len(top) / s))

    def counter_at(self, cx, cy, k):
        """The page counter read near (cx, cy) on screen: ("3/15", its centre), or None. Tesseract
        reads it only cropped close (the arrow buttons and the cell's borders beside it put it
        off), and each crop can misread a digit ("1/1S"), so a few tight crops around where it
        should be are read and the reading most of them give wins."""
        votes, where = {}, {}
        for dy in (-15, 0, -30, 10, -5):
            x0, y0 = int(cx - 45 * k), int(cy + (dy - 22) * k)
            for x, y, w, h, t in self.ocr.read(capture(x0, y0, int(cx + 45 * k), int(cy + (dy + 22) * k), 3)):
                t = re.sub(r"\s+", "", t).translate(_DIGIT_LOOKALIKES)
                if (m := re.search(r"(\d{1,3})/(\d{1,3})", t)) and 0 < int(m[1]) <= int(m[2]):
                    votes[m[0]] = votes.get(m[0], 0) + 1
                    where.setdefault(m[0], (x0 + (x + w / 2) / 3, y0 + (y + h / 2) / 3))
        if not votes:
            return None
        best = max(votes, key=votes.get)
        return best, where[best]

    def page(self):
        """(current, last) from the page counter, or None if it can't be read."""
        if _linux:
            got = self.counter_at(*self.pt(*REF_COUNTER), self.k)
            txt = got[0] if got else ""
        else:
            x0, y0 = self.pt(*COUNTER_BOX[:2])
            x1, y1 = self.pt(*COUNTER_BOX[2:])
            txt = " ".join(t for *_, t in self.ocr.read(capture(x0, y0, x1, y1, 3)))
        m = re.search(r"([\dIl]+)\s*/\s*([\dIl]+)", txt)
        if not m:
            return None
        num = lambda s: int(s.replace("I", "1").replace("l", "1"))
        return num(m[1]), num(m[2])

    def tooltip(self):
        """The name in the tooltip at the cursor, or None if there's none."""
        x, y = _get_cursor()
        box = tooltip_box(capture(x, y, x + TOOLTIP_REACH[0] * self.k, y + TOOLTIP_REACH[1] * self.k), self.k)
        if not box:
            return None
        if _linux:  # inside the border, as black text on white (see linux_desk.text_shot)
            import linux_desk
            inner = capture(x + box[0] + 3, y + box[1] + 3, x + box[2] - 3, y + box[3] - 3)
            lines = self.ocr.read(Shot(*linux_desk.text_shot(inner.w, inner.h, inner.data)))
        else:
            lines = self.ocr.read(capture(x + box[0], y + box[1], x + box[2], y + box[3], 2))
        return re.sub(r"\s+", " ", " ".join(t for *_, t in lines)).strip() or None

    def scan_page(self):
        names = []
        for x in TILE_COLS:
            for y in range(TILE_Y0, TILE_Y1 + 1, TILE_STEP):
                self.wait_focus()
                self.hover(x, y)
                time.sleep(0.35)
                n = self.tooltip()
                if n and n not in names:
                    names.append(n)
                if n and n not in self.found:
                    self.found.append(n)        # at once, so a scan that stops mid-page keeps it
        return names

    def scan(self):
        self.log("Waiting for Star Citizen: click the fabricator's empty grid, then leave the mouse alone…")
        self.wait_focus()
        time.sleep(0.5)
        self.locate()
        self.click(*FIRST_PAGE)
        time.sleep(1)
        found, pages = self.found, 0        # kept on self so a scan that stops still has its names
        notches = None                      # wheel notches per scroll, once measured
        while True:
            pg = self.page()
            where = f"page {pg[0]} of {pg[1]}" if pg else "the fabricator"
            self.log(f"Reading {where}…")
            self.wheel(-30)                 # start at the top of the page
            for part in range(1, 30):
                for n in self.scan_page():
                    if n not in found:
                        found.append(n)
                if notches is None:
                    notches = self.calibrate()
                    if notches is None:
                        break               # nothing below: next page
                before = self.grid()
                self.wheel(notches)
                if scroll_shift(before, self.grid()) == 0:
                    break                   # it didn't move: that was the bottom
                self.log(f"Reading {where}, further down ({part + 1})…")
            pages += 1
            self.pages = pages
            if self.on_page:
                try:
                    self.on_page()          # save what's read so far, in case the app is closed
                except OSError:
                    pass                    # a failed save mustn't stop the scan; the end saves again
            if not pg or pg[0] >= pg[1] or pages > 60:
                break
            self.click(*NEXT_PAGE)
            time.sleep(1)
            after = self.page()
            if after and after[0] == pg[0]:          # the click didn't take; once more
                self.click(*NEXT_PAGE)
                time.sleep(1.2)
        return found, pages


# OCR confuses look-alike characters, and a modded global.ini puts component tags ("[E-S1]",
# "CSTH-S2-B1") in front of names. So both the OCR text and the wiki names are reduced to a
# "shape" where look-alikes are the same character, and the tag is tried with and without.
_SHAPE = str.maketrans({"l": "1", "i": "1", "|": "1", "!": "1", "o": "0", "g": "9", "b": "8",
                        "s": "5", "z": "2", "“": '"', "”": '"', "’": "'", "�": ""})
_LEAD_JUNK = re.compile(r"^[\d.,\s]+(?=[A-Za-z\[(])")      # a stray "4 " or ".4 " before the name
_TRAIL_JUNK = re.compile(r"\s+[.,]?\d$")                    # a stray " .1" after it
_COUNTER = re.compile(r"\s+\d{1,2}\s*/\s*\d{1,2}$")         # the page counter ("4/14") read along with a tooltip
_CAPS_TAIL = re.compile(r"\s+[A-Z]{4,}$")                   # a scrap of other UI text ("NTAINER")


def shape(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))   # Défiant
    s = s.lower().translate(_SHAPE)
    s = re.sub(r"[^\w\"'()]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _readings(raw):
    s = _COUNTER.sub("", raw.replace("�", "").strip())
    s = re.sub(r"^[-–—•·]+\s*", "", s)                      # a stray dash in front ("- CCIV-S3-AJ 7CA")
    s = _TRAIL_JUNK.sub("", _LEAD_JUNK.sub("", s)).strip()
    s = re.sub(r"^\([A-Z]\)\s*", "", s)                     # "(U) " marker
    out = [s]
    if _CAPS_TAIL.search(s):
        out.append(_CAPS_TAIL.sub("", s))
    for t in list(out):
        words = t.split(" ", 1)
        # The first word is a tag if it has a dash/bracket and a digit-ish, e.g. "CE-S21", "[E-SIJ"
        if re.search(r"[-\[\],]", words[0]) and re.search(r"[\dSIl]", words[0][1:]):
            if len(words) == 2:
                out.append(words[1])
            # ...and sometimes the name is glued on with no space: "[IND-SIGIGuardian"
            m = re.search(r"[A-Z][a-z]{2,}$", words[0])
            if m and m.start() > 2:
                out.append(" ".join([m[0]] + words[1:]))
    return out


def match(raw_names, wiki_names):
    """{wiki name: [the OCR readings that gave it]} for every reading that matches a wiki
    blueprint name closely enough, and the readings that didn't match anything."""
    by_shape = {}
    for n in wiki_names:
        by_shape.setdefault(shape(n), n)
    shapes = list(by_shape)
    # Model codes that start exactly one name ("7CA" of "7CA 'Nargun'"): sometimes only the code
    # is read off a tooltip, and a code that's in one name only can only be that one
    codes = {}
    for k, n in by_shape.items():
        first = k.split(" ")[0]
        if len(first) >= 3 and re.search(r"\d", first) and re.search(r"[a-z]", first):
            codes.setdefault(first, set()).add(n)
    found, unmatched = {}, []
    for raw in raw_names:
        best = (0.0, None)
        for r in _readings(raw):
            k = shape(r)
            if k in by_shape:
                best = (1.0, by_shape[k])
                break
            if len(codes.get(k, ())) == 1:
                best = (1.0, next(iter(codes[k])))
                break
            for m in difflib.get_close_matches(k, shapes, n=3, cutoff=0.8):
                sc = difflib.SequenceMatcher(None, k, m).ratio()
                if sc > best[0]:
                    best = (sc, by_shape[m])
        if best[1] and best[0] >= 0.86:
            found.setdefault(best[1], []).append(raw)
        else:
            unmatched.append(raw)
    return found, unmatched


def load():
    """What the last scan found: {"scanned": time, "names": [wiki names], ...}, or None."""
    path = os.environ.get("VQ_FABRICATOR_JSON") or MEMORY
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d.get("names"), list) else None
    except (OSError, ValueError, AttributeError):
        return None


def save(found, unmatched, pages, partial=False):
    """Save a scan. A full scan replaces the last one; a partial one (it stopped before the last
    page) only adds to it, since what it didn't reach may still be owned."""
    path = os.environ.get("VQ_FABRICATOR_JSON") or MEMORY
    read = {n: list(raws) for n, raws in found.items()}
    if partial:
        old = load() or {}
        for n in old.get("names", []):
            read.setdefault(n, (old.get("read") or {}).get(n, []))
        unmatched = list(dict.fromkeys((old.get("unmatched") or []) + unmatched))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    d = {"scanned": time.strftime("%Y-%m-%d %H:%M"), "pages": pages, "names": sorted(read),
         "read": dict(sorted(read.items())), "unmatched": unmatched}
    if partial:
        d["partial"] = True
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return d


def run(wiki_names, log=print):
    """Scan the fabricator, match what's read to wiki_names and save it. Returns what's saved.
    If the scan stops partway, what it read is still saved (added to the last scan) and the
    error is raised again with a note of how far it got."""
    s = Scanner(log)
    # Each page's names are added to the saved list as soon as it's read, so a scan that's cut off
    # (the app closed, the PC asleep) keeps what it got. The full scan at the end replaces it all.
    s.on_page = lambda: save(*match(s.found, wiki_names), s.pages, partial=True)
    try:
        raw, pages = s.scan()
    except Exception as e:
        if not s.found:
            raise
        found, unmatched = match(s.found, wiki_names)
        save(found, unmatched, s.pages, partial=True)
        raise RuntimeError(f"{e} (after {s.pages} page{'s' if s.pages != 1 else ''}: "
                           f"the {len(found)} blueprints read so far were added to your list)") from e
    finally:
        s.close()
    found, unmatched = match(raw, wiki_names)
    return save(found, unmatched, pages)


if __name__ == "__main__":
    import crafting
    d = crafting.load(False, print)
    out = run({b["name"] for b in d["blueprints"].values()})
    print(f"{len(out['names'])} blueprints over {out['pages']} pages; not matched: {out['unmatched']}")
