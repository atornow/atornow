"""Several whole nights against fake model servers, a fake market and a fake clock."""
import json, os, shutil, tempfile, threading, unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from arena import agent, calendar as cal, config
from arena.cycle import Cycle, Purse
from arena.export import export
from arena.market import DataNotReady
from arena.store import Store
from arena.verify import verify

SEEN, MODE = [], {}
USE = [("price_history", {"symbols": ["AAA"]}), ("submit_decision", {"orders": [{"symbol": "NOPE", "action": "buy", "usd": 5, "reason": ""}], "summary": "", "notes": ""}),
       ("submit_decision", {"orders": [{"symbol": "AAA", "action": "buy", "usd": 20000, "reason": "r"}], "summary": "Bought AAA.", "notes": "remember AAA"})]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append((self.path, q))
        mode, code = MODE.get(q["model"]), 200
        if self.path.endswith("/messages"):
            n = sum(m["role"] == "assistant" for m in q["messages"])
            name, args = USE[min(n, 2)]
            if mode == "refuse":
                r = dict(content=[], stop_reason="refusal")
            elif mode == "cut" and n == 0:
                r = dict(content=[{"type": "tool_use", "id": "cut", "name": name, "input": {}}], stop_reason="max_tokens")
            else:
                r = dict(content=[{"type": "thinking", "thinking": "", "signature": f"sig{n}"}, {"type": "tool_use", "id": f"t{n}", "name": name, "input": args}], stop_reason="tool_use")
            r |= dict(id="m", type="message", role="assistant", model=q["model"], stop_sequence=None,
                      usage={"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 200})
        elif self.path.endswith("/responses"):
            n = sum(i.get("type") == "function_call" for i in q["input"])
            name, args = USE[min(n, 2)]
            r = dict(id="r", object="response", created_at=0, model=q["model"], status="completed", parallel_tool_calls=True, tool_choice="auto", tools=[],
                     output=[{"type": "reasoning", "id": f"rs{n}", "summary": [], "encrypted_content": f"enc{n}"},
                             {"type": "function_call", "id": f"fc{n}", "call_id": f"c{n}", "name": name, "arguments": json.dumps(args), "status": "completed"}],
                     usage={"input_tokens": 1500, "input_tokens_details": {"cached_tokens": 500}, "output_tokens": 100, "output_tokens_details": {"reasoning_tokens": 50}, "total_tokens": 1600})
        else:
            if mode == "down":
                code, r = 400, {"error": {"message": "nope"}}
            else:
                n = sum(m["role"] == "assistant" for m in q["messages"])
                name, args = USE[min(n, 2)]
                msg = {"role": "assistant", "content": None, "reasoning_content": f"think{n}", "tool_calls": [
                    {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}, "extra_content": {"google": {"thought_signature": f"ts{n}"}}}]}
                if mode == "chatty":
                    msg = {"role": "assistant", "content": "I would rather talk."}
                r = dict(id="x", object="chat.completion", created=0, model=q["model"], choices=[{"index": 0, "message": msg, "finish_reason": "stop" if mode == "chatty" else "tool_calls"}],
                         usage={"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1150})
        b = json.dumps(r).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


class FakeMarket:
    ready = True
    def universe(self): return {s: {"name": s, "etf": False} for s in ["AAA", "SPY", "QQQ", "RSP"] + agent.RANDOM_POOL}
    def new_night(self): pass
    def bar(self, s, d):
        x = 100 + (hash(s) % 7 if False else len(s)) + (d.day % 5)
        return {"date": d.isoformat(), "open": x, "high": x + 1, "low": x - 1, "close": x + .5, "volume": 1e7, "adv": 1e9, "div": 0.0, "split": 1.0}
    def history(self, syms, session):
        end = datetime.fromisoformat(session).date(); days = [end - timedelta(days=i) for i in range(40, -1, -1)]
        return {s: [self.bar(s, d) for d in days if cal.is_session(d)] for s in syms}
    def session_bars(self, syms, s):
        if not self.ready: raise DataNotReady("wait")
        return {x: self.bar(x, datetime.fromisoformat(s).date()) for x in set(syms) | {"SPY"}}


class Nights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["FAKE_KEY"] = "k"; os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
        cls.headlines, agent.headlines = agent.headlines, lambda: "[2027-01-04] Something happened"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); agent.headlines = cls.headlines

    def setUp(self):
        SEEN.clear(); MODE.clear()
        self.dir = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.dir)
        cfg = config.load(); base = f"http://127.0.0.1:{self.srv.server_port}"
        cfg["models"] = [{**m, "key_env": "FAKE_KEY", "base_url": base if m["api"] == "anthropic" else base + "/v1"} for m in cfg["models"]]
        cfg["runs"], cfg["prompts"], cfg["retry_wait"] = 2, ["brief"], 0
        self.cfg, self.t, self.market = cfg, datetime(2027, 1, 4, 19, 0, tzinfo=cal.ET), FakeMarket()
        self.make()
        self.store.meta("start", "2027-01-04")

    def make(self):
        self.store = Store(self.dir / "a.db")
        self.cyc = Cycle(self.store, self.cfg, self.market, self.dir / "public", stamp=lambda h: {"x": b"HDR" + bytes.fromhex(h)}, clock=lambda: self.t)

    def statuses(self, s):
        return {r["pid"]: r["status"] for r in self.store.all("select pid,status from decision where session=?", s)}

    def test_three_nights_then_verify_then_tamper(self):
        self.assertEqual(self.cyc.tick(), ["decided 2027-01-04"])
        self.assertIsNone(self.cyc.tick())                                  # nothing twice
        self.assertEqual(set(self.statuses("2027-01-04").values()), {"ok"})
        rec = json.loads(self.store.one("select record from decision where pid='claude-brief-1'")["record"])
        self.assertEqual([c["error"] for r in rec["rounds"] for c in r["calls"]], [False, True, False])
        self.assertAlmostEqual(rec["usd"], 3 * (1000 * 4 + 500 * .2 + 200 * 5 + 100 * 20) / 1e6)
        # Reasoning state goes back exactly as each provider sent it.
        last = lambda path: next(q for p, q in reversed(SEEN) if p.endswith(path))
        self.assertEqual(last("/messages")["messages"][1]["content"][0]["signature"], "sig0")
        self.assertIn("enc0", json.dumps(last("/responses")["input"])); self.assertIs(last("/responses")["store"], False)
        self.assertEqual(last("/completions")["messages"][2]["tool_calls"][0]["extra_content"], {"google": {"thought_signature": "ts0"}})
        self.assertEqual(last("/completions")["messages"][2]["reasoning_content"], "think0")
        # Same prompt and rules for everyone; only the system prompt channel differs.
        firsts = {json.dumps(q["messages"][0]["content"]) for p, q in SEEN if p.endswith("/messages")}
        self.assertEqual(len(firsts), 1)

        self.t += timedelta(days=1); self.make()                            # restart overnight
        self.assertEqual(self.cyc.tick(), ["settled 2027-01-05", "decided 2027-01-05"])
        book = json.loads(self.store.one("select book from portfolio where id='gpt-brief-2'")["book"])
        self.assertIn("AAA", book["pos"])
        self.assertIn("remember AAA", json.dumps(SEEN[-1][1])); self.assertIn("Bought", json.dumps(SEEN[-1][1]))
        self.t += timedelta(days=1); self.cyc.tick()
        export(self.store, self.cfg, self.dir / "public")
        n, m, bad = verify(self.dir / "public", self.cfg)
        self.assertEqual((n, m, bad), (2 * 15, 3, []))

        for rel, a, b in (("records/2027-01-04/grok-brief-1.json", "20000", "30000"), ("settlements/2027-01-05.json", '"split":1.0', '"split":2.0'),
                          ("proofs/2027-01-05.json", '"decisions"', '"decisions" ')):
            f = self.dir / "public" / rel; t = f.read_text(); self.assertIn(a, t)
            f.write_text(t.replace(a, b, 1))
            self.assertTrue(verify(self.dir / "public", self.cfg)[2], rel)
            f.write_text(t)

    def test_failures_stay_visible_and_do_not_stop_the_night(self):
        MODE.update({"claude-opus-5-6": "refuse", "grok-4.7": "down", "deepseek-v4-pro": "chatty"})
        self.cyc.tick()
        st = self.statuses("2027-01-04")
        self.assertEqual((st["claude-brief-1"], st["grok-brief-1"], st["deepseek-brief-1"], st["gpt-brief-1"]), ("refused", "error", "no-decision", "ok"))
        self.assertTrue(self.store.one("select 1 from manifest"))

    def test_reply_cut_off_mid_call_recovers(self):
        MODE["claude-opus-5-6"] = "cut"; self.cyc.tick()
        self.assertEqual(self.statuses("2027-01-04")["claude-brief-1"], "ok")
        q = next(q for p, q in SEEN if p.endswith("/messages") and len(q["messages"]) == 3)
        self.assertEqual([b["type"] for b in q["messages"][2]["content"]], ["tool_result", "text"])

    def test_missed_night_and_late_commit(self):
        self.cyc.tick(); self.t += timedelta(days=3)                        # off for two nights
        self.assertEqual(self.cyc.tick(), ["settled 2027-01-05", "settled 2027-01-06", "settled 2027-01-07", "decided 2027-01-07"])
        self.t = datetime(2027, 1, 11, 9, 20, tzinfo=cal.ET)                # ten minutes before the bell
        self.assertEqual(self.cyc.tick(), ["settled 2027-01-08"])
        export(self.store, self.cfg, self.dir / "public")
        self.assertEqual(verify(self.dir / "public", self.cfg)[2], [])

    def test_orders_committed_after_the_bell_never_trade(self):
        late = datetime(2027, 1, 5, 9, 31, tzinfo=cal.ET)
        self.cyc.stamp = lambda h: (setattr(self, "t", late), {"x": bytes.fromhex(h)})[1]
        self.cyc.tick(); self.t = datetime(2027, 1, 5, 19, 0, tzinfo=cal.ET); self.cyc.settle("2027-01-05")
        self.assertEqual(json.loads(self.store.one("select book from portfolio where id='spy-1'")["book"])["pos"], {})
        export(self.store, self.cfg, self.dir / "public")
        self.assertEqual(verify(self.dir / "public", self.cfg)[2], [])

    def test_waits_for_prices(self):
        self.cyc.tick(); self.t += timedelta(days=1); self.market.ready = False
        with self.assertRaises(DataNotReady): self.cyc.tick()
        self.assertIsNone(self.store.meta("settled"))
        self.market.ready = True; self.assertEqual(len(self.cyc.tick()), 2)

    def test_spending_cap(self):
        self.cfg["budget"] = {**self.cfg["budget"], "usd_per_provider_per_month": 0.05}
        self.cyc.tick()
        self.assertEqual({s for p, s in self.statuses("2027-01-04").items() if p.startswith("claude")}, {"over-budget"})
        self.store.run("insert into spend values('', 'p', '2027-01', 99.5)")
        p = Purse(self.store, "p", 100, "2027-01-29")
        self.assertTrue(p.reserve(.3)); self.assertFalse(p.reserve(.3)); p.settle(.3, .1); self.assertTrue(p.reserve(.3))


if __name__ == "__main__":
    unittest.main()
