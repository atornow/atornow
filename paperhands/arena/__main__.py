import argparse, logging, os, sys, threading, time
from datetime import datetime, timedelta
from pathlib import Path

from . import calendar as cal, config
from .cycle import Cycle
from .export import export
from .market import DataNotReady, Market
from .store import Store

DATA = config.ROOT / "data"
PUBLIC = DATA / "public"
log = logging.getLogger("paperhands")


def doctor(cfg):
    """Check every outside dependency before the clock starts."""
    from . import net, providers, timestamp
    ok = True

    def line(good, name, detail=""):
        nonlocal ok
        ok &= good is not False
        print({True: "  ok   ", False: "  FAIL ", None: "  note "}[good] + name + (f": {detail}" if detail else ""))

    for m in cfg["models"]:
        if not os.environ.get(m["key_env"]):
            line(False, m["label"], f"{m['key_env']} is not set"); continue
        try:
            found, ids = providers.check(m)
            near = [i for i in ids if i.split("-")[0] == m["model"].split("-")[0]][:12]
            line(found, m["label"], "key works, model exists" if found else f"no model called {m['model']}. Yours include: {', '.join(near)}")
        except Exception as e:
            line(False, m["label"], f"{type(e).__name__}: {str(e)[:160]}")
    market = Market()
    s = cal.last_closed(datetime.now(cal.UTC), 60).isoformat()
    try:
        line(True, "symbol list", f"{len(market.universe()):,} tradable symbols")
        b = market.session_bars(["AAPL", "BRK.B"], s)
        line(len(b) == 3, f"prices ({market.source.name})", f"SPY closed at {b['SPY']['close']:.2f} on {s}")
    except Exception as e:
        line(False, "prices", str(e)[:160])
    if market.source.name == "yahoo":
        line(None, "Alpaca keys are not set", "falling back to Yahoo's unofficial feed, which rate-limits")
    if not os.environ.get("SEC_CONTACT"):
        line(None, "SEC_CONTACT is not set", "the fundamentals tool will be off for every model")
    try:
        from .tools import sha
        line(True, "timestamp servers", f"{len(timestamp.stamp(sha('paperhands doctor')))} answered")
    except Exception as e:
        line(False, "timestamp servers", str(e)[:160])
    return ok


def loop(cycle, store, cfg):
    while True:
        try:
            if did := cycle.tick():
                log.info("; ".join(did))
                export(store, cfg, PUBLIC)
        except DataNotReady as e:
            log.info("waiting: %s", e); time.sleep(600)
        except Exception:
            log.exception("cycle failed; trying again in 10 minutes"); time.sleep(600)
        time.sleep(60)


def main():
    ap = argparse.ArgumentParser(prog="arena")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="check keys, model ids, prices and timestamps")
    sub.add_parser("trial", help="ask each model for one real decision; nothing is recorded")
    sub.add_parser("start", help="start the official clock at the last close")
    sub.add_parser("tick", help="run whatever is due once, then exit")
    r = sub.add_parser("run", help="serve the site and run the nightly cycle"); r.add_argument("--port", type=int, default=8080)
    v = sub.add_parser("verify", help="recompute everything from the public files"); v.add_argument("dir", nargs="?", default=str(PUBLIC))
    d = sub.add_parser("demo", help="build a rehearsal site from random traders"); d.add_argument("--out", default=str(config.ROOT / "demo")); d.add_argument("--history")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config.load_env()
    cfg = config.load()

    if a.cmd == "doctor":
        sys.exit(0 if doctor(cfg) else 1)
    if a.cmd == "verify":
        n, m, bad = __import__("arena.verify", fromlist=["verify"]).verify(a.dir, cfg)
        print("\n".join(bad) or f"Everything matches: {m} nightly commitments, {n:,} daily balances recomputed.")
        sys.exit(1 if bad else 0)
    if a.cmd == "demo":
        from .demo import build
        build(cfg, Path(a.out), a.history); return
    if a.cmd == "trial":
        from .trial import trial
        sys.exit(0 if trial(cfg) else 1)

    store = Store(DATA / "arena.db")
    cycle = Cycle(store, cfg, Market(), PUBLIC)
    if a.cmd == "start":
        if store.meta("start"):
            sys.exit(f"Already started on {store.meta('start')}. The clock is never reset.")
        if not doctor(cfg):
            sys.exit("\nNot started. Fix the failures above first.")
        s = cal.last_closed(datetime.now(cal.UTC), cfg["schedule"]["minutes_after_close"])
        opens = cal.open_at(cal.next_session(s))
        if datetime.now(cal.UTC) > opens - timedelta(hours=1):
            sys.exit(f"Too close to the open. Run this after {cal.close_at(cal.next_session(s)) + timedelta(minutes=cfg['schedule']['minutes_after_close']):%a %H:%M} New York time.")
        store.meta("start", s.isoformat())
        print(f"\nStarted at the {s} close. First trades fill at the open on {cal.next_session(s)}. Now run: python -m arena run")
        return
    if a.cmd == "tick":
        print(cycle.tick() or "Nothing is due."); export(store, cfg, PUBLIC); return
    export(store, cfg, PUBLIC)
    from .server import serve
    threading.Thread(target=loop, args=(cycle, store, cfg), daemon=True).start()
    serve(PUBLIC, a.port).serve_forever()


main()
