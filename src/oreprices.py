"""Ore and salvage sell prices for the data screen's MINING and SALVAGE pages: the best price per SCU for
each commodity, from the trade tab's cache (UEX, with the newer SC Trade Tools reports laid over it and
typo prices dropped, as on the trade tab). When the prices are older than the trade tab's limit and one
of those pages is open, they're fetched again in the background, which updates the cache for both."""
import json
import os
import threading
import time

import tradedata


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

    def _files_stamp(self):
        out = []
        for p in ([os.path.join(tradedata.CACHE, n) for n in ("uex_prices2.json", "sctt_listings.json", "terminals.json",
                                                              "commodities.json")]
                  if tradedata else []):
            try:
                out.append(os.path.getmtime(p))
            except OSError:
                out.append(None)
        return tuple(out)

    def _load(self, stamp):
        try:
            best, at, source = self._from_vq() or ({}, None, None)
            with self._lock:
                self.best, self.at, self.source = best, at, source
            self._stamp = stamp
        finally:
            self._loading = False

    def _from_vq(self):
        if not tradedata:
            return None
        terms, comms, uex = _read("terminals.json"), _read("commodities.json"), _read("uex_prices2.json")
        if not (terms and comms and uex):
            return None
        d = tradedata.Data()
        d.terminals, d.commodities = terms, comms
        rows = d._merge(uex, _read("sctt_listings.json") or [])
        best = {}
        for r in rows:
            name = comms[r["commodity"]]["name"].lower()
            if r["sell"] > best.get(name, (0,))[0]:
                best[name] = (r["sell"], terms[r["terminal"]]["name"])
        at = os.path.getmtime(os.path.join(tradedata.CACHE, "uex_prices2.json"))
        return best, at, "Verse Quartermaster"

    def _refresh(self):
        """Fetch VQ's price files again (and its terminal and commodity lists when they're a day old)."""
        try:
            t = tradedata
            t._cached("terminals.json", t.STATIC_MAX_AGE, t._terminals)
            t._cached("commodities.json", t.STATIC_MAX_AGE, t._commodities)
            t._cached("uex_prices2.json", t.PRICE_MAX_AGE, t._uex_prices)
            try:
                t._cached("sctt_listings.json", t.PRICE_MAX_AGE, t._sctt_listings)
            except Exception:
                pass             # SCTT down: UEX alone
        except Exception:
            pass                 # offline: keep what we have
        finally:
            self.updating = False
