"""Incremental indicators. Live and backtest feed the same objects bar by bar, so neither can see the future."""
from __future__ import annotations

from collections import deque


class EMA:
    """Seeded with the SMA of the first `n` values; None until then."""

    def __init__(self, n: int):
        self.n, self.k, self.value, self._seed = n, 2 / (n + 1), None, []

    def update(self, x: float) -> float | None:
        if self.value is None:
            self._seed.append(x)
            if len(self._seed) == self.n:
                self.value = sum(self._seed) / self.n
        else:
            self.value += self.k * (x - self.value)
        return self.value


class RSI:
    """Wilder's RSI."""

    def __init__(self, n: int = 14):
        self.n, self.prev, self.value = n, None, None
        self.gain = self.loss = 0.0
        self.count = 0

    def update(self, x: float) -> float | None:
        if self.prev is not None:
            g, ls = max(x - self.prev, 0.0), max(self.prev - x, 0.0)
            self.count += 1
            if self.count <= self.n:
                self.gain += g / self.n
                self.loss += ls / self.n
            else:
                self.gain = (self.gain * (self.n - 1) + g) / self.n
                self.loss = (self.loss * (self.n - 1) + ls) / self.n
            if self.count >= self.n:
                total = self.gain + self.loss
                self.value = 50.0 if total == 0 else 100 * self.gain / total
        self.prev = x
        return self.value


class MACD:
    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9):
        self.f, self.s, self.sig = EMA(fast), EMA(slow), EMA(signal)
        self.line = self.signal = self.hist = None

    def update(self, x: float) -> float | None:
        f, s = self.f.update(x), self.s.update(x)
        if f is not None and s is not None:
            self.line = f - s
            self.signal = self.sig.update(self.line)
            self.hist = None if self.signal is None else self.line - self.signal
        return self.hist


class ATR:
    """Wilder's ATR."""

    def __init__(self, n: int = 14):
        self.n, self.prev_close, self.value, self._seed = n, None, None, []

    def update(self, high: float, low: float, close: float) -> float | None:
        tr = high - low
        if self.prev_close is not None:
            tr = max(tr, abs(high - self.prev_close), abs(low - self.prev_close))
        self.prev_close = close
        if self.value is None:
            self._seed.append(tr)
            if len(self._seed) == self.n:
                self.value = sum(self._seed) / self.n
        else:
            self.value = (self.value * (self.n - 1) + tr) / self.n
        return self.value


class VWAP:
    """Session VWAP. Uses the bar's own VWAP when the feed has it, else the typical price."""

    def __init__(self):
        self.pv = self.v = 0.0
        self.value: float | None = None

    def update(self, high: float, low: float, close: float, volume: float, bar_vwap: float | None = None):
        if volume > 0:
            self.pv += (bar_vwap if bar_vwap else (high + low + close) / 3) * volume
            self.v += volume
            self.value = self.pv / self.v
        return self.value


class RollingMean:
    def __init__(self, n: int):
        self.q: deque[float] = deque(maxlen=n)

    def update(self, x: float) -> None:
        self.q.append(x)

    @property
    def value(self) -> float | None:
        return sum(self.q) / len(self.q) if len(self.q) == self.q.maxlen else None
