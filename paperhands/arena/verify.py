"""Recompute the whole experiment from its published files.

Needs only public/: it re-hashes every decision, follows the hash chain, replays
every order through the same ledger, and compares every balance to the cent.
"""
import json
from pathlib import Path

from . import ledger
from .store import canon
from .tools import sha


def verify(public, cfg):
    public, bad = Path(public), []
    state = json.loads((public / "data/state.json").read_text())
    prev, books, checked = None, {}, 0
    manifests = {f.stem: f.read_text() for f in sorted((public / "proofs").glob("*.json"))}
    sessions = state["sessions"]
    for i, s in enumerate(sessions):
        if i:
            before = sessions[i - 1]
            raw = (public / "settlements" / f"{s}.json").read_text()
            doc, orders = json.loads(raw), {}
            if s in manifests and json.loads(manifests[s])["settlement_sha256"] != sha(raw):
                bad.append(f"{s}: prices or balances changed after they were committed")
            if before in manifests and before not in state["late"]:
                for pid in json.loads(manifests[before])["decisions"]:
                    rec = json.loads((public / "records" / before / f"{pid}.json").read_text())
                    orders[pid] = [{"id": n, **{k: o[k] for k in ("symbol", "action", "usd")}} for n, o in enumerate(rec["orders"])]
            for pid in books:
                books[pid], _, _ = ledger.settle(books[pid], before, s, doc["prices"], orders.get(pid, []), cfg["rules"])
                if abs(ledger.equity(books[pid]) - doc["equity"][pid]) > 0.005:
                    bad.append(f"{s} {pid}: published {doc['equity'][pid]:.2f}, recomputed {ledger.equity(books[pid]):.2f}")
                checked += 1
        if s in manifests:
            m = json.loads(manifests[s])
            if m["previous"] != prev:
                bad.append(f"{s}: the hash chain is broken")
            prev = sha(manifests[s])
            for pid, h in m["decisions"].items():
                f = public / "records" / s / f"{pid}.json"
                if not f.exists() or sha(f.read_text()) != h:
                    bad.append(f"{s} {pid}: the decision does not match its commitment")
                books.setdefault(pid, ledger.new_book(state["cash"]))
            for f in (public / "proofs").glob(f"{s}.json.*.ots"):
                if bytes.fromhex(prev) not in f.read_bytes():
                    bad.append(f"{f.name}: the timestamp is for a different file")
    for r in state["runs"]:          # what the charts actually draw
        if r["equity"] and r["id"] in books and abs(ledger.equity(books[r["id"]]) - r["equity"][-1]) > 0.01:
            bad.append(f"{r['id']}: the chart shows a different balance")
    return checked, len(manifests), bad
