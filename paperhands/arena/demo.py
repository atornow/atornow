"""A rehearsal: the real ledger on real past prices, driven by random traders.
No AI model is involved, and the names say so. It exists to design the site."""
import json, logging, random, shutil
from datetime import datetime, timedelta

from . import agent, calendar as cal
from .cycle import Cycle
from .export import export
from .market import Yahoo
from .store import Store
from .tools import sha

STYLE = [(0.05, 14, 0), (0.25, 8, 0), (0.12, 5, .15), (0.35, 10, .1), (0.08, 20, 0)]   # turnover, names, odds of a short


class Past:
    name = "past"

    def __init__(self, hist): self.h = hist

    def session_bars(self, syms, s):
        return {x: self.h[x][s] for x in set(syms) | {"SPY"} if s in self.h.get(x, {})}

    def history(self, syms, s): return {x: [b for d, b in self.h.get(x, {}).items() if d <= s] for x in syms}
    def new_night(self): pass


def trader(k, prompt, run, session, book, first):
    rng, (turn, names, short) = random.Random(f"{k}{prompt}{run}{session}"), STYLE[k]
    eq, orders = agent.ledger.equity(book), []
    pool = [s for s in agent.RANDOM_POOL + ["TQQQ", "IBIT"] if s not in book["pos"]]
    if first or rng.random() < turn:
        n = names if first else rng.randint(1, 3)
        if not first:
            orders += [{"symbol": s, "action": "close", "usd": 0.0, "reason": "Placeholder."} for s in rng.sample(sorted(book["pos"]), min(n, len(book["pos"])))]
        for s in rng.sample(pool, n):
            orders.append({"symbol": s, "action": "sell" if rng.random() < short else "buy", "usd": round(eq / names * rng.uniform(.6, 1.2), 2), "reason": "Placeholder."})
    now = datetime.now(cal.UTC).isoformat()
    return {"orders": orders, "summary": "Placeholder text. In the live run, the model explains its trades here." if orders else "Placeholder text. No trade tonight.",
            "notes": "", "status": "ok", "usd": 0.0, "rounds": [], "started": now, "finished": now}


def build(cfg, out, history=None, sessions=300):
    logging.getLogger("paperhands").setLevel(logging.WARNING)
    if out.exists():
        if any(out.iterdir()) and not (out / ".demo").exists():
            raise SystemExit(f"{out} exists and is not a demo folder")
        shutil.rmtree(out)
    out.mkdir(parents=True); (out / ".demo").touch()
    if history:
        hist = {s: {b["date"]: b for b in Yahoo.parse(d)} for s, d in json.load(open(history)).items()}
    else:
        start = datetime.now(cal.ET).date() - timedelta(days=int(sessions * 1.5) + 40)
        hist = {s: {b["date"]: b for b in v} for s, v in Yahoo().history(sorted(set(agent.RANDOM_POOL + ["SPY", "QQQ", "RSP", "TQQQ", "IBIT"])), start).items()}
    cfg = {**cfg, "models": [{"key": f"stand-in-{c.lower()}", "label": f"Stand-in {c}"} for c in "ABCDE"]}
    store, days = Store(out / "demo.db"), sorted(hist["SPY"])[-sessions:]
    cyc = Cycle(store, cfg, Past(hist), out / "public", stamp=lambda h: {})
    store.db.execute("pragma synchronous=off")
    store.meta("start", days[0])
    for i, s in enumerate(days):
        if i:
            cyc.settle(s)
        else:
            cyc.enroll(s)
        nxt = cal.next_session(datetime.fromisoformat(s).date())
        with store:
            for p in store.all("select * from portfolio"):
                book = json.loads(p["book"])
                rec = agent.baseline(p["model"], p["run"], s, book, i == 0) if p["kind"] == "baseline" else \
                    trader([m["key"] for m in cfg["models"]].index(p["model"]), p["prompt"], p["run"], s, book, i == 0)
                body = agent.json.dumps({"portfolio": p["id"], "session": s, "for_session": nxt.isoformat(), **rec}, sort_keys=True)
                store.run("insert into decision values(?,?,?,?,?)", p["id"], s, "ok", sha(body), body)
        cyc.now = lambda o=cal.open_at(nxt): o - timedelta(hours=12)
        cyc.commit(s, nxt.isoformat(), cal.open_at(nxt), "demo")
    export(store, cfg, out / "public", mode="demo")
    print(f"Demo written to {out / 'public'}")
