import importlib.util
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from helpers import CTX, DAY, at, bar, orb_day

from falcon import clock
from falcon.config import CostConfig, Env, LiveTradingRefused, RiskConfig, StrategyConfig
from falcon.indicators import ATR, EMA, MACD, RSI, VWAP
from falcon.models import Position, Quote, Signal, Trade
from falcon.risk import RiskManager, loss_at_stop, size_position
from falcon.state import SymbolState, volume_profile
from falcon.strategy import Strategy


# ---- calendar ----
def test_calendar_matches_the_published_nyse_table():
    """The vetted third-party skill carries NYSE's own 2026-27 table: our rules must reproduce it exactly."""
    p = Path(__file__).parents[2] / ".claude/skills/trader-risk/check.py"
    spec = importlib.util.spec_from_file_location("skill_check", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for y in (2026, 2027):
        assert {d.isoformat() for d in clock.holidays(y)} == {d for d in mod.NYSE_HOLIDAYS if d.startswith(str(y))}
    d, early = date(2026, 1, 1), set()
    while d.year < 2028:
        if clock.is_trading_day(d) and clock.close_time(d).hour == 13:
            early.add(d.isoformat())
        d += timedelta(days=1)
    assert early == set(mod.NYSE_EARLY_CLOSE)


def test_phase_follows_new_york_dst():
    assert clock.phase(datetime(2026, 7, 1, 13, 30, tzinfo=UTC)) == "open"            # EDT
    assert clock.phase(datetime(2026, 12, 1, 13, 30, tzinfo=UTC)) == "premarket"      # EST
    assert clock.phase(datetime(2026, 11, 27, 18, 30, tzinfo=UTC)) == "afterhours"    # early close
    assert clock.phase(datetime(2026, 12, 25, 15, 0, tzinfo=UTC)) == "closed"


# ---- indicators ----
def test_ema_and_vwap_by_hand():
    e = EMA(3)
    assert [e.update(x) for x in (1, 2, 3, 5)] == [None, None, 2, 3.5]
    v = VWAP()
    v.update(2, 2, 2, 100)
    assert v.update(4, 4, 4, 300) == pytest.approx(3.5)


def test_rsi_wilder_reference():
    """The classic 14-period worked example (closes from Wilder-style tables): first RSI is about 70.5."""
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    r = RSI(14)
    for c in closes:
        v = r.update(c)
    assert v == pytest.approx(70.46, abs=0.1)


def test_atr_and_macd():
    a = ATR(2)
    a.update(10, 9, 9.5)
    assert a.update(11, 10, 10.5) == pytest.approx((1 + 1.5) / 2)
    assert a.update(11, 10.5, 11) == pytest.approx((1.25 + 0.5) / 2)
    m = MACD()
    for _ in range(60):
        m.update(5.0)
    assert m.line == pytest.approx(0) and m.hist == pytest.approx(0)


# ---- state ----
def test_rvol_compares_the_same_minute_only():
    past = [[bar(m, 2, 2, 2, 2, 1000, d=date(2026, 10, d)) for m in range(390)] for d in (5, 6, 7, 8, 9)]
    prof = volume_profile(past)
    assert prof[9] == 10_000
    s = SymbolState("TEST")
    s.ctx.volume_profile = prof
    for m in range(10):
        s.update(bar(m, 2, 2, 2, 2, 3000))
    assert s.rvol == pytest.approx(3.0)
    assert volume_profile(past[:4]) is None


def test_state_rejects_bad_duplicate_and_late_bars():
    s = SymbolState("TEST")
    assert s.update(bar(1, 2, 2.1, 1.9, 2))
    assert not s.update(bar(1, 2, 2.1, 1.9, 2))
    assert not s.update(bar(0, 2, 2.1, 1.9, 2))
    assert not s.update(bar(2, 2, 1.9, 2.1, 2))
    assert not s.update(bar(2, math.nan, math.nan, math.nan, math.nan))


def test_gap_in_the_tape_is_treated_as_a_halt():
    s = SymbolState("TEST")
    s.update(bar(10, 2, 2, 2, 2))
    s.update(bar(16, 2, 2, 2, 2))
    assert s.halt_cooldown == 3
    s.update(bar(17, 2, 2, 2, 2))
    assert s.halt_cooldown == 2


def test_five_minute_bars_aggregate():
    s = SymbolState("TEST")
    for m in range(5):
        s.update(bar(m, 2 + m / 10, 2.2 + m / 10, 1.9, 2.1 + m / 10, 100))
    b = s.bars5[0]
    assert (b.open, b.high, b.low, b.close, b.volume) == (2, 2.6, 1.9, 2.5, 500)


# ---- strategy ----
def run_strategy(bars, cfg=None, spread=0.4):
    st, s = Strategy(cfg or StrategyConfig(min_score=50)), SymbolState("TEST", CTX)
    out = []
    for b in bars:
        s.update(b)
        out.append(st.evaluate(s, None, spread, b.ts + timedelta(minutes=1), 0.5, "test"))
    return out


def test_orb_signal_levels_are_consistent():
    sigs = [x for x, _ in run_strategy(orb_day()) if x]
    s = sigs[0]
    assert s.setup == "ORB" and s.price > 3.10
    assert s.stop < s.price <= s.entry_limit < s.target1 < s.target2
    assert s.score == pytest.approx(sum(s.components.values()), abs=0.1)
    assert {"float", "catalyst"} <= set(s.data_gaps)       # unknown inputs are reported, never guessed
    assert s.components["float"] == s.components["catalyst"] == 0


def test_orb_fires_only_on_the_first_close_above():
    s = SymbolState("TEST", CTX)
    fired = []
    for m, c in enumerate([3, 3, 3, 3, 3, 3.2, 2.9, 3.3, 2.9, 3.4]):
        s.update(bar(m, 3, max(c, 3.05), min(c, 3), c))
        if Strategy(StrategyConfig())._orb(s):
            fired.append(m)
    assert fired == [5]


def test_no_look_ahead():
    """Decisions up to minute t must not change when the future is cut off or replaced."""
    bars = orb_day()
    full = run_strategy(bars)
    for cut in (45, 61, 62, 63, 80):
        part = run_strategy(bars[:cut])
        for (a, fa), (b, fb) in zip(full[:cut], part, strict=True):
            assert fa == fb and (a is None) == (b is None)
            if a:
                assert (a.entry_limit, a.stop, a.target2, a.score) == (b.entry_limit, b.stop, b.target2, b.score)


@pytest.mark.parametrize("cfg,spread,code", [
    (StrategyConfig(min_score=50, max_price=2.5), 0.4, "price_range"),
    (StrategyConfig(min_score=50), 1.5, "spread"),
    (StrategyConfig(min_score=99), 0.4, "score"),
    (StrategyConfig(min_score=50, min_rvol=50), 0.4, "rvol"),
    (StrategyConfig(min_score=50, entry_start_min=100), 0.4, "entry_window"),
])
def test_filters_stop_a_setup(cfg, spread, code):
    res = run_strategy(orb_day(), cfg, spread)
    assert not any(s for s, _ in res)
    assert any(code in f for _, f in res)


def test_offering_news_blocks_and_future_news_is_invisible():
    from falcon.models import News
    s = SymbolState("TEST", CTX)
    s.news = [News("1", at(100), "Test Corp announces pricing of public offering", ["TEST"], tags=["offering"])]
    assert s.recent_news(at(50)) == []
    assert len(s.recent_news(at(101))) == 1


# ---- costs, sizing, risk ----
def test_sahm_fees():
    c = CostConfig(model="sahm")
    assert c.fees("buy", 1000, 2.0) == pytest.approx(18.0)       # 15.00 commission + 3.00 settlement
    assert c.fees("buy", 20, 2.0) == pytest.approx(0.49 + 0.06)  # minimum
    assert c.fees("buy", 10, 1.0) == pytest.approx(0.15 + 0.03)  # 1.5% cap beats the minimum
    assert CostConfig(model="alpaca").fees("buy", 1000, 2.0) == 0


@pytest.mark.parametrize("entry,stop", [(3.0, 2.9), (1.05, 1.0), (4.9, 4.6), (2.0, 1.99)])
def test_size_never_exceeds_budget(entry, stop):
    r, c = RiskConfig(capital=5000), CostConfig()
    q = size_position(r, c, 5000, 5000, entry, stop, 1e9)
    assert q > 0 and loss_at_stop(c, q, entry, stop) <= 25.0001
    assert q * entry <= 2000.01


def test_size_respects_liquidity_cash_and_bad_input():
    r, c = RiskConfig(capital=5000), CostConfig()
    assert size_position(r, c, 5000, 5000, 3, 2.9, 1000) <= 100
    assert size_position(r, c, 5000, 10, 3, 2.9, 1e9) <= 3
    assert size_position(r, c, 5000, 5000, 3, 3.1, 1e9) == 0


def make_signal(sym="TEST", **kw):
    d = dict(symbol=sym, setup="ORB", ts=at(30), price=3.0, entry_limit=3.0, stop=2.8, target1=3.2, target2=3.4,
             gross_rr=2, net_rr=1.5, score=80, components={}, reasons=[], warnings=[], invalidation=[], entry_conditions=[],
             data_gaps=[], rvol=3, spread_pct=0.3, catalyst=None, expires=at(32), data_age_s=1, source="t", qty=50, risk_usd=13)
    return Signal(**{**d, **kw})


def make_trade(pnl, sym="TEST", minute=20):
    return Trade(sym, "ORB", 70, at(minute - 5), at(minute), 100, 3, 3, pnl, 1, pnl / 25, "stop")


def manager(**kw):
    m = RiskManager(RiskConfig(**kw), StrategyConfig(), CostConfig(model="alpaca"))
    m.roll_day(at(30))
    s = SymbolState("TEST")
    s.update(bar(29, 3, 3, 3, 3))
    q = Quote("TEST", at(30), 2.98, 2.99)
    return m, lambda sig=None, pos=None, pend=None, quote=q, now=None, live=True: m.check(
        sig or make_signal(), s, pos or {}, pend or {}, 5000, quote, now or at(30), live), s


def test_clean_order_passes():
    assert manager()[1]() == []


def test_each_risk_gate():
    m, check, s = manager()
    pos = Position("TEST", "x", "ORB", 70, at(1), 10, 10, 3, 2.9, 2.9, 3.1, 3.2, last_price=3)
    other = {k: Position(k, "x", "ORB", 70, at(1), 10, 10, 3, 2.9, 2.9, 3.1, 3.2, last_price=3) for k in ("A", "B")}
    assert "no_averaging_down" in check(pos={"TEST": pos})
    assert "no_averaging_down" in check(pend={"TEST": make_signal()})
    assert "max_positions" in check(pos=other)
    assert "risk_per_trade" in check(make_signal(qty=500))
    assert "bad_levels" in check(make_signal(stop=3.1))
    assert "net_rr" in check(make_signal(net_rr=0.5))
    assert "stale_quote" in check(quote=None)
    assert "stale_quote" in check(quote=Quote("TEST", at(29), 2.98, 2.99))
    assert "spread" in check(quote=Quote("TEST", at(30), 2.80, 2.99))
    assert "slippage" in check(quote=Quote("TEST", at(30), 3.03, 3.04))
    assert "expired" in check(now=at(33))
    assert "size_zero" in check(make_signal(qty=0))
    s.halted = True
    assert "halt" in check()
    s.halted = False
    m.kill("test")
    assert "kill_switch" in check()
    m.roll_day(at(30, date(2026, 10, 20)))
    assert m.state.killed, "a new day must not clear the kill switch"


def test_consecutive_losses_and_daily_loss():
    m, check, _ = manager(max_consecutive_losses=2)
    m.on_trade(make_trade(-5, "A"))
    assert check() == []
    m.on_trade(make_trade(-5, "B"))
    assert "consecutive_losses" in check()
    m, check, _ = manager()
    m.on_trade(make_trade(-95, "A"))          # limit is 100: the next 10 of risk could break it
    assert "daily_loss_budget" in check()
    m.on_trade(make_trade(-10, "B"))
    assert m.breach(5000, {}) and "daily_loss" in check()


def test_cooldown():
    _, check, _ = m = manager()
    m[0].on_trade(make_trade(5, minute=20))
    assert "cooldown" in check()


# ---- live trading is impossible ----
def test_live_configuration_is_refused(tmp_path):
    for kw in ({"falcon_live_trading": True}, {"alpaca_paper_trade": False}):
        with pytest.raises((LiveTradingRefused, ValueError)):
            Env(_env_file=None, **kw)
    with pytest.raises(ValueError):
        Env(_env_file=None, falcon_host="0.0.0.0")
    with pytest.raises(ValueError):
        Env(_env_file=None, falcon_broker="alpaca_paper", falcon_source="demo")
    src = "\n".join(p.read_text() for p in (Path(__file__).parents[1] / "falcon").rglob("*.py"))
    assert "https://api.alpaca.markets" not in src, "the live trading host must not exist in the code"
    assert DAY.weekday() == 0
