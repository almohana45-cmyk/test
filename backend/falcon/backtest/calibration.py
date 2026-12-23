"""The only place a score may turn into a probability, and only from out-of-sample trades."""
from __future__ import annotations

import math

from ..models import Trade

MIN_TOTAL, MIN_BUCKET = 200, 30


def wilson(wins: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p, d = wins / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round((mid - half) * 100, 1), round((mid + half) * 100, 1)


def calibrate(oos: list[Trade], width: int = 10) -> dict:
    """Net win rate per score bucket. `calibrated` is True only with enough trades AND a monotone relation."""
    buckets = []
    for lo in range(0, 100, width):
        g = [t for t in oos if lo <= t.score < lo + width or (lo + width == 100 and t.score == 100)]
        if g:
            w = sum(t.pnl > 0 for t in g)
            buckets.append({"from": lo, "to": lo + width, "trades": len(g), "win_rate": round(w / len(g) * 100, 1),
                            "ci95": wilson(w, len(g))})
    solid = [b for b in buckets if b["trades"] >= MIN_BUCKET]
    monotone = len(solid) >= 2 and all(a["win_rate"] <= b["win_rate"] for a, b in zip(solid, solid[1:], strict=False))
    return {"calibrated": len(oos) >= MIN_TOTAL and monotone, "trades": len(oos), "needed": MIN_TOTAL, "buckets": buckets}
