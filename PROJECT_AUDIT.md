# CryptoSentinel — Project audit

> **Update, 17 Dec 2026.** Production was audited. Architecture: browser → Vercel (Next.js, root directory `frontend`) → same-origin proxy `/api/backend/*` → FastAPI on Render → SQLite and model files. The architecture is sound. The Render instance has **no persistent disk**, which emptied the predictions and deletes accounts, and the scheduled refresh has never succeeded because a GitHub secret is missing. See [docs/BUG_FIX_REPORT.md](docs/BUG_FIX_REPORT.md) for problems and fixes, and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (section 0) for what needs your action. The audit below is from October 2026.

Audit date: 24 Oct 2026 (UTC). Everything below was checked by running code, commands or HTTP requests on this machine unless marked otherwise. Command output quoted here is real output from this session.

## 0. Environment found

| Item | Found |
| --- | --- |
| Project root | `C:\Users\shiva\Desktop\CryptoSentinel` (**not a git repository**; there is no version history or rollback point) |
| Frontend | Next.js **16.2.6** (App Router, Turbopack), React 19.2.4, TypeScript, Tailwind 4, `lightweight-charts` 5.2, SWR. Scripts: `dev` (port 3000), `build`, `start`, `lint`, `typecheck`. |
| Backend | FastAPI + Uvicorn, `slowapi` rate limits, SQLite (`backend/data/cryptosentinel.db`), pandas / scikit-learn / statsmodels / vaderSentiment. Entry: `backend/main.py`. CLI: `backend/scripts/pipeline.py`. |
| Python | Only **Python 3.14.8** installed (the code and CI target 3.12; `.python-version` says 3.12.0). All dependencies installed and tests passed on 3.14. |
| Node | v24.19.0, npm 11.17.0 |
| Already running | `python -m uvicorn main:app --reload` (global Python, PID 9940) on :8000 and `next dev` (PID 25480) on :3000, both from this project. My own start attempts failed with `EADDRINUSE` / `WinError 10048`; I did not stop the user's processes and verify on ports 8001/3001 instead. |

## 1. Current architecture

```
Browser → Next.js (frontend, :3000) → /api/backend/* route handler (server-side proxy) → FastAPI (:8000) /api/v1/*
                                                                                          │
               SQLite: market_prices, text_records, sentiment_scores, daily_sentiment, model_runs,
                       model_evaluations, backtest_predictions, forecasts, ingestion_log, app_state
```

The app is a **research dashboard** for one question: *does aggregated daily news/social sentiment predict 1–3 day BTC/ETH returns beyond momentum and volatility?* It was derived from an earlier stock app ("Bullseye"); stock features, Supabase auth, LLM chat and e-mail alerts were removed.

- `app/services/market_data.py` — bundled Coin Metrics CSV; CoinGecko `market_chart` (365 days, close only) and Binance klines (1,000 days) in live mode.
- `news_ingestion.py`, `text_processing.py`, `sentiment.py`, `aggregation.py` — headline ingestion, cleaning, four sentiment engines, daily index.
- `features.py`, `forecasting.py`, `evaluation.py` — walk-forward return forecasting with ablation (market vs market+sentiment), Diebold–Mariano, Granger.
- `pipeline.py` — orchestration with a process lock; background jobs from the API.

## 2. What works (verified)

| Check | Result |
| --- | --- |
| `pytest -q tests` (fresh venv, Python 3.14) | **27 passed**, 7 deprecation warnings, 62 s |
| `npm run typecheck` | passes (exit 0) |
| `npm run lint` | passes, no findings |
| `npm run build` | passes; 10 routes |
| `GET :8000/health` | `{"status":"ok","version":"1.0.0","data_mode":"sample"}` |
| `GET :8000/docs` | HTTP 200 |
| `GET :3000/` | HTTP 200 |
| Frontend → backend proxy (`/api/backend/assets`) | works, returns JSON from the backend |
| Provider reachability from this machine | CoinGecko `/ping` 200, Binance `data-api.binance.vision` 200, `api.binance.com` 200, Kraken 200, Coinbase Exchange 200 |

