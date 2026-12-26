import json, sqlite3, threading
from pathlib import Path

SCHEMA = """
create table if not exists meta(k text primary key, v text);
create table if not exists portfolio(id text primary key, model text, label text, prompt text, run integer, kind text, joined text, book text, notes text);
create table if not exists day(pid text, session text, equity real, cash real, gross real, fills text, events text, primary key(pid, session));
create table if not exists decision(pid text, session text, status text, sha text, record text, primary key(pid, session));
create table if not exists settled(session text primary key, prices text, sha text);
create table if not exists manifest(session text primary key, body text, sha text, committed text, valid integer);
create table if not exists spend(ts text, provider text, month text, usd real);
"""


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)

    def all(self, q, *a):
        with self.lock:
            return self.db.execute(q, a).fetchall()

    def one(self, q, *a):
        r = self.all(q, *a)
        return r[0] if r else None

    def run(self, q, *a):
        with self.lock:
            self.db.execute(q, a)

    def __enter__(self):
        self.lock.acquire(); self.db.execute("begin immediate"); return self

    def __exit__(self, t, *_):
        self.db.execute("rollback" if t else "commit"); self.lock.release()

    def meta(self, k, v=None):
        if v is not None:
            self.run("insert or replace into meta values(?,?)", k, v)
            return v
        r = self.one("select v from meta where k=?", k)
        return r["v"] if r else None
