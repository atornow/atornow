"""One real decision per model on a throwaway book. Proves the whole path works
with your keys and shows what an evening costs, before the clock starts."""
import os
from datetime import datetime

from . import agent, calendar as cal, ledger
from .market import Market
from .tools import Tools


class Purse:
    def reserve(self, usd): return True
    def settle(self, held, usd): pass


def trial(cfg):
    market, ok = Market(), True
    s = cal.last_closed(datetime.now(cal.UTC), 60)
    tools, packet = Tools(market, s.isoformat()), agent.build_packet(market, s.isoformat())
    n = cfg["runs"] * len(cfg["prompts"]) * 21
    for m in cfg["models"]:
        if not os.environ.get(m["key_env"]):
            print(f"\n{m['label']}: skipped, {m['key_env']} is not set"); continue
        r = agent.decide(m, "brief", cfg, tools, packet, ledger.new_book(cfg["starting_cash"]), "", [], cal.next_session(s).isoformat(), Purse())
        ok &= r["status"] == "ok"
        print(f"\n{m['label']}: {r['status']} {r.get('error', '')}\n  ran as {', '.join(r['models_reported'])}; {len(r['rounds'])} rounds; "
              f"${r['usd']:.3f}, or about ${r['usd'] * n:,.0f} a month at {n} decisions")
        for o in r["orders"]:
            print(f"  {o['action']} {o['symbol']} ${o['usd']:,.0f} - {o['reason']}")
        print(f"  {r['summary']}")
    return ok