The research code is careful and honest: UTC day convention, gaps never forward-filled, an embargoed expanding walk-forward, model selection on validation only, an untouched test segment, baselines included in selection, append-only forecasts, and a leakage unit test.

## 3. Incomplete or broken

| # | Problem | Evidence |
| --- | --- | --- |
| B1 | **The database is empty.** The pipeline has never run, so every page shows empty states. | Row counts: `market_prices 0`, `text_records 0`, `model_runs 0`, … `/api/v1/forecasts/BTC/latest` → `404 No trained model yet`. `/assets` → all `has_data: false`. |
| B2 | **Default mode uses only static bundled data that ends 2 Dec 2025** — about 11 months old today. `DATA_MODE=sample` is the default. | `.env.example`, `config.py`. |
| B3 | Only **3 assets** (BTC, ETH, SOL), hard-coded. SOL has no data in sample mode. | `ASSET_REGISTRY` in `config.py`. |
| B4 | Live price history is shallow: CoinGecko public API allows **365 days** only (confirmed: error 10012 for `days=400`), Binance fetch is capped at 1,000 days, no pagination or resumable backfill. | `market_data.fetch_*`; live CoinGecko response. |
| B5 | No market-wide snapshot data: no market cap rank, circulating/total supply, 24 h high/low, exchange trade counts, 24 h ticker. No coin table, search, sort or coin detail page. | Code inspection. |
| B6 | "Live quotes" endpoint exists but is disabled in sample mode and has no persistence, no staleness tracking and no fallback. | `main.py live_quotes`. |
| B7 | No scheduler. "Daily refresh" is documented only as "use cron / Task Scheduler"; there is no job-run history (last success / last failure / counts). | README §8. |
| B8 | Price forecasting uses only 10 simple market features, no OHLC-based features (range, RSI, MACD, EMA), no BTC context for other coins, no direction classifier, no interval-coverage check, no trading backtest with fees. Trained artefacts aren't persisted (the model is refitted inside the run and discarded); inference = retraining. | `forecasting.py` |
| B9 | No user accounts, login, watchlist or preferences. | Code inspection (Supabase auth was removed). |
| B10 | Root `.env.example` still describes the **old Bullseye stock app** (Supabase, LLM keys, NSE alerts), contradicting the actual configuration. | `/.env.example` |
| B11 | Pages missing from the brief: landing page, markets table, coin detail, watchlist, model-performance page for price models, login/signup, profile, help, risk disclosure. | `frontend/app/` |

## 4. Missing files, dependencies, configuration

- No `backend/.venv` existed (README tells users to create one); the running server uses global Python.
- No `backend/.env` and no `frontend/.env.local` (defaults apply, which is fine).
- `.python-version` (3.12.0) and CI (3.12) differ from the only installed interpreter (3.14).
- No deployment configuration (no Dockerfile, Procfile, render.yaml or Vercel config) despite comments referencing Render/Vercel.
- No `PROJECT_AUDIT.md`, data-source document, API document or deployment guide (README covers part of this).

## 5. Real vs synthetic / static / cached data

| Data | Status |
| --- | --- |
| `data/sample/prices_daily_coinmetrics.csv` | **Real, static.** Coin Metrics community data for BTC/ETH, 2020 – 2 Dec 2025, close/volume/market cap only (no OHLC). CC BY-NC 4.0. |
| `data/sample/news_cryptopanic_btc_eth.csv.gz` | **Real, static.** 42,474 CryptoPanic headlines (CC0) to 2 Dec 2025. |
| CoinGecko / Binance live prices | **Real**, but only fetched in live mode, and only by manual job. 15-minute in-memory cache. |
| Mock / fabricated values in production code | **None found.** No hard-coded prices or predictions; tests use synthetic series only inside tests. The old Bullseye `ALLOW_MOCK_PRICES` flag appears only in the stale root `.env.example`, not in code. |
| Frontend | No hard-coded market values; it only renders API responses. |

## 6. ML training and evaluation issues

