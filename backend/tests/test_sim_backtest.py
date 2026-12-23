from datetime import UTC, date, datetime, timedelta

import pytest
from helpers import CTX, DAY, MemoryDataset, at, bar, noisy_day, orb_day
from test_core import make_signal

from falcon.backtest import calibration, runner
from falcon.backtest.metrics import max_drawdown, summarize
from falcon.broker.sim import SimBroker
from falcon.clock import is_trading_day
from falcon.config import CostConfig, Profile, StrategyConfig
from falcon.data.barstore import BarStore, Dataset, select_candidates
from falcon.models import Bar, Trade

FREE = CostConfig(model="alpaca", slippage_ticks=0, min_spread=1e-9, spread_pct=0, fill_participation_pct=10)


def broker(costs=FREE, **kw):
    return SimBroker(costs, StrategyConfig(**kw))


async def test_no_fill_on_the_signal_bar_or_after_expiry():
    b = broker()
    await b.submit(make_signal(), at(30))
    await b.on_bar(bar(29, 3, 3, 2.9, 3))
    assert not b.positions
    await b.on_bar(bar(32, 2.9, 3, 2.9, 3))
    assert not b.positions and not b.pending


async def test_limit_is_respected_and_partials_accumulate():
    b = broker()
    await b.submit(make_signal(qty=100), at(30))
    await b.on_bar(bar(30, 3.05, 3.06, 3.04, 3.05))
    assert not b.positions
    await b.on_bar(bar(31, 3.05, 3.06, 2.99, 3.0, v=400))
    p = b.positions["TEST"]
    assert p.qty == 40 and p.entry_price == 3.0        # 10% of 400 shares


async def test_gap_through_stop_fills_at_the_open():
    b = broker()
    await b.submit(make_signal(), at(30))
    await b.on_bar(bar(30, 3, 3.05, 2.95, 3))
    t = (await b.on_bar(bar(31, 2.5, 2.6, 2.4, 2.5)))[0]
    assert t.exit_price == 2.5 and t.exit_reason == "stop"
    assert t.r == pytest.approx(-2.5, abs=0.01)        # worse than -1R: a stop is not a guarantee


async def test_stop_wins_when_one_bar_touches_both():
    b = broker()
    await b.submit(make_signal(), at(30))
    await b.on_bar(bar(30, 3, 3.05, 2.95, 3))
    t = (await b.on_bar(bar(31, 3, 3.5, 2.7, 3.4)))[0]
    assert t.exit_reason == "stop" and t.pnl < 0


async def test_entry_bar_can_stop_out_but_not_hit_target():
    b = broker()
    await b.submit(make_signal(), at(30))
    assert await b.on_bar(bar(30, 3, 3.6, 2.95, 3.5)) == [] and b.positions["TEST"].qty == 50
    b = broker()
    await b.submit(make_signal(), at(30))
    assert (await b.on_bar(bar(30, 3, 3.05, 2.7, 2.8)))[0].exit_reason == "stop"


async def test_targets_scale_out_and_move_to_breakeven():
    b = broker()
    await b.submit(make_signal(), at(30))
    await b.on_bar(bar(30, 3, 3.05, 2.95, 3))
    assert await b.on_bar(bar(31, 3.1, 3.25, 3.05, 3.2)) == []
    p = b.positions["TEST"]
    assert p.qty == 25 and p.stop == 3.0
    t = (await b.on_bar(bar(32, 3.2, 3.45, 3.2, 3.4)))[0]
    assert t.exit_reason == "target2" and t.exit_price == pytest.approx(3.3)
    assert t.pnl == pytest.approx(15, abs=0.05) and t.r == pytest.approx(1.5, abs=0.01)


async def test_thin_exit_is_worked_over_several_bars():
    b = broker()
    await b.submit(make_signal(), at(30))
    await b.on_bar(bar(30, 3, 3.05, 2.95, 3))
    assert await b.on_bar(bar(31, 2.8, 2.8, 2.7, 2.7, v=300)) == []
    assert b.positions["TEST"].qty == 20
    t = (await b.on_bar(bar(32, 2.6, 2.65, 2.6, 2.6)))[0]
    assert t.exit_price == pytest.approx((30 * 2.8 + 20 * 2.6) / 50)


