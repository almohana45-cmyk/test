"""The broker contract. There is no live adapter, on purpose."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..models import Bar, Position, Signal, Trade


class Broker(Protocol):
    name: str
    positions: dict[str, Position]
    pending: dict[str, Signal]

    async def submit(self, sig: Signal, now: datetime) -> None: ...
    async def on_bar(self, bar: Bar) -> list[Trade]: ...
    async def sync(self, now: datetime) -> list[Trade]: ...
    async def close(self, symbol: str, reason: str, now: datetime) -> None: ...
    async def cancel_pending(self, now: datetime, symbol: str | None = None) -> None: ...


def finish(p: Position, closed: datetime, reason: str, initial_risk: float) -> Trade:
    pnl = p.realized - p.fees
    return Trade(symbol=p.symbol, setup=p.setup, score=p.score, opened=p.opened, closed=closed, qty=p.entry_qty,
                 entry_price=round(p.entry_price, 4), exit_price=round(p.exit_value / p.exit_qty, 4),
                 pnl=round(pnl, 2), fees=round(p.fees, 2), r=round(pnl / initial_risk, 3) if initial_risk > 0 else 0.0,
                 exit_reason=reason, signal_id=p.signal_id, context=p.context)
