"""The decision loop shared, unchanged, by live paper trading and backtests."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from .broker.base import Broker
from .clock import NY, session
from .config import Profile
from .models import Bar, Quote, Signal, Trade
from .risk import RiskManager, loss_at_stop, net_rr, size_position
from .state import DayContext, SymbolState
from .strategy import Strategy

log = logging.getLogger("falcon.trader")


class Trader:
    def __init__(self, profile: Profile, broker: Broker, live: bool, source: str,
                 on_signal: Callable[[Signal], None] | None = None, on_trade: Callable[[Trade], None] | None = None,
                 auto: bool = True, starting_equity: float | None = None):
        self.profile, self.broker, self.live, self.source, self.auto = profile, broker, live, source, auto
        self.strategy = Strategy(profile.strategy)
        self.risk = RiskManager(profile.risk, profile.strategy, profile.costs)
        self.states: dict[str, SymbolState] = {}
        self.quotes: dict[str, Quote] = {}
        self.realized_total = 0.0
        self.base = starting_equity if starting_equity is not None else profile.risk.capital
        self.on_signal, self.on_trade = on_signal or (lambda s: None), on_trade or (lambda t: None)
        self.awaiting: dict[str, Signal] = {}        # signals waiting for a person
        self.filter_counts: dict[str, int] = {}

    # ---- account ----
    @property
    def equity(self) -> float:
        """Closed-trade equity. Sizing uses this, so an unrealized gain never inflates the next position."""
        return self.base + self.realized_total

    @property
    def cash(self) -> float:
        held = sum(p.qty * p.entry_price for p in self.broker.positions.values())
        return self.equity - held - sum(s.qty * s.entry_limit for s in self.broker.pending.values())

    def state(self, symbol: str, ctx: DayContext | None = None) -> SymbolState:
        s = self.states.get(symbol)
        if s is None:
            s = self.states[symbol] = SymbolState(symbol, ctx, self.profile.strategy.opening_range_minutes)
        elif ctx is not None:
            s.ctx = ctx
        return s

    def fresh_quote(self, symbol: str, now: datetime) -> Quote | None:
        q = self.quotes.get(symbol)
        if q and q.valid and (now - q.ts).total_seconds() <= self.profile.risk.max_quote_age_s:
            return q
        return None

    def spread_pct(self, symbol: str, price: float, now: datetime) -> float | None:
        q = self.fresh_quote(symbol, now)
        if q:
            return q.spread_pct
        return None if self.live else self.profile.costs.half_spread(price) * 2 / price * 100

    # ---- loop ----
    async def on_minute(self, bars: list[Bar], now: datetime) -> list[Signal]:
        """Process bars that closed together. Existing orders first, then new decisions, best score first."""
        self.risk.roll_day(now)
        for b in bars:
            await self._book(await self.broker.on_bar(b))
        await self._book(await self.broker.sync(now))
        updated = [b.symbol for b in bars if self.state(b.symbol).update(b)]
        await self.manage(now)

        signals = []
        for sym in updated:
            s = self.states[sym]
            quote = self.fresh_quote(sym, now)
            model = None if self.live else self.spread_pct(sym, s.last.close, now)
            sig, filtered = self.strategy.evaluate(s, quote, model, now, self.profile.risk.max_entry_slippage_pct,
                                                   self.source)
            for code in filtered:
                self.filter_counts[code] = self.filter_counts.get(code, 0) + 1
            if sig:
                signals.append(sig)
        signals.sort(key=lambda x: -x.score)
        for sig in signals:
            self.plan(sig)
            if self.auto:
                await self.submit(sig, now)
            else:
                sig.block_reasons = self._check(sig, now)
                sig.status = "blocked" if sig.block_reasons else "pending_approval"
                if not sig.block_reasons:
                    self.awaiting[sig.id] = sig
            self.on_signal(sig)
        return signals

    def plan(self, sig: Signal) -> None:
        r, costs = self.profile.risk, self.profile.costs
        s = self.states[sig.symbol]
        recent = [b.volume for b in s.bars[-20:]]
        sig.qty = size_position(r, costs, self.equity, self.cash, sig.entry_limit, sig.stop, sum(recent) / len(recent))
        sig.risk_usd = round(loss_at_stop(costs, sig.qty, sig.entry_limit, sig.stop), 2) if sig.qty else 0.0
        sig.net_rr = net_rr(costs, sig.qty, sig.entry_limit, sig.stop, sig.target2)

    def _check(self, sig: Signal, now: datetime) -> list[str]:
        return self.risk.check(sig, self.states.get(sig.symbol), self.broker.positions, self.broker.pending,
                               self.equity, self.quotes.get(sig.symbol), now, self.live)

    async def submit(self, sig: Signal, now: datetime) -> bool:
        self.risk.roll_day(now)
        sig.block_reasons = self._check(sig, now)
        if sig.block_reasons:
            sig.status = "blocked"
            return False
        self.risk.state.trades += 1
        try:
            await self.broker.submit(sig, now)
        except Exception as e:             # a refused order must not stop exits for the other positions
            log.warning("submit %s failed: %s", sig.symbol, e)
            sig.status, sig.block_reasons = "blocked", ["broker_error"]
            return False
        sig.status = "submitted"
        return True

    async def approve(self, sig_id: str, now: datetime) -> Signal:
        """A person's yes. Every check runs again: the market has moved since the signal."""
        sig = self.awaiting.pop(sig_id)
        await self.submit(sig, now)
        return sig

    async def manage(self, now: datetime) -> None:
        """Time exits, the daily loss limit and the kill switch."""
        st = self.profile.strategy
        ses = session(now.astimezone(NY).date())
        for sym, p in list(self.broker.positions.items()):
            reason = ""
            if self.risk.state.killed:
                reason = "kill_switch"
            elif ses is None or now >= ses[1] - timedelta(minutes=st.flat_before_close_min):
                reason = "flat_by_close"
            elif p.opened.astimezone(NY).date() < now.astimezone(NY).date():
                reason = "overnight"
            elif (now - p.opened).total_seconds() >= st.max_hold_min * 60:
                reason = "max_hold"
            if reason and not p.closing:
                await self.broker.close(sym, reason, now)
        if self.risk.state.killed or self.risk.breach(self.equity, self.broker.positions):
            await self.flatten("kill_switch" if self.risk.state.killed else "daily_loss", now)
        for sid, sig in list(self.awaiting.items()):
            if now > sig.expires:
                sig.status = "expired"
                del self.awaiting[sid]

    async def flatten(self, reason: str, now: datetime) -> None:
        self.awaiting.clear()
        await self.broker.cancel_pending(now)
        for sym, p in list(self.broker.positions.items()):
            if not p.closing:
                await self.broker.close(sym, reason, now)

    async def _book(self, trades: list[Trade]) -> None:
        for t in trades:
            self.realized_total += t.pnl
            self.risk.on_trade(t)
            self.on_trade(t)
