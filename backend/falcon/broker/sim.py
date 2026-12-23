"""Bar-based execution simulator, shared by backtests and the internal paper account.

Deliberately pessimistic:
- an order made at a bar's close can only fill on a LATER bar;
- marketable fills pay half the spread plus slippage; a gap through the stop fills at the open, not at the stop;
- if one bar touches both the stop and a target, the stop is assumed to come first;
- no target can fill on the bar that filled the entry;
- each fill takes at most a share of that bar's volume, so partial fills happen on entry and exit.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from ..config import CostConfig, StrategyConfig
from ..models import Bar, Position, Signal, Trade
from .base import finish


class SimBroker:
    name = "sim"

    def __init__(self, costs: CostConfig, strategy: StrategyConfig):
        self.costs, self.strategy = costs, strategy
        self.positions: dict[str, Position] = {}
        self.pending: dict[str, Signal] = {}
        self.fills: list[dict] = []

    async def submit(self, sig: Signal, now: datetime) -> None:
        if sig.symbol in self.positions or sig.symbol in self.pending:
            raise ValueError("already holding or buying " + sig.symbol)
        self.pending[sig.symbol] = sig

    async def cancel_pending(self, now: datetime, symbol: str | None = None) -> None:
        for sym in [symbol] if symbol else list(self.pending):
            self.pending.pop(sym, None)

    async def close(self, symbol: str, reason: str, now: datetime) -> None:
        self.pending.pop(symbol, None)
        p = self.positions.get(symbol)
        if p and not p.closing:
            p.closing = reason

    async def sync(self, now: datetime) -> list[Trade]:
        return []

    async def on_bar(self, bar: Bar) -> list[Trade]:
        capacity = math.floor(bar.volume * self.costs.fill_participation_pct / 100)
        held_before = bar.symbol in self.positions
        trades: list[Trade] = []
        if held_before:
            trades, capacity = self._exits(bar, capacity)
        used = self._entry(bar, capacity)
        p = self.positions.get(bar.symbol)
        if p and used and not held_before and bar.low <= p.stop:
            # The bar that filled us also traded through the stop: assume the bad order of events
            more, _ = self._exits(bar, capacity - used, entry_bar=True)
            trades += more
        if p:
            p.last_price = bar.close
        return trades

    def _entry(self, bar: Bar, capacity: int) -> int:
        sig = self.pending.get(bar.symbol)
        if not sig or bar.ts < sig.ts:
            return 0
        if bar.ts >= sig.expires:
            del self.pending[bar.symbol]
            return 0
        p = self.positions.get(bar.symbol)
        if p and (p.closing or p.t1_done):
            del self.pending[bar.symbol]
            return 0
        cost = self.costs.half_spread(bar.open) + self.costs.slip()
        if bar.open + cost <= sig.entry_limit:
            price = bar.open + cost
        elif bar.low + cost <= sig.entry_limit:
            price = sig.entry_limit
        else:
            return 0
        want = sig.qty - (p.entry_qty if p else 0)
        qty = min(want, capacity)
        if qty <= 0:
            return 0
        fee = self.costs.fees("buy", qty, price)
        if p is None:
            p = self.positions[bar.symbol] = Position(
                symbol=sig.symbol, signal_id=sig.id, setup=sig.setup, score=sig.score, opened=bar.ts, qty=0, entry_qty=0,
                entry_price=0.0, stop=sig.stop, initial_stop=sig.stop, target1=sig.target1, target2=sig.target2,
                last_price=price, context={"rvol": sig.rvol, "components": sig.components})
        p.entry_price = (p.entry_price * p.entry_qty + price * qty) / (p.entry_qty + qty)
        p.entry_qty += qty
        p.qty += qty
        p.fees += fee
        self._log(bar, "buy", qty, price, fee, "entry")
        if p.entry_qty >= sig.qty:
            del self.pending[bar.symbol]
        return qty

    def _exits(self, bar: Bar, capacity: int, entry_bar: bool = False) -> tuple[list[Trade], int]:
        p = self.positions[bar.symbol]

        def sell(qty: int, price: float, reason: str) -> list[Trade]:
            nonlocal capacity
            qty = min(qty, max(capacity, 0))
            if qty <= 0:
                return []
            capacity -= qty
            price = max(price, 0.01)
            fee = self.costs.fees("sell", qty, price)
            p.fees += fee
            p.qty -= qty
            p.exit_qty += qty
            p.exit_value += qty * price
            p.realized += (price - p.entry_price) * qty
            self._log(bar, "sell", qty, price, fee, reason)
            if p.qty == 0:
                self.pending.pop(p.symbol, None)
                del self.positions[p.symbol]
                return [finish(p, bar.ts + timedelta(minutes=1), reason,
                               (p.entry_price - p.initial_stop) * p.entry_qty)]
            return []

        def market(ref: float) -> float:
            return ref - self.costs.half_spread(ref) - self.costs.slip()

        if p.closing:
            return sell(p.qty, market(bar.open), p.closing), capacity
        if bar.low <= p.stop:
            reason = "breakeven" if p.t1_done and p.stop >= p.entry_price else "stop"
            ref = p.stop if entry_bar else min(bar.open, p.stop)
            out = sell(p.qty, market(ref), reason)
            if p.qty:                      # not enough volume: the rest leaves at market on the next bars
                p.closing = reason
                self.pending.pop(p.symbol, None)
            return out, capacity
        if entry_bar:
            return [], capacity
        out: list[Trade] = []
        half = self.costs.half_spread(bar.close)
        if not p.t1_done and bar.high - half >= p.target1:      # the bid has to reach our limit
            before = p.qty
            want = p.qty - p.qty // 2
            out += sell(want, p.target1, "target1")
            if p.qty < before:
                p.t1_done = True
                self.pending.pop(p.symbol, None)
                if self.strategy.breakeven_after_t1:
                    p.stop = max(p.stop, round(p.entry_price, 2))
        if p.qty and p.t1_done and bar.high - half >= p.target2:
            out += sell(p.qty, p.target2, "target2")
        return out, capacity

    def force_close(self, symbol: str, when: datetime, reason: str = "end_of_data") -> Trade:
        """Backtest only: the data ended while holding. Book it at the last price less full exit costs."""
        p = self.positions[symbol]
        px = p.last_price - self.costs.half_spread(p.last_price) - self.costs.slip()
        bar = Bar(symbol, when - timedelta(minutes=1), px, px, px, px, 0)
        fee = self.costs.fees("sell", p.qty, px)
        self._log(bar, "sell", p.qty, px, fee, reason)
        p.fees += fee
        p.exit_value += p.qty * px
        p.realized += (px - p.entry_price) * p.qty
        p.exit_qty += p.qty
        p.qty = 0
        del self.positions[symbol]
        return finish(p, when, reason, (p.entry_price - p.initial_stop) * p.entry_qty)

    def _log(self, bar: Bar, side: str, qty: int, price: float, fee: float, reason: str) -> None:
        self.fills.append({"ts": bar.ts.isoformat(), "symbol": bar.symbol, "side": side, "qty": qty,
                           "price": round(price, 4), "fee": round(fee, 4), "reason": reason})
