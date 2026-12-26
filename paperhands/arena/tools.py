"""What a model may look at. Every model gets the same tools, and the same call
on the same night returns the same bytes, whoever asks first."""
import hashlib, html, json, os, re, threading
import xml.etree.ElementTree as ET_XML
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from . import net

MAX_CHARS = 6000
S = lambda d, **k: {"type": "string", "description": d, **k}
OBJ = lambda props, req: {"type": "object", "properties": props, "required": req, "additionalProperties": False}

SPECS = [
    {"name": "price_history", "description": "Closing prices, returns, 52-week range and dollar volume for up to 5 US-listed symbols.",
     "schema": OBJ({"symbols": {"type": "array", "items": {"type": "string"}, "description": "Tickers, e.g. [\"AAPL\", \"BRK.B\"]"}}, ["symbols"])},
    {"name": "search_news", "description": "Search recent news headlines on any topic. Returns titles, sources and dates.",
     "schema": OBJ({"query": S("Search words")}, ["query"])},
    {"name": "company_news", "description": "Latest news for one ticker, with short summaries and links you can open with read_page.",
     "schema": OBJ({"symbol": S("Ticker")}, ["symbol"])},
    {"name": "read_page", "description": "Read the text of a public web page.",
     "schema": OBJ({"url": S("Full http(s) address")}, ["url"])},
    {"name": "fundamentals", "description": "Reported annual and quarterly figures from a company's SEC filings: revenue, profit, EPS, cash, debt, share count.",
     "schema": OBJ({"symbol": S("Ticker of a company, not a fund")}, ["symbol"])},
]
SUBMIT = {"name": "submit_decision", "description": "End the evening. Orders fill at the next session's opening price. Send an empty orders list to do nothing.",
          "schema": OBJ({
              "orders": {"type": "array", "items": OBJ({
                  "symbol": S("Ticker"),
                  "action": S("buy or sell a dollar amount, or close the whole position. Selling more than you hold opens a short.", enum=["buy", "sell", "close"]),
                  "usd": {"type": "number", "description": "Dollar amount to trade. Use 0 with close."},
                  "reason": S("One sentence")}, ["symbol", "action", "usd", "reason"])},
              "summary": S("One or two sentences, shown publicly, on what you did tonight and why"),
              "notes": S("Notes to yourself. This replaces your old notes and is all you will remember. Up to 6000 characters.")},
              ["orders", "summary", "notes"])}


def sha(x):
    if not isinstance(x, (bytes, str)):
        x = json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(x.encode() if isinstance(x, str) else x).hexdigest()


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "head"}
    BLOCK = {"p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"}

    def __init__(self):
        super().__init__(); self.out, self.skip = [], 0

    def handle_starttag(self, t, a):
        if t in self.SKIP: self.skip += 1
        elif t in self.BLOCK: self.out.append("\n")

    def handle_endtag(self, t):
        if t in self.SKIP and self.skip: self.skip -= 1

    def handle_data(self, d):
        if not self.skip: self.out.append(d)


def page_text(raw):
    p = _Text(); p.feed(raw)
    lines = [re.sub(r"\s+", " ", l).strip() for l in "".join(p.out).splitlines()]
    return "\n".join(l for l in lines if len(l) > 30)


def _rss(url, params, n, with_link=False):
    root = ET_XML.fromstring(net.get(url, params=params, gap=0.8))
    out = []
    for it in root.iter("item"):
        t = lambda k: html.unescape(it.findtext(k) or "").strip()
        try:
            when = parsedate_to_datetime(t("pubDate")).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            when = "?"
        line = f"[{when}] {t('title')}"
        if with_link:
            line += f"\n  {re.sub('<[^>]+>', '', t('description'))[:300]}\n  {t('link')}"
        out.append(line)
        if len(out) == n:
            break
    return "\n".join(out) or "No results."


def headlines(n=14):
    return _rss("https://news.google.com/rss/headlines/section/topic/BUSINESS", {"hl": "en-US", "gl": "US", "ceid": "US:en"}, n)


def pct(a, b):
    return f"{(a / b - 1) * 100:+.1f}%" if b else "n/a"


def describe(sym, name, bars):
    c = [b["close"] for b in bars]
    # Rebase across splits so returns are real.
    f = 1.0
    for i in range(len(bars) - 1, -1, -1):
        c[i] = bars[i]["close"] / f
        f *= bars[i]["split"]
    back = lambda n: pct(c[-1], c[-1 - n]) if len(c) > n else "n/a"
    yr = c[-252:]
    return (f"{sym} ({name}) close {c[-1]:.2f} on {bars[-1]['date']}: 1d {back(1)}, 5d {back(5)}, 1m {back(21)}, 3m {back(63)}, 1y {back(251)}; "
            f"52w range {min(yr):.2f}-{max(yr):.2f}; avg volume ${bars[-1]['adv'] / 1e6:,.1f}M/day")


