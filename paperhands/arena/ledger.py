"""The whole accounting model, as one pure function.

settle() takes yesterday's book, today's prices and the orders decided last
night, and returns today's book. It does no I/O. The live run and the public
verifier both call it, so anyone can recompute every balance.
"""
from copy import deepcopy
from datetime import date

EPS = 1e-6


def new_book(cash):
    return {"cash": float(cash), "pos": {}, "margin_call": False, "busted": False}


def slippage(adv):
    """Half-spread paid per side, by 20-day average dollar volume."""
    if adv >= 50e6:
        return 0.0005
    if adv >= 5e6:
        return 0.0025
    return 0.01


def gross(book, px=None):
    return sum(abs(p["qty"]) * (px or {}).get(s, p["px"]) for s, p in book["pos"].items())


def equity(book, px=None):
    return book["cash"] + sum(p["qty"] * (px or {}).get(s, p["px"]) for s, p in book["pos"].items())


def _trade(book, sym, qty, price):
    p = book["pos"].setdefault(sym, {"qty": 0.0, "px": price, "cost": price, "stale": 0})
    old, new = p["qty"], p["qty"] + qty
    if old * qty >= 0:                       # opening or adding
        p["cost"] = (abs(old) * p["cost"] + abs(qty) * price) / abs(new) if new else price
    elif old * new < 0:                      # flipped through zero
        p["cost"] = price
    book["cash"] -= qty * price
    p["qty"] = new
    if abs(new * price) < 0.01:
        book["cash"] += new * price
        del book["pos"][sym]


def settle(book, prev, session, bars, orders, rules):
    """bars: {sym: {open, close, adv, div, split}} for this session only.
    orders: [{id, symbol, action: buy|sell|close, usd}] decided before the open.
    Returns (book, fills, events)."""
    b, fills, events = deepcopy(book), [], []
    days = (date.fromisoformat(session) - date.fromisoformat(prev)).days if prev else 0

    # Financing accrued since the last close.
    short_mv = sum(-p["qty"] * p["px"] for p in b["pos"].values() if p["qty"] < 0)
    loan = max(0.0, short_mv - b["cash"])    # short proceeds are collateral, not spendable cash
    cost = (loan * rules["margin_rate"] + short_mv * rules["short_fee"]) * days / 360
    if cost > 0:
        b["cash"] -= cost
        events.append({"type": "financing", "usd": -cost})

    # Splits and dividends take effect before the open.
    for s, p in b["pos"].items():
        bar = bars.get(s)
        if not bar:
            continue
        if bar.get("split", 1) != 1:
            p["qty"] *= bar["split"]; p["px"] /= bar["split"]; p["cost"] /= bar["split"]
            events.append({"type": "split", "symbol": s, "ratio": bar["split"]})
        if bar.get("div"):
            b["cash"] += p["qty"] * bar["div"]
            events.append({"type": "dividend", "symbol": s, "usd": p["qty"] * bar["div"]})

    px = {s: bars[s]["open"] if s in bars else p["px"] for s, p in b["pos"].items()}

    def fill(sym, qty, oid, note=""):
        slip = slippage(bars[sym]["adv"])
        price = bars[sym]["open"] * (1 + slip if qty > 0 else 1 - slip)
        px[sym] = bars[sym]["open"]
        _trade(b, sym, qty, price)
        fills.append({"order": oid, "symbol": sym, "qty": qty, "price": price, "usd": qty * price, "note": note})

    # The broker acts before the model does.
    if b["margin_call"] and b["pos"]:
        eq, g = equity(b, px), gross(b, px)
        keep = 0.0 if eq <= 0 else min(1.0, eq / g)
        for s in sorted(b["pos"]):
            if s in bars:
                fill(s, -b["pos"][s]["qty"] * (1 - keep), None, "margin call")
        events.append({"type": "margin_call", "kept": keep})
    b["margin_call"] = False
    if equity(b, px) <= 0:
        b["busted"] = True

    def held(s):
        return b["pos"].get(s, {}).get("qty", 0.0)

    # Orders that raise cash go first, otherwise in the order the model gave.
    rank = {"close": 0, "sell": 1, "buy": 2}
    for o in sorted(orders, key=lambda o: rank[o["action"]]):
        s, bar = o["symbol"], bars.get(o["symbol"])
        def reject(why):
            fills.append({"order": o["id"], "symbol": s, "qty": 0.0, "price": None, "usd": 0.0, "note": why})
        if b["busted"]:
            reject("account is bust"); continue
        if not bar:
            reject("did not trade at the open"); continue
        if o["action"] == "close":
            if not held(s):
                reject("nothing to close")
            else:
                fill(s, -held(s), o["id"])
            continue
        note = []
        usd, cap = float(o["usd"]), rules["max_adv_share"] * bar["adv"]
        if usd > cap:
            usd = cap; note.append("cut to 1% of daily volume")
        sign = 1 if o["action"] == "buy" else -1
        slip = slippage(bar["adv"])
        price = bar["open"] * (1 + sign * slip)
        qty = usd / price
        # Shrinking a position is always allowed; only the part that adds
        # exposure is held to the leverage limit.
        reducing = min(qty, max(0.0, -sign * held(s)))
        opening = qty - reducing
        # The spread on this very trade lowers equity, so solve for it.
        lev = rules["max_leverage"]
        room = (lev * (equity(b, px) - reducing * bar["open"] * slip) - (gross(b, px) - reducing * bar["open"])) / (1 + lev * slip)
        if opening * bar["open"] > room + EPS:
            opening = max(0.0, room / bar["open"]); note.append("cut to the leverage limit")
        qty = reducing + opening
        if qty * price < 1:
            reject("; ".join(note) or "too small"); continue
        fill(s, sign * qty, o["id"], "; ".join(note))

    # Mark to the close.
    for s in list(b["pos"]):
        p = b["pos"][s]
        if s in bars:
            p["px"], p["stale"] = bars[s]["close"], 0
        else:
            p["stale"] += 1
            if p["stale"] >= rules["stale_sessions"]:
                events.append({"type": "delisted", "symbol": s, "usd": p["qty"] * p["px"]})
                b["cash"] += p["qty"] * p["px"]
                del b["pos"][s]
    g, eq = gross(b), equity(b)
    if g > 0 and eq / g < rules["maintenance"]:
        b["margin_call"] = True
    return b, fills, events
