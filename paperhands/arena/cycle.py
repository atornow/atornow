"""The nightly cycle: settle the day, ask every model, commit before the open."""
import json, logging, random, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from . import agent, calendar as cal, ledger, timestamp
from .store import canon
from .tools import Tools, sha

log = logging.getLogger("paperhands")


class Purse:
    """Hard monthly cap per provider, plus a nightly share so that one busy
    week cannot starve the rest of the month. Survives restarts."""
    def __init__(self, store, provider, cap, session):
        self.s, self.p, self.month, self.lock, self.held = store, provider, session[:7], threading.Lock(), 0.0
        self.spent = store.one("select coalesce(sum(usd),0) t from spend where provider=? and month=?", provider, self.month)["t"]
        left = max(0.0, cap - self.spent)
        nights = cal.sessions_left_in_month(date.fromisoformat(session))
        self.limit = self.spent + min(left, 1.5 * left / nights)

    def reserve(self, usd):
        with self.lock:
            if self.spent + self.held + usd > self.limit:
                return False
            self.held += usd
            return True

    def settle(self, reserved, usd):
        with self.lock:
            self.held -= reserved
            self.spent += usd
        if usd:
            self.s.run("insert into spend values(?,?,?,?)", datetime.now(cal.UTC).isoformat(), self.p, self.month, usd)


