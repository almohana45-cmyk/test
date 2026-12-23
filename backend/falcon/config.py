"""Settings. Secrets come only from the environment/.env; strategy and risk limits are plain validated models."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class LiveTradingRefused(RuntimeError):
    """Raised whenever configuration points at anything other than paper trading."""


class StrategyConfig(BaseModel):
    min_price: float = Field(1.0, gt=0)
    max_price: float = Field(5.0, gt=0)
    opening_range_minutes: int = Field(5, ge=1, le=60)
    entry_start_min: int = Field(5, ge=0, description="minutes after the open before any entry")
    entry_end_min: int = Field(330, ge=1, description="minutes after the open when entries stop")
    flat_before_close_min: int = Field(5, ge=1)
    min_score: float = Field(65, ge=0, le=100)
    min_rvol: float = Field(2.0, ge=0)
    min_dollar_volume: float = Field(500_000, ge=0, description="session dollar volume so far, as seen by the feed")
    max_spread_pct: float = Field(0.8, gt=0)
    low_float_shares: float = 20_000_000
    atr_stop_mult: float = Field(1.5, gt=0)
    min_stop_pct: float = Field(1.0, gt=0, description="a tighter stop is inside the noise/spread")
    max_stop_pct: float = Field(6.0, gt=0)
    target1_r: float = Field(1.0, gt=0)
    target2_r: float = Field(2.0, gt=0)
    min_net_rr: float = Field(1.0, ge=0, description="reward:risk at target 2 after estimated costs")
    signal_ttl_bars: int = Field(2, ge=1)
    symbol_cooldown_min: int = Field(15, ge=0)
    max_hold_min: int = Field(45, ge=1)
    breakeven_after_t1: bool = True
    setups: list[Literal["ORB", "HOD", "PULLBACK"]] = ["ORB", "HOD", "PULLBACK"]
    weights: dict[str, float] = {
        "rvol": 20, "momentum": 15, "volume_spike": 15, "trend": 15, "alignment_5m": 5,
        "catalyst": 10, "gap": 5, "float": 5, "liquidity": 10,
    }

    @model_validator(mode="after")
    def _check(self):
        if self.max_price <= self.min_price:
            raise ValueError("max_price must be above min_price")
        if self.target2_r <= self.target1_r:
            raise ValueError("target2_r must be above target1_r")
        if self.max_stop_pct <= self.min_stop_pct:
            raise ValueError("max_stop_pct must be above min_stop_pct")
        if min(self.weights.values()) < 0 or abs(sum(self.weights.values()) - 100) > 1e-6:
            raise ValueError("score weights must be non-negative and sum to 100")
        return self


class RiskConfig(BaseModel):
    capital: float = Field(5_000, gt=0)
    risk_per_trade_pct: float = Field(0.5, gt=0, le=2)
    max_daily_loss_pct: float = Field(2.0, gt=0, le=10)
    max_consecutive_losses: int = Field(3, ge=1)
    max_positions: int = Field(2, ge=1, le=10)
    max_trades_per_day: int = Field(10, ge=1)
    max_position_pct: float = Field(40, gt=0, le=100)
    max_volume_participation_pct: float = Field(2.0, gt=0, le=20)
    max_entry_slippage_pct: float = Field(0.5, ge=0, le=5)
    max_quote_age_s: float = Field(15, gt=0)
    max_bar_age_s: float = Field(150, gt=0)


class CostConfig(BaseModel):
    """Costs per side unless noted. The Sahm numbers were read second-hand (docs/ASSESSMENT.md): verify in the app."""
    model: Literal["alpaca", "sahm"] = "sahm"
    slippage_ticks: float = Field(1.0, ge=0, description="extra cents paid on every marketable fill")
    min_spread: float = Field(0.01, gt=0)
    spread_pct: float = Field(0.5, ge=0, description="modelled spread when no quote exists (bar backtests)")
    fill_participation_pct: float = Field(10.0, gt=0, le=100, description="share of a bar's volume we can take")

    def fees(self, side: str, qty: int, price: float) -> float:
        if qty <= 0:
            return 0.0
        notional = qty * price
        # Regulatory sell-side fees (approximate; both rates change, verify yearly)
        reg = (notional * 20.6e-6 + min(qty * 0.000195, 9.79)) if side == "sell" else 0.0
        if self.model == "alpaca":
            return round(reg, 4)
        commission = min(max(qty * 0.015, 0.49 if price <= 5 else 1.99), max(notional * 0.015, 0.01))
        settlement = min(max(qty * 0.003, 0.01), notional * 0.07)
        return round(commission + settlement + reg, 4)

    def half_spread(self, price: float) -> float:
        return max(self.min_spread, price * self.spread_pct / 100) / 2

    def slip(self) -> float:
        return self.slippage_ticks * 0.01

    def round_trip_per_share(self, price: float, qty: int) -> float:
        q = max(qty, 1)
        fees = self.fees("buy", q, price) + self.fees("sell", q, price)
        return fees / q + 2 * (self.half_spread(price) + self.slip())


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    alpaca_api_key: SecretStr = SecretStr("")
    alpaca_secret_key: SecretStr = SecretStr("")
    alpaca_feed: Literal["iex", "sip"] = "iex"
    alpaca_paper_trade: bool = True
    falcon_live_trading: bool = False
    falcon_source: Literal["demo", "alpaca"] = "demo"
    falcon_broker: Literal["sim", "alpaca_paper", "manual"] = "sim"
    falcon_auto_paper: bool = True
    falcon_access_token: SecretStr = SecretStr("")
    falcon_host: str = "127.0.0.1"
    falcon_port: int = 8787
    falcon_allowed_hosts: str = ""
    falcon_data_dir: Path = ROOT / "data"
    falcon_max_stream_symbols: int = 25
    falcon_demo_speed: float = 1.0        # seconds per simulated minute
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""

    @model_validator(mode="after")
    def _paper_only(self):
        if self.falcon_live_trading or not self.alpaca_paper_trade:
            raise LiveTradingRefused("Falcon is paper-only: live trading is not implemented and cannot be enabled")
        if self.falcon_host not in ("127.0.0.1", "localhost", "::1") and \
                len(self.falcon_access_token.get_secret_value()) < 24:
            raise ValueError("FALCON_ACCESS_TOKEN (24+ characters) is required when FALCON_HOST is not loopback")
        if self.falcon_broker == "alpaca_paper" and self.falcon_source != "alpaca":
            raise ValueError("FALCON_BROKER=alpaca_paper needs FALCON_SOURCE=alpaca (never send demo signals out)")
        return self


class Profile(BaseModel):
    """Everything a user may tune from the dashboard. Persisted in the store."""
    strategy: StrategyConfig = StrategyConfig()
    risk: RiskConfig = RiskConfig()
    costs: CostConfig = CostConfig()
