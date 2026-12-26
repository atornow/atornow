"""Writes the static site's data. Everything under public/ is safe to publish."""
import json, shutil
from datetime import date

from . import calendar as cal
from .config import ROOT


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    tmp.replace(path)


def export(store, cfg, public, mode="live"):
    for f in (ROOT / "site").iterdir():
        public.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, public / f.name)
    s = store
    sessions = [r["session"] for r in s.all("select distinct session from day order by session")]
    idx = {d: i for i, d in enumerate(sessions)}
    runs, order = [], {m["key"]: i for i, m in enumerate(cfg["models"])}
    by = {}
    for r in s.all("select pid, session, equity from day order by session"):
        by.setdefault(r["pid"], []).append((idx[r["session"]], round(r["equity"], 2)))
    stats = {r["pid"]: r for r in s.all("select pid, count(*) n, sum(status='ok') ok from decision group by pid")}
    usd = {r["provider"]: r["t"] for r in s.all("select provider, sum(usd) t from spend group by provider")}
    for p in s.all("select * from portfolio"):
        pts = by.get(p["id"], [])
        trades = [f for d in s.all("select fills from day where pid=?", p["id"]) for f in json.loads(d["fills"]) if f["qty"]]
        st = stats.get(p["id"])
        runs.append({"id": p["id"], "model": p["model"], "prompt": p["prompt"], "run": p["run"], "kind": p["kind"], "from": pts[0][0] if pts else 0,
                     "equity": [v for _, v in pts], "trades": len(trades), "nights": st["n"] if st else 0, "answered": st["ok"] if st else 0})
        detail(s, p, trades, public)
    models = [{"key": m["key"], "label": m["label"], "slot": order[m["key"]] + 1, "kind": "model", "usd": round(usd.get(m["key"], 0), 2)} for m in cfg["models"]]
    from .agent import BASELINES
    models += [{"key": k, "label": v[0], "slot": 0, "kind": "baseline", "usd": 0} for k, v in BASELINES.items()]
    feed = []
    for r in s.all("select d.pid, d.session, d.record from decision d join portfolio p on p.id=d.pid where p.kind='model' and d.session=(select max(session) from manifest)"):
        rec = json.loads(r["record"])
        if rec["orders"]:
            feed.append({"pid": r["pid"], "session": r["session"], "summary": rec["summary"], "orders": [{k: o[k] for k in ("symbol", "action", "usd")} for o in rec["orders"]]})
    feed.sort(key=lambda f: -sum(o["usd"] for o in f["orders"]))
    manifests = [{"session": m["session"], "sha": m["sha"], "committed": m["committed"], "valid": bool(m["valid"]),
                  "proofs": sorted(x.name for x in (public / "proofs").glob(f"{m['session']}.json.*.ots"))} for m in s.all("select * from manifest order by session desc limit 60")]
    nxt = cal.next_session(date.fromisoformat(sessions[-1])).isoformat() if sessions else None
    write(public / "data/state.json", {"mode": mode, "start": s.meta("start"), "sessions": sessions, "next": nxt, "cash": cfg["starting_cash"], "rules": cfg["rules"],
                                       "budget": cfg["budget"], "prompts": [{"key": p, "text": t} for p, t in cfg["prompt_text"].items()], "models": models,
                                       "runs": runs, "feed": feed[:12], "manifests": manifests,
                                       "late": [r["session"] for r in s.all("select session from manifest where valid=0")]})
    if mode == "demo":      # one self-contained file, easy to host as a preview
        f = public / "data/state.json"
        write(f, {**json.loads(f.read_text()), "details": {r["id"]: json.loads((public / f"data/p/{r['id']}.json").read_text()) for r in runs}})
    # Raw material for `verify`.
    for r in s.all("select * from settled"):
        f = public / "settlements" / f"{r['session']}.json"
        if not f.exists():
            eq = {d["pid"]: d["equity"] for d in s.all("select pid, equity from day where session=?", r["session"])}
            from .store import canon
            joined = {p["id"] for p in s.all("select id from portfolio where joined < ?", r["session"])}
            write(f, canon({"prices": json.loads(r["prices"]), "equity": {k: v for k, v in eq.items() if k in joined}}))
    if mode == "live":
        for r in s.all("select d.pid, d.session, d.record from decision d join manifest m using(session)"):
            f = public / "records" / r["session"] / f"{r['pid']}.json"
            if not f.exists():
                write(f, r["record"])


def detail(s, p, trades, public):
    book = json.loads(p["book"])
    days = s.all("select session, fills, events from day where pid=? order by session desc limit 250", p["id"])
    tr = [{"session": d["session"], **{k: f[k] for k in ("symbol", "qty", "price", "usd", "note")}} for d in days for f in json.loads(d["fills"])][:120]
    dec = []
    for d in s.all("select session, status, sha, record from decision where pid=? order by session desc limit 40", p["id"]):
        r = json.loads(d["record"])
        dec.append({"session": d["session"], "status": d["status"], "sha": d["sha"], "summary": r["summary"], "orders": r["orders"], "usd": r["usd"],
                    "looked": [{"name": c["name"], "args": c["args"]} for t in r["rounds"] for c in t["calls"] if c["name"] != "submit_decision"]})
    write(public / f"data/p/{p['id']}.json", {"id": p["id"], "cash": book["cash"], "notes": p["notes"], "busted": book["busted"],
          "positions": [{"symbol": k, **{x: v[x] for x in ("qty", "px", "cost")}} for k, v in book["pos"].items()], "trades": tr, "decisions": dec})
