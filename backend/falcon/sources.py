"""Where live bars come from: Alpaca, or a synthetic generator that exists only to show the interface."""
from __future__ import annotations

import asyncio
import logging
import math
import random
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from .clock import NY, is_trading_day, minutes_from_open, phase, previous_trading_day, session, utcnow
from .data.alpaca import AlpacaData, AlpacaStream, DataError
from .models import Bar, News, Quote
from .state import DayContext, volume_profile

if TYPE_CHECKING:
    from .engine import Engine

log = logging.getLogger("falcon.source")


class DemoSource:
    """SYNTHETIC random-walk market, one simulated minute per `speed` seconds. Tickers are DEMO1..DEMO8."""
    name = "demo"

    def __init__(self, engine: Engine, speed: float = 1.0, seed: int | None = None):
        self.e, self.speed, self.rng = engine, speed, random.Random(seed)
        self.clock = utcnow()
        self.connected, self.error = True, ""

    def now(self) -> datetime:
        return self.clock

    async def run(self) -> None:
        day = previous_trading_day(utcnow().astimezone(NY).date())
        while True:
            await self.play(day)
            await asyncio.sleep(self.speed * 5)
            day += timedelta(days=1)
            while not is_trading_day(day):
                day += timedelta(days=1)

    async def play(self, day) -> None:
        r = self.rng
        open_utc, close_utc = (x.astimezone(UTC) for x in session(day))
        syms = {}
        for i in range(1, 9):
            pc = r.uniform(1.2, 3.8)
            hot = i <= 5
            syms[f"DEMO{i}"] = {"p": pc * (1 + (r.uniform(0.04, 0.2) if hot else r.uniform(-0.02, 0.02))), "hot": hot,
                                "burst": sorted(r.sample(range(6, 240), 4)) if hot else []}
            prof = [30_000 * (m + 1) ** 0.85 for m in range(390)]
            self.e.add_symbol(f"DEMO{i}", DayContext(pc, pc * 1.03, pc * 0.96, prof,
                                                    r.choice([None, 6e6, 15e6, 60e6])), day)
            st = self.e.trader.states[f"DEMO{i}"]
            st.news_known = True
            st.news = [News(f"d{i}", open_utc - timedelta(hours=1), f"SYNTHETIC headline for DEMO{i}", [f"DEMO{i}"],
                            "demo", "", ["contract"])] if hot and r.random() < 0.6 else []
        t = open_utc - timedelta(minutes=30)
        while t < close_utc:
            m = minutes_from_open(t)
            bars = []
            for name, s in syms.items():
                active = any(0 <= m - b < 18 for b in s["burst"])
                o, sd = s["p"], 0.004 if s["hot"] else 0.002
                c = max(0.6, o * math.exp(r.gauss(0.0045 if active else -0.0003, sd)))
                hi, lo = max(o, c) * (1 + abs(r.gauss(0, sd / 2))), min(o, c) * (1 - abs(r.gauss(0, sd / 2)))
                v = int(r.lognormvariate(11.2 + 1.6 * active, 0.5) * (1 if s["hot"] else 0.2) * (0.2 if m < 0 else 1))
                bars.append(Bar(name, t, round(o, 4), round(hi, 4), round(lo, 4), round(c, 4), v))
                s["p"] = c
            t += timedelta(minutes=1)
            self.clock = t
            for b in bars:
                bid = math.floor(b.close * 100) / 100
                self.e.on_quote(Quote(b.symbol, t, bid, round(bid + 0.01, 2), 800, 600))
            await self.e.process(bars)
            await asyncio.sleep(self.speed)


