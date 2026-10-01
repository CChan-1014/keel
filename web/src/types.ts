export type Leg = {
  last: number;
  change: number | null;
  change_pct: number | null;
};

export type Quote = {
  name: string;
  last: number;
  mark: number;
  change: number | null;
  change_pct: number | null;
  session: string;
  as_of: string | null;
  volume: number | null;
  shares: number | null;
  market_cap: number | null;
  equity_beta: number | null;
  extended: {
    last: number;
    change: number | null;
    change_pct: number | null;
    as_of: string | null;
  } | null;
  open: number | null;
  high: number | null;
  low: number | null;
  prev_close: number | null;
  fetched_at: number;
  legs: {
    btc: Leg | null;
    qqq: Leg | null;
    vix: Leg | null;
    dxy: Leg | null;
    us10y: Leg | null;
  };
};

export type Treasury = {
  btc: number;
  cost_usd: number | null;
  avg_cost: number | null;
  usd_reserve: number | null;
  usd_cash: number | null;
  as_of: string | null;
  period_btc: number | null;
  period_avg: number | null;
  period_cost_usd: number | null;
  shares: number;
  source: string | null;
  filing_url: string | null;
  coingecko_mnav: number | null;
  share_count_note: string | null;
  supply_pct: number;
};

export type Part = {
  name: string;
  weight: number;
  base: number;
  bull: number;
  bear: number;
  detail: string;
};

export type Likely = {
  price: number;
  return: number;
  near: number;
  n: number;
  path: Point[];
  resistance: number | null;
  support: number | null;
  above_resistance: number | null;
  inside: number | null;
  below_support: number | null;
};

export type Horizon = {
  sessions: number;
  label: string;
  base: number;
  bull: number;
  bear: number;
  nudge: number;
  parts: Part[];
  notes: string[];
  likely: Likely | null;
};

export type Signal = {
  id: string;
  label: string;
  raw: number | null;
  text: string;
  score: number | null;
};

export type StanceRow = {
  id: string;
  name: string;
  vote: number;
  vote_label: "Buy" | "Sell" | "No vote";
  detail: string;
};

export type Stance = {
  label: "Buy" | "Sell" | "Stand aside";
  net: number;
  need: number;
  summary: string;
  rows: StanceRow[];
  record: string;
};

export type Model = {
  targets: { m1: Horizon; q1: Horizon };
  swing: Swing;
  rider?: Rider | null;
  seasonality?: Seasonality | null;
  oracle?: Oracle | null;
  pricemap?: PriceMap | null;
  event_impact?: EventsPayload | null;
  scorecard?: ScoreRow[] | null;
  swing_stance?: SwingStance | null;
  stress?: Record<string, StressRange> | null;
  signals?: SignalTape | null;
  reconciliation?: Reconciliation | null;
  forecasts: SwingForecast[];
  data_quality: { as_of: string; stale: boolean; blocked: boolean; repaired_bars?: string[]; dropped_bars?: string[]; provisional?: { date: string; volume_basis: "scaled" | "assumed"; volume_scale: number | null } };
  stance: Stance;
  regime: { score: number | null; label: string; sentence: string; signals: Signal[] };
  beta: {
    s63: { alpha: number; beta: number; corr: number; n: number } | null;
    s252: { alpha: number; beta: number; corr: number; n: number } | null;
    equity: number | null;
  };
  levels: {
    sma50: number | null;
    sma200: number | null;
    high252: number;
    high252_date: string;
    low252: number;
    low252_date: string;
    swing_high: number | null;
    swing_low: number | null;
    rsi14: number | null;
    vol20: number | null;
    vol60: number | null;
    one_sigma_21: number | null;
    one_sigma_63: number | null;
    dd252: number | null;
    dd756: number | null;
    volume_ratio: number | null;
    prior_high: number;
    prior_low: number;
  };
  returns: Record<string, number | null>;
  paths: { h21: number[][]; h63: number[][] };
  trend: {
    support_ago: number | null;
    resistance_ago: number | null;
    support_touches: number | null;
    resistance_touches: number | null;
    reg_r2: number | null;
    week_pct: number | null;
  };
};

