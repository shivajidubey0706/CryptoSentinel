# !Abstract

Cryptocurrency markets trade continuously, move sharply and are reported by many providers whose figures are not always comparable. This project builds **CryptoSentinel**, a full-stack platform that collects verifiable market data for {{len(COINS)}} leading cryptocurrencies, stores it with its provenance, turns it into indicators and risk measures, and publishes machine-learning return forecasts next to an honest record of how such forecasts performed out of sample.

Completed daily candles are ingested from the Binance spot market-data API, with the Coinbase Exchange API as a fallback, and market capitalisation, supply and market-wide volume come from CoinGecko. At the time of writing the SQLite database holds **{{fi(AUD['rows'])}} validated daily candles** from {{dt(FIRST)}} to {{dt(LAST)}} with no duplicate keys, no invalid prices and no missing days. From these candles the system computes {{NREG}} causal features (returns, momentum, realised and range-based volatility, moving-average gaps, RSI, MACD, volume and trade-count changes, and Bitcoin market context). For each coin and for 1-day and 7-day horizons it compares two naive baselines (no change and historical mean) with ridge regression and histogram gradient boosting, plus three probability models for the direction of the move. Evaluation uses an expanding walk-forward design with an *h*-day embargo, model selection on validation data only, and a final 365-day test period that never influences any choice. Accuracy is reported as MAE, RMSE, directional accuracy, Brier score, interval coverage and Diebold–Mariano tests against the no-change forecast.

The back end is a FastAPI service with {{len(ENDP)}} endpoints, scrypt-hashed accounts, CSRF-protected sessions, rate limits and a fail-closed job token. The front end is a Next.js 16 application with {{len(E['frontend_pages'])}} pages. On the untouched test year **no machine-learning model was significantly more accurate than predicting “no change”**. A naive baseline was selected for {{MS['selected_baseline']}} of {{MS['n']}} coin–horizon pairs, the Diebold–Mariano test found the best ML model significantly *worse* in {{MS['dm_sig_worse']}} cases and significantly better in none, and no direction model beat the historical base rate. The platform therefore withholds trading signals and presents its forecasts as uncertain research output. Its contribution is a reproducible, leakage-controlled pipeline and an application that makes data quality and model limitations visible.

**Keywords:** cryptocurrency, time-series forecasting, walk-forward validation, data provenance, FastAPI, Next.js, machine learning evaluation.

# !Executive Summary

**What it is.** CryptoSentinel is a working web application that shows real, timestamped market data for {{len(COINS)}} cryptocurrencies, charts and risk measures for each coin, and 1-day and 7-day return forecasts produced by trained and versioned machine-learning models. Every forecast is shown beside its uncertainty range and beside how the same kind of model performed on a full year of data it never saw during development.

**Why it matters.** Most student and hobby crypto “predictors” report accuracy without strict chronological evaluation or without comparing against a simple baseline. CryptoSentinel treats that comparison as the main result. The headline finding, that short-horizon returns of these coins were not predictable from past prices and volumes better than “no change”, is consistent with the efficient-markets literature and is shown to users rather than hidden.

<div class="facts">
<div><b>{{fi(AUD['rows'])}}</b><span>validated daily candles, {{len(COINS)}} coins, {{dt(FIRST)}} – {{dt(LAST)}}</span></div>
<div><b>0 / 0 / 0</b><span>duplicate keys / invalid OHLC rows / missing days (read-only audit)</span></div>
<div><b>{{MS['n']}}</b><span>evaluated models (18 coins × 2 horizons); {{MS['selected_baseline']}} chose a naive baseline</span></div>
<div><b>{{PYTEST_N}} + {{int(E2E_PASS[1]) + int(R3_PASS[1])}}</b><span>passing backend tests + passing browser checks, re-run on {{GEN_TXT}}</span></div>
</div>

**What works (verified).**
- Ingestion with validation, idempotent storage and provider fallback.
- Live 24-hour tickers and CoinGecko snapshots with freshness labels.
- Market, coin, prediction, model-performance, research and data-status pages.
- Accounts with a saved watchlist and preferences.
- A protected job API, the walk-forward training pipeline with stored artefacts, and inference that never retrains on a request.

**What is partial.**
- **Scheduler:** it is implemented but **not running** on the development machine, so new daily candles arrive only when a refresh is triggered. The newest stored day was one day behind when this report was generated.
- **Ask AI:** the assistant is implemented and tested against a mock provider, but no AI API key is configured, so no real model answer has been verified.
- **Password reset:** e-mails require SMTP settings that are not configured.
- **Deployment:** the application has not been deployed to a public host.

# Introduction and Background

## Cryptocurrency markets

Bitcoin was introduced as a peer-to-peer electronic cash system secured by proof-of-work [@nakamoto]. Thousands of crypto assets now trade around the clock on centralised exchanges such as Binance and Coinbase. Unlike equity markets there is no closing bell, no single consolidated tape and no official daily price. Each exchange publishes its own trades and candles, and aggregators such as CoinGecko combine many venues into market-wide figures such as market capitalisation and total volume. A trustworthy analytics system must therefore say *which* venue or aggregator a number came from, *when* it was observed, and whether it is a raw observation, a stored copy or a derived quantity.

## Volatility and historical data

Crypto prices are far more volatile than most traditional assets. In the stored data, the standard deviation of Bitcoin's daily log return over its full history is {{pct(S['returns']['BTC']['std'], 2)}}, and {{pct(S['returns']['BTC']['share_abs_gt_5pct'])}} of days moved by more than 5% (Chapter 10). Return distributions have very fat tails, with excess kurtosis of {{f"{S['returns']['BTC']['excess_kurtosis']:.1f}"}} for BTC. Reliable analysis therefore needs long, gap-free histories, consistent timestamp conventions (CryptoSentinel uses completed UTC days) and risk measures that describe extremes, such as drawdowns, Value-at-Risk and Expected Shortfall, not only averages.

## Technical indicators

Practitioners summarise price history with technical indicators: simple and exponential moving averages, the Relative Strength Index (RSI) introduced by Wilder [@wilder], Moving Average Convergence/Divergence (MACD) popularised by Appel [@appel], and Bollinger Bands [@bollinger]. Range-based volatility estimators such as Parkinson's use the daily high–low range [@parkinson]. In CryptoSentinel these indicators are both displayed to users and used as candidate predictive features. Each is computed only from data available at the close of the day it describes.

## Machine learning for forecasting

Machine learning offers flexible function approximators, from regularised linear models [@hoerl] to gradient-boosted trees [@friedman; @ke], that can combine many weak signals. Forecasting financial returns is, however, a low signal-to-noise problem. A model that fits historical noise can look accurate in-sample and still lose to a naive forecast out of sample. Good practice evaluates forecasts chronologically against simple benchmarks [@fpp; @tashman] and tests whether differences in accuracy are statistically significant [@dm].

## Why frequently refreshed data matters

Prices displayed hours late can mislead, and a forecast computed from a stale candle answers the wrong question. CryptoSentinel refreshes exchange tickers when they are older than 60 seconds and CoinGecko snapshots when older than 5 minutes, and stores completed daily candles after each UTC day closes. Every displayed value carries one of four freshness labels: *live*, *cached*, *stale* or *missing*. The label is computed from the stored fetch time, not assumed.

# Problem Statement

A user who wants to follow several cryptocurrencies and judge forecasts about them faces four practical problems:

1. **Fragmented, inconsistent data.** Prices, volumes and market capitalisation come from different providers with different units, pairs (USDT vs USD), refresh rates and rate limits. Free APIs also limit how much history can be retrieved in one request.
2. **No persistent, auditable history.** Dashboards that only call live APIs cannot show long histories, cannot detect gaps or invalid candles, and cannot reproduce yesterday's numbers.
3. **Forecasts without evidence.** Many tools display a predicted price with no horizon, no uncertainty range, no baseline comparison and no record of past accuracy, which invites over-confidence.
4. **Opaque operations.** When a provider fails or data goes stale, users are rarely told. Scheduled jobs may silently stop.

The problem addressed is therefore to design and implement a platform that **(a)** ingests and stores verifiable daily market data with provenance and quality checks, **(b)** computes indicators and risk analytics from it, **(c)** trains and evaluates return-forecasting models in a way that prevents look-ahead bias and compares them with naive baselines, and **(d)** presents data, forecasts, uncertainty and operational status honestly in a usable web interface. The project does not attempt to remove investment risk, to give trading advice or to execute trades.

# Motivation and Significance

The project combines several skills from a data-science curriculum into one coherent system:

