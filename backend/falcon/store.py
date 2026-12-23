"""SQLite persistence for signals, trades and engine state. One file per data source, so demo never mixes with paper."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .models import Signal, Trade


class Store:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            pragma journal_mode=wal;
            create table if not exists signals(id text primary key, ts text, symbol text, status text, body text);
            create index if not exists signals_ts on signals(ts);
            create table if not exists trades(id text primary key, closed text, symbol text, body text);
            create table if not exists events(n integer primary key autoincrement, ts text, kind text, body text);
            create table if not exists kv(k text primary key, v text);
        """)

    def save_signal(self, s: Signal) -> None:
        with self.db:
            self.db.execute("insert or replace into signals values(?,?,?,?,?)",
                            (s.id, s.ts.isoformat(), s.symbol, s.status, json.dumps(s.to_dict())))

    def signals(self, limit: int = 200) -> list[dict]:
        q = self.db.execute("select body from signals order by ts desc limit ?", (limit,))
        return [json.loads(r[0]) for r in q]

    def save_trade(self, t: Trade) -> None:
        with self.db:
            self.db.execute("insert or replace into trades values(?,?,?,?)",
                            (t.id, t.closed.isoformat(), t.symbol, json.dumps(t.to_dict())))

    def trades(self) -> list[Trade]:
        return [Trade.from_dict(json.loads(r[0])) for r in self.db.execute("select body from trades order by closed")]

    def event(self, ts: str, kind: str, body: dict[str, Any]) -> None:
        with self.db:
            self.db.execute("insert into events(ts,kind,body) values(?,?,?)", (ts, kind, json.dumps(body)))

    def events(self, limit: int = 100) -> list[dict]:
        q = self.db.execute("select ts,kind,body from events order by n desc limit ?", (limit,))
        return [{"ts": a, "kind": b, **json.loads(c)} for a, b, c in q]

    def get(self, k: str, default: Any = None) -> Any:
        r = self.db.execute("select v from kv where k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def set(self, k: str, v: Any) -> None:
        with self.db:
            self.db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))
