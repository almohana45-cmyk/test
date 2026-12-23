"""Shared value types."""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(slots=True)
class Bar:
    """One completed bar. `ts` is the bar's START (aware UTC)."""
    symbol: str
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    vwap: float | None = None


@dataclass(slots=True)
class Quote:
    symbol: str
    ts: datetime
    bid: float
    ask: float
    bid_size: float = 0
    ask_size: float = 0

    @property
    def valid(self) -> bool:
        return 0 < self.bid <= self.ask

    @property
    def spread_pct(self) -> float | None:
        return (self.ask - self.bid) / ((self.ask + self.bid) / 2) * 100 if self.valid else None


@dataclass(slots=True)
class News:
    id: str
    ts: datetime
    headline: str
    symbols: list[str]
    source: str = ""
    url: str = ""
    tags: list[str] = field(default_factory=list)


@dataclass
class Signal:
    symbol: str
    setup: str
    ts: datetime              # decision time: the close of the trigger bar
    price: float
    entry_limit: float
    stop: float
    target1: float
    target2: float
    gross_rr: float
    net_rr: float
    score: float
    components: dict[str, float]
    reasons: list[dict[str, Any]]        # [{code, params}] so the UI can render Arabic or English
    warnings: list[dict[str, Any]]
    invalidation: list[dict[str, Any]]
    entry_conditions: list[dict[str, Any]]
    data_gaps: list[str]
    rvol: float | None
    spread_pct: float | None
    catalyst: str | None
    expires: datetime
    data_age_s: float | None
    source: str
    qty: int = 0
    risk_usd: float = 0.0
    status: str = "new"       # new | pending_approval | submitted | blocked | rejected | expired
    block_reasons: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: new_id("sig"))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["ts"], d["expires"] = self.ts.isoformat(), self.expires.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Signal:
        return cls(**{**d, "ts": datetime.fromisoformat(d["ts"]), "expires": datetime.fromisoformat(d["expires"])})


@dataclass
class Position:
    symbol: str
    signal_id: str
    setup: str
    score: float
    opened: datetime
    qty: int                  # shares held now
    entry_qty: int            # shares bought in total
    entry_price: float        # average fill
    stop: float
    initial_stop: float
    target1: float
    target2: float
    fees: float = 0.0
    realized: float = 0.0     # gross of fees
    exit_qty: int = 0
    exit_value: float = 0.0
    t1_done: bool = False
    closing: str = ""         # reason of an exit still being worked
    last_price: float = 0.0
    context: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: new_id("pos"))

    def unrealized(self) -> float:
        return (self.last_price - self.entry_price) * self.qty

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["opened"] = self.opened.isoformat()
        d["unrealized"] = round(self.unrealized(), 2)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Position:
        d = {k: v for k, v in d.items() if k != "unrealized"}
        return cls(**{**d, "opened": datetime.fromisoformat(d["opened"])})


@dataclass
class Trade:
    """A closed round trip. pnl is NET of every fee."""
    symbol: str
    setup: str
    score: float
    opened: datetime
    closed: datetime
    qty: int
    entry_price: float
    exit_price: float
    pnl: float
    fees: float
    r: float                  # pnl / initial dollar risk
    exit_reason: str
    signal_id: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: new_id("trd"))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["opened"], d["closed"] = self.opened.isoformat(), self.closed.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Trade:
        return cls(**{**d, "opened": datetime.fromisoformat(d["opened"]), "closed": datetime.fromisoformat(d["closed"])})