- **Data engineering:** paginated, rate-limited API ingestion; validation and idempotent storage; schema migrations; job history.
- **Applied statistics and ML:** feature engineering on time series; regularised and tree-based models; walk-forward evaluation; significance testing; calibration of uncertainty intervals.
- **Software engineering:** a typed REST API, authentication and authorisation, automated tests and a modern React front end.

Its educational value lies as much in *how* claims are verified as in the models themselves. A forecasting system that reports “no reliable edge over a naive baseline” with full evidence is more useful and more defensible than one that reports an unverified accuracy figure. The platform also serves as a reusable research harness: new features or models can be added and are evaluated automatically under the same leakage-controlled protocol.

# Objectives

[[TAB:objectives|Project objectives and their verified status.]]

| # | Objective | Measure of success | Status |
| --- | --- | --- | --- |
| O1 | Ingest real daily OHLCV candles for at least 15 coins from a documented public API, with a fallback provider | candles stored for {{len(COINS)}} coins since each pair's listing; Coinbase fallback implemented and tested | <span class="ok">Completed</span> |
| O2 | Store data idempotently with provenance and detect quality problems | composite primary key; re-ingestion inserts 0 rows; audit finds 0 duplicates / invalid rows / gaps | <span class="ok">Completed</span> |
| O3 | Show live prices, market cap and volume with source and freshness | tickers (60 s TTL) and CoinGecko snapshots (5 min TTL) with live / cached / stale labels | <span class="ok">Completed</span> |
| O4 | Provide charts, indicators and risk analytics per coin | candlesticks, SMA/EMA, RSI, MACD, volatility, drawdown, VaR/CVaR, beta, stress replays | <span class="ok">Completed</span> |
| O5 | Train 1-day and 7-day return models with leakage-free walk-forward evaluation against baselines | {{MS['n']}} models; embargoed walk-forward; untouched 365-day test year; DM tests | <span class="ok">Completed</span> |
| O6 | Persist versioned models and serve forecasts without retraining on requests | joblib artefacts; 36/36 load and reproduce stored forecasts | <span class="ok">Completed</span> |
| O7 | Accounts, watchlist and preferences with secure sessions | scrypt, HttpOnly cookies, CSRF; isolation verified in browser tests | <span class="ok">Completed</span> |
| O8 | Fully automatic daily refresh and weekly retraining | scheduler implemented; **not enabled** on the development machine | <span class="part">Partial</span> |
| O9 | Grounded AI assistant | implemented with mock-provider tests; no API key, so no live answer verified | <span class="part">Partial</span> |
| O10 | Public deployment | Dockerfile and blueprint prepared; not deployed | <span class="no">Future</span> |

# Scope

**Coins.** {{len(COINS)}} assets configured in `backend/app/coins.py`: {{", ".join(c['symbol'] for c in COINS)}}. The list is configurable through the `COINS` environment variable.

**Data granularity and coverage.** Daily candles (completed UTC days) only. The earliest stored day is {{dt(FIRST)}} (BTC and ETH, the first days available on Binance for these pairs) and the latest is {{dt(LAST)}}. Intraday candles, order books and on-chain metrics are out of scope.

**Forecasts.** Return over the next 1 and 7 UTC days from the close of the latest completed day, with an empirical 80% interval and a probability that the return is positive. Price levels are derived from returns for display only.

**Users and pages.** Visitors can browse every market, forecast and model page without an account. Registered users additionally get a watchlist and saved preferences. There are {{len(E['frontend_pages'])}} page routes (listed in Chapter 15) and {{len(ENDP)}} API endpoints (Chapter 16).

**Out of scope.** Trading or order execution, exchange account connections, portfolio accounting, investment advice, intraday prediction, deep-learning sequence models, and a production deployment. The research study on news sentiment (Chapter 7) uses a separate, static historical dataset and is reported only briefly.

# Existing Systems and Literature Review

## Market efficiency and predictability

The efficient-market hypothesis holds that prices reflect available information, so past prices should not allow systematically profitable forecasts [@fama]. For Bitcoin, Urquhart found significant weak-form inefficiency over 2010–2016 but evidence of increasing efficiency in the later sub-period [@urquhart]. Liu and Tsyvinski showed that cryptocurrency returns are exposed to crypto-specific factors and display time-series momentum, and that proxies for investor attention forecast future returns [@liu]. Taken together, these results suggest that any predictability is weak, time-varying and easily mistaken for noise. This motivates the strict evaluation used here.

## Machine-learning forecasting of cryptocurrencies

McNally, Roche and Caton trained recurrent neural networks, including LSTM networks, on daily Bitcoin prices and compared them with an ARIMA model [@mcnally]. Akyildirim, Goncu and Sensoy classified the direction of returns of twelve liquid cryptocurrencies at daily and intraday frequencies using support vector machines, logistic regression, neural networks and random forests. They reported average accuracies of roughly 55–65% [@akyildirim]. Jaquart, Dann and Weinhardt studied Bitcoin over horizons of 1 to 60 minutes and found recurrent networks and gradient-boosting classifiers to perform best, with technical features the most relevant [@jaquart]. These studies differ in horizon, data and validation design, and accuracy figures are not directly comparable across them.

## Evaluation methodology for time series

Random *k*-fold cross-validation can leak future information into training when observations are serially dependent or labels overlap. Tashman reviews out-of-sample evaluation with rolling forecast origins [@tashman]. Bergmeir and Benítez analyse when blocked cross-validation is acceptable for time series [@bergmeir]. López de Prado recommends purging and embargoing training observations whose labels overlap the test period [@lopez]. Hyndman and Athanasopoulos stress comparing every model with simple benchmarks such as the naive (no-change) and mean forecasts [@fpp]. Hyndman and Koehler explain why percentage errors such as MAPE are unreliable when actual values are near zero, as daily returns are [@hk]. Differences in accuracy should be tested with the Diebold–Mariano test [@dm], using the Harvey–Leybourne–Newbold small-sample correction [@hln] and a heteroskedasticity- and autocorrelation-consistent variance [@nw]. Campbell and Thompson's out-of-sample *R*² against the historical mean is a standard yardstick for return predictability [@ct]. Probability forecasts are commonly scored with the Brier score [@brier].

## Market-data APIs

Binance documents a public market-data API whose `/api/v3/klines` endpoint returns at most 1,000 candles per request at a weight of 2, and whose `/api/v3/ticker/24hr` endpoint returns rolling 24-hour statistics [@binance_md]. Requests are limited by a per-IP weight budget [@binance_limits]. Coinbase Exchange provides `/products/{id}/candles` with fixed granularities and no gap filling [@coinbase]. CoinGecko's `/coins/markets` returns price, market capitalisation, total volume and supply per coin [@cg_markets]. Its free and Demo tiers are rate-limited and restrict historical depth [@cg_limits; @cg_pricing]. These constraints shaped the ingestion design (Chapter 8).

## Gap addressed

[[TAB:compare|Typical crypto-forecasting dashboards compared with the implemented system.]]

| Aspect | Typical dashboard or tutorial project | CryptoSentinel (implemented) |
| --- | --- | --- |
| Data | live API calls, short history, provider not shown | stored daily candles since listing, provider and fetch time per row, freshness labels |
| Quality | not checked | validation at ingestion, audit script, gaps kept as missing |
| Evaluation | random split or in-sample fit; accuracy only | expanding walk-forward, *h*-day embargo, untouched test year, baselines, DM tests |
| Uncertainty | single predicted price | 80% empirical interval with measured coverage, probability of a rise |
| Honesty about results | rarely reports failure | baseline selected when it wins; signal withheld unless evidence supports it |
| Operations | none | job history, provider health, protected job API, tests |

This project does **not** claim methodological novelty. Its contribution lies in engineering and evaluation discipline: it applies established methods carefully and exposes their results, including negative ones, in a usable product.

# Proposed System and Contributions

CryptoSentinel consists of a Python back end and a TypeScript front end. Details follow in Chapters 11 to 17.

- **Ingestion layer:** clients for three providers, validation, resumable backfill, provider fallback and freshness tracking.
- **Storage:** a single SQLite database in write-ahead-log mode [@sqlite_wal].
- **Analytics:** indicators, risk measures and descriptive summaries computed on request from stored candles.
- **ML pipeline:** builds features, evaluates candidate models with walk-forward validation, stores out-of-sample predictions and metrics, and saves the selected models as versioned artefacts used for daily inference.
- **REST API:** exposes everything with validation, rate limits and access control.
- **Next.js application:** presents it.

