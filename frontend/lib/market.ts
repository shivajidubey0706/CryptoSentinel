// Response types for the market platform endpoints (backend app/routers/*).

export type Freshness = 'live' | 'cached' | 'stale' | 'missing';

export type CoinPrice = {
  value: number; quote_currency: string; provider: string; pair: string | null; kind: string;
  change_24h: number | null; change_pct_24h: number | null; high_24h: number | null; low_24h: number | null;
  as_of: string | null; age_seconds: number | null; freshness: Freshness;
};
export type CoinMarket = {
  provider: string; price_usd: number | null; market_cap_usd: number | null; market_cap_rank: number | null; fdv_usd: number | null;
  volume_24h_usd: number | null; change_pct_24h: number | null; change_pct_7d: number | null;
  circulating_supply: number | null; total_supply: number | null; max_supply: number | null;
  ath: number | null; ath_date: string | null; provider_updated_at: string | null; note: string;
  as_of: string | null; age_seconds: number | null; freshness: Freshness;
};
export type ExchangeVolume = {
  provider: string; pair: string; base_volume_24h: number | null; quote_volume_24h: number | null; quote_currency: string;
  trade_count_24h: number | null; note: string;
};
export type LastCandle = {
  date: string; open: number; high: number; low: number; close: number; quote_volume: number | null; trade_count: number | null;
  provider: string; pair: string; quote_currency: string;
};
export type CoinRow = {
  symbol: string; name: string; image_url: string | null;
  price: CoinPrice | null; exchange_volume: ExchangeVolume | null; market: CoinMarket | null; last_candle: LastCandle | null;
};
export type CoinsResponse = { total: number; limit: number; offset: number; sort: string; order: string; coins: CoinRow[]; attribution: Record<string, string> };
export type OverviewResponse = {
  tracked_coins: number; tracked_market_cap_usd: number | null; tracked_volume_24h_usd: number | null; btc_dominance_of_tracked: number | null;
  advancers: number; decliners: number;
  top_gainers: { symbol: string; name: string; change_pct_24h: number; price: number }[];
  top_losers: { symbol: string; name: string; change_pct_24h: number; price: number }[];
  stale_symbols: string[]; coins: CoinRow[]; notes: Record<string, string>; attribution: Record<string, string>;
};

export type RiskSummary = {
  available: boolean; reason?: string; as_of?: string; history_start?: string; lookback_days?: number;
  vol_30d_ann?: number | null; vol_365d_ann?: number | null; max_drawdown?: number | null; max_drawdown_peak?: string; max_drawdown_trough?: string;
  current_drawdown?: number | null; var_95_1d?: number | null; cvar_95_1d?: number | null;
  best_day?: { date: string; return: number }; worst_day?: { date: string; return: number };
  beta_to_btc?: number | null; corr_to_btc?: number | null;
  scenarios?: { horizon_days: number; worst_return: number; worst_window_end: string; p05_return: number; price_if_worst_repeats: number; price_if_p05: number }[];
  scenario_note?: string; notes?: Record<string, string>;
};
export type MarketSummary = {
  available: boolean; as_of?: string; changes?: Record<string, number | null>; vol_30d_ann?: number | null; vol_percentile?: number | null;
  rsi_14?: number | null; volume_vs_30d?: number | null; facts?: string[]; note?: string;
};
export type CoinDetail = CoinRow & {
  risk: RiskSummary; summary: MarketSummary;
  data_quality: { symbol?: string; first?: string; last?: string; days: number; missing_days?: number; providers?: Record<string, number>; extreme_moves?: number };
  attribution?: Record<string, string>; note?: string;
};

export type HistoryRow = {
  date: string; open: number | null; high: number | null; low: number | null; close: number | null;
  base_volume: number | null; quote_volume: number | null; trade_count: number | null; provider: string | null; quote_currency: string | null;
  return_1d: number | null; sma_20?: number | null; sma_50?: number | null; sma_200?: number | null; ema_12?: number | null; ema_26?: number | null;
  rsi_14?: number | null; macd?: number | null; macd_signal?: number | null; macd_hist?: number | null;
  bb_upper?: number | null; bb_lower?: number | null; vol_30_ann?: number | null; drawdown?: number | null;
};
export type HistoryResponse = { symbol: string; name: string; timezone: string; total: number; missing_days: number; rows: HistoryRow[]; columns_note: Record<string, string> };

