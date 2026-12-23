"""Per-symbol intraday state, fed one completed 1-minute bar at a time."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .clock import NY, minutes_from_open, session_minutes
from .indicators import ATR, EMA, MACD, RSI, VWAP, RollingMean
from .models import Bar, News

HALT_GAP_MIN = 5       # LULD pauses last at least five minutes
HALT_COOLDOWN_BARS = 3


@dataclass
class DayContext:
    """What was already known BEFORE today's open. Prices are on today's split basis."""
    prev_close: float | None = None
    prev_high: float | None = None
    prev_low: float | None = None
    volume_profile: list[float] | None = None    # mean cumulative volume by regular-session minute
    float_shares: float | None = None


def volume_profile(sessions: list[list[Bar]], min_sessions: int = 5) -> list[float] | None:
    """Average cumulative regular-session volume per minute over PAST sessions. None when history is too thin."""
    if len(sessions) < min_sessions:
        return None
    out = [0.0] * 390
    for bars in sessions:
        per_min = [0.0] * 390
        for b in bars:
            m = minutes_from_open(b.ts)
            if 0 <= m < 390:
                per_min[m] += b.volume
        run = 0.0
        for i, v in enumerate(per_min):
            run += v
            out[i] += run
    return [x / len(sessions) for x in out]


class SymbolState:
    def __init__(self, symbol: str, ctx: DayContext | None = None, or_minutes: int = 5):
        self.symbol, self.ctx, self.or_minutes = symbol, ctx or DayContext(), or_minutes
        self.day: date | None = None
        self.halted = False
        self.news: list[News] = []
        self.news_known = False        # True once a news feed has actually been queried
        self._reset()

    def _reset(self) -> None:
        self.bars: list[Bar] = []
        self.ema9, self.ema20, self.rsi, self.macd, self.atr = EMA(9), EMA(20), RSI(14), MACD(), ATR(14)
        self.vwap, self.vol20 = VWAP(), RollingMean(20)
        self.vol_avg_prev: float | None = None
        self.prev_ema9: float | None = None
        self.macd_prev: float | None = None
        self.bars5: list[Bar] = []
        self._b5: Bar | None = None
        self.ema9_5, self.ema20_5 = EMA(9), EMA(20)
        self.pm_high: float | None = None
        self.pm_volume = 0.0
        self.day_open: float | None = None
        self.volume = self.dollar_volume = 0.0
        self.or_high: float | None = None
        self.or_low: float | None = None
        self.or_done = False
        self.or_broken = False                    # a bar already closed above the range
        self.or_first_break = False               # the current bar is the first to do so
        self.hod: float | None = None
        self.lod: float | None = None
        self.hod_prev: float | None = None        # high of day BEFORE the current bar
        self.bars_since_hod = 0                   # age of hod_prev, in bars, when the current bar began
        self.halt_cooldown = 0
        self.fired: set[str] = set()
        self._hod_age = 0

    def new_day(self, d: date, ctx: DayContext | None = None) -> None:
        self.day = d
        if ctx is not None:
            self.ctx = ctx
        self._reset()

    def update(self, b: Bar) -> bool:
        """Apply a completed bar. Returns False for a duplicate, late or invalid bar (ignored)."""
        if not (0 < b.low <= min(b.open, b.close) and max(b.open, b.close) <= b.high) or b.volume < 0:
            return False
        d = b.ts.astimezone(NY).date()
        if self.day is None or d > self.day:
            self.new_day(d)
        elif d < self.day:
            return False
        last = self.bars[-1] if self.bars else None
        if last and b.ts <= last.ts:
            return False
        m = minutes_from_open(b.ts)
        regular = 0 <= m < session_minutes(d)

        if self.halt_cooldown:
            self.halt_cooldown -= 1
        gap_s = (b.ts - last.ts).total_seconds() if last else 0
        if last and regular and minutes_from_open(last.ts) >= 0 and gap_s >= HALT_GAP_MIN * 60:
            self.halt_cooldown = HALT_COOLDOWN_BARS

        self.vol_avg_prev = self.vol20.value
        self.vol20.update(b.volume)
        self.prev_ema9, self.macd_prev = self.ema9.value, self.macd.hist
        self.ema9.update(b.close)
        self.ema20.update(b.close)
        self.rsi.update(b.close)
        self.macd.update(b.close)
        self.atr.update(b.high, b.low, b.close)
        self._update_5m(b)

        if m < 0:
            self.pm_high = max(self.pm_high or 0.0, b.high)
            self.pm_volume += b.volume
        elif regular:
            self._update_regular(b, m)
        self.bars.append(b)
        return True

    def _update_regular(self, b: Bar, m: int) -> None:
        if self.day_open is None:
            self.day_open = b.open
        self.volume += b.volume
        self.dollar_volume += b.volume * (b.vwap or b.close)
        self.vwap.update(b.high, b.low, b.close, b.volume, b.vwap)
        self.hod_prev = self.hod
        self.bars_since_hod += 1
        self._hod_age = self.bars_since_hod
        if self.hod is None or b.high > self.hod:
            self.hod, self.bars_since_hod = b.high, 0
        self.lod = b.low if self.lod is None else min(self.lod, b.low)
        if m < self.or_minutes:
            self.or_high = max(self.or_high or 0.0, b.high)
            self.or_low = b.low if self.or_low is None else min(self.or_low, b.low)
        elif self.or_high is not None:
            self.or_done = True
            self.or_first_break = not self.or_broken and b.close > self.or_high
            self.or_broken = self.or_broken or self.or_first_break

    def _update_5m(self, b: Bar) -> None:
        minute = b.ts.minute
        start = b.ts.replace(minute=minute - minute % 5, second=0, microsecond=0)
        cur = self._b5
        if cur and cur.ts != start:
            self._close_5m()
            cur = None
        if cur is None:
            self._b5 = Bar(b.symbol, start, b.open, b.high, b.low, b.close, b.volume)
        else:
            cur.high, cur.low = max(cur.high, b.high), min(cur.low, b.low)
            cur.close, cur.volume = b.close, cur.volume + b.volume
        if minute % 5 == 4:
            self._close_5m()

    def _close_5m(self) -> None:
        if self._b5:
            self.bars5.append(self._b5)
            self.ema9_5.update(self._b5.close)
            self.ema20_5.update(self._b5.close)
            self._b5 = None

    # ---- derived ----
    @property
    def last(self) -> Bar | None:
        return self.bars[-1] if self.bars else None

    @property
    def hod_age(self) -> int:
        """Bars that passed between the previous high of day and the current bar."""
        return self._hod_age

    @property
    def gap_pct(self) -> float | None:
        ref = self.day_open if self.day_open is not None else (self.last.close if self.last else None)
        return (ref / self.ctx.prev_close - 1) * 100 if ref and self.ctx.prev_close else None

    @property
    def change_pct(self) -> float | None:
        return (self.last.close / self.ctx.prev_close - 1) * 100 if self.last and self.ctx.prev_close else None

    @property
    def rvol(self) -> float | None:
        """Volume so far today over the average volume by this same minute on past sessions."""
        if not self.last or not self.ctx.volume_profile:
            return None
        m = minutes_from_open(self.last.ts)
        if not 0 <= m < 390:
            return None
        base = self.ctx.volume_profile[m]
        return self.volume / base if base > 0 else None

    @property
    def volume_spike(self) -> float | None:
        """Last bar's volume over the mean of the 20 bars before it."""
        return self.last.volume / self.vol_avg_prev if self.last and self.vol_avg_prev else None

    def roc(self, n: int) -> float | None:
        if len(self.bars) <= n:
            return None
        return (self.bars[-1].close / self.bars[-1 - n].close - 1) * 100

    def recent_news(self, now: datetime, hours: float = 24) -> list[News]:
        """Only stories already published at `now`."""
        return [n for n in self.news if 0 <= (now - n.ts).total_seconds() <= hours * 3600]

    def levels(self) -> list[dict]:
        """Support/resistance candidates: prior day, premarket, opening range, 5-minute swing pivots."""
        out = []
        for name, v in (("prev_high", self.ctx.prev_high), ("prev_low", self.ctx.prev_low),
                        ("prev_close", self.ctx.prev_close), ("pm_high", self.pm_high), ("or_high", self.or_high),
                        ("or_low", self.or_low), ("hod", self.hod_prev or self.hod), ("lod", self.lod)):
            if v:
                out.append({"name": name, "price": round(v, 4)})
        b = self.bars5
        for i in range(2, len(b) - 2):
            if b[i].high == max(x.high for x in b[i - 2:i + 3]):
                out.append({"name": "swing_high", "price": round(b[i].high, 4)})
            if b[i].low == min(x.low for x in b[i - 2:i + 3]):
                out.append({"name": "swing_low", "price": round(b[i].low, 4)})
        return out

    def resistance_above(self, price: float) -> dict | None:
        lows = ("lod", "or_low", "swing_low")
        above = [x for x in self.levels() if x["price"] > price * 1.001 and x["name"] not in lows]
        return min(above, key=lambda x: x["price"]) if above else None
