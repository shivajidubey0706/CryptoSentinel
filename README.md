# CryptoSentinel

**Cryptocurrency market data you can verify, and forecasts that show their track record.**

CryptoSentinel is a full-stack crypto analytics platform:

- **Real market data** for 18 coins: completed daily candles from Binance back to each pair's listing (Coinbase as fallback), live 24 h exchange tickers with trade counts, and CoinGecko market cap, supply and market-wide volume. Every value carries its provider, timestamp and a live / cached / stale label. Nothing is synthesised.
- **Charts, indicators and risk**: candlesticks with exchange volume, SMA/EMA, RSI, MACD, realised volatility, drawdowns, historical VaR/CVaR, beta to BTC and stress scenarios.
- **Price models** for 1-day and 7-day returns, evaluated by walk-forward validation against naive baselines on a held-out test year, with versioned artefacts, stored predictions and their realised outcomes.
- **Accounts**: sign-up / sign-in with scrypt-hashed passwords, server-side sessions, CSRF protection, a saved watchlist and preferences.
- **Ask AI**: a chat assistant (Anthropic, default `claude-opus-5-5`, or any OpenAI-compatible API; key kept on the server) that answers from this site's verified data and says when data is missing. Optional: paste a key into `backend/.env` (picked up without a restart); without one the panel says it is not configured.
- **A sentiment research study** (the project's original question): does aggregated daily news sentiment help predict 1–3 day BTC, ETH and SOL returns? It uses current exchange candles and real headlines, each shown with its publisher, time and link.

> **Research and education tool, not investment advice.** On the latest run, none of the 36 coin × horizon price models was significantly more accurate than predicting "no change", and the site says so on every forecast. See [docs/ML_METHODOLOGY.md](docs/ML_METHODOLOGY.md).

---

## 1. Quick start (Windows PowerShell; macOS/Linux in brackets)

Requirements: Python 3.12+ (tested on 3.14.8), Node.js 20.9+ (tested on 24.19). No API keys.

```powershell
# Backend
cd backend
py -m venv .venv                       # [python3 -m venv .venv]
.venv\Scripts\Activate.ps1             # [source .venv/bin/activate]
pip install -r requirements.txt
copy .env.example .env                 # optional; defaults work   [cp .env.example .env]
python scripts/pipeline.py backfill            # real daily candles for 18 coins (~1 min)
python scripts/pipeline.py refresh-quotes      # live tickers + CoinGecko snapshot
python scripts/pipeline.py train-price-models  # walk-forward evaluation + artefacts (~20 min)
python scripts/pipeline.py all                 # optional: sentiment research study (~8 min)
uvicorn main:app --port 8000

# Frontend (second terminal)
cd frontend
npm ci
npm run dev                            # http://localhost:3000
```

API docs: http://localhost:8000/docs. Production build of the frontend: `npm run build && npm start`.

## 2. Pages

| Page | What it shows |
| --- | --- |
| `/` | Product introduction, live prices of the top coins, model results computed from the API |
| `/markets` | Searchable, sortable table: price, 24 h / 7 d change, market cap, market-wide volume, Binance trade count, freshness |
| `/coins/{symbol}` | Candles with range selector and moving averages, RSI/MACD, descriptive summary, risk analytics, stress scenarios, forecasts, data quality |
| `/predictions` | Forecasts for every coin, with intervals, P(up), evaluation vs baselines, out-of-sample chart, stored predictions vs outcomes, evidence-gated research signal |
| `/models` | Validation and test metrics for all 36 models, regimes, cost-aware backtest, training configuration |
| `/watchlist`, `/account` | Saved coins; preferences, password change, account deletion (sign-in required) |
| `/login`, `/signup`, `/forgot-password`, `/reset-password` | Authentication |
| `/status` | Provider health, data freshness, job history, candle coverage, model versions; sentiment pipeline status |
| `/research`, `/methodology` | Sentiment study dashboard and write-up |
| `/help`, `/risk` | Methodology for the platform, risk disclosure |

## 3. Architecture

```
frontend (Next.js 16, React 19, Tailwind 4, lightweight-charts, SWR)
  app/…                     pages listed above; /api/backend/* = server-side proxy to FastAPI
  components/market         markets table, coin page, data status, shared badges/animations
  components/predictions    forecast cards, predictions dashboard
  components/models         model performance page
  components/auth, account  sign-in/up/reset, watchlist, preferences
  lib/session.tsx           signed-in state + CSRF token; lib/market.ts response types

backend (FastAPI, SQLite, pandas, scikit-learn)
  main.py                   app, CORS, rate limits, sentiment-study routes
  app/coins.py              coin registry (identifiers verified against each provider)
  app/deps.py               client IP behind the proxy, limiter, session/CSRF/job-token dependencies
  app/routers/              market · predictions · account · system
  app/services/providers.py Binance / Coinbase / CoinGecko clients + validating normalisers
  app/services/market_store.py  ingestion, resumable backfill, fallback, freshness, read models
  app/services/indicators.py    indicators, risk measures, descriptive summary
  app/services/price_models.py  features, walk-forward evaluation, artefacts, inference
  app/services/auth.py      scrypt hashing, sessions, lockout, password reset
  app/services/scheduler.py daily refresh, weekly training, optional in-process scheduler with a lease
  app/services/jobs.py      job-run history and provider health
  app/services/(sentiment study modules: market_data, news_ingestion, sentiment, aggregation, features, forecasting, evaluation, pipeline)
  scripts/pipeline.py       CLI for everything
  app/routers/assistant.py  Ask AI: grounding context, validation, streaming
  app/services/assistant.py Ask AI provider client (Anthropic / OpenAI-compatible)
  tests/                    pytest suite
  scripts/diagnose_providers.py, audit_candles.py, verify_models.py   read-only diagnostics
docs/                       see section 7
```

Data flow: providers → validation → SQLite (`ohlcv_daily`, `exchange_tickers`, `market_snapshots`) → indicators / features → walk-forward evaluation → versioned model files + `pm_models` → daily inference → `pm_predictions` → realised returns. Pages only read; nothing trains on a request.

## 4. Commands

```bash
python scripts/pipeline.py backfill [--coins BTC,ETH]   # resumable candle backfill / update
python scripts/pipeline.py refresh-quotes               # tickers + market snapshot
python scripts/pipeline.py daily-refresh                # candles → snapshot → predictions (schedule daily)
python scripts/pipeline.py train-price-models [--coins] # retrain + evaluate + activate new version
python scripts/pipeline.py predict                      # predictions from active models only
python scripts/pipeline.py scheduler                    # long-running worker
python scripts/pipeline.py export-seed                  # save candles + models to seed/ for hosts without a disk
python scripts/pipeline.py data-status                  # JSON status report
# sentiment study: all | init-db | load-sample | refresh-live | backfill-news | score | train | import-text | import-prices | status
```

Scheduling options (in-process scheduler, cron, Windows Task Scheduler, GitHub Actions) are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md#5-scheduling). The current price refreshes about every minute; daily aggregates and predictions once per UTC day; retraining weekly.

## 5. Configuration

No key is required for the core site. Ask AI needs `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` (+ `AI_MODEL`) in `backend/.env`. What each platform needs is in [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md); every setting is in `backend/.env.example` and `frontend/.env.example`. Secrets belong only in `backend/.env` (git-ignored). Before going public set `JOB_TOKEN`, `COOKIE_SECURE=true`, `CORS_ORIGINS`, `PUBLIC_SITE_URL` and `PROXY_SHARED_SECRET`.

## 6. Tests

```bash
cd backend && python -m pytest -q tests         # PostgreSQL tests need TEST_DATABASE_URL
cd frontend && npm run typecheck && npm run lint && npm test && npm run build
cd frontend && npm run test:e2e                 # browser journeys; needs a running test site
```

See [docs/TESTING.md](docs/TESTING.md).

Backend tests cover provider parsing and validation, idempotent storage, resumable backfill and provider fallback, failing providers (reported, nothing invented), stale-data labelling, indicator causality, feature leakage, target alignment, the walk-forward embargo, selection that ignores the test period, model persistence and inference, honest skipping of short histories, backtest cost accounting, the signal's evidence rule, auth (hashing, cookies, CSRF, lockout, generic errors, reset tokens, account deletion), per-user watchlist isolation, preferences validation, proxy IP handling, job-token protection, scheduler idempotency and leasing, plus the original sentiment-study tests. All provider responses in tests are mocks; the application itself only uses real providers.

## 7. Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — request flow, accounts and watchlists, Ask AI, browser protection
- [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) — variables per platform
- [docs/DATABASE_MIGRATION.md](docs/DATABASE_MIGRATION.md) — move to PostgreSQL (Neon)
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — status labels, hosting limits, backup, rollback, known limitations
- [docs/PRODUCTION_READINESS_AUDIT.md](docs/PRODUCTION_READINESS_AUDIT.md) — what was verified, what is blocked
- [docs/TESTING.md](docs/TESTING.md) — all test commands and what they cover
- [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) — providers, limits, what each number means, ingestion pipeline, coverage
- [docs/ML_METHODOLOGY.md](docs/ML_METHODOLOGY.md) — target, features, validation design, full results table
- [docs/API.md](docs/API.md) — endpoints
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — production setup, scheduling, monitoring, checklist
- [PROJECT_AUDIT.md](PROJECT_AUDIT.md) — state of the project before this work
- [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md) — what changed, verification results, open items
- [docs/BUG_FIX_REPORT.md](docs/BUG_FIX_REPORT.md) — dev-overlay issues: root causes and fixes
- [docs/UI_ENHANCEMENT_REPORT.md](docs/UI_ENHANCEMENT_REPORT.md) — theme, ticker, backdrops, scroll experience, status page, Ask AI fix
- [docs/PROVIDER_CONNECTIVITY_REPORT.md](docs/PROVIDER_CONNECTIVITY_REPORT.md) — provider errors: diagnosis, reliability fixes, diagnostics

---

## 8. Sentiment research study

> Does aggregated daily sentiment from news headlines and social media help predict cryptocurrency returns over the next 1–3 days **after accounting for volatility and momentum**, and is its predictive value stable across market regimes?

The study combines a fixed historical headline dataset (to 2 Dec 2025) with headlines collected since then, and uses the same daily exchange candles as the rest of the site. Nothing is generated. The page labels prices, news and forecasts separately:

| Label | Meaning |
| --- | --- |
| LIVE | Newest completed UTC day; for news, a source confirmed it within 6 hours |
| CACHED | Recent, but not confirmed within that time |
| STALE | Older than that |
| HISTORICAL | More than 30 days old |
| UNAVAILABLE | Nothing stored |

| Data | Source | Licence |
| --- | --- | --- |
| BTC, ETH, SOL daily candles, updated daily | Binance (USDT pairs); fallback Coinbase, then CoinGecko | Provider terms |
| Headlines since 3 Dec 2025 | Publisher RSS feeds and the [GDELT](https://www.gdeltproject.org/) news archive, no key needed; optional CryptoPanic and Reddit APIs | Provider terms; only headline, publisher, time and link are stored |
| BTC, ETH daily price 2020 – 2 Dec 2025, used only for days without an exchange candle (`data/sample/prices_daily_coinmetrics.csv`) | [Coin Metrics Community Data](https://github.com/coinmetrics/data) | CC BY-NC 4.0: non-commercial use with attribution |
| 42,474 BTC/ETH-tagged headlines and posts (`data/sample/news_cryptopanic_btc_eth.csv.gz`) | [CryptoPanic news dataset](https://github.com/soheilrahsaz/cryptoNewsDataset) by Soheil Rahsaz | CC0 |

`DATA_MODE=live` is the default. `DATA_MODE=sample` switches all fetching for the study off.

### Methodology summary

**Daily convention.** All timestamps are UTC. Day *d* is 00:00–24:00 UTC; the close of *d* is the price at the end of that window. CoinGecko's 00:00 point is mapped to the previous day's close and Binance candles to their opening day. The running day is never stored. Missing price days stay `NaN` on a full calendar index, so a gap never becomes a fake return.

**Text cleaning.** HTML/URL removal and Unicode normalisation; exact duplicates (normalised headline) kept once; texts under 4 words, non-English text and obvious promotions are excluded but kept on record. Bot templates (posts identical except for numbers) are excluded after their third appearance, counting only earlier posts. Asset links come from the source's coin tags, otherwise whole-word keywords in the headline. Newer headlines are scored on the headline only, like the historical ones.

**Sentiment engines and selection.** CryptoPanic readers vote on headlines. A headline is labelled positive if it has at least 2 positive votes and twice as many positive as negative votes, and negative the other way round. The vote-trained TF-IDF + logistic regression model is trained only on headlines up to 31 Dec 2021, before the study window. All engines are scored on labelled headlines from the validation period (2022-01-01 to 2024-06-30), and `auto` picks the highest ROC-AUC. On the bundled data that is **VADER + crypto lexicon** (validation AUC 0.698, vs 0.680 for the vote classifier and 0.664 for plain VADER). Test-period agreement is reported, not used.

**Daily index.** `S(a, d) = Σ wᵢ sᵢ / Σ wᵢ` with equal weights, plus counts, shares, standard deviation, and news/social means. A day with no text has `S = NULL` and count 0. It is never treated as neutral. Days for which the archive returned fewer than 5 headlines of any topic count as *not collected* and have no row at all.

**Targets.** `R(t, h) = P(t+h) / P(t) − 1` for h = 1 and 3. Rows with incomplete windows are dropped.

**Features.** Market (10): today's and two lagged log returns, 5- and 20-day momentum, 7- and 30-day volatility and their ratio, volume vs its 7-day mean, gap to the 20-day average. Sentiment (9): S(t), S(t−1), 3- and 7-day means, S minus its 30-day mean, positive and negative shares, log text count and its spike vs the 30-day mean. All use data up to the close of *t*. Imputation (training medians + missing flags) and scaling happen inside each model pipeline, fitted on that refit's training rows only.

**Walk-forward.** The study window starts 2022-01-01, and the first 365 days are training-only. The window expands with a refit every 30 days. For a block starting at day *s*, training rows satisfy *t + h ≤ s*; this embargo stops overlapping 3-day targets leaking. Predictions up to 2024-06-30 form the **validation** period and select the primary model: the best baseline, unless a trained model is significantly more accurate (Diebold–Mariano, p < 0.05). Validation rows whose target reaches past that date are dropped. Later predictions form the **test** period.

**Ablation.** Each model runs with market features and with market + sentiment features. Diebold–Mariano tests on squared errors use Newey–West variance and the Harvey–Leybourne–Newbold correction. They are run per period and per volatility regime. A day is *high volatility* if its 30-day volatility exceeds the median of all earlier days.

**Granger.** OLS of r(t+1) on own lags, 7-day volatility and sentiment lags (and the reverse: sentiment on its own lags and return lags), with HAC standard errors and a Wald test. Lags are 1, 2 and 3; there are also regime-restricted tests. These show incremental predictive information, not causation.

**Uncertainty.** The primary forecast's 80% range is the 10th–90th percentile of its last 365 out-of-sample errors. It is empirical, not a guarantee, and labelled as such.

### Results with current data (18 Dec 2026, `run-20261218T091736Z-797d25`)

BTC, ETH and SOL from 2022-01-01 to 2026-12-17; validation Jan 2023 – Jun 2024 (544–546 days), test Jul 2024 – Dec 2026 (897–899 days). Test RMSE of returns:

| Coin, horizon | Predict no change | Best trained model | Model ÷ no change | p-value | Sentiment vs market only (ridge / boosting, p) |
| --- | --- | --- | --- | --- | --- |
| BTC 1d | 0.02456 | 0.02458 (ridge, market) | 1.0012 | 0.32 | 0.17 / 0.84 |
| BTC 3d | 0.04280 | 0.04293 (ridge, market) | 1.0030 | 0.29 | 0.53 / 0.24 |
| ETH 1d | 0.03587 | 0.03591 (ridge, market) | 1.0009 | 0.11 | 0.22 / 0.39 |
| ETH 3d | 0.06233 | 0.06258 (ridge, sentiment) | 1.0039 | 0.04 (worse) | 0.21 / 0.44 |
| SOL 1d | 0.04014 | 0.04017 (ridge, sentiment) | 1.0009 | 0.58 | 0.71 / 0.88 |
| SOL 3d | 0.06784 | 0.06810 (ridge, market) | 1.0038 | 0.22 | 0.94 / 0.23 |

- **No trained model beat "no change"** for any coin or horizon, so the published forecast is "no change" with its empirical error range.
- **Adding sentiment did not significantly help in any of the 12 test comparisons.** More complex models (LSTM, Transformer, XGBoost) are not justified by this evidence and were not added.
- **Headline coverage has a gap.** The GDELT archive supplied 19 Apr – 13 May and 3 Jun – 17 Dec 2026, thinly from mid-August. It refused the requests for 3 Dec 2025 – 18 Apr 2026 and 14 May – 2 Jun 2026; those days are shown as not collected. The weekly job keeps asking for them.

### Earlier reference run on the historical dataset only (13 Oct 2026)

The run uses BTC and ETH from 2022-01-01 to 2025-12-02. There are about 1,066 out-of-sample days per asset and horizon (validation Jan 2023 – Jun 2024, test Jul 2024 – Nov 2025), and sentiment is present on 98–99% of days.

- **No model beat the zero-return baseline** on validation RMSE for either asset or horizon, so the dashboard's primary forecast is "no change", together with its empirical error range. The other models' forecasts are shown next to it.
- **Adding sentiment did not significantly change accuracy.** All 16 Diebold–Mariano comparisons (2 assets × 2 horizons × Ridge/boosting × validation/test) have p > 0.05. The closest are BTC 3-day Ridge on validation (p ≈ 0.07, sentiment *worse*) and ETH 3-day Ridge on test (p ≈ 0.08, sentiment *better*). Splitting by volatility regime doesn't change this.
- **Granger:** sentiment does not predict next-day returns (BTC p = 0.50, ETH p = 0.48 at lag 1), but past returns strongly predict next-day sentiment (F = 47 for BTC and 34 for ETH, p < 0.001). Mood follows the market more than it leads it.

These conclusions are produced fresh by every run and appear on the Methodology page, generated from the stored numbers. If you change the data, dates or engine, the page updates with them.

### API endpoints (sentiment study)

All under `/api/v1`. Errors are `{"detail": "..."}` with 404 for unknown assets or missing data, 422 for invalid input, 409 for a busy or disabled job, and 429 for rate limits.

| Method & path | Purpose |
| --- | --- |
| `GET /health` | Liveness |
| `GET /research/status` | Live / cached / stale / historical label per coin for prices, news and forecasts, with sources and times |
| `GET /research/{symbol}/news?limit` | Latest real headlines with publisher, time, link and score |
| `GET /status` | Data mode, coverage, source health, engine, latest run, job state |
| `GET /assets` | Supported assets with latest close, 1-day change, coverage |
| `GET /market/{symbol}?start&end` | Daily OHLCV, market cap, daily return, source |
| `GET /market/quotes/live` | CoinGecko spot quotes (live mode only) |
| `GET /sentiment/{symbol}/daily?start&end` | Daily index, shares, counts, joined with returns; correlations |
| `GET /sentiment/{symbol}/sources?start&end` | Counts and mean score by source type and domain |
| `GET /sentiment/{symbol}/records?day` | Individual scored texts for one UTC day |
| `POST /sentiment/analyze` | Score your own text (`{"text": "...", "engine": optional}`) |
| `GET /sentiment/engines` | Engine evaluation and selection |
| `GET /forecasts/{symbol}/latest` | 1- and 3-day forecasts for every candidate, primary flagged, intervals, contributions |
| `GET /forecasts/{symbol}/history?horizon` | Stored primary forecasts with realised returns |
| `GET /backtest/{symbol}?horizon&models` | Walk-forward out-of-sample predictions |
| `GET /models/performance?symbol&horizon` | Metrics, ablation, regimes, Granger, configuration |
| `GET /models/runs` | Model run history |
| `POST /jobs/refresh` | Live fetch → score → aggregate → realise (live mode) |
| `POST /jobs/train` | Score → aggregate → train → forecast → realise |
| `GET /jobs/status` | Job state |

Every forecast row stores asset, creation time, horizon, model, run id (the model version), feature cutoff date, target date, reference price, predicted return, interval and, once the target day closes, the realised return. Forecasts are never overwritten.

### Known limitations of the study

- The bundled text is mostly English news headlines. Only about 600 social posts are tagged BTC or ETH (150 and 470), so social sentiment is thin.
- Lexicon and small supervised engines agree only moderately with human votes (ROC-AUC around 0.6–0.7), and the votes skew positive.
- About three years of daily data per asset is short for detecting small effects, and many comparisons are reported, so read p-values with care.
- The headline sources change on 3 Dec 2025, so counts and tone before and after are not strictly comparable. SOL is under-covered before that date, because the dataset was collected for BTC and ETH.
- GDELT is free but refuses many requests and has gaps. Days it cannot supply stay empty; missing sentiment is imputed inside the models and flagged. Its times are when an article was first seen, not always when it was published.
- The engine gives a score from −1 to +1, not a probability, so no confidence is shown.
- FinBERT support is implemented but optional, and wasn't run in the reference environment.
- The CryptoPanic and Reddit adapters have never been run against the real services (no keys). Binance, CoinGecko, RSS and GDELT have.
