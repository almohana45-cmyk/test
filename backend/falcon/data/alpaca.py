"""Alpaca market data: REST (read only) and the real-time stream."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime

import httpx
import websockets

from ..models import Bar, News, Quote
from .news import tag

log = logging.getLogger("falcon.alpaca")
DATA_URL = "https://data.alpaca.markets"
PAPER_URL = "https://paper-api.alpaca.markets"
STREAM_URL = "wss://stream.data.alpaca.markets/v2/"
EXCHANGES = {"NASDAQ", "NYSE", "AMEX"}
_NOT_COMMON = re.compile(r"\b(warrants?|rights?|units?|etf|etn|fund|trust|preferred|notes?|depositary shares)\b", re.I)
HALT_CODES, RESUME_CODES = {"H", "P", "Q", "2"}, {"T", "3"}     # UTP letters, CTA digits


class DataError(RuntimeError):
    pass


def parse_ts(t: str) -> datetime:
    """RFC-3339 with up to nanoseconds -> aware UTC (microseconds)."""
    t = re.sub(r"(\.\d{6})\d+", r"\1", t).replace("Z", "+00:00")
    return datetime.fromisoformat(t).astimezone(UTC)


def parse_bar(symbol: str, b: dict) -> Bar:
    return Bar(symbol, parse_ts(b["t"]), float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"]), float(b["v"]),
               float(b["vw"]) if b.get("vw") else None)


def parse_quote(symbol: str, q: dict) -> Quote:
    return Quote(symbol, parse_ts(q["t"]), float(q.get("bp") or 0), float(q.get("ap") or 0),
                 float(q.get("bs") or 0), float(q.get("as") or 0))


class AlpacaData:
    def __init__(self, key: str, secret: str, feed: str, per_minute: int = 180,
                 transport: httpx.AsyncBaseTransport | None = None):
        if not key or not secret:
            raise DataError("ALPACA_API_KEY and ALPACA_SECRET_KEY are not set (.env)")
        self.key, self.secret, self.feed = key, secret, feed
        self._gap, self._next = 60 / per_minute, 0.0
        self._lock = asyncio.Lock()
        self.http = httpx.AsyncClient(timeout=30, transport=transport, follow_redirects=False,
                                      headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _get(self, url: str, params: dict) -> dict | list:
        """GET only, throttled below the free plan's 200 calls a minute, with backoff on 429/5xx."""
        for attempt in range(5):
            async with self._lock:
                wait = self._next - time.monotonic()
                self._next = max(time.monotonic(), self._next) + self._gap
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await self.http.get(url, params={k: v for k, v in params.items() if v is not None})
            except httpx.TransportError as e:
                if attempt == 4:
                    raise DataError(f"network error: {type(e).__name__}") from e
            else:
                if r.status_code == 200:
                    return r.json()
                if r.status_code != 429 and r.status_code < 500:
                    raise DataError(f"Alpaca answered HTTP {r.status_code}: {r.text[:200]}")
                if attempt == 4:
                    raise DataError(f"Alpaca answered HTTP {r.status_code} five times")
            await asyncio.sleep(2 ** attempt)
        raise AssertionError("unreachable")

    async def assets(self, include_inactive: bool = False) -> list[dict]:
        """Common stocks on the main exchanges. Inactive (delisted) names are what limits survivorship bias."""
        out = []
        for status in ("active", "inactive") if include_inactive else ("active",):
            rows = await self._get(PAPER_URL + "/v2/assets", {"status": status, "asset_class": "us_equity"})
            out += [a for a in rows if a["exchange"] in EXCHANGES and re.fullmatch(r"[A-Z]{1,5}", a["symbol"])
                    and not _NOT_COMMON.search(a.get("name") or "")]
        return out

    async def bars(self, symbols: list[str], timeframe: str, start: datetime | date, end: datetime | date,
                   adjustment: str = "raw", feed: str | None = None) -> dict[str, list[Bar]]:
        out: dict[str, list[Bar]] = {}
        for i in range(0, len(symbols), 100):
            token = None
            while True:
                page = await self._get(DATA_URL + "/v2/stocks/bars", {
                    "symbols": ",".join(symbols[i:i + 100]), "timeframe": timeframe, "start": start.isoformat(),
                    "end": end.isoformat(), "adjustment": adjustment, "feed": feed or self.feed, "limit": 10000,
                    "page_token": token})
                for sym, rows in (page.get("bars") or {}).items():
                    out.setdefault(sym, []).extend(parse_bar(sym, b) for b in rows)
                token = page.get("next_page_token")
                if not token:
                    break
        return out

    async def snapshots(self, symbols: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(symbols), 400):
            r = await self._get(DATA_URL + "/v2/stocks/snapshots",
                                {"symbols": ",".join(symbols[i:i + 400]), "feed": self.feed})
            out.update({k: v for k, v in r.items() if v})
        return out

    async def news(self, symbols: list[str], start: datetime) -> list[News]:
        r = await self._get(DATA_URL + "/v1beta1/news", {
            "symbols": ",".join(symbols), "start": start.isoformat(), "limit": 50, "sort": "desc"})
        return [News(str(n["id"]), parse_ts(n["created_at"]), n["headline"], n.get("symbols") or [], n.get("source", ""),
                     n.get("url") or "", tag(n["headline"])) for n in r.get("news", [])]


