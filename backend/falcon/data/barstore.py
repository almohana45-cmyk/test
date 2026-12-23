"""Local cache of historical bars and the point-in-time candidate selection used by backtests."""
from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from ..clock import NY, is_trading_day, minutes_from_open, previous_trading_day
from ..config import StrategyConfig
from ..models import Bar
from ..state import DayContext, volume_profile


@dataclass
class Candidate:
    symbol: str
    day: date
    prev_close: float
    prev_high: float
    prev_low: float
    gap_pct: float


@dataclass
class Selection:
    candidates: list[Candidate] = field(default_factory=list)
    skipped_split: int = 0
    symbols_seen: int = 0


def select_candidates(raw: dict[str, list[Bar]], split: dict[str, list[Bar]], start: date, end: date,
                      cfg: StrategyConfig, min_gap_pct: float = 4.0, min_avg_dollar_volume: float = 200_000,
                      top_per_day: int = 30, lookback: int = 10) -> Selection:
    """Choose (symbol, day) pairs from facts known at 09:30: the opening print and PRIOR days only.

    Raw prices decide the $1-$5 filter. Split-adjusted ones would leak the future: a serial reverse-splitter that
    traded at $2 shows up at $200 today. Days near a split are skipped, because prior closes and volumes are then on
    another share basis.
    """
    sel = Selection(symbols_seen=len(raw))
    by_day: dict[date, list[Candidate]] = {}
    for sym, rows in raw.items():
        adj = {b.ts: b.close for b in split.get(sym, [])}
        for i in range(lookback, len(rows)):
            b, prev = rows[i], rows[i - 1]
            d = b.ts.astimezone(NY).date()
            if not start <= d <= end or prev.ts.astimezone(NY).date() != previous_trading_day(d):
                continue
            hist = rows[i - lookback:i]
            if not cfg.min_price <= b.open <= cfg.max_price:
                continue
            gap = (b.open / prev.close - 1) * 100
            if gap < min_gap_pct:
                continue
            factors = [adj[x.ts] / x.close for x in rows[i - lookback:i + 1] if x.ts in adj]
            if len(factors) != lookback + 1 or max(factors) / min(factors) > 1.02:
                sel.skipped_split += 1
                continue
            if sum(x.close * x.volume for x in hist) / lookback < min_avg_dollar_volume:
                continue
            by_day.setdefault(d, []).append(Candidate(sym, d, prev.close, prev.high, prev.low, round(gap, 2)))
    for d in sorted(by_day):
        sel.candidates += sorted(by_day[d], key=lambda c: (-c.gap_pct, c.symbol))[:top_per_day]
    return sel


class BarStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            create table if not exists bars(source text, symbol text, ts integer, o real, h real, l real, c real, v real,
                vw real, primary key(source, symbol, ts)) without rowid;
            create table if not exists candidates(source text, day text, symbol text, prev_close real, prev_high real,
                prev_low real, gap_pct real, primary key(source, day, symbol));
            create table if not exists regime(source text, day text, label text, primary key(source, day));
            create table if not exists meta(source text primary key, info text);
        """)

    def add_bars(self, source: str, bars: list[Bar]) -> None:
        with self.db:
            self.db.executemany("insert or replace into bars values(?,?,?,?,?,?,?,?,?)", [
                (source, b.symbol, int(b.ts.timestamp()), b.open, b.high, b.low, b.close, b.volume, b.vwap) for b in bars])

    def add_candidates(self, source: str, cands: list[Candidate]) -> None:
        with self.db:
            self.db.executemany("insert or replace into candidates values(?,?,?,?,?,?,?)", [
                (source, c.day.isoformat(), c.symbol, c.prev_close, c.prev_high, c.prev_low, c.gap_pct) for c in cands])

    def has_candidate(self, source: str, c: Candidate) -> bool:
        return self.db.execute("select 1 from candidates where source=? and day=? and symbol=?",
                               (source, c.day.isoformat(), c.symbol)).fetchone() is not None

    def set_regime(self, source: str, labels: dict[date, str]) -> None:
        with self.db:
            self.db.executemany("insert or replace into regime values(?,?,?)",
                                [(source, d.isoformat(), x) for d, x in labels.items()])

    def set_meta(self, source: str, info: str) -> None:
        with self.db:
            self.db.execute("insert or replace into meta values(?,?)", (source, info))

    def bars(self, source: str, symbol: str, start: datetime, end: datetime) -> list[Bar]:
        rows = self.db.execute("select ts,o,h,l,c,v,vw from bars where source=? and symbol=? and ts>=? and ts<? "
                               "order by ts", (source, symbol, int(start.timestamp()), int(end.timestamp())))
        return [Bar(symbol, datetime.fromtimestamp(r[0], UTC), *r[1:]) for r in rows]


class Dataset:
    """Lazily loads one day at a time: bars of that day plus a context built only from earlier sessions."""

    def __init__(self, store: BarStore, source: str, floats: dict[str, float] | None = None, lookback: int = 10):
        self.store, self.source, self.floats, self.lookback = store, source, floats or {}, lookback
        self.regime = dict(store.db.execute("select day,label from regime where source=?", (source,)).fetchall())
        row = store.db.execute("select info from meta where source=?", (source,)).fetchone()
        self.info = row[0] if row else ""
        self._cache: dict[date, list[tuple[str, DayContext, list[Bar]]]] = {}

    def days(self) -> list[date]:
        q = self.store.db.execute("select distinct day from candidates where source=? order by day", (self.source,))
        return [date.fromisoformat(r[0]) for r in q]

    def load(self, day: date) -> list[tuple[str, DayContext, list[Bar]]]:
        if day in self._cache:
            return self._cache[day]
        out = []
        start = datetime(day.year, day.month, day.day, tzinfo=NY)
        rows = self.store.db.execute("select symbol,prev_close,prev_high,prev_low from candidates where source=? and "
                                     "day=? order by symbol", (self.source, day.isoformat())).fetchall()
        for sym, pc, ph, pl in rows:
            today = self.store.bars(self.source, sym, start, start + timedelta(days=1))
            if not today:
                continue
            past: dict[date, list[Bar]] = {}
            for b in self.store.bars(self.source, sym, start - timedelta(days=self.lookback * 2 + 5), start):
                if 0 <= minutes_from_open(b.ts) < 390:
                    past.setdefault(b.ts.astimezone(NY).date(), []).append(b)
            sessions = [past[d] for d in sorted(past) if is_trading_day(d)][-self.lookback:]
            out.append((sym, DayContext(pc, ph, pl, volume_profile(sessions), self.floats.get(sym)), today))
        self._cache[day] = out
        return out


def load_floats(path: Path) -> dict[str, float]:
    """symbol,float_shares CSV kept by the user. No free API gives reliable float, so unknown stays unknown."""
    if not path.exists():
        return {}
    with path.open(newline="") as fh:
        out = {}
        for r in csv.DictReader(fh):
            try:
                v = float(r["float_shares"].replace(",", ""))
            except (KeyError, ValueError, AttributeError):
                continue
            if v > 0:
                out[r["symbol"].strip().upper()] = v
        return out


async def download(api, store: BarStore, start: date, end: date, cfg: StrategyConfig, feed: str = "sip",
                   progress=print, source: str | None = None, **select) -> Selection:
    """Build a dataset: whole-market daily bars -> point-in-time candidates -> their 1-minute bars."""
    source = source or f"alpaca-{feed}"
    assets = await api.assets(include_inactive=True)
    symbols = sorted({a["symbol"] for a in assets})
    inactive = sum(a["status"] == "inactive" for a in assets)
    progress(f"{len(symbols)} symbols, {inactive} of them delisted/inactive")
    warm = start - timedelta(days=45)
    raw = await api.bars(symbols, "1Day", warm, end, "raw", feed)
    split = await api.bars(symbols, "1Day", warm, end, "split", feed)
    sel = select_candidates(raw, split, start, end, cfg, **select)
    progress(f"{len(sel.candidates)} candidate symbol-days ({sel.skipped_split} skipped near a split)")
    spy = (await api.bars(["SPY"], "1Day", warm, end, "split", feed)).get("SPY", [])
    labels = {}
    for i in range(20, len(spy)):
        d = spy[i].ts.astimezone(NY).date()
        labels[d] = "spy_above_20d" if spy[i - 1].close > sum(b.close for b in spy[i - 20:i]) / 20 else "spy_below_20d"
    store.set_regime(source, labels)
    for n, c in enumerate(sel.candidates, 1):
        t0 = datetime(c.day.year, c.day.month, c.day.day, tzinfo=NY)
        # Resume by candidate, not by bars: this day's bars may exist only as warm-up of a later one, without their own
        if not store.has_candidate(source, c):
            got = await api.bars([c.symbol], "1Min", t0 - timedelta(days=16), t0 + timedelta(hours=20), "raw", feed)
            store.add_bars(source, got.get(c.symbol, []))
            store.add_candidates(source, [c])
        if n % 100 == 0:
            progress(f"{n}/{len(sel.candidates)} symbol-days")
    store.set_meta(source, f"{start}..{end}; {len(symbols)} symbols incl. {inactive} inactive; "
                           f"{len(sel.candidates)} symbol-days; {sel.skipped_split} skipped near splits")
    return sel