async def test_costs_reduce_pnl():
    b = broker(CostConfig(model="sahm"))
    await b.submit(make_signal(entry_limit=3.05), at(30))
    await b.on_bar(bar(30, 3, 3.05, 2.95, 3))
    assert b.positions["TEST"].entry_price == pytest.approx(3.0175)
    await b.close("TEST", "manual", at(31))
    t = (await b.on_bar(bar(31, 3, 3.0, 3.0, 3.0)))[0]
    assert t.pnl == pytest.approx(-2 * 0.0175 * 50 - t.fees, abs=0.01) and t.fees > 1


def one_day():
    p = Profile()
    p.strategy = StrategyConfig(min_score=50, min_net_rr=0)
    p.costs = CostConfig(model="alpaca")
    return p, MemoryDataset({DAY: [("TEST", CTX, orb_day())]})


async def test_backtest_end_to_end_is_deterministic_and_flat():
    p, ds = one_day()
    a, b = await runner.run(ds, p, ds.days()), await runner.run(ds, p, ds.days())
    assert len(a.trades) >= 1 and [t.pnl for t in a.trades] == [t.pnl for t in b.trades]
    t = a.trades[0]
    assert t.opened >= at(31), "must fill on a bar after the signal bar"


async def test_time_exit_before_the_close():
    p, _ = one_day()
    p.strategy.max_hold_min, p.strategy.entry_end_min = 500, 390
    bars = orb_day(breakout=340, run_to=3.3)
    bars += [bar(380 + i, 3.3, 3.31, 3.29, 3.3) for i in range(10)]
    ds = MemoryDataset({DAY: [("TEST", CTX, bars)]})
    trades = (await runner.run(ds, p, [DAY])).trades
    assert trades and trades[-1].exit_reason in ("flat_by_close", "target2", "breakeven")
    assert all(t.closed <= at(387) for t in trades)


def days_from(start, n):
    d, out = start, []
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


async def test_portfolio_limits_hold_on_random_data():
    """Random synthetic markets: whatever happens, limits hold and the books balance."""
    p = Profile()
    p.strategy = StrategyConfig(min_score=20, min_rvol=0, min_net_rr=0, min_dollar_volume=0, max_spread_pct=5, max_stop_pct=20)
    p.risk.max_trades_per_day, p.risk.max_consecutive_losses = 4, 2
    days = days_from(date(2026, 9, 1), 8)
    ds = MemoryDataset({d: [(f"S{i}", CTX, noisy_day(hash((i, d.toordinal())), f"S{i}", d)) for i in range(6)] for d in days})
    r = await runner.run(ds, p, days)
    assert len(r.trades) > 8
    for d in days:
        day = [t for t in r.trades if t.opened.date() == d]
        assert len(day) <= 4
        for t in day:
            overlap = [x for x in day if x.opened < t.closed and t.opened < x.closed]
            assert len(overlap) <= p.risk.max_positions + 1     # +1: one minute-bar of overlap at the hand-over
            assert t.pnl == pytest.approx((t.exit_price - t.entry_price) * t.qty - t.fees, abs=0.1)
    s = summarize(r.trades, 5000, days)
    assert s["net_pnl"] == pytest.approx(sum(t.pnl for t in r.trades), abs=0.01)
    assert s["verdict"] == "insufficient_sample"


async def test_walk_forward_never_tests_on_training_or_holdout_days():
    p = Profile()
    p.strategy = StrategyConfig(min_score=20, min_rvol=0, min_net_rr=0, min_dollar_volume=0, max_spread_pct=5, max_stop_pct=20)
    days = days_from(date(2026, 6, 1), 20)
    ds = MemoryDataset({d: [(f"S{i}", CTX, noisy_day(i * 1000 + d.toordinal(), f"S{i}", d)) for i in range(3)] for d in days})
    out = await runner.walk_forward(ds, p, days, train=8, test=4, min_train_trades=1, grid={"min_score": [20, 40]})
    hold0 = out["holdout"]["range"][0]
    for f in out["folds"]:
        assert f["train"][1] < f["test"][0] and f["test"][1] < hold0
    assert len(out["folds"]) == 2


