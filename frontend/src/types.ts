export interface MarketSnapshot {
  symbol: string;
  mark_price: number;
  last_price: number;
  best_bid: number;
  best_ask: number;
  spread: number;
  spread_pct: number;
  obi: number;
  bid_depth_01: number;
  ask_depth_01: number;
  volume_24h: number;
  funding_rate: number;
  open_interest: number;
  cvd: number;
  buy_sell_ratio: number;
  trade_count: number;
  long_score: number;
  short_score: number;
  stale: boolean;
  book_synced: boolean;
}

export interface Position {
  symbol: string;
  direction: 'LONG' | 'SHORT';
  size: number;
  entry_price: number;
  current_price: number;
  margin: number;
  leverage: number;
  unrealized_pnl: number;
  fees?: number;
  funding?: number;
  managed?: boolean;
}

export interface PortfolioState {
  positions: Position[];
  external_positions?: Position[];
  external_pnl?: number;
  fees_total?: number;
  funding_total?: number;
  net_pnl: number;
  global_stop?: boolean;
  portfolio_tp?: boolean;
  source?: string;
}

export interface Metrics {
  trades_total: number;
  wins: number;
  losses: number;
  win_rate: number;
  gross_profit: number;
  gross_loss: number;
  net_pnl: number;
  fees_total: number;
  funding_total: number;
  average_win: number;
  average_loss: number;
  profit_factor: number;
  max_drawdown: number;
  pnl_long: number;
  pnl_short: number;
}

export interface Health {
  kill_switch: boolean;
  data_stale: boolean;
  ws_connected: boolean;
}

export interface TopScore {
  symbol: string;
  direction: 'LONG' | 'SHORT';
  score: number;
}

export interface ClosedTrade {
  id: number;
  contract: string;
  direction: 'LONG' | 'SHORT';
  entry_price: number;
  exit_price: number;
  size: number;
  margin: number;
  gross_pnl: number;
  fees: number;
  net_pnl: number;
  close_reason: string;
  opened_at: number;
  closed_at: number;
}

export interface Equity {
  initial: number;
  realized: number | null;
  unrealized: number | null;
  current: number | null;
  available?: number | null;
  position_margin?: number;
  external_position_margin?: number;
  external_unrealized?: number;
  reported_total?: number;
  live?: boolean;
}

export interface DashboardState {
  type: 'state';
  timestamp: string;
  bot_status: string;
  market: Record<string, MarketSnapshot>;
  equity: Equity;
  reconciliation_issues?: string[];
  trades: ClosedTrade[];
  top_scores: TopScore[];
  min_entry_score: number;
  portfolio: PortfolioState;
  metrics: Metrics;
  health: Health | null;
}
