"""Manual execution workflow: Falcon writes the ticket, a person places it in their broker's own app (e.g. Sahm) and
types the fills back. Falcon never sees a broker login."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from ..config import CostConfig
from ..models import Bar, Position, Signal, Trade
from .base import finish


class ManualBroker:
    name = "manual"

    def __init__(self, costs: CostConfig, on_alert: Callable[[str, dict], None] | None = None):
        self.costs = costs
        self.positions: dict[str, Position] = {}
        self.pending: dict[str, Signal] = {}
        self.on_alert = on_alert or (lambda kind, body: None)
        self._rang: set[tuple[str, str]] = set()

    async def submit(self, sig: Signal, now: datetime) -> None:
        self.pending[sig.symbol] = sig
        self.on_alert("ticket", {"symbol": sig.symbol, "qty": sig.qty, "limit": sig.entry_limit, "stop": sig.stop,
                                 "target1": sig.target1, "target2": sig.target2, "expires": sig.expires.isoformat()})

    async def cancel_pending(self, now: datetime, symbol: str | None = None) -> None:
        for sym in [symbol] if symbol else list(self.pending):
            if self.pending.pop(sym, None):
                self.on_alert("cancel_ticket", {"symbol": sym})

    async def close(self, symbol: str, reason: str, now: datetime) -> None:
        p = self.positions.get(symbol)
        if p and not p.closing:
            p.closing = reason
            self.on_alert("exit_now", {"symbol": symbol, "qty": p.qty, "reason": reason, "price": p.last_price})

    async def sync(self, now: datetime) -> list[Trade]:
        for sym, sig in list(self.pending.items()):
            if now >= sig.expires:
                await self.cancel_pending(now, sym)
        return []

    async def on_bar(self, bar: Bar) -> list[Trade]:
        p = self.positions.get(bar.symbol)
        if p:
            p.last_price = bar.close
            for kind, hit in (("stop", bar.low <= p.stop), ("target1", bar.high >= p.target1),
                              ("target2", bar.high >= p.target2)):
                if hit and (p.id, kind) not in self._rang:
                    self._rang.add((p.id, kind))
                    self.on_alert("exit_now" if kind == "stop" else "target_hit",
                                  {"symbol": p.symbol, "qty": p.qty, "reason": kind, "price": bar.close})
        return []

    def record_fill(self, symbol: str, side: str, qty: int, price: float, now: datetime) -> Trade | None:
        if qty <= 0 or price <= 0:
            raise ValueError("qty and price must be positive")
        p, fee = self.positions.get(symbol), self.costs.fees(side, qty, price)
        if side == "buy":
            sig = self.pending.get(symbol)
            if sig is None:
                raise ValueError("no open ticket for " + symbol)        # also refuses averaging down
            if (p.entry_qty if p else 0) + qty > sig.qty:
                raise ValueError("more shares than the ticket allows")
            if p is None:
                p = self.positions[symbol] = Position(
                    symbol, sig.id, sig.setup, sig.score, now, 0, 0, 0.0, sig.stop, sig.stop, sig.target1, sig.target2,
                    last_price=price, context={"rvol": sig.rvol, "components": sig.components, "manual": True})
            p.entry_price = (p.entry_price * p.entry_qty + price * qty) / (p.entry_qty + qty)
            p.entry_qty += qty
            p.qty += qty
            p.fees += fee
            if p.entry_qty == sig.qty:
                del self.pending[symbol]
            return None
        if side != "sell" or p is None or qty > p.qty:
            raise ValueError("cannot sell more than the recorded position")
        p.qty -= qty
        p.exit_qty += qty
        p.exit_value += qty * price
        p.realized += (price - p.entry_price) * qty
        p.fees += fee
        if p.qty:
            return None
        self.pending.pop(symbol, None)
        del self.positions[symbol]
        return finish(p, now, p.closing or "manual", (p.entry_price - p.initial_stop) * p.entry_qty)