def test_metrics_by_hand():
    def tr(pnl, d):
        t = datetime(2026, 10, d, 15, tzinfo=UTC)
        return Trade("A", "ORB", 70, t, t, 10, 3, 3, pnl, 1, pnl / 10, "x")
    s = summarize([tr(20, 5), tr(-10, 6), tr(-10, 7), tr(30, 8)], 1000, [date(2026, 10, d) for d in (5, 6, 7, 8, 9)])
    assert (s["win_rate"], s["profit_factor"], s["expectancy_usd"], s["max_drawdown"]) == (50.0, 2.5, 7.5, 20)
    assert s["avg_reward_risk"] == 2.5 and s["days"] == 5 and s["sharpe"] is None
    assert max_drawdown([100, 120, 90, 130])[1] == pytest.approx(25)
    assert summarize([], 1000, [])["win_rate"] is None


def test_score_is_not_a_probability_without_enough_oos_trades():
    t = datetime(2026, 10, 5, 15, tzinfo=UTC)

    def tr(score, pnl):
        return Trade("A", "ORB", score, t, t, 1, 1, 1, pnl, 0, pnl, "x")
    few = [tr(75, 1)] * 50
    assert not calibration.calibrate(few)["calibrated"]
    backwards = [tr(65, 1)] * 150 + [tr(85, -1)] * 150
    assert not calibration.calibrate(backwards)["calibrated"]
    good = [tr(65, 1)] * 60 + [tr(65, -1)] * 90 + [tr(85, 1)] * 90 + [tr(85, -1)] * 60
    assert calibration.calibrate(good)["calibrated"]


def daily(sym, days, closes, opens=None, vol=1e6):
    return [Bar(sym, datetime(d.year, d.month, d.day, 4, tzinfo=UTC), o, max(o, c), min(o, c), c, vol)
            for d, c, o in zip(days, closes, opens or closes, strict=True)]


def test_candidates_are_point_in_time_and_split_safe(tmp_path):
    days = days_from(date(2026, 9, 14), 12)
    flat = [2.0] * 12
    gap_open = [2.0] * 11 + [2.3]
    raw = {
        "GAP": daily("GAP", days, flat, gap_open),
        "RAN": daily("RAN", days, [2.0] * 11 + [3.5]),             # opened flat-ish at 3.5? no gap known only via close
        "SPL": daily("SPL", days, [0.4] * 11 + [4.4]),             # a 1:10 reverse split, not a +1000% gap
    }
    raw["RAN"][-1].open = 2.01
    split = {k: [Bar(b.symbol, b.ts, b.open, b.high, b.low, b.close, b.volume) for b in v] for k, v in raw.items()}
    for b in split["SPL"][:-1]:
        b.close *= 10
    sel = select_candidates(raw, split, days[0], days[-1], StrategyConfig())
    assert [c.symbol for c in sel.candidates] == ["GAP"], "a stock that only ran later in the day must not be selected"
    assert sel.skipped_split == 1
    st = BarStore(tmp_path / "b.sqlite")
    st.add_candidates("x", sel.candidates)
    st.add_bars("x", [bar(5, 2.3, 2.4, 2.2, 2.3, sym="GAP", d=days[-1])])
    ds = Dataset(st, "x")
    (sym, ctx, bars), = ds.load(days[-1])
    assert sym == "GAP" and ctx.prev_close == 2.0 and ctx.volume_profile is None and len(bars) == 1


def test_two_reports_saved_in_the_same_second_are_both_kept(tmp_path):
    from types import SimpleNamespace

    from falcon.cli import _save
    env, ds = SimpleNamespace(falcon_data_dir=tmp_path), SimpleNamespace(source="x", info="")
    for _ in range(2):
        _save(env, "backtest", ds, {}, {})
    assert len(list((tmp_path / "backtests").iterdir())) == 2