class Tools:
    def __init__(self, market, session):
        self.market, self.session = market, session
        self.cache, self.locks, self.guard = {}, {}, threading.Lock()
        self.contact = os.environ.get("SEC_CONTACT")
        self.specs = [s for s in SPECS if s["name"] != "fundamentals" or self.contact] + [SUBMIT]
        self._ciks = None

    def call(self, name, args):
        """Run a research tool once per night per distinct input."""
        key = name + sha(args)
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            if key not in self.cache:
                try:
                    out = getattr(self, "t_" + name)(**args)
                except Exception as e:      # a failed lookup is an answer too
                    out = f"Error: {str(e)[:200] or type(e).__name__}"
                self.cache[key] = out[:MAX_CHARS]
            return self.cache[key]

    def symbol(self, s):
        s = str(s).strip().upper().lstrip("$").replace("-", ".")
        if s not in self.market.universe():
            raise ValueError(f"{s} is not listed on a US exchange")
        return s

    def t_price_history(self, symbols):
        out = []
        for raw in symbols[:5]:
            try:
                s = self.symbol(raw)
                bars = self.market.history([s], self.session)[s]
                if not bars:
                    raise ValueError(f"{s} has no price data")
                out.append(describe(s, self.market.universe()[s]["name"][:60], bars) +
                           "\n  last 10 closes: " + ", ".join(f"{b['close']:.2f}" for b in bars[-10:]))
            except ValueError as e:
                out.append(f"Error: {e}")
        return "\n".join(out)

    def t_search_news(self, query):
        return _rss("https://news.google.com/rss/search", {"q": f"{query[:200]} when:30d", "hl": "en-US", "gl": "US", "ceid": "US:en"}, 12)

    def t_company_news(self, symbol):
        s = self.symbol(symbol)
        return _rss("https://feeds.finance.yahoo.com/rss/2.0/headline", {"s": s.replace(".", "-"), "region": "US", "lang": "en-US"}, 8, True)

    def t_read_page(self, url):
        raw, kind = net.fetch_public(url)
        return (page_text(raw) if "html" in kind else raw) or "The page has no readable text."

    def t_fundamentals(self, symbol):
        s, h = self.symbol(symbol), {"User-Agent": f"paperhands {self.contact}"}
        if self._ciks is None:
            doc = net.get_json("https://www.sec.gov/files/company_tickers.json", headers=h)
            self._ciks = {r["ticker"].replace("-", "."): r["cik_str"] for r in doc.values()}
        if s not in self._ciks:
            raise ValueError(f"no SEC filings found for {s} (it may be a fund)")
        return self.facts(s, net.get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{self._ciks[s]:010d}.json", headers=h))

    @staticmethod
    def facts(sym, doc):
        g = doc.get("facts", {}).get("us-gaap", {})
        want = {"Revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"], "Operating income": ["OperatingIncomeLoss"],
                "Net income": ["NetIncomeLoss"], "Diluted EPS": ["EarningsPerShareDiluted"],
                "Operating cash flow": ["NetCashProvidedByUsedInOperatingActivities"], "Cash": ["CashAndCashEquivalentsAtCarryingValue"],
                "Long-term debt": ["LongTermDebtNoncurrent", "LongTermDebt"], "Diluted shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"]}
        out = [f"{doc.get('entityName', sym)} - as reported to the SEC"]
        for label, tags in want.items():
            best = []
            for tag in tags:
                for rows in g.get(tag, {}).get("units", {}).values():
                    # Annual or single-quarter figures only; keep the latest filing of each period.
                    seen = {}
                    for r in rows:
                        days = 0
                        if r.get("start"):
                            from datetime import date
                            days = (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days
                            if not (80 <= days <= 100 or 350 <= days <= 380):
                                continue
                        seen[(r["end"], "FY" if days > 300 else "Q" if days else "")] = r["val"]
                    if seen and (not best or max(seen) > max(best)):
                        best = seen
            if best:
                rows = sorted(best.items(), reverse=True)
                pick = [r for r in rows if r[0][1] != "FY"][:5] + [r for r in rows if r[0][1] == "FY"][:3]
                num = lambda v: f"{v / 1e9:.2f}B" if abs(v) >= 1e9 else f"{v / 1e6:.1f}M" if abs(v) >= 1e6 else f"{v:,.2f}"
                out.append(f"{label}: " + ", ".join(f"{k[0]}{' ' + k[1] if k[1] else ''} {num(v)}" for k, v in pick))
        return "\n".join(out) if len(out) > 1 else "No standard US-GAAP figures found."
