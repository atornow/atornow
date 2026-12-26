import unittest
from datetime import date, datetime, timedelta

from arena import calendar as cal, config, ledger as L, net
from arena.market import Alpaca, Yahoo, _finish

R = config.load()["rules"]
bar = lambda o, c=None, adv=1e9, div=0.0, split=1.0: {"open": o, "close": c or o, "adv": adv, "div": div, "split": split}
buy = lambda s, usd, i=0: {"id": i, "symbol": s, "action": "buy", "usd": usd}
sell = lambda s, usd, i=0: {"id": i, "symbol": s, "action": "sell", "usd": usd}
close = lambda s, i=0: {"id": i, "symbol": s, "action": "close", "usd": 0}
D0, D1, D2 = "2027-01-04", "2027-01-05", "2027-01-06"


class Ledger(unittest.TestCase):
    def go(self, book, bars, orders=(), prev=D0, day=D1):
        return L.settle(book, prev, day, bars, list(orders), R)

    def test_buy_fills_at_open_plus_spread_and_marks_at_close(self):
        b, f, _ = self.go(L.new_book(1000), {"A": bar(100, 110)}, [buy("A", 500)])
        self.assertAlmostEqual(f[0]["price"], 100.05)
        self.assertAlmostEqual(b["cash"], 500)
        self.assertAlmostEqual(L.equity(b), 500 + 500 / 100.05 * 110)

    def test_round_trip_costs_only_the_spread(self):
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [buy("A", 1000)])
        b, *_ = self.go(b, {"A": bar(100)}, [close("A")], D1, D2)
        self.assertEqual(b["pos"], {})
        self.assertAlmostEqual(b["cash"], 1000 / 1.0005 * 0.9995)

    def test_split_changes_nothing_and_dividend_pays_long_and_charges_short(self):
        b, *_ = self.go(L.new_book(1000), {"A": bar(100), "B": bar(100)}, [buy("A", 500), sell("B", 100)])
        before, qa, qb = L.equity(b), b["pos"]["A"]["qty"], b["pos"]["B"]["qty"]
        b2, _, ev = self.go(b, {"A": bar(25, split=4.0), "B": bar(100)}, prev=D1, day=D2)
        fee = -sum(e["usd"] for e in ev if e["type"] == "financing")
        self.assertAlmostEqual(L.equity(b2) + fee, before)
        self.assertAlmostEqual(b2["pos"]["A"]["qty"], qa * 4)
        b3, *_ = self.go(b, {"A": bar(100, div=1.0), "B": bar(100, div=2.0)}, prev=D1, day=D2)
        self.assertAlmostEqual(L.equity(b3) + fee, before + qa + 2 * qb)

    def test_leverage_limit_holds(self):
        b, f, _ = self.go(L.new_book(1000), {"A": bar(100), "B": bar(100)}, [buy("A", 1500), buy("B", 5000)])
        self.assertLessEqual(L.gross(b), 2.000001 * L.equity(b))
        self.assertIn("leverage", f[1]["note"])
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [sell("A", 9999)])
        self.assertLessEqual(L.gross(b), 2.000001 * L.equity(b))

    def test_can_always_reduce_and_flip_is_limited(self):
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [buy("A", 2000)])
        b, *_ = self.go(b, {"A": bar(90)}, [sell("A", 500)], D1, D2)
        self.assertGreater(b["pos"]["A"]["qty"], 0)
        b, *_ = self.go(b, {"A": bar(90)}, [sell("A", 99999)], D1, D2)
        self.assertLess(b["pos"]["A"]["qty"], 0)
        self.assertLessEqual(L.gross(b), 2.000001 * L.equity(b))

    def test_interest_on_borrowed_cash_only(self):
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [buy("A", 1900)])
        loan = -b["cash"]
        _, _, ev = self.go(b, {"A": bar(100)}, prev=D1, day=D2)
        self.assertAlmostEqual(-ev[0]["usd"], loan * .07 / 360)
        s, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [sell("A", 1000)])
        _, _, ev = self.go(s, {"A": bar(100)}, prev=D1, day=D2)
        self.assertAlmostEqual(-ev[0]["usd"], L.gross(s) * .01 / 360)   # borrow fee, no margin interest

    def test_margin_call_then_bust(self):
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [buy("A", 2000)])
        b, *_ = self.go(b, {"A": bar(70)}, prev=D1, day=D2)
        self.assertTrue(b["margin_call"])
        c, f, _ = self.go(b, {"A": bar(70)}, prev=D1, day=D2)
        self.assertFalse(c["margin_call"]); self.assertLess(L.gross(c), 1.01 * L.equity(c)); self.assertEqual(f[0]["note"], "margin call")
        x, f, _ = self.go(b, {"A": bar(40)}, [buy("A", 100)], D1, D2)
        self.assertTrue(x["busted"]); self.assertEqual(x["pos"], {}); self.assertEqual(f[-1]["note"], "account is bust")

    def test_untraded_symbol_rejected_and_stale_position_closed(self):
        b, f, _ = self.go(L.new_book(1000), {}, [buy("Z", 100)])
        self.assertEqual((b["cash"], f[0]["qty"]), (1000, 0))
        b, *_ = self.go(L.new_book(1000), {"A": bar(100)}, [buy("A", 500)])
        for _ in range(10):
            b, _, ev = self.go(b, {}, prev=D1, day=D2)
        self.assertEqual((b["pos"], ev[0]["type"]), ({}, "delisted"))

    def test_big_order_in_thin_stock_is_cut(self):
        b, f, _ = self.go(L.new_book(1e6), {"A": bar(10, adv=1e6)}, [buy("A", 500000)])
        self.assertAlmostEqual(f[0]["usd"], 10000); self.assertAlmostEqual(f[0]["price"], 10.1)

    def test_input_book_is_not_mutated(self):
        b = L.new_book(1000); self.go(b, {"A": bar(1)}, [buy("A", 10)]); self.assertEqual(b, L.new_book(1000))


