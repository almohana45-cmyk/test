export type Item = { code: string; params: Record<string, number | string> };
export type Signal = {
  id: string; symbol: string; setup: string; ts: string; price: number; entry_limit: number; stop: number;
  target1: number; target2: number; gross_rr: number; net_rr: number; score: number; components: Record<string, number>;
  reasons: Item[]; warnings: Item[]; invalidation: Item[]; entry_conditions: Item[]; data_gaps: string[];
  rvol: number | null; spread_pct: number | null; catalyst: string | null; expires: string; data_age_s: number | null;
  source: string; qty: number; risk_usd: number; status: string; block_reasons: string[];
};
export type Position = {
  id: string; symbol: string; setup: string; opened: string; qty: number; entry_qty: number; entry_price: number;
  stop: number; target1: number; target2: number; fees: number; realized: number; unrealized: number; last_price: number;
  t1_done: boolean; closing: string;
};
export type Trade = {
  id: string; symbol: string; setup: string; score: number; opened: string; closed: string; qty: number;
  entry_price: number; exit_price: number; pnl: number; fees: number; r: number; exit_reason: string;
};
export type Row = {
  symbol: string; price: number; change_pct: number | null; gap_pct: number | null; rvol: number | null; volume: number;
  rsi: number | null; macd: number | null; roc5: number | null; volume_spike: number | null; spread_pct: number | null;
  float: number | null; vwap: number | null; score: number; components: Record<string, number>; data_gaps: string[];
  halted: boolean; cooldown: boolean; age_s: number; news: { headline: string; ts: string; tags: string[]; url: string; source: string }[];
};
export type Mover = { symbol: string; price: number; change_pct: number; volume: number };
export type Status = {
  now: string; phase: string; source: string; synthetic: boolean; feed: string; broker: string; auto: boolean;
  connected: boolean; error: string; bar_age_s: number | null; stale: boolean; telegram: boolean; session: [string, string] | null;
};
export type Portfolio = {
  equity: number; capital: number; cash: number; day_pnl: number; positions: Position[]; pending: Signal[]; awaiting: Signal[];
};
export type Risk = {
  killed: boolean; kill_reason: string; day_halted: string; trades_today: number; consecutive_losses: number; day_pnl: number;
  daily_loss_limit: number; risk_per_trade: number; filters: Record<string, number>;
};
export type Snapshot = { status: Status; watchlist: Row[]; movers: Mover[]; portfolio: Portfolio; risk: Risk };
export type Bar = { symbol: string; t: number; o: number; h: number; l: number; c: number; v: number; ema9?: number | null; ema20?: number | null; vwap?: number | null };
export type ChartData = { symbol: string; bars: Bar[]; levels: { name: string; price: number }[]; position: Position | null };
export type Summary = {
  trades: number; net_pnl: number; fees: number; win_rate: number | null; profit_factor: number | null;
  expectancy_usd: number | null; expectancy_r: number | null; expectancy_r_ci95: [number, number] | null;
  avg_reward_risk: number | null; max_drawdown: number; max_drawdown_pct: number; sharpe: number | null; days: number;
  return_pct: number; verdict: string; equity_curve: { day: string; equity: number }[];
};
export type Group = { key: string; trades: number; win_rate: number; expectancy_r: number; net_pnl: number };
export type Performance = { synthetic: boolean; summary: Summary; breakdown: Record<string, Group[]>; trades: Trade[] };
export type Profile = {
  strategy: Record<string, unknown>; risk: Record<string, number>; costs: Record<string, unknown>;
};