export type RegMetrics = { n: number; mae: number; rmse: number; r2_oos_vs_zero: number | null; r2_oos_vs_mean?: number | null; direction_acc: number | null; up_share: number | null;
  price_mape?: number; rmse_vs_zero?: number | null };
export type ClfMetrics = {
  n: number; up_share: number; accuracy: number; precision_up: number | null; recall_up: number | null; predicted_up_share: number;
  brier: number; log_loss: number; roc_auc: number | null; f1_up?: number | null; ece?: number;
  calibration?: { n: number; predicted: number; observed: number }[];
};
export type Forecast = {
  status: 'current' | 'stale'; expected_feature_date: string; days_behind: number;
  feature_date: string; target_date: string; created_at: string; reference_price: number; predicted_return: number; predicted_price: number;
  lower_return: number; upper_return: number; lower_price: number; upper_price: number; p_up: number;
  regressor: string; classifier: string; baseline_selected: boolean; classifier_is_baseline: boolean; constant_forecast?: boolean; status_note?: string; direction_agrees?: boolean | null; interval_note: string; reference_note: string;
};
export type SignalInfo = {
  status: 'no_supported_signal' | 'research_signal'; stance?: 'model_favours_holding' | 'model_favours_cash'; message: string;
  checks: Record<string, boolean>; round_trip_cost: number; method: string;
  dm_test: { n: number; stat: number | null; p_value: number | null } | null;
};
export type PredictionHistory = {
  version: string; created_at: string; feature_date: string; target_date: string; reference_price: number; predicted_return: number;
  lower_return: number; upper_return: number; p_up: number; regressor: string; realized_return: number | null; made_before_outcome?: boolean;
};
export type HorizonPrediction = {
  available: boolean; horizon: number; reason?: string; problem?: string | null;
  model?: { version: string; created_at: string; regressor: string; classifier: string; regressor_label: string; classifier_label: string;
    best_ml_regressor: string; selection_rule?: string | null; trained_through?: string | null; validation_range: [string, string]; test_range: [string, string]; history_start: string; data_source: Record<string, number> };
  forecast?: Forecast | null;
  evaluation?: {
    selected_regressor: { validation: RegMetrics | null; test: RegMetrics | null };
    no_change_baseline: { validation: RegMetrics | null; test: RegMetrics | null };
    best_ml: { name: string; validation: RegMetrics | null; test: RegMetrics | null };
    direction: { validation: ClfMetrics | null; test: ClfMetrics | null };
    interval: { level: number; lower_resid: number; upper_resid: number; test_coverage?: number; live_test_coverage?: number | null } | null;
  };
  signal?: SignalInfo;
  history?: PredictionHistory[];
  live_track_record?: { n: number; mae: number; inside_interval: number; note: string } | null;
};
export type PredictionDetail = { symbol: string; name: string; horizons: Record<string, HorizonPrediction>; disclaimer: string };
export type PredictionsOverview = {
  coins: { symbol: string; name: string; horizons: Record<string, { available: boolean; reason?: string; forecast: Forecast | null; signal_status: string | null;
    regressor: string | null; test_rmse: number | null; test_rmse_no_change: number | null }> }[];
  horizons: number[]; disclaimer: string;
};

export type ModelSummary = {
  symbol: string; horizon: number; version: string; created_at: string; regressor: string; classifier: string; best_ml_regressor: string;
  test_range: [string, string]; validation_range: [string, string];
  rmse: Record<'validation' | 'test', Record<string, number | null>>;
  direction_acc_test: number | null; up_share_test: number | null; brier_test: number | null; brier_base_rate_test: number | null;
  interval_coverage_test: number | null; live_interval_coverage_test?: number | null; dm_p_test: number | null; dm_stat_test: number | null; beats_zero_on_validation: boolean;
};
export type ModelsResponse = { models: ModelSummary[]; skipped: { symbol: string; horizon: number; reason: string }[]; labels: Record<string, string>; code_version: string };