class Calendar(unittest.TestCase):
    def test_sessions(self):
        self.assertEqual(cal.next_session(date(2026, 12, 24)), date(2026, 12, 28))
        self.assertEqual(cal.next_session(date(2026, 12, 31)), date(2027, 1, 4))
        now = datetime(2026, 12, 24, 19, 30, tzinfo=cal.UTC)                # 14:30 in New York, after the 13:00 close
        self.assertEqual(cal.last_closed(now, 60), date(2026, 12, 24))
        self.assertEqual(cal.last_closed(now, 120), date(2026, 12, 23))

    def test_known_years_have_full_calendars(self):
        for y, n in ((2026, 251), (2027, 251), (2028, 251)):
            d, c = date(y, 1, 1), 0
            while d.year == y:
                c += cal.is_session(d); d += timedelta(days=1)
            self.assertEqual(c, n, y)


class Data(unittest.TestCase):
    def test_yahoo_history_is_restored_to_as_traded_prices(self):
        t = [int(datetime(2027, 1, d, 9, 30, tzinfo=cal.ET).timestamp()) for d in (4, 5, 6)]
        doc = {"chart": {"result": [{"timestamp": t, "events": {"splits": {"x": {"date": t[1], "numerator": 4, "denominator": 1}},
               "dividends": {"y": {"date": t[0], "amount": 0.25}}},
               "indicators": {"quote": [{k: [25.0, 26.0, 27.0] for k in ("open", "high", "low", "close")} | {"volume": [400, 400, 400]}]}}]}}
        a, b, _ = Yahoo.parse(doc)
        self.assertEqual((a["close"], a["volume"], a["div"], a["split"]), (100.0, 100, 1.0, 1.0))
        self.assertEqual((b["close"], b["split"]), (26.0, 4.0))

    def test_alpaca_pages_and_corporate_actions(self):
        pages = [{"bars": {"A": [{"t": "2027-01-04T05:00:00Z", "o": 100, "h": 1, "l": 1, "c": 100, "v": 10}]}, "next_page_token": "x"},
                 {"bars": {"A": [{"t": "2027-01-05T05:00:00Z", "o": 25, "h": 1, "l": 1, "c": 26, "v": 40}]}, "next_page_token": None},
                 {"corporate_actions": {"cash_dividends": [{"symbol": "A", "rate": 0.5, "ex_date": "2027-01-05"}],
                                        "forward_splits": [{"symbol": "A", "old_rate": 1, "new_rate": 4, "ex_date": "2027-01-05"}]}, "next_page_token": None}]
        real, net.get_json = net.get_json, lambda *a, **k: pages.pop(0)
        try:
            h = Alpaca("k", "s").history(["A"], date(2027, 1, 1))["A"]
        finally:
            net.get_json = real
        self.assertEqual([(b["date"], b["div"], b["split"]) for b in h], [("2027-01-04", 0.0, 1.0), ("2027-01-05", 0.5, 4.0)])
        self.assertEqual(h[1]["adv"], 1000)      # today's own volume is not used

    def test_model_chosen_urls_cannot_reach_the_home_network(self):
        for u in ("http://127.0.0.1/", "http://localhost:80/", "http://192.168.1.1/", "http://169.254.169.254/", "http://[::1]/", "http://[::ffff:10.0.0.1]/",
                  "file:///etc/passwd", "http://example.com:22/", "http://user@example.com/", "http://0/", "http://100.64.0.1/"):
            with self.assertRaises(Exception, msg=u) as e:
                net.fetch_public(u)
            self.assertNotIsInstance(e.exception, ConnectionError, u)


if __name__ == "__main__":
    unittest.main()