export type Street = {
  mean: number;
  low: number | null;
  high: number | null;
  buy: number | null;
  hold: number | null;
  sell: number | null;
  history: { date: string; target: number }[];
  source: string;
};

export type Earnings = {
  fiscal: string | null;
  reported: string | null;
  eps: number;
  consensus: number | null;
  surprise_pct: number | null;
};

export type Sentiment = {
  score: number | null;
  n: number;
  today: number;
  window: string;
  label: string;
  note: string;
};

export type NewsItem = {
  id: string;
  title: string;
  url: string;
  source: string;
  published: string;
  tags: string[];
  tone: "positive" | "negative" | "neutral";
  kind: "news" | "filing";
};

export type Point = { time: string | number; value: number };
export type Bar = {
  time: string | number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type ChartPayload = {
  range: string;
  mode: "daily" | "intraday";
  bars: Bar[];
  ema21: Point[];
  markers?: { time: string; side: string; reason: string; engine?: string }[];
  sma50: Point[];
  sma200: Point[];
  regression: Point[];
  support: Point[];
  resistance: Point[];
  vwap: Point[];
  atr_band?: { upper: Point[]; lower: Point[]; mult: number };
  gap_levels?: { date: string; direction: "up" | "down"; level: number; size_atr: number }[];
  call_markers?: Record<string, { time: string | number; side: "buy" | "sell"; grade?: Grade | SwingGrade | null }[]>;
};

export type FactorLink = {
  beta: number;
  corr: number;
  n: number;
};

export type FactorCard = {
  name: string;
  symbol: string;
  nasdaq63: FactorLink | null;
  nasdaq252: FactorLink | null;
  yield63: FactorLink | null;
  yield252: FactorLink | null;
  yield_change_21: number | null;
  yield_last: number | null;
};

export type Dashboard = {
  updated_at: string;
  warnings: string[];
  desk: "mstr" | "tsla";
  quote: Quote;
  treasury: Treasury | null;
  factor: FactorCard | null;
  model: Model | null;
  street: Street | null;
  earnings: Earnings | null;
  story: { m1: string[]; q1: string[] };
  news: NewsItem[];
  sentiment: Sentiment;
  chart: ChartPayload | null;
  assumptions: string[];
  btc_fallback: number | null;
  events?: { earnings: NextEarnings };
  quarters?: TeslaQuarters | null;
  desk_meta?: DeskMeta;
};

export type RangeKey = "1D" | "5D" | "1M" | "6M" | "1Y" | "5Y" | "10Y";
export type HorizonKey = "m1" | "q1";
export type Layers = { trend: boolean; ma: boolean; targets: boolean; parity: boolean; signals: boolean; range: boolean; atr: boolean; gaps: boolean; swing: "off" | "weekly" | "monthly" };

export type TradeStats = {
  trades: number; win_rate: number | null; expectancy_r: number | null;
  profit_factor: number | null; net_return: number; max_drawdown: number;
  exposure: number; buy_hold_return: number | null; from: string | null; to: string | null;
};
export type Level = { price: number; pct: number; atr: number } | null;
export type MarketStatus = {
  as_of: string; close: number; atr14: number; adx14: number; regime: string;
  vs_ema21: { price: number; atr: number; above: boolean };
  vs_ema50: { price: number; atr: number; above: boolean };
  vs_sma200: { price: number; atr: number; above: boolean } | null;
  support: Level; resistance: Level; pivot_lookback_sessions: number;
  range_position: number; range_window: number; range_low: number; range_high: number;
  year_high_pct: number; year_low_pct: number;
  gates: { name: string; ok: boolean }[]; gates_passed: number; caveat: string;
};
export type Swing = {
  status?: MarketStatus | null;
  label: string; as_of: string; mode: string; action_if_flat: string; action_if_long: string;
  reasons: string[]; event_calendar: string; evidence: string;
  plan: { reference: number; stop: number; target: number; rr: number; min_open: number; max_open: number } | null;
  metrics: { atr14: number | null; adx14: number | null; rsi14: number | null;
    relative_volume: number | null; market_ok: boolean | null };
  config: { risk_fraction: number; max_allocation: number; cost_bps: number; min_rr: number };
  stats: TradeStats; recent: TradeStats;
  paper_position: { entry_date: string; stop: number; target: number } | null;
  paper_pending_exit: string | null;
};
export type VolRange = {
  low: number; high: number; model: string; regime: "calm" | "normal" | "stormy" | null; vol_ratio: number | null;
  tested: null | { stocks: number; origins: number; passed: boolean; improvement: number; t: number; stocks_better: number;
    coverage: number; shipped_coverage: number; regime_coverage: number | null; regime_shipped_coverage: number | null; regime_n: number | null;
    decision_t: number; decision_coverage: number };
};
export type SwingForecast = {
  sessions: number; as_of?: string; target_date?: string; one_sigma_low?: number; one_sigma_high?: number; price: number; selected: string; low: number | null; high: number | null;
  measured_coverage: number | null; coverage_n: number;
  vol_range?: VolRange;
  evaluation: Record<string, { mape: number | null; n: number; direction_accuracy: number | null }>;
};

export type RiderStats = { trades: number; win_rate: number | null; mean_return: number | null; median_return: number | null;
  profit_factor: number | null; total_return: number; cagr: number; max_drawdown: number; exposure: number;
  buy_hold: number; from: string; to: string };
export type Rider = {
  label: string; as_of: string; now: string; breakout_level: number; stats: RiderStats;
  position: { entry_date: string; entry: number; stop: number; init_stop: number } | null;
  recent_trades: { entry_date: string; exit_date: string; return: number; reason: string; bars_held: number }[];
  config: { lookback: number; trail_atr: number; max_chase_atr: number; cost_bps: number }; caveat: string;
};

export type SignalEvidenceSide = {
  n: number; edge: number | null; ci95: [number, number] | null; hit: number | null; p_bh: number | null;
  alpha_edge?: number | null; alpha_ci95?: [number, number] | null; t?: number | null; dsr?: number | null;
  verdict: string | null; per_year: number; holdout_time_edge: number | null; holdout_ticker_edge: number | null;
};
export type SignalRow = {
  id: string; name: string; family: string; buy_rule: string; sell_rule: string;
  state: "buy" | "sell" | "none"; fired_today: "buy" | "sell" | null; age: number | null; ttl: number;
  buys_1y: number; sells_1y: number; hold: number; plain_buy: string; plain_sell: string;
  evidence: { buy: SignalEvidenceSide; sell: SignalEvidenceSide;
    trades: { n: number; mean_r: number | null; win_rate: number | null; null_median: number | null; p_vs_null: number | null };
    confirm?: { trades: number; mean_r: number; null_median: number; p: number } | null } | null;
};
export type Grade = "high" | "good" | "fair" | "low";
export type Odds = { p: number; r: number; band: string; ratio: number; grade: Grade; n: number };
export type ConfidenceBand = { band: string; from: number; to: number; win: number; r: number; calls: number; every_day_win: number };
export type Confidence = {
  buy: Odds | null; sell: Odds | null; stocks: number; barrier: { up_atr: number; down_atr: number; sessions: number };
  tested: { passed: boolean; rule: string; difference: number; ci: [number, number]; p: number; stormy_win: number; stormy_ci: [number, number] };
  table: { buy: ConfidenceBand[]; sell: ConfidenceBand[] }; grades: [number, Grade][];
};
export type SwingGrade = "strong_bull" | "bull" | "neutral" | "bear" | "strong_bear";
export type SwingVote = { id: string; label: string; vote: number; in_blend: boolean; years_positive: number | null; years: number | null; spread: number | null; note: string | null };
export type SwingLevel = { score: number; n: number; up: number; excess: number; median: number; lift: number; grade: SwingGrade };
export type SwingHorizon = { sessions: number; score: number; up: number; base_up: number; lift: number; excess: number; n: number; grade: SwingGrade;
  votes: SwingVote[]; levels: SwingLevel[] };
export type SwingStance = { as_of: string; version: string; horizons: { weekly?: SwingHorizon; monthly?: SwingHorizon };
  tested: Record<"weekly" | "monthly", { passed: boolean; top_minus_bottom: number; ci: [number, number]; p: number; stocks: number }>;
  calls: Record<"weekly" | "monthly", { time: string; side: "buy" | "sell"; grade: SwingGrade; up: number }[]> };
export type ScoreRow = { rank: number; tier: "proven" | "measured" | "no_edge" | "untested"; tier_label: string; name: string;
  where: string; claim: string; accuracy: string; use: string };
export type SignalFire = { date: string; id: string; name: string; side: "BUY" | "SELL"; close: number; atr14: number; plain: string; odds?: Odds | null };
export type SignalLogDay = { date: string; close: number; change_pct: number; sessions_ago: number;
  fires: { id: string; name: string; family: string; side: "BUY" | "SELL"; plain: string; odds?: Odds | null }[] };
export type DialName = "strict" | "balanced" | "active";
export type DialSideEvidence = { calls_per_year: number; share_of_days: number; n: number; edge: number | null;
  ci95: [number, number] | null; alpha_edge: number | null; t: number | null; focus_n: number | null; focus_edge: number | null };
export type DialSetting = {
  state: "buy" | "sell" | "neutral"; since: number; rule: string; calls_1y: number; odds?: Odds | null;
  last_call: { date: string; side: "buy" | "sell"; sessions_ago: number } | null;
  drivers: { id: string; name: string; family: string; age: number }[];
  evidence: { rule: string; buy: DialSideEvidence; sell: DialSideEvidence } | null;
};
export type Dial = Record<DialName, DialSetting> & {
  counts: { net: number; buys: number; sells: number; fam_buys: number; fam_sells: number; fresh_sessions: number };
};
export type TapeEvidence = {
  hurdles?: { t: number; dsr: number; fdr_q: number; trial_looks: number } | null;
  best?: { t: number | null; dsr: number | null; validated: number; sides: number };
  rule_version: string; stale: boolean; universe: number; input_sha256: string; confirmed: boolean;
  agreement: { monotonic: boolean; bands: Record<string, number | null>; spread: number | null };
  confirmation: { tickers: number; trend: { estimate: number; ci95: [number, number]; p: number };
    sell: { estimate: number; ci95: [number, number]; p: number }; agreement_monotone: boolean } | null;
};
export type SignalTape = {
  as_of: string; rule_version: string; rows: SignalRow[]; recent_fires: SignalFire[];
  active_buys: number; active_sells: number; total: number; blocked?: boolean; blocked_reason?: string;
  agreement: { score: number; label: string; families: Record<string, number> };
  generic_plan: { reference: number; atr14: number; stop: number; target: number; risk_pct: number; rule: string };
  dial: Dial; log: SignalLogDay[]; provisional?: { date: string; volume_basis: "scaled" | "assumed"; volume_scale: number | null };
  evidence: TapeEvidence | null; note: string; journal?: { logged: number; restated: number };
  confidence?: Confidence | null;
};
export type Reconciliation = {
  calls: { source: string; call: string; direction: number }[]; disagree: boolean; note: string;
};
export type JournalView = {
  fires: { as_of: string; signal_id: string; side: string; close: number; rule_version: string; input_sha: string;
    logged_at: number; forward: Record<string, number> }[];
  sessions_logged: number; first: string | null; last: string | null; restatements: number; note: string;
};

export type NextEarnings = { date: string; estimated: boolean; consensus_eps: number | null } | null;
export type SeasonStats = {
  n: number; mean?: number; edge?: number; baseline?: number; median?: number; hit?: number;
  t?: number | null; p?: number | null; distinguishable?: boolean; vs_bench_mean?: number | null;
  years?: { year: number; return: number; bench: number | null; start?: string }[];
};
export type Seasonality = {
  as_of: string; quarters: Record<"Q1" | "Q2" | "Q3" | "Q4", SeasonStats>; forward: Record<"1m" | "2m", SeasonStats>;
  average_quarter: number; slices_examined: number; alpha: number; note: string;
};
export type QuarterRow = {
  quarter: string; end: string; deliveries: number | null; production: number | null; storage_gwh: number | null;
  revenue: number | null; net_income: number | null; gross_margin: number | null; operating_margin: number | null;
  revenue_yoy: number | null; deliveries_yoy: number | null; filed: string | null; delivery_release: string | null;
};
export type UpcomingQuarter = {
  quarter: string; ended: boolean; end: string; deliveries_expected: string | null; deliveries_reported: boolean;
  earnings_date: string | null; earnings_confirmed: boolean; earnings_consensus_eps?: number | null; prior_year: Partial<QuarterRow>;
};
export type TeslaQuarters = { quarters: QuarterRow[]; upcoming: UpcomingQuarter[]; sources: string[] };

// ---- system: desks, overview, alerts, fortune teller, events
export type DeskMeta = { id: string; symbol: string; name: string; kind: "mstr" | "tsla" | "generic"; asset: string; builtin: boolean };
export type OracleVote = { id: string; name: string; vote: -1 | 0 | 1; why: string };
export type OracleEvidence = {
  bullish: { n: number; raw_edge: number | null; raw_ci95: [number, number] | null; alpha_edge: number | null; alpha_t: number | null; share: number };
  neutral: { n: number; raw_edge: number | null; raw_ci95: [number, number] | null; alpha_edge: number | null; alpha_t: number | null; share: number };
  bearish: { n: number; raw_edge: number | null; raw_ci95: [number, number] | null; alpha_edge: number | null; alpha_t: number | null; share: number };
  raw_spread: number | null; alpha_spread: number | null; ordered: boolean | null;
};
export type OracleRecord = {
  readings_logged: number; scored: number; hits: number; hit_rate: number | null; base_rate_up: number | null; horizon: number;
  since: string | null; buy: { n: number; mean: number | null }; sell: { n: number; mean: number | null };
};
export type Oracle = {
  score: number; label: string; action: "BUY" | "HOLD" | "SELL"; bias: "bullish" | "bearish" | "neutral"; votes: OracleVote[];
  caution: string | null; evidence: OracleEvidence | null; record: OracleRecord | null; note: string; provisional?: boolean; blocked?: boolean;
};
export type EventImpact = { n: number; median_abs: number; p75_abs: number; rms: number; up_share: number; ratio: number | null };
export type UpcomingEvent = { id: string; date: string; days: number; kind: string; title: string; estimated: boolean; note: string | null; impact: EventImpact | null };
export type EventHistory = {
  n: number; enough: boolean; title: string; median_abs?: number; p75_abs?: number; up_share?: number; ratio?: number | null; typical_daily?: number;
  widening?: { measured: number | null; predicted: number; windows_with: number };
  rows: { filed: string; reacted: string; move: number; items: string }[];
  financials?: { date: string; move: number; quarter: string | null; revenue_yoy: number | null; operating_margin: number | null;
    deliveries_yoy: number | null; eps_surprise: number | null }[];
};
export type EventsPayload = { as_of: string; typical_daily: number | null; upcoming: UpcomingEvent[]; history: Record<string, EventHistory> };
export type StressRange = { sessions: number; factor: number; events: { title: string; date: string }[]; one_sigma_low: number; one_sigma_high: number; low: number | null; high: number | null };

export type DeskCard = DeskMeta & {
  pending?: boolean; price?: number | null; change?: number | null; change_pct?: number | null; session?: string | null; as_of?: string;
  dial?: Record<DialName, "buy" | "sell" | "neutral" | null>; fresh?: { buys: number; sells: number; fresh_sessions: number };
  odds?: { buy: Odds | null; sell: Odds | null } | null;
  swing?: string; oracle?: { label: string; action: string; bias: string; score: number; caution: string | null } | null;
  next_event?: { title: string; date: string; days: number; estimated: boolean; kind: string } | null; spark?: number[];
  data?: { blocked: boolean; provisional: boolean; reason: string | null }; warnings?: string[];
};
export type Market = { open: boolean; label: string; next_change: string; next_label: string; now: string };
export type AlertSettings = { alert_dial: DialName; os_notify: boolean; move_threshold_pct: number; event_days: number[]; alerts_enabled: boolean };
export type Overview = { desks: DeskCard[]; market: Market; alerts: { unread: number; by_desk: Record<string, number> }; settings: AlertSettings; last_refresh: number };
export type AlertItem = {
  id: string; ts: number; desk: string; kind: "signal" | "oracle" | "event" | "move" | "gap" | "filing" | "data";
  severity: "positive" | "negative" | "info" | "warning"; title: string; body: string; data: Record<string, unknown>; read: boolean;
};

// ---- price map: gaps, mean reversion, ATR levels
export type GapOdds = { event: number; control: number; n: number };
export type GapRow = {
  date: string; direction: "up" | "down"; level: number; open: number; size_pct: number; size_atr: number; bucket: string | null;
  true_gap: boolean; age: number; distance_pct: number; distance_atr: number | null; retrace: number;
  evidence: { exploratory?: GapOdds; unseen?: GapOdds } | null; own: { n: number | null; p10: number | null; median_days: number | null };
};
export type StretchEvidence = Partial<Record<"below" | "above", { n: number; event: number; control: number; lift: number }>>;
export type PriceMap = {
  as_of: string;
  gaps: { open: GapRow[]; open_total: number; new: { date: string; direction: "up" | "down"; size_pct: number; size_atr: number; filled_same_day: boolean; prev_close: number; open: number } | null;
    recent: { date: string; direction: "up" | "down"; size_pct: number; size_atr: number; days_to_fill: number | null; filled_same_day: boolean }[] };
  mean: { z: number | null; state: string | null; mean: number | null; upper: number | null; lower: number | null; ema21: number | null; atr_from_ema21: number | null;
    own: Partial<Record<"below" | "above", { n: number; touched: number; median_days: number | null }>>; evidence: { exploratory?: StretchEvidence; unseen?: StretchEvidence } };
  atr: { atr: number; atr_pct: number; close: number; ladder: { atr: number; price: number; pct: number }[]; expected_low: number; expected_high: number;
    calibration: { close_within_1atr: number | null; range_within_1atr: number | null; days: number }; chandelier_long: number; chandelier_short: number;
    band_upper: number | null; band_lower: number | null; ema21: number | null; high22: number; low22: number };
  chart_gaps: { date: string; direction: "up" | "down"; level: number; size_atr: number }[];
  evidence: { signals_unseen: Record<string, Record<string, { raw: { n: number; mean_edge: number; ci95: [number, number] | null }; alpha: { mean_edge: number; t: number | null } }>> | null;
    fill_rates: Record<string, { n: number; same_day: number; p1: number | null; p5: number | null; p10: number | null; p20: number | null; p60: number | null; median_days: number | null; never: number }> | null } | null;
};