class Cycle:
    def __init__(self, store, cfg, market, public, stamp=timestamp.stamp, clock=lambda: datetime.now(cal.UTC)):
        self.s, self.cfg, self.market, self.public, self.stamp, self.now = store, cfg, market, public, stamp, clock

    # -- entrants ----------------------------------------------------------
    def entrants(self):
        for kind, (label, runs) in agent.BASELINES.items():
            for r in range(1, (runs or self.cfg["runs"]) + 1):
                yield dict(id=f"{kind}-{r}", model=kind, label=label, prompt=None, run=r, kind="baseline")
        for m in self.cfg["models"]:
            for p in self.cfg["prompts"]:
                for r in range(1, self.cfg["runs"] + 1):
                    yield dict(id=f"{m['key']}-{p}-{r}", model=m["key"], label=m["label"], prompt=p, run=r, kind="model")

    def enroll(self, session):
        for e in self.entrants():
            if not self.s.one("select 1 from portfolio where id=?", e["id"]):
                cash = self.cfg["starting_cash"]
                with self.s:
                    self.s.run("insert into portfolio values(?,?,?,?,?,?,?,?,?)", e["id"], e["model"], e["label"], e["prompt"], e["run"], e["kind"],
                               session, canon(ledger.new_book(cash)), "")
                    self.s.run("insert into day values(?,?,?,?,?,?,?)", e["id"], session, cash, cash, 0.0, "[]", "[]")

    # -- main entry --------------------------------------------------------
    def tick(self):
        """Do whatever is due. Safe to call at any time, any number of times."""
        start = self.s.meta("start")
        if not start:
            return None
        now, sch = self.now(), self.cfg["schedule"]
        target = cal.last_closed(now, sch["minutes_after_close"])
        if target.isoformat() < start:
            return None
        did = []
        last = date.fromisoformat(self.s.meta("settled") or start)
        while last < target:
            last = cal.next_session(last)
            self.settle(last.isoformat())
            did.append(f"settled {last}")
        s = target.isoformat()
        nxt = cal.next_session(target)
        cutoff = cal.open_at(nxt) - timedelta(minutes=sch["cutoff_minutes_before_open"])
        if not self.s.one("select 1 from manifest where session=?", s) and now < cutoff:
            self.decide(s, nxt.isoformat(), cal.open_at(nxt))
            did.append(f"decided {s}")
        return did or None

    # -- settle ------------------------------------------------------------
    def settle(self, session):
        prev = self.s.meta("settled") or self.s.meta("start")
        ok = self.s.one("select valid from manifest where session=?", prev)
        jobs, syms = [], set()
        for p in self.s.all("select * from portfolio"):
            d = self.s.one("select record from decision where pid=? and session=?", p["id"], prev) if ok and ok["valid"] else None
            book, orders = json.loads(p["book"]), json.loads(d["record"])["orders"] if d else []
            orders = [{"id": i, **{k: o[k] for k in ("symbol", "action", "usd")}} for i, o in enumerate(orders)]
            jobs.append((p["id"], book, orders))
            syms |= set(book["pos"]) | {o["symbol"] for o in orders}
        bars = self.market.session_bars(syms, session)
        keep = {s: {k: b[k] for k in ("open", "close", "adv", "div", "split")} for s, b in sorted(bars.items()) if s in syms or s == "SPY"}
        eqs = {}
        with self.s:
            for pid, book, orders in jobs:
                b, fills, events = ledger.settle(book, prev, session, keep, orders, self.cfg["rules"])
                eqs[pid] = ledger.equity(b)
                self.s.run("update portfolio set book=? where id=?", canon(b), pid)
                self.s.run("insert into day values(?,?,?,?,?,?,?)", pid, session, eqs[pid], b["cash"], ledger.gross(b), canon(fills), canon(events))
            prices = canon(keep)
            self.s.run("insert into settled values(?,?,?)", session, prices, sha(canon({"prices": keep, "equity": eqs})))
            self.s.meta("settled", session)
        log.info("settled %s: %d portfolios, %d symbols", session, len(jobs), len(keep))

    # -- decide ------------------------------------------------------------
    def last_open(self, pid, session):
        d = self.s.one("select fills, events from day where pid=? and session=?", pid, session)
        if not d:
            return []
        out = [f"- {'Bought' if f['qty'] > 0 else 'Sold'} {abs(f['qty']):,.4f} {f['symbol']} at {f['price']:.2f} (${abs(f['usd']):,.2f}){' - ' + f['note'] if f['note'] else ''}"
               if f["qty"] else f"- {f['symbol']} order did not fill: {f['note']}" for f in json.loads(d["fills"])]
        return out + [f"- {e['type'].replace('_', ' ')} {e.get('symbol', '')} {e['usd']:+,.2f}" for e in json.loads(d["events"])
                      if e.get("usd") and e["type"] != "financing"]

    def decide(self, session, nxt, opens):
        self.enroll(session)
        self.market.new_night()
        tools = Tools(self.market, session)
        packet = self.s.meta(f"packet:{session}") or self.s.meta(f"packet:{session}", agent.build_packet(self.market, session))
        have = {r["pid"] for r in self.s.all("select pid from decision where session=?", session)}
        todo = [p for p in self.s.all("select * from portfolio") if p["id"] not in have]
        active = {e["id"] for e in self.entrants()}
        models = {m["key"]: m for m in self.cfg["models"]}
        # Nobody is always first in the queue when money or time runs short.
        random.Random(session).shuffle(todo)

        def save(pid, rec):
            rec = {"portfolio": pid, "session": session, "for_session": nxt, **rec}
            body = canon(rec)
            with self.s:
                self.s.run("insert or replace into decision values(?,?,?,?,?)", pid, session, rec["status"], sha(body), body)
                if rec["status"] == "ok" and rec["notes"]:
                    self.s.run("update portfolio set notes=? where id=?", rec["notes"], pid)

        def one(p, purse):
            book = json.loads(p["book"])
            if book["busted"]:
                return save(p["id"], {"orders": [], "summary": "Bust.", "notes": "", "status": "bust", "usd": 0.0, "rounds": []})
            tries = []
            for i in range(2):
                rec = agent.decide(models[p["model"]], p["prompt"], self.cfg, tools, packet, book, p["notes"], self.last_open(p["id"], session), nxt, purse)
                if rec["status"] != "error":
                    break
                log.warning("%s: %s", p["id"], rec["error"])
                tries.append(rec["error"])
                time.sleep(0 if i else self.cfg.get("retry_wait", 20))
            rec["failed_attempts"] = tries
            save(p["id"], rec)

        pools = []
        for p in todo:
            if p["kind"] == "baseline":
                save(p["id"], agent.baseline(p["model"], p["run"], session, json.loads(p["book"]), p["joined"] == session))
        try:
            jobs = []
            for key, m in models.items():
                mine = [p for p in todo if p["model"] == key and p["kind"] == "model" and p["id"] in active]
                if not mine:
                    continue
                purse = Purse(self.s, m.get("provider", key), self.cfg["budget"]["usd_per_provider_per_month"], session)
                ex = ThreadPoolExecutor(self.cfg["budget"]["workers_per_provider"])
                pools.append(ex)
                jobs += [ex.submit(one, p, purse) for p in mine]
            for j in jobs:
                j.result(timeout=max(1.0, (opens - self.now()).total_seconds() - 300))
        except TimeoutError:
            log.error("ran out of time; undecided portfolios hold")
        finally:
            for ex in pools:
                ex.shutdown(wait=False, cancel_futures=True)
        self.commit(session, nxt, opens, sha(packet))

    # -- commit ------------------------------------------------------------
    def commit(self, session, nxt, opens, packet_sha):
        prev = self.s.one("select sha from manifest order by session desc limit 1")
        last = self.s.one("select sha from settled where session=?", session)
        body = canon({"session": session, "for_session": nxt, "previous": prev["sha"] if prev else None, "config_sha256": self.cfg["sha256"],
                      "prompts_sha256": {p: sha(t) for p, t in self.cfg["prompt_text"].items()}, "packet_sha256": packet_sha,
                      "settlement_sha256": last["sha"] if last else None,
                      "decisions": {d["pid"]: d["sha"] for d in self.s.all("select pid, sha from decision where session=? order by pid", session)}})
        digest = sha(body)
        proofs = self.stamp(digest)
        done = self.now()
        # Orders only count if the commitment existed before the opening bell.
        self.s.run("insert into manifest values(?,?,?,?,?)", session, body, digest, done.isoformat(), int(done < opens))
        d = self.public / "proofs"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{session}.json").write_text(body)
        for name, b in proofs.items():
            (d / f"{session}.json.{name}.ots").write_bytes(b)
        log.info("committed %s as %s", session, digest)