The verified contributions are:

1. A provenance-aware data store of **{{fi(AUD['rows'])}}** daily candles for {{len(COINS)}} coins with an automated integrity audit (0 problems found).
2. A leakage-controlled evaluation of **{{MS['n']}}** coin–horizon models against two naive baselines, with significance tests, interval-coverage checks and a cost-aware backtest. Results are reproducible from the stored out-of-sample predictions.
3. A production-style web application with accounts, a protected job API, observability (job runs, provider health) and {{PYTEST_N}} automated back-end tests plus browser end-to-end checks.
4. A secondary research module, carried over from the project's earlier phase, that tests whether aggregated daily news sentiment improves 1–3-day BTC and ETH return forecasts. It uses static datasets from Coin Metrics [@coinmetrics] and a public CryptoPanic news dataset [@cpds], scored with VADER [@vader] and a crypto-specific lexicon variant.

The research module's latest run (`{{RES['run']['run_id']}}`, sample mode) selected the **{{RES['run']['engine']}}** sentiment engine on validation ROC-AUC. For all four asset–horizon pairs, the no-change baseline was selected over every sentiment model. It is therefore treated as supporting evidence, not as a separate contribution.

# Dataset and Data Sources {break}

## Supported cryptocurrencies and identifiers

Each coin is defined once in `backend/app/coins.py` with the identifiers used by each provider (@tab:coins). Identifiers were verified against the providers' symbol lists when the registry was created. TRX has no Coinbase product, so it has no fallback.

[[TAB:coins|Supported coins, provider identifiers and stored history (Binance spot candles).]]

{{table_coins()}}

## Providers, endpoints and collection method

[[TAB:providers|Data providers and endpoints used by the ingestion code (`backend/app/services/providers.py`).]]

| Provider | Endpoint (family) | Data | Collection method | Role |
| --- | --- | --- | --- | --- |
| Binance spot data API | `GET /api/v3/klines?interval=1d` at `data-api.binance.vision` | daily OHLC, base and quote volume, trade count, taker-buy volume | paginated 1,000 candles per request, from `BACKFILL_START` or the last stored day; open candle dropped | primary candles [@binance_md] |
| Binance spot data API | `GET /api/v3/ticker/24hr?symbols=[…]` | last price, 24 h change, high/low, volumes, trades | one request for all {{len(COINS)}} pairs (weight 40 for 21–100 symbols) | live prices |
| Coinbase Exchange | `GET /products/{id}/candles?granularity=86400`, `/products/{id}/stats` | daily OHLCV (USD), 24 h stats | 300-day windows; only fills days newer than the primary's data | fallback [@coinbase] |
| CoinGecko | `GET /api/v3/coins/markets?vs_currency=usd` | USD price, market cap, rank, FDV, market-wide 24 h volume, supply, ATH | one request for all coins; optional Demo key header | market-wide context [@cg_markets] |

Current prices and historical candles therefore come from the **same exchange** (Binance) under normal operation. Market capitalisation and market-wide volume come from a **different source**, an aggregator, and are labelled as such in the interface. All {{fi(AUD['rows'])}} stored candles are Binance observations. The Coinbase fallback has been exercised in automated tests and in the live ticker path, but it was never needed to fill a candle. @tab:nature distinguishes the kinds of data.

[[TAB:nature|What each stored quantity is.]]

| Quantity | Nature | Example source |
| --- | --- | --- |
| Daily OHLC, volume, trades | raw exchange observation for one trading pair | `ohlcv_daily` (Binance BTCUSDT) |
| 24 h ticker | provider-computed rolling aggregate for one pair, stored with fetch time | `exchange_tickers` |
| Market cap, supply, market-wide volume | reported aggregate across many exchanges (not audited by this project) | `market_snapshots` (CoinGecko) |
| Indicators, risk measures, features | derived, computed from stored candles at request or training time | `indicators.py`, `price_models.py` |
| Targets, forecasts, metrics | model outputs and evaluation results | `pm_oos`, `pm_predictions`, `pm_models` |

## Timestamps, refresh and retention

- **Days and timestamps:** every candle covers one UTC calendar day (00:00–24:00 UTC) and is stored only after that day has closed. Fetch times are stored as ISO-8601 UTC strings.
- **Price refresh:** exchange tickers are refreshed on demand when older than {{E['settings']['quote_ttl']}} s, and CoinGecko snapshots when older than {{E['settings']['snapshot_ttl']}} s. A failing provider is retried at most every 30 s from page views. Values older than {{E['settings']['stale_after']}} s while a provider is failing are labelled *stale*.
- **Snapshot retention:** snapshots are append-only and pruned after {{E['dataset']['retention_days']}} days. At generation time the table held {{fi(SNAP['n'])}} rows in {{SNAP['batches']}} refresh batches.
- **Daily refresh:** new candles, a snapshot and predictions are produced by a daily job after {{E['settings']['daily_refresh_utc']}} UTC. Chapter 19 explains that no scheduler was running on the development machine.

## Dataset statistics

All statistics in this section were computed on {{GEN_TXT}} with read-only SQL and the audit script `backend/scripts/audit_candles.py` (Appendix F). @fig:coverage shows the stored history per coin and @fig:records how the dataset grew as more coins were listed.

