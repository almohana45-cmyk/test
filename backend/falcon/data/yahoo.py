"""Free research data without an account: Yahoo Finance charts plus Nasdaq Trader's symbol lists.

RESEARCH ONLY, never a live signal source. Yahoo's endpoints are unofficial and may change or refuse service at any time,
1-minute history reaches back about 30 days, and the symbol lists hold only today's listings (survivorship bias).
Implements the three calls `barstore.download` needs, with the same signatures as AlpacaData.
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, date, datetime, timedelta

import httpx

from ..clock import NY, is_trading_day, session
from ..models import Bar
from .alpaca import _NOT_COMMON, DataError

YAHOO = "https://query2.finance.yahoo.com"
LISTS = "https://www.nasdaqtrader.com/dynamic/SymDir/"
MINUTE_DAYS = 29                       # Yahoo refuses 1-minute requests older than 30 days
CHUNK = timedelta(days=7)              # and longer than 8 days at once


def _unix(d: datetime | date) -> int:
    return int((d if isinstance(d, datetime) else datetime(d.year, d.month, d.day, tzinfo=NY)).timestamp())


def parse_symbols(text: str, main_only: bool = False) -> list[str]:
    """Plain common-stock tickers from nasdaqlisted.txt / otherlisted.txt."""
    lines = text.splitlines()
    head = lines[0].split("|")
    out = []
    for line in lines[1:]:
        r = dict(zip(head, line.split("|"), strict=False))
        sym = r.get("Symbol") or r.get("ACT Symbol") or ""
        if r.get("Test Issue") != "N" or r.get("ETF") == "Y" or (main_only and r.get("Exchange") not in ("N", "A")):
            continue
        if re.fullmatch(r"[A-Z]{1,5}", sym) and not _NOT_COMMON.search(r.get("Security Name", "")):
            out.append(sym)
    return out


def parse_chart(symbol: str, result: dict, daily: bool) -> tuple[list[Bar], list[tuple[int, float]]]:
    """Completed regular-session bars, split-adjusted as Yahoo sends them, and the splits as (time, new/old ratio)."""
    q = result["indicators"]["quote"][0]
    bars = []
    for i, t in enumerate(result.get("timestamp") or []):
        row = [q[k][i] for k in ("open", "high", "low", "close", "volume")]
        if None in row[:4] or min(row[:4]) <= 0:
            continue                   # a minute without trades is a gap, not a flat bar
        ts = datetime.fromtimestamp(t, UTC)
        if not daily:
            d = ts.astimezone(NY).date()
            if t % 60 or not is_trading_day(d) or not session(d)[0] <= ts < session(d)[1]:
                continue               # Yahoo appends the live price, and a 16:00 row, as if they were bars
        o, h, lo, c = (round(x, 4) for x in row[:4])
        bars.append(Bar(symbol, ts, o, max(o, h, lo, c), min(o, h, lo, c), c, float(row[4] or 0)))
    splits = [(int(s["date"]), s["numerator"] / s["denominator"])
              for s in (result.get("events", {}).get("splits") or {}).values() if s.get("numerator") and s.get("denominator")]
    return bars, sorted(splits)


def unadjust(bars: list[Bar], splits: list[tuple[int, float]]) -> list[Bar]:
    """Prices as they traded that day: undo every split that happened AFTER the bar."""
    out = []
    for b in bars:
        f = 1.0
        for t, ratio in splits:
            if t > b.ts.timestamp():
                f *= ratio
        out.append(b if f == 1 else Bar(b.symbol, b.ts, *(round(x * f, 4) for x in (b.open, b.high, b.low, b.close)),
                                        b.volume / f))
    return out


class YahooData:
    def __init__(self, min_price: float = 1.0, max_price: float = 5.0, per_second: float = 5, progress=print,
                 transport: httpx.AsyncBaseTransport | None = None):
        # wide on purpose: a stock is dropped only if it was never near the traded range in the whole window
        self.low, self.high, self.progress = min_price * 0.7, max_price * 1.3, progress
        self._gap, self._next = 1 / per_second, 0.0
        self._sem = asyncio.Semaphore(6)
        self._daily: dict[str, tuple[list[Bar], list[tuple[int, float]]]] = {}
        self._minute: dict[str, list[Bar]] = {}
        self.failed: set[str] = set()
        self.http = httpx.AsyncClient(timeout=30, transport=transport, headers={"User-Agent": "Mozilla/5.0"})

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _get(self, url: str, params: dict | None = None) -> httpx.Response | None:
        """None when Yahoo does not know the symbol. Backs off on 429; gives up loudly rather than return holes."""
        for attempt in range(5):
            async with self._sem:
                wait = self._next - time.monotonic()
                self._next = max(time.monotonic(), self._next) + self._gap
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    r = await self.http.get(url, params=params)
                except httpx.TransportError:
                    r = None
            if r is not None:
                if r.status_code == 200:
                    return r
                if r.status_code in (400, 404, 422):
                    return None
                if r.status_code != 429 and r.status_code < 500:
                    raise DataError(f"HTTP {r.status_code} from {httpx.URL(url).host}")
            await asyncio.sleep(2 ** attempt)
        raise DataError(f"{httpx.URL(url).host} kept refusing or failing; try again later")

    async def assets(self, include_inactive: bool = False) -> list[dict]:
        """Today's listings that closed near the traded range at least once in 3 months. No delisted names exist here."""
        a, b = await asyncio.gather(self._get(LISTS + "nasdaqlisted.txt"), self._get(LISTS + "otherlisted.txt"))
        if a is None or b is None:
            raise DataError("symbol lists not available")
        names = sorted(set(parse_symbols(a.text)) | set(parse_symbols(b.text, main_only=True)))

        async def near(chunk: list[str]) -> list[str]:
            r = await self._get(YAHOO + "/v7/finance/spark", {"symbols": ",".join(chunk), "range": "3mo", "interval": "1d"})
            keep = []
            for x in (r.json()["spark"]["result"] or []) if r else []:
                closes = [c for c in x["response"][0]["indicators"]["quote"][0].get("close") or [] if c]
                if any(self.low <= c <= self.high for c in closes):
                    keep.append(x["symbol"])
            return keep
        found = await asyncio.gather(*(near(names[i:i + 20]) for i in range(0, len(names), 20)))
        keep = sorted(s for part in found for s in part)
        self.progress(f"{len(names)} listed common stocks, {len(keep)} of them near the price range")
        return [{"symbol": s, "status": "active"} for s in keep]

    async def _chart(self, symbol: str, interval: str, start: int, end: int):
        r = await self._get(f"{YAHOO}/v8/finance/chart/{symbol}", {
            "interval": interval, "period1": start, "period2": end, "events": "split"})
        res = r.json()["chart"]["result"] if r else None
        return parse_chart(symbol, res[0], interval == "1d") if res else None

    async def _load_daily(self, symbol: str, start: int) -> None:
        if symbol not in self._daily:
            got = await self._chart(symbol, "1d", start, int(time.time()))
            if got is None:
                self.failed.add(symbol)
            self._daily[symbol] = got or ([], [])

    async def _load_minute(self, symbol: str) -> None:
        if symbol in self._minute:
            return
        now = datetime.now(UTC)
        t, parts = now - timedelta(days=MINUTE_DAYS), []
        while t < now:
            parts.append(self._chart(symbol, "1m", int(t.timestamp()), int(min(t + CHUNK, now).timestamp())))
            t += CHUNK
        got = await asyncio.gather(*parts)
        if None in got:
            self.failed.add(symbol)
        rows = {b.ts: b for g in got if g for b in g[0]}
        self._minute[symbol] = [rows[k] for k in sorted(rows)]

    async def bars(self, symbols: list[str], timeframe: str, start: datetime | date, end: datetime | date,
                   adjustment: str = "raw", feed: str | None = None) -> dict[str, list[Bar]]:
        lo, hi = _unix(start), _unix(end) + (0 if isinstance(end, datetime) else 86400)
        await asyncio.gather(*(self._load_daily(s, lo) for s in symbols))       # also the source of split dates
        if timeframe == "1Min":
            await asyncio.gather(*(self._load_minute(s) for s in symbols))
        out = {}
        for s in symbols:
            daily, splits = self._daily[s]
            rows = [b for b in (self._minute[s] if timeframe == "1Min" else daily) if lo <= b.ts.timestamp() < hi]
            if rows:
                out[s] = unadjust(rows, splits) if adjustment == "raw" else rows
        return out
