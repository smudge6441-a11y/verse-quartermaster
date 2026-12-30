"""Ore and salvage sell prices for the data screen's MINING and SALVAGE pages: the best price per SCU for
each commodity, from the trade tab's cache (UEX, with the newer SC Trade Tools reports laid over it and
typo prices dropped, as on the trade tab). When the prices are older than the trade tab's limit and one
of those pages is open, they're fetched again in the background, which updates the cache for both.
What you've seen at terminals yourself (sightings.py) goes over all of them."""
import json
import os
import threading
import time

import sightings
import tradedata

FULL = 6                # stock level (stock.LEVELS) from which a shop hardly takes more
RECENT_S = 48 * 3600    # older reports only count when there are no newer ones


def _read(name):
    """One of VQ's cache files, without fetching: its data, or None."""
    try:
        with open(os.path.join(tradedata.CACHE, name), encoding="utf-8") as f:
            return json.load(f)["data"]
    except (OSError, ValueError, KeyError, AttributeError):
        return None


class OrePrices:
    def __init__(self):
        self.best = {}          # commodity name, lower case -> (best sell price per SCU, terminal name)
        self.rows = {}          # commodity name, lower case -> [(sell price, place, system, reported, stock level, source)]
        self.at = None          # when the prices were fetched (unix time)
        self.source = None      # "Verse Quartermaster"
        self.updating = False
        self._stamp = None      # what was loaded last, to load again only when it changes
        self._lock = threading.Lock()
        self._loading = False

    def get(self, fresh=False):
        """(best, age in seconds or None, source). fresh: fetch again in the background when stale."""
        stamp = self._files_stamp()
        if stamp != self._stamp and not self._loading:
            self._loading = True
            threading.Thread(target=self._load, args=(stamp,), daemon=True).start()
        age = None if self.at is None else time.time() - self.at
        if fresh and tradedata and not self.updating and (age is None or age > tradedata.PRICE_MAX_AGE) \
                and time.time() - getattr(self, "_tried", 0) > 300:   # offline: try again in 5 min
            self._tried = time.time()
            self.updating = True
            threading.Thread(target=self._refresh, daemon=True).start()
        with self._lock:
            return self.best, age, self.source

    def best_now(self, name, system=None, now=None):
        """(sell price, place, when it was reported, source) of the best place in system (any, if None) that isn't
        full, or None. Of two paying the same, the newer report."""
        now = now or time.time()
        with self._lock:
            rows = [r for r in self.rows.get(name.lower(), []) if not system or r[2] == system]
        rows = [r for r in rows if r[4] < FULL] or rows
        rows = [r for r in rows if now - r[3] < RECENT_S] or rows
        r = max(rows, key=lambda r: (r[0], r[3]), default=None)
        return r and (r[0], r[1], r[3], r[5])

    def _files_stamp(self):
        out = [sightings.mtime()]
        for p in ([os.path.join(tradedata.CACHE, n) for n in ("uex_prices3.json", "sctt_listings.json", "terminals2.json",
                                                              "commodities.json")]
                  if tradedata else []):
            try:
                out.append(os.path.getmtime(p))
            except OSError:
                out.append(None)
        return tuple(out)

    def _load(self, stamp):
        try:
            best, at, source, rows = self._from_vq() or ({}, None, None, {})
            with self._lock:
                self.best, self.at, self.source, self.rows = best, at, source, rows
            self._stamp = stamp
        finally:
            self._loading = False

    def _from_vq(self):
        if not tradedata:
            return None
        terms, comms, uex = _read("terminals2.json"), _read("commodities.json"), _read("uex_prices3.json")
        if not (terms and comms and uex):
            return None
        d = tradedata.Data()
        d.terminals, d.commodities = terms, comms
        d.prices = d._merge(uex, _read("sctt_listings.json") or [])
        sightings.apply(d)
        best, rows = {}, {}
        for r in d.prices:
            name = comms[r["commodity"]]["name"].lower()
            if r["sell"] > 0:
                t = terms[r["terminal"]]
                rows.setdefault(name, []).append((r["sell"], (t.get("title") or t["name"]).split(" - ")[-1], t["system"], r["updated"],
                                                  r.get("sell_level", 0), r["source"]))
            if r["sell"] > best.get(name, (0,))[0]:
                best[name] = (r["sell"], terms[r["terminal"]]["name"])
        at = os.path.getmtime(os.path.join(tradedata.CACHE, "uex_prices3.json"))
        return best, at, "Verse Quartermaster", rows

    def _refresh(self):
        """Fetch VQ's price files again (and its terminal and commodity lists when they're a day old)."""
        try:
            t = tradedata
            t._cached("terminals2.json", t.STATIC_MAX_AGE, t._terminals)
            t._cached("commodities.json", t.STATIC_MAX_AGE, t._commodities)
            t._cached("uex_prices3.json", t.PRICE_MAX_AGE, t._uex_prices)
            try:
                t._cached("sctt_listings.json", t.PRICE_MAX_AGE, t._sctt_listings)
            except Exception:
                pass             # SCTT down: UEX alone
        except Exception:
            pass                 # offline: keep what we have
        finally:
            self.updating = False
