"""Position sizing and the pre-trade gate. Every order passes through `RiskManager.check`, whatever its origin."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .clock import NY
from .config import CostConfig, RiskConfig, StrategyConfig
from .models import Position, Quote, Signal, Trade
from .state import SymbolState


def size_position(risk: RiskConfig, costs: CostConfig, equity: float, cash: float, entry: float, stop: float,
                  avg_bar_volume: float | None) -> int:
    """Shares such that a stop-out, INCLUDING fees and exit slippage, loses at most the risk budget."""
    if equity <= 0 or entry <= stop or stop <= 0:
        return 0
    budget = equity * risk.risk_per_trade_pct / 100
    cap = min(equity * risk.max_position_pct / 100, cash) / entry
    if avg_bar_volume is not None:                       # stay a small part of ~5 minutes of volume
        cap = min(cap, avg_bar_volume * 5 * risk.max_volume_participation_pct / 100)
    qty = min(math.floor(cap), math.floor(budget / (entry - stop)))
    while qty > 0 and loss_at_stop(costs, qty, entry, stop) > budget:
        over = loss_at_stop(costs, qty, entry, stop) / budget
        qty = min(qty - 1, math.floor(qty / over) + 1)
    return max(qty, 0)


def loss_at_stop(costs: CostConfig, qty: int, entry: float, stop: float) -> float:
    exit_px = max(stop - costs.half_spread(stop) - costs.slip(), 0.01)
    return (entry - exit_px) * qty + costs.fees("buy", qty, entry) + costs.fees("sell", qty, exit_px)


def net_rr(costs: CostConfig, qty: int, entry: float, stop: float, target: float) -> float:
    if qty <= 0:
        return 0.0
    win = (target - entry) * qty - costs.fees("buy", qty, entry) - costs.fees("sell", qty, target)
    return round(win / loss_at_stop(costs, qty, entry, stop), 2)


@dataclass
class RiskState:
    day: date | None = None
    realized: float = 0.0
    trades: int = 0                       # entries submitted today
    consecutive_losses: int = 0
    killed: bool = False
    kill_reason: str = ""
    day_halted: str = ""                  # reason trading stopped for the day
    last_exit: dict[str, datetime] = field(default_factory=dict)


class RiskManager:
    def __init__(self, risk: RiskConfig, strategy: StrategyConfig, costs: CostConfig):
        self.cfg, self.strategy, self.costs = risk, strategy, costs
        self.state = RiskState()

    def roll_day(self, now: datetime) -> None:
        d = now.astimezone(NY).date()
        if self.state.day != d:
            # The kill switch survives the date change on purpose: only a person clears it
            self.state = RiskState(day=d, killed=self.state.killed, kill_reason=self.state.kill_reason)

    def limit_usd(self, equity: float) -> float:
        return equity * self.cfg.max_daily_loss_pct / 100

    def on_trade(self, t: Trade) -> None:
        self.state.realized += t.pnl
        self.state.consecutive_losses = self.state.consecutive_losses + 1 if t.pnl < 0 else 0
        self.state.last_exit[t.symbol] = t.closed
        if self.state.consecutive_losses >= self.cfg.max_consecutive_losses:
            self.state.day_halted = "consecutive_losses"

    def day_pnl(self, positions: dict[str, Position]) -> float:
        """Closed trades plus open positions (partial exits, marks and fees included)."""
        return self.state.realized + sum(p.realized + p.unrealized() - p.fees for p in positions.values())

    def breach(self, equity: float, positions: dict[str, Position]) -> bool:
        """True when today's loss limit is hit: the caller must flatten."""
        if self.day_pnl(positions) <= -self.limit_usd(equity):
            self.state.day_halted = "daily_loss"
            return True
        return False

    def kill(self, reason: str) -> None:
        self.state.killed, self.state.kill_reason = True, reason

    def release(self) -> None:
        self.state.killed, self.state.kill_reason = False, ""

    def check(self, sig: Signal, s: SymbolState | None, positions: dict[str, Position], pending: dict[str, Signal],
              equity: float, quote: Quote | None, now: datetime, live: bool) -> list[str]:
        """Reason codes that block this entry; empty means allowed. Recomputes the risk instead of trusting it."""
        st, c, out = self.state, self.cfg, []
        if st.killed:
            out.append("kill_switch")
        if st.day_halted:
            out.append(st.day_halted)
        if sig.symbol in positions or sig.symbol in pending:
            out.append("no_averaging_down")               # one entry per symbol: covers adding and martingale
        if len(positions) + len(pending) >= c.max_positions:
            out.append("max_positions")
        if st.trades >= c.max_trades_per_day:
            out.append("max_trades")
        last = st.last_exit.get(sig.symbol)
        if last and now - last < timedelta(minutes=self.strategy.symbol_cooldown_min):
            out.append("cooldown")
        if now > sig.expires:
            out.append("expired")
        if s is None or s.halted or s.halt_cooldown:
            out.append("halt")
        if sig.qty <= 0:
            out.append("size_zero")
            return out
        if not sig.stop < sig.entry_limit < sig.target1 < sig.target2:
            out.append("bad_levels")
        risk = loss_at_stop(self.costs, sig.qty, sig.entry_limit, sig.stop)
        if risk > equity * c.risk_per_trade_pct / 100 + 0.01:
            out.append("risk_per_trade")
        if sig.qty * sig.entry_limit > equity * c.max_position_pct / 100 + 0.01:
            out.append("position_size")
        open_risk = sum(max(0.0, loss_at_stop(self.costs, p.qty, p.last_price or p.entry_price, p.stop))
                        for p in positions.values() if p.qty > 0) + sum(x.risk_usd for x in pending.values())
        if self.day_pnl(positions) - open_risk - risk < -self.limit_usd(equity):
            out.append("daily_loss_budget")
        if sig.net_rr < self.strategy.min_net_rr:
            out.append("net_rr")
        if live:
            if quote is None or not quote.valid or (now - quote.ts).total_seconds() > c.max_quote_age_s:
                out.append("stale_quote")
            else:
                if quote.spread_pct > self.strategy.max_spread_pct:
                    out.append("spread")
                if quote.ask > sig.entry_limit:
                    out.append("slippage")
            if s is not None and s.last and (now - s.last.ts).total_seconds() - 60 > c.max_bar_age_s:
                out.append("stale_bars")
        return out
