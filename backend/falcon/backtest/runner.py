"""Event-driven backtest on the same Trader the live engine uses, and walk-forward validation on top of it."""
from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ..broker.sim import SimBroker
from ..config import Profile
from ..models import Bar, Trade
from ..trader import Trader
from .metrics import breakdown, summarize

GRID = {"min_score": [55, 65, 75], "atr_stop_mult": [1.0, 1.5, 2.5], "opening_range_minutes": [5, 15]}


@dataclass
class Result:
    trades: list[Trade]
    days: list[date]
    signals: int = 0
    blocked: dict[str, int] = field(default_factory=dict)
    filtered: dict[str, int] = field(default_factory=dict)


async def run(dataset, profile: Profile, days: list[date], equity: float | None = None) -> Result:
    broker = SimBroker(profile.costs, profile.strategy)
    res = Result([], list(days))
    trader = Trader(profile, broker, live=False, source="backtest", on_trade=res.trades.append, starting_equity=equity)
    for day in days:
        trader.states.clear()
        minutes: dict[datetime, list[Bar]] = defaultdict(list)
        for sym, ctx, bars in dataset.load(day):
            trader.state(sym, ctx)
            for b in bars:
                minutes[b.ts].append(b)
        now = None
        for ts in sorted(minutes):
            now = ts + timedelta(minutes=1)
            for sig in await trader.on_minute(minutes[ts], now):
                res.signals += 1
                for r in sig.block_reasons:
                    res.blocked[r] = res.blocked.get(r, 0) + 1
        if now:
            await broker.cancel_pending(now)
            for sym in list(broker.positions):
                await trader._book([broker.force_close(sym, now)])
    res.filtered = dict(trader.filter_counts)
    return res


def report(res: Result, profile: Profile, regime: dict[str, str] | None = None) -> dict:
    return {"summary": summarize(res.trades, profile.risk.capital, res.days), "breakdown": breakdown(res.trades, regime),
            "signals": res.signals, "blocked": res.blocked, "filtered": res.filtered,
            "trades": [t.to_dict() for t in res.trades]}


def with_params(profile: Profile, params: dict) -> Profile:
    p = profile.model_copy(deep=True)
    p.strategy = type(p.strategy).model_validate({**p.strategy.model_dump(), **params})
    return p


async def walk_forward(dataset, profile: Profile, days: list[date], train: int = 60, test: int = 20,
                       holdout_pct: float = 20, min_train_trades: int = 30, grid: dict | None = None) -> dict:
    """Pick parameters on `train` days, trade the NEXT `test` days with them, roll forward.

    The last `holdout_pct` of days is never used for selection: it is run once, with the parameters chosen on the
    final training window before it. Looking at the holdout and then tuning again destroys its value.
    """
    grid = grid or GRID
    combos = [dict(zip(grid, v, strict=True)) for v in itertools.product(*grid.values())]
    cut = len(days) - int(len(days) * holdout_pct / 100)
    dev, hold = days[:cut], days[cut:]
    if len(dev) < train + test:
        raise ValueError(f"walk-forward needs at least {train + test} development days, got {len(dev)}")

    async def choose(window: list[date]) -> tuple[dict | None, dict | None]:
        best = None
        for c in combos:
            r = await run(dataset, with_params(profile, c), window)
            if len(r.trades) < min_train_trades:
                continue
            exp = sum(t.r for t in r.trades) / len(r.trades)
            if best is None or exp > best[1]["expectancy_r"]:
                best = (c, {"expectancy_r": round(exp, 3), "trades": len(r.trades)})
        return best or (None, None)

    folds, oos, oos_days = [], [], []
    for i in range(0, len(dev) - train - test + 1, test):
        tr, te = dev[i:i + train], dev[i + train:i + train + test]
        params, stats = await choose(tr)
        fold = {"train": [str(tr[0]), str(tr[-1])], "test": [str(te[0]), str(te[-1])], "params": params, "train_stats": stats}
        oos_days += te
        if params:
            r = await run(dataset, with_params(profile, params), te)
            oos += r.trades
            s = summarize(r.trades, profile.risk.capital, te)
            fold["test_stats"] = {k: s[k] for k in ("trades", "expectancy_r", "win_rate", "net_pnl")}
        folds.append(fold)
    out = {"folds": folds, "combinations_tried": len(combos),
           "oos": {"summary": summarize(oos, profile.risk.capital, oos_days),
                   "breakdown": breakdown(oos, dataset.regime), "trades": [t.to_dict() for t in oos]}}
    if hold:
        params, _ = await choose(dev[-train:])
        out["holdout"] = {"range": [str(hold[0]), str(hold[-1])], "params": params}
        if params:
            r = await run(dataset, with_params(profile, params), hold)
            out["holdout"]["summary"] = summarize(r.trades, profile.risk.capital, hold)
    return out
