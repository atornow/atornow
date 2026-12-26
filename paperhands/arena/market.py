"""Prices and the tradable universe.

Two interchangeable sources return the same thing: raw (as-traded) daily bars
plus dividends and splits by ex-date. Alpaca is used when keys are present.
"""
import os
from datetime import date, datetime, timedelta

from . import net
from .calendar import ET


class DataNotReady(Exception):
    pass


def _finish(rows, divs, splits):
    """rows: sorted [(date, o, h, l, c, v)] -> bars with adv, div, split attached."""
    out = []
    for i, (d, o, h, l, c, v) in enumerate(rows):
        past = rows[max(0, i - 20):i] or [rows[i]]
        out.append({"date": d, "open": o, "high": h, "low": l, "close": c, "volume": v,
                    "adv": sum(r[4] * r[5] for r in past) / len(past),
                    "div": divs.get(d, 0.0), "split": splits.get(d, 1.0)})
    return out


class Yahoo:
    name = "yahoo"
    URL = "https://query1.finance.yahoo.com/v8/finance/chart/"

    def history(self, symbols, start):
        out = {}
        for s in symbols:
            try:
                out[s] = self.parse(net.get_json(self.URL + s.replace(".", "-"), gap=1.0, params={
                    "period1": int(datetime.combine(start, datetime.min.time(), ET).timestamp()),
                    "period2": int(datetime.now(ET).timestamp()) + 86400, "interval": "1d", "events": "div,splits"}))
            except net.urllib.error.HTTPError as e:
                if e.code not in (400, 404):
                    raise
        return out

    @staticmethod
    def parse(doc):
        res = doc["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        day = lambda t: datetime.fromtimestamp(t, ET).date().isoformat()
        ev = res.get("events", {})
        splits = {day(e["date"]): e["numerator"] / e["denominator"] for e in ev.get("splits", {}).values()}
        divs = {}
        for e in ev.get("dividends", {}).values():
            divs[day(e["date"])] = divs.get(day(e["date"]), 0) + e["amount"]
        # Yahoo restates history for later splits. Undo that to get as-traded prices.
        def undo(d):
            f = 1.0
            for sd, r in splits.items():
                if sd > d:
                    f *= r
            return f
        rows = {}
        for t, o, h, l, c, v in zip(res.get("timestamp", []), q["open"], q["high"], q["low"], q["close"], q["volume"]):
            if None not in (o, h, l, c) and v is not None:
                f = undo(day(t))
                rows[day(t)] = (day(t), o * f, h * f, l * f, c * f, v / f)
        return _finish([rows[d] for d in sorted(rows)], {d: a * undo(d) for d, a in divs.items()}, splits)


class Alpaca:
    name = "alpaca"
    HOST = "https://data.alpaca.markets"

    def __init__(self, key, secret):
        self.h = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def _pages(self, path, params):
        while True:
            doc = net.get_json(self.HOST + path, params=params, headers=self.h, gap=0.35)
            yield doc
            if not doc.get("next_page_token"):
                return
            params = {**params, "page_token": doc["next_page_token"]}

    def history(self, symbols, start):
        out = {}
        symbols = sorted(set(symbols))
        for i in range(0, len(symbols), 100):
            chunk = ",".join(symbols[i:i + 100])
            rows, divs, splits = {}, {}, {}
            for doc in self._pages("/v2/stocks/bars", {"symbols": chunk, "timeframe": "1Day", "start": start.isoformat(),
                                                       "adjustment": "raw", "feed": "sip", "limit": 10000}):
                for s, bars in (doc.get("bars") or {}).items():
                    for x in bars:
                        d = datetime.fromisoformat(x["t"].replace("Z", "+00:00")).astimezone(ET).date().isoformat()
                        rows.setdefault(s, []).append((d, x["o"], x["h"], x["l"], x["c"], x["v"]))
            today = datetime.now(ET).date().isoformat()
            for doc in self._pages("/v1/corporate-actions", {"symbols": chunk, "types": "cash_dividend,forward_split,reverse_split",
                                                             "start": start.isoformat(), "end": today, "limit": 1000}):
                ca = doc.get("corporate_actions") or {}
                for a in ca.get("cash_dividends", []):
                    m = divs.setdefault(a["symbol"], {})
                    m[a["ex_date"]] = m.get(a["ex_date"], 0) + float(a["rate"])
                for a in ca.get("forward_splits", []) + ca.get("reverse_splits", []):
                    splits.setdefault(a["symbol"], {})[a["ex_date"]] = float(a["new_rate"]) / float(a["old_rate"])
            for s, r in rows.items():
                out[s] = _finish(sorted(r), divs.get(s, {}), splits.get(s, {}))
        return out


class Market:
    def __init__(self, source=None):
        k, s = os.environ.get("ALPACA_KEY_ID"), os.environ.get("ALPACA_SECRET_KEY")
        self.source = source or (Alpaca(k, s) if k and s else Yahoo())
        self._universe, self._cache = None, {}

    def universe(self):
        """Everything listed on a US exchange, from Nasdaq Trader's daily file."""
        if self._universe is None:
            text = net.get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt").decode()
            head, *lines = text.strip().splitlines()
            cols, uni = head.split("|"), {}
            for line in lines:
                r = dict(zip(cols, line.split("|")))
                if r.get("Test Issue") == "N" and r.get("Nasdaq Traded") == "Y":
                    uni[r["Symbol"]] = {"name": r["Security Name"], "etf": r["ETF"] == "Y"}
            if len(uni) < 5000:
                raise DataNotReady("the symbol list looks incomplete")
            self._universe = uni
        return self._universe

    def history(self, symbols, session):
        """Bars up to and including `session`, cached for the night."""
        want = [s for s in dict.fromkeys(symbols) if (s, session) not in self._cache]
        if want:
            got = self.source.history(want, date.fromisoformat(session) - timedelta(days=400))
            for s in want:
                self._cache[(s, session)] = [b for b in got.get(s, []) if b["date"] <= session]
        return {s: self._cache[(s, session)] for s in symbols}

    def session_bars(self, symbols, session):
        """{sym: bar} for one session. Raises until the market data has landed."""
        syms = sorted(set(symbols) | {"SPY"})
        hist = self.history(syms, session)
        out = {s: h[-1] for s, h in hist.items() if h and h[-1]["date"] == session}
        if "SPY" not in out:
            self._cache.clear()
            raise DataNotReady(f"no prices for {session} yet")
        return out

    def new_night(self):
        self._cache.clear()
        self._universe = None
