"""Performance statistics on NET results. Small samples get an explicit verdict instead of a pretty number."""
from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import date

from ..clock import NY, minutes_from_open
from ..models import Trade

MIN_TRADES = 100


def max_drawdown(equity: list[float]) -> tuple[float, float]:
    peak, dd, dd_pct = -math.inf, 0.0, 0.0
    for x in equity:
        peak = max(peak, x)
        dd = max(dd, peak - x)
        if peak > 0:
            dd_pct = max(dd_pct, (peak - x) / peak * 100)
    return dd, dd_pct


def bootstrap_mean_ci(trades: list[Trade], n: int = 2000, seed: int = 7) -> tuple[float, float] | None:
    """95% interval for mean R, resampling whole DAYS because trades of one day are not independent."""
    by_day: dict[date, list[float]] = defaultdict(list)
    for t in trades:
        by_day[t.opened.astimezone(NY).date()].append(t.r)
    days = [(sum(v), len(v)) for v in by_day.values()]
    if len(days) < 10:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        pick = rng.choices(days, k=len(days))
        means.append(sum(p[0] for p in pick) / sum(p[1] for p in pick))
    means.sort()
    return round(means[int(n * 0.025)], 3), round(means[int(n * 0.975)], 3)


def summarize(trades: list[Trade], capital: float, days: list[date]) -> dict:
    """`days` is every session tested, including those without a trade: leaving them out would inflate Sharpe."""
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [t.pnl for t in trades if t.pnl < 0]
    n, net = len(trades), sum(t.pnl for t in trades)
    daily = dict.fromkeys(days, 0.0)
    for t in trades:
        d = t.closed.astimezone(NY).date()
        daily[d] = daily.get(d, 0.0) + t.pnl
    eq, curve, rets = capital, [], []
    for d in sorted(daily):
        rets.append(daily[d] / eq if eq > 0 else 0.0)
        eq += daily[d]
        curve.append({"day": d.isoformat(), "equity": round(eq, 2)})
    path, e = [capital], capital
    for t in sorted(trades, key=lambda x: x.closed):
        e += t.pnl
        path.append(e)
    dd, dd_pct = max_drawdown(path)
    sharpe = None
    if len(rets) >= 20:
        mean = sum(rets) / len(rets)
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))
        sharpe = round(mean / sd * math.sqrt(252), 2) if sd > 0 else None
    avg_w, avg_l = (sum(wins) / len(wins) if wins else 0.0), (sum(losses) / len(losses) if losses else 0.0)
    ci = bootstrap_mean_ci(trades)
    if n < MIN_TRADES or ci is None:
        verdict = "insufficient_sample"
    elif ci[0] > 0:
        verdict = "positive_in_sample_period"
    elif ci[1] < 0:
        verdict = "negative"
    else:
        verdict = "indistinguishable_from_zero"
    return {
        "trades": n, "net_pnl": round(net, 2), "fees": round(sum(t.fees for t in trades), 2),
        "win_rate": round(len(wins) / n * 100, 1) if n else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses else None,
        "expectancy_usd": round(net / n, 2) if n else None,
        "expectancy_r": round(sum(t.r for t in trades) / n, 3) if n else None,
        "expectancy_r_ci95": ci, "avg_win": round(avg_w, 2), "avg_loss": round(avg_l, 2),
        "avg_reward_risk": round(avg_w / -avg_l, 2) if avg_l else None,
        "max_drawdown": round(dd, 2), "max_drawdown_pct": round(dd_pct, 2), "sharpe": sharpe,
        "days": len(daily), "return_pct": round(net / capital * 100, 2), "verdict": verdict, "equity_curve": curve,
    }


def breakdown(trades: list[Trade], regime: dict[str, str] | None = None) -> dict[str, list[dict]]:
    regime = regime or {}

    def tod(t: Trade) -> str:
        m = minutes_from_open(t.opened)
        return "open_30m" if m < 30 else "morning" if m < 120 else "midday" if m < 270 else "afternoon"

    keys = {
        "setup": lambda t: t.setup, "time_of_day": tod, "exit": lambda t: t.exit_reason,
        "market": lambda t: regime.get(t.opened.astimezone(NY).date().isoformat(), "unknown"),
        "score": lambda t: f"{int(t.score // 10) * 10}-{int(t.score // 10) * 10 + 9}",
        "price": lambda t: f"${int(t.entry_price)}-{int(t.entry_price) + 1}",
    }
    out = {}
    for name, f in keys.items():
        groups: dict[str, list[Trade]] = defaultdict(list)
        for t in trades:
            groups[f(t)].append(t)
        out[name] = [{"key": k, "trades": len(g), "win_rate": round(sum(t.pnl > 0 for t in g) / len(g) * 100, 1),
                      "expectancy_r": round(sum(t.r for t in g) / len(g), 3), "net_pnl": round(sum(t.pnl for t in g), 2)}
                     for k, g in sorted(groups.items())]
    return out
