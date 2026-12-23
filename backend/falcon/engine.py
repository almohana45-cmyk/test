"""Live orchestration: source -> Trader -> store, dashboard and notifications."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from .backtest.metrics import breakdown, summarize
from .broker.alpaca_paper import AlpacaPaperBroker
from .broker.manual import ManualBroker
from .broker.sim import SimBroker
from .clock import NY, is_trading_day, minutes_from_open, phase, session
from .config import Env, Profile
from .data.barstore import load_floats
from .indicators import EMA, VWAP
from .models import Bar, Position, Quote, Signal, Trade
from .notify import Telegram, signal_text, trade_text
from .sources import AlpacaSource, DemoSource
from .state import DayContext, SymbolState
from .store import Store
from .strategy import Strategy
from .trader import Trader

log = logging.getLogger("falcon.engine")


class Engine:
    def __init__(self, env: Env, store: Store | None = None):
        self.env = env
        self.store = store or Store(env.falcon_data_dir / f"{env.falcon_source}.sqlite")
        # Demo uses commission-free costs only so that every screen has something to show
        default = {"costs": {"model": "alpaca"}} if env.falcon_source == "demo" else {}
        self.profile = Profile.model_validate(self.store.get("profile", default))
        key, secret = env.alpaca_api_key.get_secret_value(), env.alpaca_secret_key.get_secret_value()
        if env.falcon_broker == "alpaca_paper":
            broker: Any = AlpacaPaperBroker(key, secret, self.profile.costs, self.profile.strategy)
        elif env.falcon_broker == "manual":
            broker = ManualBroker(self.profile.costs, self.alert)
        else:
            broker = SimBroker(self.profile.costs, self.profile.strategy)
        self.trader = Trader(self.profile, broker, live=True, source=env.falcon_source, on_signal=self._signal,
                             on_trade=self._trade, auto=env.falcon_auto_paper)
        self.telegram = Telegram(env.telegram_bot_token.get_secret_value(), env.telegram_chat_id)
        self.lock = asyncio.Lock()
        self.watch: set[str] = set()
        self.movers: list[dict] = []
        self.listeners: set[asyncio.Queue] = set()
        self.last_bar_at: datetime | None = None
        self.account: dict = {}
        self._tasks: list[asyncio.Task] = []
        if env.falcon_source == "demo":
            self.source: Any = DemoSource(self, env.falcon_demo_speed)
        else:
            self.source = AlpacaSource(self, key, secret, env.alpaca_feed, env.falcon_max_stream_symbols,
                                       load_floats(env.falcon_data_dir / "floats.csv"))
        self._restore()

    # ---- lifecycle ----
    def _restore(self) -> None:
        """Rebuild equity, today's risk counters and open positions after a restart."""
        t, b = self.trader, self.trader.broker
        trades = self.store.trades()
        t.realized_total = sum(x.pnl for x in trades)
        saved = self.store.get("state", {})
        if self.env.falcon_source != "demo":             # a demo session always starts flat
            now = self.source.now()
            t.risk.roll_day(now)
            for x in trades:
                if x.closed.astimezone(NY).date() == t.risk.state.day:
                    t.risk.on_trade(x)
            if saved.get("broker") == b.name:
                sigs = [Signal.from_dict(d) for d in saved.get("pending", [])]
                b.pending = {s.symbol: s for s in sigs}
                b.positions = {d["symbol"]: Position.from_dict(d) for d in saved.get("positions", [])}
                if isinstance(b, AlpacaPaperBroker):
                    b.restore(saved.get("tickets", []))
            if saved.get("day") == str(t.risk.state.day):
                t.risk.state.trades = saved.get("trades", 0)
                t.risk.state.day_halted = t.risk.state.day_halted or saved.get("day_halted", "")
        if saved.get("killed"):
            t.risk.kill(saved.get("kill_reason", "restored"))

    def _save(self) -> None:
        t, b, r = self.trader, self.trader.broker, self.trader.risk.state
        self.store.set("state", {
            "broker": b.name, "positions": [p.to_dict() for p in b.positions.values()],
            "pending": [s.to_dict() for s in b.pending.values()], "day": str(r.day), "trades": r.trades,
            "day_halted": r.day_halted, "killed": r.killed, "kill_reason": r.kill_reason,
            "tickets": b.dump() if isinstance(b, AlpacaPaperBroker) else [], "equity": t.equity})

    async def start(self) -> None:
        b = self.trader.broker
        if isinstance(b, AlpacaPaperBroker):
            self.account = await b.check_account()
            if self.account["foreign_positions"]:
                self.alert("foreign_positions", {"symbols": self.account["foreign_positions"]})
        self._tasks = [asyncio.create_task(self._guard(self.source.run())), asyncio.create_task(self._ticker())]
        if self.telegram.enabled:
            self._tasks.append(asyncio.create_task(self.telegram.run()))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._save()

    async def _guard(self, coro) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("data source stopped")
            self.source.error = f"stopped: {type(e).__name__}"
            self.alert("source_stopped", {"error": type(e).__name__})

    async def _ticker(self) -> None:
        """Between bars: poll the broker, run time-based exits and push a heartbeat to dashboards."""
        while True:
            await asyncio.sleep(3)
            if self.source.name != "demo":
                async with self.lock:
                    now = self.source.now()
                    try:
                        self.trader.risk.roll_day(now)
                        await self.trader._book(await self.trader.broker.sync(now))
                        await self.trader.manage(now)
                        self._save()
                    except Exception:
                        log.exception("housekeeping failed")
            self.push("status", self.status())

    # ---- inputs ----
    def add_symbol(self, sym: str, ctx: DayContext, day) -> SymbolState:
        st = self.trader.state(sym, ctx)
        st.or_minutes = self.profile.strategy.opening_range_minutes
        st.new_day(day, ctx)
        self.watch.add(sym)
        return st

    def on_quote(self, q: Quote) -> None:
        if q.valid:
            self.trader.quotes[q.symbol] = q

    def on_status(self, sym: str, halted: bool, reason: str) -> None:
        st = self.trader.states.get(sym)
        if st and st.halted != halted:
            st.halted = halted
            if not halted:
                st.halt_cooldown = 3
            self.alert("halt" if halted else "resume", {"symbol": sym, "reason": reason,
                                                        "holding": sym in self.trader.broker.positions})

    async def process(self, bars: list[Bar]) -> None:
        if not bars:
            return
        async with self.lock:
            now = self.source.now()
            self.last_bar_at = max(b.ts for b in bars)
            await self.trader.on_minute(bars, now)
            self._save()
        self.push("bars", [self._bar(b) for b in bars])
        self.push("snapshot", self.snapshot())

    # ---- outputs ----
    def _signal(self, s: Signal) -> None:
        self.store.save_signal(s)
        d = s.to_dict()
        self.push("signal", d)
        if s.status in ("submitted", "pending_approval"):
            self.telegram.send(signal_text(d, self.source.name))

    def _trade(self, t: Trade) -> None:
        self.store.save_trade(t)
        self.push("trade", t.to_dict())
        self.telegram.send(trade_text(t.to_dict(), self.source.name))

    def alert(self, kind: str, body: dict) -> None:
        source = getattr(self, "source", None)
        ts = source.now().isoformat() if source else ""
        self.store.event(ts, kind, body)
        self.push("alert", {"ts": ts, "kind": kind, **body})
        if hasattr(self, "telegram"):
            self.telegram.send(f"🔔 {kind}: " + " ".join(f"{k}={v}" for k, v in body.items()))

    def push(self, kind: str, data: Any) -> None:
        for q in list(getattr(self, "listeners", ())):
            if q.full():
                q.get_nowait()                    # a slow phone loses old frames, never blocks the engine
            q.put_nowait({"type": kind, "data": data})

    # ---- commands ----
    async def kill(self, reason: str) -> None:
        # The flag is set before waiting for the lock: an order decision already in progress sees it
        self.trader.risk.kill(reason)
        async with self.lock:
            await self.trader.flatten("kill_switch", self.source.now())
            self._save()
        self.alert("kill_switch", {"reason": reason})
        self.push("snapshot", self.snapshot())

    async def release(self) -> None:
        async with self.lock:
            self.trader.risk.release()
            self._save()
        self.alert("kill_released", {})

    async def close_position(self, symbol: str) -> None:
        async with self.lock:
            await self.trader.broker.close(symbol, "manual", self.source.now())

    async def decide(self, sig_id: str, yes: bool) -> Signal:
        async with self.lock:
            if yes:
                sig = await self.trader.approve(sig_id, self.source.now())
            else:
                sig = self.trader.awaiting.pop(sig_id)
                sig.status = "rejected"
            self.store.save_signal(sig)
            self._save()
        self.push("signal", sig.to_dict())
        return sig

    async def record_fill(self, symbol: str, side: str, qty: int, price: float) -> None:
        b = self.trader.broker
        if not isinstance(b, ManualBroker):
            raise ValueError("fills are recorded by hand only in manual mode")
        async with self.lock:
            t = b.record_fill(symbol, side, qty, price, self.source.now())
            if t:
                await self.trader._book([t])
            self._save()
        self.push("snapshot", self.snapshot())

    async def set_profile(self, p: Profile) -> None:
        async with self.lock:
            tr = self.trader
            self.profile = tr.profile = p
            tr.base = p.risk.capital
            tr.strategy = Strategy(p.strategy)
            tr.risk.cfg, tr.risk.strategy, tr.risk.costs = p.risk, p.strategy, p.costs
            tr.broker.costs = p.costs
            if hasattr(tr.broker, "strategy"):
                tr.broker.strategy = p.strategy
            self.store.set("profile", p.model_dump())
        self.alert("settings_changed", {})

    # ---- views ----
    @staticmethod
    def _bar(b: Bar) -> dict:
        return {"symbol": b.symbol, "t": int(b.ts.timestamp()), "o": b.open, "h": b.high, "l": b.low, "c": b.close,
                "v": b.volume}

    def status(self) -> dict:
        now = self.source.now()
        ses = session(now.astimezone(NY).date())
        age = (now - self.last_bar_at).total_seconds() - 60 if self.last_bar_at else None
        ph = phase(now)
        return {
            "now": now.isoformat(), "phase": ph, "source": self.source.name, "synthetic": self.source.name == "demo",
            "feed": "synthetic" if self.source.name == "demo" else self.env.alpaca_feed,
            "session": [ses[0].isoformat(), ses[1].isoformat()] if ses else None,
            "broker": self.trader.broker.name, "auto": self.trader.auto, "paper_only": True,
            "connected": self.source.connected, "error": self.source.error or getattr(self.trader.broker, "error", ""),
            "bar_age_s": None if age is None else round(max(age, 0), 1),
            "stale": ph == "open" and (age is None or age > self.profile.risk.max_bar_age_s),
            "telegram": self.telegram.enabled, "level2": False, "account": self.account,
        }

    def watchlist(self) -> list[dict]:
        now, rows = self.source.now(), []
        for sym in self.watch:
            s = self.trader.states.get(sym)
            if not s or not s.last:
                continue
            spread = self.trader.spread_pct(sym, s.last.close, now)
            score, parts, gaps = self.trader.strategy.score(s, spread, now)
            news = s.recent_news(now)
            rows.append({
                "symbol": sym, "price": s.last.close, "change_pct": s.change_pct, "gap_pct": s.gap_pct, "rvol": s.rvol,
                "volume": s.volume + s.pm_volume, "dollar_volume": s.dollar_volume, "vwap": s.vwap.value,
                "ema9": s.ema9.value, "ema20": s.ema20.value, "rsi": s.rsi.value, "macd": s.macd.hist,
                "roc5": s.roc(5), "volume_spike": s.volume_spike, "spread_pct": spread, "float": s.ctx.float_shares,
                "hod": s.hod, "or_high": s.or_high if s.or_done else None, "or_low": s.or_low if s.or_done else None,
                "halted": s.halted, "cooldown": s.halt_cooldown > 0, "score": score, "components": parts, "data_gaps": gaps,
                "news": [{"headline": n.headline, "ts": n.ts.isoformat(), "tags": n.tags, "url": n.url,
                          "source": n.source} for n in news[-3:]],
                "age_s": round(max((now - s.last.ts).total_seconds() - 60, 0)),
            })
        return sorted(rows, key=lambda r: -r["score"])

    def portfolio(self) -> dict:
        t = self.trader
        pos = t.broker.positions
        return {"equity": round(t.equity, 2), "capital": t.base, "cash": round(t.cash, 2),
                "day_pnl": round(t.risk.day_pnl(pos), 2), "positions": [p.to_dict() for p in pos.values()],
                "pending": [s.to_dict() for s in t.broker.pending.values()],
                "awaiting": [s.to_dict() for s in t.awaiting.values()]}

    def risk_view(self) -> dict:
        t, s = self.trader, self.trader.risk.state
        return {"killed": s.killed, "kill_reason": s.kill_reason, "day_halted": s.day_halted, "trades_today": s.trades,
                "consecutive_losses": s.consecutive_losses, "day_pnl": round(t.risk.day_pnl(t.broker.positions), 2),
                "daily_loss_limit": round(t.risk.limit_usd(t.equity), 2),
                "risk_per_trade": round(t.equity * self.profile.risk.risk_per_trade_pct / 100, 2),
                "filters": t.filter_counts}

    def snapshot(self) -> dict:
        return {"status": self.status(), "watchlist": self.watchlist(), "movers": self.movers,
                "portfolio": self.portfolio(), "risk": self.risk_view()}

    def chart(self, sym: str) -> dict:
        """Bars with overlays recomputed by the same incremental indicators the strategy uses."""
        s = self.trader.states.get(sym)
        if not s:
            return {"symbol": sym, "bars": [], "levels": []}
        e9, e20, vw, out = EMA(9), EMA(20), VWAP(), []
        for b in s.bars:
            regular = minutes_from_open(b.ts) >= 0
            out.append({**self._bar(b), "ema9": e9.update(b.close), "ema20": e20.update(b.close),
                        "vwap": vw.update(b.high, b.low, b.close, b.volume, b.vwap) if regular else None})
        p = self.trader.broker.positions.get(sym)
        return {"symbol": sym, "bars": out, "levels": s.levels(), "position": p.to_dict() if p else None}

    def performance(self) -> dict:
        trades = self.store.trades()
        days = sorted({t.closed.astimezone(NY).date() for t in trades})
        if days:                                  # quiet sessions count too
            d, end, days = days[0], days[-1], []
            while d <= end:
                if is_trading_day(d):
                    days.append(d)
                d += timedelta(days=1)
        return {"synthetic": self.source.name == "demo", "summary": summarize(trades, self.trader.base, days),
                "breakdown": breakdown(trades), "trades": [t.to_dict() for t in reversed(trades[-200:])]}
