"""Deterministic SYNTHETIC bars for tests. Never used as evidence about any strategy."""
import random
from datetime import UTC, date, datetime, timedelta

from falcon.clock import session
from falcon.models import Bar
from falcon.state import DayContext

DAY = date(2026, 10, 19)


def at(minute: int, d: date = DAY) -> datetime:
    return session(d)[0].astimezone(UTC) + timedelta(minutes=minute)


def bar(minute, o, h, lo, c, v=50_000, sym="TEST", d=DAY):
    return Bar(sym, at(minute, d), o, h, lo, c, v)


def orb_day(sym="TEST", d=DAY, breakout=30, run_to=3.6):
    """Premarket warm-up, a 5-minute range 3.00-3.10, a base under it, then a heavy-volume breakout that runs."""
    out = []
    for m in range(-30, 0):
        p = 2.90 + (m + 30) * 0.003
        out.append(bar(m, p, p + 0.01, p - 0.01, p + 0.003, 20_000, sym, d))
    for m in range(0, breakout):
        p = 3.03 + (m % 3) * 0.01
        out.append(bar(m, p, 3.10 if m == 2 else p + 0.02, 3.00 if m == 1 else p - 0.01, p + 0.01, 60_000, sym, d))
    p, steps = 3.05, 40
    for i in range(steps):
        q = 3.05 + (run_to - 3.05) * (i + 1) / steps + (0.05 if i == 0 else 0)
        out.append(bar(breakout + i, p, max(p, q) + 0.01, min(p, q) - 0.005, q, 400_000, sym, d))
        p = q
    return out


CTX = DayContext(prev_close=2.75, prev_high=2.85, prev_low=2.6, volume_profile=[10_000.0 * (i + 1) for i in range(390)])


def noisy_day(seed, sym, d, start=3.0, drift=0.0004, vol=0.006):
    r, p, out = random.Random(seed), start, []
    for m in range(-30, 390):
        q = max(0.5, p * (1 + r.gauss(drift, vol)))
        hi, lo = max(p, q) * (1 + abs(r.gauss(0, vol / 3))), min(p, q) * (1 - abs(r.gauss(0, vol / 3)))
        out.append(bar(m, round(p, 4), round(hi, 4), round(lo, 4), round(q, 4), int(r.lognormvariate(11, 0.8)), sym, d))
        p = q
    return [b for b in out if b.low <= min(b.open, b.close) and b.high >= max(b.open, b.close)]


class MemoryDataset:
    regime: dict = {}

    def __init__(self, days):
        self.data = days

    def days(self):
        return sorted(self.data)

    def load(self, d):
        return self.data[d]