class AlpacaSource:
    name = "alpaca"

    def __init__(self, engine: Engine, key: str, secret: str, feed: str, max_symbols: int, floats: dict[str, float]):
        self.e, self.feed, self.max_symbols, self.floats = engine, feed, max_symbols, floats
        self.api = AlpacaData(key, secret, feed)
        self.stream = AlpacaStream(key, secret, feed, self._bar, engine.on_quote, engine.on_status)
        self._buf: list[Bar] = []
        self._flush: asyncio.Task | None = None
        self._assets: tuple[object, list[str]] = (None, [])
        self._pool: list[str] = []
        self._pool_at: datetime | None = None
        self._ready: dict[str, object] = {}
        self.error = ""

    @property
    def connected(self) -> bool:
        return self.stream.connected

    def now(self) -> datetime:
        return utcnow()

    async def run(self) -> None:
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(self.stream.run())
                tg.create_task(self._loop(self.refresh_universe, 60))
                tg.create_task(self._loop(self.refresh_news, 60))
        finally:
            await self.api.aclose()

    async def _loop(self, fn, every: float) -> None:
        while True:
            try:
                if phase(self.now()) in ("premarket", "open"):
                    await fn()
                    self.error = ""
            except DataError as e:
                self.error = str(e)
                log.warning("%s: %s", fn.__name__, e)
            await asyncio.sleep(every)

    # Bars of one minute arrive over a second or two. Batch them, so the best score wins, not the first to arrive.
    async def _bar(self, b: Bar) -> None:
        self._buf.append(b)
        if self._flush is None or self._flush.done():
            self._flush = asyncio.create_task(self._flush_later())

    async def _flush_later(self) -> None:
        while self._buf:
            await asyncio.sleep(1.5)
            bars, self._buf = self._buf, []
            try:
                await self.e.process([b for b in bars if b.symbol in self._ready])
            except Exception:
                log.exception("processing failed: entries stay blocked by the stale-data checks")

    async def refresh_universe(self) -> None:
        """All eligible names every 10 minutes; those near the price band every minute; stream the most active."""
        now, cfg = self.now(), self.e.profile.strategy
        day = now.astimezone(NY).date()
        if self._assets[0] != day:
            self._assets = (day, [a["symbol"] for a in await self.api.assets() if a.get("tradable")])
            self._pool_at = None
        full = self._pool_at is None or (now - self._pool_at).total_seconds() > 600
        snaps = await self.api.snapshots(self._assets[1] if full else self._pool)
        rows, pool = [], []
        for sym, s in snaps.items():
            r = snapshot_row(sym, s, day)
            if not r:
                continue
            if cfg.min_price * 0.8 <= r["price"] <= cfg.max_price * 1.2:
                pool.append(sym)
            if cfg.min_price <= r["price"] <= cfg.max_price and r["change_pct"] >= 3:
                rows.append(r)
        if full:
            self._pool, self._pool_at = pool, now
        rows.sort(key=lambda r: -min(r["change_pct"], 60) * math.log10(max(r["dollar_volume"], 10)))
        self.e.movers = rows[:50]
        keep = set(self.e.trader.broker.positions) | set(self.e.trader.broker.pending)
        wanted = list(keep) + [r["symbol"] for r in rows if r["symbol"] not in keep]
        wanted = wanted[:self.max_symbols]
        for sym in wanted:
            if self._ready.get(sym) != day:
                await self.prepare(sym, day)
        ready = {s for s in wanted if self._ready.get(s) == day}
        await self.stream.set_symbols(ready)
        self.e.watch = ready

    async def prepare(self, sym: str, day) -> None:
        """History for RVOL and levels (split-adjusted to today's basis), then replay today without trading."""
        start = datetime(day.year, day.month, day.day, tzinfo=NY)
        minute = (await self.api.bars([sym], "1Min", start - timedelta(days=16), self.now(), "split")).get(sym, [])
        daily = (await self.api.bars([sym], "1Day", start - timedelta(days=16), self.now(), "split")).get(sym, [])
        past: dict = {}
        today = []
        for b in minute:
            d = b.ts.astimezone(NY).date()
            if d == day:
                today.append(b)
            elif 0 <= minutes_from_open(b.ts) < 390:
                past.setdefault(d, []).append(b)
        prev = [b for b in daily if b.ts.astimezone(NY).date() < day]
        ctx = DayContext(volume_profile=volume_profile([past[d] for d in sorted(past)][-10:]),
                         float_shares=self.floats.get(sym))
        if prev:
            ctx.prev_close, ctx.prev_high, ctx.prev_low = prev[-1].close, prev[-1].high, prev[-1].low
        st = self.e.add_symbol(sym, ctx, day)
        cutoff = self.now() - timedelta(minutes=1)
        for b in today:
            if b.ts <= cutoff:                       # a forming bar is not a bar
                st.update(b)
        self._ready[sym] = day

    async def refresh_news(self) -> None:
        if not self.stream.symbols:
            return
        for n in await self.api.news(sorted(self.stream.symbols), self.now() - timedelta(hours=24)):
            for sym in n.symbols:
                st = self.e.trader.states.get(sym)
                if st and all(x.id != n.id for x in st.news):
                    st.news = sorted([*st.news, n], key=lambda x: x.ts)[-20:]
        for sym in self.stream.symbols:
            if sym in self.e.trader.states:
                self.e.trader.states[sym].news_known = True


def snapshot_row(sym: str, s: dict, day) -> dict | None:
    """Scanner row from one Alpaca snapshot. Before today's first daily bar, `dailyBar` still holds the last session."""
    trade, daily, prev = s.get("latestTrade") or {}, s.get("dailyBar") or {}, s.get("prevDailyBar") or {}
    if not trade.get("p") or not daily.get("c"):
        return None
    is_today = datetime.fromisoformat(daily["t"].replace("Z", "+00:00")).astimezone(NY).date() == day
    ref = prev.get("c") if is_today else daily["c"]
    if not ref:
        return None
    vol = daily["v"] if is_today else 0
    return {"symbol": sym, "price": trade["p"], "change_pct": round((trade["p"] / ref - 1) * 100, 2), "volume": vol,
            "dollar_volume": round(vol * trade["p"]), "ts": trade.get("t")}