export type BacktestStats = { total_return: number; ann_return: number; ann_vol: number; sharpe: number | null; max_drawdown: number; exposure?: number; trades?: number; hit_rate?: number | null };
export type PerformanceResponse = {
  symbol: string; horizon: number; version: string; created_at: string; labels: Record<string, string>;
  metrics: {
    regression: Record<string, { label: string; validation?: RegMetrics; test?: RegMetrics }>;
    classification: Record<string, { label: string; validation?: ClfMetrics; test?: ClfMetrics }>;
    regimes: Record<string, Record<string, Record<string, number>>>;
    selected_regressor: string; selected_classifier: string; best_ml_regressor: string; selection_rule: string; beats_zero_on_validation: boolean;
    interval: { level: number; lower_resid: number; upper_resid: number; test_coverage?: number };
    dm_best_ml_vs_zero_test?: { n: number; stat: number | null; p_value: number | null; note: string };
    backtest: null | ({ rule: string; fee_bps_per_side: number; slippage_bps_per_side: number; model: string } &
      Record<string, unknown> & { validation?: { start: string; end: string; days: number; strategy: BacktestStats; buy_and_hold: BacktestStats };
        test?: { start: string; end: string; days: number; strategy: BacktestStats; buy_and_hold: BacktestStats } });
  };
  metadata: {
    features: string[]; target: string; validation: string; data_source: Record<string, number>; history_start: string; train_end_final_fit: string;
    validation_range: [string, string]; test_range: [string, string]; n_train_final: number; params: Record<string, string | number>; code_version: string;
  };
};
export type OosResponse = { symbol: string; horizon: number; version: string; regressor: string; rows: ({ date: string; segment: string; actual: number; p_up: number } & Record<string, number | string>)[] };

export type ProviderHealth = 'healthy' | 'degraded' | 'unavailable' | 'not_checked';

export type DataStatus = {
  tickers: { as_of: string | null; age_seconds: number | null; freshness: Freshness; ttl_seconds: number };
  snapshots: { as_of: string | null; age_seconds: number | null; freshness: Freshness; ttl_seconds: number };
  candles: { latest_day: string | null; rows: number; expected_latest_day: string; up_to_date: boolean; coins_behind: string[];
    coverage: { symbol: string; provider: string; first: string; last: string; n: number; fetched_at: string; missing_days: number }[]; missing_days_total: number };
  providers: { provider: string; role: string | null; health: ProviderHealth; reason: string; observed?: 'fetch' | 'probe';
    last_attempt_at: string | null; last_success_at: string | null; last_error_at: string | null; last_error: string | null; consecutive_failures: number; last_latency_ms: number | null; paused_until?: string | null;
    last_probe_at: string | null; last_probe_ok: number | null; last_probe_ms: number | null; last_probe_error: string | null }[];
  jobs: { job: string; latest: { trigger: string; started_at: string; finished_at: string | null; status: string; n_inserted: number; n_updated: number; error: string | null };
    last_success: { finished_at: string; n_inserted: number; n_updated: number } | null; last_failure: { finished_at: string; error: string | null } | null }[];
  recent_runs: { id: number; job: string; trigger: string; started_at: string; finished_at: string | null; status: string; n_inserted: number; n_updated: number; error: string | null }[];
  scheduler: { enabled_in_api_process: boolean; running_here: boolean; daily_refresh_utc: string; weekly_train_weekday: number; quote_ttl_seconds: number; snapshot_ttl_seconds: number;
    last_daily_refresh: { at: string; day: string; status: string } | null; last_weekly_train: { at: string; version: string } | null;
    mode: 'in_api_process' | 'external_worker' | 'external_cron' | 'not_scheduled'; mode_note: string; scheduled_runs_recorded: number; last_scheduled_run_at: string | null;
    external_cron?: { last_at: string | null; last_result: 'started' | 'already_running' | null; calls: number; active: boolean; active_window_hours: number } };
  price_models: { active_versions: { version: string; created_at: string; n_models: number }[]; latest_prediction_at: string | null; predictions_stored: number;
    status: { active: number; evaluated: number; artefacts_present: number; baseline_selected: number; predictions_current: number; trained_at: string | null } };
  storage: { database_created_at: string | null; seed: { at: string; bundle_created_at: string; candles_through: string } | null;
    permanent?: { configured: boolean; ok?: boolean; last_success_at?: string | null; rows_waiting?: number } };
  jobs_protected: boolean; job_endpoints: { state: 'protected' | 'disabled'; detail: string }; coins: string[];
};

export const MODEL_NAMES: Record<string, string> = {
  zero: 'No-change baseline',
  hist_mean: 'Historical-mean baseline',
  ridge: 'Ridge regression',
  hgb: 'Gradient boosting',
  base_rate: 'Base-rate baseline',
  logit: 'Logistic regression',
  hgb_clf: 'Gradient boosting classifier',
};
export const BASELINES = new Set(['zero', 'hist_mean', 'base_rate']);

export const PROVIDER_NAMES: Record<string, string> = { binance: 'Binance', coinbase: 'Coinbase', coingecko: 'CoinGecko' };