[[FIG:coverage|chart:fig_coverage|Stored daily candles per coin, from each pair's first available Binance day to {{dt(LAST)}}. Labels give the number of stored days, which equals the number of calendar days in every case (no gaps).]]

[[FIG:records|chart:fig_records_year|Number of stored candles per calendar year and number of coins with data in that year. 2026 is a partial year.]]

[[TAB:series|Per-coin coverage and quality (Binance, completed UTC days). “Missing” counts calendar days without a candle between the first and last stored day.]]

{{table_series_quality()}}

**Freshness at generation time.**
- **Candles:** the newest stored day was **{{dt(LAST)}}**, while the newest completed UTC day was {{dt(LCD)}}. The candle table was one day behind because no scheduled daily refresh had run (Chapter 19).
- **Prices:** the 24-hour tickers had last been fetched {{TICK_AGE_MIN}} minutes earlier. Prices refresh only when a page is viewed, so the next page view would refresh them.

## Data-quality checks

[[TAB:quality|Integrity checks run on all {{fi(AUD['rows'])}} stored candles.]]

{{table_quality_checks()}}

**Extreme but valid candles.** {{S['wicks']['n']}} stored candles have a daily low below half of their close. They fall on listing days (for example SUI on 3 May 2023 and UNI on 17 Sep 2020), the market crash of 12 Mar 2020 (LINK's low printed at $0.0001) and a market-wide flash crash on 10 Oct 2025 that hit {{sum(1 for e in S['wicks']['events'] if e['date'] == '2025-10-10')}} coins. They satisfy every validation rule and are real exchange prints, so they are kept. They do inflate the range-based features (`hl_range`, `park_vol_14`) on those days, which is noted as a limitation.

Coverage is complete for price and volume fields: every stored candle has a quote volume ({{fi(sum(s['qv_null'] for s in SER))}} nulls) and a trade count ({{fi(sum(s['tc_null'] for s in SER))}} nulls), because all rows come from Binance. Coinbase candles, if ever needed, would leave quote volume and trade count empty. The code stores them as NULL rather than estimating them.

## Field dictionary

[[TAB:fields|Fields of the `ohlcv_daily` table (the dataset used for analysis and modelling).]]

{{table_fields()}}

[[TAB:otherfields|Other stored datasets.]]

{{table_other_fields()}}

## Provenance pipeline

@fig:pipeline traces a value from the provider's JSON to the user interface. Raw observations are validated and stored, then read back on a complete calendar so that gaps remain visible. Derived features and targets are never stored as if they were observations.

[[FIG:pipeline|diagram:pipeline|Data provenance: from provider responses to stored candles, causal features, evaluated models, stored forecasts and the user interface.]]

## Licences, attribution and limits

Binance and Coinbase market data are used through their public endpoints under the providers' terms. Request volume stays far below Binance's per-IP weight limit [@binance_limits]. CoinGecko requires attribution on its free and Demo tiers and restricts historical depth on those tiers [@cg_pricing], so CoinGecko is used only for current snapshots and long histories come from Binance. The interface footer carries the attribution. The research module's static data are the Coin Metrics community data (CC BY-NC 4.0, non-commercial) [@coinmetrics] and a CC0 news dataset [@cpds].

# Data Cleaning and Preprocessing

**Timestamp normalisation.** Binance kline open times (milliseconds) are converted to UTC dates. Candles whose open time is not exactly midnight UTC are rejected, and the still-forming candle of the current day is dropped. Coinbase candle times are treated the same way.

**Validation.** `valid_candle()` accepts a candle only if open, high, low and close are finite and positive, high ≥ max(open, close, low) and low ≤ min(open, close, high). Rejected candles are counted and logged; they are never corrected or imputed.

**Duplicates.** The primary key (symbol, date, provider) and an upsert make ingestion idempotent. Re-running the backfill inserted 0 new rows.

**Ordering and calendar.** `candles(symbol)` returns one row per calendar day in ascending date order, chooses the highest-priority provider for days covered by both, and leaves days without data as NaN. Missing days are never interpolated. At present there are none.

**Missing values in features.** Rolling windows require a minimum number of observations (e.g. 25 of 30 days for 30-day volatility). Rows missing any of the required features `r_1`, `r_lag2`, `mom_30` and `vol_30` are excluded as warm-up. Other missing feature values are median-imputed **inside each training fold** (with a missing-indicator column) for the linear models; gradient boosting handles them natively.

**Outliers.** Extreme but valid market days, such as BTC's {{pct(S['returns']['BTC']['min_simple'])}} fall on {{dt(S['returns']['BTC']['min_date'])}}, are kept because they are real. Robustness comes from regularisation and from evaluating error on all days. Winsorising returns is not implemented and is listed as a possible improvement.

**Scaling.** Linear models use standardisation fitted on each training fold only (`StandardScaler` in a scikit-learn pipeline). Tree models use raw features.

**Partitioning.** For each coin and horizon the labelled rows are split chronologically. The last {{TD}} labelled days form the test period, and everything before it is used for expanding-window walk-forward validation (Chapter 13). Nothing is shuffled.

# Exploratory Data Analysis

All figures in this chapter are computed from the stored Binance candles. The sample periods are stated in each caption.

## Price history

@fig:pricelog shows BTC and ETH since their first stored day. BTC closed at {{money(S['btc_eth']['BTC']['first'])}} on {{dt(FIRST)}}, peaked at a close of {{money(S['btc_eth']['BTC']['max'])}} on {{dt(S['btc_eth']['BTC']['max_date'])}} and closed at {{money(S['btc_eth']['BTC']['last'])}} on {{dt(LAST)}}. @fig:normalised compares six large coins from 1 January 2021: by {{dt(LAST)}} an investment of 100 had become {{", ".join(f"{k} {v:,.0f}" for k, v in S['normalised_end'].items())}}. The differences across coins are large, and the paths are shared but not identical.

[[FIG:pricelog|chart:fig_price_log|BTC/USDT and ETH/USDT daily closes on a logarithmic scale, {{dt(FIRST)}} – {{dt(LAST)}}.]]

[[FIG:normalised|chart:fig_normalised|Growth of 100 from the close of 1 January 2021 to {{dt(LAST)}} for six coins (log scale).]]

## Returns and their distribution

Daily log returns *r*<sub>t</sub> = ln *C*<sub>t</sub> − ln *C*<sub>t−1</sub> have means close to zero and heavy tails (@fig:returns). Over the full stored history BTC's daily standard deviation is {{pct(S['returns']['BTC']['std'], 2)}}, ETH's {{pct(S['returns']['ETH']['std'], 2)}} and SOL's {{pct(S['returns']['SOL']['std'], 2)}}. Excess kurtosis is {{f"{S['returns']['BTC']['excess_kurtosis']:.1f}"}}, {{f"{S['returns']['ETH']['excess_kurtosis']:.1f}"}} and {{f"{S['returns']['SOL']['excess_kurtosis']:.1f}"}} respectively, so a normal distribution badly understates the probability of extreme days. This matters for interval forecasts. CryptoSentinel therefore builds its intervals from empirical error quantiles instead of assuming normality.

[[FIG:returns|chart:fig_returns_hist|Histograms of daily log returns for BTC, ETH and SOL over each coin's full stored history, with a normal density of the same standard deviation (dashed).]]

## Volatility

Realised volatility clusters in time and rose sharply in stress periods (@fig:rollvol). Over the last 365 days ({{dt(S['vol_window'][0])}} – {{dt(S['vol_window'][1])}}) annualised volatility ranged from {{pct(min(S['annual_vol_365d'].values()), 0)}} for TRX and {{pct(S['annual_vol_365d']['BTC'], 0)}} for BTC to {{pct(max(S['annual_vol_365d'].values()), 0)}} for NEAR (@fig:volbar). Annualisation uses √365 because crypto markets trade every day.

[[FIG:rollvol|chart:fig_rolling_vol|30-day realised volatility of daily log returns, annualised, for BTC, ETH and SOL, 1 Jan 2021 – {{dt(LAST)}}.]]

[[FIG:volbar|chart:fig_vol_bar|Annualised volatility of daily log returns per coin over the 365 days ending {{dt(LAST)}}.]]

## Co-movement

Over the same 365 days the average pairwise correlation of daily returns across the {{len(COINS)}} coins was {{f"{S['corr']['mean_pairwise']:.2f}"}} (@fig:corr). BTC and ETH correlated at {{f"{S['corr']['btc_eth']:.2f}"}}, while TRX was the least connected, for example {{f"{S['corr']['btc_trx']:.2f}"}} with BTC. Such strong co-movement is why Bitcoin context features are included for the other coins, and why diversification across these coins reduced risk less than the number of coins suggests.

[[FIG:corr|chart:fig_corr|Pearson correlation matrix of daily log returns, {{dt(S['vol_window'][0])}} – {{dt(S['vol_window'][1])}}.]]

## Trading activity

@fig:volume shows the value traded each month on the Binance BTC/USDT and ETH/USDT pairs. Volume is far from constant: the highest combined month in the stored data was {{S['volume_peak_month']['month']}} with about {{f"{S['volume_peak_month']['bn_usdt']:,.0f}"}} billion USDT. Changes in volume and trade count relative to their 30-day averages are used as features.

[[FIG:volume|chart:fig_volume|Monthly quote volume on Binance BTC/USDT and ETH/USDT (billion USDT), January 2019 – October 2026 (October partial).]]

# System Architecture

@fig:arch shows the implemented components and their connections. It was drawn from the source tree, not from a design document. Each box corresponds to a module or service that exists in the repository.

[[FIG:arch|diagram:architecture|Implemented architecture of CryptoSentinel. Dashed elements are optional and not active in the evaluated build.]]

**External services.** Binance supplies candles and tickers, Coinbase is the fallback, and CoinGecko supplies market-wide figures. An LLM provider for the Ask AI assistant is supported through configuration but not configured.

**Ingestion.** `http.py` provides one pooled HTTPS client with separate connect and read timeouts, bounded retries with jittered exponential back-off, a per-host concurrency limit and safe error summaries. `providers.py` normalises and validates provider responses. `market_store.py` handles backfill, upserts, fallback, the freshness labels and reachability probes. The same functions are called from the API, the optional scheduler and the command-line tool `scripts/pipeline.py`.

**Storage.** A single SQLite database (Chapter 17) runs in write-ahead-log mode, so readers do not block the writer. Model artefacts are joblib files under `backend/data/models/price/<version>/`.

**Analytics and ML.** `indicators.py` computes indicators and risk measures on request from stored candles. `price_models.py` builds features, runs the walk-forward evaluation, saves artefacts and performs inference (Chapter 13).

**Operations and security.** `jobs.py` records every job run and provider call and computes provider health labels. `scheduler.py` implements the daily refresh and weekly training with a database lease. `auth.py` and `deps.py` implement accounts, sessions, CSRF, rate limiting and the job token (Chapter 18).

**API and front end.** FastAPI routers expose the services under `/api/v1` [@fastapi]. The Next.js application [@nextjs] calls them only through a server-side proxy route (@fig:flow), so the browser never needs the back-end address or any secret.

[[FIG:flow|diagram:requestflow|Request path from the browser through the Next.js proxy to FastAPI, the database and the providers.]]

# Technology Stack

[[TAB:stack|Technologies used, with versions read from the installed environment on {{GEN_TXT}}.]]

{{table_stack()}}

The choices favour a small number of mature dependencies:

- **FastAPI:** typed, validated endpoints and automatic OpenAPI documentation.
- **SQLite:** zero administration and a single file that can be backed up, which suits one server process. Chapter 21 discusses its limits.
- **scikit-learn:** well-tested implementations of the candidate models and metrics.
- **Next.js:** server-side proxying and a component model for a data-dense interface.

The repository contains {{fi(E['repo']['backend_python']['lines'] + E['repo']['backend_main'])}} lines of back-end Python in {{E['repo']['backend_python']['files'] + 1}} files, {{fi(E['repo']['backend_tests']['lines'])}} lines of tests and {{fi(E['repo']['frontend']['lines'])}} lines of TypeScript/TSX in {{E['repo']['frontend']['files']}} files.

# Machine-Learning Methodology

## Target and horizons

For coin *c*, UTC day *t* and horizon *h* ∈ {1, 7} days the target is the simple return from the close of day *t* to the close of day *t* + *h*:

[[EQ:target|<i>R</i>(<i>t</i>, <i>h</i>) = <span class="frac"><span><i>C</i><sub><i>t</i>+<i>h</i></sub></span><span><i>C</i><sub><i>t</i></sub></span></span> − 1]]

The forecast is made at the close of day *t* (00:00 UTC on *t* + 1) using only candles up to and including day *t*. The direction target is 1 if *R*(*t*, *h*) > 0 and 0 otherwise. The implied price shown in the interface is *C*<sub>t</sub>(1 + *R̂*).

## Features

{{NREG}} features are computed per coin (@tab:features). The four Bitcoin-context features are omitted for BTC itself. All rolling statistics use windows ending at day *t*, and a unit test (`test_features_never_use_future_candles`) checks that changing future candles never changes past features.

[[TAB:features|Feature set (`price_models.py`). *C*, *H*, *L* denote close, high and low; windows end at day *t*.]]

{{table_features()}}

## Candidate models

**Regression (return).**
- `zero`: always predicts 0, the no-change or random-walk benchmark [@fpp].
- `hist_mean`: the mean target over the training rows [@ct].
- `ridge`: `RidgeCV` with α chosen from 30 values on a log grid from 10<sup>−1</sup> to 10<sup>4</sup>, after median imputation and standardisation [@hoerl].
- `hgb`: `HistGradientBoostingRegressor` with 150 iterations, learning rate 0.03, maximum depth 3, at least 40 samples per leaf and L2 regularisation 1.0 [@friedman; @ke; @sk_hgb].

**Classification (probability of a rise).**
- `base_rate`: the share of up-moves in the training rows.
- `logit`: L2-regularised logistic regression with C = 0.05.
- `hgb_clf`: the gradient-boosting classifier with the same settings as `hgb`.

All models come from scikit-learn {{PY['scikit-learn']}} [@sklearn] with a fixed random seed ({{E['models']['config']['seed']}}). Neural sequence models were not implemented; the evaluation below gives no evidence that more flexible models would help at these horizons.

## Walk-forward evaluation with embargo

@fig:wf shows the design using the stored BTC 1-day model.
1. After a warm-up of {{E['models']['config']['min_train_days']}} days, predictions are made in blocks of {{RF}} days.
2. Each block is predicted by models trained only on rows whose targets were fully known at the block start *s*, that is, rows with *t* ≤ *s* − *h*. This *h*-day embargo prevents overlapping multi-day labels from leaking [@lopez].
3. Imputation and scaling are fitted inside each refit.
4. Days before the final {{TD}} labelled days form the **validation** segment, which is used to choose the model (lowest RMSE for returns, lowest Brier score for direction, baselines included).
5. The final {{TD}} days form the **test** segment. It is scored by the same procedure but never used for any choice.
6. The selected models are then refitted on all labelled rows and saved.

[[FIG:wf|diagram:walkforward|Walk-forward design for BTC, 1-day horizon. Validation and test ranges are the stored values from the model metadata.]]

## Uncertainty interval

The 80% interval adds the 10th and 90th percentiles of the selected regressor's validation residuals to its point forecast. Its coverage is then measured on the test year (Chapter 14). For live forecasts the interval uses the last 365 out-of-sample residuals.

## Persistence and inference

Each training run gets a version identifier, such as `{{BTC1['version']}}`, derived from the code version, configuration and time. For every coin and horizon the run stores the following and activates the new version only after success:
- a joblib artefact (selected regressor, selected classifier, best ML model, feature names and metadata);
- the metrics and metadata JSON;
- every out-of-sample prediction ({{fi(E['models']['oos_rows']['n'])}} rows for the active version).

Daily inference loads the active artefact, computes features for the newest completed day and appends one row per coin and horizon to `pm_predictions`. That table has a unique key per version, coin, horizon and feature day, so re-running inference never duplicates or retrains anything. When the target day closes, the realised return is written next to the stored forecast.

# Model Evaluation and Experimental Design

## Metrics

For *n* test days with outcomes *y*<sub>i</sub> and forecasts *ŷ*<sub>i</sub>, all in units of return (0.01 = 1%):

[[EQ:mae|MAE = <span class="frac"><span>1</span><span><i>n</i></span></span> Σ<sub><i>i</i></sub> |<i>y</i><sub><i>i</i></sub> − <i>ŷ</i><sub><i>i</i></sub>| ,  RMSE = √( <span class="frac"><span>1</span><span><i>n</i></span></span> Σ<sub><i>i</i></sub> (<i>y</i><sub><i>i</i></sub> − <i>ŷ</i><sub><i>i</i></sub>)<sup>2</sup> )]]

The key comparison is the relative RMSE against the no-change forecast. A value below 0 means the model is more accurate than “no change”:

[[EQ:ratio|ΔRMSE = RMSE<sub>model</sub> / RMSE<sub>no-change</sub> − 1]]

**Directional accuracy** is the share of days on which sign(*ŷ*) = sign(*y*). It is undefined for a constant-zero forecast. For probability forecasts *p*<sub>i</sub> of an up-move, the **Brier score** [@brier] is

[[EQ:brier|BS = <span class="frac"><span>1</span><span><i>n</i></span></span> Σ<sub><i>i</i></sub> (<i>p</i><sub><i>i</i></sub> − 𝟙[<i>y</i><sub><i>i</i></sub> &gt; 0])<sup>2</sup>]]

Mean squared-error differences *d*<sub>i</sub> = *e*<sup>2</sup><sub>ML,i</sub> − *e*<sup>2</sup><sub>0,i</sub> are tested with the Diebold–Mariano statistic, using a Newey–West variance with *h* − 1 lags and the Harvey–Leybourne–Newbold correction [@dm; @nw; @hln]:

[[EQ:dm|DM* = <span class="frac"><span><i>d̄</i></span><span>√(<i>V̂</i>/<i>n</i>)</span></span> · √( (<i>n</i> + 1 − 2<i>h</i> + <i>h</i>(<i>h</i> − 1)/<i>n</i>) / <i>n</i> )]]

The statistic is compared with a Student-*t* distribution with *n* − 1 degrees of freedom (two-sided). A positive value means the ML model had the larger squared errors.

MAPE is deliberately **not** used, because daily returns are often close to zero and percentage errors explode [@hk].

## Experimental setup

| Item | Setting |
| --- | --- |
| Models evaluated | {{MS['n']}} = {{len(COINS)}} coins × 2 horizons, version `{{BTC1['version']}}` (trained {{dt(E['models']['versions'][-1]['created'])}}) |
| Validation segment | expanding walk-forward; {{fi(MS['val_n_range'][0])}}–{{fi(MS['val_n_range'][1])}} days per model (depends on listing date) |
| Test segment | the last {{TD}} labelled days per model, e.g. BTC 1-day {{dt(T0)}} – {{dt(T1)}}; *n* = {{MS['test_n'][0]}} each |
| Baselines | no-change (0%) and historical mean; base rate for direction |
| Leakage controls | *h*-day embargo, fold-internal preprocessing, selection on validation only, causal features (unit-tested) |
| Stored evidence | {{fi(E['models']['oos_rows']['val'])}} validation and {{fi(E['models']['oos_rows']['test'])}} test predictions in `pm_oos` |

## Results

**Model selection.** On validation, the best ML regressor had lower RMSE than “no change” for only **{{MS['best_ml_beats_zero_val']}} of {{MS['n']}}** coin–horizon pairs, and the largest improvement was **{{pct(MS['max_val_gain'], 2)}}**. Selection including the baselines picked a naive baseline in **{{MS['selected_baseline']}}** cases and ridge regression in **{{MS['selected_ridge']}}**, all of them 1-day models for {{", ".join(sorted({r['symbol'] for r in MS['selected_ml_rows']}))}}. Gradient boosting was never selected.

**Test year.** @fig:rmse shows ΔRMSE on the untouched test year. The six selected ridge models were between {{sp(min(r['ratio_test'] for r in MS['selected_ml_rows']) - 1, 2)}} and {{sp(max(r['ratio_test'] for r in MS['selected_ml_rows']) - 1, 2)}} relative to “no change”, so none beat it. Across all 36 pairs the best ML model's ΔRMSE ranged from {{sp(MS['best_ml_ratio_test_min'] - 1, 2)}} to {{sp(MS['best_ml_ratio_test_max'] - 1, 2)}}. The Diebold–Mariano test (@fig:dm) found the best ML model **significantly more accurate than no-change in {{MS['dm_sig_better']}} cases and significantly less accurate in {{MS['dm_sig_worse']}}** (*p* < 0.05).

[[FIG:rmse|chart:fig_rmse_ratio|Test-year RMSE of the best ML model and of the selected model relative to the no-change forecast, per coin and horizon. Bars at 0 mean the selected model *is* the no-change baseline.]]

[[FIG:dm|chart:fig_dm|Diebold–Mariano statistics (HLN-corrected) for the best ML model versus no-change on the test year. Positive values mean the ML model had larger squared errors; red bars are significant at 5%.]]

**Direction.** The base-rate classifier was selected for **{{MS['clf_selected_base_rate']}} of {{MS['n']}}** models, and no selected classifier beat it on the test year. The sign of the best ML regressor's forecast was right on {{pct(MS['dir_acc_min'])}}–{{pct(MS['dir_acc_max'])}} of test days (mean {{pct(MS['dir_acc_mean'])}}). Values near 50% and near the share of up days indicate no reliable directional skill (@fig:direction).

[[FIG:direction|chart:fig_direction|Directional accuracy of the best ML regressor on the test year (bars) compared with the share of up days (ticks).]]

**Uncertainty.** The nominal 80% intervals covered between {{pct(MS['coverage_min'])}} and {{pct(MS['coverage_max'])}} of test outcomes (mean {{pct(MS['coverage_mean'])}}, @fig:coverage80). Most intervals were therefore conservative (too wide) on the calmer test year, and a few were slightly too narrow.

[[FIG:coverage80|chart:fig_interval_coverage|Share of test-year outcomes inside the 80% interval, per coin and horizon. The dashed line marks the nominal 80%.]]

**Example and backtest.** For BTC at the 1-day horizon the best ML model ({{BTC1['best_ml']}}) produced forecasts with a standard deviation of {{pct(S['btc_oos']['pred_std'], 2)}} against realised returns with {{pct(S['btc_oos']['actual_std'], 2)}} (@fig:btcoos). It was effectively forecasting values close to zero.

A research backtest held BTC for the next day only when the forecast exceeded the round-trip cost of {{pct(2 * (E['models']['config']['fee_bps'] + E['models']['config']['slippage_bps']) / 10000, 2)}} (fees {{E['models']['config']['fee_bps']:.0f}} bps and slippage {{E['models']['config']['slippage_bps']:.0f}} bps per side).
- **Validation segment ({{dt(BTV['start'])}} – {{dt(BTV['end'])}}):** the rule returned {{sp(BTV['strategy']['total_return'])}} with {{pct(BTV['strategy']['exposure'])}} market exposure, against {{sp(BTV['buy_and_hold']['total_return'])}} for buy-and-hold. Its Sharpe ratio was {{f"{BTV['strategy']['sharpe']:.2f}"}} against {{f"{BTV['buy_and_hold']['sharpe']:.2f}"}}, and its maximum drawdown {{pct(BTV['strategy']['max_drawdown'])}} against {{pct(BTV['buy_and_hold']['max_drawdown'])}}.
- **Test year:** the forecasts never exceeded the cost threshold, so the rule stayed in cash ({{sp(BT['strategy_total'])}}) while buy-and-hold lost {{pct(-BT['bh_total'])}} (@fig:backtest).

The backtest was recomputed from the stored predictions for this report and matches the stored metrics exactly. Avoiding the loss is a consequence of near-zero forecasts, not evidence of skill.

[[FIG:btcoos|chart:fig_btc_oos|BTC, 1-day horizon, test year: realised next-day returns (bars) and the best ML model's forecasts (line).]]

[[FIG:backtest|chart:fig_btc_backtest|BTC test-year research backtest after costs: model-gated long/cash rule versus buy-and-hold. The rule never entered the market.]]

[[TAB:models|Evaluation of every active model (version `{{BTC1['version']}}`). “vs 0” is ΔRMSE against the no-change forecast; ▲ marks a DM test where the ML model is significantly worse (p < 0.05).]]

{{table_models()}}

## Interpretation and leakage checks

The results are consistent with weak-form efficiency at daily horizons for liquid coins [@fama; @urquhart]. They do not contradict studies reporting higher directional accuracy at other horizons or with other features [@akyildirim; @jaquart], but they show that the features and models used here offer **no reliable edge** over “no change” under strict evaluation.

The platform acts on this result:
- the research signal is shown only if a model beats no-change on validation, is significantly better on the test year, *and* beats buy-and-hold after costs. **No model met these conditions**, so no buy or sell stance is displayed anywhere;
- each forecast card states which model or baseline produced it.

Leakage was guarded against and checked in three ways:
1. **Design:** an embargo, fold-internal preprocessing and causal features.
2. **Tests:** unit tests for target alignment, the embargo and the fact that selection ignores the test period.
3. **Re-verification for this report:** the script `verify_models.py` recomputed every model's test RMSE from the stored out-of-sample predictions (36/36 identical) and confirmed that all {{E['models']['predictions']['n']}} stored live predictions were created after their feature day had closed.

The {{E['models']['predictions']['n']}} stored live predictions have feature day {{dt(E['models']['predictions']['last'])}}. None has reached its target date with a realised outcome yet, so **no live accuracy can be claimed**: the count of stored predictions is not evidence of accuracy.

# Application Features and User Interface

The application was run locally (back end on port 8000, Next.js development server on port 3000). Screenshots were captured on {{GEN_TXT}} at 2× resolution with a fresh browser profile, so no personal data appears.

[[TAB:features_ui|Implemented features and their verification status.]]

| Feature | Route / component | Status | Evidence |
| --- | --- | --- | --- |
| Landing page with live preview, ticker, market overview | `/` | <span class="ok">Verified</span> | browser suite; prices equal API values |
| Market table with search, sort, freshness | `/markets` | <span class="ok">Verified</span> | route checks, screenshot |
| Coin detail: candlesticks, MAs, RSI, MACD, risk, stress replays, forecasts | `/coins/[symbol]` | <span class="ok">Verified</span> | route checks, screenshot |
| Forecasts with ranges, evaluation, history | `/predictions` | <span class="ok">Verified</span> | keyboard read-out test, screenshot |
| Model performance (36 models) | `/models` | <span class="ok">Verified</span> | route checks |
| Data status: provider health, freshness, jobs, coverage | `/status` | <span class="ok">Verified</span> | 30 s refresh measured |
| Sentiment research dashboard and methodology | `/research`, `/methodology` | <span class="ok">Verified</span> | route checks |
| Sign-in modal, login, sign-up, logout, session persistence | modal, `/login`, `/signup` | <span class="ok">Verified</span> | {{E2E_PASS[0]}}/{{E2E_PASS[1]}} end-to-end checks |
| Watchlist and preferences (per user, CSRF-protected) | `/watchlist`, `/account` | <span class="ok">Verified</span> | e2e + isolation test |
| Password reset | `/forgot-password`, `/reset-password` | <span class="part">Partial</span> | works; e-mail needs SMTP (not configured) |
| Ask AI assistant (grounded in site data) | floating panel | <span class="part">Partial</span> | mock-provider streaming verified; no API key |
| Responsive layout, reduced-motion support | all pages | <span class="ok">Verified</span> | 390 px and reduced-motion runs |

[[FIG:home|screen:home.png|Landing page: the ticker with source and age, the hero with a freshness pill, and a live preview built from stored BTC closes and the stored 7-day forecast.]]

[[FIG:markets|screens:markets.png,coin_btc.png|Left: market overview with tracked market cap, breadth and a sortable coin table. Right: coin page for BTC with candlesticks, exchange volume and moving averages.]]

[[FIG:forecastui|screen:predictions_forecast.png|Forecast visual on the predictions page: observed closes (solid) and the model's 7-day forecast with its empirical 80% range (dashed, shaded). The legend names the model that produced it, here a baseline.]]

[[FIG:risk|screen:coin_btc_risk.png|Risk analytics for BTC: realised volatility, maximum and current drawdown, 1-day VaR/CVaR and historical stress replays computed from the stored candles.]]

[[FIG:modelsui|screens:models.png,status.png|Left: model-performance page summarising the latest run. Right: data-status page with provider health from real contacts, cache age, candle coverage and job protection.]]

[[FIG:authui|screens:signin_modal.png,ask_ai.png|Left: first-visit sign-in modal with a “continue as guest” option. Right: Ask AI panel. Without a configured API key it states this and disables input instead of inventing an answer.]]

# Backend APIs and Data Flow

The API is versioned under `/api/v1`. Errors are JSON objects with a `detail` field. Validation errors return 422, and stack traces are never returned. Of the {{len(ENDP)}} endpoints, {{AUTHC.get('public', 0)}} are public reads, {{AUTHC.get('app header', 0)}} require the application header used before a session exists (registration, login, password reset, Ask AI), {{AUTHC.get('session', 0) + AUTHC.get('session + CSRF', 0)}} require a session (state-changing ones also require the CSRF token) and {{AUTHC.get('job token', 0)}} start background jobs and require the job token. @tab:api lists the market-platform endpoints, and Appendix C lists all of them.

[[TAB:api|Market-platform endpoints (from the FastAPI route table, with their rate limits).]]

{{table_endpoints(['/api/v1/market/', '/api/v1/predictions', '/api/v1/price-models', '/api/v1/data-status', '/api/v1/jobs/market', '/api/v1/jobs/train-price', '/api/v1/ready', '/health'])}}

The browser never calls FastAPI directly. The Next.js route `app/api/backend/[...path]` forwards requests server-side together with cookies, the visitor's IP (for rate limiting) and an optional shared secret, and it disables response transformation so that streamed answers are not buffered. Read endpoints refresh cached provider data only when it is older than its TTL, so a page view causes at most one upstream request per TTL. Inference runs only when a newer candle exists than the newest stored prediction.

# Database and Storage Design

The database is a single SQLite file in WAL mode with a busy timeout [@sqlite_wal]. Its schema version is {{E['schema']['schema_version']}}: migrations are additive and run automatically at start-up, and the third one added the provider reachability columns. Of the {{len(E['schema']['tables'])}} tables, @fig:er shows those of the market platform. The research study's tables are listed in Appendix B.

[[FIG:er|diagram:er|Entity-relationship view of the market-platform tables with row counts on {{GEN_TXT}}. Keys are the declared primary keys; account tables use declared foreign keys with cascading deletes.]]

The design separates concerns:
- **Market observations** (`ohlcv_daily`, `exchange_tickers`, `market_snapshots`) are never overwritten by derived values.
- **Model outputs** are versioned. `pm_models` holds one row per version, coin and horizon with its metrics. `pm_oos` holds the out-of-sample predictions behind those metrics, and `pm_predictions` holds the append-only live forecasts.
- **Operational records** (`job_runs`, `provider_status`, `app_state`) support the status page and the scheduler lease.
- **User data** lives in `users`, `sessions`, `watchlist`, `user_preferences` and `password_resets`. Session tokens and reset tokens are stored only as SHA-256 hashes.

Market and model tables relate by value (symbol, version) rather than by declared foreign keys, which keeps ingestion simple. At the time of writing the user tables contained {{E['users']['accounts']}} accounts: every test account created during verification was deleted afterwards.

# Security and Reliability

[[TAB:security|Implemented safeguards (verified in code and tests) and remaining production requirements.]]

| Area | Implemented | Still required for production |
| --- | --- | --- |
| Passwords | scrypt (N = 2<sup>17</sup>, r = 8, p = 1, 16-byte salt) via Python's standard library [@rfc7914; @owasp_pw]; minimum 10 characters | — |
| Sessions | random token in an HttpOnly, SameSite=Lax cookie; only its hash stored; sliding expiry | `COOKIE_SECURE=true` behind HTTPS |
| CSRF | per-session token required on state-changing requests; app header before login [@owasp_csrf] | — |
| Brute force | account locked for 15 min after 5 failures; login limited to 10/min and 60/h per IP | — |
| Job endpoints | fail closed: without a ≥ 32-character `JOB_TOKEN` every request returns 503; missing header 401, wrong token 403; constant-time comparison; one run at a time (409) | store the token in a secret manager |
| Secrets | server-side `.env` only (git-ignored); the frontend proxy keeps the back-end URL and secrets off the browser; AI keys never sent to clients | platform secret store |
| Input validation | Pydantic models, symbol whitelist, date parsing, size limits | — |
| Headers | HSTS, X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy | HTTPS hosting |
| Provider reliability | pooled client, 5 s connect timeout, jittered retries, per-host limit, fallback, stale labels, health probes | monitoring and alerting |
| Data safety | additive migrations; database backed up before schema changes | scheduled backups |

**Reliability evidence.** Provider connectivity was diagnosed with a dedicated script that checks DNS, TCP, TLS (with normal certificate verification) and HTTPS separately (@tab:diag). Two clusters of `ConnectError` failures were recorded, on 24 Oct 21:31 UTC and 25 Oct 06:12 UTC. Both coincided with the laptop resuming from sleep before its network and DNS were available: Windows logged resume events and, in the first case, a DNS-client time-out. In both cases the next refresh succeeded. They were environmental, not code defects. They did, however, reveal that a fallback provider's old failure was being shown as current, which was fixed with reachability probes and health labels.

[[TAB:diag|Provider connectivity on {{GEN_TXT}} (`scripts/diagnose_providers.py`) and the health label computed by the application.]]

{{table_diag()}}

# Implementation Results and Demonstration

## Verification summary

[[TAB:results|Results of the checks executed for this report on {{GEN_TXT}}.]]

| Check | Result |
| --- | --- |
| Back-end test suite (`pytest`, 15 files) | **{{PYTEST}}** |
| Front-end type check, lint, production build | pass, pass, pass ({{re.search(r"Generating static pages using \d+ workers \((\d+/\d+)\)", FRONT).group(1)}} static routes generated) |
| Browser suite: ticker, scroll, Ask AI, keyboard, reduced motion, mobile | {{R3_PASS[0]}}/{{R3_PASS[1]}} checks passed |
| Browser suite: sign-in modal, real sign-up/login, CSRF, watchlist isolation, logout | {{E2E_PASS[0]}}/{{E2E_PASS[1]}} checks passed (test account deleted) |
| Route checks: 11 routes, no blocked controls, no overflow, no console errors | {{ROUTES_PASS}}/11 routes passed |
| Candle audit (read-only) | {{fi(AUD['rows'])}} rows; 0 duplicates, 0 invalid, 0 gaps; newest BTC candle identical to Binance |
| Model verification | 36/36 artefacts load; 36/36 test RMSEs recomputed; 36/36 forecasts reproduced; 0 issues |
| Provider diagnostics | all three providers HTTP 200 with TLS verified |

[[TAB:tests|Back-end tests by file.]]

{{table_tests()}}

## Job history and scheduler

The database recorded **{{JOBS['total']}}** job runs (@tab:jobs), with no run left in the “running” state. All failures are the provider outages explained in Chapter 18. **No run was triggered by the scheduler:** every run came from the command line or from the API (page-view refreshes and the protected job endpoint). The scheduler is implemented and tested but disabled (`SCHEDULER_ENABLED=false`), and no operating-system task was configured. As a result the newest candle ({{dt(LAST)}}) lagged the newest completed day ({{dt(LCD)}}) when this report was generated. The status page shows this as **Not scheduled** and **1 day behind**.

[[TAB:jobs|Recorded job runs by type, outcome and trigger.]]

{{table_jobs()}}

## Research module result

[[TAB:research|Sentiment study (static sample data, run `{{RES['run']['run_id']}}`): selected model and test RMSE, no-change versus the best sentiment model.]]

{{table_research()}}

The study scored {{fi(RES['scores'])}} headlines and posts ({{fi(RES['texts'][0]['n'])}} news items from {{dt(RES['texts'][0]['first'])}} to {{dt(RES['texts'][0]['last'])}} and {{fi(RES['texts'][1]['n'])}} social posts) and aggregated them into {{fi(RES['daily_sentiment']['n'])}} asset-days. In every case the no-change baseline was selected over the sentiment-augmented models. This agrees with the price-model results.

# Challenges and Solutions

[[TAB:challenges|Engineering problems encountered, their verified root causes and the fixes made.]]

| Challenge | Root cause | Solution | Verified |
| --- | --- | --- | --- |
| Empty database and stale sample data at the start | pipeline never run; bundled data ended 2 Dec 2025 | resumable backfill from Binance since listing; on-demand ticker and snapshot refresh | 48,761 candles, audit clean |
| Limited history from free APIs | CoinGecko public history limited; Binance returns 1,000 candles per request | paginated Binance klines; CoinGecko only for current snapshots | coverage since listing |
| Overlapping multi-day labels could leak | 7-day targets overlap the next block | *h*-day embargo, fold-internal preprocessing | unit tests; 36/36 recomputation |
| “Encountered two children with the same key” (28 dev-overlay errors) | weekly chart labels without a year used as React keys | ISO-date keys, year-aware labels | 0 console errors on all presets |
| Provider `ConnectError`s | laptop resumed from sleep before DNS/network were back | pooled client, jittered retries, health probes, honest labels | diagnostics: all HTTP 200 |
| Fallback provider shown as failed for hours | its last result was never superseded | reachability probes stored separately; health labels | status shows reason |
| Job endpoints open when `JOB_TOKEN` unset | check failed open | fail closed (503/401/403), atomic job lock (409) | live and unit tests |
| Prediction job over-counted inserts | counted computed, not written, rows | count rows actually inserted | unit test |
| Scheduler not running | disabled by default; no OS task | status page reports “Not scheduled”; setup documented | still open |
| Ask AI showed “not configured” | no `backend/.env` and no API key | live `.env` reload, current provider settings, tested error mapping | mock and fake-key tests; real key pending |

# Limitations

- **Predictive power.** On the test year no model beat the no-change forecast. Different features (order-book, on-chain, sentiment at higher frequency), horizons or assets might behave differently, but this was not shown here.
- **Single test year.** Each model's test segment is one year (365 days), which may not represent other market regimes. Validation spans several years but was used for selection.
- **Daily granularity only.** Intraday dynamics and intraday freshness of forecasts are out of scope.
- **Extreme wicks.** {{S['wicks']['n']}} valid candles with lows below half the close (listing days, crashes) are kept unfiltered and affect range-based features on those days.
- **Exchange-specific data.** Candles are Binance USDT pairs. USDT is not exactly USD, and prices on other venues differ slightly. The market capitalisation is CoinGecko's reported aggregate and is not audited.
- **Provider dependence.** Outages, regional blocks (Binance returns HTTP 451 in some regions) or rate limits stop new data. The system then labels data stale but cannot replace it.
- **Operations.** No scheduler was active during evaluation, so candles lag by up to a day unless refreshed manually. SQLite and a single process limit horizontal scaling.
- **Unverified features.** Ask AI has not answered with a real provider, password-reset e-mail is not configured, and the application has not been deployed or tested by external users. Screen-reader and cross-browser (Safari, Firefox) testing were not performed.
- **Live track record.** Stored live forecasts have not yet reached their target dates, so live accuracy is not yet measurable.

# Future Scope

The following are proposals, not implemented features:

1. **Operational automation.** Enable the in-process scheduler or an external cron job, add alerting on stale candles and failing providers, and move to PostgreSQL for multi-instance deployment.
2. **Evaluation.** Add multiple rolling test windows and regime-specific test reports, publish the live track record once targets mature, and add calibration plots for direction probabilities.
3. **Uncertainty.** Use conformal or quantile-regression intervals with adaptive width, and evaluate interval sharpness alongside coverage.
4. **Data.** Add hourly candles, order-book depth, funding rates and on-chain metrics, and cross-check prices across exchanges.
5. **Product.** Portfolio analytics and alerts on watchlist coins; a deployed instance with HTTPS, SMTP and a configured AI provider, with grounded answers verified against stored data.
6. **Research.** Re-test sentiment with live news at daily and intraday frequency under the same walk-forward protocol.

# Conclusion

CryptoSentinel delivers a working, tested platform that collects, validates and stores {{fi(AUD['rows'])}} daily candles for {{len(COINS)}} cryptocurrencies with full provenance. It presents prices, indicators and risk measures with explicit freshness, and it trains and evaluates return-forecasting models under a leakage-controlled walk-forward protocol with naive baselines and significance tests.

The central experimental result is negative and was verified repeatedly: over a full untouched test year, no machine-learning model forecast 1-day or 7-day returns more accurately than “no change”, and no direction model beat the base rate. Rather than hiding this, the application shows it, selects baselines when they win, and withholds trading signals.

The remaining work is operational (scheduling, deployment, e-mail and an AI provider key) and experimental (a longer live track record and richer data). The codebase, data audit and evaluation scripts make each of these next steps verifiable in the same way as the results reported here.

# !References

[[REFERENCES]]

# !Appendices

## Appendix A — Configuration variables (names only)

Values are deliberately omitted. Secrets are stored only in `backend/.env`, which is excluded from version control.

**Backend (`backend/.env.example`):** {{", ".join(f"`{n}`" for n in E['env_variable_names']['backend/.env.example'])}}.

**Frontend (`frontend/.env.example`):** {{", ".join(f"`{n}`" for n in E['env_variable_names']['frontend/.env.example'])}}.

## Appendix B — Database tables

[[TAB:alltables|All tables with row counts on {{GEN_TXT}}.]]

{{mdtable(["Table", "Rows", "Primary key", "Purpose"], [[f"`{t}`", fi(v["rows"]), ", ".join(c["name"] for c in sorted(v["columns"], key=lambda c: c["pk"]) if c["pk"]) or "–", {"ohlcv_daily": "daily candles", "exchange_tickers": "24 h tickers", "market_snapshots": "CoinGecko snapshots", "pm_models": "model versions and metrics", "pm_oos": "walk-forward predictions", "pm_predictions": "live forecasts", "job_runs": "job history", "provider_status": "provider health", "app_state": "key-value state, scheduler lease", "schema_version": "migrations", "users": "accounts", "sessions": "sessions (hashed)", "watchlist": "user watchlists", "user_preferences": "user settings", "password_resets": "reset tokens (hashed)", "assets": "study assets", "market_prices": "study prices (Coin Metrics)", "text_records": "study texts", "text_assets": "text–asset tags", "sentiment_scores": "text sentiment", "daily_sentiment": "daily aggregates", "feature_snapshots": "study features", "forecasts": "study forecasts", "backtest_predictions": "study walk-forward", "model_runs": "study runs", "model_evaluations": "study evaluations", "sentiment_engine_evaluations": "engine selection", "ingestion_log": "study ingestion"}.get(t, "")] for t, v in E["schema"]["tables"].items()], ["l", "r", "l", "l"])}}

## Appendix C — Complete API inventory

[[TAB:allapi|All {{len(ENDP)}} endpoints with access level and rate limits.]]

{{mdtable(["Method", "Path", "Access", "Rate limit"], [[", ".join(ep["methods"]), f"`{ep['path']}`", ep["auth"], "; ".join(ep["rate_limit"]).replace(" per 1 ", "/") or "–"] for ep in ENDP])}}

## Appendix D — Glossary

| Term | Meaning |
| --- | --- |
| Candle (OHLCV) | open, high, low, close and volume of one period (here one UTC day) |
| Quote volume | value traded, in the quote currency of the pair (USDT) |
| Walk-forward | evaluation that repeatedly trains on the past and predicts the next block |
| Embargo | gap between training labels and the prediction block so labels cannot overlap |
| No-change forecast | predicts a 0% return; the random-walk benchmark |
| Diebold–Mariano test | test of equal forecast accuracy between two forecast series |
| Brier score | mean squared error of probability forecasts |
| VaR / CVaR | loss exceeded on a given share of days / average loss beyond it |
| Freshness label | live, cached, stale or missing, computed from the stored fetch time |
| Artefact | saved, versioned trained model file |

## Appendix E — Reproducibility

```
cd backend
python -m pytest -q tests                       # {{PYTEST_N}} tests
python scripts/pipeline.py backfill             # resumable candle backfill (idempotent)
python scripts/pipeline.py daily-refresh        # new candles → snapshot → predictions
python scripts/pipeline.py train-price-models   # walk-forward evaluation + new version
python scripts/audit_candles.py --live          # read-only candle audit
python scripts/verify_models.py                 # artefacts, metrics, inference, predictions
python scripts/diagnose_providers.py            # DNS / TCP / TLS / HTTPS per provider
uvicorn main:app --port 8000                    # API
cd ../frontend && npm run dev                   # web app on :3000

# This report
python ../reports/tools/collect_evidence.py     # from backend/: evidence.json (read-only)
cd ..                                           # project root
C:\anaconda3\python.exe reports/tools/make_charts.py   # charts + chart_stats.json
bash reports/tools/build_all.sh                 # two-pass HTML → PDF with verified TOC
```
