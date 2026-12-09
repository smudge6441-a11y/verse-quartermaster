"""Windows only: the mining and salvage scans in a small box over the game, for players with no second
screen or data screen to show them on.

It stays on top of Star Citizen (in Borderless or Windowed mode: nothing can sit over true fullscreen)
and never takes the game's focus, even when clicked, so the scanner (which only reads the game while
it's in front) carries on. Drag it to move it; where it was left is kept in the settings. Its spot on
the screen is given to the scanner to blank out, so it never reads its own numbers back.

It runs Tk on a thread of its own and asks state() every POLL_MS for what to show:
  None                     hide (the game isn't running, or the overlay is turned off)
  {"scanning": bool, "readings": [{"total": 12720, "names": [[label, colour, type], ...]}, ...]}
  {"price": {...}}         a price check's card (pricecheck.card), or {"price": {"note": ...}}"""

import ctypes
import threading

POLL_MS = 500
SHOW = 4                # readings shown, newest first
BG, FG, MUTED, LINE = "#0d1117", "#e6edf3", "#7d8590", "#30363d"
GREEN, AMBER, BLUE = "#3fb950", "#d29922", "#58a6ff"
ALPHA = 0.88
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST = 0x08000000, 0x00000080, 0x00000008


class ScanOverlay:
    def __init__(self, state, pos=None, save_pos=None):
        """state: () -> what to show (see above). pos: (x, y) screen position to start at, or None for
        the top left. save_pos: (x, y) -> None, called when it's been dragged somewhere new."""
        self.state = state
        self.pos = tuple(pos) if pos else (40, 120)
        self.save_pos = save_pos
        self._rect = None        # its screen rect while it's showing, for the scanner to blank
        self._last = object()
        self._stop = threading.Event()
        self._drag = None
        threading.Thread(target=self._run, name="scan-overlay", daemon=True).start()

    def rect(self):
        """(x0, y0, x1, y1) on the screen while it's showing, else None: the scanner's exclude."""
        return self._rect

    def stop(self):
        self._stop.set()

    # --- the Tk thread from here on: Tk is only ever touched on it

    def _run(self):
        try:
            ctypes.windll.user32.SetProcessDPIAware()    # sharp text; the scanner's capture is aware too
        except (AttributeError, OSError):
            pass
        import tkinter as tk
        self.tk = tk
        root = self.root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)            # no title bar or border
        root.attributes("-topmost", True)
        root.attributes("-alpha", ALPHA)
        root.configure(bg=LINE)
        self.box = tk.Frame(root, bg=BG, padx=10, pady=6)
        self.box.pack(padx=1, pady=1)          # the 1 px edge is root's LINE colour
        self.head = tk.Label(self.box, text="SCAN", bg=BG, fg=MUTED, font=("Segoe UI", 9, "bold"), anchor="w")
        self.head.pack(fill="x")
        self.rows = tk.Frame(self.box, bg=BG)
        self.rows.pack(fill="x")
        for w in (root, self.box, self.head, self.rows):
            self._draggable(w)
        root.geometry(f"+{self.pos[0]}+{self.pos[1]}")
        root.update_idletasks()
        self._no_focus()
        root.after(POLL_MS, self._poll)
        root.mainloop()

    def _no_focus(self):
        """Clicks and drags mustn't take focus off the game; and no taskbar button."""
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        put = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        put(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)

    def _draggable(self, w):
        w.bind("<ButtonPress-1>", self._drag_start)
        w.bind("<B1-Motion>", self._drag_move)
        w.bind("<ButtonRelease-1>", self._drag_end)

    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        if self._drag:
            self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _drag_end(self, e):
        if self._drag:
            self._drag = None
            self.pos = (self.root.winfo_x(), self.root.winfo_y())
            self._update_rect()
            if self.save_pos:
                self.save_pos(self.pos)

    def _update_rect(self):
        r = self.root
        if r.state() == "withdrawn":
            self._rect = None
        else:
            x, y = r.winfo_rootx(), r.winfo_rooty()
            self._rect = (x - 4, y - 4, x + r.winfo_width() + 4, y + r.winfo_height() + 4)

    def _poll(self):
        if self._stop.is_set():
            self._rect = None
            self.root.destroy()
            return
        try:
            show = self.state()
        except Exception:
            show = None
        if show != self._last:
            self._last = show
            self._draw(show)
        self.root.attributes("-topmost", True)   # the game can push itself above on alt-tab
        self.root.after(POLL_MS, self._poll)

    def _draw(self, show):
        tk = self.tk
        if show is None:
            self.root.withdraw()
            self._update_rect()
            return
        for w in self.rows.winfo_children():
            w.destroy()
        if "price" in show:
            self._price(tk, show["price"])
            return self._shown()
        readings = (show.get("readings") or [])[:SHOW]
        self.head.configure(text="SCAN" if show.get("scanning") else "SCAN · waiting for the game",
                            fg=MUTED)
        if not readings:
            self._row(tk, "—", [], MUTED)
        for r in readings:
            self._row(tk, f"{r['total']:,}", r.get("names") or [], FG)
        self._shown()

    def _shown(self):
        self.root.deiconify()
        self.root.update_idletasks()
        self._no_focus()                        # deiconify can reset the style
        self._update_rect()

    def _label(self, parent, text, fg, font, **pack):
        w = self.tk.Label(parent, text=text, bg=BG, fg=fg, font=font, anchor="w", justify="left")
        w.pack(**({"fill": "x", "anchor": "w"} | pack))
        self._draggable(w)
        return w

    def _price(self, tk, c):
        """A price check's card: the item, then where it sells best, where it's cheapest to buy, and the
        player market."""
        self.head.configure(text="PRICE CHECK", fg=BLUE)
        if "note" in c:
            self._label(self.rows, c["note"], MUTED, ("Segoe UI", 10))
            if c.get("seen"):
                self._label(self.rows, f"read: {c['seen']}", MUTED, ("Segoe UI", 8))
            return
        self._label(self.rows, c["name"], FG, ("Segoe UI", 12, "bold"))
        sub = " · ".join(x for x in (c.get("cat"), "closest match" if c.get("closest") else "") if x)
        if sub:
            self._label(self.rows, sub, AMBER if c.get("closest") else MUTED, ("Segoe UI", 8))
        unit = f" /{c['per']}" if c.get("per") else ""
        grid = tk.Frame(self.rows, bg=BG)
        grid.pack(fill="x", anchor="w", pady=(4, 0))
        self._draggable(grid)

        def row(r, what, price, colour, where):
            for col, (text, fg, font, anchor) in enumerate((
                    (what, MUTED, ("Segoe UI", 9), "w"),
                    (f"{price:,.0f}{unit}" if isinstance(price, (int, float)) else price, colour, ("Consolas", 11, "bold"), "e"),
                    (where, MUTED, ("Segoe UI", 9), "w"))):
                w = tk.Label(grid, text=text, bg=BG, fg=fg, font=font, anchor=anchor)
                w.grid(row=r, column=col, sticky="we" if col == 1 else "w", padx=(0 if col == 0 else 8, 0))
                self._draggable(w)

        r = 0
        for i, (price, where) in enumerate(c["sell"]):
            row(r, "Sell" if i == 0 else "", price, GREEN, where)
            r += 1
        for i, (price, where) in enumerate(c["buy"]):
            row(r, "Buy" if i == 0 else "", price, AMBER, where)
            r += 1
        for what, price, cur, posts in c["market"]:
            row(r, what, f"{price:,.0f} {cur}", FG, posts)
            r += 1
        if not r:
            self._label(self.rows, "No shop or player-market prices on UEX", MUTED, ("Segoe UI", 9))

    def _row(self, tk, total, names, colour):
        row = tk.Frame(self.rows, bg=BG)
        row.pack(fill="x", anchor="w")
        tk.Label(row, text=total, bg=BG, fg=colour, font=("Consolas", 11, "bold"), width=7,
                 anchor="e").pack(side="left")
        if not names:
            text, fg = ("unknown" if total != "—" else "no scans yet"), MUTED
        elif len(names) == 1:
            text, fg = names[0][0], "#" + names[0][1]
        else:
            text, fg = " / ".join(n[0] for n in names[:3]) + (" …" if len(names) > 3 else ""), FG
        tk.Label(row, text=text, bg=BG, fg=fg, font=("Segoe UI", 10), anchor="w").pack(side="left", padx=(8, 0))
        for w in row.winfo_children() + [row]:
            self._draggable(w)
