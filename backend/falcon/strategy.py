"""Setup detection and the 0-100 setup score.

The score ranks how many of the wanted conditions are present. It is NOT a probability of winning; see
backtest/calibration.py for the only path by which a probability may ever be shown.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .clock import minutes_from_open, session_minutes
from .config import StrategyConfig
from .models import Quote, Signal
from .state import SymbolState

OFFERING_TAGS = {"offering", "delisting", "bankruptcy"}


def _ramp(x: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return float(x >= lo)
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


def item(code: str, **params) -> dict:
    return {"code": code, "params": {k: round(v, 4) if isinstance(v, float) else v for k, v in params.items()}}


def tick_down(x: float) -> float:
    return math.floor(x * 100 + 1e-9) / 100


def tick_up(x: float) -> float:
    return math.ceil(x * 100 - 1e-9) / 100


class Strategy:
    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg

    # ---- score ----
    def score(self, s: SymbolState, spread_pct: float | None,
              now: datetime) -> tuple[float, dict[str, float], list[str]]:
        """(score, points per component, unknown inputs). An unknown input earns 0 points and is reported."""
        frac: dict[str, float | None] = dict.fromkeys(self.cfg.weights)
        last = s.last
        if last:
            if s.rvol is not None:
                frac["rvol"] = _ramp(math.log2(max(s.rvol, 1e-6)), 0, 3)              # 1x -> 0, 8x -> 1
            if s.volume_spike is not None:
                frac["volume_spike"] = _ramp(s.volume_spike, 1, 4)
            roc, rsi, hist = s.roc(5), s.rsi.value, s.macd.hist
            if roc is not None and rsi is not None:
                m = 0.5 * _ramp(roc, 0, 4) + 0.3 * (_ramp(rsi, 50, 65) if rsi <= 80 else 0.3)
                frac["momentum"] = m + (0.2 if hist is not None and hist > (s.macd_prev or 0) and hist > 0 else 0)
            e9, e20, vw = s.ema9.value, s.ema20.value, s.vwap.value
            if None not in (e9, e20, vw):
                frac["trend"] = (0.4 * (last.close > vw) + 0.3 * (e9 > e20) + 0.3 * (last.close > e9))
            if s.ema9_5.value is not None:
                e20_5 = s.ema20_5.value
                up = e20_5 is not None and s.ema9_5.value > e20_5
                frac["alignment_5m"] = 0.6 * (last.close > s.ema9_5.value) + 0.4 * up
            if s.gap_pct is not None:
                frac["gap"] = _ramp(s.gap_pct, 2, 15)
            if s.ctx.float_shares:
                f, low = s.ctx.float_shares, self.cfg.low_float_shares
                frac["float"] = 1.0 if f <= low / 2 else 0.6 if f <= low else 0.0
            if spread_pct is not None:
                frac["liquidity"] = 0.5 * (1 - _ramp(spread_pct, 0.2, self.cfg.max_spread_pct)) + \
                    0.5 * _ramp(s.dollar_volume, self.cfg.min_dollar_volume, self.cfg.min_dollar_volume * 10)
            if s.news_known:
                frac["catalyst"] = self._catalyst(s, now)
        pts = {k: round(w * (frac.get(k) or 0.0), 2) for k, w in self.cfg.weights.items()}
        gaps = [k for k in self.cfg.weights if frac.get(k) is None]
        return round(sum(pts.values()), 1), pts, gaps

    @staticmethod
    def _catalyst(s: SymbolState, now: datetime) -> float:
        news = s.recent_news(now)
        if not news or any(set(n.tags) & OFFERING_TAGS for n in news):
            return 0.0
        return 1.0 if any(n.tags for n in news) else 0.5

    # ---- setups: each returns (structural stop, reason) or None ----
    def _orb(self, s: SymbolState):
        if s.or_done and s.or_first_break:         # only the day's first close above; later crossings are noise
            return (s.or_high + s.or_low) / 2, item("orb_break", level=s.or_high, minutes=s.or_minutes)

    def _hod(self, s: SymbolState):
        if s.hod_prev is None or s.hod_age < 5 or not s.or_done:
            return None
        if s.last.close > s.hod_prev:
            return min(b.low for b in s.bars[-5:]), item("hod_break", level=s.hod_prev, bars=s.hod_age)

    def _pullback(self, s: SymbolState):
        e9, e20, vw = s.ema9.value, s.ema20.value, s.vwap.value
        if None in (e9, e20, vw, s.prev_ema9) or len(s.bars) < 4 or not s.day_open:
            return None
        b, p = s.last, s.bars[-2]
        touched = min(x.low for x in s.bars[-3:-1]) <= s.prev_ema9 * 1.002
        if e9 > e20 and b.close > vw and touched and b.close > p.high and b.close > e9 and b.close > s.day_open * 1.03:
            return min(x.low for x in s.bars[-3:]), item("ema_pullback", ema9=e9)

    # ---- decision ----
    def evaluate(self, s: SymbolState, quote: Quote | None, model_spread_pct: float, now: datetime,
                 max_entry_slip_pct: float, source: str) -> tuple[Signal | None, list[str]]:
        """Look at the bar that just closed. Returns (signal, filter codes that stopped an otherwise valid setup)."""
        c, b = self.cfg, s.last
        if b is None or s.day is None:
            return None, []
        m = minutes_from_open(b.ts) + 1          # the bar's close
        length = session_minutes(s.day)
        if m < 1 or m > length:
            return None, []
        found = None
        for name in c.setups:
            if name not in s.fired:
                hit = {"ORB": self._orb, "HOD": self._hod, "PULLBACK": self._pullback}[name](s)
                if hit:
                    found = (name, *hit)
                    break
        if not found:
            return None, []
        name, structure, why = found
        spread = quote.spread_pct if quote else model_spread_pct
        score, parts, gaps = self.score(s, spread, now)

        out: list[str] = []
        if not c.min_price <= b.close <= c.max_price:
            out.append("price_range")
        # Early closes shorten the day: the entry window ends the same distance before the close
        if m < c.entry_start_min or m > min(c.entry_end_min, length - (390 - c.entry_end_min)):
            out.append("entry_window")
        if s.halted or s.halt_cooldown:
            out.append("halt")
        if s.rvol is None or s.rvol < c.min_rvol:
            out.append("rvol")
        if s.dollar_volume < c.min_dollar_volume:
            out.append("dollar_volume")
        if spread is None or spread > c.max_spread_pct:
            out.append("spread")
        if s.vwap.value is None or b.close <= s.vwap.value:
            out.append("below_vwap")
        news = s.recent_news(now)
        if any(set(n.tags) & OFFERING_TAGS for n in news):
            out.append("dilution_news")
        if score < c.min_score:
            out.append("score")
        if s.atr.value is None:
            out.append("atr_unknown")
        if out:
            return None, out

        limit = max(tick_down(b.close * (1 + max_entry_slip_pct / 100)), tick_up(b.close) + 0.01)
        limit = round(limit, 2)
        dist = max(limit - structure, s.atr.value * c.atr_stop_mult, limit * c.min_stop_pct / 100)
        if dist / limit * 100 > c.max_stop_pct:
            return None, ["stop_too_wide"]
        stop = tick_down(limit - dist)
        risk = limit - stop
        t1, t2 = tick_up(limit + c.target1_r * risk), tick_up(limit + c.target2_r * risk)

        reasons = [why]
        if s.rvol is not None:
            reasons.append(item("rvol", x=round(s.rvol, 1)))
        if s.volume_spike and s.volume_spike >= 1.5:
            reasons.append(item("volume_spike", x=round(s.volume_spike, 1)))
        reasons.append(item("above_vwap", vwap=s.vwap.value))
        if s.ema20.value and s.ema9.value > s.ema20.value:
            reasons.append(item("ema_trend"))
        if s.gap_pct and s.gap_pct >= 2:
            reasons.append(item("gap", pct=round(s.gap_pct, 1)))
        warnings = []
        res = s.resistance_above(limit)
        if res and res["price"] < t1:
            warnings.append(item("resistance", level=res["price"], name=res["name"]))
        if s.rsi.value and s.rsi.value > 80:
            warnings.append(item("overbought", rsi=round(s.rsi.value)))
        if "float" in gaps:
            warnings.append(item("float_unknown"))
        if s.news_known and not news:
            warnings.append(item("no_catalyst"))
        s.fired.add(name)
        return Signal(
            symbol=s.symbol, setup=name, ts=b.ts + timedelta(minutes=1), price=b.close, entry_limit=limit, stop=stop,
            target1=t1, target2=t2, gross_rr=round((t2 - limit) / risk, 2), net_rr=0.0, score=score, components=parts,
            reasons=reasons, warnings=warnings,
            entry_conditions=[item("limit_at_or_below", price=limit), item("within_bars", n=c.signal_ttl_bars),
                              item("spread_below", pct=c.max_spread_pct)],
            invalidation=[item("stop_hit", price=stop), item("close_below_vwap", price=s.vwap.value),
                          item("unfilled", n=c.signal_ttl_bars), item("halt_or_offering"),
                          item("max_hold", minutes=c.max_hold_min)],
            data_gaps=gaps, rvol=None if s.rvol is None else round(s.rvol, 2),
            spread_pct=None if spread is None else round(spread, 3), catalyst=news[-1].headline if news else None,
            expires=b.ts + timedelta(minutes=1 + c.signal_ttl_bars),
            data_age_s=round((now - b.ts).total_seconds() - 60, 1), source=source), []
