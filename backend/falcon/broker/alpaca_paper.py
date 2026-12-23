"""Alpaca PAPER orders. The host is a constant: no setting, environment variable or argument can change it.

An entry becomes up to two bracket orders (half to target 1, half to target 2), so the stops rest at Alpaca and still
work if this process dies. Local positions are rebuilt from Alpaca's order records on every sync.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime

import httpx

from ..config import CostConfig, LiveTradingRefused, StrategyConfig
from ..data.alpaca import PAPER_URL, parse_ts
from ..models import Bar, Position, Signal, Trade
from .base import finish

log = logging.getLogger("falcon.paper")
OPEN = {"new", "accepted", "pending_new", "partially_filled", "held", "pending_cancel", "pending_replace",
        "accepted_for_bidding", "stopped", "calculated"}


@dataclass
class Ticket:
    signal: Signal
    tags: list[str]
    exits: int = 0
    cancel_sent: bool = False
    breakeven_sent: bool = False
    closing: str = ""
    orders: dict[str, dict] = field(default_factory=dict)


class AlpacaPaperBroker:
    name = "alpaca_paper"

    def __init__(self, key: str, secret: str, costs: CostConfig, strategy: StrategyConfig,
                 transport: httpx.AsyncBaseTransport | None = None):
        if key.startswith("AK"):
            raise LiveTradingRefused("this is a LIVE Alpaca key: create paper keys and revoke this one if it was shared")
        if not key or not secret:
            raise ValueError("Alpaca paper keys are not set")
        self.costs, self.strategy = costs, strategy
        self.http = httpx.AsyncClient(timeout=15, transport=transport, follow_redirects=False,
                                      headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
        self.tickets: dict[str, Ticket] = {}
        self.positions: dict[str, Position] = {}
        self.pending: dict[str, Signal] = {}
        self.marks: dict[str, float] = {}
        self.error = ""

    async def _call(self, method: str, path: str, **kw) -> dict | list | None:
        url = PAPER_URL + path
        if httpx.URL(url).host != "paper-api.alpaca.markets":
            raise LiveTradingRefused(url)
        r = await self.http.request(method, url, **kw)
        if r.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {r.status_code}: {r.text[:200]}", request=r.request, response=r)
        return r.json() if r.content else None

    async def check_account(self) -> dict:
        """Called at start-up: proves the keys work and lists positions Falcon does not know about."""
        acct = await self._call("GET", "/v2/account")
        held = await self._call("GET", "/v2/positions")
        return {"status": acct.get("status"), "equity": acct.get("equity"),
                "foreign_positions": [p["symbol"] for p in held if p["symbol"] not in self.tickets]}

    def dump(self) -> list[dict]:
        return [{"signal": t.signal.to_dict(), "tags": t.tags, "exits": t.exits, "cancel_sent": t.cancel_sent,
                 "breakeven_sent": t.breakeven_sent, "closing": t.closing} for t in self.tickets.values()]

    def restore(self, rows: list[dict]) -> None:
        for r in rows:
            sig = Signal.from_dict(r["signal"])
            self.tickets[sig.symbol] = Ticket(**{**r, "signal": sig})

    async def submit(self, sig: Signal, now: datetime) -> None:
        if sig.symbol in self.tickets:
            raise ValueError("already holding or buying " + sig.symbol)
        half = sig.qty // 2
        t = self.tickets[sig.symbol] = Ticket(sig, [])
        for tag, qty, target in (("a", sig.qty - half, sig.target1), ("b", half, sig.target2)):
            if qty <= 0:
                continue
            try:
                await self._call("POST", "/v2/orders", json={
                    "symbol": sig.symbol, "qty": str(qty), "side": "buy", "type": "limit", "time_in_force": "day",
                    "limit_price": f"{sig.entry_limit:.2f}", "order_class": "bracket", "extended_hours": False,
                    "take_profit": {"limit_price": f"{target:.2f}"}, "stop_loss": {"stop_price": f"{sig.stop:.2f}"},
                    "client_order_id": f"{sig.id}-{tag}"})
                t.tags.append(tag)
            except httpx.TransportError as e:
                # The order may or may not have arrived. Track it: sync() asks Alpaca for the truth.
                t.tags.append(tag)
                self.error = f"submit {sig.symbol}: {type(e).__name__}"
            except httpx.HTTPStatusError as e:
                self.error = f"submit {sig.symbol}: {e}"
                log.warning(self.error)
        if t.tags:
            self.pending[sig.symbol] = sig
        else:
            del self.tickets[sig.symbol]
            raise RuntimeError(self.error)

    async def cancel_pending(self, now: datetime, symbol: str | None = None) -> None:
        for sym in [symbol] if symbol else list(self.pending):
            t = self.tickets.get(sym)
            if t and sym in self.pending:
                await self._cancel(t, parents_only=True)

    async def close(self, symbol: str, reason: str, now: datetime) -> None:
        t = self.tickets.get(symbol)
        if t and not t.closing:
            t.closing = reason
            if symbol in self.positions:
                self.positions[symbol].closing = reason
            await self._cancel(t)              # shares are held by the bracket legs until those are cancelled

    async def _cancel(self, t: Ticket, parents_only: bool = False) -> None:
        t.cancel_sent = True
        for o in t.orders.values():
            for x in [o] if parents_only else [o, *(o.get("legs") or [])]:
                if x["status"] in OPEN:
                    try:
                        await self._call("DELETE", f"/v2/orders/{x['id']}")
                    except httpx.HTTPError as e:       # already filled or gone: the next sync sees the truth
                        log.info("cancel %s: %s", x["id"], e)

    async def on_bar(self, bar: Bar) -> list[Trade]:
        self.marks[bar.symbol] = bar.close
        if bar.symbol in self.positions:
            self.positions[bar.symbol].last_price = bar.close
        return []

    async def sync(self, now: datetime) -> list[Trade]:
        trades = []
        for sym, t in list(self.tickets.items()):
            try:
                done = await self._sync_one(sym, t, now)
                self.error = ""
            except httpx.HTTPError as e:
                self.error = f"sync {sym}: {e}"[:200]
                log.warning(self.error)
                continue
            if done:
                trades.append(done)
        return trades

    async def _fetch(self, cid: str) -> dict | None:
        try:
            return await self._call("GET", "/v2/orders:by_client_order_id", params={"client_order_id": cid, "nested": "true"})
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    async def _sync_one(self, sym: str, t: Ticket, now: datetime) -> Trade | None:
        sig = t.signal
        for tag in t.tags + [f"x{i}" for i in range(1, t.exits + 1)]:
            o = await self._fetch(f"{sig.id}-{tag}")
            if o:
                t.orders[tag] = o
        parents = [t.orders[g] for g in t.tags if g in t.orders]
        legs = [x for o in parents for x in (o.get("legs") or [])]
        exits = [o for g, o in t.orders.items() if g.startswith("x")]
        entry_open = any(o["status"] in OPEN for o in parents)
        exit_open = any(x["status"] in OPEN for x in legs + exits)

        def qty(o: dict) -> int:
            return int(float(o.get("filled_qty") or 0))

        def px(o: dict) -> float:
            return float(o.get("filled_avg_price") or 0)

        bought, sells = sum(map(qty, parents)), [x for x in legs + exits if qty(x)]
        sold = sum(map(qty, sells))
        if not entry_open:
            self.pending.pop(sym, None)
        if bought == 0:
            if not entry_open and not t.orders and now < sig.expires:
                return None                                # not visible yet: wait
            if not entry_open:
                del self.tickets[sym]
            elif now >= sig.expires and not t.cancel_sent:
                await self._cancel(t, parents_only=True)
            return None

        avg = sum(qty(o) * px(o) for o in parents) / bought
        p = self.positions.get(sym)
        if p is None:
            opened = min(parse_ts(o["filled_at"]) for o in parents if o.get("filled_at")) \
                if any(o.get("filled_at") for o in parents) else now
            p = self.positions[sym] = Position(sym, sig.id, sig.setup, sig.score, opened, 0, 0, 0.0, sig.stop, sig.stop,
                                               sig.target1, sig.target2, last_price=self.marks.get(sym, avg),
                                               context={"rvol": sig.rvol, "components": sig.components})
        # Cumulative values from the broker's records: running this twice changes nothing
        p.entry_qty, p.entry_price, p.exit_qty, p.qty = bought, avg, sold, bought - sold
        p.exit_value = sum(qty(x) * px(x) for x in sells)
        p.realized = p.exit_value - avg * sold
        p.fees = sum(self.costs.fees("buy", qty(o), px(o)) for o in parents) + \
            sum(self.costs.fees("sell", qty(x), px(x)) for x in sells)
        p.closing = t.closing
        a_legs = (t.orders.get("a") or {}).get("legs") or []
        p.t1_done = any(x["type"] == "limit" and x["status"] == "filled" for x in a_legs)

        if p.qty == 0 and not entry_open:
            reason = t.closing or ("target2" if any(x["type"] == "limit" and qty(x) for x in
                                                    (t.orders.get("b") or {}).get("legs") or []) else
                                   "breakeven" if t.breakeven_sent else "target1" if p.t1_done else "stop")
            del self.positions[sym], self.tickets[sym]
            last = max((parse_ts(x["filled_at"]) for x in sells if x.get("filled_at")), default=now)
            return finish(p, last, reason, (p.entry_price - p.initial_stop) * p.entry_qty)
        if entry_open:
            if (t.closing or now >= sig.expires) and not t.cancel_sent:
                await self._cancel(t, parents_only=not t.closing)
            return None
        if p.qty > 0 and not exit_open:
            # Shares without a working exit (a partly filled entry that was cancelled, or a requested close)
            t.closing = p.closing = t.closing or "unprotected"
            t.exits += 1
            await self._call("POST", "/v2/orders", json={
                "symbol": sym, "qty": str(p.qty), "side": "sell", "type": "market", "time_in_force": "day",
                "client_order_id": f"{sig.id}-x{t.exits}"})
        elif p.t1_done and not t.breakeven_sent and not t.closing and self.strategy.breakeven_after_t1:
            for x in (t.orders.get("b") or {}).get("legs") or []:
                if x["type"] in ("stop", "stop_limit") and x["status"] in OPEN:
                    be = math.floor(p.entry_price * 100) / 100
                    await self._call("PATCH", f"/v2/orders/{x['id']}", json={"stop_price": f"{be:.2f}"})
                    p.stop, t.breakeven_sent = be, True
        return None