class AlpacaStream:
    """Bars, quotes and trading statuses. Reconnects with backoff and re-subscribes to the wanted set."""

    def __init__(self, key: str, secret: str, feed: str, on_bar: Callable[[Bar], Awaitable[None]],
                 on_quote: Callable[[Quote], None], on_status: Callable[[str, bool, str], None],
                 url: str | None = None):
        self._auth = {"action": "auth", "key": key, "secret": secret}
        self.url = url or STREAM_URL + feed
        self.on_bar, self.on_quote, self.on_status = on_bar, on_quote, on_status
        self.symbols: set[str] = set()
        self.connected = False
        self.error = ""
        self._ws = None

    @staticmethod
    def _sub(action: str, symbols: set[str]) -> str:
        s = sorted(symbols)
        return json.dumps({"action": action, "bars": s, "quotes": s, "statuses": s})

    async def set_symbols(self, wanted: set[str]) -> None:
        add, drop = wanted - self.symbols, self.symbols - wanted
        self.symbols = set(wanted)
        if self._ws and self.connected:
            with contextlib.suppress(websockets.ConnectionClosed):     # run() re-subscribes after a reconnect
                if drop:
                    await self._ws.send(self._sub("unsubscribe", drop))
                if add:
                    await self._ws.send(self._sub("subscribe", add))

    async def _messages(self, ws) -> AsyncIterator[dict]:
        async for raw in ws:
            for m in json.loads(raw):
                yield m

    async def run(self) -> None:
        delay = 1
        while True:
            try:
                async with websockets.connect(self.url, max_size=2**23, ping_interval=15, ping_timeout=15) as ws:
                    self._ws = ws
                    async for m in self._messages(ws):
                        await self._handle(ws, m)
                        if self.connected:
                            delay = 1
            except (OSError, websockets.WebSocketException, DataError, ValueError) as e:
                self.error = str(e)[:200]
                log.warning("stream dropped: %s", self.error)
            finally:
                self.connected, self._ws = False, None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _handle(self, ws, m: dict) -> None:
        kind = m.get("T")
        if kind == "b":
            await self.on_bar(parse_bar(m["S"], m))
        elif kind == "q":
            self.on_quote(parse_quote(m["S"], m))
        elif kind == "s":
            code = m.get("sc", "")
            if code in HALT_CODES | RESUME_CODES:
                self.on_status(m["S"], code in HALT_CODES, m.get("rm") or m.get("sm") or code)
            else:
                log.info("unmapped trading status %s for %s", code, m.get("S"))
        elif kind == "success" and m.get("msg") == "connected":
            await ws.send(json.dumps(self._auth))
        elif kind == "success" and m.get("msg") == "authenticated":
            self.connected, self.error = True, ""
            if self.symbols:
                await ws.send(self._sub("subscribe", self.symbols))
        elif kind == "error":
            raise DataError(f"stream error {m.get('code')}: {m.get('msg')}")