1. **Methodology is sound** (embargo, chronological split, baselines, DM tests, leakage test).
2. Trained models are **not persisted**; `final_forecasts` refits every candidate on each run and throws the estimator away, so there is no loadable artefact or separate inference step.
3. Only 2–3 years of study data per asset; no models for coins beyond BTC/ETH.
4. No direction classifier, precision/recall, probability calibration (Brier), or prediction-interval **coverage** check (the 80 % interval is computed but its coverage is never evaluated).
5. No trading backtest with fees/slippage, so there is no basis for any buy/sell signal (correctly, none is shown).
6. On the documented reference run, **no model beat the zero-return baseline** (README §11). That honesty must be kept.

## 7. Security and authentication

| # | Issue | Severity |
| --- | --- | --- |
| S1 | `POST /api/v1/jobs/train` and `/jobs/refresh` are **unauthenticated by default** (`JOB_TOKEN` empty); anyone can trigger multi-minute CPU work. | High for a public deployment |
| S2 | **Rate limits are keyed on the client IP, but all traffic arrives through the Next.js proxy**, which strips `X-Forwarded-*`. Every visitor shares the proxy's IP, so a single user can exhaust the limit for everyone. | Medium |
| S3 | `next@16.2.6` has a **critical** advisory (middleware/proxy bypass, Server Actions DoS); `postcss`, `sharp`, `nanoid`, `source-map-js` high. All fixed by `next@16.4.3` (minor) + `npm audit fix` without `--force`. | High |
| S4 | No authentication at all (so no password storage issues yet); user features are absent. | — |
| S5 | `http.get` sleeps up to 60 s on HTTP 429 inside a request thread; a provider rate limit can tie up API workers. | Low/Medium |
| S6 | Secrets: none committed. `.env` files are git-ignored. Error handler never returns stack traces (good). CORS is an explicit list, no credentials (good). SQL uses parameters throughout (good); one `IN (%s)` builds placeholders only. | OK |

## 8. UI/UX and accessibility

- Consistent design system (tokens, light/dark without flash, skip link, `prefers-reduced-motion`, focus styles). Good base; reuse it.
- Home page is the research dashboard; there is no product landing page.
- No market table, search, sort, coin pages, watchlist, account pages.
- Empty-database state shows several stacked "No data" panels with CLI instructions, which is the first impression today.
- No stale-data indicator for live quotes (live quotes not used at all).

## 9. Deployment blockers

1. No persistent database plan for production (SQLite file on an ephemeral host would be wiped).
2. No scheduler that works on serverless/free hosts.
3. Unauthenticated job endpoints (S1).
4. Vulnerable Next.js version (S3).
5. Binance may return HTTP 451 from some cloud regions (e.g. US); needs a fallback OHLCV provider.
6. Coin Metrics sample is CC BY-NC (non-commercial only).

## 10. Prioritised fixes and verification checklist

| Priority | Fix | Verify by |
| --- | --- | --- |
| P0 | Load real data: Binance full-history OHLCV backfill (paginated, resumable) with a Coinbase fallback; CoinGecko market snapshots; data stored with UTC timestamps, provider and fetch time | Row counts, first/last dates, freshness in `/api/v1/data-status` |
| P0 | Run existing research pipeline so research pages have data | `pipeline.py all`; `/forecasts/BTC/latest` 200 |
| P0 | Price-model pipeline: technical + BTC-context features, baselines, Ridge, gradient boosting, direction classifier; walk-forward + untouched test; persisted, versioned artefacts; separate inference | Training log, artefact loads, metrics vs baselines |
| P0 | Lock down job endpoints; fix rate-limit keying behind the proxy; upgrade Next.js | Tests, `npm audit` |
| P1 | Auth (scrypt hashing, server-side sessions in HttpOnly SameSite cookies, CSRF token, login throttling), watchlist, preferences | API tests |
| P1 | Scheduler (in-process optional + CLI for cron / Task Scheduler / GitHub Actions) with job-run history | `job_runs` rows, status page |
| P1 | Frontend: landing, markets table, coin detail (candles, volume, indicators, risk), predictions, model performance, watchlist, auth, account, data status, help/risk pages | Build, lint, typecheck, HTTP checks of every route |
| P2 | Risk analytics, research backtest with fees and slippage | Unit tests |
| P2 | Docs: README, IMPLEMENTATION_REPORT, data sources, ML methodology, API, deployment; fix root `.env.example` | Review |

Checklist used for the final verification is in `IMPLEMENTATION_REPORT.md`.
